"""New feature announcements: the "New feature" bar under the site menu.

Admins post a short note when something new ships on the site. Each person
sees the newest one they haven't dismissed; dismissing marks every feature up
to that one as seen. Logged-in people's "seen" is saved here so it follows
them between devices; logged-out visitors keep it in their browser.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import webapp_config

TITLE_MAX = 80
BODY_MAX = 280
LINK_MAX = 300
# Announcements older than this stop showing in the bar (still listed on /new-features)
BAR_WINDOW_DAYS = 30


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def clean_link(link) -> str | None:
    """Site paths (/meta-report) or https links only; anything else is dropped."""
    link = (link or "").strip()[:LINK_MAX]
    if not link:
        return None
    if link.startswith("/") and not link.startswith("//"):
        return link
    if link.lower().startswith("https://"):
        return link
    return None


class SiteFeaturesRepository:
    def __init__(self, db_path=None):
        self._explicit_path = db_path

    @property
    def _db_path(self) -> str:
        return str(self._explicit_path or webapp_config.MATCH_RECORDS_DB_PATH)

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute(
            """CREATE TABLE IF NOT EXISTS site_features (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   title TEXT NOT NULL,
                   body TEXT NOT NULL DEFAULT '',
                   link TEXT,
                   hidden INTEGER NOT NULL DEFAULT 0,
                   created_at TEXT NOT NULL,
                   updated_at TEXT,
                   created_by TEXT
               )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS site_features_seen (
                   user_id TEXT PRIMARY KEY,
                   last_seen_id INTEGER NOT NULL,
                   seen_at TEXT NOT NULL
               )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS site_features_hidden_prs (
                   pr_number INTEGER PRIMARY KEY,
                   hidden_at TEXT NOT NULL
               )"""
        )
        return conn

    # -- Merged PRs hidden from the "Recent updates" list -------------------

    def hidden_prs(self) -> set[int]:
        conn = self._conn()
        try:
            return {r["pr_number"] for r in conn.execute("SELECT pr_number FROM site_features_hidden_prs")}
        finally:
            conn.close()

    def set_pr_hidden(self, pr_number: int, hidden: bool) -> None:
        conn = self._conn()
        try:
            if hidden:
                conn.execute(
                    "INSERT OR REPLACE INTO site_features_hidden_prs (pr_number, hidden_at) VALUES (?, ?)",
                    (int(pr_number), _now()),
                )
            else:
                conn.execute("DELETE FROM site_features_hidden_prs WHERE pr_number = ?", (int(pr_number),))
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _out(row) -> dict:
        return {
            "id": row["id"],
            "title": row["title"],
            "body": row["body"] or "",
            "link": row["link"],
            "hidden": bool(row["hidden"]),
            "created_at": row["created_at"],
        }

    # -- Reading ----------------------------------------------------------

    def list_features(self, include_hidden: bool = False, limit: int = 100) -> list[dict]:
        conn = self._conn()
        try:
            where = "" if include_hidden else "WHERE hidden = 0"
            rows = conn.execute(
                f"SELECT * FROM site_features {where} ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
            return [self._out(r) for r in rows]
        finally:
            conn.close()

    def bar_features(self, now: datetime | None = None, limit: int = 5) -> list[dict]:
        """Newest visible features recent enough for the bar, newest first."""
        now = now or datetime.now(timezone.utc)
        cutoff = (now - timedelta(days=BAR_WINDOW_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT * FROM site_features WHERE hidden = 0 AND created_at >= ? "
                "ORDER BY id DESC LIMIT ?",
                (cutoff, int(limit)),
            ).fetchall()
            return [self._out(r) for r in rows]
        finally:
            conn.close()

    def get_seen(self, user_id: str) -> int:
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT last_seen_id FROM site_features_seen WHERE user_id = ?", (str(user_id),)
            ).fetchone()
            return int(row["last_seen_id"]) if row else 0
        finally:
            conn.close()

    # -- Writing ----------------------------------------------------------

    def mark_seen(self, user_id: str, feature_id: int) -> int:
        """Everything up to feature_id is seen. Never moves backwards."""
        conn = self._conn()
        try:
            conn.execute(
                """INSERT INTO site_features_seen (user_id, last_seen_id, seen_at) VALUES (?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET
                       last_seen_id = MAX(last_seen_id, excluded.last_seen_id),
                       seen_at = excluded.seen_at""",
                (str(user_id), int(feature_id), _now()),
            )
            conn.commit()
            row = conn.execute(
                "SELECT last_seen_id FROM site_features_seen WHERE user_id = ?", (str(user_id),)
            ).fetchone()
            return int(row["last_seen_id"])
        finally:
            conn.close()

    def create(self, title: str, body: str, link: str | None, created_by: str | None) -> dict:
        conn = self._conn()
        try:
            cur = conn.execute(
                "INSERT INTO site_features (title, body, link, created_at, created_by) VALUES (?, ?, ?, ?, ?)",
                (title, body, link, _now(), created_by),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM site_features WHERE id = ?", (cur.lastrowid,)).fetchone()
            return self._out(row)
        finally:
            conn.close()

    def get(self, feature_id: int) -> dict | None:
        conn = self._conn()
        try:
            row = conn.execute("SELECT * FROM site_features WHERE id = ?", (int(feature_id),)).fetchone()
            return self._out(row) if row else None
        finally:
            conn.close()

    def update(self, feature_id: int, **fields) -> dict | None:
        allowed = {k: v for k, v in fields.items() if k in ("title", "body", "link", "hidden")}
        if "hidden" in allowed:
            allowed["hidden"] = 1 if allowed["hidden"] else 0
        conn = self._conn()
        try:
            if allowed:
                sets = ", ".join(f"{k} = ?" for k in allowed)
                conn.execute(
                    f"UPDATE site_features SET {sets}, updated_at = ? WHERE id = ?",
                    (*allowed.values(), _now(), int(feature_id)),
                )
                conn.commit()
            row = conn.execute("SELECT * FROM site_features WHERE id = ?", (int(feature_id),)).fetchone()
            return self._out(row) if row else None
        finally:
            conn.close()

    def delete(self, feature_id: int) -> bool:
        conn = self._conn()
        try:
            cur = conn.execute("DELETE FROM site_features WHERE id = ?", (int(feature_id),))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()
