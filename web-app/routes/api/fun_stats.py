"""Fun Stats API routes."""

from utils.match_tables import DATA_MATCH_FILTER, live_matches
import json
import logging
import sqlite3
from datetime import datetime, timedelta

from flask import Blueprint, jsonify, request, session

from webapp_config import MATCH_RECORDS_DB_PATH, ELO_DB_PATH, SEASON_FILTERS
from utils.auth import is_admin
from utils.deck_sql import avatar_only
from services import provisional
from services.activity_hours import utc_hour_counts
from services.shared_stats_cache import SharedStatsCache, StatsBuilding

logger = logging.getLogger(__name__)

fun_stats_bp = Blueprint("fun_stats", __name__)

# Reading every game of a season (and its decks' avatars) takes seconds and
# held a whole web worker each visit, so the rows, the public tiles and the
# source list are saved for a few minutes and shared by all workers. New games
# show up within CACHE_TTL; stale copies keep being served while one refresh
# runs in the background.
CACHE_TTL = 5 * 60
_rows_cache = SharedStatsCache("fun-stats-rows", version=1, ttl=CACHE_TTL, max_keys=8)
_stats_cache = SharedStatsCache("fun-stats-public", version=1, ttl=CACHE_TTL, max_keys=16)
_sources_cache = SharedStatsCache("fun-stats-sources", version=1, ttl=30 * 60, max_keys=1)


# ── Filter endpoint ──────────────────────────────────────���──────────


@fun_stats_bp.route("/fun-stats/filters")
def get_fun_stats_filters():
    """Return available events and sources for fun stats filtering."""
    events = []
    sources = []

    try:
        conn = sqlite3.connect(str(ELO_DB_PATH))
        cur = conn.cursor()
        cur.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='events'"
        )
        if cur.fetchone():
            cur.execute("""
                SELECT event_id, event_name, start_date, end_date, is_active
                FROM events ORDER BY start_date DESC
            """)
            user_admin = is_admin()
            for row in cur.fetchall():
                active = bool(row[4])
                if active and not user_admin:
                    continue
                events.append({
                    "event_id": row[0],
                    "event_name": row[1],
                    "start_date": row[2],
                    "end_date": row[3],
                    "is_active": active,
                })
        conn.close()
    except sqlite3.OperationalError as e:
        logger.warning(f"Could not query events: {e}")

    try:
        sources = _sources_cache.get("sources", _read_sources) or []
    except StatsBuilding:
        sources = []

    for sf in SEASON_FILTERS:
        events.append({
            "event_id": sf["id"],
            "event_name": sf["name"],
            "start_date": sf["start_date"],
            "end_date": sf["end_date"],
            "is_active": False,
        })

    return jsonify({"events": events, "sources": sources})


def _read_sources():
    """Every match source in the live table (a full scan, so it is cached)."""
    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        try:
            cur = conn.cursor()
            cur.execute(
                f"SELECT DISTINCT source FROM {live_matches()} WHERE source IS NOT NULL ORDER BY source"
            )
            return [row[0] for row in cur.fetchall()]
        finally:
            conn.close()
    except sqlite3.OperationalError as e:
        logger.warning(f"Could not query sources: {e}")
        return None


# ── Filter helpers ──────────────────────────────────────────────────


def _get_event_date_range(event_id):
    """Resolve an event filter value to (start_date, end_date) or (None, None)."""
    if isinstance(event_id, str) and event_id.startswith("season_"):
        for sf in SEASON_FILTERS:
            if sf["id"] == event_id:
                return sf["start_date"], sf["end_date"]
        return None, None

    try:
        conn = sqlite3.connect(str(ELO_DB_PATH))
        cur = conn.cursor()
        cur.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='events'"
        )
        if not cur.fetchone():
            conn.close()
            return None, None

        if event_id == "current":
            cur.execute("SELECT start_date, end_date FROM events WHERE is_active = 1 LIMIT 1")
            if cur.fetchone() is None:
                # Between seasons "current" is the season that just ended.
                cur.execute("SELECT start_date, end_date FROM events ORDER BY event_id DESC LIMIT 1")
            else:
                cur.execute("SELECT start_date, end_date FROM events WHERE is_active = 1 LIMIT 1")
        else:
            cur.execute(
                "SELECT start_date, end_date FROM events WHERE event_id = ?",
                (int(event_id),),
            )
        row = cur.fetchone()
        conn.close()
        if row:
            return row[0], row[1]
    except (sqlite3.OperationalError, ValueError) as e:
        logger.warning(f"Could not get event date range: {e}")
    return None, None


