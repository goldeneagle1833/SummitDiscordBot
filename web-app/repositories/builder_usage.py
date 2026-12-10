"""Deck builder usage log for the admin Deck Builder Usage page.

One row per (day, event, detail, visitor) with a running count `n`, so the
page can show both "how many times" and "how many people". The visitor is
the logged-in player (u:<id>) or an anonymous hash of IP + browser, the same
key the view counters use. `user_id` keeps the raw login id so the page can
leave admins out. No deck lists or card names are stored, only counts.
"""

import logging
import sqlite3
from datetime import datetime, timedelta, timezone

import webapp_config

logger = logging.getLogger(__name__)

_ready_paths: set[str] = set()


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def start_day(days: int | None, today: str | None = None) -> str | None:
    """First day of a `days`-long window ending today (None = all time)."""
    if not days:
        return None
    today = today or _today()
    return (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=days - 1)).strftime("%Y-%m-%d")


class BuilderUsageRepository:
    def _connect(self) -> sqlite3.Connection:
        path = str(webapp_config.ANALYTICS_DB_PATH)
        conn = sqlite3.connect(path, timeout=5)
        if path not in _ready_paths:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS builder_events (
                    day TEXT NOT NULL,
                    event TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT '',
                    visitor TEXT NOT NULL,
                    user_id TEXT,
                    n INTEGER NOT NULL DEFAULT 1,
                    PRIMARY KEY (day, event, detail, visitor)
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_builder_events_day ON builder_events (day)")
            conn.commit()
            _ready_paths.add(path)
        return conn

    def record(self, event: str, visitor: str, detail: str = "", user_id: str | None = None,
               day: str | None = None) -> bool:
        """Add one to today's count for this event + visitor. Never raises."""
        try:
            conn = self._connect()
            try:
                conn.execute(
                    """INSERT INTO builder_events (day, event, detail, visitor, user_id, n)
                       VALUES (?, ?, ?, ?, ?, 1)
                       ON CONFLICT (day, event, detail, visitor) DO UPDATE SET n = n + 1""",
                    (day or _today(), event, detail or "", visitor, user_id),
                )
                conn.commit()
                return True
            finally:
                conn.close()
        except sqlite3.Error as e:
            logger.warning("Could not record deck builder event %s: %s", event, e)
            return False

    def rows(self, start: str | None = None):
        """(day, event, detail, visitor, user_id, n) rows from `start` on."""
        conn = self._connect()
        try:
            where, args = (" WHERE day >= ?", (start,)) if start else ("", ())
            return conn.execute(
                f"SELECT day, event, detail, visitor, user_id, n FROM builder_events{where}", args,
            ).fetchall()
        finally:
            conn.close()

    def first_day(self) -> str | None:
        conn = self._connect()
        try:
            day, = conn.execute("SELECT MIN(day) FROM builder_events").fetchone()
            return day
        finally:
            conn.close()

    def page_visits(self, start: str | None = None):
        """(path, day, session_id, user_id) for deck builder pages from the site's page tracking.

        session_page_views records every page the site opens (with its session
        and logged-in player) and goes back well before this page existed, so
        visits need no backfill.
        """
        conn = self._connect()
        try:
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='session_page_views'"
            ).fetchone()
            if not exists:
                return []
            where = "(path = '/deck-builder' OR path LIKE '/deck-builder/%' OR path LIKE '/decks/%')"
            args: tuple = ()
            if start:
                where += " AND timestamp >= ?"
                args = (start,)
            return conn.execute(
                f"SELECT path, substr(timestamp, 1, 10), session_id, user_id FROM session_page_views WHERE {where}",
                args,
            ).fetchall()
        finally:
            conn.close()
