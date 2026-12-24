"""Meta Report: a twice-monthly look at what the Summit plays and wins with.

Each report covers one half-month period (the 1st-14th, or the 15th-month end)
and comes out at 00:01 UTC the day after the period ends, in step with the
two-week batches of ranked card data Play Sorcery Online releases for Card Win
Rates at 00:00 UTC on the 1st and 15th:

    Nov 1-14   -> published Nov 15
    Nov 15-30  -> published Dec 1

Until November 2026 data came out on a rolling two-week lag, with halves split
at the 15th (Sep 1-15 on Oct 1, Sep 16-30 on Oct 15). The switch releases all
of October (Oct 1-14 and Oct 15-31) on Nov 1.

Data sources, all held to the report's period:
  - Summit ranked games (match_records.db): Avatar + element pair share, win
    rates, tiers and matchups. Totals only; no ranked deck lists or player
    names ever leave this module.
  - PSO ranked card analytics (services/ranked_analytics): card play rates,
    risers and fallers, the sleeper pick.
  - Top 8 page events (repositories/events): tournaments in the period and the
    public deck list shown as "Deck to try".

Publishing a report (automatically on its publish day, or by an admin) posts
it to the Discord content channel, puts a banner on the home page and emails
confirmed subscribers. A background thread in each gunicorn worker does the
automatic build and the deliveries; a file lock keeps it to one worker.
"""

from __future__ import annotations

import calendar
import fcntl
import json
import logging
import math
import os
import smtplib
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from html import escape

import webapp_config
from repositories.meta_reports import MetaReportRepository
from services import rating_parity
from services.elo_gap import current_ratings, pre_match_select, ratings_then
from utils.match_tables import DATA_MATCH_FILTER

logger = logging.getLogger(__name__)

PUBLISH_DELAY = timedelta(minutes=1)  # reports come out at 00:01 UTC on the 1st and 15th, just after PSO's data
BATCH_RELEASE_START = date(2026, 11, 1)  # first batch release (all of October)
BATCH_FIRST_MONTH = (2026, 10)           # from here, halves split at the 14th, not the 15th
MIN_ARCHETYPE_GAMES = 20   # deck-games before an Avatar + element pair is listed...
MIN_ARCHETYPE_SHARE = 0.01  # ...and at least 1% of the period's decks
MIN_MATCHUP_GAMES = 10     # games before a matchup cell shows a number
MIN_SLEEPER_GAMES = 20    # PSO hides played win rates under 20 games, so this is its own floor
SLEEPER_MAX_SHARE = 0.10   # sleeper cards are in fewer than 10% of decks
MATCHUP_SIZE = 6           # most-played archetypes in the matchup grid
MOVERS = 5                 # risers and fallers shown
TIERS = ("S", "A", "B", "C")
AUTO_PUBLISH_GRACE_DAYS = 7  # don't auto-announce a period this far past its publish day
PSO_WAIT_DAYS = 3            # publish without card data if PSO hasn't released it by then
BANNER_CREATOR = "meta-report"
BANNER_DAYS = 14


# ---------------------------------------------------------------------- #
# Periods                                                                  #
# ---------------------------------------------------------------------- #

def _split_day(year: int, month: int) -> int:
    """Last day of a month's first half: the 15th before batch releases, the 14th after."""
    return 14 if (year, month) >= BATCH_FIRST_MONTH else 15


@dataclass(frozen=True)
class Period:
    year: int
    month: int
    half: str  # "a" = 1st to the split day, "b" = the day after to month end

    @classmethod
    def from_slug(cls, slug: str) -> "Period":
        try:
            y, m, h = slug.split("-")
            period = cls(int(y), int(m), h)
        except (ValueError, AttributeError):
            raise ValueError(f"Bad report period: {slug!r}")
        if h not in ("a", "b") or not 1 <= period.month <= 12 or not 2020 <= period.year <= 2100:
            raise ValueError(f"Bad report period: {slug!r}")
        return period

    @classmethod
    def containing(cls, day: date) -> "Period":
        return cls(day.year, day.month, "a" if day.day <= _split_day(day.year, day.month) else "b")

    @property
    def slug(self) -> str:
        return f"{self.year:04d}-{self.month:02d}-{self.half}"

    @property
    def start(self) -> date:
        return date(self.year, self.month, 1 if self.half == "a" else _split_day(self.year, self.month) + 1)

    @property
    def end(self) -> date:
        last = calendar.monthrange(self.year, self.month)[1]
        return date(self.year, self.month, _split_day(self.year, self.month) if self.half == "a" else last)

    @property
    def publish_day(self) -> date:
        """The day after the period ends: the 15th (for the 1st-14th) or the 1st of the next month.

        Periods released before BATCH_RELEASE_START keep the old rolling lag (the 1st or
        15th of the next month), and nothing newer comes out before it.
        """
        y, m = (self.year + 1, 1) if self.month == 12 else (self.year, self.month + 1)
        rolling = date(y, m, 1 if self.half == "a" else 15)
        if rolling < BATCH_RELEASE_START:
            return rolling
        return max(self.end + timedelta(days=1), BATCH_RELEASE_START)

    def previous(self) -> "Period":
        if self.half == "b":
            return Period(self.year, self.month, "a")
        y, m = (self.year - 1, 12) if self.month == 1 else (self.year, self.month - 1)
        return Period(y, m, "b")

    def label(self) -> str:
        return f"{calendar.month_abbr[self.month]} {self.start.day}–{self.end.day}, {self.year}"

    def publish_label(self) -> str:
        d = self.publish_day
        return f"{calendar.month_abbr[d.month]} {d.day}, {d.year}"


def latest_due_period(today: date) -> Period:
    """The newest period whose publish day has arrived."""
    period = Period.containing(today)
    while period.publish_day > today:
        period = period.previous()
    return period


def report_today(now: datetime | None = None) -> date:
    """Today's date on the report clock: UTC, rolling over at 00:01 UTC (PUBLISH_DELAY after midnight).

    Before that hour on the 1st or 15th it is still the day before, so the
    new period isn't due yet.
    """
    now = now or datetime.now(timezone.utc)
    return (now.astimezone(timezone.utc) - PUBLISH_DELAY).date()


def _utc_day(timestamp: str | None) -> str | None:
    """UTC "YYYY-MM-DD" for a match timestamp (naive values are server-local time)."""
    if not timestamp:
        return None
    try:
        return datetime.fromisoformat(str(timestamp)).astimezone(timezone.utc).date().isoformat()
    except ValueError:
        return str(timestamp)[:10]


# ---------------------------------------------------------------------- #
# Summit ranked games                                                      #
# ---------------------------------------------------------------------- #

def _archetype(raw_json: str | None) -> tuple[str, str] | None:
    """(avatar, "Air / Fire") for a stored ranked deck, or None if unreadable."""
    if not raw_json or raw_json in ("", "{}"):
        return None
    try:
        raw = json.loads(raw_json)
    except (TypeError, ValueError):
        return None
    from repositories.archetype_decks import deck_from_json

    deck = deck_from_json(raw, "x", None)
    if deck is None or deck.avatar in (None, "", "Unknown") or deck.elements == "None":
        return None
    return deck.avatar, deck.elements


def _deck_info(raw_json: str | None) -> tuple[tuple[str, str] | None, frozenset, float | None]:
    """(archetype, spellbook card names, average spell cost) for a stored ranked deck."""
    arch = _archetype(raw_json)
    if arch is None:
        return None, frozenset(), None
    try:
        spellbook = json.loads(raw_json).get("spellbook") or []
    except (TypeError, ValueError, AttributeError):
        return arch, frozenset(), None
    names, total, copies = set(), 0.0, 0
    for card in spellbook:
        if not isinstance(card, dict) or not card.get("name"):
            continue
        names.add(card["name"])
        try:
            cost = float(card.get("cost"))
            qty = max(1, int(card.get("quantity") or 1))
        except (TypeError, ValueError):
            continue
        total += cost * qty
        copies += qty
    return arch, frozenset(names), (total / copies if copies else None)


def _went_first(value) -> bool | None:
    v = str(value or "").strip().lower()
    return True if v in ("y", "yes", "true", "1") else False if v in ("n", "no", "false", "0") else None


def _shift_day(day: str, days: int) -> str:
    try:
        return (date.fromisoformat(day) + timedelta(days=days)).isoformat()
    except ValueError:
        return day


def ranked_games(period_from: str, period_through: str, db_path=None) -> list[dict]:
    """Every ranked game in the period as {winner, loser}, each an archetype or None."""
    path = db_path or webapp_config.MATCH_RECORDS_DB_PATH
    if not os.path.exists(path):
        return []
    games: list[dict] = []
    seen_ids: set = set()
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        for table, id_col in (("match_records", "match_id"), ("match_records_archive", "original_match_id"), ("season_match_records", "match_id")):
            try:
                cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            except sqlite3.Error:
                continue
            if not {"json_deck_data_winner", "json_deck_data_loser", "timestamp"} <= cols:
                continue
            # Ranked + Competitive Unranked (same rules, no rating change)
            ranked = f" AND {DATA_MATCH_FILTER}" if "match_type" in cols else ""
            ident = id_col if id_col in cols else "NULL"
            minutes = "match_time" if "match_time" in cols else "NULL"
            first = "winner_went_first" if "winner_went_first" in cols else "NULL"
            ids = "winner_id, losser_id" if {"winner_id", "losser_id"} <= cols else "NULL, NULL"
            event = "event_id" if "event_id" in cols else "NULL"
            ladder = "winner_avatar, loser_avatar" if {"winner_avatar", "loser_avatar"} <= cols else "NULL, NULL"
            pre = pre_match_select(cols)  # each side's rating before the game, for the Evenly matched view
            # Periods are UTC days; timestamps are server-local, so widen by a day and convert.
            rows = conn.execute(
                f"""SELECT {ident}, json_deck_data_winner, json_deck_data_loser,
                           timestamp, {minutes}, {first}, {ids}, {event}, {ladder}, {pre}
                    FROM {table}
                    WHERE substr(timestamp, 1, 10) BETWEEN ? AND ? {ranked}""",
                (_shift_day(period_from, -1), _shift_day(period_through, 1)),
            )
            for (match_id, winner_json, loser_json, stamp, mins, went_first,
                 winner_id, loser_id, event_id, winner_ladder, loser_ladder,
                 winner_pre, loser_pre, has_snapshot) in rows:
                day = _utc_day(stamp)
                if day is None or not period_from <= day <= period_through:
                    continue
                if match_id is not None:
                    if match_id in seen_ids:
                        continue  # archived copy of a live row
                    seen_ids.add(match_id)
                w, w_cards, w_cost = _deck_info(winner_json)
                l, l_cards, l_cost = _deck_info(loser_json)
                try:
                    mins = int(mins) if mins is not None and 0 < int(mins) < 240 else None
                except (TypeError, ValueError):
                    mins = None
                # Only totals ever leave this module: card names feed counts, never lists.
                games.append({"winner": w, "loser": l, "day": day, "minutes": mins,
                              "winnerFirst": _went_first(went_first),
                              "winnerCards": w_cards, "loserCards": l_cards,
                              "winnerCost": w_cost, "loserCost": l_cost,
                              # Who played, for the Top players view only; never leaves this module.
                              "winnerId": winner_id, "loserId": loser_id, "event": event_id,
                              "winnerLadder": winner_ladder, "loserLadder": loser_ladder,
                              # Ratings before the game, for the Evenly matched view only.
                              "winnerPre": winner_pre, "loserPre": loser_pre, "snapshot": has_snapshot})
    finally:
        conn.close()
    return games


def _tier_score(wins: int, games: int, share: float) -> float:
    """Win rate pulled toward 50% on small samples, plus a little credit for popularity."""
    adjusted = (wins + 15) / (games + 30)
    return (adjusted - 0.5) * 100 + math.log2(share * 100 + 1) * 1.5


