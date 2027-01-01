"""The "Skill matching" queue setting in match_records.db (Discord bot side).

Opt-in test of skill-based matchmaking for the Ranked and Casual queues. A player who turns
it on is only paired with opponents whose rating is close to theirs; the
allowed gap starts small and widens the longer either player has waited (see
cogs/lfg/skill_match.py). Players who never turned it on pair as before.

Only players who turned it ON are stored, so everyone with no row (every
existing player) is unaffected. The web app writes the same table
(web-app/repositories/skill_match_repo.py).
"""

import datetime
import logging
import sqlite3
from contextlib import contextmanager

logger = logging.getLogger("discord_bot")

DB_NAME = "match_records.db"

# Each player's own range, kept apart from the on/off row so turning Skill
# matching off and on again keeps it. No row = the default range.
CREATE_RANGES = """
    CREATE TABLE IF NOT EXISTS skill_match_ranges (
        user_id TEXT PRIMARY KEY,
        start_gap INTEGER NOT NULL,
        max_gap INTEGER NOT NULL,
        set_at TEXT NOT NULL
    )
"""

# Admin switch: Skill matching on for EVERY player in a queue (row = on).
# Written by the website (Admin > Audit Log > Queue Settings).
CREATE_EVERYONE = """
    CREATE TABLE IF NOT EXISTS skill_match_everyone (
        queue_type TEXT PRIMARY KEY,
        set_by TEXT,
        set_at TEXT NOT NULL
    )
"""

# Players who turned Skill matching OFF themselves (row = chose off). Kept
# apart from "never chose" so the admin "on for everyone" switch can include
# players who never picked while leaving out those who turned it off.
CREATE_OPT_OUT = """
    CREATE TABLE IF NOT EXISTS skill_match_opt_out (
        user_id TEXT PRIMARY KEY,
        set_at TEXT NOT NULL,
        source TEXT
    )
"""

DEFAULT_START_GAP = 120
DEFAULT_MAX_GAP = 400
# What a player may pick (the website and !skill_match range enforce these)
MIN_START_GAP = 50
MAX_START_GAP = 400
LARGEST_MAX_GAP = 800
RANGE_STEP = 10


@contextmanager
def _get_connection():
    conn = sqlite3.connect(DB_NAME)
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS skill_match_players (
                user_id TEXT PRIMARY KEY,
                set_at TEXT NOT NULL,
                source TEXT
            )
        """)
        conn.execute(CREATE_RANGES)
        conn.execute(CREATE_EVERYONE)
        conn.execute(CREATE_OPT_OUT)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def create_skill_match_table():
    """Create the skill_match_players table if it doesn't exist."""
    with _get_connection():
        pass


def wants_skill_match(user_id) -> bool:
    """True if the player turned "Skill matching" on."""
    with _get_connection() as conn:
        row = conn.execute(
            "SELECT 1 FROM skill_match_players WHERE user_id = ?", (str(user_id),)
        ).fetchone()
    return row is not None


def everyone_queues() -> set[str]:
    """Queues where an admin turned Skill matching on for every player."""
    with _get_connection() as conn:
        rows = conn.execute("SELECT queue_type FROM skill_match_everyone").fetchall()
    return {str(r[0]) for r in rows}


def set_everyone_queue(queue_type: str, on: bool, set_by: str = "command") -> bool:
    """Turn Skill matching on or off for every player in one queue (the website's admin switch)."""
    with _get_connection() as conn:
        if on:
            conn.execute(
                """
                INSERT INTO skill_match_everyone (queue_type, set_by, set_at) VALUES (?, ?, ?)
                ON CONFLICT(queue_type) DO UPDATE SET set_by = excluded.set_by, set_at = excluded.set_at
                """,
                (queue_type, set_by, datetime.datetime.now(datetime.timezone.utc).isoformat()),
            )
        else:
            conn.execute("DELETE FROM skill_match_everyone WHERE queue_type = ?", (queue_type,))
    return on


def skill_match_ids(user_ids) -> set[int]:
    """The given players who turned "Skill matching" on, as ints."""
    ids = [str(u) for u in user_ids if u is not None]
    if not ids:
        return set()
    placeholders = ",".join("?" * len(ids))
    with _get_connection() as conn:
        rows = conn.execute(
            f"SELECT user_id FROM skill_match_players WHERE user_id IN ({placeholders})", ids
        ).fetchall()
    return {int(row[0]) for row in rows if str(row[0]).isdigit()}


