"""Keep the LFG queue across a bot restart.

The queue lives in memory (cogs/lfg/state.py), so every bot restart (a
deploy, a crash recovery, a manual restart) used to empty it and players had
to queue again. On a clean stop the bot now saves the queue in one row of
match_records.db, and on start it loads that row back (once) if it is recent.

Entries keep their original join time, so queue time limits, wait-time
logging and Skill matching widening carry on as if nothing happened. Entries
that ran out while the bot was down are dropped by the normal expiry sweep.
"""

from __future__ import annotations

import datetime
import json
import logging
import sqlite3
import time

logger = logging.getLogger(__name__)

TABLE = "lfg_queue_snapshot"
# A snapshot older than this is ignored (the bot was down for a long time, or
# it's a leftover from an earlier stop that never got loaded).
MAX_AGE_SECONDS = 15 * 60

_DT = "__datetime__"


def _default(value):
    if isinstance(value, datetime.datetime):
        return {_DT: value.isoformat()}
    raise TypeError(f"not saved: {type(value).__name__}")


def _hook(obj):
    if len(obj) == 1 and _DT in obj:
        return datetime.datetime.fromisoformat(obj[_DT])
    return obj


def encode(queue: dict) -> str:
    """The queue as JSON. An entry that can't be saved is left out (and logged)."""
    users = {}
    for user_id, user_data in queue.items():
        queues = {}
        for queue_type, entry in (user_data or {}).get("queues", {}).items():
            try:
                json.dumps(entry, default=_default)
            except (TypeError, ValueError) as exc:
                logger.warning(f"LFG snapshot: skipped {user_id}/{queue_type}: {exc}")
                continue
            queues[queue_type] = entry
        if queues:
            users[str(user_id)] = {"queues": queues}
    return json.dumps({"users": users}, default=_default)


def decode(text: str) -> dict:
    data = json.loads(text, object_hook=_hook)
    return {int(user_id): user_data for user_id, user_data in data.get("users", {}).items()}


def _connect(db_path):
    conn = sqlite3.connect(str(db_path), timeout=5)
    conn.execute(
        f"CREATE TABLE IF NOT EXISTS {TABLE} ("
        "id INTEGER PRIMARY KEY CHECK (id = 1), saved_at REAL NOT NULL, data TEXT NOT NULL)"
    )
    return conn


def save(db_path, queue: dict, now: float | None = None) -> int:
    """Save the queue. Returns how many players were saved."""
    text = encode(queue)
    count = len(json.loads(text)["users"])
    conn = _connect(db_path)
    try:
        conn.execute(
            f"INSERT OR REPLACE INTO {TABLE} (id, saved_at, data) VALUES (1, ?, ?)",
            (now if now is not None else time.time(), text),
        )
        conn.commit()
    finally:
        conn.close()
    return count


def load(db_path, now: float | None = None, max_age: float = MAX_AGE_SECONDS) -> dict:
    """The saved queue if it is recent, else {}. The snapshot is used up either way."""
    conn = _connect(db_path)
    try:
        row = conn.execute(f"SELECT saved_at, data FROM {TABLE} WHERE id = 1").fetchone()
        conn.execute(f"DELETE FROM {TABLE}")
        conn.commit()
    finally:
        conn.close()
    if not row:
        return {}
    saved_at, text = row
    age = (now if now is not None else time.time()) - saved_at
    if age > max_age:
        logger.info(f"LFG snapshot ignored: {int(age)} s old")
        return {}
    return decode(text)


def restore_into(queue: dict, saved: dict) -> int:
    """Put saved players back in the queue (a player already queued again keeps the new entry)."""
    restored = 0
    for user_id, user_data in saved.items():
        if user_id in queue:
            continue
        queue[user_id] = {"queues": dict(user_data.get("queues", {}))}
        restored += 1
    return restored
