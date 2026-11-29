"""Repository for site analytics data access."""

import json
import re
import sqlite3
import logging
import time
from collections import defaultdict
from datetime import datetime, timedelta

from webapp_config import ANALYTICS_DB_PATH

logger = logging.getLogger(__name__)

# Throttle persist_expired_sessions to run at most once per 60 seconds
# -inf, not 0: time.monotonic() counts from boot, so a fresh machine can read under 60
_last_persist_time = float("-inf")
_PERSIST_INTERVAL = 60

# Browsers send a heartbeat every 60 s while the tab is visible and in use
# (it stops while the tab is hidden or idle). A session counts as "active
# now" if it checked in within ACTIVE_WINDOW_SECONDS, and ends once it has
# been quiet for SESSION_EXPIRE_SECONDS.
HEARTBEAT_INTERVAL_SECONDS = 60
ACTIVE_WINDOW_SECONDS = 90
SESSION_EXPIRE_SECONDS = 150


# Site routes with ids in them (from frontend/src/App.jsx), most specific first.
# Fixed pages that share a prefix are listed in _STATIC_PAGES so they keep their name.
_STATIC_PAGES = {"/top-8/compare", "/meta-report/email"}
_PAGE_PATTERNS = [
    (re.compile(r"^/player/[^/]+/avatar/[^/]+/?$"), "/player/:id/avatar/:name"),
    (re.compile(r"^/deck-snapshot/[^/]+/[^/]+/?$"), "/deck-snapshot/:match/:player"),
    (re.compile(r"^/admin/store/orders/[^/]+/print/?$"), "/admin/store/orders/:id/print"),
    (re.compile(r"^/admin/chart/[^/]+/?$"), "/admin/chart/:chart"),
    (re.compile(r"^/elo/server/[^/]+/?$"), "/elo/server/:id"),
    (re.compile(r"^/player/[^/]+/?$"), "/player/:id"),
    (re.compile(r"^/deck-stats/[^/]+/?$"), "/deck-stats/:id"),
    (re.compile(r"^/season/[^/]+/?$"), "/season/:id"),
    (re.compile(r"^/brackets/[^/]+/?$"), "/brackets/:slug"),
    (re.compile(r"^/top-8/[^/]+/?$"), "/top-8/:event"),
    (re.compile(r"^/stats/[^/]+/?$"), "/stats/:event"),
    (re.compile(r"^/meta-report/[^/]+/?$"), "/meta-report/:report"),
    (re.compile(r"^/deck-rec/[^/]+/?$"), "/deck-rec/:deck"),
    (re.compile(r"^/avatar/[^/]+/?$"), "/avatar/:name"),
    (re.compile(r"^/card/[^/]+/?$"), "/card/:name"),
]


def page_pattern(path: str) -> str:
    """The page a URL belongs to, with ids folded into placeholders."""
    if path in _STATIC_PAGES:
        return path
    for regex, name in _PAGE_PATTERNS:
        if regex.match(path):
            return name
    return path