def archetype_stats(games: list[dict], floor: int = MIN_ARCHETYPE_GAMES) -> dict:
    # Grouped by Avatar only (Bruce's call): element pairs split the tiers too thin.
    counts: dict[tuple, list[int]] = {}
    for g in games:
        for side, won in (("winner", True), ("loser", False)):
            arch = g[side]
            if arch is None:
                continue
            c = counts.setdefault((arch[0], ""), [0, 0])
            c[0] += 1
            c[1] += 1 if won else 0
    deck_games = sum(c[0] for c in counts.values())
    rows = []
    minimum = max(floor, math.ceil(deck_games * MIN_ARCHETYPE_SHARE))
    for (avatar, elements), (n, wins) in counts.items():
        if n < minimum:
            continue
        share = n / deck_games if deck_games else 0.0
        rows.append({
            "avatar": avatar,
            "elements": elements,
            "games": n,
            "wins": wins,
            "winRate": round(wins / n * 100, 1),
            "share": round(share * 100, 1),
            "score": round(_tier_score(wins, n, share), 2),
        })
    rows.sort(key=lambda r: -r["score"])
    total = len(rows)
    # Proportional tiers, capped so a fragmented meta doesn't flood the top.
    s_cut = min(4, max(1, round(total * 0.10)))
    a_cut = s_cut + min(8, round(total * 0.20))
    b_cut = a_cut + min(12, round(total * 0.30))
    cuts = (s_cut, a_cut, b_cut)
    for i, row in enumerate(rows):
        row["tier"] = TIERS[0] if i < cuts[0] else TIERS[1] if i < cuts[1] else TIERS[2] if i < cuts[2] else TIERS[3]
    return {"rankedGames": len(games), "deckGames": deck_games, "minArchetypeGames": minimum,
            "archetypes": rows}


def matchup_grid(games: list[dict], archetypes: list[dict] | None = None,
                 min_games: int = MIN_MATCHUP_GAMES) -> dict:
    """Avatar against Avatar. Element pairs split the games too thin for matchups."""
    totals: dict[str, int] = {}
    for g in games:
        for side in ("winner", "loser"):
            if g[side]:
                totals[g[side][0]] = totals.get(g[side][0], 0) + 1
    keys = [a for a, _n in sorted(totals.items(), key=lambda kv: -kv[1])][:MATCHUP_SIZE]
    index = {k: i for i, k in enumerate(keys)}
    wins = [[0] * len(keys) for _ in keys]
    for g in games:
        w, l = g["winner"], g["loser"]
        if w and l and w[0] in index and l[0] in index and w[0] != l[0]:
            wins[index[w[0]]][index[l[0]]] += 1
    cells = []
    for i in range(len(keys)):
        row = []
        for j in range(len(keys)):
            n = wins[i][j] + wins[j][i]
            if i == j:
                row.append(None)
            elif n < min_games:
                row.append({"games": n, "winRate": None})
            else:
                row.append({"games": n, "winRate": round(wins[i][j] / n * 100, 1)})
        cells.append(row)
    return {"archetypes": [{"avatar": a, "elements": ""} for a in keys], "cells": cells,
            "minGames": min_games, "by": "avatar"}


ELEMENTS = ("Air", "Earth", "Fire", "Water")


# ---------------------------------------------------------------------- #
# Deck type matchups ("what does my deck lose to?")                        #
# ---------------------------------------------------------------------- #
# Deck types are the Deck Archetypes page's element groups: a deck's top two
# elements by Spellbook copies (repositories.archetype_decks.element_label),
# so "Fire" is a mono Fire deck and "Air / Fire" a two-element deck. "Any X"
# takes every group with that element, like the Deck Archetypes Element filter.

def _deck_type_label(key: str) -> str:
    if key.startswith("any:"):
        return f"Any {key[4:]} deck"
    return f"Mono {key}" if " / " not in key else key


def _deck_type_keys(elements: str) -> list[str]:
    """Every deck type key a deck's element label belongs to."""
    return [elements] + [f"any:{e}" for e in elements.split(" / ") if e in ELEMENTS]


def deck_type_matchups(games: list[dict], min_deck_games: int = MIN_ARCHETYPE_GAMES) -> dict:
    """For each deck type (optionally with one Avatar), what it beats and loses to.

    Your side needs as many games as an Avatar does to make the tiers; each
    opponent row needs MIN_MATCHUP_GAMES, like a matchup grid cell. A game where
    both decks fit the pick is a mirror and is left out. Totals only.
    """
    # pick -> [games, wins, {view: {opponent: [games, wins]}}]
    stats: dict[tuple[str, str], list] = {}
    for g in games:
        w, l = g["winner"], g["loser"]
        if not (w and l):
            continue
        sides = ((w, l, True), (l, w, False))
        picks = [{(k, a) for k in _deck_type_keys(me[1]) for a in ("", me[0])} for me, _o, _won in sides]
        for (me, opp, won), mine, theirs in zip(sides, picks, reversed(picks)):
            for pick in mine - theirs:
                rec = stats.setdefault(pick, [0, 0, {"avatar": {}, "deckType": {}, "both": {}}])
                rec[0] += 1
                rec[1] += 1 if won else 0
                for view, name in (("avatar", opp[0]), ("deckType", opp[1]), ("both", f"{opp[0]}|{opp[1]}")):
                    cell = rec[2][view].setdefault(name, [0, 0])
                    cell[0] += 1
                    cell[1] += 1 if won else 0

    picks: dict[str, dict] = {}
    options: dict[str, dict] = {}
    for (key, avatar), (n, wins, views) in stats.items():
        if n < min_deck_games:
            continue
        rows = {}
        for view, opps in views.items():
            out = []
            for name, (m, won) in opps.items():
                if m < MIN_MATCHUP_GAMES:
                    continue
                row = {"games": m, "winRate": round(won / m * 100, 1)}
                if view == "both":
                    row["avatar"], row["elements"] = name.split("|", 1)
                elif view == "avatar":
                    row["avatar"] = name
                else:
                    row["elements"] = name
                out.append(row)
            out.sort(key=lambda r: (r["winRate"], -r["games"]))
            rows[view] = out
        picks[f"{key}|{avatar}"] = {"games": n, "winRate": round(wins / n * 100, 1), **rows}
        opt = options.setdefault(key, {"key": key, "label": _deck_type_label(key),
                                       "kind": "any" if key.startswith("any:") else "pair" if " / " in key else "mono",
                                       "games": 0, "avatars": []})
        if avatar:
            opt["avatars"].append({"avatar": avatar, "games": n})
        else:
            opt["games"] = n
    kind_order = {"mono": 0, "pair": 1, "any": 2}
    ordered = sorted((o for o in options.values() if o["games"]),
                     key=lambda o: (kind_order[o["kind"]], -o["games"]))
    for o in ordered:
        o["avatars"].sort(key=lambda a: -a["games"])
    return {"options": ordered, "picks": picks, "minDeckGames": min_deck_games,
            "minGames": MIN_MATCHUP_GAMES}


MIN_SIGNAL_GAMES = 5       # games each side of a comparison needs before a counter signal shows
MIN_KEY_CARD_DECKS = 10    # winning decks that must run a card before it's named


def element_shares(games: list[dict]) -> dict[str, float]:
    sides = [g[s] for g in games for s in ("winner", "loser") if g[s]]
    if not sides:
        return {}
    return {e: round(sum(1 for a in sides if e in a[1].split(" / ")) / len(sides) * 100, 1) for e in ELEMENTS}


def element_trend(games: list[dict], previous_games: list[dict], period: "Period") -> dict:
    """Each element's share of ranked decks, day by day across the period."""
    by_day: dict[str, list[dict]] = {}
    for g in games:
        if g.get("day"):
            by_day.setdefault(g["day"], []).append(g)
    days = []
    d = period.start
    while d <= period.end:
        days.append(d.isoformat())
        d += timedelta(days=1)
    series = {e: [] for e in ELEMENTS}
    counts = []
    for day in days:
        shares = element_shares(by_day.get(day, []))
        counts.append(sum(1 for g in by_day.get(day, []) for s in ("winner", "loser") if g[s]))
        for e in ELEMENTS:
            series[e].append(shares.get(e))
    now, before = element_shares(games), element_shares(previous_games)
    return {
        "days": days,
        "decks": counts,
        "series": series,
        "share": now,
        "change": {e: round(now[e] - before[e], 1) for e in now if e in before},
    }


def _rate(wins: int, n: int) -> float:
    return round(wins / n * 100, 1)


def _avg(values: list) -> float | None:
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _counter_signals(target: str, counter: str, games: list[dict]) -> tuple[list[dict], str | None]:
    """Why a counter works, worked out from game length, turn order, curve, elements and cards."""
    head = [g for g in games if g["winner"] and g["loser"]
            and {g["winner"][0], g["loser"][0]} == {target, counter}]
    signals = []

    # Speed: how long the counter's wins take, against the target's other games.
    fast = [g["minutes"] for g in head if g["winner"][0] == counter]
    other = [g["minutes"] for g in games if g["winner"] and g["loser"]
             and target in (g["winner"][0], g["loser"][0])
             and counter not in (g["winner"][0], g["loser"][0])]
    fast, other = [m for m in fast if m], [m for m in other if m]
    if len(fast) >= MIN_SIGNAL_GAMES and len(other) >= MIN_SIGNAL_GAMES:
        a, b = round(_avg(fast)), round(_avg(other))
        if abs(a - b) >= 3:
            signals.append({"kind": "speed", "faster": a < b,
                            "text": f"{'Faster' if a < b else 'Longer'} games: {a} min vs {b} for {target}'s other games"})

    # Turn order: the counter's win rate on the play and on the draw.
    play = [(g["winner"][0] == counter) for g in head
            if g["winnerFirst"] is not None and ((g["winner"][0] == counter) == g["winnerFirst"])]
    draw = [(g["winner"][0] == counter) for g in head
            if g["winnerFirst"] is not None and ((g["winner"][0] == counter) != g["winnerFirst"])]
    if len(play) >= MIN_SIGNAL_GAMES and len(draw) >= MIN_SIGNAL_GAMES:
        p, d = _rate(sum(play), len(play)), _rate(sum(draw), len(draw))
        if abs(p - d) >= 10:
            signals.append({"kind": "turn", "first": p > d,
                            "text": f"On the play: {round(p)}% · on the draw: {round(d)}%"})

    # Curve: average spell cost of each side in these games.
    def costs(name):
        return [g["winnerCost"] if g["winner"][0] == name else g["loserCost"] for g in head]
    c_cost, t_cost = [x for x in costs(counter) if x is not None], [x for x in costs(target) if x is not None]
    if len(c_cost) >= MIN_SIGNAL_GAMES and len(t_cost) >= MIN_SIGNAL_GAMES:
        a, b = _avg(c_cost), _avg(t_cost)
        if abs(a - b) >= 0.4:
            signals.append({"kind": "curve", "lower": a < b,
                            "text": f"{'Lower' if a < b else 'Higher'} curve: {a:.1f} average cost vs {b:.1f}"})

    # Element pair the counter brings to this matchup.
    pairs: dict[str, int] = {}
    for g in head:
        side = g["winner"] if g["winner"][0] == counter else g["loser"]
        pairs[side[1]] = pairs.get(side[1], 0) + 1
    if pairs:
        pair, n = max(pairs.items(), key=lambda kv: kv[1])
        if n / len(head) >= 0.6:
            signals.append({"kind": "elements", "text": f"Mostly {pair} {counter} ({round(n / len(head) * 100)}% of these games)"})

    # Key card: run far more often by the counter's winning decks here than by its decks overall.
    winning = [g["winnerCards"] for g in head if g["winner"][0] == counter and g["winnerCards"]]
    all_decks = [g[f"{s}Cards"] for g in games for s in ("winner", "loser")
                 if g[s] and g[s][0] == counter and g[f"{s}Cards"]]
    best = None
    if len(winning) >= MIN_KEY_CARD_DECKS and all_decks:
        seen: dict[str, int] = {}
        for cards in winning:
            for c in cards:
                seen[c] = seen.get(c, 0) + 1
        for card, n in seen.items():
            if n < MIN_KEY_CARD_DECKS:
                continue
            base = sum(1 for cards in all_decks if card in cards) / len(all_decks)
            ratio = (n / len(winning)) / base if base else 0
            if ratio >= 1.5 and (best is None or ratio > best[1]):
                best = (card, ratio)
    if best:
        signals.append({"kind": "card", "card": best[0],
                        "text": f"Winning {counter} decks ran {best[0]} {best[1]:.1f}× as often as {counter} decks overall"})

    parts = []
    for sig in signals:
        if sig["kind"] == "speed" and sig["faster"]:
            parts.append("wins it fast")
        elif sig["kind"] == "speed":
            parts.append("wins the long game")
        elif sig["kind"] == "curve":
            parts.append("does it on a lower curve" if sig["lower"] else "goes over the top with bigger spells")
        elif sig["kind"] == "turn":
            parts.append("wants to go first" if sig["first"] else "does fine on the draw")
        elif sig["kind"] == "card":
            parts.append(f"the winning lists lean on {sig['card']}")
    if not parts:
        return signals, None
    text = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    return signals, f"{counter} {text}."