def _collect_match_rows(event_filter, source_filter):
    """Fetch match rows based on filter, returning all columns needed by stat functions.

    Returns list of dicts with keys: winner_id, winner_display_name, losser_id,
    losser_display_name, timestamp, match_time, json_deck_data_winner,
    json_deck_data_loser, winner_elo_change, loser_elo_change,
    winner_lifetime_elo_change, loser_lifetime_elo_change,
    winner_went_first, loser_went_first.
    """
    columns = (
        "winner_id, winner_display_name, losser_id, losser_display_name, "
        "timestamp, match_time, json_deck_data_winner, json_deck_data_loser, "
        "winner_elo_change, loser_elo_change, "
        "winner_lifetime_elo_change, loser_lifetime_elo_change, "
        "winner_went_first, loser_went_first, match_type"
    )
    col_keys = [
        "winner_id", "winner_display_name", "losser_id", "losser_display_name",
        "timestamp", "match_time", "json_deck_data_winner", "json_deck_data_loser",
        "winner_elo_change", "loser_elo_change",
        "winner_lifetime_elo_change", "loser_lifetime_elo_change",
        "winner_went_first", "loser_went_first", "match_type",
        # Glicko-2 game counts, to leave out changes made while provisional
        *provisional.GAMES_COLUMNS,
    ]

    rows = []
    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur = conn.cursor()

        # Detect available tables
        cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = {r[0] for r in cur.fetchall()}
        has_archive = "match_records_archive" in tables

        # Build WHERE clauses
        where_parts = []
        params = []

        # Source filter
        if source_filter:
            where_parts.append("source = ?")
            params.append(source_filter)

        # Match type filter: Ranked + Competitive Unranked (exclude casual "testing")
        where_parts.append(DATA_MATCH_FILTER)

        if not event_filter or event_filter == "all":
            # No filter — all data from both tables
            _query_table(cur, live_matches(), columns, where_parts, params, rows, col_keys)
            if has_archive:
                _query_table(cur, "match_records_archive", columns, where_parts, params, rows, col_keys)

        elif event_filter == "current" or str(event_filter).startswith("season_"):
            # Date-range filter (current event or season_* string IDs)
            start_date, end_date = _get_event_date_range(event_filter)
            date_where = list(where_parts)
            date_params = list(params)
            if start_date:
                date_where.append("timestamp >= ?")
                date_params.append(start_date)
            if end_date:
                date_where.append("timestamp <= ?")
                date_params.append(end_date)
            _query_table(cur, live_matches(), columns, date_where, date_params, rows, col_keys)
            if has_archive:
                _query_table(cur, "match_records_archive", columns, date_where, date_params, rows, col_keys)

        else:
            # Numeric event_id — use event_id on archive (like avatar page),
            # and date range on match_records (for active events)
            start_date, end_date = _get_event_date_range(event_filter)
            if start_date:
                date_where = list(where_parts) + ["timestamp >= ?"]
                date_params = list(params) + [start_date]
                if end_date:
                    date_where.append("timestamp <= ?")
                    date_params.append(end_date)
                _query_table(cur, live_matches(), columns, date_where, date_params, rows, col_keys)

            if has_archive:
                try:
                    eid = int(event_filter)
                    archive_where = list(where_parts) + ["event_id = ?"]
                    archive_params = list(params) + [eid]
                    _query_table(cur, "match_records_archive", columns, archive_where, archive_params, rows, col_keys)
                except ValueError:
                    pass

        conn.close()
    except Exception as e:
        logger.error(f"Error collecting match rows: {e}")

    # Changes made while a side was provisional (Glicko-2) count for nothing
    for row in rows:
        provisional.mask_match(row)
    return rows


