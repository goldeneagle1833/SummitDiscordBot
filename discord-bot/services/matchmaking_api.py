"""Loopback-only HTTP API exposing the bot's authoritative LFG state."""

import asyncio
import hmac
import json
import logging
import os
import time

from aiohttp import web
import discord

import config
from cogs.lfg.queue import LIMITED_RUN_REQUIRED_MESSAGE, _process_queue_join, _still_in_open_table, remember_voice_answers
from cogs.lfg.queue_definitions import enabled_queue_definitions, queue_definition, queue_is_enabled
from cogs.lfg.voice import (
    DEFAULT_VOICE,
    NO_VOICE,
    VOICE,
    VOICE_HOLD_SECONDS,
    VOICE_PREFERENCES,
    entry_voice_flexible,
    is_legacy_either,
    normalize_voice_flexible,
    normalize_voice_preference,
    queue_has_voice_choice,
    willing_voice_choices,
)
from cogs.lfg.state import (
    close_open_table,
    hold_open_table,
    lfg_queue,
    lfg_queue_lock,
    matching_web_users,
    pending_web_matches,
    rejoining_users,
)
from cogs.lfg.queue_waits import log_user_left
from repositories.turn_order_repo import normalize_choice, save_choice, winner_went_first_from_choice
from repositories.limited_repo import get_active_arena_run
from repositories.pairing_bans_repo import get_pairing_ban, pairing_ban_message
from repositories.elo_repo import set_pairing_replay, upgrade_pairing_to_voice
from services.avatar_mode import (
    AVATAR_QUEUE_TYPES,
    avatar_only_deck_required_message,
    required_avatar,
    DECK_REQUIRED_MESSAGE,
    DECK_UNREADABLE_MESSAGE,
    active_event_mode,
)
from services.card_points_service import validate_deck_points
from services.ranked_eligibility import ranked_block_message
from services.precon_ladder import precon_choices
from utils.player_ids import is_summit_player_number
from utils.website_player import is_website_player, website_player
from services.summit_result_reporting import (
    NO_CONTEST_GRACE_SECONDS,
    NoContestTooEarly,
    record_sorcery_online_result,
    record_standalone_result,
)
from services import precon_service, precon_test_mode
from services.no_contest_reasons import NoContestReasonError, normalize_reason, reason_options
from repositories.elo_repo import get_pairing_by_id
from cogs.lfg.voice import SUMMIT_VOICE_URL
from services.voice_presence import parse_user_ids, voice_session


logger = logging.getLogger("discord_bot")
# Strong references so fire-and-forget announcements are not garbage collected.
_background_tasks = set()
VOICE_URL = SUMMIT_VOICE_URL

# TTL cache for guild.fetch_member() results to avoid hitting Discord API
# on every status poll.  Entries: {user_id: (member_or_None, expiry_time)}
_MEMBER_CACHE_TTL = 300  # 5 minutes
_member_cache: dict[int, tuple] = {}


class WebsiteFollowup:
    def __init__(self):
        self.messages = []

    async def send(self, message, **_kwargs):
        self.messages.append(str(message))


class WebsiteInteraction:
    def __init__(self, bot, member, guild):
        self.user = member
        self.guild = guild
        self.channel = bot.get_channel(getattr(bot.get_cog("LFGCog"), "lfg_channel_id", 0))
        self.followup = WebsiteFollowup()


def _is_loopback_request(request):
    return request.remote in {"127.0.0.1", "::1"}


@web.middleware
async def _authentication(request, handler):
    if not _is_loopback_request(request):
        raise web.HTTPForbidden(text="Loopback access only")
    return await handler(request)


async def _summit_member(bot, user_id):
    if not bot.is_ready():
        raise web.HTTPServiceUnavailable(text="Summit bot is starting")
    guild = bot.get_guild(config.GUILD_ID)
    if guild is None:
        raise web.HTTPServiceUnavailable(text="Summit guild is unavailable")
    if is_summit_player_number(user_id):
        # A website-only player (email or Google login, no Discord): they can
        # queue through Play Sorcery Online without being in the Discord server.
        # None (not a number the website handed out) reads as "not a member".
        return guild, website_player(user_id)
    # Fast path: discord.py internal cache (instant)
    member = guild.get_member(user_id)
    if member is not None:
        _member_cache[user_id] = (member, time.time() + _MEMBER_CACHE_TTL)
        return guild, member
    # Check our TTL cache before hitting Discord API
    now = time.time()
    cached = _member_cache.get(user_id)
    if cached is not None:
        cached_member, expiry = cached
        if now < expiry:
            return guild, cached_member
        del _member_cache[user_id]
    # Slow path: Discord HTTP API (can take seconds)
    try:
        member = await guild.fetch_member(user_id)
        _member_cache[user_id] = (member, time.time() + _MEMBER_CACHE_TTL)
        return guild, member
    except discord.NotFound:
        _member_cache[user_id] = (None, time.time() + _MEMBER_CACHE_TTL)
        return guild, None


def _prune_results():
    now = time.time()
    for user_id, result in list(pending_web_matches.items()):
        if result.get("expires_at", 0) <= now or not result.get("game_url"):
            pending_web_matches.pop(user_id, None)