def counter_picks(games: list[dict], archetypes: list[dict]) -> list[dict]:
    """For each S tier Avatar, the Avatar that beats it most often."""
    picks = []
    for target in [a["avatar"] for a in archetypes if a.get("tier") == "S"]:
        vs: dict[str, list[int]] = {}
        rest = [0, 0]
        for g in games:
            w, l = g["winner"], g["loser"]
            if not (w and l) or w[0] == l[0] or target not in (w[0], l[0]):
                continue
            other = l[0] if w[0] == target else w[0]
            rec = vs.setdefault(other, [0, 0])
            rec[0] += 1
            rec[1] += 1 if w[0] == other else 0
        best = None
        for other, (n, other_wins) in vs.items():
            if n < MIN_MATCHUP_GAMES:
                continue
            rate = other_wins / n
            if rate > 0.5 and (best is None or rate > best[1]):
                best = (other, rate, n, other_wins)
        if not best:
            continue
        counter, rate, n, _wins = best
        for other, (m, other_wins) in vs.items():
            if other != counter:
                rest[0] += m
                rest[1] += m - other_wins
        signals, why = _counter_signals(target, counter, games)
        picks.append({
            "target": target,
            "counter": counter,
            "winRate": round(rate * 100, 1),
            "games": n,
            "targetElsewhere": _rate(rest[1], rest[0]) if rest[0] else None,
            "targetVsCounter": round((1 - rate) * 100, 1),
            "signals": [sig["text"] for sig in signals],
            "why": why,
        })
    return picks


def tournament_vs_ladder(games: list[dict], top8_avatars: list[str]) -> dict:
    """Avatars whose Top 8 share is far from their ranked share."""
    if len(top8_avatars) < 8:
        return {"available": False}
    sides = [g[s][0] for g in games for s in ("winner", "loser") if g[s]]
    if not sides:
        return {"available": False}
    ranked: dict[str, int] = {}
    for a in sides:
        ranked[a] = ranked.get(a, 0) + 1
    top8: dict[str, int] = {}
    for a in top8_avatars:
        top8[a] = top8.get(a, 0) + 1
    rows = []
    for a in set(ranked) | set(top8):
        t, r = top8.get(a, 0), ranked.get(a, 0) / len(sides) * 100
        rows.append({"avatar": a, "top8": t, "top8Total": len(top8_avatars),
                     "top8Share": round(t / len(top8_avatars) * 100, 1), "rankedShare": round(r, 1),
                     "gap": t / len(top8_avatars) * 100 - r})
    tournament = sorted((x for x in rows if x["top8"] >= 2 and x["gap"] >= 5), key=lambda x: -x["gap"])[:3]
    ladder = sorted((x for x in rows if x["rankedShare"] >= 3 and x["gap"] <= -5), key=lambda x: x["gap"])[:3]
    for x in tournament + ladder:
        x.pop("gap")
    return {"available": bool(tournament or ladder), "tournament": tournament, "ladder": ladder,
            "top8Decks": len(top8_avatars)}


def _with_moves(current: list[dict], previous: list[dict]) -> None:
    before = {(r["avatar"], r["elements"]): TIERS.index(r["tier"]) for r in previous}
    for row in current:
        key = (row["avatar"], row["elements"])
        row["move"] = "new" if key not in before else before[key] - TIERS.index(row["tier"])


# ---------------------------------------------------------------------- #
# Top players view                                                         #
# ---------------------------------------------------------------------- #
# The same ranked sections, worked out from games played by each Avatar's best
# players. Bruce's definition (2026-12-01): for each Avatar, its TOP_PLAYERS
# highest rated players on that Avatar's season ladder who are settled
# (TOP_MIN_GAMES+ games on it), as of the end of the report period. Their games
# on that Avatar count against anyone; matchups and counter picks use games
# where both players are top players. Ratings come from the per-game avatar
# rating saved on each match row, so a report built late still uses the
# standings the period ended with. Totals only: player ids never leave this
# module, card names are dropped, and an Avatar needs TOP_MIN_PLAYERS
# different top players and TOP_MIN_GAMES_SHOWN games before it appears.

TOP_PLAYERS = 10        # top players per Avatar
TOP_MIN_GAMES = 8       # games on the Avatar before a player is settled (Glicko-2 provisional)
TOP_MIN_PLAYERS = 5     # different top players an Avatar needs in the period
TOP_MIN_GAMES_SHOWN = 40  # top players' games an Avatar needs to be listed


def avatar_ladder(period_through: str, db_path=None) -> dict[tuple, dict]:
    """{(event, player, avatar): {"rating", "games", "at"}} at the end of the period,
    from each match row's saved avatar rating (Avatar mode seasons only)."""
    path = db_path or webapp_config.MATCH_RECORDS_DB_PATH
    if not os.path.exists(path):
        return {}
    entries: dict[tuple, dict] = {}
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        for table in ("match_records_archive", "match_records", "season_match_records"):
            try:
                cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            except sqlite3.Error:
                continue
            need = {"winner_id", "losser_id", "winner_avatar", "loser_avatar",
                    "winner_avatar_elo_after", "loser_avatar_elo_after", "timestamp"}
            if not need <= cols:
                continue
            event = "event_id" if "event_id" in cols else "NULL"
            games = ("winner_avatar_games, loser_avatar_games"
                     if {"winner_avatar_games", "loser_avatar_games"} <= cols else "NULL, NULL")
            ranked = " AND (match_type = 'ranked' OR match_type IS NULL)" if "match_type" in cols else ""
            rows = conn.execute(
                f"""SELECT {event}, timestamp, winner_id, losser_id, winner_avatar, loser_avatar,
                           winner_avatar_elo_after, loser_avatar_elo_after, {games}
                    FROM {table}
                    WHERE winner_avatar_elo_after IS NOT NULL
                      AND substr(timestamp, 1, 10) <= ? {ranked}""",
                (_shift_day(period_through, 1),),
            )
            for ev, stamp, w_id, l_id, w_av, l_av, w_elo, l_elo, w_n, l_n in rows:
                day = _utc_day(stamp)
                if day is None or day > period_through:
                    continue
                for pid, av, elo, n in ((w_id, w_av, w_elo, w_n), (l_id, l_av, l_elo, l_n)):
                    if pid is None or not av or elo is None:
                        continue
                    key = (ev, str(pid), av)
                    rec = entries.setdefault(key, {"rating": elo, "games": 0, "counted": 0, "at": ""})
                    rec["counted"] += 1
                    if str(stamp) >= rec["at"]:
                        rec["at"], rec["rating"] = str(stamp), elo
                        if n is not None:
                            rec["games"] = n
    finally:
        conn.close()
    for rec in entries.values():
        rec["games"] = max(rec["games"], rec.pop("counted"))
    return entries


def top_players(games: list[dict], ladder: dict[tuple, dict]) -> dict[str, set]:
    """{avatar: {player ids}}: each Avatar's top settled players on the season(s) the games belong to."""
    events = {g.get("event") for g in games}
    latest: dict[tuple, dict] = {}
    for (ev, pid, av), rec in ladder.items():
        if events - {None} and ev not in events:
            continue
        if rec["games"] < TOP_MIN_GAMES:
            continue
        cur = latest.get((pid, av))
        if cur is None or rec["at"] > cur["at"]:
            latest[(pid, av)] = rec
    by_avatar: dict[str, list] = {}
    for (pid, av), rec in latest.items():
        by_avatar.setdefault(av, []).append((rec["rating"], pid))
    return {av: {pid for _r, pid in sorted(rows, key=lambda r: (-r[0], r[1]))[:TOP_PLAYERS]}
            for av, rows in by_avatar.items()}


def top_player_games(games: list[dict], top: dict[str, set]) -> tuple[list[dict], dict[str, int]]:
    """Games with every side that isn't a top player's blanked out, card names dropped.

    Returns (games, {avatar: different top players seen}). Avatars with fewer
    than TOP_MIN_PLAYERS top players in the period are blanked too.
    """
    def is_top(g, side):
        pid, deck = g.get(f"{side}Id"), g[side]
        if pid is None or deck is None:
            return False
        av = g.get(f"{side}Ladder") or deck[0]
        return str(pid) in top.get(av, ())

    players: dict[str, set] = {}
    for g in games:
        for side in ("winner", "loser"):
            if is_top(g, side):
                players.setdefault(g[side][0], set()).add(str(g[f"{side}Id"]))
    shown = {av for av, ids in players.items() if len(ids) >= TOP_MIN_PLAYERS}
    out = []
    for g in games:
        keep = {side: g[side] if is_top(g, side) and g[side][0] in shown else None
                for side in ("winner", "loser")}
        if not (keep["winner"] or keep["loser"]):
            continue
        out.append({**g, **keep, "winnerCards": frozenset(), "loserCards": frozenset(),
                    "winnerId": None, "loserId": None})
    return out, {av: len(players[av]) for av in sorted(shown)}


def top_ranked_section(games: list[dict], previous_games: list[dict], period: "Period", db_path=None) -> dict:
    """The ranked sections again, from top players' games. Totals only."""
    ladder = avatar_ladder(period.end.isoformat(), db_path)
    prev = period.previous()
    prev_ladder = avatar_ladder(prev.end.isoformat(), db_path)
    top_games, pilots = top_player_games(games, top_players(games, ladder))
    prev_games, _ = top_player_games(previous_games, top_players(previous_games, prev_ladder))
    ranked = archetype_stats(top_games, TOP_MIN_GAMES_SHOWN)
    for row in ranked["archetypes"]:
        row["players"] = pilots.get(row["avatar"], 0)
    _with_moves(ranked["archetypes"], archetype_stats(prev_games, TOP_MIN_GAMES_SHOWN)["archetypes"])
    ranked["topGames"] = len(top_games)
    ranked["matchups"] = matchup_grid(top_games, ranked["archetypes"])
    ranked["counters"] = counter_picks(top_games, ranked["archetypes"])
    ranked["deckTypes"] = deck_type_matchups(top_games, ranked["minArchetypeGames"])
    ranked["elementTrend"] = element_trend(top_games, prev_games, period)
    return {
        "available": bool(ranked["archetypes"]),
        "definition": {"perAvatar": TOP_PLAYERS, "minGames": TOP_MIN_GAMES,
                       "minPlayers": TOP_MIN_PLAYERS, "minAvatarGames": TOP_MIN_GAMES_SHOWN},
        "ranked": ranked,
    }


def with_top_players(report: dict | None, repo: MetaReportRepository | None = None, db_path=None) -> dict | None:
    """Reports built before the Top players view get it from our own match records
    (never PSO) the first time they're opened, and it's saved with the report."""
    if not report:
        return report
    payload = report.get("payload") or {}
    if "ranked" not in payload or "top" in payload:
        return report
    try:
        period = Period.from_slug(report["slug"])
        games = ranked_games(report["from"], report["through"], db_path)
        prev = period.previous()
        previous_games = ranked_games(prev.start.isoformat(), prev.end.isoformat(), db_path)
        payload["top"] = top_ranked_section(games, previous_games, period, db_path)
        (repo or MetaReportRepository()).update_payload(report["slug"], payload)
    except Exception:
        logger.exception("Top players backfill failed for %s", report.get("slug"))
    return report


# ---------------------------------------------------------------------- #
# Evenly matched view                                                      #
# ---------------------------------------------------------------------- #
# The same ranked sections, worked out only from games where the two players'
# ratings before the game were within rating_parity.EVEN_GAP points (Bruce,
# 2026-12-01: the actual gap, not the same 100-point bracket). It answers how
# an Avatar does when skill is equal, so Avatars that mostly beat lower rated
# players stop looking stronger than they are. Ratings are the ones the Avatar
# pages use (elo_gap): the stored pre-game rating, today's rating for older
# games that stored none, and a side still provisional then is left out.
# Totals only: card names are dropped and player ids never leave this module.

