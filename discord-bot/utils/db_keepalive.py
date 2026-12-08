"""Hold one idle connection to the shared SQLite databases per process.

In WAL mode, when the *last* connection to a database closes, SQLite takes an
exclusive lock, checkpoints the whole WAL into the main file and deletes it.
The bot and the web app open and close a connection per query, so on a quiet
moment the count drops to zero and that full checkpoint runs; on a 3 GB
match_records.db with a starved disk it can lock everyone out for minutes
(2026-12-08: ~8.5 min, "database is locked" everywhere, bot froze).

Keeping one connection open (no transaction, so it never blocks anyone) means
the count never reaches zero: checkpoints stay the small automatic passive
ones and the WAL file is reused instead of deleted.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_held: dict[str, sqlite3.Connection] = {}


def hold_open(*db_paths) -> list[str]:
    """Open (once) and keep an idle connection to each existing db. Returns held paths."""
    held = []
    with _lock:
        for db_path in db_paths:
            key = str(db_path)
            if key in _held:
                held.append(key)
                continue
            if not Path(key).exists():
                continue
            try:
                conn = sqlite3.connect(key, timeout=1, check_same_thread=False)
                # SELECT 1 never touches the file; reading the schema really opens it
                # (and the -wal/-shm) and leaves no transaction open
                conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
            except sqlite3.Error as e:
                logger.warning("db keepalive: could not open %s: %s", key, e)
                continue
            _held[key] = conn
            held.append(key)
    return held


def release_all() -> None:
    with _lock:
        for conn in _held.values():
            try:
                conn.close()
            except sqlite3.Error:
                pass
        _held.clear()
