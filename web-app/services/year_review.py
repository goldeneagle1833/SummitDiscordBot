"""A player's Year in Review: their games, Avatars, rivals, cards and honours for one year.

Built from the site's own saved tables only (match tables, Play Sorcery Online
played-card callbacks we already store, kudos, badges, honours); nothing here
calls Play Sorcery Online. One review reads only that player's games (the
winner/loser indexes), and the result is saved in its own small database
(year_review.db) so a visit reads one row:

- a past year is built once and kept;
- the current year is rebuilt at most every REFRESH_SECONDS, on the first
  visit after that (one build at a time per player).

Privacy: the review is only ever served to its owner. It holds no deck lists
or deck links, and no other player's deck; card counts are the player's own
(the same numbers as their private Card Stats tab).
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone

import webapp_config
from services.public_match_history import deck_info
from services.summit_player_numbers import bot_player_id
from utils.match_tables import live_matches
from services import deck_store

logger = logging.getLogger(__name__)

VERSION = 4  # bump when the review's shape changes; older saved rows are rebuilt
REFRESH_SECONDS = 6 * 3600
FIRST_YEAR = 2024
ARCHIVE_TABLE = "match_records_archive"

# Thresholds so a "best" pick means something
BEST_AVATAR_MIN_GAMES = 10
RIVAL_MIN_GAMES = 3
PROVISIONAL_GAMES = 8
# Pet card: played in at least this many (and this share) of the player's
# games, and at least PET_MIN_RATIO times as often as everyone else plays it
PET_MIN_GAMES = 5
PET_MIN_SHARE = 0.10
PET_MIN_RATIO = 2.0

TYPE_LABELS = {
    "ranked": "Ranked",
    "unranked": "Competitive Unranked",
    "dragonlord": "Dragonlord Only",
    "testing": "Casual",
    "casual": "Casual",
    "limited": "Limited",
    "points": "Points",
    "rumble": "Rumble",
    "precon": "Precon",
}

_build_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()
_community_cache: dict[int, tuple[float, list[int]]] = {}


# ── When it's open ───────────────────────────────────────────────────


def review_year(now: datetime | None = None) -> int | None:
    """The year players can look back on right now, or None outside the window.

    Open in December (that year, so far) and January (the year just ended),
    closed the rest of the year (Bruce 2026-12-10). Admins can still open it.
    """
    now = now or datetime.now(timezone.utc)
    if now.month == 12:
        return now.year
    if now.month == 1:
        return now.year - 1
    return None


# ── Storage ──────────────────────────────────────────────────────────


def _store_path():
    return webapp_config.YEAR_REVIEW_DB_PATH


def _store():
    conn = sqlite3.connect(str(_store_path()), timeout=10)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS year_reviews (
               player_id TEXT NOT NULL,
               year INTEGER NOT NULL,
               version INTEGER NOT NULL,
               built_at REAL NOT NULL,
               data TEXT NOT NULL,
               PRIMARY KEY (player_id, year)
           )"""
    )
    return conn


def is_dismissed(player_id, year: int) -> bool:
    """Whether the player closed the "Your Year in Review is ready" notice for this year."""
    conn = _store()
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS year_review_dismissed ("
            " player_id TEXT NOT NULL, year INTEGER NOT NULL, dismissed_at REAL NOT NULL,"
            " PRIMARY KEY (player_id, year))"
        )
        row = conn.execute(
            "SELECT 1 FROM year_review_dismissed WHERE player_id = ? AND year = ?",
            (bot_player_id(player_id), year),
        ).fetchone()
    finally:
        conn.close()
    return row is not None


def dismiss(player_id, year: int) -> None:
    is_dismissed(player_id, year)  # makes sure the table exists
    conn = _store()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO year_review_dismissed (player_id, year, dismissed_at) VALUES (?, ?, ?)",
            (bot_player_id(player_id), year, time.time()),
        )
        conn.commit()
    finally:
        conn.close()


def _load_saved(player_id: str, year: int):
    conn = _store()
    try:
        row = conn.execute(
            "SELECT version, built_at, data FROM year_reviews WHERE player_id = ? AND year = ?",
            (player_id, year),
        ).fetchone()
    finally:
        conn.close()
    if not row or row[0] != VERSION:
        return None
    try:
        return row[1], json.loads(row[2])
    except ValueError:
        return None