EVEN_MIN_GAMES_SHOWN = 40  # evenly matched games an Avatar needs to be listed


def _fallback_ratings(elo_db_path=None) -> dict:
    path = elo_db_path or webapp_config.ELO_DB_PATH
    if not os.path.exists(path):
        return {}
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            return current_ratings(conn)
        finally:
            conn.close()
    except sqlite3.Error:
        return {}


def even_games(games: list[dict], fallback: dict) -> list[dict]:
    """The evenly matched games, card names and player ids dropped."""
    out = []
    for g in games:
        w_now = fallback.get(str(g.get("winnerId"))) if g.get("winnerId") is not None else None
        l_now = fallback.get(str(g.get("loserId"))) if g.get("loserId") is not None else None
        w, l = ratings_then(g.get("winnerPre"), g.get("loserPre"), g.get("snapshot") or 0, w_now, l_now)
        if w is None or l is None or abs(w - l) > rating_parity.EVEN_GAP:
            continue
        out.append({**g, "winnerCards": frozenset(), "loserCards": frozenset(),
                    "winnerId": None, "loserId": None, "winnerPre": None, "loserPre": None})
    return out


def even_ranked_section(games: list[dict], previous_games: list[dict], period: "Period",
                        elo_db_path=None) -> dict:
    """The ranked sections again, from evenly matched games. Totals only."""
    fallback = _fallback_ratings(elo_db_path)
    cur = even_games(games, fallback)
    prev = even_games(previous_games, fallback)
    ranked = archetype_stats(cur, EVEN_MIN_GAMES_SHOWN)
    _with_moves(ranked["archetypes"], archetype_stats(prev, EVEN_MIN_GAMES_SHOWN)["archetypes"])
    ranked["evenGames"] = len(cur)
    ranked["allGames"] = len(games)
    ranked["matchups"] = matchup_grid(cur, ranked["archetypes"])
    ranked["counters"] = counter_picks(cur, ranked["archetypes"])
    ranked["deckTypes"] = deck_type_matchups(cur, ranked["minArchetypeGames"])
    ranked["elementTrend"] = element_trend(cur, prev, period)
    return {
        "available": bool(ranked["archetypes"]),
        "definition": {"gap": rating_parity.EVEN_GAP, "minAvatarGames": EVEN_MIN_GAMES_SHOWN},
        "ranked": ranked,
    }


def with_even_matches(report: dict | None, repo: MetaReportRepository | None = None,
                      db_path=None, elo_db_path=None) -> dict | None:
    """Reports built before the Evenly matched view get it from our own match
    records (never PSO) the first time they're opened, and it's saved with the report."""
    if not report:
        return report
    payload = report.get("payload") or {}
    if "ranked" not in payload or "even" in payload:
        return report
    try:
        period = Period.from_slug(report["slug"])
        games = ranked_games(report["from"], report["through"], db_path)
        prev = period.previous()
        previous_games = ranked_games(prev.start.isoformat(), prev.end.isoformat(), db_path)
        payload["even"] = even_ranked_section(games, previous_games, period, elo_db_path)
        (repo or MetaReportRepository()).update_payload(report["slug"], payload)
    except Exception:
        logger.exception("Evenly matched backfill failed for %s", report.get("slug"))
    return report


# ---------------------------------------------------------------------- #
# Limited tab                                                              #
# ---------------------------------------------------------------------- #
# The Limited format (draft/sealed league games, Limited brackets and PSO
# event tables), worked out only from our own Limited match records in
# match_records.db, never PSO. In Limited most decks share a handful of
# Avatars, so deck colours (the deck's top two elements, like the Deck
# Archetypes page) lead the tab; Avatars come second. Totals only: no deck
# lists, no player names, and card names only as counts across many decks.

LIMITED_MIN_GAMES = 8          # deck-games before a colour pair or Avatar is listed
LIMITED_MIN_MATCHUP_GAMES = 6  # games before a colour matchup cell shows a number
LIMITED_MIN_CARD_DECKS = 8     # decks that must run a card before its win rate shows
LIMITED_CARD_ROWS = 10


def _has_deck(raw_json) -> bool:
    return bool(raw_json) and str(raw_json).strip() not in ("", "{}", "null")


# Limited format from the cards themselves: Limited games save no format, so a
# deck whose cards almost all come from one set (Gothic, Beta, ...) is that set's
# draft, and anything else is Cube. A game where either deck reads as Cube is
# Cube (a set draft gives everyone that set). A saved format column wins.
SET_DRAFT_SHARE = 0.85   # share of a deck's known cards that must be printed in one set
MIN_SET_CARDS = 10       # known cards needed before a deck gets a format
NON_DRAFT_SETS = {"Promotional"}
CUBE = "Cube"
# Cube is split by set era ("Cube (Gothic)"): a new main set swaps many cards in
# and out, so each era is its own format. An era starts on the release day of a
# set with at least this many cards (skips precons, promos and tiny sets).
ERA_MIN_CARDS = 200   # Gothic 447, Arthurian Legends 227; Frost Mage Vs. Lavamancer precon 120
# A readable Limited deck with no Avatar saved played the default Avatar.
DEFAULT_LIMITED_AVATAR = "Spellslinger"
_card_sets_cache: dict = {"at": 0.0, "sets": None, "order": None, "eras": None}


def _card_sets() -> tuple[dict[str, frozenset], dict[str, int]]:
    """Card name (casefold) -> the sets it's printed in; set -> release order.

    From the card catalog (kept in sync with new sets), with the bundled
    All_Cards_Array.json filling anything the catalog lacks. Cached for an hour.
    """
    now = time.time()
    if _card_sets_cache["sets"] is not None and now - _card_sets_cache["at"] < 3600:
        return _card_sets_cache["sets"], _card_sets_cache["order"]
    sets: dict[str, set] = {}
    released: dict[str, str] = {}

    def add(name, set_list):
        for entry in set_list or []:
            if isinstance(entry, dict) and entry.get("name") and entry["name"] not in NON_DRAFT_SETS:
                sets.setdefault(name.casefold(), set()).add(entry["name"])
                released.setdefault(entry["name"], str(entry.get("releasedAt") or "9999"))

    try:
        with open(webapp_config.ALL_CARDS_PATH, encoding="utf-8") as f:
            for raw in json.load(f):
                if raw.get("name"):
                    add(raw["name"], raw.get("sets"))
    except (OSError, ValueError, AttributeError):
        logger.warning("Meta Report: bundled card list unavailable for Limited formats")
    try:
        conn = sqlite3.connect(f"file:{webapp_config.ELO_DB_PATH}?mode=ro", uri=True)
        try:
            for name, sets_json in conn.execute("SELECT name, sets_json FROM card_catalog"):
                try:
                    add(name, json.loads(sets_json or "[]"))
                except ValueError:
                    continue
        finally:
            conn.close()
    except sqlite3.Error:
        pass
    frozen = {k: frozenset(v) for k, v in sets.items()}
    order = {name: i for i, name in enumerate(sorted(released, key=lambda n: released[n]))}
    size: dict[str, int] = {}
    for card_sets in frozen.values():
        for name in card_sets:
            size[name] = size.get(name, 0) + 1
    eras = sorted((released[name][:10], name) for name in released
                  if size.get(name, 0) >= ERA_MIN_CARDS and released[name][:4] != "9999")
    _card_sets_cache.update(at=now, sets=frozen, order=order, eras=eras)
    return frozen, order


def cube_era(day: str | None) -> str | None:
    """The newest main set out on that day (UTC date), which names its Cube era."""
    _card_sets()
    era = None
    for released, name in _card_sets_cache["eras"] or []:
        if day and released <= day:
            era = name
    return era


def cube_label(day: str | None) -> str:
    era = cube_era(day)
    return f"{CUBE} ({era})" if era else CUBE


def deck_format(card_names, min_cards: int = MIN_SET_CARDS) -> str | None:
    """The set a Limited deck was drafted from, "Cube" for a mix, None if unknown."""
    sets, order = _card_sets()
    known = [sets[n.casefold()] for n in card_names if isinstance(n, str) and n and n.casefold() in sets]
    if len(known) < min_cards:
        return None
    counts: dict[str, int] = {}
    for card_sets in known:
        for name in card_sets:
            counts[name] = counts.get(name, 0) + 1
    # The newest set that holds nearly every card: a Beta draft is also all Alpha cards.
    fits = [name for name, n in counts.items() if n / len(known) >= SET_DRAFT_SHARE]
    if not fits:
        return CUBE
    return max(fits, key=lambda name: order.get(name, -1))


def game_format(winner_format: str | None, loser_format: str | None) -> str | None:
    found = {f for f in (winner_format, loser_format) if f}
    if not found:
        return None
    if CUBE in found or len(found) > 1:
        return CUBE
    return found.pop()


MIN_PLAYED_SET_CARDS = 8   # played cards needed before they name a format
PLAYED_MATCH_HOURS = 12    # PSO's report and our saved game must be this close


def _stamp(value) -> datetime | None:
    """A timestamp as naive UTC (naive values are server-local, like _utc_day)."""
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is None and " " in str(value):
        return moment  # SQLite CURRENT_TIMESTAMP is already UTC
    return moment.astimezone(timezone.utc).replace(tzinfo=None)


def _played_cards_index(conn, tables) -> dict:
    """(winner id, loser id) -> [(time, {player id: played card names})] from PSO's Limited reports.

    PSO's automatic result reports save the cards each player played. Most Limited
    games have no saved deck, so these name the format for them.
    """
    if "sorcery_online_match_callbacks" not in tables:
        return {}
    cols = {r[1] for r in conn.execute("PRAGMA table_info(sorcery_online_match_callbacks)")}
    if not {"queue_type", "winner_id", "loser_id", "played_cards", "created_at"} <= cols:
        return {}
    fmt_col = "format" if "format" in cols else "NULL"
    index: dict = {}
    for w_id, l_id, played, created, reported in conn.execute(
            f"""SELECT winner_id, loser_id, played_cards, created_at, {fmt_col}
                FROM sorcery_online_match_callbacks
                WHERE queue_type = 'limited' AND (played_cards IS NOT NULL OR {fmt_col} IS NOT NULL)"""):
        moment = _stamp(created)
        try:
            cards = json.loads(played) if played else {}
        except (TypeError, ValueError):
            cards = {}
        if moment is None or not isinstance(cards, dict):
            continue
        index.setdefault((str(w_id), str(l_id)), []).append((moment, cards, _clean_format(reported)))
    return index


def _pso_report(index: dict, w_id, l_id, stamp):
    """(played cards by player, reported format) of PSO's report for a saved game."""
    moment = _stamp(stamp)
    reports = index.get((str(w_id), str(l_id))) if moment else None
    if not reports:
        return {}, None
    gap, cards, reported = min(((abs((t - moment).total_seconds()), c, f) for t, c, f in reports),
                               key=lambda r: r[0])
    if gap > PLAYED_MATCH_HOURS * 3600:
        return {}, None
    return cards, reported


def _played_format(index: dict, w_id, l_id, stamp) -> str | None:
    """The format the cards PSO saw played point to, for one saved Limited game."""
    cards, _ = _pso_report(index, w_id, l_id, stamp)
    if not cards:
        return None

    def player(pid):
        names = cards.get(str(pid)) or []
        return deck_format(names, MIN_PLAYED_SET_CARDS) if isinstance(names, list) else None

    return game_format(player(w_id), player(l_id))


def _era_format(fmt: str | None, day: str) -> str | None:
    """A cube gets the main set out that day: "Frogimago's Cube (Gothic)"."""
    if fmt == CUBE:
        return cube_label(day)
    if fmt and "cube" in fmt.casefold() and "(" not in fmt:
        era = cube_era(day)
        return f"{fmt} ({era})" if era else fmt
    return fmt


