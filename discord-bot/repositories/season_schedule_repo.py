"""Seasons queued to start by themselves (elo.db ``scheduled_seasons``).

An admin queues the next constructed season (name, Elo mode, rating system,
start and end time) and, separately, the next Limited season (name and
start time). The season schedule job starts each one once its start time has
passed. One pending row per kind: queuing again replaces it.
"""

import datetime
import sqlite3

KINDS = ("constructed", "limited")


def _connect(db_path: str = "elo.db") -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """CREATE TABLE IF NOT EXISTS scheduled_seasons (
               schedule_id INTEGER PRIMARY KEY AUTOINCREMENT,
               kind TEXT NOT NULL,
               event_name TEXT NOT NULL,
               elo_mode TEXT,
               rating_system TEXT,
               start_at INTEGER NOT NULL,
               end_at INTEGER,
               created_by TEXT,
               created_at TEXT NOT NULL,
               status TEXT NOT NULL DEFAULT 'pending',
               started_at TEXT,
               event_id INTEGER,
               note TEXT
           )"""
    )
    return conn


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def schedule(kind: str, event_name: str, start_at: int, end_at: int | None = None,
             elo_mode: str | None = None, rating_system: str | None = None,
             created_by=None, db_path: str = "elo.db") -> dict:
    """Queue a season; any pending one of the same kind is replaced."""
    if kind not in KINDS:
        raise ValueError(f"Unknown season kind '{kind}'")
    with _connect(db_path) as conn:
        conn.execute(
            "UPDATE scheduled_seasons SET status = 'replaced', note = ? "
            "WHERE kind = ? AND status = 'pending'",
            (f"replaced {_now()}", kind),
        )
        cur = conn.execute(
            """INSERT INTO scheduled_seasons
                   (kind, event_name, elo_mode, rating_system, start_at, end_at, created_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (kind, event_name, elo_mode, rating_system, int(start_at),
             int(end_at) if end_at else None, str(created_by) if created_by else None, _now()),
        )
        schedule_id = cur.lastrowid
    return get(schedule_id, db_path)


def get(schedule_id: int, db_path: str = "elo.db") -> dict | None:
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM scheduled_seasons WHERE schedule_id = ?", (schedule_id,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def pending(kind: str | None = None, db_path: str = "elo.db") -> list[dict]:
    """Pending seasons, soonest first."""
    conn = _connect(db_path)
    try:
        if kind:
            rows = conn.execute(
                "SELECT * FROM scheduled_seasons WHERE status = 'pending' AND kind = ? ORDER BY start_at",
                (kind,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM scheduled_seasons WHERE status = 'pending' ORDER BY start_at"
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def due(now: float | None = None, db_path: str = "elo.db") -> list[dict]:
    """Pending seasons whose start time has passed."""
    now = datetime.datetime.now().timestamp() if now is None else now
    return [row for row in pending(db_path=db_path) if row["start_at"] <= now]


def cancel(kind: str, db_path: str = "elo.db") -> int:
    """Drop the pending season of this kind. Returns how many were dropped."""
    with _connect(db_path) as conn:
        cur = conn.execute(
            "UPDATE scheduled_seasons SET status = 'cancelled', note = ? "
            "WHERE kind = ? AND status = 'pending'",
            (f"cancelled {_now()}", kind),
        )
        return cur.rowcount


def mark_started(schedule_id: int, event_id: int | None, db_path: str = "elo.db") -> None:
    with _connect(db_path) as conn:
        conn.execute(
            "UPDATE scheduled_seasons SET status = 'started', started_at = ?, event_id = ? "
            "WHERE schedule_id = ?",
            (_now(), event_id, schedule_id),
        )


def set_note(schedule_id: int, note: str | None, db_path: str = "elo.db") -> None:
    with _connect(db_path) as conn:
        conn.execute(
            "UPDATE scheduled_seasons SET note = ? WHERE schedule_id = ?", (note, schedule_id)
        )