def _query_table(cur, table, columns, where_parts, params, rows, col_keys):
    """Execute a SELECT on a table with optional WHERE clauses, appending dicts to rows.

    Handles tables missing some columns (e.g. archive) by substituting NULL
    in SELECT and dropping WHERE clauses that reference missing columns.
    """
    try:
        # Detect which columns actually exist in this table
        cur.execute(f"PRAGMA table_info({table})")
        available = {r[1] for r in cur.fetchall()}

        # Build SELECT list — NULL for missing columns
        # Fun stats only read each deck's avatar, so SQLite trims the decks
        # (full rows cost ~1.3 GB in Python on the whole archive).
        safe_cols = [
            (avatar_only(col) if col.startswith("json_deck_data") else col) if col in available else "NULL"
            for col in col_keys
        ]
        col_str = ", ".join(safe_cols)

        # Filter WHERE clauses that reference missing columns.
        # Check ALL identifiers in each clause, not just col_keys.
        sql_keywords = {
            "IS", "NOT", "NULL", "OR", "AND", "LIKE", "IN", "BETWEEN",
            "SELECT", "FROM", "WHERE", "ORDER", "BY", "ASC", "DESC",
            "CASE", "WHEN", "THEN", "ELSE", "END", "AS", "ON",
        }
        safe_where = []
        safe_params = []
        param_idx = 0
        for part in where_parts:
            has_param = "?" in part
            # Extract word-like identifiers from the clause
            identifiers = set(part.replace("(", " ").replace(")", " ").replace("=", " ").split())
            identifiers = {w for w in identifiers if w.isidentifier() and w.upper() not in sql_keywords}
            # Drop clause if any identifier is a missing column
            uses_missing = any(ident not in available and ident != "NULL" for ident in identifiers)
            if not uses_missing:
                safe_where.append(part)
                if has_param:
                    safe_params.append(params[param_idx])
            if has_param:
                param_idx += 1

        where_clause = " AND ".join(safe_where) if safe_where else "1=1"
        cur.execute(f"SELECT {col_str} FROM {table} WHERE {where_clause}", safe_params)
        for row in cur:
            rows.append(dict(zip(col_keys, row)))
    except sqlite3.OperationalError as e:
        logger.warning(f"Could not query {table}: {e}")


# ── Stat compute functions ──────────────────────────────────────────


def _compute_win_streaks(rows):
    """Compute top 10 win streaks from chronologically sorted match rows.

    Ranked games only: a Competitive Unranked game neither adds to nor breaks
    a streak, the same way it never touches a player's ranked record.
    """
    ranked = [r for r in rows if r.get("match_type") != "unranked"]
    sorted_rows = sorted(ranked, key=lambda r: r["timestamp"] or "")
    names = {}
    streaks = {}

    for r in sorted_rows:
        wid, lid = r["winner_id"], r["losser_id"]
        names[wid] = r["winner_display_name"] or str(wid)
        names[lid] = r["losser_display_name"] or str(lid)

        # Winner
        if wid not in streaks:
            streaks[wid] = {"current": 0, "best": 0, "type": ""}
        s = streaks[wid]
        if s["type"] == "W":
            s["current"] += 1
        else:
            s["current"] = 1
            s["type"] = "W"
        s["best"] = max(s["best"], s["current"])

        # Loser
        if lid not in streaks:
            streaks[lid] = {"current": 0, "best": 0, "type": ""}
        s = streaks[lid]
        if s["type"] == "L":
            s["current"] += 1
        else:
            s["current"] = 1
            s["type"] = "L"

    best = []
    active = []
    for pid, s in streaks.items():
        name = names.get(pid, str(pid))
        current = s["current"] if s["type"] == "W" else 0
        if s["best"] >= 3:
            best.append({
                "_pid": pid,
                "name": name,
                "best_streak": s["best"],
                "current_streak": current,
            })
        if current >= 2:
            active.append({
                "_pid": pid,
                "name": name,
                "current_streak": current,
            })

    best.sort(key=lambda x: x["best_streak"], reverse=True)
    active.sort(key=lambda x: x["current_streak"], reverse=True)
    return {"best": best, "active": active}


def _extract_avatar(deck_str):
    """Extract avatar name from JSON deck data string."""
    if not deck_str or deck_str in ("", "{}"):
        return None
    try:
        deck = json.loads(deck_str)  # the avatar is on the stub too
        avatar = deck.get("avatar", [{}])
        name = avatar[0].get("name", "Unknown") if avatar else "Unknown"
        return name if name and name != "Unknown" else None
    except (json.JSONDecodeError, KeyError, IndexError, TypeError):
        return None