# What each Limited season played, by when it started (UTC). Seasons before the
# first entry weren't recorded and stay Unknown (Bruce, 2026-12-17). The
# archive files a season's games under the NEXT season's name, so dates decide.
# Seasons started after the last entry take the format saved on limited_events
# (set with !start_limited_season ... format: <format>), else the cards decide.
LIMITED_SEASON_FORMATS = [
    ("2026-08-22T19:35:24", "Frogimago's Cube"),
    ("2026-09-28T01:52:00", "Gothic"),   # includes Nov 13-20, between seasons
    ("2026-11-20T20:38:20", "Frogimago's Cube"),
]
NOT_RECORDED = ""


def _season_formats(elo_db_path=None) -> list[tuple[datetime, str | None]]:
    """(season start, format) oldest first; format None = work it out from cards."""
    seasons = [(datetime(2000, 1, 1), NOT_RECORDED)]
    seasons += [(datetime.fromisoformat(start), fmt) for start, fmt in LIMITED_SEASON_FORMATS]
    last = seasons[-1][0]
    path = elo_db_path or webapp_config.ELO_DB_PATH
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(limited_events)")}
            if {"start_date"} <= cols:
                fmt_col = "format" if "format" in cols else "NULL"
                for start, fmt in conn.execute(f"SELECT start_date, {fmt_col} FROM limited_events"):
                    moment = _stamp(start)
                    if moment and moment > last:
                        seasons.append((moment, _clean_format(fmt)))
        finally:
            conn.close()
    except sqlite3.Error:
        pass
    return sorted(seasons, key=lambda s: s[0])


LIMITED_SEASON_NAMES = ["Frogimago's Cube", "Gothic", "Frogimago's Cube"]


def limited_seasons(elo_db_path=None, match_db_path=None) -> list[dict]:
    """Each Limited season, newest first: key, name, format, start and end (UTC).

    Seasons since Aug 22, 2026 come from LIMITED_SEASON_FORMATS and limited_events
    (an ended season stops at its end date; the gap until the next one is
    "Between seasons"). Older seasons only exist as archived games, grouped by
    the archive's season number (their names were never kept)."""
    starts = [[datetime.fromisoformat(start), name, fmt, None]
              for (start, fmt), name in zip(LIMITED_SEASON_FORMATS, LIMITED_SEASON_NAMES)]
    first = starts[0][0] if starts else None
    path = elo_db_path or webapp_config.ELO_DB_PATH
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(limited_events)")}
            if {"start_date", "event_name"} <= cols:
                fmt_col = "format" if "format" in cols else "NULL"
                end_col = "end_date" if "end_date" in cols else "NULL"
                for begun, name, fmt, ended in conn.execute(
                        f"SELECT start_date, event_name, {fmt_col}, {end_col} FROM limited_events"):
                    moment, finish = _stamp(begun), _stamp(ended)
                    if moment is None:
                        continue
                    known = next((x for x in starts if abs((x[0] - moment).total_seconds()) < 3600), None)
                    if known is not None:
                        known[3] = finish
                    elif first is None or moment > first:
                        clean = " ".join(str(name or "").split()).strip("<>").strip()
                        starts.append([moment, clean or "Limited season", _clean_format(fmt), finish])
        finally:
            conn.close()
    except sqlite3.Error:
        pass
    # Seasons before the first recorded one: archived games, by season number.
    mpath = match_db_path or webapp_config.MATCH_RECORDS_DB_PATH
    try:
        conn = sqlite3.connect(f"file:{mpath}?mode=ro", uri=True)
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(limited_match_records_archive)")}
            if {"event_id", "timestamp"} <= cols:
                spans: dict = {}
                for event_id, stamp in conn.execute(
                        "SELECT event_id, timestamp FROM limited_match_records_archive"):
                    moment = _stamp(stamp)
                    if moment is None or (first is not None and moment >= first):
                        continue
                    lo, hi = spans.get(event_id, (moment, moment))
                    spans[event_id] = (min(lo, moment), max(hi, moment))
                for lo, _ in spans.values():
                    starts.append([lo, "Earlier season", NOT_RECORDED, None])
        finally:
            conn.close()
    except sqlite3.Error:
        pass
    starts.sort(key=lambda x: x[0])
    out = []
    for i, (start, name, fmt, finish) in enumerate(starts):
        nxt = starts[i + 1][0] if i + 1 < len(starts) else None
        end = finish if finish is not None and (nxt is None or finish < nxt) else nxt
        out.append({"key": f"season-{start:%Y-%m-%d}", "name": name, "format": fmt or None,
                    "start": start, "end": end})
        if end is not None and nxt is not None and end < nxt and (nxt - end).total_seconds() > 3600:
            out.append({"key": f"season-{end:%Y-%m-%d}-gap", "name": "Between seasons", "format": None,
                        "start": end, "end": nxt})
    return list(reversed(out))


def _season_label(season: dict) -> str:
    def day(moment):
        return f"{moment:%b} {moment.day}"
    span = f"{day(season['start'])} – {day(season['end'])}" if season["end"] else f"since {day(season['start'])}"
    return f"{season['name']} ({span})"


def _season_format(seasons, stamp) -> str | None:
    """The season's format for a game time: a name, NOT_RECORDED, or None (use the cards)."""
    moment = _stamp(stamp)
    if moment is None:
        return None
    found = None
    for start, fmt in seasons:
        if start <= moment:
            found = fmt
    return found


def _limited_deck(raw_json) -> tuple[str | None, str | None, frozenset, str | None]:
    """(Avatar, colour label, spellbook card names, format) for a Limited deck; None when unknown."""
    if not _has_deck(raw_json):
        return None, None, frozenset(), None
    try:
        raw = json.loads(raw_json)
    except (TypeError, ValueError):
        return None, None, frozenset(), None
    from repositories.archetype_decks import deck_from_json

    deck = deck_from_json(raw, "x", None)
    if deck is None:
        return None, None, frozenset(), None
    avatar = deck.avatar if deck.avatar not in (None, "", "Unknown") else None
    colours = deck.elements if deck.elements not in (None, "", "None") else None
    names = frozenset(c["name"] for c in (raw.get("spellbook") or [])
                      if isinstance(c, dict) and c.get("name"))
    if avatar is None and names:
        # Draft decks leave the Avatar out when the player kept the default one.
        avatar = DEFAULT_LIMITED_AVATAR
    every = names | {c["name"] for c in (raw.get("atlas") or []) if isinstance(c, dict) and c.get("name")}
    return avatar, colours, names, deck_format(every)


def _limited_first(winner_went_first, loser_went_first) -> bool | None:
    """True when the winner went first, None when unknown (admin reports save "n" twice)."""
    w = str(winner_went_first or "").strip().lower()
    lo = str(loser_went_first or "").strip().lower()
    if w in ("y", "n") and lo in ("y", "n") and w != lo:
        return w == "y"
    return None


def _clean_format(value) -> str | None:
    """A Limited format name tidied for grouping ("gothic " -> "Gothic"), blank as None."""
    if value is None:
        return None
    cleaned = " ".join(str(value).split())[:60]
    return cleaned[:1].upper() + cleaned[1:] if cleaned else None


def _limited_game_format(saved, seasons, stamp, day, from_cards) -> str | None:
    """Saved or PSO-reported format, else the season's, else the cards played or decks."""
    if _clean_format(saved):
        return _era_format(_clean_format(saved), day)
    season = _season_format(seasons, stamp)
    if season == NOT_RECORDED:
        return None
    return _era_format(season or from_cards(), day)


def limited_games(period_from: str, period_through: str, db_path=None) -> list[dict]:
    """Every Limited game in the period, live and archived seasons alike.

    Limited reports often save '{}' as the match deck; the deck saved with the
    player's league run is used then (archived runs keep no deck, so those
    games count toward totals only).
    """
    path = db_path or webapp_config.MATCH_RECORDS_DB_PATH
    if not os.path.exists(path):
        return []
    games: list[dict] = []
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        run_decks: dict = {}
        if "limited_arena_runs" in tables:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(limited_arena_runs)")}
            if {"run_id", "json_deck_data"} <= cols:
                run_decks = {rid: js for rid, js in conn.execute(
                    "SELECT run_id, json_deck_data FROM limited_arena_runs") if _has_deck(js)}
        played = _played_cards_index(conn, tables)
        seasons = _season_formats()
        for table in ("limited_match_records", "limited_match_records_archive"):
            if table not in tables:
                continue
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            if not {"timestamp", "json_deck_data_winner", "json_deck_data_loser"} <= cols:
                continue

            def col(name, _cols=cols):
                return name if name in _cols else "NULL"

            # Archiving empties the live table, so the two never hold the same game.
            # Live run ids are only looked up for live games: archived ids can repeat.
            live = table == "limited_match_records"
            rows = conn.execute(
                f"""SELECT json_deck_data_winner, json_deck_data_loser, timestamp, {col('match_time')},
                           {col('winner_went_first')}, {col('loser_went_first')},
                           {col('winner_id')}, {col('loser_id')},
                           {col('winner_run_id')}, {col('loser_run_id')}, {col('format')}
                    FROM {table}
                    WHERE substr(timestamp, 1, 10) BETWEEN ? AND ?""",
                (_shift_day(period_from, -1), _shift_day(period_through, 1)),
            )
            for (w_json, l_json, stamp, mins, w_first, l_first,
                 w_id, l_id, w_run, l_run, fmt) in rows:
                day = _utc_day(stamp)
                if day is None or not period_from <= day <= period_through:
                    continue
                if live and not _has_deck(w_json):
                    w_json = run_decks.get(w_run)
                if live and not _has_deck(l_json):
                    l_json = run_decks.get(l_run)
                w_av, w_col, w_cards, w_fmt = _limited_deck(w_json)
                l_av, l_col, l_cards, l_fmt = _limited_deck(l_json)
                try:
                    mins = int(mins) if mins is not None and 0 < int(mins) < 240 else None
                except (TypeError, ValueError):
                    mins = None
                games.append({
                    "day": day, "at": _stamp(stamp), "minutes": mins,
                    "winnerFirst": _limited_first(w_first, l_first),
                    # Saved format, else the cards played in this game (PSO's report),
                    # else the decks saved for the game or the run.
                    "format": _limited_game_format(
                        fmt or _pso_report(played, w_id, l_id, stamp)[1], seasons, stamp, day, lambda: (
                        _played_format(played, w_id, l_id, stamp) or game_format(w_fmt, l_fmt))),
                    # Shaped like ranked_games so the same helpers work: the
                    # "archetype" here is the colour pair, shown under its own label.
                    "winner": (_deck_type_label(w_col), w_col) if w_col else None,
                    "loser": (_deck_type_label(l_col), l_col) if l_col else None,
                    "winnerAvatar": w_av, "loserAvatar": l_av,
                    "winnerCards": w_cards, "loserCards": l_cards,
                    # Counted as distinct players only; never leaves this module.
                    "winnerId": w_id, "loserId": l_id,
                })
    except sqlite3.Error:
        logger.exception("Limited games read failed")
    finally:
        conn.close()
    return games


def _limited_avatars(games: list[dict], previous_games: list[dict]) -> list[dict]:
    def table(rows):
        counts: dict[str, list[int]] = {}
        for g in rows:
            for side, won in (("winnerAvatar", True), ("loserAvatar", False)):
                if g.get(side):
                    c = counts.setdefault(g[side], [0, 0])
                    c[0] += 1
                    c[1] += 1 if won else 0
        return counts

    now, before = table(games), table(previous_games)
    total = sum(c[0] for c in now.values())
    before_total = sum(c[0] for c in before.values())
    out = []
    for avatar, (n, wins) in now.items():
        if n < LIMITED_MIN_GAMES:
            continue
        share = round(n / total * 100, 1) if total else 0.0
        prev = before.get(avatar)
        out.append({"avatar": avatar, "games": n, "wins": wins, "winRate": _rate(wins, n), "share": share,
                    "shareChange": round(share - prev[0] / before_total * 100, 1) if prev and before_total else None})
    out.sort(key=lambda r: (-r["games"], r["avatar"]))
    return out