async def _status(bot, user_id):
    guild, member = await _summit_member(bot, user_id)
    if not member:
        return {
            "membership": "not_member",
            "summit_invite_url": os.getenv("SUMMIT_DISCORD_INVITE", "https://discord.gg/sorcererssummit"),
            "voice_url": VOICE_URL,
            "queues": [],
            "result": None,
        }
    cog = bot.get_cog("LFGCog")
    if cog:
        cog.clean_expired_lfg()
    _prune_results()
    elo_mode = active_event_mode()
    website_account = is_website_player(member)
    async with lfg_queue_lock:
        joined = lfg_queue.get(user_id, {}).get("queues", {})
        queues = []
        for definition in enabled_queue_definitions():
            queue_type = definition["type"]
            # Avatar-mode seasons read the avatar from the deck, so ranked needs one
            deck_mode = (
                "required"
                if elo_mode == "avatar" and queue_type in AVATAR_QUEUE_TYPES
                else definition["deck_mode"]
            )
            entries = [
                user_data["queues"][queue_type]
                for user_data in lfg_queue.values()
                if queue_type in user_data.get("queues", {})
            ]
            queue = {
                "type": queue_type,
                "label": definition["label"],
                "emoji": definition["emoji"],
                "waiting_count": len(entries),
                "joined": (
                    queue_type in joined
                    or matching_web_users.get(user_id) == queue_type
                    # A bot sweep is re-joining them right now
                    or rejoining_users.get(user_id) == queue_type
                ),
                "deck_mode": deck_mode,
                # One-Avatar queues (Dragonlord Only): every deck must use this
                # Avatar; null for queues that take any Avatar.
                "required_avatar": required_avatar(queue_type),
                # Every queue takes a voice / no_voice choice (voice is the default).
                "voice_options": queue_has_voice_choice(queue_type),
                # Voice rooms are on Discord: a website-only player can only pick no voice
                "voice_choices": (
                    ([NO_VOICE] if website_account else list(VOICE_PREFERENCES))
                    if queue_has_voice_choice(queue_type) else []
                ),
                "default_voice": NO_VOICE if website_account else DEFAULT_VOICE,
                # Joins may send voice_flexible: true ("also OK with the other choice").
                "voice_flexible_supported": queue_has_voice_choice(queue_type) and not website_account,
                "voice_hold_seconds": VOICE_HOLD_SECONDS if queue_has_voice_choice(queue_type) else 0,
            }
            # waiting_by_voice counts first choices, as before; waiting_willing counts
            # everyone who would play each choice (first choice or "also OK").
            waiting_by_voice = dict.fromkeys(VOICE_PREFERENCES, 0)
            waiting_willing = dict.fromkeys(VOICE_PREFERENCES, 0)
            for entry in entries:
                waiting_by_voice[normalize_voice_preference(entry.get("voice")) or DEFAULT_VOICE] += 1
                for choice in willing_voice_choices(entry.get("voice"), entry_voice_flexible(entry)):
                    waiting_willing[choice] += 1
            if queue_type == "precon":
                # No deck link and no pick: Summit assigns one Lavamancer and one
                # Frostmage at random when the pair is made (named in the table request)
                queue["precon_choices"] = precon_choices()
                queue["precon_assignment"] = "random"
                queue["precon"] = None
            queue["waiting_by_voice"] = waiting_by_voice
            queue["waiting_willing"] = waiting_willing
            queue["voice"] = None
            queue["voice_flexible"] = False
            if queue_type in joined and queue_has_voice_choice(queue_type):
                queue["voice"] = normalize_voice_preference(joined[queue_type].get("voice")) or DEFAULT_VOICE
                queue["voice_flexible"] = entry_voice_flexible(joined[queue_type])
            queues.append(queue)
    # PSO test mode: show a sample precon queue while the real one is closed
    if not any(q["type"] == "precon" for q in queues) and precon_service.test_mode_active():
        queues.append(precon_test_mode.test_queue_entry(VOICE_PREFERENCES, DEFAULT_VOICE))
    result = pending_web_matches.get(user_id)
    if result:
        result = {key: value for key, value in result.items() if key != "expires_at"}
    # A Play Sorcery Online table from an earlier pairing is still open (not
    # reported): joins are refused until it is (the website hides Join then)
    try:
        game_open = await _still_in_open_table(user_id)
    except Exception:
        logger.exception("Open table check failed for %s", user_id)
        game_open = False
    return {
        "membership": "member",
        # "website": an email/Google player with no Discord (no pings or DMs; PSO shows their match)
        "account": "website" if website_account else "discord",
        "summit_invite_url": os.getenv("SUMMIT_DISCORD_INVITE", "https://discord.gg/sorcererssummit"),
        "voice_url": VOICE_URL,
        "elo_mode": elo_mode,
        "queues": queues,
        "result": result,
        "game_open": game_open,
    }



def _pick(payload, *keys, default=None):
    """Return the first present, non-empty value among snake_case/camelCase keys."""
    for key in keys:
        value = payload.get(key)
        if value is not None and value != "":
            return value
    return default


def _reported_as_voice(payload) -> bool:
    """Whether Play Sorcery Online reports the game as played with voice.

    Accepts ``voiceType: "voice"`` (the same field Summit sends when it opens
    the table), ``voice_type``, or ``voice: true``. Anything else is ignored:
    a report can turn a no-voice game into a voice game, never the reverse.
    """
    value = _pick(payload, "voiceType", "voice_type", "voice")
    if isinstance(value, bool):
        return value
    return isinstance(value, str) and value.strip().lower() == VOICE


def _apply_reported_voice(payload, pairing_id, queue_type, outcome="decided"):
    """Upgrade a no-voice pairing to voice when the report says so; never fails the report."""
    if not _reported_as_voice(payload) or queue_type == "limited" or outcome != "decided":
        return None
    try:
        status = upgrade_pairing_to_voice(int(pairing_id))
    except Exception as exc:
        logger.warning("Could not apply reported voice for pairing %s: %r", pairing_id, exc)
        return "error"
    logger.info(
        "Reported voice for pairing %s (source=%s): %s",
        pairing_id, _pick(payload, "voiceSource", "voice_source", default="-"), status,
    )
    return status