def _compute_most_diverse(rows):
    """Compute top 10 players by number of unique avatars played."""
    players = {}

    for r in rows:
        for role, deck_key, name_key in [
            (r["winner_id"], "json_deck_data_winner", "winner_display_name"),
            (r["losser_id"], "json_deck_data_loser", "losser_display_name"),
        ]:
            avatar = _extract_avatar(r[deck_key])
            if avatar:
                if role not in players:
                    players[role] = {"name": r[name_key] or str(role), "avatars": set()}
                players[role]["avatars"].add(avatar)

    result = [
        {
            "_pid": pid,
            "name": p["name"],
            "unique_avatars": len(p["avatars"]),
            "avatars": sorted(p["avatars"]),
        }
        for pid, p in players.items()
        if len(p["avatars"]) > 1
    ]
    result.sort(key=lambda x: x["unique_avatars"], reverse=True)
    return result


def _compute_most_active(rows):
    """Compute top 10 most active players by total games."""
    players = {}

    for r in rows:
        wid, lid = r["winner_id"], r["losser_id"]
        if wid not in players:
            players[wid] = {"name": r["winner_display_name"] or str(wid), "wins": 0, "losses": 0}
        players[wid]["wins"] += 1

        if lid not in players:
            players[lid] = {"name": r["losser_display_name"] or str(lid), "wins": 0, "losses": 0}
        players[lid]["losses"] += 1

    result = [
        {
            "_pid": pid,
            "name": p["name"],
            "wins": p["wins"],
            "losses": p["losses"],
            "games": p["wins"] + p["losses"],
        }
        for pid, p in players.items()
    ]
    result.sort(key=lambda x: x["games"], reverse=True)
    return result


def _compute_biggest_upsets(rows):
    """Compute top 5 biggest upsets by winner ELO change."""
    candidates = []
    for r in rows:
        elo = r["winner_elo_change"]
        if elo and elo > 0:
            candidates.append({
                "_pid": r["winner_id"],
                "winner_name": r["winner_display_name"] or "Unknown",
                "elo_change": elo,
                "timestamp": r["timestamp"] or "",
            })
    candidates.sort(key=lambda x: x["elo_change"], reverse=True)
    return candidates


def _compute_nemesis_pairs(rows):
    """Compute rivalry categories: top, closest, most lopsided, and random spotlight."""
    pairs = {}
    names = {}

    for r in rows:
        wid, lid = r["winner_id"], r["losser_id"]
        names[wid] = r["winner_display_name"] or str(wid)
        names[lid] = r["losser_display_name"] or str(lid)

        key = (min(wid, lid), max(wid, lid))
        if key not in pairs:
            pairs[key] = {"encounters": 0, "wins": {key[0]: 0, key[1]: 0}}
        pairs[key]["encounters"] += 1
        pairs[key]["wins"][wid] += 1

    def _make_entry(p1, p2, data):
        return {
            "player1_name": names.get(p1, str(p1)),
            "player2_name": names.get(p2, str(p2)),
            "encounters": data["encounters"],
            "p1_wins": data["wins"][p1],
            "p2_wins": data["wins"][p2],
        }

    qualified = [
        ((p1, p2), data) for (p1, p2), data in pairs.items()
        if data["encounters"] >= 3
    ]

    # Top rivalries — most encounters
    top = sorted(qualified, key=lambda x: x[1]["encounters"], reverse=True)
    top_entries = [_make_entry(*k, d) for k, d in top[:10]]

    # Closest rivalries — nearest to 50/50 split, tiebreak by more games
    def closeness(item):
        k, d = item
        w1 = d["wins"][k[0]]
        w2 = d["wins"][k[1]]
        return (abs(w1 - w2), -d["encounters"])
    closest = sorted(qualified, key=closeness)
    closest_entries = [_make_entry(*k, d) for k, d in closest[:10]]

    # Most lopsided — biggest win% gap (one player dominating)
    def lopsidedness(item):
        k, d = item
        w1 = d["wins"][k[0]]
        w2 = d["wins"][k[1]]
        return (-abs(w1 - w2), -d["encounters"])
    lopsided = sorted(qualified, key=lopsidedness)
    lopsided_entries = [_make_entry(*k, d) for k, d in lopsided[:10]]

    # Random rivalry spotlight — deterministic per day so it doesn't change on refresh
    import random as _random
    from datetime import date as _date
    random_entry = None
    if qualified:
        day_rng = _random.Random(_date.today().isoformat())
        pick = day_rng.choice(qualified)
        random_entry = _make_entry(*pick[0], pick[1])

    return {
        "top": top_entries,
        "closest": closest_entries,
        "lopsided": lopsided_entries,
        "random": random_entry,
    }