def _limited_cards(games: list[dict]) -> dict:
    """Most-run cards and the cards whose decks win most. Counts across decks only."""
    decks = 0
    counts: dict[str, list[int]] = {}
    for g in games:
        for side, won in (("winnerCards", True), ("loserCards", False)):
            names = g.get(side) or frozenset()
            if not names:
                continue
            decks += 1
            for name in names:
                c = counts.setdefault(name, [0, 0])
                c[0] += 1
                c[1] += 1 if won else 0
    rows = [{"name": name, "decks": n, "share": round(n / decks * 100, 1), "winRate": _rate(w, n)}
            for name, (n, w) in counts.items()] if decks else []
    most = sorted(rows, key=lambda r: (-r["decks"], r["name"]))[:LIMITED_CARD_ROWS]
    best = sorted((r for r in rows if r["decks"] >= LIMITED_MIN_CARD_DECKS and r["winRate"] > 50),
                  key=lambda r: (-r["winRate"], -r["decks"], r["name"]))[:LIMITED_CARD_ROWS]
    return {"decks": decks, "mostPlayed": most, "bestWinRate": best, "minDecks": LIMITED_MIN_CARD_DECKS}


def _limited_summary(games: list[dict]) -> dict:
    players = {str(p) for g in games for p in (g.get("winnerId"), g.get("loserId")) if p is not None}
    firsts = [g["winnerFirst"] for g in games if g.get("winnerFirst") is not None]
    minutes = _avg([g.get("minutes") for g in games])
    decks = sum(1 for g in games for s in ("winner", "loser") if g.get(s))
    return {
        "games": len(games),
        "players": len(players),
        "decksRead": decks,
        "avgMinutes": round(minutes) if minutes is not None else None,
        "firstGames": len(firsts),
        "firstWinRate": _rate(sum(firsts), len(firsts)) if firsts else None,
    }


def _by_avatar(games: list[dict]) -> list[dict]:
    """The same games with each side's Avatar as its "archetype", for Avatar tiers."""
    return [{**g, "winner": (g["winnerAvatar"], "") if g.get("winnerAvatar") else None,
             "loser": (g["loserAvatar"], "") if g.get("loserAvatar") else None} for g in games]


def limited_avatar_tiers(games: list[dict], previous_games: list[dict] | None) -> dict:
    """Avatar tiers and Avatar matchups in Limited, like the ranked ones."""
    cur = _by_avatar(games)
    out = archetype_stats(cur, LIMITED_MIN_GAMES)
    if previous_games is not None:
        _with_moves(out["archetypes"], archetype_stats(_by_avatar(previous_games), LIMITED_MIN_GAMES)["archetypes"])
    out["matchups"] = matchup_grid(cur, out["archetypes"], LIMITED_MIN_MATCHUP_GAMES)
    return out


def limited_section(games: list[dict], previous_games: list[dict] | None, period: "Period | None") -> dict:
    """The Limited tab: colour pair and Avatar tiers, map, matchups, cards. Totals only.

    previous_games None = no earlier stretch to compare with (All time): no move
    arrows. period None = no day-by-day element trend (All time spans too long).
    """
    ranked = archetype_stats(games, LIMITED_MIN_GAMES)
    if previous_games is not None:
        _with_moves(ranked["archetypes"], archetype_stats(previous_games, LIMITED_MIN_GAMES)["archetypes"])
    ranked["matchups"] = matchup_grid(games, ranked["archetypes"], LIMITED_MIN_MATCHUP_GAMES)
    ranked["matchups"]["by"] = "colours"
    if period is not None:
        ranked["elementTrend"] = element_trend(games, previous_games or [], period)
    ranked["elementShare"] = element_shares(games)
    for row in ranked["archetypes"] + ranked["matchups"]["archetypes"]:
        row["elements"] = row["avatar"].replace("Mono ", "")  # the colour icons beside each label
    return {
        "available": bool(games),
        "definition": {"minGames": LIMITED_MIN_GAMES, "minMatchupGames": LIMITED_MIN_MATCHUP_GAMES,
                       "minCardDecks": LIMITED_MIN_CARD_DECKS},
        "summary": _limited_summary(games),
        "ranked": ranked,
        "avatars": _limited_avatars(games, previous_games or []),
        "avatarRanked": limited_avatar_tiers(games, previous_games),
        "cards": _limited_cards(games),
    }


def limited_payload(period: "Period", db_path=None) -> dict:
    prev = period.previous()
    games = limited_games(period.start.isoformat(), period.end.isoformat(), db_path)
    previous_games = limited_games(prev.start.isoformat(), prev.end.isoformat(), db_path)
    return limited_section(games, previous_games, period)


def with_limited(report: dict | None, repo: MetaReportRepository | None = None, db_path=None) -> dict | None:
    """Reports built before the Limited tab get it from our own Limited match
    records (never PSO) the first time they're opened, and it's saved with the report."""
    if not report:
        return report
    payload = report.get("payload")
    if not isinstance(payload, dict) or "limited" in payload:
        return report
    try:
        payload["limited"] = limited_payload(Period.from_slug(report["slug"]), db_path)
        (repo or MetaReportRepository()).update_payload(report["slug"], payload)
    except Exception:
        logger.exception("Limited backfill failed for %s", report.get("slug"))
    return report



# All time and per-period Limited stats, any format. Our own records only, so
# they're worked out on request and kept for a while per (range, format).
# Like the ranked data pages, nothing after the latest data release is shown.

LIMITED_CACHE_SECONDS = 30 * 60
ALL_TIME_START = "2000-01-01"
_limited_cache: dict[tuple, tuple[float, dict]] = {}
_limited_cache_lock = threading.Lock()


def limited_released_through(today: date | None = None) -> date:
    """The last day of Limited data shown: the end of the latest released period."""
    return latest_due_period(today or report_today()).end


