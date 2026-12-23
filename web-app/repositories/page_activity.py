"""Page activity: time on page, scroll depth, where people went next, and clicks.

The React app sends one row per page visit (updated as the visit goes on, by
its visit id) plus the clicks made on that page. Stored in analytics.db.
Nothing typed into a field is ever sent; clicks carry a position on the page
and a short label of what was clicked (link/button text). A click's x is its
distance in pixels from the middle of the window (most pages are centred, so
it lines up across screen widths); y is pixels from the top of the page.
"""

import logging
import sqlite3
import statistics
from collections import Counter
from datetime import datetime, timedelta, timezone

import webapp_config

logger = logging.getLogger(__name__)

DEVICES = ("desktop", "tablet", "phone")
KEEP_DAYS = 120
MAX_CLICK_POINTS = 4000  # points sent to the heat map
# Seconds on a page, for the "how long they stayed" bars
TIME_BUCKETS = ((10, "Under 10 s"), (30, "10-30 s"), (60, "30 s-1 min"),
                (180, "1-3 min"), (600, "3-10 min"), (None, "10 min+"))
LEFT_SITE = "(left the site)"
# Clicks on something that does nothing; a hint of what it was may follow
DEAD_CLICK = "(not a link or button)"

_ready_paths: set[str] = set()


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _start_day(days: int | None, today: str | None = None) -> str | None:
    if not days:
        return None
    base = datetime.strptime(today or _today(), "%Y-%m-%d")
    return (base - timedelta(days=days - 1)).strftime("%Y-%m-%d")