def _compute_match_duration(rows):
    """Compute match duration stats (average, min, max)."""
    times = [r["match_time"] for r in rows if r["match_time"] and 4 <= r["match_time"] <= 180]
    if not times:
        return None
    return {
        "average_minutes": round(sum(times) / len(times), 1),
        "fastest_minutes": min(times),
        "longest_minutes": max(times),
        "total_with_data": len(times),
    }


def _compute_match_time_by_day(rows):
    """Average match time for each calendar day, plus a 7-day average.

    Uses the same saved match_time minutes (4-180 kept) as the Match
    Duration tile. The 7-day line weights each day by its game count."""
    per_day = {}
    for r in rows:
        t, ts = r.get("match_time"), r.get("timestamp")
        if not ts or not t or not (4 <= t <= 180):
            continue
        d = per_day.setdefault(ts[:10], [0, 0])
        d[0] += t
        d[1] += 1
    if not per_day:
        return []

    days = sorted(per_day)
    out = []
    for i, day in enumerate(days):
        total, games = per_day[day]
        try:
            start = (datetime.fromisoformat(day) - timedelta(days=6)).date().isoformat()
        except ValueError:
            start = day
        w_total = w_games = 0
        for prev in days[max(0, i - 6): i + 1]:
            if prev >= start:
                w_total += per_day[prev][0]
                w_games += per_day[prev][1]
        out.append({
            "date": day,
            "average_minutes": round(total / games, 1),
            "games": games,
            "rolling_average_minutes": round(w_total / w_games, 1),
        })
    return out


def _compute_activity_hours(rows):
    """Games per UTC hour, for the Peak Activity Hours heatmap.

    The page turns each hour into the visitor's own time zone. Built from
    the Fun Stats rows, so it follows the Event and Source filters."""
    slots = {}
    for r in rows:
        ts = r.get("timestamp")
        if not ts or len(ts) < 13:
            continue
        slot = ts[:13].replace("T", " ")
        slots[slot] = slots.get(slot, 0) + 1
    hours = utc_hour_counts(slots.items())
    return {"hours": hours, "total": sum(c for _, c in hours)}


def _compute_most_improved(rows):
    """Compute top 5 most improved players in the last 7 days."""
    cutoff = (datetime.utcnow() - timedelta(days=7)).isoformat()
    players = {}

    for r in rows:
        ts = r["timestamp"]
        if not ts or ts < cutoff:
            continue

        wid, lid = r["winner_id"], r["losser_id"]
        w_change = r["winner_lifetime_elo_change"]
        l_change = r["loser_lifetime_elo_change"]

        if w_change is not None:
            if wid not in players:
                players[wid] = {"name": r["winner_display_name"] or str(wid), "change": 0}
            players[wid]["change"] += w_change

        if l_change is not None:
            if lid not in players:
                players[lid] = {"name": r["losser_display_name"] or str(lid), "change": 0}
            players[lid]["change"] += l_change

    result = [
        {"_pid": pid, "name": p["name"], "elo_change": p["change"]}
        for pid, p in players.items()
        if p["change"] > 0
    ]
    result.sort(key=lambda x: x["elo_change"], reverse=True)
    return result


def _compute_ironman_streak(rows):
    """Compute top 10 players by longest consecutive days with matches."""
    players = {}

    for r in rows:
        ts = r["timestamp"]
        if not ts:
            continue
        date_str = ts[:10]  # "YYYY-MM-DD"

        for pid, name_key in [(r["winner_id"], "winner_display_name"), (r["losser_id"], "losser_display_name")]:
            if pid not in players:
                players[pid] = {"name": r[name_key] or str(pid), "dates": set()}
            players[pid]["dates"].add(date_str)

    result = []
    for pid, p in players.items():
        dates = sorted(p["dates"])
        if len(dates) < 2:
            continue
        best = 1
        current = 1
        for i in range(1, len(dates)):
            try:
                d1 = datetime.strptime(dates[i - 1], "%Y-%m-%d")
                d2 = datetime.strptime(dates[i], "%Y-%m-%d")
                if (d2 - d1).days == 1:
                    current += 1
                    best = max(best, current)
                else:
                    current = 1
            except ValueError:
                current = 1
        if best >= 2:
            result.append({"_pid": pid, "name": p["name"], "consecutive_days": best})

    result.sort(key=lambda x: x["consecutive_days"], reverse=True)
    return result


