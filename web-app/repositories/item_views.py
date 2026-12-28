"""View counts for articles and deck rec pages, plus the admin rollup.

Same rule as profile views (repositories/profile_views.py): one row per
(kind, item, visitor, day), so a visitor counts once a day per page.
Profile views keep their own table; `top()` reads both so the admin
View Counts page can rank everything together.
"""

import logging
import sqlite3
from datetime import datetime, timedelta, timezone

import webapp_config

logger = logging.getLogger(__name__)

KINDS = ("profile", "article", "deck_rec", "top8_event", "card", "avatar", "meta_report", "year_review",
         "store", "coaching")
_ready_paths: set[str] = set()


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class ItemViewsRepository:
    def _connect(self) -> sqlite3.Connection:
        path = str(webapp_config.ANALYTICS_DB_PATH)
        conn = sqlite3.connect(path, timeout=5)
        if path not in _ready_paths:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS item_views (
                    kind TEXT NOT NULL,
                    item_id TEXT NOT NULL,
                    visitor TEXT NOT NULL,
                    day TEXT NOT NULL,
                    PRIMARY KEY (kind, item_id, visitor, day)
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_item_views_kind_day ON item_views (kind, day)")
            # Display name for items we can't look up later (e.g. event decks)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS item_view_labels (
                    kind TEXT NOT NULL,
                    item_id TEXT NOT NULL,
                    label TEXT NOT NULL,
                    PRIMARY KEY (kind, item_id)
                )
            """)
            # profile_views normally exists already; make sure top() can read it
            conn.execute("""
                CREATE TABLE IF NOT EXISTS profile_views (
                    profile_id TEXT NOT NULL,
                    visitor TEXT NOT NULL,
                    day TEXT NOT NULL,
                    PRIMARY KEY (profile_id, visitor, day)
                )
            """)
            conn.commit()
            _ready_paths.add(path)
        return conn

    def record(self, kind: str, item_id: str, visitor: str, day: str | None = None,
               label: str | None = None) -> bool:
        """Count one view; False when this visitor already counted today (or on error)."""
        if kind not in KINDS or kind == "profile":
            return False
        try:
            conn = self._connect()
            try:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO item_views (kind, item_id, visitor, day) VALUES (?, ?, ?, ?)",
                    (kind, str(item_id), visitor, day or _today()),
                )
                if label:
                    conn.execute(
                        "INSERT OR REPLACE INTO item_view_labels (kind, item_id, label) VALUES (?, ?, ?)",
                        (kind, str(item_id), label[:120]),
                    )
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()
        except sqlite3.Error as e:
            logger.warning("Could not record %s view for %s: %s", kind, item_id, e)
            return False

    def total(self, kind: str, item_id: str) -> int:
        """All-time views for one item (0 on error)."""
        try:
            conn = self._connect()
            try:
                n, = conn.execute(
                    "SELECT COUNT(*) FROM item_views WHERE kind = ? AND item_id = ?", (kind, str(item_id)),
                ).fetchone()
                return n
            finally:
                conn.close()
        except sqlite3.Error as e:
            logger.warning("Could not read %s views for %s: %s", kind, item_id, e)
            return 0

    def labels(self, kind: str, item_ids) -> dict:
        ids = [str(i) for i in item_ids]
        if not ids:
            return {}
        conn = self._connect()
        try:
            out = {}
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                marks = ",".join("?" * len(chunk))
                out.update(conn.execute(
                    f"SELECT item_id, label FROM item_view_labels WHERE kind = ? AND item_id IN ({marks})",
                    (kind, *chunk),
                ).fetchall())
            return out
        finally:
            conn.close()

    def summary(self, days: int | None = None, today: str | None = None,
                kinds: tuple[str, ...] | None = None) -> dict:
        """Views per item for each kind over the last `days` days (None = all time).

        Returns {kind: {"views": total, "visitors": unique visitors, "since": first day,
        "items": {item_id: views}}}.
        """
        today = today or _today()
        start = None
        if days:
            start = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=days - 1)).strftime("%Y-%m-%d")
        sources = {
            "profile": ("SELECT profile_id AS item_id, visitor, day FROM profile_views", ()),
        }
        for kind in KINDS:
            if kind != "profile":
                sources[kind] = ("SELECT item_id, visitor, day FROM item_views WHERE kind = ?", (kind,))
        if kinds is not None:
            sources = {k: v for k, v in sources.items() if k in kinds}
        conn = self._connect()
        try:
            out = {}
            for kind, (base, params) in sources.items():
                where = " WHERE day >= ?" if start else ""
                args = (*params, start) if start else params
                sub = f"SELECT * FROM ({base}){where}"
                items = dict(conn.execute(
                    f"SELECT item_id, COUNT(*) FROM ({sub}) GROUP BY item_id", args,
                ).fetchall())
                visitors, = conn.execute(f"SELECT COUNT(DISTINCT visitor) FROM ({sub})", args).fetchone()
                since, = conn.execute(f"SELECT MIN(day) FROM ({base})", params).fetchone()
                out[kind] = {
                    "views": sum(items.values()),
                    "visitors": visitors,
                    "since": since,
                    "items": items,
                }
            return out
        finally:
            conn.close()
