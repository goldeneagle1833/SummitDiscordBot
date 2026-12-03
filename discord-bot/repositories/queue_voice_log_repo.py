"""One row per queue join with the voice boxes the player ticked (match_records.db).

Read by the website's Admin Audit Log > Queue Voice Choices tab. A player who
ticks only one box counts for that option; ticking both counts for both.
Only joins where the player picks (not Limited, not website-only players) and
only real joins (not the bot's own re-joins) are recorded.
"""

import datetime
import logging
import sqlite3
from contextlib import contextmanager

logger = logging.getLogger("discord_bot")

DB_NAME = "match_records.db"

CREATE_TABLE = """
    CREATE TABLE IF NOT EXISTS queue_voice_joins (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL,
        queue_type TEXT NOT NULL,
        origin TEXT NOT NULL,
        voice INTEGER NOT NULL,
        no_voice INTEGER NOT NULL,
        joined_at TEXT NOT NULL
    )
"""


@contextmanager
def _get_connection():
    conn = sqlite3.connect(DB_NAME)
    try:
        conn.execute(CREATE_TABLE)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_queue_voice_joins_at ON queue_voice_joins (joined_at)"
        )
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def record_queue_voice_choice(user_id, queue_type, origin, voice, no_voice):
    """Save one join's ticked boxes: ``voice`` / ``no_voice`` are whether each was ticked."""
    with _get_connection() as conn:
        conn.execute(
            """
            INSERT INTO queue_voice_joins (user_id, queue_type, origin, voice, no_voice, joined_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                str(user_id), str(queue_type), str(origin or "discord"),
                int(bool(voice)), int(bool(no_voice)), datetime.datetime.now().isoformat(),
            ),
        )
