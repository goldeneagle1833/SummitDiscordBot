"""Fill in view counts from before counting started, using the site's
existing page tracking (analytics.db session_page_views: every page a
browser opened, with its session, time and logged-in player).

Same rule as live counting: one visitor per page per day. A visitor is the
logged-in player, else the browser's IP + user agent (from the session
tables, hashed the same way as live counts), else the session. Bots don't
run the site's page tracking, and owners' visits to their own profile or
article are skipped.

Only days before each page type's live counting started are filled, so
nothing is counted twice. Backfilled rows carry a "b:" visitor prefix;
running it again adds nothing new.
"""

import logging
import sqlite3
import urllib.parse
from collections import defaultdict
from datetime import datetime, timezone

import webapp_config
from repositories.item_views import ItemViewsRepository
from repositories.profile_views import visitor_key
from services import view_targets
from services.summit_player_numbers import bot_player_id

logger = logging.getLogger(__name__)

# path prefix -> kind; the rest of the path (one segment) is the id
_PREFIXES = {
    "/player/": "profile",
    "/articles/": "article",
    "/deck-rec/": "deck_rec",
    "/top-8/": "top8_event",
    "/card/": "card",
    "/avatar/": "avatar",
    "/meta-report/": "meta_report",
}
_SKIP_IDS = {"article": {"new", "mine"}, "top8_event": {"compare"}, "meta_report": {"email"}}


def _split(path: str):
    for prefix, kind in _PREFIXES.items():
        if path.startswith(prefix):
            rest = path[len(prefix):].strip("/")
            if not rest or "/" in rest:
                return None
            raw = urllib.parse.unquote(rest)
            if raw.lower() in _SKIP_IDS.get(kind, ()):
                return None
            return kind, raw
    return None


def _table_exists(conn, name):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _live_start(conn) -> dict:
    """First day of live (not backfilled) counts per kind."""
    starts = {}
    row = conn.execute("SELECT MIN(day) FROM profile_views WHERE visitor NOT LIKE 'b:%'").fetchone()
    starts["profile"] = row[0]
    for kind, day in conn.execute(
        "SELECT kind, MIN(day) FROM item_views WHERE visitor NOT LIKE 'b:%' GROUP BY kind"
    ).fetchall():
        starts[kind] = day
    return starts


def _articles():
    """slug -> (id, author_id) for approved articles."""
    try:
        from repositories.articles import ArticleRepository

        conn = ArticleRepository()._conn()
        try:
            return {r["slug"]: (str(r["id"]), str(r["author_id"] or ""))
                    for r in conn.execute("SELECT id, slug, author_id FROM articles WHERE status = 'approved'")}
        finally:
            conn.close()
    except Exception as e:
        logger.warning("Backfill: could not read articles: %s", e)
        return {}


def backfill(write: bool = False, today: str | None = None) -> dict:
    """Count past views. Returns {"kinds": {kind: {"views", "pages", "from", "to"}}, "written": bool}."""
    today = today or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    ItemViewsRepository()._connect().close()  # make sure our tables exist
    conn = sqlite3.connect(str(webapp_config.ANALYTICS_DB_PATH), timeout=30)
    try:
        if not _table_exists(conn, "session_page_views"):
            return {"kinds": {}, "written": False}
        starts = _live_start(conn)
        cutoff = {k: min(starts.get(k) or today, today) for k in _PREFIXES.values()}

        # Browser IP + user agent per session, to tell logged-out visitors apart
        session_info = {}
        for table in ("completed_sessions", "active_sessions"):
            if _table_exists(conn, table):
                for sid, ip, ua in conn.execute(f"SELECT session_id, ip, user_agent FROM {table}"):
                    session_info.setdefault(sid, (ip, ua))

        where = " OR ".join("path LIKE ?" for _ in _PREFIXES)
        rows = conn.execute(
            f"SELECT session_id, path, substr(timestamp, 1, 10), user_id FROM session_page_views WHERE {where}",
            [p + "%" for p in _PREFIXES],
        )

        articles = _articles()
        resolved = {}   # (kind, raw) -> item id or None
        player_ids = {}

        def player(uid):
            if not uid:
                return None
            if uid not in player_ids:
                player_ids[uid] = bot_player_id(uid) or None
            return player_ids[uid]

        found = defaultdict(set)  # kind -> {(item, visitor, day)}
        for sid, path, day, uid in rows:
            hit = _split(path or "")
            if not hit or not day:
                continue
            kind, raw = hit
            if day >= cutoff[kind]:
                continue
            key = (kind, raw)
            if key not in resolved:
                if kind == "profile":
                    resolved[key] = player(raw) if len(raw) <= 64 else None
                elif kind == "article":
                    resolved[key] = articles.get(raw, (None, None))[0]
                elif kind == "deck_rec":
                    resolved[key] = raw if len(raw) <= 64 and raw.replace("-", "").replace("_", "").isalnum() else None
                else:
                    resolved[key] = view_targets.resolve(kind, raw)
            item = resolved[key]
            if not item:
                continue
            viewer = player(uid)
            if kind == "profile" and viewer and viewer == item:
                continue
            if kind == "article" and viewer and viewer == player(articles.get(raw, (None, ""))[1]):
                continue
            ip, ua = session_info.get(sid, (None, None))
            base = visitor_key(viewer, ip, ua) or (f"s:{sid}" if sid else None)
            if not base:
                continue
            found[kind].add((item, "b:" + base, day))

        summary = {}
        for kind, views in found.items():
            days = sorted(d for _, _, d in views)
            summary[kind] = {"views": len(views), "pages": len({i for i, _, _ in views}),
                             "from": days[0], "to": days[-1]}
        if write:
            with conn:
                for kind, views in found.items():
                    if kind == "profile":
                        conn.executemany(
                            "INSERT OR IGNORE INTO profile_views (profile_id, visitor, day) VALUES (?, ?, ?)",
                            sorted(views),
                        )
                    else:
                        conn.executemany(
                            "INSERT OR IGNORE INTO item_views (kind, item_id, visitor, day) VALUES (?, ?, ?, ?)",
                            [(kind, *v) for v in sorted(views)],
                        )
        return {"kinds": summary, "written": write}
    finally:
        conn.close()