def _went_first(value):
    """'y'/'Yes' -> True, 'n'/'No' -> False, anything else -> None."""
    if value is None:
        return None
    v = str(value).strip().lower()
    if v in ("y", "yes", "true", "1"):
        return True
    if v in ("n", "no", "false", "0"):
        return False
    return None


def _compute_season_snapshot(rows):
    """Headline numbers for the picked season/event: games, players,
    going-first win rate, most played Avatar, mirror matches, busiest day."""
    if not rows:
        return None

    players = set()
    first_wins = first_games = 0
    avatar_games = {}
    mirrors = games_with_both = 0
    per_day = {}

    for r in rows:
        players.add(r["winner_id"])
        players.add(r["losser_id"])

        winner_first = _went_first(r.get("winner_went_first"))
        if winner_first is None:
            loser_first = _went_first(r.get("loser_went_first"))
            winner_first = None if loser_first is None else not loser_first
        if winner_first is not None:
            first_games += 1
            first_wins += 1 if winner_first else 0

        wa = _extract_avatar(r.get("json_deck_data_winner"))
        la = _extract_avatar(r.get("json_deck_data_loser"))
        for a in (wa, la):
            if a:
                avatar_games[a] = avatar_games.get(a, 0) + 1
        if wa and la:
            games_with_both += 1
            mirrors += 1 if wa == la else 0

        ts = r.get("timestamp")
        if ts:
            per_day[ts[:10]] = per_day.get(ts[:10], 0) + 1

    top_avatar = None
    if avatar_games:
        name, n = max(avatar_games.items(), key=lambda kv: (kv[1], kv[0]))
        top_avatar = {"name": name, "games": n}

    busiest = None
    if per_day:
        day, n = max(per_day.items(), key=lambda kv: (kv[1], kv[0]))
        busiest = {"date": day, "games": n}

    return {
        "games": len(rows),
        "players": len(players - {None}),
        "first_date": min(per_day) if per_day else None,
        "last_date": max(per_day) if per_day else None,
        "games_per_day": round(len(rows) / len(per_day), 1) if per_day else None,
        "going_first": {
            "games": first_games,
            "wins": first_wins,
            "win_rate": round(first_wins / first_games * 100, 1) if first_games else None,
        },
        "top_avatar": top_avatar,
        "mirror_rate": round(mirrors / games_with_both * 100, 1) if games_with_both else None,
        "busiest_day": busiest,
    }


# ── Logged-in player's own spot on each tile ────────────────────────


def _same_player(pid, viewer):
    return viewer is not None and pid is not None and str(pid) == viewer


def _public(entries, limit):
    """Top `limit` entries without the internal player id."""
    return [{k: v for k, v in e.items() if k != "_pid"} for e in entries[:limit]]


def _my_spot(entries, viewer):
    """The viewer's first entry in a full sorted list, with its rank."""
    for i, e in enumerate(entries, 1):
        if _same_player(e.get("_pid"), viewer):
            return {"rank": i, **{k: v for k, v in e.items() if k != "_pid"}}
    return None


def _my_rival(rows, viewer):
    """The viewer's most played opponent and their head-to-head."""
    opp = {}
    for r in rows:
        wid, lid = r["winner_id"], r["losser_id"]
        if _same_player(wid, viewer):
            o = opp.setdefault(lid, {"name": r["losser_display_name"] or str(lid), "wins": 0, "losses": 0})
            o["wins"] += 1
        elif _same_player(lid, viewer):
            o = opp.setdefault(wid, {"name": r["winner_display_name"] or str(wid), "wins": 0, "losses": 0})
            o["losses"] += 1
    if not opp:
        return None
    o = max(opp.values(), key=lambda x: (x["wins"] + x["losses"], x["wins"]))
    return {"opponent_name": o["name"], "encounters": o["wins"] + o["losses"], "wins": o["wins"], "losses": o["losses"]}


