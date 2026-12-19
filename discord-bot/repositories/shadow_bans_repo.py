"""Shadow bans in match_records.db (Discord bot side).

A shadow banned player sees everything as normal: they can join every queue
(Discord buttons, the website / Play Sorcery Online queue, ladder
challenges) and look like they are searching, but they are never paired.
Nothing is DMed or posted, and no player-facing message mentions it.

Moderators add and lift shadow bans from the website's Mod Tools; the web
app writes this same table (web-app/repositories/moderation_repo.py). A
shadow ban lasts until a moderator lifts it.

Matchmaking applies it through ``is_blocked_pair`` (blocked_users_repo),
which every pairing path already checks, so a shadow banned player is
treated like someone every other player has blocked.
"""

import logging
import sqlite3
from contextlib import contextmanager

logger = logging.getLogger("discord_bot")

DB_NAME = "match_records.db"

CREATE_SQL = """
    CREATE TABLE IF NOT EXISTS shadow_bans (
        user_id TEXT PRIMARY KEY,
        user_name TEXT,
        banned_by_id TEXT,
        banned_by_name TEXT,
        reason TEXT,
        banned_at TEXT NOT NULL DEFAULT (datetime('now'))
    )
"""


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


def create_shadow_bans_table():
    """Create the shadow_bans table if it doesn't exist."""
    with _get_connection() as conn:
        conn.execute(CREATE_SQL)


def any_shadow_banned(conn, *user_ids) -> bool:
    """True if any of ``user_ids`` is shadow banned, using an open connection.

    Never raises: a missing table or a DB hiccup counts as "not shadow
    banned" so the pairing service keeps working.
    """
    ids = [str(u) for u in user_ids if u is not None]
    if not ids:
        return False
    try:
        marks = ",".join("?" * len(ids))
        row = conn.execute(
            f"SELECT 1 FROM shadow_bans WHERE user_id IN ({marks}) LIMIT 1", ids
        ).fetchone()
        return row is not None
    except sqlite3.Error:
        return False


def is_shadow_banned(user_id) -> bool:
    """True if the player is shadow banned."""
    try:
        with _get_connection() as conn:
            return any_shadow_banned(conn, user_id)
    except sqlite3.Error as e:
        logger.error(f"shadow ban lookup failed for {user_id}: {e}")
        return False


def set_shadow_ban(user_id, *, user_name=None, by_id=None, by_name=None, reason=None) -> None:
    """Shadow ban a player (or refresh who/why if they already are)."""
    import datetime

    with _get_connection() as conn:
        conn.execute(CREATE_SQL)
        conn.execute(
            """
            INSERT INTO shadow_bans (user_id, user_name, banned_by_id, banned_by_name, reason, banned_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                user_name = excluded.user_name,
                banned_by_id = excluded.banned_by_id,
                banned_by_name = excluded.banned_by_name,
                reason = excluded.reason,
                banned_at = excluded.banned_at
            """,
            (str(user_id), user_name, None if by_id is None else str(by_id), by_name, reason,
             datetime.datetime.now(datetime.timezone.utc).isoformat()),
        )


def remove_shadow_ban(user_id) -> bool:
    """Lift a shadow ban. False if they didn't have one."""
    with _get_connection() as conn:
        conn.execute(CREATE_SQL)
        cur = conn.execute("DELETE FROM shadow_bans WHERE user_id = ?", (str(user_id),))
        return cur.rowcount > 0