def limited_stats(range_key: str = "all", fmt: str | None = None, db_path=None,
                  today: date | None = None) -> dict:
    """The Limited tab for All time ("all") or one report period ("2026-12-a"),
    in one format (None = every format). Raises ValueError for an unknown range."""
    released = limited_released_through(today)
    fmt = _clean_format(fmt)
    seasons = limited_seasons(match_db_path=db_path)
    season = next((x for x in seasons if x["key"] == range_key), None)
    if season is not None:
        through = released.isoformat()
        if season["end"] is not None:
            through = min(through, season["end"].date().isoformat())
        games = [g for g in limited_games(season["start"].date().isoformat(), through, db_path)
                 if g.get("at") and season["start"] <= g["at"] and (season["end"] is None or g["at"] < season["end"])]
        previous, period, label = None, None, _season_label(season)
        span_from = min((g["day"] for g in games), default=None)
        span_through = max((g["day"] for g in games), default=None)
    elif range_key == "all":
        games = limited_games(ALL_TIME_START, released.isoformat(), db_path)
        previous, period, label = None, None, "All time"
        span_from = min((g["day"] for g in games), default=None)
        span_through = max((g["day"] for g in games), default=None)
    else:
        period = Period.from_slug(range_key)
        if period.end > released:
            raise ValueError("That period's data isn't out yet")
        prev = period.previous()
        games = limited_games(period.start.isoformat(), period.end.isoformat(), db_path)
        previous = limited_games(prev.start.isoformat(), prev.end.isoformat(), db_path)
        label = period.label()
        span_from, span_through = period.start.isoformat(), period.end.isoformat()
    counts: dict[str, int] = {}
    for g in games:
        key = g.get("format") or "Unknown"
        counts[key] = counts.get(key, 0) + 1
    formats = [{"format": k, "games": n} for k, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    if fmt:
        pick = (lambda g: (g.get("format") or "Unknown") == fmt)
        games = [g for g in games if pick(g)]
        previous = [g for g in previous if pick(g)] if previous is not None else None
    out = limited_section(games, previous, period)
    out.update({"range": range_key, "label": label, "format": fmt, "formats": formats,
                "from": span_from, "through": span_through, "releasedThrough": released.isoformat(),
                "seasons": [{"key": x["key"], "label": _season_label(x)} for x in seasons]})
    return out


def cached_limited_stats(range_key: str = "all", fmt: str | None = None) -> dict:
    key = (range_key, _clean_format(fmt), limited_released_through().isoformat())
    now = time.time()
    with _limited_cache_lock:
        hit = _limited_cache.get(key)
        if hit and now - hit[0] < LIMITED_CACHE_SECONDS:
            return hit[1]
    data = limited_stats(range_key, fmt)
    with _limited_cache_lock:
        if len(_limited_cache) > 200:
            _limited_cache.clear()
        _limited_cache[key] = (now, data)
    return data

# ---------------------------------------------------------------------- #
# PSO ranked card data                                                     #
# ---------------------------------------------------------------------- #

def fetch_pso_cards(period_from: str, period_through: str) -> dict | None:
    """PSO's card rows for the period, or None when PSO can't answer."""
    from services import ranked_analytics

    try:
        result = ranked_analytics.forward(
            "GET", "cards",
            params={"format": "constructed", "from": period_from, "through": period_through},
        )
    except ranked_analytics.AnalyticsUnavailable as exc:
        logger.info("Meta report: PSO card data unavailable: %s", exc)
        return None
    if result.status != 200 or not isinstance(result.body, dict):
        return None
    return result.body


def pso_has_period(period: "Period") -> bool:
    """Whether PSO has released its card data for the whole period."""
    body = fetch_pso_cards(period.start.isoformat(), period.end.isoformat())
    if not body or not body.get("dataAvailable", True):
        return False
    released = body.get("releasedThrough")
    return released is None or released >= period.end.isoformat()


def _card_rows(body: dict | None) -> dict[str, dict]:
    rows = {}
    for card in (body or {}).get("cards") or []:
        key = card.get("cardKey")
        if not key:
            continue
        played = card.get("played") or {}
        unplayed = card.get("inDeckUnplayed") or {}
        opening = card.get("openingHand") or {}
        rows[key] = {
            "name": card.get("cardName") or key,
            "share": card.get("deckShare"),
            "playedGames": played.get("playerGames"),
            "playedWinRate": played.get("winRate"),
            "unplayedGames": unplayed.get("playerGames"),
            "unplayedWinRate": unplayed.get("winRate"),
            "openingGames": opening.get("playerGames"),
            "openingWinRate": opening.get("winRate"),
        }
    return rows


def _body_from_report(history: list[dict], period_from: str) -> dict | None:
    """The previous period's card shares from its saved report, when PSO can't give them again."""
    for report in history:
        if report.get("from") != period_from:
            continue
        index = ((report.get("payload") or {}).get("cards") or {}).get("index") or {}
        if not index:
            return None
        return {"cards": [
            {"cardKey": k, "deckShare": None if v[0] is None else v[0] / 100,
             "played": {"winRate": None if v[1] is None else v[1] / 100}}
            for k, v in index.items()
        ]}
    return None


def _pct(x):
    return None if x is None else round(x * 100, 1)


def _enough(games) -> bool:
    return (games or 0) >= MIN_SLEEPER_GAMES


def spotlights(now: dict[str, dict], skip: set[str]) -> list[dict]:
    """Three angles on the card data that change from report to report.

    A card featured in the last report's spotlights sits out, so each report
    puts new names forward.
    """
    def pick(candidates, key, kind, label, detail):
        options = [k for k in candidates if k not in skip]
        if not options:
            return None
        k = max(options, key=key)
        row = now[k]
        return {"kind": kind, "label": label, "key": k, "name": row["name"], "detail": detail(row)}

    def swing(row):
        return row["playedWinRate"] - row["unplayedWinRate"]

    both = [k for k, r in now.items()
            if r["playedWinRate"] is not None and r["unplayedWinRate"] is not None
            and _enough(r["playedGames"]) and _enough(r["unplayedGames"])]
    changers = [k for k in both if swing(now[k]) > 0]
    traps = [k for k in both if swing(now[k]) < 0 and (now[k]["share"] or 0) >= SLEEPER_MAX_SHARE]
    openers = [k for k, r in now.items()
               if r["openingWinRate"] is not None and r["openingWinRate"] > 0.5 and _enough(r["openingGames"])]

    def pp(row):
        return round(abs(swing(row)) * 100, 1)

    tiles = [
        pick(changers, lambda k: swing(now[k]), "changer", "Game changer",
             lambda r: f"Wins {_pct(r['playedWinRate'])}% when played, {_pct(r['unplayedWinRate'])}% when it stays in hand (+{pp(r)} pts)."),
        pick(traps, lambda k: -swing(now[k]), "trap", "Trap card",
             lambda r: f"In {_pct(r['share'])}% of decks, but wins {_pct(r['playedWinRate'])}% when played vs {_pct(r['unplayedWinRate'])}% when held (-{pp(r)} pts)."),
        pick(openers, lambda k: now[k]["openingWinRate"], "opener", "Opening hand star",
             lambda r: f"Wins {_pct(r['openingWinRate'])}% of games when it's in the opening hand ({r['openingGames']} games)."),
    ]
    return [t for t in tiles if t]


def card_section(body: dict | None, prev_body: dict | None, history: list[dict], period_through: str) -> dict:
    if not body or not body.get("dataAvailable", True):
        return {"available": False}
    released = body.get("releasedThrough")
    if released and released < period_through:
        return {"available": False, "releasedThrough": released}
    now, before = _card_rows(body), _card_rows(prev_body)
    if not any(r["share"] for r in now.values()):
        return {"available": False, "empty": True, "releasedThrough": released}
    # Each earlier report keeps a compact index so trend lines need no extra PSO calls.
    older = [((h.get("payload") or {}).get("cards") or {}).get("index") or {} for h in reversed(history)]

    def trend(key):
        points = [o.get(key, [None, None])[1] for o in older]
        points.append(_pct(now[key]["playedWinRate"]))
        return points[-6:]

    deltas = []
    for key, row in now.items():
        if row["share"] is None or key not in before or before[key]["share"] is None:
            continue
        deltas.append((row["share"] - before[key]["share"], key))
    deltas.sort()

    def mover(delta, key):
        row = now[key]
        return {"name": row["name"], "share": _pct(row["share"]), "change": round(delta * 100, 1),
                "winRate": _pct(row["playedWinRate"]), "trend": trend(key)}

    rising = [mover(d, k) for d, k in reversed(deltas) if d > 0][:MOVERS]
    falling = [mover(d, k) for d, k in deltas if d < 0][:MOVERS]
    mode = "movers"
    if not rising and not falling:
        # No earlier period to compare with: show what's played most and what wins most.
        mode = "top"

        def plain(key):
            row = now[key]
            return {"name": row["name"], "share": _pct(row["share"]), "change": None,
                    "winRate": _pct(row["playedWinRate"]), "games": row["playedGames"], "trend": trend(key)}

        by_share = sorted((k for k, r in now.items() if r["share"]), key=lambda k: -now[k]["share"])
        # Only winning cards, so a 47% card never shows up under "best".
        by_wins = sorted(
            (k for k, r in now.items()
             if r["playedWinRate"] is not None and r["playedWinRate"] > 0.5
             and (r["playedGames"] or 0) >= MIN_SLEEPER_GAMES),
            key=lambda k: -now[k]["playedWinRate"],
        )
        rising = [plain(k) for k in by_share[:MOVERS]]
        falling = [plain(k) for k in by_wins[:MOVERS]]
    sleepers = [
        (row["playedWinRate"], key) for key, row in now.items()
        if row["share"] is not None and row["share"] < SLEEPER_MAX_SHARE
        and (row["playedGames"] or 0) >= MIN_SLEEPER_GAMES and row["playedWinRate"] is not None
        and row["playedWinRate"] > 0.5
    ]
    sleeper = None
    if sleepers:
        _wr, key = max(sleepers)
        row = now[key]
        sleeper = {"name": row["name"], "winRate": _pct(row["playedWinRate"]),
                   "share": _pct(row["share"]), "games": row["playedGames"]}
    index = {k: [_pct(r["share"]), _pct(r["playedWinRate"])] for k, r in now.items()}
    last = ((history[0].get("payload") or {}).get("cards") or {}) if history else {}
    skip = {t.get("key") for t in last.get("spotlights") or []}
    staples = [{"name": now[k]["name"], "share": _pct(now[k]["share"])}
               for k in sorted((k for k, r in now.items() if r["share"]), key=lambda k: -now[k]["share"])[:MOVERS]]
    return {
        "available": True,
        "mode": mode,
        "totalGames": body.get("totalGames"),
        "releasedThrough": released,
        "rising": rising,
        "falling": falling,
        "sleeper": sleeper,
        "staples": staples,
        "spotlights": spotlights(now, skip),
        "minGames": MIN_SLEEPER_GAMES,
        "maxSleeperShare": _pct(SLEEPER_MAX_SHARE),
        "index": index,
    }


# ---------------------------------------------------------------------- #
# Top 8 page events                                                        #
# ---------------------------------------------------------------------- #

def _pair(elements) -> str:
    if isinstance(elements, str):
        return elements
    parts = sorted(e for e in (elements or []) if e)
    return " / ".join(parts) if parts else "None"


def tournament_section(period_from: str, period_through: str, archetypes: list[dict]) -> dict:
    from repositories.events import EventRepository

    repo = EventRepository()
    events = []
    candidates = []
    top8_avatars = []
    for ev in repo.get_all_events():
        day = ev.get("event_date")
        if not day or not (period_from <= day <= period_through):
            continue
        decks = (repo.get_event_decks(ev["folder"]) or {}).get("top8_decks") or []
        winner = decks[0] if decks else {}
        events.append({
            "name": ev.get("name"),
            "folder": ev["folder"],
            "date": day,
            "players": ev.get("player_count"),
            "rating": ev.get("rating"),
            "winner": ev.get("winner_username") or winner.get("player"),
            "winnerAvatar": winner.get("avatar") or ev.get("winner_avatar"),
            "winnerElements": _pair(winner.get("elements")) if winner else None,
        })
        for place, deck in enumerate(decks, start=1):
            if deck.get("avatar"):
                top8_avatars.append(deck["avatar"])
            if deck.get("deck_id"):
                candidates.append((place, day, ev, deck))
    events.sort(key=lambda e: e["date"], reverse=True)

    # Deck to try: a public Top 8 list from the archetype that climbed most.
    rank = {a["avatar"]: (a["move"] if isinstance(a.get("move"), int) else 1, -TIERS.index(a["tier"]))
            for a in archetypes}
    pick = None
    best = None
    for place, day, ev, deck in candidates:
        key = deck.get("avatar")
        score = (rank.get(key, (-99, -99)), -place, day)
        if best is None or score > best:
            best, pick = score, (place, ev, deck, key in rank)
    deck_to_try = None
    if pick:
        place, ev, deck, ranked = pick
        deck_to_try = {
            "deckId": deck["deck_id"],
            "deckName": deck.get("deck_name"),
            "avatar": deck.get("avatar"),
            "elements": _pair(deck.get("elements")),
            "placement": place,
            "player": deck.get("player"),
            "event": ev.get("name"),
            "eventFolder": ev["folder"],
        }
    return {"events": events, "deckToTry": deck_to_try, "top8Avatars": top8_avatars}


# ---------------------------------------------------------------------- #
# Building a report                                                        #
# ---------------------------------------------------------------------- #

def draft_story(payload: dict) -> list[dict]:
    """Three plain-language takeaways an admin can edit before or after publishing."""
    story = []
    archetypes = payload["ranked"]["archetypes"]
    if archetypes:
        top = archetypes[0]
        story.append({
            "headline": f"{top['avatar']} is the deck to beat.",
            "detail": f"{top['winRate']}% win rate on {top['share']}% of decks.",
        })
        quiet = [a for a in archetypes[1:] if a["share"] < 6 and a["games"] >= 20]
        if quiet:
            q = max(quiet, key=lambda a: a["winRate"])
            if q["winRate"] > 50:
                story.append({
                    "headline": f"{q['avatar']} is the best deck few people play.",
                    "detail": f"{q['winRate']}% win rate on only {q['share']}% of decks.",
                })
        climbers = [a for a in archetypes if isinstance(a.get("move"), int) and a["move"] > 0]
        if climbers and len(story) < 2:
            c = max(climbers, key=lambda a: a["move"])
            story.append({
                "headline": f"{c['avatar']} climbs to {c['tier']} tier.",
                "detail": f"Up {c['move']} tier{'s' if c['move'] > 1 else ''} since the last report.",
            })
    cards = payload.get("cards") or {}
    if cards.get("available") and cards.get("rising"):
        r = cards["rising"][0]
        story.append({
            "headline": f"{r['name']} is on the rise.",
            "detail": f"In {r['share']}% of decks, up {r['change']} points since the last report.",
        })
    elif cards.get("available") and cards.get("sleeper"):
        s = cards["sleeper"]
        story.append({
            "headline": f"{s['name']} is the sleeper pick.",
            "detail": f"{s['winRate']}% win rate when played, in only {s['share']}% of decks.",
        })
    events = payload["tournaments"]["events"]
    if events and len(story) < 3 and events[0].get("winnerAvatar"):
        e = events[0]
        story.append({
            "headline": f"{e['winnerAvatar']} won {e['name']}.",
            "detail": f"{e['players']} players." if e.get("players") else "",
        })
    return story[:3]


def build_payload(period: Period, repo: MetaReportRepository | None = None,
                  db_path=None, pso=fetch_pso_cards) -> dict:
    repo = repo or MetaReportRepository()
    f, t = period.start.isoformat(), period.end.isoformat()
    prev = period.previous()
    pf, pt = prev.start.isoformat(), prev.end.isoformat()

    games = ranked_games(f, t, db_path)
    previous_games = ranked_games(pf, pt, db_path)
    ranked = archetype_stats(games)
    previous = archetype_stats(previous_games)
    _with_moves(ranked["archetypes"], previous["archetypes"])
    ranked["matchups"] = matchup_grid(games, ranked["archetypes"])
    ranked["counters"] = counter_picks(games, ranked["archetypes"])
    ranked["deckTypes"] = deck_type_matchups(games, ranked["minArchetypeGames"])
    ranked["elementTrend"] = element_trend(games, previous_games, period)

    history = repo.reports_before(f, limit=4)
    prev_cards = pso(pf, pt)
    if not _card_rows(prev_cards) or not any(r["share"] for r in _card_rows(prev_cards).values()):
        prev_cards = _body_from_report(history, pf)
    cards = card_section(pso(f, t), prev_cards, history, t)
    tournaments = tournament_section(f, t, ranked["archetypes"])
    tournaments["vsLadder"] = tournament_vs_ladder(games, tournaments.pop("top8Avatars", []))
    top = top_ranked_section(games, previous_games, period, db_path)
    even = even_ranked_section(games, previous_games, period)
    limited = limited_payload(period, db_path)
    return {
        "period": {"slug": period.slug, "from": f, "through": t, "label": period.label(),
                   "publishDay": period.publish_day.isoformat(), "publishLabel": period.publish_label()},
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ranked": ranked,
        "cards": cards,
        "tournaments": tournaments,
        "top": top,
        "even": even,
        "limited": limited,
    }


def build(period: Period, repo: MetaReportRepository | None = None, **kwargs) -> dict:
    repo = repo or MetaReportRepository()
    payload = build_payload(period, repo, **kwargs)
    return repo.save_build(period.slug, payload["period"]["from"], payload["period"]["through"],
                           payload, draft_story(payload))


def with_deck_types(report: dict | None, repo: MetaReportRepository | None = None, db_path=None) -> dict | None:
    """Reports built before deck type matchups get them from the saved ranked games
    (our own match records, never PSO) the first time they're opened."""
    if not report:
        return report
    ranked = (report.get("payload") or {}).get("ranked")
    if ranked is None or "deckTypes" in ranked:
        return report
    try:
        games = ranked_games(report["from"], report["through"], db_path)
        minimum = ranked.get("minArchetypeGames") or archetype_stats(games)["minArchetypeGames"]
        ranked["deckTypes"] = deck_type_matchups(games, minimum)
        (repo or MetaReportRepository()).update_payload(report["slug"], report["payload"])
    except Exception:
        logger.exception("Deck type matchups backfill failed for %s", report.get("slug"))
    return report


def public_report(report: dict | None) -> dict | None:
    """What the page and API show: no internal delivery fields, no card index."""
    if not report:
        return None
    payload = json.loads(json.dumps(report.get("payload") or {}))
    (payload.get("cards") or {}).pop("index", None)
    notes = (report.get("notes") or {}).get("counters") or {}
    for pick in (payload.get("ranked") or {}).get("counters") or []:
        if notes.get(pick["target"]):
            pick["why"] = notes[pick["target"]]
            pick["whyBy"] = "team"
    return {"slug": report["slug"], "from": report["from"], "through": report["through"],
            "publishedAt": report["publishedAt"], "story": report["story"], **payload}


# ---------------------------------------------------------------------- #
# Announcing: Discord, home page banner, email                             #
# ---------------------------------------------------------------------- #

def site_url() -> str:
    from services.store_notifications import PUBLIC_SITE_URL

    return (os.environ.get("META_REPORT_SITE_URL") or PUBLIC_SITE_URL or "https://sorcererssummit.com").rstrip("/")


def report_url(slug: str) -> str:
    return f"{site_url()}/meta-report/{slug}"


def _announcement(report: dict) -> dict:
    payload = report.get("payload") or {}
    archetypes = (payload.get("ranked") or {}).get("archetypes") or []
    return {
        "title": f"Meta Report: {payload.get('period', {}).get('label', report['slug'])}",
        "url": report_url(report["slug"]),
        "story": report.get("story") or [],
        "topTier": [a["avatar"] for a in archetypes if a.get("tier") == "S"][:4],
        "rankedGames": (payload.get("ranked") or {}).get("rankedGames"),
        "events": len((payload.get("tournaments") or {}).get("events") or []),
    }


def post_to_discord(report: dict) -> bool:
    from routes.api.matchmaking import relay_to_bot

    result, status = relay_to_bot("POST", "/meta-report-notify", _announcement(report),
                                  {"status": "unavailable"}, timeout=10)
    if status >= 300:
        logger.warning("Meta report Discord post failed (%s): %s", status, result)
        return False
    return True


def send_dms(report: dict, discord_ids: list[str]) -> bool:
    """Hand the subscriber list to the bot, which DMs them in the background."""
    from routes.api.matchmaking import relay_to_bot

    result, status = relay_to_bot("POST", "/meta-report-dm", {**_announcement(report), "user_ids": discord_ids},
                                  {"status": "unavailable"}, timeout=10)
    if status >= 300:
        logger.warning("Meta report DMs failed (%s): %s", status, result)
        return False
    return True


def deck_to_beat(report: dict | None) -> str | None:
    """The Avatar the report calls the deck to beat (top of the tier list)."""
    archetypes = (((report or {}).get("payload") or {}).get("ranked") or {}).get("archetypes") or []
    return archetypes[0].get("avatar") if archetypes else None


def banner_image(report: dict | None) -> str | None:
    """Avatar art for the home page slide, or None to keep the plain background."""
    avatar = deck_to_beat(report)
    if not avatar:
        return None
    from services.spotlight import _find_avatar_image

    return _find_avatar_image(avatar)


def fill_banner_art(banners: list[dict], repo: MetaReportRepository | None = None) -> list[dict]:
    """Give Meta Report home slides made without art (older reports) their deck-to-beat image."""
    for banner in banners:
        link = banner.get("link") or ""
        if banner.get("images") or not link.startswith("/meta-report/"):
            continue
        try:
            repo = repo or MetaReportRepository()
            image = banner_image(repo.get(link.rsplit("/", 1)[-1]))
        except Exception:
            logger.exception("Meta report banner art lookup failed")
            continue
        if image:
            banner["images"] = [image]
    return banners


def create_banner(report: dict) -> None:
    from repositories.analytics import AnalyticsRepository

    analytics = AnalyticsRepository()
    analytics._ensure_promo_table()
    conn = sqlite3.connect(str(webapp_config.ANALYTICS_DB_PATH))
    try:
        conn.execute("UPDATE promo_banners SET active = 0 WHERE created_by = ?", (BANNER_CREATOR,))
        conn.commit()
    finally:
        conn.close()
    label = ((report.get("payload") or {}).get("period") or {}).get("label") or report["slug"]
    story = report.get("story") or []
    expires = (datetime.now(timezone.utc) + timedelta(days=BANNER_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    analytics.create_banner(
        title=f"New Meta Report: {label}",
        link=f"/meta-report/{report['slug']}",
        expires_at=expires,
        subtitle=story[0]["headline"] if story else "What the Summit is playing and winning with.",
        badge_text="META",
        color="gold",
        created_by=BANNER_CREATOR,
        images=json.dumps([image]) if (image := banner_image(report)) else None,
    )


def smtp_settings() -> dict:
    from services import store_notifications as s

    return {"host": s.SMTP_HOST, "port": s.SMTP_PORT, "user": s.SMTP_USER,
            "password": s.SMTP_PASSWORD, "from": s.SMTP_FROM}


def email_configured() -> bool:
    cfg = smtp_settings()
    return bool(cfg["host"] and cfg["from"])


def send_email(to_addr: str, subject: str, text: str, html: str | None = None,
               unsubscribe_url: str | None = None) -> None:
    cfg = smtp_settings()
    msg = EmailMessage()
    msg["From"] = cfg["from"]
    msg["To"] = to_addr
    msg["Subject"] = subject
    if unsubscribe_url:
        msg["List-Unsubscribe"] = f"<{unsubscribe_url}>"
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    with smtplib.SMTP(cfg["host"], cfg["port"], timeout=15) as smtp:
        smtp.starttls()
        if cfg["user"]:
            smtp.login(cfg["user"], cfg["password"])
        smtp.send_message(msg)


def unsubscribe_url(token: str) -> str:
    return f"{site_url()}/meta-report/email?unsubscribe={token}"


def confirm_url(token: str) -> str:
    return f"{site_url()}/meta-report/email?confirm={token}"


def send_confirmation(subscriber: dict) -> bool:
    if not email_configured():
        return False
    link = confirm_url(subscriber["token"])
    text = (
        "Confirm that you want the Sorcerers Summit Meta Report by email:\n\n"
        f"{link}\n\n"
        "If you didn't ask for this, ignore this email and you won't hear from us."
    )
    html = (
        "<p>Confirm that you want the Sorcerers Summit Meta Report by email.</p>"
        f'<p><a href="{escape(link)}">Yes, send me the Meta Report</a></p>'
        "<p>If you didn't ask for this, ignore this email and you won't hear from us.</p>"
    )
    try:
        send_email(subscriber["email"], "Confirm your Meta Report emails", text, html)
        return True
    except Exception as exc:
        logger.warning("Meta report confirmation email failed: %s", exc)
        return False


def report_email(report: dict, token: str) -> tuple[str, str, str]:
    payload = report.get("payload") or {}
    label = (payload.get("period") or {}).get("label") or report["slug"]
    url = report_url(report["slug"])
    unsub = unsubscribe_url(token)
    story = report.get("story") or []
    subject = f"Summit Meta Report: {label}"
    lines = [f"Summit Meta Report: {label}", ""]
    for i, s in enumerate(story, start=1):
        lines.append(f"{i}. {s.get('headline', '')} {s.get('detail', '')}".rstrip())
    lines += ["", f"Read the full report: {url}", "", f"Unsubscribe: {unsub}"]
    items = "".join(
        f"<li><strong>{escape(s.get('headline', ''))}</strong> {escape(s.get('detail', ''))}</li>"
        for s in story
    )
    html = (
        '<div style="font-family:Arial,sans-serif;max-width:560px;color:#111">'
        f'<h2 style="margin:0 0 4px">Summit Meta Report</h2><p style="margin:0 0 16px;color:#555">{escape(label)}</p>'
        f"<ol>{items}</ol>"
        f'<p><a href="{escape(url)}" style="background:#ffd700;color:#0d1117;padding:10px 16px;'
        'border-radius:6px;text-decoration:none;font-weight:bold">Read the full report</a></p>'
        f'<p style="font-size:12px;color:#777">You get this because you signed up on sorcererssummit.com. '
        f'<a href="{escape(unsub)}">Unsubscribe</a></p></div>'
    )
    return subject, "\n".join(lines), html


def send_pending_emails(repo: MetaReportRepository | None = None, limit: int = 40, pause: float = 1.0) -> int:
    repo = repo or MetaReportRepository()
    if not email_configured():
        return 0
    sent = 0
    reports: dict[str, dict] = {}
    for row in repo.pending_emails(limit=limit):
        report = reports.get(row["slug"]) or repo.get(row["slug"])
        reports[row["slug"]] = report
        subject, text, html = report_email(report, row["token"])
        try:
            send_email(row["email"], subject, text, html, unsubscribe_url(row["token"]))
            repo.mark_email(row["id"], True)
            sent += 1
        except Exception as exc:
            repo.mark_email(row["id"], False, str(exc))
            logger.warning("Meta report email failed: %s", exc)
        if pause:
            time.sleep(pause)
    return sent


def deliver(report: dict, repo: MetaReportRepository | None = None) -> dict:
    """Send whatever announcement steps a published report still needs. Safe to repeat."""
    repo = repo or MetaReportRepository()
    done = {}
    if not report.get("bannerCreatedAt"):
        try:
            create_banner(report)
            repo.mark_delivery(report["slug"], "banner_created_at")
            done["banner"] = True
        except Exception:
            logger.exception("Meta report banner failed")
    if not report.get("emailsQueuedAt"):
        queued = repo.queue_report_emails(report["id"])
        repo.mark_delivery(report["slug"], "emails_queued_at")
        done["emailsQueued"] = queued
    if not report.get("discordPostedAt"):
        if post_to_discord(report):
            repo.mark_delivery(report["slug"], "discord_posted_at")
            done["discord"] = True
    if not report.get("dmsSentAt"):
        ids = repo.dm_subscriber_ids()
        if not ids or send_dms(report, ids):
            repo.mark_delivery(report["slug"], "dms_sent_at")
            done["dms"] = len(ids)
    return done


def publish(slug: str, published_by: str, announce: bool = True,
            repo: MetaReportRepository | None = None) -> dict | None:
    repo = repo or MetaReportRepository()
    report = repo.publish(slug, published_by, announce)
    if report and announce:
        deliver(report, repo)
        report = repo.get(slug)
    return report


# ---------------------------------------------------------------------- #
# Background schedule                                                      #
# ---------------------------------------------------------------------- #

def auto_publish_due(today: date | None = None, repo: MetaReportRepository | None = None,
                     pso_ready=pso_has_period) -> dict | None:
    """Build and publish every due period that hasn't been made yet, oldest first.

    Usually that is one period, but a batch release can make two due on the same
    day (Nov 1, 2026 releases both halves of October). Returns the newest report
    published, or None.
    """
    if os.environ.get("META_REPORT_AUTOPUBLISH", "1") != "1":
        return None
    repo = repo or MetaReportRepository()
    today = today or report_today()
    due, period = [], latest_due_period(today)
    while (today - period.publish_day).days <= AUTO_PUBLISH_GRACE_DAYS:
        if not repo.get(period.slug):
            due.append(period)
        period = period.previous()
    published = None
    for period in reversed(due):
        if (today - period.publish_day).days < PSO_WAIT_DAYS and not pso_ready(period):
            break  # give PSO a few days to release the period's card data
        build(period, repo)
        published = publish(period.slug, "auto", announce=True, repo=repo)
    return published


def tick(repo: MetaReportRepository | None = None) -> None:
    repo = repo or MetaReportRepository()
    try:
        from services import card_snapshots

        card_snapshots.refresh_due()
    except Exception:
        logger.exception("Card snapshot refresh failed")
    try:
        auto_publish_due(repo=repo)
    except Exception:
        logger.exception("Meta report auto-publish failed")
    for report in repo.undelivered():
        try:
            deliver(report, repo)
        except Exception:
            logger.exception("Meta report delivery failed for %s", report["slug"])
    try:
        send_pending_emails(repo)
    except Exception:
        logger.exception("Meta report emails failed")


TICK_SECONDS = 15 * 60
_scheduler_pid = None
_scheduler_lock = threading.Lock()


def _loop() -> None:
    lock_path = webapp_config.META_REPORTS_DB_PATH.with_suffix(".lock")
    time.sleep(30)  # let the worker finish starting
    while True:
        try:
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            with open(lock_path, "w") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    pass  # another worker is on it
                else:
                    tick()
        except Exception:
            logger.exception("Meta report scheduler iteration failed")
        time.sleep(TICK_SECONDS)


def start_scheduler() -> None:
    """Start the background thread once per process (gunicorn forks workers)."""
    global _scheduler_pid
    pid = os.getpid()
    if _scheduler_pid == pid:
        return
    with _scheduler_lock:
        if _scheduler_pid == pid:
            return
        threading.Thread(target=_loop, name="meta-report", daemon=True).start()
        _scheduler_pid = pid
