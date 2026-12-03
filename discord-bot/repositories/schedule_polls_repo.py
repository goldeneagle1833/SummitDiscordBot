"""Repository for /schedule availability polls (match_records.db).

An organizer posts one poll with 1 to 25 start times. Each player saves which
times they can make (or "can't make any"); the poll message shows a live
tally. When the organizer picks a time the poll is marked ``picked`` and the
bot pings everyone an hour before it starts.

Tables:
- ``schedule_polls``: one row per poll. ``options`` is a JSON list of unix
  start times (UTC). ``status`` is ``open``, ``closed`` or ``picked``.
- ``schedule_poll_votes``: one row per player per poll. ``choices`` is a JSON
  list of option indexes (0-based). ``cant_make`` is 1 for "can't make any".
"""

import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

logger = logging.getLogger("discord_bot")

DB_NAME = "match_records.db"


@contextmanager
def _get_connection():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _now_ts() -> int:
    return int(datetime.now(timezone.utc).timestamp())


def create_schedule_poll_tables():
    with _get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schedule_polls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER,
                channel_id INTEGER NOT NULL,
                message_id INTEGER,
                organizer_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                ping_kind TEXT,
                ping_id INTEGER,
                timezone TEXT NOT NULL,
                options TEXT NOT NULL,
                closes_at INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'open',
                picked_index INTEGER,
                reminder_sent INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schedule_poll_votes (
                poll_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                display_name TEXT,
                choices TEXT NOT NULL DEFAULT '[]',
                cant_make INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL,
                PRIMARY KEY (poll_id, user_id)
            )
            """
        )


def _poll_from_row(row) -> dict | None:
    if row is None:
        return None
    poll = dict(row)
    poll["options"] = [int(x) for x in json.loads(poll["options"] or "[]")]
    return poll


def create_poll(*, guild_id, channel_id, organizer_id, title, ping_kind, ping_id,
                timezone_name, options, closes_at) -> int:
    with _get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO schedule_polls
                (guild_id, channel_id, organizer_id, title, ping_kind, ping_id,
                 timezone, options, closes_at, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?)
            """,
            (guild_id, channel_id, organizer_id, title, ping_kind, ping_id,
             timezone_name, json.dumps([int(o) for o in options]), int(closes_at), _now_ts()),
        )
        return cur.lastrowid


def set_message_id(poll_id: int, message_id: int):
    with _get_connection() as conn:
        conn.execute("UPDATE schedule_polls SET message_id = ? WHERE id = ?", (message_id, poll_id))


def delete_poll(poll_id: int):
    with _get_connection() as conn:
        conn.execute("DELETE FROM schedule_poll_votes WHERE poll_id = ?", (poll_id,))
        conn.execute("DELETE FROM schedule_polls WHERE id = ?", (poll_id,))


def get_poll(poll_id: int) -> dict | None:
    with _get_connection() as conn:
        row = conn.execute("SELECT * FROM schedule_polls WHERE id = ?", (poll_id,)).fetchone()
        return _poll_from_row(row)


def get_polls_to_close(now_ts: int | None = None) -> list[dict]:
    now_ts = _now_ts() if now_ts is None else now_ts
    with _get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM schedule_polls WHERE status = 'open' AND closes_at <= ? "
            "AND message_id IS NOT NULL",
            (now_ts,),
        ).fetchall()
        return [_poll_from_row(r) for r in rows]


def get_reminders_due(now_ts: int | None = None, lead_seconds: int = 3600) -> list[dict]:
    """Picked polls starting within ``lead_seconds`` that have not been reminded."""
    now_ts = _now_ts() if now_ts is None else now_ts
    with _get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM schedule_polls WHERE status = 'picked' AND reminder_sent = 0"
        ).fetchall()
    due = []
    for row in rows:
        poll = _poll_from_row(row)
        idx = poll.get("picked_index")
        if idx is None or not (0 <= idx < len(poll["options"])):
            continue
        start = poll["options"][idx]
        if start - lead_seconds <= now_ts:
            due.append(poll)
    return due


def mark_closed(poll_id: int):
    with _get_connection() as conn:
        conn.execute(
            "UPDATE schedule_polls SET status = 'closed' WHERE id = ? AND status = 'open'",
            (poll_id,),
        )


def mark_picked(poll_id: int, index: int, now_ts: int | None = None):
    """Save the chosen time. A time already within the hour gets no reminder."""
    now_ts = _now_ts() if now_ts is None else now_ts
    poll = get_poll(poll_id)
    start = poll["options"][index] if poll and 0 <= index < len(poll["options"]) else 0
    skip_reminder = 1 if start - 3600 <= now_ts else 0
    with _get_connection() as conn:
        conn.execute(
            "UPDATE schedule_polls SET status = 'picked', picked_index = ?, reminder_sent = ? "
            "WHERE id = ?",
            (index, skip_reminder, poll_id),
        )


def mark_reminder_sent(poll_id: int):
    with _get_connection() as conn:
        conn.execute("UPDATE schedule_polls SET reminder_sent = 1 WHERE id = ?", (poll_id,))


def save_vote(poll_id: int, user_id: int, display_name: str, choices, cant_make: bool = False):
    choices = sorted({int(c) for c in choices})
    with _get_connection() as conn:
        conn.execute(
            """
            INSERT INTO schedule_poll_votes (poll_id, user_id, display_name, choices, cant_make, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(poll_id, user_id) DO UPDATE SET
                display_name = excluded.display_name,
                choices = excluded.choices,
                cant_make = excluded.cant_make,
                updated_at = excluded.updated_at
            """,
            (poll_id, user_id, display_name, json.dumps(choices), 1 if cant_make else 0, _now_ts()),
        )


def get_votes(poll_id: int) -> list[dict]:
    with _get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM schedule_poll_votes WHERE poll_id = ? ORDER BY updated_at",
            (poll_id,),
        ).fetchall()
    votes = []
    for row in rows:
        vote = dict(row)
        vote["choices"] = [int(c) for c in json.loads(vote["choices"] or "[]")]
        vote["cant_make"] = bool(vote["cant_make"])
        votes.append(vote)
    return votes
