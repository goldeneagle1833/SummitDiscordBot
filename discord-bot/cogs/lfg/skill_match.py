"""Opt-in skill-based matchmaking for the Ranked and Casual queues ("Skill matching" setting).

When either player in a possible Ranked or Casual pairing has turned Skill matching on,
the pair is only made if their ratings are within an allowed gap. The gap
starts at the player's starting range and widens by ``WIDEN_STEP`` every
``WIDEN_EVERY_SECONDS`` the longer-waiting of the two has been in the queue,
up to their max range. Players pick both on their profile Queue Settings
(default 120 up to 400, Bruce's original pick). When both players turned it
on, the pair has to fit both players' ranges. A replay of two weeks
of real queue joins (Nov 8-22, 2026) with a similar rule had most players
waiting about 20 seconds longer, the top and bottom of the ladder 1.5-2 minutes.

The rating used is the one the game would be played for: in Ranked, the
player's season rating on the avatar they queued with in Avatar mode,
otherwise their season rating. Casual games aren't rated, so Casual uses the
player's season rating. Players with no games yet count as the starting rating.

Matching normally happens only when someone joins, so as gaps widen two
waiting players can become a fair pair with nobody new joining. The sweep at
the bottom of this file (run from the LFG cog's 5-second loop) finds those
players and runs the normal join flow for them again.
"""

import datetime
import logging
import sqlite3
import time

from cogs.lfg.state import lfg_queue, lfg_queue_lock, matching_web_users, rejoining_users
from cogs.lfg.queue_waits import wait_start

logger = logging.getLogger("discord_bot")

# Ranked, Competitive Unranked, and Casual (queue type "testing")
SKILL_QUEUES = ("ranked", "unranked", "testing")
START_GAP = 120
WIDEN_STEP = 10
WIDEN_EVERY_SECONDS = 10
MAX_GAP = 400


