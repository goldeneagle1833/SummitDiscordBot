"""The "Skill matching" queue setting in match_records.db (web app side).

Opt-in test of skill-based matchmaking in the Discord Ranked and Casual queues: players
who turn it on are only paired with opponents near their rating (the gap
widens the longer they wait). Only players who turned it ON are stored, so
everyone with no row is unaffected. The bot reads and writes the same table
(discord-bot/repositories/skill_match_repo.py).
"""

import datetime
import sqlite3
from pathlib import Path

from webapp_config import MATCH_RECORDS_DB_PATH

# Same limits as the bot (discord-bot/repositories/skill_match_repo.py)
DEFAULT_START_GAP = 120
DEFAULT_MAX_GAP = 400
MIN_START_GAP = 50
MAX_START_GAP = 400
LARGEST_MAX_GAP = 800
RANGE_STEP = 10


def clean_range(start_gap, max_gap):
    """(start, max) rounded to 10s and kept inside the allowed limits; max never below start."""
    start = int(round(int(start_gap) / RANGE_STEP) * RANGE_STEP)
    start = min(MAX_START_GAP, max(MIN_START_GAP, start))
    top = int(round(int(max_gap) / RANGE_STEP) * RANGE_STEP)
    top = min(LARGEST_MAX_GAP, max(start, top))
    return start, top


class SkillMatchRepository:
    """Data access for the skill_match_players table in match_records.db."""

    def __init__(self, db_path: Path | str | None = None):
        self._db_path = str(db_path or MATCH_RECORDS_DB_PATH)
        self._ensure_table()

    def _get_connection(self) -> sqlite3.Connection:
        return sqlite3.connect(self._db_path)

    def _ensure_table(self):
        conn = self._get_connection()
        conn.execute("""
            CREATE TABLE IF NOT EXISTS skill_match_players (
                user_id TEXT PRIMARY KEY,
                set_at TEXT NOT NULL,
                source TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS skill_match_opt_out (
                user_id TEXT PRIMARY KEY,
                set_at TEXT NOT NULL,
                source TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS skill_match_everyone (
                queue_type TEXT PRIMARY KEY,
                set_by TEXT,
                set_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS skill_match_ranges (
                user_id TEXT PRIMARY KEY,
                start_gap INTEGER NOT NULL,
                max_gap INTEGER NOT NULL,
                set_at TEXT NOT NULL
            )
        """)
        conn.commit()
        conn.close()

    def wants_skill_match(self, user_id: str) -> bool:
        conn = self._get_connection()
        row = conn.execute(
            "SELECT 1 FROM skill_match_players WHERE user_id = ?", (str(user_id),)
        ).fetchone()
        conn.close()
        return row is not None

    def set_skill_match(self, user_id: str, on: bool, source: str = "website") -> bool:
        """Turn Skill matching on or off. Off is remembered (skill_match_opt_out) so the
        admin "on for everyone" switch leaves the player out."""
        conn = self._get_connection()
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        if on:
            conn.execute(
                """
                INSERT INTO skill_match_players (user_id, set_at, source) VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET set_at = excluded.set_at, source = excluded.source
                """,
                (str(user_id), now, source),
            )
            conn.execute("DELETE FROM skill_match_opt_out WHERE user_id = ?", (str(user_id),))
        else:
            conn.execute("DELETE FROM skill_match_players WHERE user_id = ?", (str(user_id),))
            conn.execute(
                """
                INSERT INTO skill_match_opt_out (user_id, set_at, source) VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET set_at = excluded.set_at, source = excluded.source
                """,
                (str(user_id), now, source),
            )
        conn.commit()
        conn.close()
        return on

    def opted_out(self, user_id: str) -> bool:
        """True if the player turned Skill matching off themselves."""
        conn = self._get_connection()
        row = conn.execute(
            "SELECT 1 FROM skill_match_opt_out WHERE user_id = ?", (str(user_id),)
        ).fetchone()
        conn.close()
        return row is not None

    def opted_out_count(self) -> int:
        conn = self._get_connection()
        n = conn.execute("SELECT COUNT(*) FROM skill_match_opt_out").fetchone()[0]
        conn.close()
        return n

    def everyone_queues(self) -> dict[str, dict]:
        """Queues where an admin turned Skill matching on for every player: queue -> who/when."""
        conn = self._get_connection()
        rows = conn.execute("SELECT queue_type, set_by, set_at FROM skill_match_everyone").fetchall()
        conn.close()
        return {str(r[0]): {"set_by": r[1], "set_at": r[2]} for r in rows}

    def set_everyone(self, queue_type: str, on: bool, set_by: str | None = None) -> bool:
        """Turn Skill matching on or off for every player in one queue (the bot reads it live)."""
        conn = self._get_connection()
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
        conn.commit()
        conn.close()
        return on

    def opted_in_ids(self) -> set[str]:
        conn = self._get_connection()
        rows = conn.execute("SELECT user_id FROM skill_match_players").fetchall()
        conn.close()
        return {str(r[0]) for r in rows}

    def get_range(self, user_id: str) -> tuple[int, int]:
        """(starting range, max range) the player picked, or the defaults."""
        return self.all_ranges().get(str(user_id), (DEFAULT_START_GAP, DEFAULT_MAX_GAP))

    def all_ranges(self) -> dict[str, tuple[int, int]]:
        conn = self._get_connection()
        rows = conn.execute("SELECT user_id, start_gap, max_gap FROM skill_match_ranges").fetchall()
        conn.close()
        return {str(r[0]): (int(r[1]), int(r[2])) for r in rows}

    def set_range(self, user_id: str, start_gap: int, max_gap: int) -> tuple[int, int]:
        """Save the player's own starting and max range (cleaned to the limits)."""
        start, top = clean_range(start_gap, max_gap)
        conn = self._get_connection()
        conn.execute(
            """
            INSERT INTO skill_match_ranges (user_id, start_gap, max_gap, set_at) VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                start_gap = excluded.start_gap, max_gap = excluded.max_gap, set_at = excluded.set_at
            """,
            (str(user_id), start, top, datetime.datetime.now(datetime.timezone.utc).isoformat()),
        )
        conn.commit()
        conn.close()
        return start, top