def _result_fields(payload):
    """Normalize a Play Sorcery Online result payload.

    Accepts both snake_case (queue_type) and camelCase (queueType) keys —
    the provisioning payload Summit sends *to* SO is camelCase, so SO may
    reply the same way. For decided outcomes the reporter defaults to the
    winner when not supplied.
    """
    outcome = str(_pick(payload, "outcome", default="decided")).strip().lower()
    winner_id = _pick(payload, "winner_id", "winnerId", "winnerDiscordUserId")
    loser_id = _pick(payload, "loser_id", "loserId", "loserDiscordUserId")
    reporter_id = _pick(payload, "reporter_id", "reporterId", "reporterDiscordUserId")
    winner_went_first = _pick(payload, "winner_went_first", "winnerWentFirst")
    if winner_went_first is not None and not isinstance(winner_went_first, bool):
        raise ValueError("winner_went_first must be a boolean")
    # Turn-order choice: who PSO asked to choose, and what they picked
    chooser_id = _pick(payload, "turn_order_chooser_id", "turnOrderChooserId", "turnOrderChooserDiscordUserId")
    raw_choice = _pick(payload, "turn_order_choice", "turnOrderChoice")
    turn_order_choice = normalize_choice(raw_choice)
    if raw_choice is not None and turn_order_choice is None:
        raise ValueError("turn_order_choice must be 'first' or 'second'")
    derived = winner_went_first_from_choice(winner_id, loser_id, chooser_id, turn_order_choice)
    if winner_went_first is None:
        winner_went_first = derived
    elif derived is not None and derived != winner_went_first:
        logger.warning(
            "SO result: turn-order choice (%s chose %s) disagrees with winner_went_first=%s; keeping winner_went_first",
            chooser_id, turn_order_choice, winner_went_first,
        )
    if reporter_id is None and outcome == "decided":
        reporter_id = winner_id
    players_key = (
        "players" if payload.get("players") else
        "played_cards" if payload.get("played_cards") else
        "playedCards" if payload.get("playedCards") else "none"
    )
    logger.info(
        "SO _result_fields: outcome=%s players_key=%s has_data=%s",
        outcome, players_key, payload.get(players_key) is not None if players_key != "none" else False,
    )
    return {
        "queue_type": str(_pick(payload, "queue_type", "queueType", default="")).strip(),
        "outcome": outcome,
        "reporter_id": reporter_id,
        "winner_id": winner_id,
        "loser_id": loser_id,
        "winner_went_first": winner_went_first,
        "players": _pick(payload, "players", "played_cards", "playedCards"),
    }


def _turn_order_choice(payload):
    """(chooser_id, 'first'/'second') from a result payload, or (None, None)."""
    chooser_id = _pick(payload, "turn_order_chooser_id", "turnOrderChooserId", "turnOrderChooserDiscordUserId")
    choice = normalize_choice(_pick(payload, "turn_order_choice", "turnOrderChoice"))
    return chooser_id, choice


