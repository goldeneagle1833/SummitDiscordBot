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


# Players added to a pilot one by one (Admin > Pilots): the pilot is on for
# them even while it is off for everyone else. Web-side table only.
_CREATE_USERS = """CREATE TABLE IF NOT EXISTS pilot_users (
    pilot_name TEXT NOT NULL,
    user_id TEXT NOT NULL,
    display_name TEXT,
    added_by TEXT,
    added_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (pilot_name, user_id)
)"""


def list_users(name: str | None = None) -> list[dict]:
    """Players added to one pilot (or every pilot), oldest first."""
    conn = _connect()
    try:
        conn.execute(_CREATE_USERS)
        sql = "SELECT pilot_name, user_id, display_name, added_at FROM pilot_users"
        args: tuple = ()
        if name is not None:
            sql += " WHERE pilot_name = ?"
            args = (name,)
        rows = conn.execute(sql + " ORDER BY added_at, rowid", args).fetchall()
    finally:
        conn.close()
    return [{"pilot": r[0], "user_id": r[1], "display_name": r[2], "added_at": r[3]} for r in rows]


def has_user(name: str, user_id: str) -> bool:
    """True when this player was added to the pilot. A missing table reads as no."""
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT 1 FROM pilot_users WHERE pilot_name = ? AND user_id = ?", (name, str(user_id))
        ).fetchone()
    except sqlite3.OperationalError:
        return False
    finally:
        conn.close()
    return row is not None


def add_user(name: str, user_id: str, display_name: str | None, added_by: str | None = None) -> None:
    conn = _connect()
    try:
        conn.execute(_CREATE_USERS)
        conn.execute(
            "INSERT INTO pilot_users (pilot_name, user_id, display_name, added_by) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(pilot_name, user_id) DO UPDATE SET display_name = excluded.display_name",
            (name, str(user_id), display_name, added_by),
        )
        conn.commit()
    finally:
        conn.close()


def remove_user(name: str, user_id: str) -> bool:
    conn = _connect()
    try:
        conn.execute(_CREATE_USERS)
        cur = conn.execute("DELETE FROM pilot_users WHERE pilot_name = ? AND user_id = ?", (name, str(user_id)))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def rename_pilot(old: str, new: str) -> None:
    """Move a renamed pilot's switch and added players to its new name (once; no-op after)."""
    conn = _connect()
    try:
        conn.execute(_CREATE)
        conn.execute(_CREATE_USERS)
        if conn.execute("SELECT 1 FROM pilots WHERE name = ?", (new,)).fetchone() is None:
            conn.execute("UPDATE pilots SET name = ? WHERE name = ?", (new, old))
        conn.execute("UPDATE OR IGNORE pilot_users SET pilot_name = ? WHERE pilot_name = ?", (new, old))
        conn.execute("DELETE FROM pilot_users WHERE pilot_name = ?", (old,))
        conn.execute("DELETE FROM pilots WHERE name = ?", (old,))
        conn.commit()
    except sqlite3.OperationalError:
        pass
    finally:
        conn.close()
