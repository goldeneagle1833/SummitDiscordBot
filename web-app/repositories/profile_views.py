"""Profile view counts: how many people opened a player's profile page.

One row per (profile, visitor, day), so a visitor who refreshes or comes
back the same day counts once. Visitors are a logged-in player's id or,
for logged-out visitors, a salted hash of their IP + browser (never the
IP itself). The owner's own visits are never recorded.
"""

import hashlib
import logging
import sqlite3
from datetime import datetime, timedelta, timezone

import webapp_config

logger = logging.getLogger(__name__)

_ready_paths: set[str] = set()


def visitor_key(user_id: str | None, ip: str | None, user_agent: str | None) -> str | None:
    """A stable, anonymous key for the visitor, or None when we can't tell who it is."""
    if user_id:
        return f"u:{user_id}"
    if not ip:
        return None
    salt = str(getattr(webapp_config, "SECRET_KEY", ""))
    digest = hashlib.sha256(f"{salt}|{ip}|{user_agent or ''}".encode()).hexdigest()
    return f"a:{digest[:32]}"


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class ProfileViewsRepository:
    def _connect(self) -> sqlite3.Connection:
        path = str(webapp_config.ANALYTICS_DB_PATH)
        # Two gunicorn workers write here; wait for a lock instead of failing
        conn = sqlite3.connect(path, timeout=5)
        if path not in _ready_paths:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS profile_views (
                    profile_id TEXT NOT NULL,
                    visitor TEXT NOT NULL,
                    day TEXT NOT NULL,
                    PRIMARY KEY (profile_id, visitor, day)
                )
            """)
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_profile_views_profile_day ON profile_views (profile_id, day)"
            )
            conn.commit()
            _ready_paths.add(path)
        return conn

    def record(self, profile_id: str, visitor: str, day: str | None = None) -> bool:
        """Count one view; False when this visitor already counted today."""
        try:
            conn = self._connect()
            try:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO profile_views (profile_id, visitor, day) VALUES (?, ?, ?)",
                    (str(profile_id), visitor, day or _today()),
                )
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()
        except sqlite3.Error as e:
            logger.warning("Could not record profile view for %s: %s", profile_id, e)
            return False

    def counts(self, profile_id: str, today: str | None = None) -> dict:
        """{"total", "last_7_days", "since"} for one profile (since = first counted day or None)."""
        today = today or _today()
        week_start = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=6)).strftime("%Y-%m-%d")
        conn = self._connect()
        try:
            total, week, since = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(day >= ?), 0), MIN(day) FROM profile_views WHERE profile_id = ?",
                (week_start, str(profile_id)),
            ).fetchone()
        finally:
            conn.close()
        return {"total": total, "last_7_days": week, "since": since}
