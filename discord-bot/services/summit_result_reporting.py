"""Idempotent Play Sorcery Online result delivery into Summit's match pipeline."""

import asyncio
import datetime
import json
import logging
import sqlite3

from cogs.lfg.helpers import correction_tip, outstanding_match_tip, scrub_urls
from cogs.lfg.persistent_confirm import (
    _execute_match_confirmation,
    load_match_card_for_pairing,
    run_followups_in_background,
)
from cogs.lfg.state import processed_matches, processed_matches_lock
from repositories.elo_repo import get_pairing_by_id, mark_pairing_reported
from repositories.limited_repo import (
    get_limited_pairing_by_id,
    mark_limited_pairing_reported,
)

import config
from repositories.no_contest_repo import award_already_done, record_no_contest
from repositories.tag_me_repo import send_with_tag_me
from utils.player_ids import is_summit_player_number


logger = logging.getLogger("discord_bot")

_result_lock = asyncio.Lock()
_VALID_OUTCOMES = {"decided", "no_contest", "conflict", "unknown"}

# The callback audit table lives in the same match_records.db the rest of
# the bot uses (elo_repo / elo_service open it CWD-relative), so pairings,
# match rows and callbacks always land in one file.
MATCH_RECORDS_DB = "match_records.db"
CALLBACK_TABLE = "sorcery_online_match_callbacks"
_CALLBACK_COLUMNS = (
    "id", "guild_id", "pairing_id", "queue_type", "outcome", "reporter_id",
    "winner_id", "loser_id", "match_id", "played_cards", "raw_players", "created_at",
)


# "Game not played" (no_contest) is refused this soon after a pairing. Players
# reported it ~30 s in when their opponent hadn't joined the room yet and
# re-queued, so someone who stepped away for a glass of water lost the game
# (Bagar'N, up to 30% of his games some days, 2026-12-25).
NO_CONTEST_GRACE_SECONDS = 120  # Bruce, 2026-12-25 (was 3 min in the first draft)


class NoContestTooEarly(Exception):
    """A "game not played" report arrived inside the grace after pairing."""

    def __init__(self, seconds_left, pairing):
        self.seconds_left = seconds_left
        self.pairing = pairing
        super().__init__(
            f"Game not played can't be reported until 2 minutes after pairing "
            f"({seconds_left}s left)"
        )