async def start_matchmaking_api(bot):
    async def status(request):
        user_id = int(request.match_info["user_id"])
        return web.json_response(await _status(bot, user_id))

    async def join(request):
        # When the join came in: if the player is paired before it is processed
        # (for example a doubled request), it is dropped instead of queuing them again
        requested_at = time.monotonic()
        user_id = int(request.match_info["user_id"])
        guild, member = await _summit_member(bot, user_id)
        if not member:
            raise web.HTTPForbidden(text="Summit membership is required")
        ban = get_pairing_ban(user_id)
        if ban:
            raise web.HTTPForbidden(text=pairing_ban_message(ban))
        payload = await request.json()
        if is_website_player(member):
            # Optional name from Play Sorcery Online, used only when the website has none
            sent_name = str(payload.get("display_name") or payload.get("displayName") or "").strip()
            member = website_player(user_id, name=sent_name) or member
        queue_type = str(payload.get("queue_type", ""))
        definition = queue_definition(queue_type)
        if queue_type == "precon" and not queue_is_enabled("precon") and precon_service.test_mode_active():
            # Checked like a real join, but nobody is queued
            voice = normalize_voice_preference(payload.get("voice")) if payload.get("voice") else DEFAULT_VOICE
            try:
                duration = int(payload.get("duration_minutes", 30))
                if voice is None:
                    raise ValueError("voice must be one of: voice, no_voice")
                if duration < 5 or duration > 240:
                    raise ValueError("Queue duration must be between 5 and 240 minutes")
                test = precon_test_mode.test_join(
                    payload, user_id, member.global_name or member.display_name, voice,
                )
            except (TypeError, ValueError) as exc:
                raise web.HTTPBadRequest(text=str(exc) or "Invalid queue request")
            return web.json_response({**(await _status(bot, user_id)), **test})
        if not definition or not queue_is_enabled(queue_type):
            raise web.HTTPBadRequest(text="That queue is not available")
        try:
            duration = int(payload.get("duration_minutes", 30))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(text="Invalid queue duration")
        if duration < 5 or duration > 240:
            raise web.HTTPBadRequest(text="Queue duration must be between 5 and 240 minutes")
        # A queue with no voice choice ignores whatever the client sends.
        voice = (
            normalize_voice_preference(payload.get("voice"))
            if queue_has_voice_choice(queue_type) else DEFAULT_VOICE
        )
        if voice is None:
            raise web.HTTPBadRequest(text="voice must be one of: voice, no_voice")
        # Optional: also OK with the other voice choice. Left out means only ``voice``.
        # An old client's ``"voice": "either"`` means the same thing (voice first, no voice OK).
        voice_flexible = queue_has_voice_choice(queue_type) and (
            normalize_voice_flexible(payload.get("voice_flexible")) or is_legacy_either(payload.get("voice"))
        )
        deck_url = str(payload.get("deck_url") or "").strip() or None
        run_id = None
        precon = None
        if queue_type == "precon":
            # Assigned at random at pairing time; a "precon" sent here is ignored
            deck_url = None
        if definition["deck_mode"] == "required" and not deck_url:
            raise web.HTTPBadRequest(text="A deck is required for this queue")
        if queue_type == "ranked":  # new-player gate is Ranked only
            new_player_message = ranked_block_message(user_id)
            if new_player_message:
                raise web.HTTPForbidden(text=new_player_message.replace("**", ""))
        only_avatar = required_avatar(queue_type)
        avatar_required = bool(only_avatar) or (
            queue_type in AVATAR_QUEUE_TYPES and active_event_mode() == "avatar"
        )
        if avatar_required and not deck_url:
            raise web.HTTPBadRequest(
                text=avatar_only_deck_required_message(only_avatar) if only_avatar else DECK_REQUIRED_MESSAGE
            )
        if queue_type == "limited":
            active_run = get_active_arena_run(user_id)
            if not (
                active_run and active_run["status"] == "active"
                and active_run["wins"] < 4 and active_run["losses"] < 2
            ):
                raise web.HTTPBadRequest(text=LIMITED_RUN_REQUIRED_MESSAGE)
            run_id = int(active_run["run_id"])
            deck_url = active_run["deck_url"]
        if queue_type == "points":
            is_valid, message, _total, _budget = await validate_deck_points(deck_url)
            if not is_valid:
                raise web.HTTPBadRequest(text=message)
        if is_website_player(member) and queue_has_voice_choice(queue_type):
            # Voice rooms are on Discord, so a player without Discord always plays no voice
            voice, voice_flexible = NO_VOICE, False
        if queue_has_voice_choice(queue_type) and not is_website_player(member):
            remember_voice_answers(user_id, voice, voice_flexible)
        interaction = WebsiteInteraction(bot, member, guild)
        await _process_queue_join(
            bot, interaction, queue_type, duration, deck_url,
            run_id=run_id, origin="sorcery_online", voice=voice, voice_flexible=voice_flexible,
            precon=precon, record_voice_choice=not is_website_player(member),
            requested_at=requested_at,
        )
        if avatar_required and DECK_UNREADABLE_MESSAGE in interaction.followup.messages:
            raise web.HTTPBadRequest(text=DECK_UNREADABLE_MESSAGE)
        if only_avatar:
            # Wrong Avatar for a one-Avatar queue: nobody was queued, say why
            from utils.dragonlord import CHAMPION_ERROR_PREFIXES

            refusals = (f"This queue is {only_avatar} only", *CHAMPION_ERROR_PREFIXES)
            wrong = next(
                (m for m in interaction.followup.messages
                 if isinstance(m, str) and m.startswith(refusals)),
                None,
            )
            if wrong:
                raise web.HTTPBadRequest(text=wrong)
        return web.json_response(await _status(bot, user_id))

    async def leave(request):
        user_id = int(request.match_info["user_id"])
        guild, member = await _summit_member(bot, user_id)
        if not member:
            raise web.HTTPForbidden(text="Summit membership is required")
        async with lfg_queue_lock:
            log_user_left(user_id, lfg_queue.pop(user_id, None))
            matching_web_users.pop(user_id, None)
        cog = bot.get_cog("LFGCog")
        if cog:
            await cog.update_lfg_status()
        return web.json_response(await _status(bot, user_id))

    async def acknowledge(request):
        user_id = int(request.match_info["user_id"])
        result_id = request.match_info["result_id"]
        _prune_results()
        result = pending_web_matches.get(user_id)
        if result and hmac.compare_digest(result["id"], result_id):
            pending_web_matches.pop(user_id, None)
        return web.json_response({"acknowledged": True})

    def _no_contest_too_early(request, fields, exc):
        """Refuse an early "game not played" and keep its sender out of the queue.

        The pairing stays open, so the game can still be played or reported.
        The player who reported it (both players if PSO didn't say who) can't
        re-queue until the grace ends; their opponent is free to queue.
        """
        pairing = exc.pairing
        players = [int(pairing["player1_id"]), int(pairing["player2_id"])]
        try:
            reporter = int(fields.get("reporter_id")) if fields.get("reporter_id") else None
        except (TypeError, ValueError):
            reporter = None
        held = [reporter] if reporter in players else players
        pairing_id = request.match_info.get("pairing_id")
        close_open_table(pairing_id)
        hold_open_table(
            int(request.match_info["guild_id"]), pairing_id, fields["queue_type"],
            held, exc.seconds_left,
        )
        opponent = None
        if reporter in players:
            opponent = players[1] if reporter == players[0] else players[0]
        # Website-only players (email/Google login) have no Discord account to message
        opponent_discord_url = (
            f"https://discord.com/users/{opponent}"
            if opponent is not None and not is_summit_player_number(opponent)
            else None
        )
        error = (
            "Give your opponent a chance to join: \"game not played\" can't be "
            "reported until 2 minutes after pairing."
        )
        if opponent_discord_url:
            error += f" Try messaging them on Discord: {opponent_discord_url}"
        return web.json_response(
            {
                "error": error,
                "code": "NO_CONTEST_TOO_EARLY",
                "retry_after_seconds": exc.seconds_left,
                "grace_seconds": NO_CONTEST_GRACE_SECONDS,
                "opponent_id": str(opponent) if opponent is not None else None,
                "opponent_discord_url": opponent_discord_url,
            },
            status=409,
            headers={"Retry-After": str(exc.seconds_left)},
        )

    async def report_result(request):
        try:
            payload = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="Request body must be JSON")
        if not isinstance(payload, dict):
            raise web.HTTPBadRequest(text="Request body must be a JSON object")
        logger.info(
            "SO report_result raw payload for guild=%s pairing=%s: %s",
            request.match_info.get("guild_id"),
            request.match_info.get("pairing_id"),
            json.dumps(payload, default=str),
        )
        # "Game not played" needs a reason; checked before the table closes, so a
        # refused report (no reason, or the "draw" decoy) leaves the game going
        reason_fields = {}
        if str(_pick(payload, "outcome", default="")).strip().lower() == "no_contest":
            try:
                reason, note = normalize_reason(
                    _pick(payload, "no_contest_reason", "noContestReason", "reason"),
                    _pick(payload, "no_contest_note", "noContestNote", "reason_note", "reasonNote"),
                )
            except NoContestReasonError as exc:
                logger.info(
                    "SO no contest refused for pairing %s: %s",
                    request.match_info.get("pairing_id"), exc.code,
                )
                return web.json_response(
                    {"error": exc.message, "code": exc.code, "reasons": reason_options()},
                    status=400,
                )
            reason_fields = {"no_contest_reason": reason, "no_contest_note": note}
        # PSO has closed this table (whatever the outcome): its players can queue again
        close_open_table(request.match_info.get("pairing_id"))
        fields = _result_fields(payload)
        logger.info("SO report_result normalized fields: %s", fields)
        if fields["queue_type"] == "precon" and precon_service.test_mode_active():
            try:
                guild_id = int(request.match_info["guild_id"])
                pairing_id = int(request.match_info["pairing_id"])
            except ValueError:
                guild_id = pairing_id = None
            if pairing_id is None or not get_pairing_by_id(guild_id, pairing_id):
                # A test game: checked and echoed back, never recorded
                try:
                    body = precon_test_mode.test_result(
                        fields, guild_id, pairing_id,
                        replay_url=_pick(payload, "replay_url", "replayUrl"),
                        players=fields.get("players"),
                    )
                except ValueError as exc:
                    return web.json_response({"error": str(exc), "code": "VALIDATION_ERROR"}, status=400)
                return web.json_response(body)
        chooser_id, choice = _turn_order_choice(payload)
        if choice:
            try:
                save_choice(int(request.match_info["pairing_id"]), fields["queue_type"], chooser_id, choice)
            except (TypeError, ValueError) as exc:
                logger.warning("Could not save turn-order choice: %r", exc)
        # Not sent today, but take a replay link if Play Sorcery Online includes one
        replay_url = _pick(payload, "replay_url", "replayUrl")
        if replay_url and fields["queue_type"] != "limited":
            try:
                set_pairing_replay(int(request.match_info["pairing_id"]), replay_url)
            except Exception as exc:
                logger.warning("Could not save Play Sorcery Online replay link: %r", exc)
        try:
            result = await record_sorcery_online_result(
                bot,
                guild_id=int(request.match_info["guild_id"]),
                pairing_id=int(request.match_info["pairing_id"]),
                **fields,
                **reason_fields,
            )
        except NoContestTooEarly as exc:
            return _no_contest_too_early(request, fields, exc)
        except (KeyError, TypeError, ValueError) as exc:
            return web.json_response(
                {"error": str(exc) or "Invalid result", "code": "VALIDATION_ERROR"},
                status=400,
            )
        except LookupError as exc:
            return web.json_response(
                {"error": str(exc), "code": "PAIRING_NOT_FOUND"},
                status=404,
            )
        except RuntimeError as exc:
            logger.error("Could not record Play Sorcery Online result: %s", exc)
            return web.json_response(
                {"error": str(exc), "code": "RECORDING_FAILED"},
                status=409,
            )
        except Exception as exc:
            logger.error("Could not record Play Sorcery Online result: %s", exc, exc_info=True)
            return web.json_response(
                {"error": "Could not record match result", "code": "INTERNAL_ERROR"},
                status=500,
            )
        # After the result is accepted, so a rejected report never changes the pairing
        voice_status = _apply_reported_voice(
            payload, request.match_info["pairing_id"], fields["queue_type"], fields["outcome"]
        )
        if voice_status is not None and isinstance(result, dict):
            result = {**result, "voice_update": voice_status}
        return web.json_response(result)

    async def standalone_result(request):
        """Record a ranked game reported outside the Summit queue.

        Called by the website once a standalone PSO Ranked report has passed
        its 24-hour dispute window (or the loser confirmed it), and when a
        ranked game reported with the website's "Report a Game" button is
        confirmed. ``played_on`` names where it was played for the DMs.
        """
        try:
            payload = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="Request body must be JSON")
        if not isinstance(payload, dict):
            raise web.HTTPBadRequest(text="Request body must be a JSON object")
        winner_went_first = payload.get("winner_went_first")
        if winner_went_first is not None and not isinstance(winner_went_first, bool):
            return web.json_response(
                {"error": "winner_went_first must be a boolean", "code": "VALIDATION_ERROR"},
                status=400,
            )
        try:
            result = await record_standalone_result(
                bot,
                report_key=payload["report_key"],
                winner_id=payload["winner_id"],
                loser_id=payload["loser_id"],
                winner_name=payload.get("winner_name"),
                loser_name=payload.get("loser_name"),
                winner_deck_url=payload.get("winner_deck_url"),
                loser_deck_url=payload.get("loser_deck_url"),
                winner_went_first=winner_went_first,
                match_time=payload.get("match_time") or 0,
                match_comment=payload.get("match_comment") or "",
                played_cards=payload.get("played_cards"),
                played_on=payload.get("played_on") or "Play Sorcery Online",
                winner_avatar=payload.get("winner_avatar"),
                loser_avatar=payload.get("loser_avatar"),
            )
        except (KeyError, TypeError, ValueError) as exc:
            return web.json_response(
                {"error": str(exc) or "Invalid result", "code": "VALIDATION_ERROR"},
                status=400,
            )
        except RuntimeError as exc:
            logger.error("Could not record standalone PSO result: %s", exc)
            return web.json_response({"error": str(exc), "code": "RECORDING_FAILED"}, status=409)
        except Exception as exc:
            logger.error("Could not record standalone PSO result: %s", exc, exc_info=True)
            return web.json_response(
                {"error": "Could not record match result", "code": "INTERNAL_ERROR"},
                status=500,
            )
        return web.json_response(result)

    async def event_result(request):
        """Record a Play Sorcery Online event game (pairing id "pso-event-...")
        as a Limited Elo game, like !admin_limited_elo_report. No league run
        is touched; a repeat of the same pairing id is a duplicate."""
        from services.pso_event_results import record_event_result

        try:
            payload = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="Request body must be JSON")
        if not isinstance(payload, dict):
            raise web.HTTPBadRequest(text="Request body must be a JSON object")
        winner_went_first = payload.get("winner_went_first")
        if winner_went_first is not None and not isinstance(winner_went_first, bool):
            return web.json_response(
                {"error": "winner_went_first must be a boolean", "code": "VALIDATION_ERROR"},
                status=400,
            )
        try:
            result = await record_event_result(
                bot,
                pairing_id=payload["pairing_id"],
                winner_id=payload["winner_id"],
                loser_id=payload["loser_id"],
                winner_name=payload.get("winner_name"),
                loser_name=payload.get("loser_name"),
                winner_deck_url=payload.get("winner_deck_url"),
                loser_deck_url=payload.get("loser_deck_url"),
                winner_went_first=winner_went_first,
                match_time=payload.get("match_time") or 0,
                replay_url=payload.get("replay_url"),
            )
        except (KeyError, TypeError, ValueError) as exc:
            return web.json_response(
                {"error": str(exc) or "Invalid result", "code": "VALIDATION_ERROR"},
                status=400,
            )
        except Exception as exc:
            logger.error("Could not record PSO event result: %s", exc, exc_info=True)
            return web.json_response(
                {"error": "Could not record match result", "code": "INTERNAL_ERROR"},
                status=500,
            )
        return web.json_response(result)

    async def voice(request):
        """Which voice channel are these players in, and who is listening?"""
        try:
            user_ids = parse_user_ids(request.query.get("user_ids", ""))
        except ValueError as exc:
            raise web.HTTPBadRequest(text=str(exc))
        payload = await voice_session(bot, user_ids)
        if payload is None:
            raise web.HTTPServiceUnavailable(text="Summit bot is starting")
        return web.json_response(payload)

    async def match_correction_request(request):
        """A player asked to flip one of their matches from the website's match
        history; DM the other player Confirm / Deny (same as !correct_match)."""
        from cogs.lfg.persistent_confirm import send_correction_request

        try:
            payload = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="Request body must be JSON")
        try:
            match_id = int(payload.get("match_id"))
            requester_id = int(payload.get("requester_id"))
        except (TypeError, ValueError):
            return web.json_response({"status": "bad_request",
                                      "message": "match_id and requester_id are required"}, status=400)
        requester_name = str(payload.get("requester_name") or "A player")[:100]
        result = await send_correction_request(bot, match_id, requester_id, requester_name, from_website=True)
        result.pop("correction_id", None)
        return web.json_response(result)

    async def replay_forum_post(request):
        """Post a match's replay in the replay forum for one of its players
        (the web app's partner endpoint for Play Sorcery Online)."""
        from cogs.lfg.replay_forum import request_replay_post

        try:
            payload = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="Request body must be JSON")
        if not isinstance(payload, dict):
            raise web.HTTPBadRequest(text="Request body must be a JSON object")

        def _int(key):
            value = payload.get(key)
            if value in (None, ""):
                return None
            return int(value)

        try:
            match_id = _int("match_id")
            pairing_id = _int("pairing_id")
        except (TypeError, ValueError):
            return web.json_response({"status": "bad_request",
                                      "message": "match_id and pairing_id must be whole numbers"}, status=400)
        requester_id = str(payload.get("requester_id") or "").strip()
        if not requester_id or not (match_id or pairing_id):
            return web.json_response({"status": "bad_request",
                                      "message": "requester_id and match_id or pairing_id are required"}, status=400)
        source = str(payload.get("source") or "website")[:40]
        comment = payload.get("comment")
        comment = comment if isinstance(comment, str) else None
        result = await request_replay_post(
            bot, requester_id=requester_id, match_id=match_id, pairing_id=pairing_id, source=source,
            comment=comment,
        )
        return web.json_response(result)

    async def pso_match_notify(request):
        """Send a Discord DM to the loser with confirm/dispute buttons for a PSO ranked match."""
        from cogs.lfg.persistent_confirm import PersistentPSOMatchView

        try:
            payload = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="Request body must be JSON")

        loser_discord_id = payload.get("loser_discord_id")
        winner_name = payload.get("winner_name", "Unknown")
        loser_name = payload.get("loser_name", "Unknown")
        confirmation_id = payload.get("confirmation_id")
        winner_deck_url = payload.get("winner_deck_url", "")
        loser_deck_url = payload.get("loser_deck_url", "")
        expires_at = payload.get("expires_at")
        # Four Cores reports send their own name; PSO's leave these out.
        source = payload.get("source") or "PSO Ranked"
        platform = payload.get("platform") or "Play Sorcery Online"

        if not loser_discord_id or not confirmation_id:
            raise web.HTTPBadRequest(text="loser_discord_id and confirmation_id are required")

        try:
            loser_id_int = int(loser_discord_id)
        except (ValueError, TypeError):
            # Not a valid Discord snowflake (e.g. Google OAuth ID) — skip DM
            logger.warning(f"PSO notify: loser_discord_id '{loser_discord_id}' is not a Discord snowflake, skipping DM")
            return web.json_response({"sent": False, "reason": "not_discord_id"})
        if is_summit_player_number(loser_id_int):
            # A website-only player (Google login): they confirm on the website
            return web.json_response({"sent": False, "reason": "not_discord_id"})

        try:
            user = await bot.fetch_user(loser_id_int)
        except discord.NotFound:
            logger.warning(f"PSO notify: could not find Discord user {loser_discord_id}")
            return web.json_response({"sent": False, "reason": "user_not_found"})

        embed = discord.Embed(
            title=f"{source} Match Reported",
            description=(
                f"**{winner_name}** reported a ranked win against you (**{loser_name}**) "
                f"on {platform}."
            ),
            color=discord.Color.orange(),
        )
        if winner_deck_url:
            embed.add_field(name="Winner's Deck", value=winner_deck_url, inline=False)
        if loser_deck_url:
            embed.add_field(name="Your Deck", value=loser_deck_url, inline=False)
        # Avatars the platform named (Four Cores): the loser confirms them too
        winner_avatar = payload.get("winner_avatar")
        loser_avatar = payload.get("loser_avatar")
        if winner_avatar or loser_avatar:
            embed.add_field(
                name="Avatars",
                value=(
                    f"{winner_name}: {winner_avatar or 'unknown'} · "
                    f"{loser_name}: {loser_avatar or 'unknown'}\n"
                    "If an avatar is wrong, **Dispute** instead of confirming."
                ),
                inline=False,
            )

        if expires_at:
            embed.add_field(
                name="Auto-Confirm",
                value=f"This match will auto-confirm <t:{expires_at}:R> if not disputed.",
                inline=False,
            )

        embed.set_footer(text=f"Confirmation ID: {confirmation_id}")

        view = PersistentPSOMatchView(confirmation_id)

        try:
            await user.send(embed=embed, view=view)
            logger.info(f"PSO notify: sent DM to {loser_discord_id} for confirmation {confirmation_id}")
            return web.json_response({"sent": True})
        except discord.Forbidden:
            logger.warning(f"PSO notify: cannot DM user {loser_discord_id} (DMs disabled)")
            return web.json_response({"sent": False, "reason": "dms_disabled"})

    async def bracket_match_notify(request):
        """DM the players of new bracket pairings and post them in Top Cut."""
        from services.postseason import DEFAULT_LIMITED_TOP_CUT_CHANNEL_ID, DEFAULT_TOP_CUT_CHANNEL_ID
        from services.bracket_notify import (
            find_top_cut_channel,
            is_community,
            is_limited,
            post_pairings,
            send_pairing_dms,
        )

        try:
            payload = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="Request body must be JSON")
        if not isinstance(payload, dict) or not (payload.get("pairings") or payload.get("players")):
            raise web.HTTPBadRequest(text="pairings are required")

        async def announce():
            try:
                if is_community(payload):
                    # A player's own bracket: its players are DMed, the
                    # Top Cut channels stay for the Summit's top cuts.
                    await send_pairing_dms(bot, payload)
                    return
                if is_limited(payload):
                    channel_id = (
                        getattr(config, "LIMITED_TOP_CUT_CHANNEL_ID", None)
                        or DEFAULT_LIMITED_TOP_CUT_CHANNEL_ID
                    )
                    channel = bot.get_channel(int(channel_id))
                else:
                    channel = find_top_cut_channel(
                        bot,
                        config.GUILD_ID,
                        getattr(config, "TOP_CUT_CHANNEL_ID", None) or DEFAULT_TOP_CUT_CHANNEL_ID,
                    )
                if channel is None:
                    logger.warning(
                        "Bracket notify: %s channel not found",
                        "Limited top 8" if is_limited(payload) else "Top Cut",
                    )
                await post_pairings(bot, payload, channel)
                await send_pairing_dms(bot, payload)
            except Exception:
                logger.exception("Bracket notify failed")

        # A whole first round of DMs can outlast the web app's request, so
        # answer now and announce in the background.
        task = asyncio.create_task(announce())
        _background_tasks.add(task)
        task.add_done_callback(_background_tasks.discard)
        return web.json_response({"accepted": True}, status=202)

    async def meta_report_notify(request):
        """Post a newly published Meta Report in the content channel."""
        from services.meta_report_notify import post_meta_report

        try:
            payload = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="Request body must be JSON")
        if not isinstance(payload, dict) or not payload.get("url"):
            raise web.HTTPBadRequest(text="url is required")
        try:
            posted = await post_meta_report(bot, payload)
        except discord.HTTPException as exc:
            logger.warning("Meta report notify failed: %s", exc)
            posted = False
        # 409 rather than 5xx so the web app logs it and retries on its next pass.
        return web.json_response({"posted": posted}, status=200 if posted else 409)

    async def precon_refresh(request):
        """The Admin page changed the precon ladder: drop cached settings, update the
        LFG status (the queue button shows or hides) and post any final standings due."""
        from services import precon_service

        precon_service.clear_cache()
        cog = bot.get_cog("PreconLadderCog")
        refreshed = False
        if cog:
            try:
                await cog._refresh_lfg_status()
                await cog.post_final_standings()
                refreshed = True
            except Exception as exc:  # noqa: BLE001 - the change is saved either way
                logger.warning("Precon refresh after admin change failed: %s", exc)
        return web.json_response({"refreshed": refreshed})

    async def meta_report_dm(request):
        """DM opted-in players about a newly published Meta Report, in the background."""
        from services.meta_report_notify import dm_meta_report

        try:
            payload = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="Request body must be JSON")
        if not isinstance(payload, dict) or not payload.get("url") or not isinstance(payload.get("user_ids"), list):
            raise web.HTTPBadRequest(text="url and user_ids are required")
        user_ids = payload["user_ids"]
        task = asyncio.create_task(dm_meta_report(bot, payload, user_ids[:5000]))
        _background_tasks.add(task)
        task.add_done_callback(_background_tasks.discard)
        return web.json_response({"accepted": len(user_ids)}, status=202)

    async def explorer_application_notify(request):
        """DM Explorer admins that a new host application has come in."""
        try:
            payload = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="Request body must be JSON")

        recipient_ids = payload.get("admin_discord_ids") or []
        if not isinstance(recipient_ids, list) or not recipient_ids:
            raise web.HTTPBadRequest(text="admin_discord_ids must be a non-empty list")

        applicant_name = payload.get("applicant_name") or "Someone"
        discord_handle = payload.get("discord_handle") or ""
        location = payload.get("location") or ""
        lgs_name = payload.get("lgs_name") or ""
        review_url = payload.get("review_url") or ""

        embed = discord.Embed(
            title="New Explorer Series Application",
            description=f"**{applicant_name}** applied to host an Explorer Series event.",
            color=discord.Color.green(),
        )
        if discord_handle:
            embed.add_field(name="Discord", value=discord_handle, inline=True)
        if location:
            embed.add_field(name="Location", value=location, inline=True)
        if lgs_name:
            embed.add_field(name="Local Game Store", value=lgs_name, inline=False)
        if review_url:
            embed.add_field(name="Review it", value=review_url, inline=False)

        results = []
        for raw_id in recipient_ids:
            try:
                admin_id = int(raw_id)
            except (TypeError, ValueError):
                # Google OAuth admins have non-snowflake ids and cannot be DMed.
                results.append({"user_id": str(raw_id), "sent": False,
                                "reason": "not_discord_id"})
                continue

            try:
                user = await bot.fetch_user(admin_id)
            except discord.NotFound:
                logger.warning("Explorer notify: no Discord user %s", admin_id)
                results.append({"user_id": str(raw_id), "sent": False,
                                "reason": "user_not_found"})
                continue

            try:
                await user.send(embed=embed)
                results.append({"user_id": str(raw_id), "sent": True})
            except discord.Forbidden:
                logger.warning("Explorer notify: cannot DM %s (DMs disabled)", admin_id)
                results.append({"user_id": str(raw_id), "sent": False,
                                "reason": "dms_disabled"})
            except discord.HTTPException as exc:
                logger.warning("Explorer notify: DM to %s failed: %s", admin_id, exc)
                results.append({"user_id": str(raw_id), "sent": False,
                                "reason": "http_error"})

        sent = sum(1 for r in results if r["sent"])
        logger.info(
            "Explorer notify: DMed %s of %s admins about %s's application",
            sent, len(results), applicant_name,
        )
        return web.json_response({"sent": sent, "results": results})

    async def pso_stream(request):
        """A player pressed "Stream to Summit" in their Play Sorcery Online game."""
        from services.pso_stream import start_stream

        try:
            payload = await request.json()
            user_id = int(payload.get("discord_id"))
        except (AttributeError, TypeError, ValueError):
            raise web.HTTPBadRequest(text="discord_id is required")
        guild, member = await _summit_member(bot, user_id)
        if not member or is_website_player(member):
            raise web.HTTPForbidden(text="Join the Summit Discord server to stream there")
        cog = bot.get_cog("PsoStreamCog")
        try:
            result = await start_stream(
                bot, guild, member, payload, getattr(cog, "created_rooms", None),
            )
        except LookupError as exc:
            raise web.HTTPConflict(text=str(exc))
        except discord.HTTPException as exc:
            logger.warning("PSO stream request for %s failed: %s", user_id, exc)
            raise web.HTTPConflict(text="Discord would not open the stream. Try again in a moment.")
        return web.json_response(result)

    app = web.Application(middlewares=[_authentication], client_max_size=16 * 1024)
    app.router.add_get("/users/{user_id}/status", status)
    app.router.add_post("/users/{user_id}/queues", join)
    app.router.add_delete("/users/{user_id}/queues", leave)
    app.router.add_post("/users/{user_id}/results/{result_id}/ack", acknowledge)
    app.router.add_post(
        "/matches/{guild_id}/{pairing_id}/results",
        report_result,
    )
    app.router.add_post("/standalone-results", standalone_result)
    app.router.add_post("/event-results", event_result)
    app.router.add_get("/voice", voice)
    app.router.add_post("/pso-match-notify", pso_match_notify)
    app.router.add_post("/match-correction-request", match_correction_request)
    app.router.add_post("/replay-forum-post", replay_forum_post)
    app.router.add_post("/bracket-match-notify", bracket_match_notify)
    app.router.add_post("/meta-report-notify", meta_report_notify)
    app.router.add_post("/meta-report-dm", meta_report_dm)
    app.router.add_post("/precon-refresh", precon_refresh)
    app.router.add_post("/pso-stream", pso_stream)
    app.router.add_post(
        "/explorer-application-notify", explorer_application_notify
    )
    runner = web.AppRunner(app)
    try:
        await runner.setup()
        host = os.getenv("MATCHMAKING_BOT_API_HOST", "127.0.0.1")
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise RuntimeError("MATCHMAKING_BOT_API_HOST must be loopback-only")
        port = int(os.getenv("MATCHMAKING_BOT_API_PORT", "8765"))
        await web.TCPSite(runner, host, port).start()
    except Exception as exc:
        logger.error(
            "Summit matchmaking bot API could not start; Discord bot will continue: %s",
            exc,
        )
        try:
            await runner.cleanup()
        except Exception:
            pass
        return None
    logger.info("Summit matchmaking bot API listening on %s:%s", host, port)
    return runner
