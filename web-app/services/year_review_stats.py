"""Year in Review numbers for the admin Year in Review Stats page.

Counts only. No player names, and nothing from anyone's review, leave this module.
Sources (all in year_review.db unless noted):
  * year_reviews: one saved row per player who opened their review, so
    "players who opened it" goes back to launch.
  * year_review_events: opens per day, profile notice "See it" taps and share
    image taps (share sheet / download / preview), logged from this update on.
  * year_review_dismissed: profile notice closes (back to launch).
  * analytics.db item_views (kind year_review): page views per day.
  * Match tables (through year_review._community_counts): players with games
    that year, to show how many of them opened it.
Admins are left out unless include_admins is set, so testing doesn't count.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import webapp_config
from services import year_review
from services.summit_player_numbers import bot_player_id

logger = logging.getLogger(__name__)

# What the browser may report (POST /api/me/year-review/track)
CLIENT_EVENTS = {"notice_click", "share", "share_cancel", "download", "preview"}
# What the server logs itself
SERVER_EVENTS = {"open"}
EVENTS = CLIENT_EVENTS | SERVER_EVENTS

SHARE_LABELS = [
    ("share", "Shared from the share sheet"),
    ("download", "Downloaded the image"),
    ("preview", "Opened the image preview"),
    ("share_cancel", "Opened the share sheet, then closed it"),
]


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _conn():
    conn = year_review._store()
    conn.execute(
        """CREATE TABLE IF NOT EXISTS year_review_events (
               day TEXT NOT NULL,
               year INTEGER NOT NULL,
               player_id TEXT NOT NULL,
               kind TEXT NOT NULL,
               at REAL NOT NULL
           )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_yre_year_kind ON year_review_events (year, kind)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS year_review_dismissed ("
        " player_id TEXT NOT NULL, year INTEGER NOT NULL, dismissed_at REAL NOT NULL,"
        " PRIMARY KEY (player_id, year))"
    )
    return conn


def log_event(player_id, year: int, kind: str, now: float | None = None) -> bool:
    """Save one event. Opens count once per player per day. False if not saved."""
    if kind not in EVENTS or not player_id or not year:
        return False
    now = now or time.time()
    day = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")
    pid = bot_player_id(player_id)
    try:
        conn = _conn()
        try:
            if kind == "open" and conn.execute(
                "SELECT 1 FROM year_review_events WHERE day = ? AND year = ? AND player_id = ? AND kind = 'open'",
                (day, year, pid),
            ).fetchone():
                return False
            conn.execute(
                "INSERT INTO year_review_events (day, year, player_id, kind, at) VALUES (?, ?, ?, ?, ?)",
                (day, year, pid, kind, now),
            )
            conn.commit()
            return True
        finally:
            conn.close()
    except sqlite3.Error as e:
        logger.warning("Year review: could not log %s for %s: %s", kind, pid, e)
        return False


def _views_by_day(year: int) -> dict:
    """{day: (views, visitors)} for the Year in Review page of this year."""
    try:
        conn = sqlite3.connect(f"file:{webapp_config.ANALYTICS_DB_PATH}?mode=ro", uri=True, timeout=5)
        try:
            rows = conn.execute(
                "SELECT day, COUNT(*) FROM item_views WHERE kind = 'year_review' AND item_id = ? GROUP BY day",
                (str(year),),
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return {}
    return {day: n for day, n in rows}


def summary(year: int, include_admins: bool = False, admins=None, today: str | None = None) -> dict:
    admin_ids = {bot_player_id(a) for a in (webapp_config.ADMINS if admins is None else admins)}

    def keep(pid) -> bool:
        return include_admins or str(pid) not in admin_ids

    conn = _conn()
    try:
        built = conn.execute(
            "SELECT player_id, built_at FROM year_reviews WHERE year = ? AND player_id NOT LIKE '\\_\\_%' ESCAPE '\\'",
            (year,),
        ).fetchall()
        events = conn.execute(
            "SELECT day, player_id, kind FROM year_review_events WHERE year = ?", (year,),
        ).fetchall()
        dismissed = conn.execute(
            "SELECT player_id, dismissed_at FROM year_review_dismissed WHERE year = ?", (year,),
        ).fetchall()
    finally:
        conn.close()

    built = [(p, t) for p, t in built if keep(p)]
    events = [(d, p, k) for d, p, k in events if keep(p)]
    dismissed = [(p, t) for p, t in dismissed if keep(p)]

    openers = {p for p, _ in built} | {p for _, p, k in events if k == "open"}
    first_open = {}
    for p, t in built:
        first_open[p] = min(first_open.get(p, t), t)

    by_kind = defaultdict(lambda: {"count": 0, "players": set()})
    per_day = defaultdict(lambda: {"players": set(), "shares": 0, "new": 0})
    for day, p, k in events:
        by_kind[k]["count"] += 1
        by_kind[k]["players"].add(p)
        if k == "open":
            per_day[day]["players"].add(p)
        elif k in ("share", "download"):
            per_day[day]["shares"] += 1

    # Days before event logging: count each player once, on the day their review was first built
    for p, t in first_open.items():
        day = datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")
        per_day[day]["new"] += 1
        per_day[day]["players"].add(p)

    views = _views_by_day(year)
    days = sorted(set(per_day) | set(views))
    daily = []
    if days:
        cur = datetime.strptime(days[0], "%Y-%m-%d")
        end = datetime.strptime(max(days[-1], today or _today()), "%Y-%m-%d")
        while cur <= end:
            d = cur.strftime("%Y-%m-%d")
            row = per_day.get(d)
            daily.append({
                "day": d,
                "players": len(row["players"]) if row else 0,
                "views": views.get(d, 0),
                "shares": row["shares"] if row else 0,
            })
            cur += timedelta(days=1)

    sharers = by_kind["share"]["players"] | by_kind["download"]["players"]
    eligible = len(year_review._community_counts(year))
    since = min((d for d, _, _ in events), default=None)

    return {
        "success": True,
        "year": year,
        "live_year": year_review.review_year(),
        "include_admins": include_admins,
        "players_opened": len(openers),
        "players_with_games": eligible,
        "views": sum(views.values()),
        "sharers": len(sharers),
        "shares": by_kind["share"]["count"] + by_kind["download"]["count"],
        "share_actions": [
            {"key": k, "label": label, "count": by_kind[k]["count"], "players": len(by_kind[k]["players"])}
            for k, label in SHARE_LABELS
        ],
        "notice": {
            "dismissed": len(dismissed),
            "clicks": by_kind["notice_click"]["count"],
            "click_players": len(by_kind["notice_click"]["players"]),
        },
        "daily": daily,
        "events_since": since,
    }


def years_with_data() -> list[int]:
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT DISTINCT year FROM year_reviews UNION SELECT DISTINCT year FROM year_review_events"
        ).fetchall()
    finally:
        conn.close()
    years = {r[0] for r in rows}
    live = year_review.review_year()
    if live:
        years.add(live)
    return sorted(years, reverse=True)