def allowed_gap(waited_seconds: float, start_gap: int = START_GAP, max_gap: int = MAX_GAP) -> int:
    """Largest rating gap allowed after waiting this long, for one player's range."""
    steps = int(max(0.0, waited_seconds) // WIDEN_EVERY_SECONDS)
    return min(max_gap, start_gap + WIDEN_STEP * steps)


def queue_rating(user_id, avatar=None, event=None, elo_db="elo.db"):
    """The season rating this player's Ranked game would count for, or None if unreadable."""
    try:
        from services.glicko2_season import get_event, is_glicko2, load_avatar, load_player
        from services.avatar_mode import is_avatar_mode

        conn = sqlite3.connect(elo_db)
        try:
            event = event or get_event(conn)
            glicko = is_glicko2(event)
            if avatar and event and is_avatar_mode(event):
                if glicko:
                    return int(round(load_avatar(conn, event["event_id"], user_id, avatar).rating))
                from repositories.avatar_elo_repo import get_avatar_event_elo

                return int(get_avatar_event_elo(event["event_id"], user_id, avatar))
            if glicko:
                return int(round(load_player(conn, user_id).rating))
        finally:
            conn.close()
        from repositories.elo_repo import get_user_event_elo

        return int(get_user_event_elo(user_id))
    except Exception as e:
        logger.warning(f"Skill matching: could not read rating for {user_id}: {e}")
        return None


class SkillGate:
    """Decides, for one queue check, which waiting players the joiner may pair with.

    Built once per ``check_if_someone_is_lfg`` call so the opt-in list and
    ratings are each read once.
    """

    def __init__(self, joiner_id, joiner_avatar, joiner_since, candidates, now,
                 rating_fn=None, opted_fn=None, ranges_fn=None):
        self.joiner_id = joiner_id
        self.joiner_avatar = joiner_avatar
        self.joiner_since = joiner_since or now
        self.now = now
        self._rating_fn = rating_fn or queue_rating
        self._ratings = {}
        try:
            if opted_fn is None:
                from repositories.skill_match_repo import skill_match_ids

                opted_fn = skill_match_ids
            self.opted = opted_fn([joiner_id, *candidates])
        except Exception as e:
            logger.warning(f"Skill matching: could not read settings, matching as usual: {e}")
            self.opted = set()
        self.ranges = {}
        if self.opted:
            try:
                if ranges_fn is None:
                    from repositories.skill_match_repo import skill_match_ranges

                    ranges_fn = skill_match_ranges
                self.ranges = ranges_fn(list(self.opted))
            except Exception as e:
                logger.warning(f"Skill matching: could not read ranges, using the default: {e}")

    def allowed_for(self, user_id, waited):
        """Gap this opted-in player accepts after ``waited`` seconds (their own range)."""
        start, top = self.ranges.get(user_id, (START_GAP, MAX_GAP))
        return allowed_gap(waited, start, top)

    def _rating(self, user_id, avatar):
        key = (user_id, avatar)
        if key not in self._ratings:
            self._ratings[key] = self._rating_fn(user_id, avatar)
        return self._ratings[key]

    def check(self, user_id, entry):
        """(ok, gap, allowed). ok is True when this pair may be made."""
        if self.joiner_id not in self.opted and user_id not in self.opted:
            return True, None, None
        mine = self._rating(self.joiner_id, self.joiner_avatar)
        theirs = self._rating(user_id, entry.get("avatar"))
        if mine is None or theirs is None:
            return True, None, None  # unreadable: never block a game on a read error
        waited = max(
            (self.now - self.joiner_since).total_seconds(),
            (self.now - (entry.get("queued_since") or entry["timestamp"])).total_seconds(),
        )
        gap = abs(mine - theirs)
        # Every player in the pair who turned it on must accept the gap
        allowed = min(
            self.allowed_for(uid, waited) for uid in (self.joiner_id, user_id) if uid in self.opted
        )
        return gap <= allowed, gap, allowed


def build_gate(lfg_cog_queue, joiner_id, queue_type, now, joiner_avatar=None, joiner_since=None, **kw):
    """A SkillGate for a Ranked or Casual check, or None for other queues.

    When the joiner is still in the queue (a sweep re-checking a waiting
    player) their own entry gives their join time and avatar.
    """
    if queue_type not in SKILL_QUEUES:
        return None
    own = lfg_cog_queue.get(joiner_id, {}).get("queues", {}).get(queue_type)
    if own:
        joiner_since = joiner_since or own.get("queued_since") or own.get("timestamp")
        joiner_avatar = joiner_avatar or own.get("avatar")
    candidates = [
        uid for uid, data in lfg_cog_queue.items()
        if uid != joiner_id and queue_type in data.get("queues", {})
    ]
    if not candidates:
        return None
    return SkillGate(joiner_id, joiner_avatar, joiner_since, candidates, now, **kw)


# --- Sweep: pair waiting players once their gap has widened enough ---------


class _Ctx:
    def __init__(self, user_id):
        self.author = type("Author", (), {"id": user_id})()


def skill_players_ready(lfg_cog, now=None):
    """(user_id, queue_type, entry) for waiting Skill-matching players who now have a fair partner.

    Takes each such player out of that queue; the caller re-joins them.
    Call with ``lfg_queue_lock`` held.
    """
    from cogs.lfg.voice import (
        DEFAULT_VOICE,
        entry_voice_flexible,
        holding_for_voice,
        normalize_voice_preference,
    )
    from repositories.skill_match_repo import skill_match_ids

    now = now or datetime.datetime.now()
    in_skill_queue = [
        uid for uid, data in lfg_queue.items()
        if uid not in matching_web_users and any(q in data.get("queues", {}) for q in SKILL_QUEUES)
    ]
    if len(in_skill_queue) < 2:
        return []
    try:
        opted = skill_match_ids(in_skill_queue)
    except Exception as e:
        logger.warning(f"Skill matching sweep: could not read settings: {e}")
        return []
    ready = []
    taken = set()  # a pair takes both players out of every queue
    for queue_type in SKILL_QUEUES:
        waiting = {
            uid: lfg_queue[uid]["queues"][queue_type]
            for uid in in_skill_queue
            if uid in lfg_queue and queue_type in lfg_queue[uid].get("queues", {})
        }
        for uid in sorted((u for u in opted if u in waiting), key=lambda u: waiting[u]["timestamp"]):
            entry = waiting[uid]
            if uid in taken or entry.get("ladder_info"):
                continue
            if (now - entry["timestamp"]).total_seconds() >= entry["timeframe"] * 60:
                continue
            voice = normalize_voice_preference(entry.get("voice")) or DEFAULT_VOICE
            flexible = entry_voice_flexible(entry)
            partner = lfg_cog.check_if_someone_is_lfg(
                _Ctx(uid), queue_type, voice=voice, voice_flexible=flexible,
                voice_hold=holding_for_voice(voice, flexible, entry["timestamp"], now),
            )
            if partner is None or partner in taken:
                continue
            taken.update({uid, partner})
            user_data = lfg_queue.get(uid, {})
            user_data.get("queues", {}).pop(queue_type, None)
            if not user_data.get("queues"):
                lfg_queue.pop(uid, None)
            ready.append((uid, queue_type, dict(entry)))
    return ready


async def release_skill_waits(bot):
    """Pair waiting Skill-matching players whose widened gap now fits someone in queue."""
    lfg_cog = bot.get_cog("LFGCog")
    if not lfg_cog:
        return
    now = datetime.datetime.now()
    async with lfg_queue_lock:
        # Taken out of the queue now: a re-join below is dropped if the player
        # gets paired some other way before it runs (see _process_queue_join).
        taken_at = time.monotonic()
        lfg_cog.clean_expired_lfg()
        ready = skill_players_ready(lfg_cog, now)
        rejoining_users.update((user_id, queue_type) for user_id, queue_type, _entry in ready)
    if not ready:
        return

    import config

    guild = bot.get_guild(config.GUILD_ID)
    try:
        await _rejoin_ready(bot, guild, ready, now, taken_at)
    finally:
        for user_id, queue_type, _entry in ready:
            if rejoining_users.get(user_id) == queue_type:
                rejoining_users.pop(user_id, None)


async def _rejoin_ready(bot, guild, ready, now, taken_at):
    """Run the normal join flow again for each player the sweep took out."""
    from cogs.lfg.queue import _process_queue_join
    from cogs.lfg.voice import DEFAULT_VOICE, entry_voice_flexible, holding_for_voice, normalize_voice_preference
    from cogs.lfg.voice_hold import (
        MIN_REJOIN_MINUTES,
        _DirectMessageFollowup,
        _HoldInteraction,
        _minutes_left,
    )
    from services.matchmaking_api import WebsiteInteraction
    from utils.website_player import queue_member

    for user_id, queue_type, entry in ready:
        # A Discord member, or a stand-in for a website-only player
        member = await queue_member(bot, guild, user_id)
        if member is None:
            continue
        origin = entry.get("origin", "discord")
        interaction = (
            WebsiteInteraction(bot, member, guild) if origin == "sorcery_online"
            else _HoldInteraction(bot, member, guild, _DirectMessageFollowup(member))
        )
        voice = normalize_voice_preference(entry.get("voice")) or DEFAULT_VOICE
        flexible = entry_voice_flexible(entry)
        minutes = max(MIN_REJOIN_MINUTES, round(_minutes_left(entry, now)))
        logger.info(f"Skill matching: range widened for {user_id} in {queue_type}; pairing")
        try:
            await _process_queue_join(
                bot,
                interaction,
                queue_type,
                minutes,
                entry.get("deck_url"),
                origin=origin,
                voice=voice,
                voice_flexible=flexible,
                voice_hold=holding_for_voice(voice, flexible, entry["timestamp"], now),
                alert_avatar=entry.get("alert_avatar", False),
                deck_avatar=entry.get("deck_avatar"),
                queued_since=entry.get("queued_since") or entry["timestamp"],
                wait_since=wait_start(entry),
                requested_at=taken_at,
            )
        except Exception as e:
            logger.error(f"Skill matching: re-join failed for {user_id}: {e}", exc_info=True)
