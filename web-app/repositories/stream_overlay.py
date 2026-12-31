"""Saved state of the OBS stream overlay (card pop-up + player bar).

One row: the secret overlay key, the current state as JSON and a version
number that goes up on every change, so the OBS pages can poll cheaply
("anything new since version N?"). Own database file so the overlay never
waits on the game databases during a stream.
"""

import json
import logging
import secrets
import sqlite3
import time

import webapp_config

logger = logging.getLogger(__name__)

_ready_paths: set[str] = set()


def new_key() -> str:
    return secrets.token_urlsafe(18)


class StreamOverlayRepository:
    def _connect(self) -> sqlite3.Connection:
        path = str(webapp_config.STREAM_OVERLAY_DB_PATH)
        conn = sqlite3.connect(path, timeout=5)
        if path not in _ready_paths:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS overlay_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    overlay_key TEXT NOT NULL,
                    state_json TEXT NOT NULL DEFAULT '{}',
                    version INTEGER NOT NULL DEFAULT 1,
                    updated_at REAL NOT NULL
                )
            """)
            conn.commit()
            _ready_paths.add(path)
        return conn

    def get(self, create: bool = False) -> dict | None:
        """{key, state, version, updated_at}; None when never set up (unless create)."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT overlay_key, state_json, version, updated_at FROM overlay_state WHERE id = 1"
            ).fetchone()
            if row is None and create:
                now = time.time()
                conn.execute(
                    "INSERT OR IGNORE INTO overlay_state (id, overlay_key, state_json, version, updated_at)"
                    " VALUES (1, ?, '{}', 1, ?)",
                    (new_key(), now),
                )
                conn.commit()
                row = conn.execute(
                    "SELECT overlay_key, state_json, version, updated_at FROM overlay_state WHERE id = 1"
                ).fetchone()
        finally:
            conn.close()
        if row is None:
            return None
        try:
            state = json.loads(row[1] or "{}")
        except ValueError:
            state = {}
        return {"key": row[0], "state": state, "version": row[2], "updated_at": row[3]}

    def save_state(self, state: dict) -> int:
        """Replace the state and bump the version. Returns the new version."""
        self.get(create=True)
        conn = self._connect()
        try:
            conn.execute(
                "UPDATE overlay_state SET state_json = ?, version = version + 1, updated_at = ? WHERE id = 1",
                (json.dumps(state), time.time()),
            )
            conn.commit()
            return conn.execute("SELECT version FROM overlay_state WHERE id = 1").fetchone()[0]
        finally:
            conn.close()

    def rotate_key(self) -> str:
        self.get(create=True)
        key = new_key()
        conn = self._connect()
        try:
            conn.execute("UPDATE overlay_state SET overlay_key = ? WHERE id = 1", (key,))
            conn.commit()
        finally:
            conn.close()
        return key