def _save(player_id: str, year: int, data: dict) -> None:
    conn = _store()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO year_reviews (player_id, year, version, built_at, data)"
            " VALUES (?, ?, ?, ?, ?)",
            (player_id, year, VERSION, time.time(), json.dumps(data)),
        )
        conn.commit()
    finally:
        conn.close()


def _fresh(built_at: float, year: int, now: datetime) -> bool:
    # A year is settled on Jan 2 of the next year: late New Year's Eve games
    # are in by then. A copy built after that is kept for good.
    settled = datetime(year + 1, 1, 2, tzinfo=timezone.utc)
    if built_at >= settled.timestamp():
        return True
    if now >= settled:
        return False  # built before the year settled: rebuild once
    # Until then (all of January 1st too) a copy is good for REFRESH_SECONDS.
    # Treating the just-ended year as settled on Jan 1 rebuilt every review on
    # every visit, all day (77 s a build under New Year's load).
    return time.time() - built_at < REFRESH_SECONDS


def get_year_review(player_id, year: int | None = None, now: datetime | None = None) -> dict:
    """The saved review for this player and year, building it first if missing or stale."""
    now = now or datetime.now(timezone.utc)
    year = int(year or now.year)
    pid = bot_player_id(player_id)
    saved = _load_saved(pid, year)
    if saved and _fresh(saved[0], year, now):
        return saved[1]

    with _locks_guard:
        lock = _build_locks.setdefault(pid, threading.Lock())
    with lock:
        saved = _load_saved(pid, year)  # another request may have just built it
        if saved and _fresh(saved[0], year, now):
            return saved[1]
        data = build_year_review(pid, year, now=now)
        try:
            _save(pid, year, data)
        except sqlite3.Error as e:
            logger.warning("Could not save year review for %s/%s: %s", pid, year, e)
        return data


def clear_saved(player_id=None) -> None:
    """Forget saved reviews (all, or one player's) so the next visit rebuilds."""
    conn = _store()
    try:
        if player_id is None:
            conn.execute("DELETE FROM year_reviews")
        else:
            conn.execute("DELETE FROM year_reviews WHERE player_id = ?", (bot_player_id(player_id),))
        conn.commit()
    finally:
        conn.close()


# ── Reading the player's games ───────────────────────────────────────


def _columns(conn, table) -> set:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _tables(conn, match_db) -> list[str]:
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    tables = []
    live = live_matches(match_db)
    for t in dict.fromkeys([live, "match_records", ARCHIVE_TABLE]):
        if t in names:
            tables.append(t)
    return tables


def _side_select(table: str, cols: set, me: str) -> str | None:
    """SELECT one side of a match table, turned around so 'my_*' is this player's side."""
    if me == "winner":
        mine = {"id": "winner_id", "name": "winner_display_name", "deck": "json_deck_data_winner",
                "avatar": "winner_avatar", "after": "winner_avatar_elo_after",
                "games": "winner_avatar_games", "first": "winner_went_first"}
        opp = {"id": "losser_id", "name": "losser_display_name", "deck": "json_deck_data_loser",
               "avatar": "loser_avatar"}
    else:
        mine = {"id": "losser_id", "name": "losser_display_name", "deck": "json_deck_data_loser",
                "avatar": "loser_avatar", "after": "loser_avatar_elo_after",
                "games": "loser_avatar_games", "first": "loser_went_first"}
        opp = {"id": "winner_id", "name": "winner_display_name", "deck": "json_deck_data_winner",
               "avatar": "winner_avatar"}
    if not {mine["id"], opp["id"], "timestamp"} <= cols:
        return None

    def col(name):
        return name if name in cols else "NULL"

    # The opponent's deck: only its avatar name leaves SQL, never the list
    if opp["avatar"] in cols and opp["deck"] in cols:
        opp_avatar = (
            f"COALESCE({opp['avatar']}, CASE WHEN json_valid({opp['deck']})"
            f" THEN json_extract({opp['deck']}, '$.avatar[0].name') END)"
        )
    elif opp["deck"] in cols:
        opp_avatar = (
            f"CASE WHEN json_valid({opp['deck']}) THEN json_extract({opp['deck']}, '$.avatar[0].name') END"
        )
    else:
        opp_avatar = col(opp["avatar"])
    won = "1" if me == "winner" else "0"
    return (
        f"SELECT {won} AS won, timestamp AS ts, {col('match_type')} AS match_type,"
        f" {col('match_time')} AS match_time, {col('voice')} AS voice, {col('event_id')} AS event_id,"
        f" {col(mine['name'])} AS my_name, {col(mine['deck'])} AS my_deck,"
        f" {col(mine['avatar'])} AS my_avatar, {col(mine['after'])} AS my_rating_after,"
        f" {col(mine['games'])} AS my_avatar_games, {col(mine['first'])} AS went_first,"
        f" CAST({opp['id']} AS TEXT) AS opp_id, {col(opp['name'])} AS opp_name, {opp_avatar} AS opp_avatar"
        f" FROM {table} WHERE {mine['id']} = ? AND timestamp >= ? AND timestamp < ?"
    )