def set_skill_match(user_id, on: bool, source: str = "discord") -> bool:
    """Turn "Skill matching" on or off. Returns the new setting."""
    with _get_connection() as conn:
        if on:
            conn.execute(
                """
                INSERT INTO skill_match_players (user_id, set_at, source) VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET set_at = excluded.set_at, source = excluded.source
                """,
                (str(user_id), datetime.datetime.now(datetime.timezone.utc).isoformat(), source),
            )
            conn.execute("DELETE FROM skill_match_opt_out WHERE user_id = ?", (str(user_id),))
        else:
            conn.execute("DELETE FROM skill_match_players WHERE user_id = ?", (str(user_id),))
            # Remember the choice so "on for everyone" leaves this player out
            conn.execute(
                """
                INSERT INTO skill_match_opt_out (user_id, set_at, source) VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET set_at = excluded.set_at, source = excluded.source
                """,
                (str(user_id), datetime.datetime.now(datetime.timezone.utc).isoformat(), source),
            )
    logger.info(f"Skill matching {'on' if on else 'off'} for {user_id} ({source})")
    return on


def opted_out(user_id) -> bool:
    """True if the player turned Skill matching off themselves."""
    with _get_connection() as conn:
        row = conn.execute(
            "SELECT 1 FROM skill_match_opt_out WHERE user_id = ?", (str(user_id),)
        ).fetchone()
    return row is not None


def skill_match_opted_out_ids(user_ids) -> set[int]:
    """The given players who turned Skill matching off themselves, as ints."""
    ids = [str(u) for u in user_ids if u is not None]
    if not ids:
        return set()
    placeholders = ",".join("?" * len(ids))
    with _get_connection() as conn:
        rows = conn.execute(
            f"SELECT user_id FROM skill_match_opt_out WHERE user_id IN ({placeholders})", ids
        ).fetchall()
    return {int(row[0]) for row in rows if str(row[0]).isdigit()}


def clean_range(start_gap, max_gap):
    """(start, max) rounded to 10s and kept inside the allowed limits; max never below start."""
    start = int(round(int(start_gap) / RANGE_STEP) * RANGE_STEP)
    start = min(MAX_START_GAP, max(MIN_START_GAP, start))
    top = int(round(int(max_gap) / RANGE_STEP) * RANGE_STEP)
    top = min(LARGEST_MAX_GAP, max(start, top))
    return start, top


def skill_match_range(user_id) -> tuple[int, int]:
    """(starting range, max range) a player picked, or the defaults."""
    return skill_match_ranges([user_id]).get(int(user_id), (DEFAULT_START_GAP, DEFAULT_MAX_GAP))


def skill_match_ranges(user_ids) -> dict[int, tuple[int, int]]:
    """{user_id: (start, max)} for the given players who picked their own range."""
    ids = [str(u) for u in user_ids if u is not None]
    if not ids:
        return {}
    placeholders = ",".join("?" * len(ids))
    with _get_connection() as conn:
        rows = conn.execute(
            f"SELECT user_id, start_gap, max_gap FROM skill_match_ranges WHERE user_id IN ({placeholders})",
            ids,
        ).fetchall()
    return {int(r[0]): (int(r[1]), int(r[2])) for r in rows if str(r[0]).isdigit()}


def set_skill_match_range(user_id, start_gap, max_gap, source: str = "discord") -> tuple[int, int]:
    """Save a player's own starting and max range. Returns the saved (start, max)."""
    start, top = clean_range(start_gap, max_gap)
    with _get_connection() as conn:
        conn.execute(
            """
            INSERT INTO skill_match_ranges (user_id, start_gap, max_gap, set_at) VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                start_gap = excluded.start_gap, max_gap = excluded.max_gap, set_at = excluded.set_at
            """,
            (str(user_id), start, top, datetime.datetime.now(datetime.timezone.utc).isoformat()),
        )
    logger.info(f"Skill matching range {start}-{top} for {user_id} ({source})")
    return start, top
