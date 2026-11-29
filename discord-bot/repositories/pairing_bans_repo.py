"""Repository for pairing-service bans in match_records.db (Discord bot side).

A pairing ban blocks a player from every way into the pairing service:
the LFG queue buttons, the website queue, ``!challenge`` and ladder
challenges. Bans are timed (24/48/72 hours, 1 week, or a custom length a
moderator types) or lifetime (no expiry).
"""

import datetime
import logging
import sqlite3
from contextlib import contextmanager

logger = logging.getLogger("discord_bot")

DB_NAME = "match_records.db"

# Modal dropdown choices: value -> (label, hours or None for lifetime)
BAN_DURATIONS = {
    "24h": ("24 hours", 24),
    "48h": ("48 hours", 48),
    "72h": ("72 hours", 72),
    "1w": ("1 week", 168),
    "lifetime": ("Lifetime", None),
}

# Dropdown value for "type your own length" (not in BAN_DURATIONS: it has no
# fixed hours). The length comes from parse_custom_duration().
CUSTOM_DURATION_KEY = "custom"
MAX_CUSTOM_HOURS = 365 * 24

_UNIT_HOURS = {
    "h": 1, "hr": 1, "hrs": 1, "hour": 1, "hours": 1,
    "d": 24, "day": 24, "days": 24,
    "w": 168, "wk": 168, "wks": 168, "week": 168, "weeks": 168,
}


def parse_custom_duration(text: str | None) -> int | None:
    """Hours from a typed length like "5d", "36h", "2 weeks" or "10" (days).

    A bare number means days. Returns None when it can't be read or is
    outside 1 hour .. 365 days.
    """
    import re

    if not text:
        return None
    m = re.fullmatch(r"\s*(\d{1,4})\s*([a-zA-Z]*)\s*", str(text))
    if not m:
        return None
    amount = int(m.group(1))
    unit = m.group(2).lower() or "d"
    if unit not in _UNIT_HOURS:
        return None
    hours = amount * _UNIT_HOURS[unit]
    if hours < 1 or hours > MAX_CUSTOM_HOURS:
        return None
    return hours


