"""What the @mention answerer is told about the season that is running now.

The curated docs can't say which rating system the live season uses: that is
chosen when a season starts and saved with it, so the bot used to guess and
fall back on the Season 8 Elo/K-factor rules (Sky, 2026-12-27: "the Summit
doesn't use ELO currently"). This reads the running season from the database
on each question and spells out its system, mode, end time and, for a
Glicko-2 season, how many points a win or loss is worth at each rating gap,
worked out with the real season formula so it can't drift from it.
"""

from __future__ import annotations

import datetime
import logging
import re
import time
from pathlib import Path
from zoneinfo import ZoneInfo

from services import glicko2_season

logger = logging.getLogger("discord_bot")

EASTERN = ZoneInfo("America/New_York")
CALENDAR_FILE = Path(__file__).resolve().parents[2] / "web-app/frontend/src/pages/SummitFormat.jsx"
_CALENDAR_ROW = re.compile(
    r"\{\s*season:\s*(\d+),\s*start:\s*'([\d-]+)',\s*end:\s*'([^']+)'"
)

GAPS = (0, 50, 100, 150, 200, 250, 300, 400)
# Settled entries sit near the RD floor late in a season; a fresher entry
# (fewer games, or back from a break) is less certain and moves more.
TABLE_RDS = (glicko2_season.RD_FLOOR, 110.0)

_CACHE_SECONDS = 300
_cache: dict = {"at": 0.0, "event": None}


def _active_event():
    """The running season (cached a few minutes), or None."""
    now = time.monotonic()
    if _cache["at"] and now - _cache["at"] < _CACHE_SECONDS:
        return _cache["event"]
    try:
        from repositories.elo_repo import get_active_event

        event = get_active_event()
    except Exception as exc:
        logger.warning(f"ask_live_season: could not read the active season: {exc!r}")
        event = None
    _cache.update(at=now, event=event)
    return event


def calendar() -> list[dict]:
    """The season calendar rows from the Summit Format page."""
    try:
        text = CALENDAR_FILE.read_text(encoding="utf-8")
    except OSError:
        return []
    return [
        {"season": int(n), "start": start, "end": datetime.datetime.fromisoformat(end)}
        for n, start, end in _CALENDAR_ROW.findall(text)
    ]


def _when(at: datetime.datetime, now: datetime.datetime) -> str:
    at = at.astimezone(EASTERN)
    days = (at.date() - now.astimezone(EASTERN).date()).days
    rel = {0: "tonight", 1: "tomorrow night"}.get(days, f"in {days} days" if days > 1 else "already passed")
    clock = at.strftime("%I:%M %p").lstrip("0")
    return f"{at.strftime('%A, %B')} {at.day}, {at.year} at {clock} Eastern ({rel})"


def points_table(rd: float) -> list[tuple[int, int, int]]:
    """(gap, points for beating someone `gap` lower, points lost to them) at this RD."""
    at = "2026-01-01T12:00:00"
    rows = []
    for gap in GAPS:
        high = glicko2_season.Rating(1800.0, rd, glicko2_season.START_VOL, at)
        low = glicko2_season.Rating(1800.0 - gap, rd, glicko2_season.START_VOL, at)
        won, _ = glicko2_season.play(high, low, at)
        _, lost = glicko2_season.play(low, high, at)
        rows.append((gap, round(won.rating - 1800), round(1800 - lost.rating)))
    return rows


def _glicko_text() -> str:
    lines = [
        "This season is rated with GLICKO-2, not Elo. There is no K-factor this "
        "season: never explain points with Elo or K-factor math (K = 16 to 32, "
        "\"lower K of the two players\" and so on are Seasons 1-8 rules). Players "
        "often still say \"ELO\" when they mean their rating; answer for Glicko-2 "
        "anyway and call it their rating or points.",
        "How Glicko-2 moves points: each entry has a rating (starts at 1500) and an "
        f"uncertainty (RD, starts at {glicko2_season.START_RD:.0f}, shrinks with games "
        f"down to a floor of {glicko2_season.RD_FLOOR:.0f}, and grows back a little "
        "for each day without games). Higher uncertainty = bigger swings, both "
        "ways. Beating a lower-rated entry pays less, losing to one costs more. "
        "Results count right after each game.",
        f"Provisional: an entry's first {glicko2_season.PROVISIONAL_GAMES} ranked games "
        "are provisional; its rating and per-game changes are hidden until then, "
        f"and top cut needs {glicko2_season.TOP_CUT_MIN_GAMES}+ games.",
    ]
    for rd in TABLE_RDS:
        label = "settled entry (uncertainty at the floor)" if rd == glicko2_season.RD_FLOOR \
            else f"less settled entry (uncertainty about {rd:.0f})"
        cells = ", ".join(f"{gap} apart: +{won} / -{lost}" for gap, won, lost in points_table(rd))
        lines.append(
            f"Points per game for a {label}, both players equally settled, worked out "
            "with Summit's own Glicko-2 formula (win against the lower-rated one / loss "
            f"to them): {cells}. Use these for questions like how wide a Skill matching "
            "range keeps wins worth 10+. They are a guide: exact numbers depend on both "
            "entries' uncertainty."
        )
    return "\n".join(lines)


def _elo_text() -> str:
    return (
        "This season is rated with ELO (K-factor): the K rules in the Avatar-mode "
        "season guide apply."
    )


def _next_start(rows: list[dict], now: datetime.datetime) -> dict | None:
    today = now.astimezone(EASTERN).date()
    return next((r for r in rows if datetime.date.fromisoformat(r["start"]) > today), None)


def live_season_text(now: datetime.datetime | None = None, event: dict | None = None) -> str:
    """The block of live-season facts sent with every question."""
    now = now or datetime.datetime.now(EASTERN)
    event = event if event is not None else _active_event()
    rows = calendar()
    upcoming = [r for r in rows if r["end"] >= now]
    lines = ["LIVE SEASON (from Summit's database right now; trust this over any doc):"]
    if not event:
        lines.append("No season is running right now (break between seasons).")
        nxt = _next_start(rows, now)
        if nxt:
            lines.append(f"Next on the calendar: Season {nxt['season']}, starting {nxt['start']}.")
        return "\n".join(lines)

    system = event.get("rating_system") or glicko2_season.ELO
    mode = "Avatar mode (one rating per avatar you play)" if event.get("elo_mode") == "avatar" \
        else "Player mode (one season rating per player)"
    lines.append(f"Running: {event.get('event_name') or 'the current season'}, {mode}.")
    ends = event.get("scheduled_end_at")
    if ends:
        lines.append("It ends " + _when(datetime.datetime.fromtimestamp(int(ends), EASTERN), now) + ".")
    elif upcoming:
        row = upcoming[0]
        lines.append(f"Calendar: Season {row['season']} ends " + _when(row["end"], now) + ".")
    nxt = _next_start(rows, now)
    if nxt:
        lines.append(f"After that: Season {nxt['season']} starts {nxt['start']}.")
    lines.append(_glicko_text() if glicko2_season.is_glicko2({"rating_system": system}) else _elo_text())
    return "\n".join(lines)
