"""One row each time a player's wait in an LFG queue ends (match_records.db).

Read by the website's Admin Audit Log > Queue Wait Times section. A wait runs
from the player's first join (the bot's own re-joins for voice holds, Skill
matching and no-voice offers keep that first time) until one of:

- ``matched``: paired with an opponent from the queue
- ``left``: the player left the queue (Discord button or Play Sorcery Online)
- ``expired``: their chosen time ran out with no game

A player who joins and finds someone already waiting is logged as matched with
a wait of 0 seconds; the player who was waiting is logged with their full wait.
"""

import datetime
import logging
import sqlite3
from contextlib import contextmanager

logger = logging.getLogger("discord_bot")

DB_NAME = "match_records.db"

OUTCOMES = ("matched", "left", "expired")

CREATE_TABLE = """
    CREATE TABLE IF NOT EXISTS queue_waits (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL,
        queue_type TEXT NOT NULL,
        origin TEXT NOT NULL,
        outcome TEXT NOT NULL,
        wait_seconds REAL NOT NULL,
        joined_at TEXT NOT NULL,
        ended_at TEXT NOT NULL
    )
"""


@contextmanager
def _get_connection():
    conn = sqlite3.connect(DB_NAME)
    try:
        conn.execute(CREATE_TABLE)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_queue_waits_ended ON queue_waits (ended_at)"
        )
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def record_queue_wait(user_id, queue_type, origin, outcome, joined_at, ended_at=None):
    """Save one finished wait. ``joined_at`` / ``ended_at`` are naive server-local datetimes."""
    if outcome not in OUTCOMES:
        raise ValueError(f"Unknown queue wait outcome: {outcome}")
    ended_at = ended_at or datetime.datetime.now()
    joined_at = joined_at or ended_at
    wait_seconds = max(0.0, (ended_at - joined_at).total_seconds())
    with _get_connection() as conn:
        conn.execute(
            """
            INSERT INTO queue_waits
                (user_id, queue_type, origin, outcome, wait_seconds, joined_at, ended_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(user_id), str(queue_type), str(origin or "discord"), outcome,
                round(wait_seconds, 1), joined_at.isoformat(), ended_at.isoformat(),
            ),
        )