def load_games(player_id: str, year: int, match_db=None) -> list[dict]:
    """This player's games in the year (every match table), oldest first."""
    match_db = match_db or webapp_config.MATCH_RECORDS_DB_PATH
    start, end = f"{year}-01-01", f"{year + 1}-01-01"
    rows: list[dict] = []
    conn = sqlite3.connect(f"file:{match_db}?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        for table in _tables(conn, match_db):
            cols = _columns(conn, table)
            for me in ("winner", "loser"):
                sql = _side_select(table, cols, me)
                if not sql:
                    continue
                try:
                    for r in conn.execute(sql, (player_id, start, end)):
                        rows.append(dict(r))
                except sqlite3.OperationalError as e:
                    logger.warning("Year review: could not read %s: %s", table, e)
    finally:
        conn.close()

    # A game moved between tables is the same game: keep it once
    seen = set()
    games = []
    for r in sorted(rows, key=lambda r: str(r["ts"] or "")):
        key = (str(r["ts"]), r["won"], r["opp_id"])
        if key in seen:
            continue
        seen.add(key)
        games.append(r)
    return games


def available_years(player_id, match_db=None, now: datetime | None = None) -> list[int]:
    """Years (newest first) this player has games in, always including the current year."""
    now = now or datetime.now(timezone.utc)
    match_db = match_db or webapp_config.MATCH_RECORDS_DB_PATH
    pid = bot_player_id(player_id)
    years = {now.year}
    try:
        conn = sqlite3.connect(f"file:{match_db}?mode=ro", uri=True, timeout=10)
        try:
            for table in _tables(conn, match_db):
                cols = _columns(conn, table)
                for side in ("winner_id", "losser_id"):
                    if side not in cols or "timestamp" not in cols:
                        continue
                    for (y,) in conn.execute(
                        f"SELECT DISTINCT substr(timestamp, 1, 4) FROM {table} WHERE {side} = ?", (pid,)
                    ):
                        if y and str(y).isdigit() and FIRST_YEAR <= int(y) <= now.year:
                            years.add(int(y))
        finally:
            conn.close()
    except sqlite3.Error as e:
        logger.warning("Year review: could not list years for %s: %s", pid, e)
    return sorted(years, reverse=True)


# ── Building the review ──────────────────────────────────────────────


def _rate(wins, games):
    return round(wins / games * 100, 1) if games else None


def _record(games: list[dict]) -> dict:
    wins = sum(1 for g in games if g["won"])
    return {"games": len(games), "wins": wins, "losses": len(games) - wins, "win_rate": _rate(wins, len(games))}


def _went_first(value):
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in ("y", "yes", "true", "1", "first"):
        return True
    if text in ("n", "no", "false", "0", "second"):
        return False
    return None


def _type_key(match_type) -> str:
    t = str(match_type or "ranked").lower()
    return "casual" if t == "testing" else t


def _seasons(elo_db=None) -> list[dict]:
    elo_db = elo_db or webapp_config.ELO_DB_PATH
    try:
        conn = sqlite3.connect(f"file:{elo_db}?mode=ro", uri=True, timeout=10)
        try:
            rows = conn.execute(
                "SELECT event_id, event_name, start_date, end_date FROM events ORDER BY start_date"
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return []
    return [{"id": r[0], "name": r[1], "start": str(r[2] or ""), "end": str(r[3] or "")} for r in rows]


def _season_of(game: dict, seasons: list[dict]) -> dict | None:
    if game.get("event_id") is not None:
        for s in seasons:
            if str(s["id"]) == str(game["event_id"]):
                return s
    ts = str(game["ts"] or "")
    found = None
    for s in seasons:
        if s["start"] and ts >= s["start"] and (not s["end"] or ts <= s["end"] + "~"):
            found = s
    return found


def _streaks(games: list[dict]) -> dict:
    best_win = best_loss = cur_w = cur_l = 0
    best_start = best_end = None
    run_start = None
    for g in games:
        if g["won"]:
            if cur_w == 0:
                run_start = g["ts"]
            cur_w += 1
            cur_l = 0
            if cur_w > best_win:
                best_win, best_start, best_end = cur_w, run_start, g["ts"]
        else:
            cur_l += 1
            cur_w = 0
            best_loss = max(best_loss, cur_l)
    return {"best_win": best_win, "best_win_start": best_start, "best_win_end": best_end,
            "worst_loss": best_loss}


def _avatars(games: list[dict], parsed: dict) -> list[dict]:
    by_avatar = defaultdict(list)
    for g in games:
        name = g.get("my_avatar") or parsed.get(g.get("my_deck"), (None, []))[0]
        if name:
            by_avatar[name].append(g)
    out = [{"name": name, **_record(gs)} for name, gs in by_avatar.items()]
    out.sort(key=lambda a: (-a["games"], -(a["win_rate"] or 0), a["name"]))
    return out


def _elements(games: list[dict], parsed: dict) -> list[dict]:
    by_element = defaultdict(list)
    for g in games:
        for element in parsed.get(g.get("my_deck"), (None, []))[1]:
            by_element[element].append(g)
    out = [{"name": e, **_record(gs)} for e, gs in by_element.items()]
    out.sort(key=lambda e: -e["games"])
    return out


def _opponents(games: list[dict]) -> dict:
    """How many different players they faced (no opponent is named: Bruce 2026-12-10)."""
    return {"unique": len({g["opp_id"] for g in games if g["opp_id"]})}


def _opponent_avatars(games: list[dict]) -> dict:
    by_avatar = defaultdict(list)
    for g in games:
        if g.get("opp_avatar"):
            by_avatar[g["opp_avatar"]].append(g)
    regulars = {a: gs for a, gs in by_avatar.items() if len(gs) >= RIVAL_MIN_GAMES}
    most_seen = max(by_avatar, key=lambda a: len(by_avatar[a]), default=None)
    toughest = min(regulars, key=lambda a: (_record(regulars[a])["win_rate"], -len(regulars[a])), default=None)
    return {
        "most_seen": {"name": most_seen, **_record(by_avatar[most_seen])} if most_seen else None,
        "toughest": {"name": toughest, **_record(regulars[toughest])}
        if toughest and _record(regulars[toughest])["win_rate"] < 50 else None,
    }


def _calendar(games: list[dict]) -> dict:
    months = [{"month": m, "games": 0, "wins": 0} for m in range(1, 13)]
    days = Counter()
    weekdays = Counter()
    for g in games:
        ts = str(g["ts"] or "")
        try:
            d = datetime.fromisoformat(ts.replace("Z", "").replace("T", " ")[:19])
        except ValueError:
            continue
        months[d.month - 1]["games"] += 1
        months[d.month - 1]["wins"] += 1 if g["won"] else 0
        days[d.date().isoformat()] += 1
        weekdays[d.strftime("%A")] += 1
    busiest_day = max(days.items(), key=lambda kv: (kv[1], kv[0]), default=None)
    busiest_month = max(months, key=lambda m: m["games"]) if games else None
    return {
        "months": months,
        "days_played": len(days),
        "busiest_day": {"date": busiest_day[0], "games": busiest_day[1]} if busiest_day else None,
        "busiest_month": busiest_month if busiest_month and busiest_month["games"] else None,
        "favorite_weekday": weekdays.most_common(1)[0][0] if weekdays else None,
    }


def _peak_rating(games: list[dict], seasons: list[dict]) -> dict | None:
    """Highest season Avatar rating after a ranked game, leaving out provisional games."""
    best = None
    for g in games:
        value = g.get("my_rating_after")
        if value is None or _type_key(g.get("match_type")) != "ranked":
            continue
        played = g.get("my_avatar_games")
        if played is not None and played < PROVISIONAL_GAMES:
            continue
        if best is None or value > best["rating"]:
            season = _season_of(g, seasons)
            best = {
                "rating": int(round(value)),
                "avatar": g.get("my_avatar"),
                "date": str(g["ts"])[:10],
                "season": season["name"] if season else None,
            }
    return best


def _season_records(games: list[dict], seasons: list[dict]) -> list[dict]:
    by_season = defaultdict(list)
    for g in games:
        if _type_key(g.get("match_type")) != "ranked":
            continue
        s = _season_of(g, seasons)
        if s:
            by_season[s["id"]].append(g)
    order = {s["id"]: i for i, s in enumerate(seasons)}
    names = {s["id"]: s["name"] for s in seasons}
    return [
        {"id": sid, "name": names[sid], **_record(gs)}
        for sid, gs in sorted(by_season.items(), key=lambda kv: order.get(kv[0], 0))
    ]


def _season_finishes(player_id: str, year: int, seasons: list[dict], elo_db=None) -> list[dict]:
    """Final season ranks for seasons that ended in this year."""
    elo_db = elo_db or webapp_config.ELO_DB_PATH
    ended = {s["id"]: s for s in seasons if s["end"][:4] == str(year)}
    if not ended:
        return []
    try:
        conn = sqlite3.connect(f"file:{elo_db}?mode=ro", uri=True, timeout=10)
        try:
            marks = ",".join("?" * len(ended))
            rows = conn.execute(
                f"SELECT event_id, final_rank, final_event_elo FROM event_standings_archive"
                f" WHERE user_id = ? AND event_id IN ({marks})",
                (player_id, *ended.keys()),
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return []
    out = [
        {"season": ended[r[0]]["name"], "rank": r[1], "rating": r[2]}
        for r in rows if r[1]
    ]
    out.sort(key=lambda f: f["rank"])
    return out


def _honours(player_id: str, year: int) -> dict:
    """Season Avatar honours, event Avatar badges and Top 8 finishes earned this year."""
    y = str(year)
    out = {"season_honours": [], "avatar_badges": [], "top8_finishes": []}
    try:
        from services.avatar_honours import get_honours_by_player

        out["season_honours"] = [
            {"title": h["title"], "avatar": h["avatar"], "place": h["place"]}
            for h in get_honours_by_player().get(player_id, [])
            if str(h.get("season_ended") or "")[:4] == y
        ]
    except Exception as e:
        logger.warning("Year review: honours unavailable: %s", e)
    try:
        from services.event_avatar_badges import get_badges_by_player

        out["avatar_badges"] = [
            {"title": b["title"], "avatar": b["avatar"], "event": b["event"], "date": b["event_date"]}
            for b in get_badges_by_player().get(player_id, [])
            if str(b.get("event_date") or "")[:4] == y
        ]
    except Exception as e:
        logger.warning("Year review: avatar badges unavailable: %s", e)
    try:
        from services.paper_finishes import get_player_finishes

        out["top8_finishes"] = [
            {"title": f["title"], "label": f["label"], "event": f["event"], "date": f["event_date"],
             "place": f["place"]}
            for f in get_player_finishes(player_id)
            if str(f.get("event_date") or "")[:4] == y
        ]
    except Exception as e:
        logger.warning("Year review: Top 8 finishes unavailable: %s", e)
    return out


def _kudos(player_id: str, year: int, match_db=None) -> dict:
    match_db = match_db or webapp_config.MATCH_RECORDS_DB_PATH
    start, end = f"{year}-01-01", f"{year + 1}-01-01"
    try:
        conn = sqlite3.connect(f"file:{match_db}?mode=ro", uri=True, timeout=10)
        try:
            if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='player_kudos'"
            ).fetchone():
                return {"received": 0, "given": 0}
            received = conn.execute(
                "SELECT COUNT(*) FROM player_kudos WHERE receiver_id = ? AND hidden = 0"
                " AND created_at >= ? AND created_at < ?",
                (player_id, start, end),
            ).fetchone()[0]
            given = conn.execute(
                "SELECT COUNT(*) FROM player_kudos WHERE giver_id = ? AND created_at >= ? AND created_at < ?",
                (player_id, start, end),
            ).fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error:
        return {"received": 0, "given": 0}
    return {"received": received, "given": given}


def community_card_rates(year: int, match_db=None) -> dict:
    """How often everyone played each card this year: {"games": player-games, "cards": {name: player-games}}.

    One player's side of one decided Play Sorcery Online game counts once
    (the same saved played-card data as Card Stats). Built at most every
    REFRESH_SECONDS and saved in year_review.db so every worker shares it.
    """
    key = f"__community_cards__{year}"
    saved = _load_saved(key, year)
    now = datetime.now(timezone.utc)
    if saved and _fresh(saved[0], year, now):
        return saved[1]

    match_db = match_db or webapp_config.MATCH_RECORDS_DB_PATH
    start, end = f"{year}-01-01", f"{year + 1}-01-01"
    games = 0
    counts: Counter = Counter()
    try:
        conn = sqlite3.connect(f"file:{match_db}?mode=ro", uri=True, timeout=10)
        try:
            if conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sorcery_online_match_callbacks'"
            ).fetchone():
                for (raw,) in conn.execute(
                    "SELECT played_cards FROM sorcery_online_match_callbacks"
                    " WHERE outcome = 'decided' AND played_cards IS NOT NULL"
                    " AND created_at >= ? AND created_at < ?",
                    (start, end),
                ):
                    try:
                        played = deck_store.loads(raw)
                    except (TypeError, ValueError):
                        continue
                    if not isinstance(played, dict):
                        continue
                    for cards in played.values():
                        if not isinstance(cards, list) or not cards:
                            continue
                        games += 1
                        counts.update({c for c in cards if isinstance(c, str) and c})
        finally:
            conn.close()
    except sqlite3.Error as e:
        logger.warning("Year review: community card rates unavailable: %s", e)
        return {"games": 0, "cards": {}}
    data = {"version": VERSION, "games": games, "cards": dict(counts)}
    try:
        _save(key, year, data)
    except sqlite3.Error as e:
        logger.warning("Year review: could not save community card rates: %s", e)
    return data


def pet_card(player_cards: list[dict], player_games: int, community: dict) -> dict | None:
    """The card this player plays far more often than everyone else does.

    Only cards in at least PET_MIN_GAMES of their games and PET_MIN_SHARE of
    them count, so one odd game can't win it. Everyone else's rate leaves the
    player's own games out. Ties go to the card they played more.
    """
    total = community.get("games") or 0
    rates = community.get("cards") or {}
    if not player_games or not total:
        return None
    min_games = max(PET_MIN_GAMES, int(player_games * PET_MIN_SHARE + 0.999))
    best = None
    for c in player_cards:
        if c["games"] < min_games:
            continue
        others_games = total - player_games
        others_played = (rates.get(c["name"]) or 0) - c["games"]
        if others_games <= 0:
            continue
        others_rate = max(others_played, 0) / others_games
        mine = c["games"] / player_games
        # A card almost nobody else plays still needs a finite score
        ratio = mine / max(others_rate, 0.5 / others_games)
        if best is None or (ratio, c["games"]) > (best[0], best[1]["games"]):
            best = (ratio, c, mine, others_rate)
    if not best or best[0] < PET_MIN_RATIO:
        return None
    ratio, c, mine, others_rate = best
    return {
        "name": c["name"],
        "games": c["games"],
        "win_rate": c["win_rate"],
        "my_rate": round(mine * 100, 1),
        "others_rate": round(others_rate * 100, 1),
        "times_more": round(ratio, 1) if others_rate else None,
    }


def _cards(player_id: str, year: int, match_db=None) -> dict | None:
    """The player's own most played cards and pet card (private: same data as their Card Stats tab)."""
    from services.player_card_stats import load_player_games, summarize

    match_db = match_db or webapp_config.MATCH_RECORDS_DB_PATH
    try:
        summary = summarize(load_player_games(match_db, player_id, f"{year}-01-01", f"{year + 1}-01-01"))
    except Exception as e:
        logger.warning("Year review: card stats unavailable: %s", e)
        return None
    if not summary["games"]:
        return None
    return {
        "games": summary["games"],
        "unique_cards": summary["unique_cards"],
        "top": [
            {"name": c["name"], "games": c["games"], "win_rate": c["win_rate"]}
            for c in summary["cards"][:5]
        ],
        "pet": pet_card(summary["cards"], summary["games"], community_card_rates(year, match_db)),
    }


def _community_counts(year: int, match_db=None) -> list[int]:
    """Games per player this year, all players (cached for REFRESH_SECONDS)."""
    cached = _community_cache.get(year)
    if cached and time.time() - cached[0] < REFRESH_SECONDS:
        return cached[1]
    match_db = match_db or webapp_config.MATCH_RECORDS_DB_PATH
    start, end = f"{year}-01-01", f"{year + 1}-01-01"
    counts = Counter()
    try:
        conn = sqlite3.connect(f"file:{match_db}?mode=ro", uri=True, timeout=10)
        try:
            for table in _tables(conn, match_db):
                cols = _columns(conn, table)
                for side in ("winner_id", "losser_id"):
                    if side not in cols or "timestamp" not in cols:
                        continue
                    for pid, n in conn.execute(
                        f"SELECT CAST({side} AS TEXT), COUNT(*) FROM {table}"
                        f" WHERE timestamp >= ? AND timestamp < ? GROUP BY {side}",
                        (start, end),
                    ):
                        if pid:
                            counts[pid] += n
        finally:
            conn.close()
    except sqlite3.Error as e:
        logger.warning("Year review: community counts unavailable: %s", e)
        return []
    values = sorted(counts.values())
    _community_cache[year] = (time.time(), values)
    return values


def _more_than(games: int, counts: list[int]) -> int | None:
    """Percent of this year's players who played fewer games."""
    if not counts or not games:
        return None
    fewer = sum(1 for c in counts if c < games)
    return int(fewer / len(counts) * 100)


LIMITED_TABLES = ("limited_match_records", "limited_match_records_archive")


def _limited(player_id: str, year: int, match_db=None, elo_db=None) -> dict | None:
    """The player's Limited format year, kept apart from Constructed.

    None when they played no Limited games that year (the page then leaves
    the section out). Own deck: only the Avatar and elements are read.
    """
    match_db = match_db or webapp_config.MATCH_RECORDS_DB_PATH
    elo_db = elo_db or webapp_config.ELO_DB_PATH
    start, end = f"{year}-01-01", f"{year + 1}-01-01"
    rows, runs = [], {}
    try:
        conn = sqlite3.connect(f"file:{match_db}?mode=ro", uri=True, timeout=10)
        try:
            names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            for table in LIMITED_TABLES:
                if table not in names:
                    continue
                cols = _columns(conn, table)
                if not {"winner_id", "loser_id", "timestamp"} <= cols:
                    continue

                def c(name, cols=cols):
                    return name if name in cols else "NULL"
                for me, opp in (("winner", "loser"), ("loser", "winner")):
                    sql = (
                        f"SELECT {1 if me == 'winner' else 0} AS won, timestamp AS ts,"
                        f" {c('json_deck_data_' + me)} AS my_deck, {c(me + '_run_id')} AS run_id,"
                        f" {c('winner_went_first')} AS wf, {c('loser_went_first')} AS lf,"
                        f" CAST({opp}_id AS TEXT) AS opp_id, {c('match_time')} AS match_time"
                        f" FROM {table} WHERE CAST({me}_id AS TEXT) = ? AND timestamp >= ? AND timestamp < ?"
                    )
                    rows.extend(dict(zip(("won", "ts", "my_deck", "run_id", "wf", "lf", "opp_id", "match_time"), r))
                                for r in conn.execute(sql, (str(player_id), start, end)))
            if rows and "limited_arena_runs" in names:
                for run_id, wins, losses, deck, status in conn.execute(
                    "SELECT run_id, wins, losses, json_deck_data, status FROM limited_arena_runs"
                    " WHERE CAST(user_id AS TEXT) = ? AND created_at >= ? AND created_at < ?",
                    (str(player_id), start, end),
                ):
                    runs[run_id] = {"wins": wins or 0, "losses": losses or 0, "deck": deck, "status": status}
        finally:
            conn.close()
    except sqlite3.Error as e:
        logger.warning("Year review: Limited games unavailable: %s", e)
        return None

    seen, games = set(), []
    for r in sorted(rows, key=lambda r: str(r["ts"] or "")):
        key = (str(r["ts"]), r["won"], r["opp_id"])
        if key not in seen:
            seen.add(key)
            games.append(r)
    if not games:
        return None

    parsed = {}
    for g in games:
        deck = g.get("my_deck")
        if not deck or deck in ("{}", "null"):
            deck = (runs.get(g.get("run_id")) or {}).get("deck")
        if deck not in parsed:
            parsed[deck] = deck_info(deck)
        g["my_deck"] = deck
        g["my_avatar"] = parsed[deck][0]

    first, second = [], []
    for g in games:
        w, lo = str(g.get("wf") or "").lower(), str(g.get("lf") or "").lower()
        if w in ("y", "n") and lo in ("y", "n") and w != lo:
            on_play = (w == "y") if g["won"] else (lo == "y")
            (first if on_play else second).append(g)

    best_run = None
    played_runs = [r for r in runs.values() if r["wins"] or r["losses"]]
    if played_runs:
        top = max(played_runs, key=lambda r: (r["wins"], -r["losses"]))
        best_run = {"wins": top["wins"], "losses": top["losses"],
                    "avatar": deck_info(top["deck"])[0] if top.get("deck") else None}

    finishes = []
    try:
        conn = sqlite3.connect(f"file:{elo_db}?mode=ro", uri=True, timeout=10)
        try:
            names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if "limited_event_standings_archive" in names:
                ends = {}
                if "limited_events" in names:
                    ends = {eid: (end_date or "") for eid, end_date in conn.execute(
                        "SELECT event_id, end_date FROM limited_events")}
                for eid, ename, rank, elo, archived in conn.execute(
                    "SELECT event_id, event_name, final_rank, final_elo, archived_at"
                    " FROM limited_event_standings_archive WHERE CAST(user_id AS TEXT) = ?",
                    (str(player_id),),
                ):
                    when = ends.get(eid) or archived or ""
                    if rank and str(when)[:4] == str(year):
                        finishes.append({"event": ename, "rank": rank, "rating": elo})
        finally:
            conn.close()
    except sqlite3.Error:
        pass
    finishes.sort(key=lambda f: f["rank"])

    avatars = _avatars(games, parsed)
    return {
        **_record(games),
        "runs": len(played_runs),
        "best_run": best_run,
        "avatars": avatars[:3],
        "elements": _elements(games, parsed)[:3],
        "streak": _streaks(games)["best_win"],
        "going_first": _record(first) if first else None,
        "going_second": _record(second) if second else None,
        "opponents": len({g["opp_id"] for g in games if g["opp_id"]}),
        "finishes": finishes,
    }


def build_year_review(player_id, year: int, now: datetime | None = None, match_db=None, elo_db=None) -> dict:
    pid = bot_player_id(player_id)
    now = now or datetime.now(timezone.utc)
    games = load_games(pid, year, match_db)
    seasons = _seasons(elo_db)

    parsed = {}
    for g in games:
        deck = g.get("my_deck")
        if deck not in parsed:
            parsed[deck] = deck_info(deck)
        # Only the avatar and elements are kept from the player's own deck
    for g in games:
        g["my_avatar"] = g.get("my_avatar") or parsed.get(g.get("my_deck"), (None, []))[0]

    ranked = [g for g in games if _type_key(g.get("match_type")) == "ranked"]
    by_type = defaultdict(list)
    for g in games:
        by_type[_type_key(g.get("match_type"))].append(g)

    first = [g for g in games if _went_first(g.get("went_first")) is True]
    second = [g for g in games if _went_first(g.get("went_first")) is False]
    # match_time is minutes; same sanity window as Fun Stats (4-180)
    minutes = sum(
        int(g["match_time"]) for g in games
        if isinstance(g.get("match_time"), (int, float)) and 4 <= g["match_time"] <= 180
    )

    avatars = _avatars(games, parsed)
    best_avatar = None
    eligible = [a for a in avatars if a["games"] >= BEST_AVATAR_MIN_GAMES]
    if eligible:
        best_avatar = max(eligible, key=lambda a: (a["win_rate"], a["games"]))

    name = next((g["my_name"] for g in reversed(games) if g.get("my_name")), None)

    return {
        "version": VERSION,
        "year": year,
        "complete": year < now.year,
        "built_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "player": {"id": pid, "name": name},
        "totals": {
            **_record(games),
            "minutes_played": minutes or None,
            "voice_games": sum(1 for g in games if g.get("voice")),
            "by_type": [
                {"type": t, "label": TYPE_LABELS.get(t, t.title()), **_record(gs)}
                for t, gs in sorted(by_type.items(), key=lambda kv: -len(kv[1]))
            ],
        },
        "ranked": _record(ranked),
        "going_first": _record(first) if first else None,
        "going_second": _record(second) if second else None,
        "streaks": _streaks(games),
        "avatars": avatars[:6],
        "avatar_count": len(avatars),
        "best_avatar": best_avatar,
        "elements": _elements(games, parsed),
        "opponents": _opponents(games),
        "opponent_avatars": _opponent_avatars(games),
        "calendar": _calendar(games),
        "peak_rating": _peak_rating(ranked, seasons),
        "seasons": _season_records(ranked, seasons),
        "season_finishes": _season_finishes(pid, year, seasons, elo_db),
        "honours": _honours(pid, year),
        "kudos": _kudos(pid, year, match_db),
        "cards": _cards(pid, year, match_db),
        "more_games_than_pct": _more_than(len(games), _community_counts(year, match_db)),
        "limited": _limited(pid, year, match_db, elo_db),
    }