def _my_match_time(rows, viewer):
    times = [
        r["match_time"] for r in rows
        if r["match_time"] and 4 <= r["match_time"] <= 180
        and (_same_player(r["winner_id"], viewer) or _same_player(r["losser_id"], viewer))
    ]
    if not times:
        return None
    return {"average_minutes": round(sum(times) / len(times), 1), "total_with_data": len(times)}


def _with_viewer(rows, viewer):
    """Build the public stats plus a `me` block for the logged-in player."""
    streaks = _compute_win_streaks(rows)
    diverse = _compute_most_diverse(rows)
    active = _compute_most_active(rows)
    upsets = _compute_biggest_upsets(rows)
    improved = _compute_most_improved(rows)
    ironman = _compute_ironman_streak(rows)

    stats = {
        "win_streaks": {"best": _public(streaks["best"], 10), "active": _public(streaks["active"], 10)},
        "most_diverse": _public(diverse, 10),
        "most_active": _public(active, 10),
        "biggest_upsets": _public(upsets, 5),
        "most_improved": _public(improved, 5),
        "ironman_streak": _public(ironman, 10),
    }
    if viewer:
        stats["me"] = {
            "win_streak_best": _my_spot(streaks["best"], viewer),
            "win_streak_active": _my_spot(streaks["active"], viewer),
            "most_diverse": _my_spot(diverse, viewer),
            "most_active": _my_spot(active, viewer),
            "biggest_upset": _my_spot(upsets, viewer),
            "most_improved": _my_spot(improved, viewer),
            "ironman_streak": _my_spot(ironman, viewer),
            "rival": _my_rival(rows, viewer),
            "match_duration": _my_match_time(rows, viewer),
        }
    return stats


# ── Main stats endpoint ─────────────────────────────────────────────


def _cached_rows(event_filter, source_filter):
    key = (event_filter, source_filter)
    return _rows_cache.get(key, lambda: _collect_match_rows(event_filter, source_filter))


def _public_stats(event_filter, source_filter):
    """Every tile that is the same for all visitors, built from the rows."""
    def build():
        rows = _cached_rows(event_filter, source_filter) or []
        return {
            "season_snapshot": _compute_season_snapshot(rows),
            "nemesis_pairs": _compute_nemesis_pairs(rows),
            "match_duration": _compute_match_duration(rows),
            "match_time_by_day": _compute_match_time_by_day(rows),
            "activity_hours": _compute_activity_hours(rows),
            **_with_viewer(rows, None),
        }
    return _stats_cache.get((event_filter, source_filter), build)


@fun_stats_bp.route("/fun-stats")
def get_fun_stats():
    """Return all fun stats, optionally filtered by event and source."""
    try:
        event_filter = request.args.get("event", "")
        source_filter = request.args.get("source", "")

        viewer = str(session.get("user_id") or "") or None
        stats = dict(_public_stats(event_filter, source_filter) or {})
        if viewer:
            # The viewer's own spots need the rows; the public tiles above
            # stay the same, so only the "me" block is worked out here.
            rows = _cached_rows(event_filter, source_filter) or []
            stats["me"] = _with_viewer(rows, viewer)["me"]

        response = jsonify({"success": True, "stats": stats})
        if viewer:
            # Holds the viewer's own numbers, so never shared from a cache
            response.headers["Cache-Control"] = "private, no-store"
        return response
    except StatsBuilding:
        return jsonify({"success": False, "building": True,
                        "error": "Fun stats are being worked out. Try again in a minute."}), 503
    except Exception as e:
        logger.error(f"Error computing fun stats: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


# Every picked card is listed (Bruce, 2026-12-04: full scrolling list like
# the admin page). Counts only, never who picked it.
CARD_PICK_MIN = 1


@fun_stats_bp.route("/fun-stats/card-picks")
def get_fun_stats_card_picks():
    """Public Favorite / Least Favorite card picks. Counts only, never who."""
    from services.card_picks import pick_counts, ranked_rows

    counts = pick_counts()
    out = {"success": True}
    for field, key in (("favorite_card", "favorite"), ("least_favorite_card", "least_favorite")):
        counter = counts[field]
        rows = ranked_rows(counter, CARD_PICK_MIN)
        out[key] = rows
        out[f"{key}_players"] = sum(counter.values())
        out[f"{key}_others"] = sum(1 for n in counter.values() if n < CARD_PICK_MIN)
    return jsonify(out)