class AnalyticsRepository:
    """Data access for page views and banner clicks."""

    def _connect(self):
        # Two gunicorn workers plus the bot write here; wait for a lock instead
        # of failing the insert immediately.
        return sqlite3.connect(str(ANALYTICS_DB_PATH), timeout=5)

    def log_page_view(self, path: str, user_agent: str | None, referrer: str | None):
        """Record a page view."""
        try:
            conn = self._connect()
            conn.execute(
                "INSERT INTO page_views (path, user_agent, referrer) VALUES (?, ?, ?)",
                (path, user_agent, referrer),
            )
            conn.commit()
            conn.close()
        except Exception as e:
            logger.debug(f"Failed to log page view: {e}")

    def log_banner_click(self, banner_type: str):
        """Record a banner click."""
        try:
            conn = self._connect()
            conn.execute(
                "INSERT INTO banner_clicks (banner_type) VALUES (?)",
                (banner_type,),
            )
            conn.commit()
            conn.close()
        except Exception as e:
            logger.debug(f"Failed to log banner click: {e}")

    def get_page_view_stats(self, hours: int | None = None) -> dict:
        """Get page view statistics, optionally filtered by time range.

        Returns dict with total count, top pages, and daily breakdown.
        """
        conn = self._connect()
        cur = conn.cursor()

        where = ""
        params = ()
        if hours:
            cutoff = (datetime.utcnow() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
            where = "WHERE timestamp >= ?"
            params = (cutoff,)

        # Total views
        cur.execute(f"SELECT COUNT(*) FROM page_views {where}", params)
        total = cur.fetchone()[0]

        # Top pages
        cur.execute(
            f"SELECT path, COUNT(*) as cnt FROM page_views {where} GROUP BY path ORDER BY cnt DESC LIMIT 15",
            params,
        )
        top_pages = [{"path": r[0], "count": r[1]} for r in cur.fetchall()]

        # Daily breakdown
        limit = " LIMIT 30" if hours else ""
        cur.execute(
            f"SELECT date(timestamp) as day, COUNT(*) as cnt FROM page_views {where} GROUP BY day ORDER BY day DESC{limit}",
            params,
        )
        daily = [{"date": r[0], "count": r[1]} for r in cur.fetchall()]

        conn.close()
        return {"total": total, "top_pages": top_pages, "daily": daily}

    def get_page_view_export(self, hours: int | None = None) -> dict:
        """Every page's views and visitors for the CSV export.

        Returns {"paths": [...], "pages": [...]}: one row per exact URL, and
        one row per page with player/card/event ids folded together
        (/player/123 and /player/456 both count toward /player/:id).
        Visitors are distinct browser sessions.
        """
        self._ensure_session_views_table()
        where = ""
        params = ()
        if hours:
            cutoff = (datetime.utcnow() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
            where = "WHERE timestamp >= ?"
            params = (cutoff,)

        conn = self._connect()
        try:
            views = dict(conn.execute(
                f"SELECT path, COUNT(*) FROM page_views {where} GROUP BY path", params,
            ).fetchall())
            path_visitors = {}
            page_sessions = defaultdict(set)
            for path, session_id in conn.execute(
                f"SELECT path, session_id FROM session_page_views {where}", params,
            ):
                path_visitors.setdefault(path, set()).add(session_id)
                page_sessions[page_pattern(path)].add(session_id)
        finally:
            conn.close()

        paths = sorted(
            ({"path": path, "page": page_pattern(path), "views": views.get(path, 0),
              "visitors": len(path_visitors.get(path, ()))}
             for path in set(views) | set(path_visitors)),
            key=lambda r: (-r["views"], r["path"]),
        )
        grouped = {}
        for r in paths:
            g = grouped.setdefault(r["page"], {"page": r["page"], "views": 0, "urls": 0})
            g["views"] += r["views"]
            g["urls"] += 1
        pages = sorted(grouped.values(), key=lambda g: (-g["views"], g["page"]))
        for g in pages:
            g["visitors"] = len(page_sessions.get(g["page"], ()))
        return {"paths": paths, "pages": pages}

    def get_daily_active_users(self, hours: int | None = None) -> dict:
        """Daily active users from session page views.

        Two counts per day:
        - ``visitors``: distinct browser sessions that viewed a page
        - ``users``: distinct logged-in accounts (``user_id``) that viewed a page

        Returns ``{"daily": [{date, visitors, users}, ...] (newest first),
        "today": {...}, "avg_7d": {...}, "avg_30d": {...}}``. Days with no
        traffic are absent from ``daily`` and count as zero in the averages.
        """
        self._ensure_session_views_table()
        conn = self._connect()
        cur = conn.cursor()

        where = ""
        params: tuple = ()
        if hours:
            cutoff = (datetime.utcnow() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
            where = "WHERE timestamp >= ?"
            params = (cutoff,)

        limit = " LIMIT 90" if hours else ""
        cur.execute(
            f"""SELECT date(timestamp) AS day,
                       COUNT(DISTINCT session_id) AS visitors,
                       COUNT(DISTINCT CASE WHEN user_id IS NOT NULL AND user_id != '' THEN user_id END) AS users
                  FROM session_page_views {where}
                 GROUP BY day
                 ORDER BY day DESC{limit}""",
            params,
        )
        daily = [{"date": r[0], "visitors": r[1], "users": r[2]} for r in cur.fetchall()]
        conn.close()

        by_day = {d["date"]: d for d in daily}
        today = datetime.utcnow().date()

        def window(days: int) -> dict:
            keys = [(today - timedelta(days=i)).isoformat() for i in range(days)]
            visitors = sum(by_day.get(k, {}).get("visitors", 0) for k in keys)
            users = sum(by_day.get(k, {}).get("users", 0) for k in keys)
            return {"visitors": round(visitors / days, 1), "users": round(users / days, 1)}

        today_row = by_day.get(today.isoformat(), {"visitors": 0, "users": 0})
        return {
            "daily": daily,
            "today": {"visitors": today_row["visitors"], "users": today_row["users"]},
            "avg_7d": window(7),
            "avg_30d": window(30),
        }

    def get_banner_click_stats(self) -> dict:
        """Get banner click counts grouped by type."""
        conn = self._connect()
        cur = conn.cursor()

        cur.execute(
            "SELECT banner_type, COUNT(*) as cnt FROM banner_clicks GROUP BY banner_type ORDER BY cnt DESC"
        )
        by_type = [{"banner_type": r[0], "count": r[1]} for r in cur.fetchall()]

        cur.execute("SELECT COUNT(*) FROM banner_clicks")
        total = cur.fetchone()[0]

        conn.close()
        return {"total": total, "by_type": by_type}

    # --- Active Sessions ---

    def _ensure_active_sessions_table(self):
        """Create active_sessions table if it doesn't exist, with all columns."""
        conn = self._connect()
        conn.execute("""
            CREATE TABLE IF NOT EXISTS active_sessions (
                session_id TEXT PRIMARY KEY,
                first_seen TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
                last_seen TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
                ip TEXT,
                user_agent TEXT,
                path TEXT,
                timezone TEXT
            )
        """)
        # Add columns if upgrading from old schema
        cur = conn.execute("PRAGMA table_info(active_sessions)")
        columns = {row[1] for row in cur.fetchall()}
        for col, col_type in [("first_seen", "TEXT"), ("ip", "TEXT"),
                              ("user_agent", "TEXT"), ("path", "TEXT"),
                              ("timezone", "TEXT")]:
            if col not in columns:
                conn.execute(f"ALTER TABLE active_sessions ADD COLUMN {col} {col_type}")
        conn.commit()
        conn.close()

    def record_heartbeat(self, session_id: str, ip: str | None = None,
                         user_agent: str | None = None, path: str | None = None,
                         timezone: str | None = None):
        """Record or update a session heartbeat with metadata."""
        global _last_persist_time
        try:
            self._ensure_active_sessions_table()
            conn = self._connect()
            conn.execute(
                """INSERT INTO active_sessions (session_id, first_seen, last_seen, ip, user_agent, path, timezone)
                   VALUES (?, strftime('%Y-%m-%d %H:%M:%S', 'now'), strftime('%Y-%m-%d %H:%M:%S', 'now'), ?, ?, ?, ?)
                   ON CONFLICT(session_id)
                   DO UPDATE SET last_seen = strftime('%Y-%m-%d %H:%M:%S', 'now'),
                                ip = COALESCE(excluded.ip, active_sessions.ip),
                                user_agent = COALESCE(excluded.user_agent, active_sessions.user_agent),
                                path = COALESCE(excluded.path, active_sessions.path),
                                timezone = COALESCE(excluded.timezone, active_sessions.timezone)""",
                (session_id, ip, user_agent, path, timezone),
            )
            conn.commit()
            conn.close()
        except Exception as e:
            logger.debug(f"Failed to record heartbeat: {e}")

        # Save ended sessions to completed_sessions and clear them from
        # active_sessions, at most once per 60 seconds (separate transaction).
        # Saving happens before clearing so Session Analytics gets every visit.
        now = time.monotonic()
        if now - _last_persist_time >= _PERSIST_INTERVAL:
            _last_persist_time = now
            try:
                self.persist_expired_sessions()
            except Exception as e:
                logger.debug(f"Failed to persist sessions: {e}")
            # Safety net: if saving keeps failing, don't let the table grow forever.
            try:
                conn = self._connect()
                conn.execute(
                    "DELETE FROM active_sessions WHERE last_seen < strftime('%Y-%m-%d %H:%M:%S', 'now', '-1 day')"
                )
                conn.commit()
                conn.close()
            except Exception as e:
                logger.debug(f"Failed to clear old active sessions: {e}")

    def get_active_user_count(self) -> int:
        """Get the number of active users (heartbeat within ACTIVE_WINDOW_SECONDS)."""
        try:
            self._ensure_active_sessions_table()
            conn = self._connect()
            cur = conn.cursor()
            cur.execute(
                "SELECT COUNT(*) FROM active_sessions WHERE last_seen >= strftime('%Y-%m-%d %H:%M:%S', 'now', ?)",
                (f"-{ACTIVE_WINDOW_SECONDS} seconds",),
            )
            count = cur.fetchone()[0]
            conn.close()
            return count
        except Exception:
            return 0

    def get_active_sessions(self) -> list[dict]:
        """Get all active sessions with full metadata."""
        try:
            self._ensure_active_sessions_table()
            conn = self._connect()
            cur = conn.cursor()
            cur.execute(
                """SELECT session_id, first_seen, last_seen, ip, user_agent, path, timezone
                   FROM active_sessions
                   WHERE last_seen >= strftime('%Y-%m-%d %H:%M:%S', 'now', ?)
                   ORDER BY last_seen DESC""",
                (f"-{SESSION_EXPIRE_SECONDS} seconds",),
            )
            sessions = []
            for r in cur.fetchall():
                sessions.append({
                    "session_id": r[0][:8] + "...",
                    "first_seen": r[1],
                    "last_seen": r[2],
                    "ip": r[3],
                    "user_agent": r[4],
                    "path": r[5],
                    "timezone": r[6],
                })
            conn.close()
            return sessions
        except Exception:
            return []

    # --- Unique Visitors (IP-based) ---

    _unique_visitors_ready = False

    def _ensure_unique_visitors_table(self):
        """Create unique_visitors table if it doesn't exist."""
        if AnalyticsRepository._unique_visitors_ready:
            return
        conn = self._connect()
        conn.execute("""
            CREATE TABLE IF NOT EXISTS unique_visitors (
                ip TEXT PRIMARY KEY,
                first_seen TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
                last_seen TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
                visit_count INTEGER NOT NULL DEFAULT 1,
                user_agent TEXT,
                timezone TEXT
            )
        """)
        conn.commit()
        conn.close()
        AnalyticsRepository._unique_visitors_ready = True

    def record_unique_visitor(self, ip: str, user_agent: str | None = None,
                              timezone: str | None = None):
        """Record a visitor IP. Increments visit_count for returning visitors."""
        if not ip:
            return
        try:
            self._ensure_unique_visitors_table()
            conn = self._connect()
            conn.execute(
                """INSERT INTO unique_visitors (ip, user_agent, timezone)
                   VALUES (?, ?, ?)
                   ON CONFLICT(ip)
                   DO UPDATE SET last_seen = strftime('%Y-%m-%d %H:%M:%S', 'now'),
                                visit_count = visit_count + 1,
                                user_agent = COALESCE(excluded.user_agent, unique_visitors.user_agent),
                                timezone = COALESCE(excluded.timezone, unique_visitors.timezone)""",
                (ip, user_agent, timezone),
            )
            conn.commit()
            conn.close()
        except Exception as e:
            logger.debug(f"Failed to record unique visitor: {e}")

    def get_unique_visitor_stats(self) -> dict:
        """Get unique visitor statistics."""
        try:
            self._ensure_unique_visitors_table()
            conn = self._connect()
            cur = conn.cursor()

            cur.execute("SELECT COUNT(*) FROM unique_visitors")
            total = cur.fetchone()[0]

            cur.execute(
                "SELECT COUNT(*) FROM unique_visitors WHERE date(first_seen) = date('now')"
            )
            today = cur.fetchone()[0]

            cur.execute(
                "SELECT COUNT(*) FROM unique_visitors WHERE first_seen >= date('now', '-7 days')"
            )
            this_week = cur.fetchone()[0]

            cur.execute(
                "SELECT COUNT(*) FROM unique_visitors WHERE first_seen >= date('now', '-30 days')"
            )
            this_month = cur.fetchone()[0]

            cur.execute(
                """SELECT date(first_seen) as day, COUNT(*) as cnt
                   FROM unique_visitors
                   WHERE first_seen >= date('now', '-30 days')
                   GROUP BY day ORDER BY day"""
            )
            daily_new = [{"date": r[0], "count": r[1]} for r in cur.fetchall()]

            cur.execute(
                """SELECT strftime('%Y-%W', first_seen) as week, COUNT(*) as cnt
                   FROM unique_visitors
                   GROUP BY week ORDER BY week"""
            )
            weekly_new = [{"week": r[0], "count": r[1]} for r in cur.fetchall()]

            cur.execute("SELECT COUNT(*) FROM unique_visitors WHERE visit_count > 1")
            returning = cur.fetchone()[0]

            cur.execute(
                """SELECT ip, first_seen, last_seen, visit_count, user_agent, timezone
                   FROM unique_visitors ORDER BY visit_count DESC LIMIT 20"""
            )
            top_visitors = [{
                "ip": r[0], "first_seen": r[1], "last_seen": r[2],
                "visit_count": r[3], "user_agent": r[4], "timezone": r[5],
            } for r in cur.fetchall()]

            conn.close()
            return {
                "total": total, "today": today, "this_week": this_week,
                "this_month": this_month, "returning": returning,
                "daily_new": daily_new, "weekly_new": weekly_new,
                "top_visitors": top_visitors,
            }
        except Exception as e:
            logger.debug(f"Failed to get unique visitor stats: {e}")
            return {"total": 0, "today": 0, "this_week": 0, "this_month": 0,
                    "returning": 0, "daily_new": [], "weekly_new": [], "top_visitors": []}

    # --- Session Page Views (User Journeys) ---

    _session_views_ready = False

    def _ensure_session_views_table(self):
        """Create session_page_views table if it doesn't exist."""
        if AnalyticsRepository._session_views_ready:
            return
        conn = self._connect()
        conn.execute("""
            CREATE TABLE IF NOT EXISTS session_page_views (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                path TEXT NOT NULL,
                timestamp TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
                user_id TEXT,
                username TEXT
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_spv_session
            ON session_page_views(session_id)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_spv_timestamp
            ON session_page_views(timestamp DESC)
        """)
        conn.commit()
        conn.close()
        AnalyticsRepository._session_views_ready = True

    def record_session_page_view(self, session_id: str, path: str,
                                  user_id: str | None = None,
                                  username: str | None = None):
        """Record a page view within a session for journey tracking."""
        try:
            self._ensure_session_views_table()
            conn = self._connect()
            conn.execute(
                "INSERT INTO session_page_views (session_id, path, user_id, username) VALUES (?, ?, ?, ?)",
                (session_id, path, user_id, username),
            )
            conn.commit()
            conn.close()
        except Exception as e:
            logger.debug(f"Failed to record session page view: {e}")

    # --- Completed Sessions (persisted for historical analytics) ---

    _completed_sessions_ready = False

    def _ensure_completed_sessions_table(self):
        """Create completed_sessions table if it doesn't exist."""
        if AnalyticsRepository._completed_sessions_ready:
            return
        conn = self._connect()
        conn.execute("""
            CREATE TABLE IF NOT EXISTS completed_sessions (
                session_id TEXT PRIMARY KEY,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                ip TEXT,
                user_agent TEXT,
                timezone TEXT,
                page_count INTEGER NOT NULL DEFAULT 1,
                duration_seconds INTEGER NOT NULL DEFAULT 0,
                user_id TEXT,
                username TEXT
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_cs_first_seen
            ON completed_sessions(first_seen DESC)
        """)
        conn.commit()
        conn.close()
        AnalyticsRepository._completed_sessions_ready = True

    def persist_expired_sessions(self):
        """Move expired active sessions to completed_sessions for historical analysis.

        Called during heartbeat cleanup. Sessions quiet for SESSION_EXPIRE_SECONDS
        are saved, then removed from active_sessions in the same transaction.
        A visit that comes back later (tab hidden for a while, then reopened)
        keeps its session id, so its time is added to the saved row rather
        than replacing it.
        """
        try:
            self._ensure_completed_sessions_table()
            self._ensure_session_views_table()
            conn = self._connect()
            cur = conn.cursor()

            # Find expired sessions
            cur.execute(
                """SELECT session_id, first_seen, last_seen, ip, user_agent, timezone
                   FROM active_sessions
                   WHERE last_seen < strftime('%Y-%m-%d %H:%M:%S', 'now', ?)""",
                (f"-{SESSION_EXPIRE_SECONDS} seconds",),
            )
            expired = cur.fetchall()

            for row in expired:
                sid, first_seen, last_seen, ip, ua, tz = row
                # Calculate page count from session_page_views
                cur.execute(
                    "SELECT COUNT(*) FROM session_page_views WHERE session_id = ?",
                    (sid,),
                )
                page_count = cur.fetchone()[0] or 1

                # Get user_id/username from session page views if available
                cur.execute(
                    "SELECT user_id, username FROM session_page_views WHERE session_id = ? AND user_id IS NOT NULL LIMIT 1",
                    (sid,),
                )
                user_row = cur.fetchone()
                user_id = user_row[0] if user_row else None
                username = user_row[1] if user_row else None

                # Calculate duration
                try:
                    fs = datetime.strptime(first_seen, "%Y-%m-%d %H:%M:%S")
                    ls = datetime.strptime(last_seen, "%Y-%m-%d %H:%M:%S")
                    duration_secs = int((ls - fs).total_seconds())
                except (ValueError, TypeError):
                    duration_secs = 0

                conn.execute(
                    """INSERT INTO completed_sessions
                       (session_id, first_seen, last_seen, ip, user_agent, timezone,
                        page_count, duration_seconds, user_id, username)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(session_id) DO UPDATE SET
                           last_seen = excluded.last_seen,
                           page_count = excluded.page_count,
                           duration_seconds = completed_sessions.duration_seconds + excluded.duration_seconds,
                           user_id = COALESCE(excluded.user_id, completed_sessions.user_id),
                           username = COALESCE(excluded.username, completed_sessions.username)""",
                    (sid, first_seen, last_seen, ip, ua, tz,
                     page_count, duration_secs, user_id, username),
                )
                conn.execute(
                    "DELETE FROM active_sessions WHERE session_id = ? AND last_seen = ?",
                    (sid, last_seen),
                )

            conn.commit()
            conn.close()
        except Exception as e:
            logger.debug(f"Failed to persist expired sessions: {e}")

    def get_session_analytics(self, hours: int | None = None) -> dict:
        """Get session-level analytics: bounce rate, avg duration, journeys, referrers."""
        self._ensure_completed_sessions_table()
        self._ensure_session_views_table()
        conn = self._connect()
        cur = conn.cursor()

        where = ""
        params = ()
        if hours:
            cutoff = (datetime.utcnow() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
            where = "WHERE first_seen >= ?"
            params = (cutoff,)

        # Total sessions
        cur.execute(f"SELECT COUNT(*) FROM completed_sessions {where}", params)
        total_sessions = cur.fetchone()[0]

        # Bounce rate (sessions with only 1 page)
        cur.execute(
            f"SELECT COUNT(*) FROM completed_sessions {where + ' AND' if where else 'WHERE'} page_count = 1",
            params,
        )
        bounces = cur.fetchone()[0]
        bounce_rate = round(bounces / total_sessions * 100, 1) if total_sessions else 0

        # Average session duration
        cur.execute(
            f"SELECT AVG(duration_seconds) FROM completed_sessions {where + ' AND' if where else 'WHERE'} duration_seconds > 0",
            params,
        )
        avg_duration = round(cur.fetchone()[0] or 0)

        # Average pages per session
        cur.execute(
            f"SELECT AVG(page_count) FROM completed_sessions {where}",
            params,
        )
        avg_pages = round(cur.fetchone()[0] or 0, 1)

        # Sessions per day
        pv_where = ""
        pv_params = ()
        if hours:
            cutoff = (datetime.utcnow() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
            pv_where = "WHERE first_seen >= ?"
            pv_params = (cutoff,)
        cur.execute(
            f"""SELECT date(first_seen) as day, COUNT(*) as cnt,
                       AVG(duration_seconds) as avg_dur,
                       SUM(CASE WHEN page_count = 1 THEN 1 ELSE 0 END) as bounces
                FROM completed_sessions {pv_where}
                GROUP BY day ORDER BY day DESC LIMIT 30""",
            pv_params,
        )
        daily = [{
            "date": r[0], "sessions": r[1],
            "avg_duration": round(r[2] or 0),
            "bounce_rate": round(r[3] / r[1] * 100, 1) if r[1] else 0,
        } for r in cur.fetchall()]

        # Top referrers from page_views
        ref_where = ""
        ref_params = ()
        if hours:
            cutoff = (datetime.utcnow() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
            ref_where = "WHERE referrer IS NOT NULL AND referrer != '' AND timestamp >= ?"
            ref_params = (cutoff,)
        else:
            ref_where = "WHERE referrer IS NOT NULL AND referrer != ''"
        cur.execute(
            f"SELECT referrer, COUNT(*) as cnt FROM page_views {ref_where} GROUP BY referrer ORDER BY cnt DESC LIMIT 20",
            ref_params,
        )
        top_referrers = [{"referrer": r[0], "count": r[1]} for r in cur.fetchall()]

        # Recent user journeys (last 50 multi-page sessions)
        cur.execute(
            """SELECT cs.session_id, cs.first_seen, cs.last_seen, cs.page_count,
                      cs.duration_seconds, cs.user_id, cs.username, cs.user_agent
               FROM completed_sessions cs
               WHERE cs.page_count > 1
               ORDER BY cs.first_seen DESC LIMIT 50"""
        )
        journeys = []
        for r in cur.fetchall():
            sid = r[0]
            # Get the page sequence for this session
            cur.execute(
                "SELECT path, timestamp FROM session_page_views WHERE session_id = ? ORDER BY timestamp",
                (sid,),
            )
            pages = [{"path": p[0], "time": p[1]} for p in cur.fetchall()]
            journeys.append({
                "session_id": sid[:8] + "...",
                "first_seen": r[1],
                "last_seen": r[2],
                "page_count": r[3],
                "duration_seconds": r[4],
                "user_id": r[5],
                "username": r[6],
                "user_agent": r[7],
                "pages": pages,
            })

        # Logged-in user activity
        cur.execute(
            """SELECT username, user_id, COUNT(*) as sessions,
                      SUM(page_count) as total_pages,
                      AVG(duration_seconds) as avg_dur
               FROM completed_sessions
               WHERE user_id IS NOT NULL
               GROUP BY user_id ORDER BY sessions DESC LIMIT 25"""
        )
        logged_in_users = [{
            "username": r[0], "user_id": r[1], "sessions": r[2],
            "total_pages": r[3], "avg_duration": round(r[4] or 0),
        } for r in cur.fetchall()]

        # Entry pages (first page of each session)
        cur.execute(
            """SELECT spv.path, COUNT(*) as cnt
               FROM session_page_views spv
               INNER JOIN (
                   SELECT session_id, MIN(timestamp) as min_ts
                   FROM session_page_views
                   GROUP BY session_id
               ) first ON spv.session_id = first.session_id AND spv.timestamp = first.min_ts
               GROUP BY spv.path ORDER BY cnt DESC LIMIT 15"""
        )
        entry_pages = [{"path": r[0], "count": r[1]} for r in cur.fetchall()]

        # Exit pages (last page of each session)
        cur.execute(
            """SELECT spv.path, COUNT(*) as cnt
               FROM session_page_views spv
               INNER JOIN (
                   SELECT session_id, MAX(timestamp) as max_ts
                   FROM session_page_views
                   GROUP BY session_id
               ) last ON spv.session_id = last.session_id AND spv.timestamp = last.max_ts
               GROUP BY spv.path ORDER BY cnt DESC LIMIT 15"""
        )
        exit_pages = [{"path": r[0], "count": r[1]} for r in cur.fetchall()]

        conn.close()
        return {
            "total_sessions": total_sessions,
            "bounce_rate": bounce_rate,
            "avg_duration": avg_duration,
            "avg_pages": avg_pages,
            "daily": daily,
            "top_referrers": top_referrers,
            "journeys": journeys,
            "logged_in_users": logged_in_users,
            "entry_pages": entry_pages,
            "exit_pages": exit_pages,
        }

    # --- Promo Banners ---

    def _ensure_promo_table(self):
        """Create promo_banners table if it doesn't exist, and add images column if missing."""
        conn = self._connect()
        conn.execute("""
            CREATE TABLE IF NOT EXISTS promo_banners (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                subtitle TEXT,
                link TEXT NOT NULL,
                badge_text TEXT NOT NULL DEFAULT 'NEW',
                color TEXT NOT NULL DEFAULT 'blue',
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
                expires_at TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1,
                created_by TEXT,
                images TEXT
            )
        """)
        # Add images column if table existed before this migration
        cur = conn.execute("PRAGMA table_info(promo_banners)")
        columns = {row[1] for row in cur.fetchall()}
        if "images" not in columns:
            conn.execute("ALTER TABLE promo_banners ADD COLUMN images TEXT")
        conn.commit()
        conn.close()

    def create_banner(self, title: str, link: str, expires_at: str,
                      subtitle: str | None = None, badge_text: str = "NEW",
                      color: str = "blue", created_by: str | None = None,
                      images: str | None = None) -> int:
        """Create a new promo banner. Returns the banner ID.

        images: JSON array string of image URLs, e.g. '["url1","url2"]'
        """
        self._ensure_promo_table()
        conn = self._connect()
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO promo_banners (title, subtitle, link, badge_text, color, expires_at, created_by, images)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (title, subtitle, link, badge_text, color, expires_at, created_by, images),
        )
        conn.commit()
        banner_id = cur.lastrowid
        conn.close()
        return banner_id

    def get_active_banners(self) -> list[dict]:
        """Get all active, non-expired banners."""
        self._ensure_promo_table()
        conn = self._connect()
        cur = conn.cursor()
        cur.execute(
            """SELECT id, title, subtitle, link, badge_text, color, created_at, expires_at, images
               FROM promo_banners
               WHERE active = 1 AND expires_at > strftime('%Y-%m-%d %H:%M:%S', 'now')
               ORDER BY created_at DESC""",
        )
        banners = []
        for r in cur.fetchall():
            images = json.loads(r[8]) if r[8] else []
            banners.append({
                "id": r[0], "title": r[1], "subtitle": r[2], "link": r[3],
                "badge_text": r[4], "color": r[5], "created_at": r[6], "expires_at": r[7],
                "images": images,
            })
        conn.close()
        return banners

    def get_all_banners(self) -> list[dict]:
        """Get all banners (for admin view)."""
        self._ensure_promo_table()
        conn = self._connect()
        cur = conn.cursor()
        cur.execute(
            """SELECT id, title, subtitle, link, badge_text, color, created_at, expires_at, active, created_by, images
               FROM promo_banners ORDER BY created_at DESC""",
        )
        banners = []
        for r in cur.fetchall():
            images = json.loads(r[10]) if r[10] else []
            banners.append({
                "id": r[0], "title": r[1], "subtitle": r[2], "link": r[3],
                "badge_text": r[4], "color": r[5], "created_at": r[6], "expires_at": r[7],
                "active": bool(r[8]), "created_by": r[9], "images": images,
            })
        conn.close()
        return banners

    def delete_banner(self, banner_id: int) -> bool:
        """Delete a banner by ID. Returns True if found and deleted."""
        self._ensure_promo_table()
        conn = self._connect()
        cur = conn.cursor()
        cur.execute("DELETE FROM promo_banners WHERE id = ?", (banner_id,))
        conn.commit()
        deleted = cur.rowcount > 0
        conn.close()
        return deleted

    # --- Home promo carousel layout (order + on/off) ---

    def _ensure_promo_layout_table(self, conn):
        conn.execute("""
            CREATE TABLE IF NOT EXISTS promo_slide_layout (
                slot TEXT PRIMARY KEY,
                position INTEGER NOT NULL,
                hidden INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now'))
            )
        """)

    def get_promo_layout(self) -> dict:
        """Saved carousel order and hidden built-in slots.

        Returns {"order": [slot, ...], "hidden": [slot, ...]}. Slots are
        strings like "kudos", "new-event" or "promo-12". Banner slots are
        turned on/off with promo_banners.active instead of "hidden".
        """
        conn = self._connect()
        self._ensure_promo_layout_table(conn)
        rows = conn.execute(
            "SELECT slot, hidden FROM promo_slide_layout ORDER BY position, slot"
        ).fetchall()
        conn.commit()
        conn.close()
        return {
            "order": [r[0] for r in rows],
            "hidden": [r[0] for r in rows if r[1]],
        }

    def save_promo_layout(self, order: list[str], hidden: list[str]) -> None:
        """Replace the saved carousel order. hidden lists built-in slots kept off the carousel."""
        hidden_set = set(hidden)
        conn = self._connect()
        self._ensure_promo_layout_table(conn)
        conn.execute("DELETE FROM promo_slide_layout")
        seen = set()
        pos = 0
        for slot in order:
            if slot in seen:
                continue
            seen.add(slot)
            conn.execute(
                "INSERT INTO promo_slide_layout (slot, position, hidden) VALUES (?, ?, ?)",
                (slot, pos, 1 if slot in hidden_set else 0),
            )
            pos += 1
        # Hidden slots missing from the order still need saving
        for slot in hidden_set - seen:
            conn.execute(
                "INSERT INTO promo_slide_layout (slot, position, hidden) VALUES (?, ?, 1)",
                (slot, pos),
            )
            pos += 1
        conn.commit()
        conn.close()

    def get_unexpired_banners(self) -> list[dict]:
        """Every banner that has not expired, on or off (for the promo order tool)."""
        return [
            b for b in self.get_all_banners()
            if b["expires_at"] > time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())
        ]

    def set_banner_active(self, banner_id: int, active: bool) -> bool:
        """Turn a banner on or off. Returns True if the banner exists."""
        self._ensure_promo_table()
        conn = self._connect()
        cur = conn.execute(
            "UPDATE promo_banners SET active = ? WHERE id = ?", (1 if active else 0, banner_id)
        )
        conn.commit()
        found = cur.rowcount > 0
        conn.close()
        return found

    def toggle_banner(self, banner_id: int) -> bool | None:
        """Toggle a banner's active state. Returns new state or None if not found."""
        self._ensure_promo_table()
        conn = self._connect()
        cur = conn.cursor()
        cur.execute("SELECT active FROM promo_banners WHERE id = ?", (banner_id,))
        row = cur.fetchone()
        if not row:
            conn.close()
            return None
        new_state = 0 if row[0] else 1
        cur.execute("UPDATE promo_banners SET active = ? WHERE id = ?", (new_state, banner_id))
        conn.commit()
        conn.close()
        return bool(new_state)
