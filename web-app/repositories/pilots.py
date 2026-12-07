"""Pilots (feature flags) in the shared elo.db ``pilots`` table.

The Discord bot creates and toggles this table too (``!pilot_on`` /
``!pilot_off``); the layout here must match discord-bot/repositories/pilots_repo.py.
"""

import sqlite3

import webapp_config

_CREATE = """CREATE TABLE IF NOT EXISTS pilots (
    name TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 0
)"""


def _connect() -> sqlite3.Connection:
    # Read the path at call time so tests can point it at a temp file
    return sqlite3.connect(str(webapp_config.ELO_DB_PATH))


def get_enabled(name: str) -> bool:
    """True when the pilot exists and is on. A missing table reads as off."""
    conn = _connect()
    try:
        row = conn.execute("SELECT enabled FROM pilots WHERE name = ?", (name,)).fetchone()
    except sqlite3.OperationalError:
        return False
    finally:
        conn.close()
    return bool(row and row[0])


def list_pilots() -> list[dict]:
    """Every saved pilot, by name."""
    conn = _connect()
    try:
        conn.execute(_CREATE)
        rows = conn.execute("SELECT name, enabled FROM pilots ORDER BY name COLLATE NOCASE").fetchall()
    finally:
        conn.close()
    return [{"name": r[0], "enabled": bool(r[1])} for r in rows]


def set_enabled(name: str, enabled: bool) -> None:
    """Turn a pilot on or off, creating it if new."""
    conn = _connect()
    try:
        conn.execute(_CREATE)
        conn.execute(
            "INSERT INTO pilots (name, enabled) VALUES (?, ?) "
            "ON CONFLICT(name) DO UPDATE SET enabled = excluded.enabled",
            (name, int(bool(enabled))),
        )
        conn.commit()
    finally:
        conn.close()
