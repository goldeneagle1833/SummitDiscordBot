"""Saved searches: what people searched for, and Claude's reading of each question.

Two uses:

* Claude's reading of a deck finder question is kept for good, so the same
  question never costs a second Claude call, even after a restart or deploy.
* A log of finished searches (the /search page and the deck, player and card finders, not each
  keystroke in the home box) for Admin: what people look for, what finds
  nothing, and ideas for future features or example searches.

No account, IP or other visitor detail is stored, only the words searched,
when, which search, how many results came back and how it was answered.
Lives in web-app/data/search_history.db (gitignored, kept across deploys).
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

HISTORY_PATH = Path(__file__).resolve().parent.parent / "data" / "search_history.db"
KEEP_DAYS = 365
KINDS = ("site", "decks", "players", "cards")


def normalize(query: str) -> str:
    return re.sub(r"\s+", " ", (query or "").casefold()).strip()[:300]


class SearchHistory:
    def __init__(self, path: Path = HISTORY_PATH):
        self._path = Path(path)
        self._ready = False
        self._lock = threading.Lock()
        self._last_prune = 0.0

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._path), timeout=5)
        if not self._ready:
            with self._lock:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS searches (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        at REAL NOT NULL,
                        kind TEXT NOT NULL,
                        query TEXT NOT NULL,
                        norm TEXT NOT NULL,
                        results INTEGER NOT NULL DEFAULT 0,
                        mode TEXT
                    );
                    CREATE INDEX IF NOT EXISTS idx_searches_at ON searches(at);
                    CREATE INDEX IF NOT EXISTS idx_searches_norm ON searches(kind, norm);
                    CREATE TABLE IF NOT EXISTS query_specs (
                        norm TEXT PRIMARY KEY,
                        spec TEXT NOT NULL,
                        model TEXT,
                        at REAL NOT NULL
                    );
                    """
                )
                self._ready = True
        return conn

    # -- log ------------------------------------------------------------------ #

    def record(self, kind: str, query: str, results: int, mode: str | None = None) -> None:
        """Save one finished search. Never raises."""
        norm = normalize(query)
        if kind not in KINDS or len(norm) < 2:
            return
        try:
            conn = self._conn()
            try:
                conn.execute(
                    "INSERT INTO searches (at, kind, query, norm, results, mode) VALUES (?, ?, ?, ?, ?, ?)",
                    (time.time(), kind, query.strip()[:300], norm, int(results or 0), mode),
                )
                if time.time() - self._last_prune > 24 * 3600:
                    self._last_prune = time.time()
                    conn.execute("DELETE FROM searches WHERE at < ?", (time.time() - KEEP_DAYS * 86400,))
                conn.commit()
            finally:
                conn.close()
        except sqlite3.Error as e:
            logger.warning("search history: save failed: %s", e)

    def summary(self, days: int = 30, kind: str | None = None, limit: int = 50) -> dict:
        """Most searched, searches that found nothing, and the newest searches."""
        since = time.time() - max(1, days) * 86400
        where = "at >= ?"
        args: list = [since]
        if kind in KINDS:
            where += " AND kind = ?"
            args.append(kind)
        out = {"days": days, "kind": kind or "all", "total": 0, "top": [], "no_results": [], "recent": []}
        try:
            conn = self._conn()
            conn.row_factory = sqlite3.Row
            try:
                out["total"] = conn.execute(f"SELECT COUNT(*) FROM searches WHERE {where}", args).fetchone()[0]
                group = (
                    "SELECT kind, norm, MAX(query) AS query, COUNT(*) AS times,"
                    " ROUND(AVG(results), 1) AS avg_results, MAX(at) AS last_at"
                    f" FROM searches WHERE {where} {{extra}} GROUP BY kind, norm"
                    " ORDER BY times DESC, last_at DESC LIMIT ?"
                )
                out["top"] = [dict(r) for r in conn.execute(group.format(extra=""), [*args, limit])]
                out["no_results"] = [dict(r) for r in conn.execute(
                    group.format(extra="AND results = 0"), [*args, limit])]
                out["recent"] = [dict(r) for r in conn.execute(
                    f"SELECT kind, query, results, mode, at FROM searches WHERE {where}"
                    " ORDER BY at DESC LIMIT ?", [*args, limit])]
            finally:
                conn.close()
        except sqlite3.Error as e:
            logger.warning("search history: summary failed: %s", e)
        return out

    # -- Claude readings ------------------------------------------------------- #

    def get_spec(self, query: str) -> dict | None:
        try:
            conn = self._conn()
            try:
                row = conn.execute("SELECT spec FROM query_specs WHERE norm = ?", (normalize(query),)).fetchone()
            finally:
                conn.close()
            return json.loads(row[0]) if row else None
        except (sqlite3.Error, json.JSONDecodeError, TypeError) as e:
            logger.warning("search history: spec read failed: %s", e)
            return None

    def put_spec(self, query: str, spec: dict, model: str | None = None) -> None:
        try:
            conn = self._conn()
            try:
                conn.execute(
                    "INSERT OR REPLACE INTO query_specs (norm, spec, model, at) VALUES (?, ?, ?, ?)",
                    (normalize(query), json.dumps(spec), model, time.time()),
                )
                conn.commit()
            finally:
                conn.close()
        except sqlite3.Error as e:
            logger.warning("search history: spec save failed: %s", e)

    def forget_specs(self, style: str | None = None) -> int:
        """Drop saved readings (those using one style, or all) so they're read again."""
        try:
            conn = self._conn()
            try:
                if style:
                    cur = conn.execute("DELETE FROM query_specs WHERE spec LIKE ?", (f'%"{style}"%',))
                else:
                    cur = conn.execute("DELETE FROM query_specs")
                conn.commit()
                return cur.rowcount
            finally:
                conn.close()
        except sqlite3.Error as e:
            logger.warning("search history: forget specs failed: %s", e)
            return 0


_history: SearchHistory | None = None
_history_lock = threading.Lock()


def get_history() -> SearchHistory:
    global _history
    if _history is None:
        with _history_lock:
            if _history is None:
                _history = SearchHistory()
    return _history