class PageActivityRepository:
    def _connect(self) -> sqlite3.Connection:
        path = str(webapp_config.ANALYTICS_DB_PATH)
        conn = sqlite3.connect(path, timeout=5)
        conn.row_factory = sqlite3.Row
        if path not in _ready_paths:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS page_visits (
                    visit_id TEXT PRIMARY KEY,
                    session_id TEXT,
                    day TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    page TEXT NOT NULL,
                    device TEXT NOT NULL,
                    seconds INTEGER NOT NULL DEFAULT 0,
                    scroll_pct INTEGER NOT NULL DEFAULT 0,
                    next_page TEXT,
                    left_site INTEGER NOT NULL DEFAULT 0
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_page_visits_page_day ON page_visits (page, day)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_page_visits_day ON page_visits (day)")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS page_clicks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    visit_id TEXT NOT NULL,
                    day TEXT NOT NULL,
                    page TEXT NOT NULL,
                    device TEXT NOT NULL,
                    x INTEGER NOT NULL,
                    vw INTEGER NOT NULL,
                    y INTEGER NOT NULL,
                    doc_h INTEGER NOT NULL,
                    label TEXT NOT NULL
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_page_clicks_page ON page_clicks (page, device, day)")
            conn.commit()
            _ready_paths.add(path)
        return conn

    # ------------------------------------------------------------------ write

    def record(self, visit: dict, clicks: list[dict]) -> None:
        """Save (or update) one visit and add its new clicks. Input is already cleaned."""
        day = _today()
        conn = self._connect()
        try:
            conn.execute(
                """INSERT INTO page_visits (visit_id, session_id, day, started_at, page, device,
                                            seconds, scroll_pct, next_page, left_site)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(visit_id) DO UPDATE SET
                       seconds = MAX(page_visits.seconds, excluded.seconds),
                       scroll_pct = MAX(page_visits.scroll_pct, excluded.scroll_pct),
                       next_page = COALESCE(excluded.next_page, page_visits.next_page),
                       left_site = CASE WHEN COALESCE(excluded.next_page, page_visits.next_page)
                                             IS NOT NULL THEN 0 ELSE excluded.left_site END
                   WHERE page_visits.page = excluded.page""",
                (visit["visit_id"], visit.get("session_id"), day,
                 datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                 visit["page"], visit["device"], visit["seconds"], visit["scroll_pct"],
                 visit.get("next_page"), 1 if visit.get("left_site") else 0),
            )
            if clicks:
                conn.executemany(
                    """INSERT INTO page_clicks (visit_id, day, page, device, x, vw, y, doc_h, label)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    [(visit["visit_id"], day, visit["page"], visit["device"],
                      c["x"], c["vw"], c["y"], c["doc_h"], c["label"]) for c in clicks],
                )
            conn.commit()
        finally:
            conn.close()

    def prune(self, keep_days: int = KEEP_DAYS) -> None:
        cutoff = _start_day(keep_days)
        conn = self._connect()
        try:
            conn.execute("DELETE FROM page_visits WHERE day < ?", (cutoff,))
            conn.execute("DELETE FROM page_clicks WHERE day < ?", (cutoff,))
            conn.commit()
        finally:
            conn.close()

    # ------------------------------------------------------------------- read

    @staticmethod
    def _where(days, device, page=None, today=None):
        conds, args = [], []
        start = _start_day(days, today)
        if start:
            conds.append("day >= ?")
            args.append(start)
        if device in DEVICES:
            conds.append("device = ?")
            args.append(device)
        if page is not None:
            conds.append("page = ?")
            args.append(page)
        return (" WHERE " + " AND ".join(conds)) if conds else "", args

    def pages(self, days: int | None = 7, device: str | None = None,
              limit: int = 100, today: str | None = None) -> list[dict]:
        """Every page with visits in the window, most visited first."""
        where, args = self._where(days, device, today=today)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""SELECT page, COUNT(*) AS visits, AVG(seconds) AS avg_seconds,
                           AVG(scroll_pct) AS avg_scroll, SUM(left_site) AS left_site
                    FROM page_visits{where}
                    GROUP BY page ORDER BY visits DESC, page LIMIT ?""",
                (*args, limit)).fetchall()
            clicks = dict(conn.execute(
                f"SELECT page, COUNT(*) FROM page_clicks{where} GROUP BY page", args).fetchall())
        finally:
            conn.close()
        return [{
            "page": r["page"],
            "visits": r["visits"],
            "avg_seconds": round(r["avg_seconds"] or 0),
            "avg_scroll": round(r["avg_scroll"] or 0),
            "left_site_pct": round(100 * (r["left_site"] or 0) / r["visits"]) if r["visits"] else 0,
            "clicks": clicks.get(r["page"], 0),
        } for r in rows]

    def page_detail(self, page: str, days: int | None = 7, device: str | None = None,
                    today: str | None = None) -> dict:
        """One page: time on page, exits, next pages, most clicked, heat map points."""
        where, args = self._where(days, device, page, today)
        conn = self._connect()
        try:
            visits = conn.execute(
                f"SELECT seconds, scroll_pct, next_page, left_site FROM page_visits{where}",
                args).fetchall()
            clicks = conn.execute(
                f"SELECT x, y, doc_h, label FROM page_clicks{where} ORDER BY id DESC LIMIT ?",
                (*args, MAX_CLICK_POINTS)).fetchall()
            labels = conn.execute(
                f"""SELECT label, COUNT(*) AS n FROM page_clicks{where}
                    GROUP BY label ORDER BY n DESC, label LIMIT 25""", args).fetchall()
            total_clicks, dead_clicks = conn.execute(
                f"SELECT COUNT(*), COALESCE(SUM(label LIKE ?), 0) FROM page_clicks{where}",
                (DEAD_CLICK + "%", *args)).fetchone()
        finally:
            conn.close()

        seconds = [v["seconds"] for v in visits]
        buckets = []
        low = 0
        for high, label in TIME_BUCKETS:
            n = sum(1 for s in seconds if s >= low and (high is None or s < high))
            buckets.append({"label": label, "visits": n})
            low = high or low
        nexts = Counter(LEFT_SITE if v["left_site"] else v["next_page"]
                        for v in visits if v["left_site"] or v["next_page"])
        n = len(visits)
        return {
            "page": page,
            "visits": n,
            "avg_seconds": round(sum(seconds) / n) if n else 0,
            "median_seconds": round(statistics.median(seconds)) if n else 0,
            "avg_scroll": round(sum(v["scroll_pct"] for v in visits) / n) if n else 0,
            "left_site_pct": round(100 * sum(v["left_site"] for v in visits) / n) if n else 0,
            "time_buckets": buckets,
            "next_pages": [{"page": p, "visits": c} for p, c in nexts.most_common(10)],
            "top_clicked": [{"label": r["label"], "clicks": r["n"]} for r in labels],
            "total_clicks": total_clicks,
            "dead_clicks": dead_clicks,
            "doc_h": round(statistics.median([c["doc_h"] for c in clicks])) if clicks else 0,
            "points": [[c["x"], c["y"]] for c in clicks],
        }