def no_contest_seconds_left(pairing, now=None):
    """Seconds until "game not played" can be reported for this pairing (0 once allowed).

    ``created_at`` is the bot's local time (datetime.now().isoformat()); an
    unreadable value never blocks the report.
    """
    created = pairing.get("created_at") if pairing else None
    if not created:
        return 0
    try:
        paired_at = datetime.datetime.fromisoformat(str(created))
    except ValueError:
        return 0
    if paired_at.tzinfo is not None:
        paired_at = paired_at.astimezone().replace(tzinfo=None)
    if now is None:
        now = datetime.datetime.now()
    elapsed = (now - paired_at).total_seconds()
    return max(0, int(-(-(NO_CONTEST_GRACE_SECONDS - elapsed) // 1)))


def _get_match_records_db():
    return MATCH_RECORDS_DB


def _ensure_callback_table():
    conn = sqlite3.connect(_get_match_records_db())
    try:
        existing = {
            row[1] for row in conn.execute(f"PRAGMA table_info({CALLBACK_TABLE})")
        }
        if existing and not {"played_cards", "raw_players"}.issubset(existing):
            # Earlier table shape (composite primary key, played_cards_json NOT NULL).
            # CREATE TABLE IF NOT EXISTS won't upgrade it, so keep the old rows
            # under a legacy name and start a fresh table.
            legacy = f"{CALLBACK_TABLE}_legacy"
            conn.execute(f"DROP TABLE IF EXISTS {legacy}")
            conn.execute(f"ALTER TABLE {CALLBACK_TABLE} RENAME TO {legacy}")
            logger.warning(
                "Migrated old %s schema to %s; new callbacks use the current schema",
                CALLBACK_TABLE, legacy,
            )
        conn.execute(f"""
            CREATE TABLE IF NOT EXISTS {CALLBACK_TABLE} (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                pairing_id INTEGER NOT NULL,
                queue_type TEXT NOT NULL,
                outcome TEXT NOT NULL,
                reporter_id INTEGER,
                winner_id INTEGER,
                loser_id INTEGER,
                match_id INTEGER,
                played_cards TEXT,
                raw_players TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.commit()
    finally:
        conn.close()


def _save_callback(guild_id, pairing_id, queue_type, outcome,
                   reporter_id, winner_id, loser_id, match_id,
                   played_cards, raw_players):
    """Append an audit row for a Play Sorcery Online callback.

    This is bookkeeping only. It must never turn an already-recorded match
    into an error response (SO would retry and see a confusing duplicate),
    so failures are logged and swallowed.
    """
    try:
        _ensure_callback_table()
        played_json = json.dumps(played_cards) if played_cards else None
        raw_json = json.dumps(raw_players) if raw_players else None
        logger.info(
            "SO _save_callback: pairing=%s outcome=%s match_id=%s "
            "played_cards_null=%s raw_players_null=%s",
            pairing_id, outcome, match_id,
            played_json is None, raw_json is None,
        )
        conn = sqlite3.connect(_get_match_records_db())
        try:
            conn.execute(
                f"""INSERT INTO {CALLBACK_TABLE}
                   (guild_id, pairing_id, queue_type, outcome,
                    reporter_id, winner_id, loser_id, match_id,
                    played_cards, raw_players)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    guild_id, pairing_id, queue_type, outcome,
                    reporter_id, winner_id, loser_id, match_id,
                    played_json, raw_json,
                ),
            )
            conn.commit()
        finally:
            conn.close()
    except sqlite3.Error:
        logger.error(
            "Could not store Play Sorcery Online callback audit row for pairing %s (%s)",
            pairing_id, outcome, exc_info=True,
        )


def _log_no_contest(pairing, queue_type, reporter_id, guild_id, reason=None, reason_note=None):
    """Save the no contest game; bookkeeping only, never fails the report."""
    try:
        record_no_contest(
            pairing, queue_type, reporter_id=reporter_id, guild_id=guild_id,
            reason=reason, reason_note=reason_note,
        )
    except Exception:
        logger.error(
            "Could not log no contest game for pairing %s", pairing.get("pairing_id"),
            exc_info=True,
        )


def _recorded_callback_match_id(guild_id, pairing_id, queue_type):
    """Return the match created by an earlier successful callback, if any."""
    try:
        _ensure_callback_table()
        conn = sqlite3.connect(_get_match_records_db())
        try:
            row = conn.execute(
                f"""SELECT match_id FROM {CALLBACK_TABLE}
                    WHERE guild_id = ? AND pairing_id = ? AND queue_type = ?
                      AND outcome = 'decided' AND match_id IS NOT NULL
                    ORDER BY id DESC LIMIT 1""",
                (guild_id, pairing_id, queue_type),
            ).fetchone()
            return int(row[0]) if row else None
        finally:
            conn.close()
    except sqlite3.Error:
        logger.error(
            "Could not check Play Sorcery Online callback state for pairing %s",
            pairing_id, exc_info=True,
        )
        return None


def _normalize_played_cards(players):
    """Extract played card names from SO player data.

    Returns a dict mapping discord_id -> list of card names, or None.
    """
    if not players:
        return None
    result = {}
    for p in players:
        discord_id = (
            p.get("discordId") or p.get("discord_id")
            or p.get("playerId") or p.get("player_id")
        )
        cards = p.get("playedCards") or p.get("played_cards") or []
        if discord_id and cards:
            names = []
            for c in cards:
                if isinstance(c, str):
                    names.append(c)
                elif isinstance(c, dict):
                    names.append(c.get("name") or c.get("card_name") or str(c))
            result[str(discord_id)] = names
    return result or None


class ApiFollowup:
    async def send(self, *_args, **_kwargs):
        return None


class ApiInteraction:
    def __init__(self, bot):
        self.client = bot
        self.followup = ApiFollowup()


def _minutes_since(created_at):
    try:
        started = datetime.datetime.fromisoformat(created_at)
        return max(0, int((datetime.datetime.now() - started).total_seconds() / 60))
    except (TypeError, ValueError):
        return 0


async def _display_name(bot, user_id):
    try:
        user = await bot.fetch_user(user_id)
        return user.global_name or user.display_name
    except Exception:
        return str(user_id)


async def _notify_sorcery_online_match_recorded(
    bot,
    *,
    match_id,
    match_type,
    winner_id,
    winner_name,
    loser_id,
    loser_name,
    played_on="Play Sorcery Online",
    note="",
):
    """Best-effort Discord delivery for a result reported outside Discord.

    Play Sorcery Online callbacks do not have a live Discord interaction, so the
    normal confirmation follow-up cannot reach either player. Send both
    players an explicit Summit Bot DM and fall back to the DM-disabled channel
    independently if either delivery fails.
    """
    labels = {
        "limited": "Limited",
        "ranked": "Ranked",
        "unranked": "Competitive Unranked",
        "dragonlord": "Dragonlord Only",
        "rumble": "Rumble",
        "points": "Rumble (Omens)",
        "testing": "Casual",
        "precon": "Precon (LM/FM)",
    }
    label = labels.get(match_type, str(match_type).capitalize())
    # Nobody clicked a button to produce this result, so both tips matter here:
    # the id to correct it with, and where to find buttons for another match.
    tips = f"\n\n{outstanding_match_tip()}\n{correction_tip(match_id, match_type)}"
    if note:
        tips = f"\n{note}{tips}"
    messages = (
        (
            winner_id,
            f"✅ **{label} Match Recorded** — You defeated **{loser_name}** on "
            f"{played_on}. **Match ID: #{match_id}**{tips}",
        ),
        (
            loser_id,
            f"✅ **{label} Match Recorded** — **{winner_name}** defeated you on "
            f"{played_on}. **Match ID: #{match_id}**{tips}",
        ),
    )

    for user_id, message in messages:
        if is_summit_player_number(user_id):
            continue  # a website-only player: no Discord account to tell
        try:
            user = await bot.fetch_user(user_id)
            await user.send(message)
            logger.info(
                "Sent Play Sorcery Online match result DM to %s for match %s",
                user_id, match_id,
            )
            continue
        except Exception as exc:
            logger.warning(
                "Could not DM Play Sorcery Online match result to %s: %s",
                user_id, exc,
            )

        fallback_channel = bot.get_channel(config.DM_DISABLED_CHANNEL_ID)
        if fallback_channel:
            try:
                await send_with_tag_me(fallback_channel, scrub_urls(f"<@{user_id}> {message}"))
            except Exception as exc:
                logger.error(
                    "Could not send Play Sorcery Online match result fallback for %s: %s",
                    user_id, exc,
                )


async def record_sorcery_online_result(
    bot,
    *,
    guild_id,
    pairing_id,
    queue_type,
    outcome="decided",
    reporter_id=None,
    winner_id=None,
    loser_id=None,
    winner_went_first=None,
    players=None,
    no_contest_reason=None,
    no_contest_note=None,
):
    """Record one authoritative pairing result, returning duplicate success on retries."""
    logger.info(
        "SO record_sorcery_online_result called: guild=%s pairing=%s queue=%s outcome=%s "
        "reporter=%s winner=%s loser=%s players_type=%s players_len=%s",
        guild_id, pairing_id, queue_type, outcome,
        reporter_id, winner_id, loser_id,
        type(players).__name__ if players else None,
        len(players) if isinstance(players, (list, dict)) else None,
    )
    if players:
        logger.info("SO players raw data: %s", json.dumps(players, default=str)[:2000])
    async with _result_lock:
        is_limited = queue_type == "limited"
        pairing = (
            get_limited_pairing_by_id(guild_id, pairing_id)
            if is_limited
            else get_pairing_by_id(guild_id, pairing_id)
        )
        if not pairing:
            raise LookupError("Pairing not found")
        stored_type = "limited" if is_limited else pairing.get("match_type") or "ranked"
        if stored_type != queue_type:
            raise ValueError("Queue type does not match this pairing")
        if outcome not in _VALID_OUTCOMES:
            raise ValueError("Invalid Play Sorcery Online outcome")

        played_cards = _normalize_played_cards(players)
        logger.info(
            "SO pairing %s: played_cards normalized=%s",
            pairing_id,
            json.dumps(played_cards, default=str)[:1000] if played_cards else None,
        )

        # --- Non-decided outcomes (no_contest, unknown, conflict) ---
        if outcome != "decided":
            logger.info(
                "SO callback outcome=%s for pairing %s (guild %s, type %s)",
                outcome, pairing_id, guild_id, queue_type,
            )
            # Only close the pairing for no_contest (both players agreed no game).
            # Leave unknown/conflict pairings active so players can still report
            # via the Discord Report button or a later decided callback.
            if outcome == "no_contest":
                if pairing.get("status") == "active":
                    seconds_left = no_contest_seconds_left(pairing)
                    if seconds_left > 0:
                        logger.info(
                            "SO no_contest for pairing %s refused: %ss left of the "
                            "%ss grace (reporter %s)",
                            pairing_id, seconds_left, NO_CONTEST_GRACE_SECONDS, reporter_id,
                        )
                        raise NoContestTooEarly(seconds_left, pairing)
                p1 = int(pairing["player1_id"])
                p2 = int(pairing["player2_id"])
                mark_reported = (
                    mark_limited_pairing_reported if is_limited else mark_pairing_reported
                )
                mark_reported(int(guild_id), p1, p2, pairing_id=int(pairing_id))
                if pairing.get("status") == "active":
                    # Log it so it shows on both players' Match History (never rated)
                    _log_no_contest(
                        pairing, queue_type, reporter_id, guild_id,
                        reason=no_contest_reason, reason_note=no_contest_note,
                    )

            _save_callback(
                guild_id, pairing_id, queue_type, outcome,
                reporter_id, winner_id, loser_id, None,
                played_cards, players,
            )
            return {"recorded": False, "duplicate": False, "match_id": None, "outcome": outcome}

        # --- Decided outcome: record the match ---
        if not reporter_id or not winner_id or not loser_id:
            raise ValueError("decided outcome requires reporter_id, winner_id, and loser_id")

        reporter_id = int(reporter_id)
        winner_id = int(winner_id)
        loser_id = int(loser_id)

        participants = {int(pairing["player1_id"]), int(pairing["player2_id"])}
        if {winner_id, loser_id} != participants:
            raise ValueError("Result players do not match this pairing")
        if pairing.get("status") != "active":
            existing_match_id = _recorded_callback_match_id(
                guild_id, pairing_id, queue_type,
            )
            if existing_match_id is not None:
                return {
                    "recorded": False,
                    "duplicate": True,
                    "match_id": existing_match_id,
                }
            # Pairing was closed via Discord (not via a PSO callback), so
            # there is no callback audit row.  Return a duplicate-style
            # response so PSO stops retrying instead of looping on 500/503.
            logger.info(
                "SO pairing %s already closed via Discord — returning duplicate to stop retries",
                pairing_id,
            )
            return {
                "recorded": False,
                "duplicate": True,
                "match_id": None,
            }

        card = load_match_card_for_pairing(pairing_id, stored_type) or {}
        names = {
            int(card.get("player1_id", 0)): card.get("player1_global"),
            int(card.get("player2_id", 0)): card.get("player2_global"),
        }
        winner_global = names.get(winner_id) or await _display_name(bot, winner_id)
        loser_global = names.get(loser_id) or await _display_name(bot, loser_id)
        pso_deck_urls = {}
        pso_precons = {}
        if players:
            for p in players:
                pid = str(
                    p.get("player_id") or p.get("discord_id") or p.get("discordId")
                    or p.get("discordUserId") or ""
                )
                if pid.isdigit() and p.get("precon"):
                    pso_precons[int(pid)] = p.get("precon")
            for p in players:
                pid = str(
                    p.get("player_id") or p.get("discord_id") or ""
                )
                url = p.get("deck_url") or p.get("deckUrl") or ""
                if pid and url:
                    pso_deck_urls[int(pid)] = url
        decks = {
            int(pairing["player1_id"]): pairing.get("player1_deck_url") or pso_deck_urls.get(int(pairing["player1_id"])),
            int(pairing["player2_id"]): pairing.get("player2_deck_url") or pso_deck_urls.get(int(pairing["player2_id"])),
        }
        runs = {
            int(pairing["player1_id"]): pairing.get("player1_run_id", 0),
            int(pairing["player2_id"]): pairing.get("player2_run_id", 0),
        }
        opponent_id = loser_id if reporter_id == winner_id else winner_id
        if winner_went_first is None:
            first_player = None
        else:
            reporter_went_first = bool(winner_went_first) == (reporter_id == winner_id)
            first_player = "y" if reporter_went_first else "n"
        data = {
            "reporter_id": reporter_id,
            "opponent_id": opponent_id,
            "winner_id": winner_id,
            "winner_global": winner_global,
            "loser_id": loser_id,
            "loser_global": loser_global,
            "reporter_global": winner_global if reporter_id == winner_id else loser_global,
            "opponent_global": loser_global if reporter_id == winner_id else winner_global,
            "match_start_time": card.get("match_start_time"),
            "first_player": first_player,
            "match_time": _minutes_since(pairing.get("created_at")),
            "match_comment": "Automatically reported by Play Sorcery Online",
            "winner_deck_url": decks.get(winner_id),
            "loser_deck_url": decks.get(loser_id),
            "ladder_info": card.get("ladder_info") or {},
            "match_type": stored_type,
            "guild_id": int(guild_id),
            "winner_run_id": runs.get(winner_id, 0),
            "loser_run_id": runs.get(loser_id, 0),
            "pairing_id": int(pairing_id),
            "notify_reporter": False,
        }
        if stored_type == "precon":
            # The pairing knows which precon each player was given; PSO may say so too
            data["winner_precon"] = pso_precons.get(winner_id)
            data["loser_precon"] = pso_precons.get(loser_id)
        match_key = f"pairing:{stored_type}:{pairing_id}"
        try:
            match_id = await _execute_match_confirmation(
                ApiInteraction(bot),
                0,
                data,
                interaction_valid=False,
                background_followups=True,
            )
        except Exception:
            async with processed_matches_lock:
                processed_matches.pop(match_key, None)
            raise
        if match_id is None:
            refreshed = (
                get_limited_pairing_by_id(guild_id, pairing_id)
                if is_limited
                else get_pairing_by_id(guild_id, pairing_id)
            )
            if refreshed and refreshed.get("status") != "active":
                existing_match_id = _recorded_callback_match_id(
                    guild_id, pairing_id, queue_type,
                )
                if existing_match_id is not None:
                    return {
                        "recorded": False,
                        "duplicate": True,
                        "match_id": existing_match_id,
                    }
            async with processed_matches_lock:
                processed_matches.pop(match_key, None)
            raise RuntimeError("Match result could not be recorded")

        _save_callback(
            guild_id, pairing_id, queue_type, outcome,
            reporter_id, winner_id, loser_id, match_id,
            played_cards, players,
        )
        # Reply to Play Sorcery Online now; the players' DMs follow.
        run_followups_in_background(
            lambda: _notify_sorcery_online_match_recorded(
                bot,
                match_id=match_id,
                match_type=stored_type,
                winner_id=winner_id,
                winner_name=winner_global,
                loser_id=loser_id,
                loser_name=loser_global,
            ),
            f"match #{match_id} DMs",
        )
        return {"recorded": True, "duplicate": False, "match_id": match_id}


def _standalone_match_id(report_key):
    """The match an earlier delivery of this standalone report created, if any."""
    try:
        _ensure_callback_table()
        conn = sqlite3.connect(_get_match_records_db())
        try:
            rows = conn.execute(
                f"""SELECT match_id FROM {CALLBACK_TABLE}
                    WHERE guild_id = 0 AND pairing_id = ? AND queue_type = 'ranked'
                      AND outcome = 'decided' AND match_id IS NOT NULL
                    ORDER BY id DESC""",
                (int(report_key),),
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        logger.error("Could not check standalone report %s", report_key, exc_info=True)
        return None
    for (match_id,) in rows:
        # Older rows for web-recorded games carry ids like "web_12"
        try:
            return int(match_id)
        except (TypeError, ValueError):
            continue
    return None


async def record_standalone_result(
    bot,
    *,
    report_key,
    winner_id,
    loser_id,
    winner_name,
    loser_name,
    winner_deck_url=None,
    loser_deck_url=None,
    winner_went_first=None,
    match_time=0,
    match_comment="",
    played_cards=None,
    played_on="Play Sorcery Online",
    winner_avatar=None,
    loser_avatar=None,
):
    """Record a ranked game that had no Summit pairing.

    Play Sorcery Online ranked games and ranked games reported on the
    website both come here; ``played_on`` names where for the players' DMs.

    The website holds these reports for 24 hours so the loser can dispute,
    then hands them here. They are recorded exactly like a queued ranked
    game: match history, season and avatar ratings, the leaderboard. The
    players may be Discord accounts or website-only Summit player numbers.

    ``report_key`` is the website's confirmation id; a repeat delivery of
    the same key answers with the match it already created.

    ``winner_avatar`` / ``loser_avatar`` are the avatars the reporting
    platform named (Four Cores sends them). In an Avatar-mode season they
    win over reading the deck links; in player mode they are ignored.
    """
    report_key = int(report_key)
    winner_id = int(winner_id)
    loser_id = int(loser_id)
    if winner_id == loser_id:
        raise ValueError("winner_id and loser_id must be different")

    async with _result_lock:
        existing = _standalone_match_id(report_key)
        if existing is not None:
            return {"recorded": False, "duplicate": True, "match_id": existing}

        if winner_went_first is None:
            first_player = None
        else:
            first_player = "y" if bool(winner_went_first) else "n"
        data = {
            "reporter_id": winner_id,
            "opponent_id": loser_id,
            "winner_id": winner_id,
            "winner_global": winner_name or str(winner_id),
            "loser_id": loser_id,
            "loser_global": loser_name or str(loser_id),
            "reporter_global": winner_name or str(winner_id),
            "opponent_global": loser_name or str(loser_id),
            "first_player": first_player,
            "match_time": int(match_time or 0),
            "match_comment": match_comment or "Reported by Play Sorcery Online",
            "winner_deck_url": winner_deck_url,
            "loser_deck_url": loser_deck_url,
            "match_type": "ranked",
            "guild_id": None,
            "pairing_id": None,
            "notify_reporter": False,
            "dedupe_key": f"standalone:{report_key}",
            "winner_avatar": str(winner_avatar).strip() if winner_avatar else None,
            "loser_avatar": str(loser_avatar).strip() if loser_avatar else None,
        }
        match_id = await _execute_match_confirmation(
            ApiInteraction(bot), 0, data, interaction_valid=False,
            background_followups=True,
        )
        if match_id is None:
            async with processed_matches_lock:
                processed_matches.pop(data["dedupe_key"], None)
            raise RuntimeError("Match result could not be recorded")

        _save_callback(
            0, report_key, "ranked", "decided",
            winner_id, winner_id, loser_id, match_id,
            played_cards, None,
        )

    # Reply now; the players' DMs follow.
    run_followups_in_background(
        lambda: _notify_sorcery_online_match_recorded(
            bot,
            match_id=match_id,
            match_type="ranked",
            winner_id=winner_id,
            winner_name=data["winner_global"],
            loser_id=loser_id,
            loser_name=data["loser_global"],
            played_on=played_on,
        ),
        f"match #{match_id} DMs",
    )
    return {"recorded": True, "duplicate": False, "match_id": match_id}


def _minutes_between(start, end):
    try:
        a = datetime.datetime.fromisoformat(str(start).replace(" ", "T"))
        b = datetime.datetime.fromisoformat(str(end).replace(" ", "T"))
        return max(0, int((b - a).total_seconds() / 60))
    except (TypeError, ValueError):
        return 0


async def record_no_contest_winner(bot, award):
    """Record a no contest game with the winner an admin picked on the website.

    ``award`` is a row from ``no_contest_repo.get_pending_awards``: the pick
    plus its no contest game. The game goes through the same pipeline as a
    Play Sorcery Online decided result for that pairing (same queue type,
    decks, Limited runs, precons), so it is rated and counted like any other
    game of that queue. Both players get a DM saying a moderator picked the
    winner. Returns the new match id.
    """
    no_contest_id = int(award["no_contest_id"])
    winner_id = int(award["winner_id"])
    loser_id = int(award["loser_id"])
    if {str(winner_id), str(loser_id)} != {str(award["player1_id"]), str(award["player2_id"])}:
        raise ValueError("Winner and loser are not the two players of this game")
    queue_type = award["queue_type"] or "ranked"
    is_limited = queue_type == "limited"
    pairing_id = int(award["pairing_id"])
    guild_id = award.get("guild_id") or getattr(config, "GUILD_ID", None)

    async with _result_lock:
        done = award_already_done(no_contest_id)
        if done is not None:
            raise ValueError(f"A winner was already picked for this game (match #{done})")
        pairing = (
            get_limited_pairing_by_id(guild_id, pairing_id)
            if is_limited
            else get_pairing_by_id(guild_id, pairing_id)
        ) or {}
        stored_type = "limited" if is_limited else pairing.get("match_type") or queue_type
        try:
            card = load_match_card_for_pairing(pairing_id, stored_type) or {}
        except sqlite3.Error:
            card = {}  # names and ladder info only; the game records without them
        names = {
            int(card.get("player1_id", 0) or 0): card.get("player1_global"),
            int(card.get("player2_id", 0) or 0): card.get("player2_global"),
        }
        winner_global = names.get(winner_id) or await _display_name(bot, winner_id)
        loser_global = names.get(loser_id) or await _display_name(bot, loser_id)
        p1 = int(award["player1_id"])
        decks = {
            p1: pairing.get("player1_deck_url"),
            int(award["player2_id"]): pairing.get("player2_deck_url"),
        }
        runs = {
            p1: pairing.get("player1_run_id", 0),
            int(award["player2_id"]): pairing.get("player2_run_id", 0),
        }
        by = award.get("requested_by_name") or "an admin"
        data = {
            "reporter_id": winner_id,
            "opponent_id": loser_id,
            "winner_id": winner_id,
            "winner_global": winner_global,
            "loser_id": loser_id,
            "loser_global": loser_global,
            "reporter_global": winner_global,
            "opponent_global": loser_global,
            "first_player": None,
            "match_time": _minutes_between(award.get("paired_at"), award.get("reported_at")),
            "match_comment": f"No contest game, winner picked by {by} (Mod Tools)",
            "winner_deck_url": decks.get(winner_id),
            "loser_deck_url": decks.get(loser_id),
            "ladder_info": card.get("ladder_info") or {},
            "match_type": stored_type,
            "guild_id": int(guild_id) if guild_id else None,
            "winner_run_id": runs.get(winner_id, 0),
            "loser_run_id": runs.get(loser_id, 0),
            "pairing_id": pairing_id,
            "notify_reporter": False,
            "dedupe_key": f"no_contest:{no_contest_id}",
        }
        match_id = await _execute_match_confirmation(
            ApiInteraction(bot), 0, data, interaction_valid=False,
            background_followups=True,
        )
        if match_id is None:
            async with processed_matches_lock:
                processed_matches.pop(data["dedupe_key"], None)
            raise RuntimeError("Match result could not be recorded")

    # Reply to the website now; the players' DMs follow.
    run_followups_in_background(
        lambda: _notify_sorcery_online_match_recorded(
            bot,
            match_id=match_id,
            match_type=stored_type,
            winner_id=winner_id,
            winner_name=winner_global,
            loser_id=loser_id,
            loser_name=loser_global,
            note=(
                "This game was reported as a no contest. A Summit moderator reviewed it "
                "and picked the winner."
            ),
        ),
        f"match #{match_id} DMs",
    )
    return {"match_id": match_id, "winner_name": winner_global, "loser_name": loser_global}
