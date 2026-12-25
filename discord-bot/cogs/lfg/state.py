"""Shared mutable state for the LFG system.

All module-level state is centralized here so it can be imported
by any submodule without circular dependencies.
"""

import asyncio
import time

# In-memory LFG queue - players can be in multiple queues simultaneously
# user_id: {
#     "queues": {
#         "ranked": {"timestamp", "timeframe", "deck_url", "ladder_info" (optional)},
#         "testing": {"timestamp", "timeframe", "deck_url"},
#         "limited": {"timestamp", "timeframe", "deck_url", "run_id"},
#         "rumble": {"timestamp", "timeframe", "deck_url"},
#     }
# }
# When a player is matched, they are removed from ALL queues.
lfg_queue = {}

# Lock to prevent race conditions when accessing the queue
lfg_queue_lock = asyncio.Lock()

# Website-origin matches remain pollable for 30 minutes or until acknowledged.
# user_id: {"id", "queue_type", "opponent_name", "matched_at", "game_url", "expires_at"}
pending_web_matches = {}
# Website players whose queue entry has been consumed while provisioning/messages finish.
matching_web_users = {}

# When each player was last paired (time.monotonic()). A join that was already on
# its way before that pairing (a doubled Play Sorcery Online request, or a bot
# re-join that ran after the player had been paired another way) is dropped
# instead of queuing the player a second time, which made two games at once
# (Paladin_of_Io, 2026-12-18). Only touched with lfg_queue_lock held.
last_paired_at = {}
_PAIRED_KEEP_SECONDS = 3600

# Players a bot sweep (voice hold, Skill matching, no-voice offer) took out of the
# queue to re-join them: user_id -> queue type. Still shown as queued on Play
# Sorcery Online meanwhile.
rejoining_users = {}


def mark_paired(*user_ids):
    """Record that these players were just paired. Call with lfg_queue_lock held."""
    now = time.monotonic()
    for user_id, paired_at in list(last_paired_at.items()):
        if now - paired_at > _PAIRED_KEEP_SECONDS:
            last_paired_at.pop(user_id, None)
    for user_id in user_ids:
        if user_id is not None:
            last_paired_at[user_id] = now


# A brand-new join this soon after a pairing is refused too. No game is over
# this fast, so such a join is a leftover (Play Sorcery Online sending the join
# again, or the player tapping Queue again while the match was being set up),
# and queuing it paired the player into a second game at once (fefo, Unranked,
# 2026-12-24).
REPAIR_COOLDOWN_SECONDS = 120


def seconds_until_can_pair_again(user_id, now=None):
    """Seconds left before a player paired moments ago can join a queue again (0 if they can)."""
    paired_at = last_paired_at.get(user_id)
    if paired_at is None:
        return 0
    if now is None:
        now = time.monotonic()
    return max(0, int(round(paired_at + REPAIR_COOLDOWN_SECONDS - now)))


# Players with a Play Sorcery Online table still open from a pairing:
# user_id -> {"guild_id", "pairing_id", "queue_type", "opened_at" (time.monotonic())}.
# A join is refused until PSO reports that table (any outcome, even "unknown"),
# the pairing is reported another way, or an hour has passed (an abandoned
# table PSO never reports). fefo re-queued 72 s into his game on 2026-12-24
# because the status reply showed him idle.
open_tables = {}
OPEN_TABLE_MAX_SECONDS = 3600


def note_open_table(guild_id, pairing_id, queue_type, user_ids):
    """Remember that these players have a PSO table open for this pairing."""
    now = time.monotonic()
    for user_id in user_ids:
        if user_id is not None:
            open_tables[user_id] = {
                "guild_id": guild_id, "pairing_id": pairing_id,
                "queue_type": queue_type, "opened_at": now,
            }


def close_open_table(pairing_id):
    """PSO reported this pairing's table (or it was reported another way)."""
    for user_id, table in list(open_tables.items()):
        if str(table["pairing_id"]) == str(pairing_id):
            open_tables.pop(user_id, None)


def open_table_for(user_id, now=None):
    """The player's open PSO table, or None (tables older than an hour are dropped).

    A table held by an early "game not played" report (see hold_open_table)
    ends when its hold does.
    """
    table = open_tables.get(user_id)
    if table is None:
        return None
    if now is None:
        now = time.monotonic()
    if now - table["opened_at"] > OPEN_TABLE_MAX_SECONDS:
        open_tables.pop(user_id, None)
        return None
    held_until = table.get("held_until")
    if held_until is not None and now >= held_until:
        open_tables.pop(user_id, None)
        return None
    return table


def hold_open_table(guild_id, pairing_id, queue_type, user_ids, seconds, now=None):
    """Keep these players out of the queue for ``seconds`` more.

    Used when Play Sorcery Online reports "game not played" before the
    3-minute grace is up: the report is refused, and the player who sent it
    can't re-queue until the grace ends, so their opponent still has time to
    join the room (Bagar'N, 2026-12-25).
    """
    if now is None:
        now = time.monotonic()
    for user_id in user_ids:
        if user_id is not None:
            open_tables[user_id] = {
                "guild_id": guild_id, "pairing_id": pairing_id,
                "queue_type": queue_type, "opened_at": now,
                "held_until": now + max(0, seconds),
            }


def seconds_left_on_hold(user_id, now=None):
    """Seconds left on an early "game not played" hold (0 if none)."""
    table = open_table_for(user_id, now)
    if not table or table.get("held_until") is None:
        return 0
    if now is None:
        now = time.monotonic()
    return max(0, int(round(table["held_until"] - now)))


def forget_paired(*user_ids):
    """Undo mark_paired for a pairing that failed, so the players can join again at once."""
    for user_id in user_ids:
        last_paired_at.pop(user_id, None)


def paired_since(user_id, since):
    """Whether this player was paired at or after ``since`` (a time.monotonic() value)."""
    paired_at = last_paired_at.get(user_id)
    return paired_at is not None and paired_at >= since


# Lock to prevent concurrent update_lfg_status calls (avoids duplicate messages)
lfg_status_lock = asyncio.Lock()

# Track pending match reports awaiting confirmation
# Key: (reporter_id, opponent_id), Value: match report data
pending_match_reports = {}

# Track processed matches to prevent double reporting
# Key: frozenset({player1_id, player2_id}), Value: timestamp
processed_matches = {}

# Lock to prevent race conditions when checking/recording processed matches
processed_matches_lock = asyncio.Lock()

# Store the persistent status message ID
lfg_status_message_id = None

# Store the leaderboard message ID
leaderboard_message_id = None

# Store the limited leaderboard message ID
limited_leaderboard_message_id = None

# In-memory ladder challenge queues
# Key: challenger_id, Value: {challenger_global, joiners: [...], message, channel, challenge_id, task}
active_ladder_challenges = {}

# Lock for ladder challenge operations
ladder_challenge_lock = asyncio.Lock()

LADDER_CHALLENGE_MAX_JOINERS = 3
LADDER_CHALLENGE_TIMEOUT_SECONDS = 300  # 5 minutes