def custom_duration_label(hours: int) -> str:
    """"2 weeks", "5 days", "36 hours" for a custom length."""
    def plural(n, word):
        return f"{n} {word}" if n == 1 else f"{n} {word}s"
    if hours % 168 == 0:
        return plural(hours // 168, "week")
    if hours % 24 == 0:
        return plural(hours // 24, "day")
    return plural(hours, "hour")


@contextmanager
def _get_connection():
    conn = sqlite3.connect(DB_NAME)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _parse_ts(value: str | None) -> datetime.datetime | None:
    if not value:
        return None
    parsed = datetime.datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed


def create_pairing_bans_table():
    """Create the pairing_bans table if it doesn't exist."""
    with _get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS pairing_bans (
                user_id TEXT PRIMARY KEY,
                user_name TEXT,
                banned_by_id TEXT NOT NULL,
                banned_by_name TEXT,
                reason TEXT NOT NULL,
                duration_label TEXT NOT NULL,
                banned_at TEXT NOT NULL,
                expires_at TEXT
            )
        """)


def _row_to_ban(row) -> dict:
    return {
        "user_id": int(row[0]),
        "user_name": row[1],
        "banned_by_id": int(row[2]),
        "banned_by_name": row[3],
        "reason": row[4],
        "duration_label": row[5],
        "banned_at": _parse_ts(row[6]),
        "expires_at": _parse_ts(row[7]),
    }


_SELECT = (
    "SELECT user_id, user_name, banned_by_id, banned_by_name, reason, "
    "duration_label, banned_at, expires_at FROM pairing_bans"
)


def set_pairing_ban(
    user_id: int | str,
    banned_by_id: int | str,
    reason: str,
    duration_key: str,
    user_name: str | None = None,
    banned_by_name: str | None = None,
    custom_hours: int | None = None,
) -> dict:
    """Create or replace a pairing ban. Returns the stored ban.

    ``duration_key`` is one of the keys in ``BAN_DURATIONS``, or
    ``CUSTOM_DURATION_KEY`` with ``custom_hours`` (1 hour .. 365 days).
    """
    if duration_key == CUSTOM_DURATION_KEY:
        if not custom_hours or not (1 <= int(custom_hours) <= MAX_CUSTOM_HOURS):
            raise ValueError(f"Custom ban length out of range: {custom_hours}")
        hours = int(custom_hours)
        label = custom_duration_label(hours)
    elif duration_key in BAN_DURATIONS:
        label, hours = BAN_DURATIONS[duration_key]
    else:
        raise ValueError(f"Unknown ban duration: {duration_key}")
    now = _utcnow()
    expires_at = now + datetime.timedelta(hours=hours) if hours else None
    with _get_connection() as conn:
        conn.execute(
            """
            INSERT INTO pairing_bans
                (user_id, user_name, banned_by_id, banned_by_name, reason,
                 duration_label, banned_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                user_name = excluded.user_name,
                banned_by_id = excluded.banned_by_id,
                banned_by_name = excluded.banned_by_name,
                reason = excluded.reason,
                duration_label = excluded.duration_label,
                banned_at = excluded.banned_at,
                expires_at = excluded.expires_at
            """,
            (
                str(user_id),
                user_name,
                str(banned_by_id),
                banned_by_name,
                reason,
                label,
                now.isoformat(),
                expires_at.isoformat() if expires_at else None,
            ),
        )
    return {
        "user_id": int(user_id),
        "user_name": user_name,
        "banned_by_id": int(banned_by_id),
        "banned_by_name": banned_by_name,
        "reason": reason,
        "duration_label": label,
        "banned_at": now,
        "expires_at": expires_at,
    }


def get_pairing_ban(user_id: int | str) -> dict | None:
    """Return the active ban for a user, or None. Expired bans are deleted."""
    with _get_connection() as conn:
        cur = conn.cursor()
        cur.execute(_SELECT + " WHERE user_id = ?", (str(user_id),))
        row = cur.fetchone()
        if not row:
            return None
        ban = _row_to_ban(row)
        if ban["expires_at"] and ban["expires_at"] <= _utcnow():
            cur.execute("DELETE FROM pairing_bans WHERE user_id = ?", (str(user_id),))
            return None
        return ban


def is_pairing_banned(user_id: int | str) -> bool:
    """True if the user currently has an active pairing ban."""
    try:
        return get_pairing_ban(user_id) is not None
    except sqlite3.Error as e:
        # Never let a DB hiccup take the whole pairing service down.
        logger.error(f"pairing ban lookup failed for {user_id}: {e}")
        return False


def remove_pairing_ban(user_id: int | str) -> dict | None:
    """Delete a user's ban. Returns the removed ban, or None if there wasn't one."""
    with _get_connection() as conn:
        cur = conn.cursor()
        cur.execute(_SELECT + " WHERE user_id = ?", (str(user_id),))
        row = cur.fetchone()
        if not row:
            return None
        cur.execute("DELETE FROM pairing_bans WHERE user_id = ?", (str(user_id),))
        return _row_to_ban(row)


def get_active_pairing_bans() -> list[dict]:
    """All active bans, soonest to expire first, lifetime bans last."""
    now = _utcnow()
    with _get_connection() as conn:
        cur = conn.cursor()
        cur.execute(_SELECT)
        bans = [_row_to_ban(row) for row in cur.fetchall()]
        expired = [b for b in bans if b["expires_at"] and b["expires_at"] <= now]
        for ban in expired:
            cur.execute("DELETE FROM pairing_bans WHERE user_id = ?", (str(ban["user_id"]),))
    active = [b for b in bans if not (b["expires_at"] and b["expires_at"] <= now)]
    active.sort(key=lambda b: (b["expires_at"] is None, b["expires_at"] or now))
    return active


def format_time_remaining(ban: dict) -> str:
    """Human-readable time left on a ban, e.g. '1 day, 3 hours' or 'permanent'."""
    expires_at = ban.get("expires_at")
    if not expires_at:
        return "permanent"
    seconds = int((expires_at - _utcnow()).total_seconds())
    if seconds <= 0:
        return "expired"
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    parts = []
    if days:
        parts.append(f"{days} day{'s' if days != 1 else ''}")
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if not days and minutes:
        parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    if not parts:
        parts.append("less than a minute")
    return ", ".join(parts)


def pairing_ban_message(ban: dict) -> str:
    """The message shown to a banned player when they try to use the pairing service."""
    reason = ban.get("reason") or "No reason given."
    if ban.get("expires_at"):
        unix = int(ban["expires_at"].timestamp())
        when = (
            f"**Time remaining:** {format_time_remaining(ban)} "
            f"(lifts <t:{unix}:R>, on <t:{unix}:f>)"
        )
    else:
        when = "**Duration:** Lifetime. This timeout does not expire."
    return (
        "🚫 You are currently timed out from Summit games (the pairing service).\n"
        f"**Reason:** {reason}\n"
        f"{when}\n"
        "If you think this is a mistake, please contact a server admin."
    )
