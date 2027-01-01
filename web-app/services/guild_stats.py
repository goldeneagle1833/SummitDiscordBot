"""Guild stats: each member's Ranked record this season, and the guild's total.

Read from the live match table (utils.match_tables) the same way the
profile does: Ranked games only (rows from before match_type existed are
ranked), current season only. Aggregate counts only, never decks.
"""

from __future__ import annotations

import logging
import sqlite3

import webapp_config
from utils.match_tables import current_season_clause, live_matches

logger = logging.getLogger(__name__)

RANKED = "(match_type = 'ranked' OR match_type IS NULL)"


def season_records(user_ids) -> dict[str, dict]:
    """{user_id: {"wins", "losses", "games"}} this season for the given players."""
    ids = sorted({str(u) for u in user_ids if u})
    out = {uid: {"wins": 0, "losses": 0, "games": 0} for uid in ids}
    if not ids:
        return out
    try:
        table = live_matches()
        conn = sqlite3.connect(str(webapp_config.MATCH_RECORDS_DB_PATH), timeout=5)
        try:
            columns = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            type_filter = f" AND {RANKED}" if "match_type" in columns else ""
            season = current_season_clause(conn, table)
            marks = ",".join("?" * len(ids))
            for column, key in (("winner_id", "wins"), ("losser_id", "losses")):
                rows = conn.execute(
                    f"SELECT {column}, COUNT(*) FROM {table} WHERE {column} IN ({marks}){type_filter}{season} "
                    f"GROUP BY {column}",
                    ids,
                ).fetchall()
                for uid, n in rows:
                    out[str(uid)][key] = int(n)
        finally:
            conn.close()
    except sqlite3.Error as e:
        logger.warning("Guild season records failed: %s", e)
    for rec in out.values():
        rec["games"] = rec["wins"] + rec["losses"]
    return out


def totals(records: dict[str, dict], member_ids) -> dict:
    wins = sum(records.get(str(m), {}).get("wins", 0) for m in member_ids)
    losses = sum(records.get(str(m), {}).get("losses", 0) for m in member_ids)
    games = wins + losses
    return {
        "wins": wins,
        "losses": losses,
        "games": games,
        "win_rate": round(100 * wins / games, 1) if games else None,
    }


def _match_conn():
    table = live_matches()
    conn = sqlite3.connect(str(webapp_config.MATCH_RECORDS_DB_PATH), timeout=5)
    columns = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    type_filter = f" AND {RANKED}" if "match_type" in columns else ""
    return conn, table, type_filter


def head_to_head(a_ids, b_ids, since: str | None = None, until: str | None = None) -> dict:
    """Ranked games between two groups: {"a_wins", "b_wins"}.

    Players in both groups are left out. With since/until (UTC
    "YYYY-MM-DD HH:MM:SS") only games in that window count; without them,
    this season's games.
    """
    a = {str(x) for x in a_ids}
    b = {str(x) for x in b_ids}
    both = a & b
    a, b = sorted(a - both), sorted(b - both)
    out = {"a_wins": 0, "b_wins": 0}
    if not a or not b:
        return out
    try:
        conn, table, type_filter = _match_conn()
        try:
            if since or until:
                window = ""
                params_w: list = []
                if since:
                    window += " AND datetime(timestamp) >= datetime(?)"
                    params_w.append(since)
                if until:
                    window += " AND datetime(timestamp) < datetime(?)"
                    params_w.append(until)
            else:
                window, params_w = current_season_clause(conn, table), []
            for winners, losers, key in ((a, b, "a_wins"), (b, a, "b_wins")):
                sql = (f"SELECT COUNT(*) FROM {table} WHERE winner_id IN ({','.join('?' * len(winners))})"
                       f" AND losser_id IN ({','.join('?' * len(losers))}){type_filter}{window}")
                out[key] = conn.execute(sql, [*winners, *losers, *params_w]).fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error as e:
        logger.warning("Guild head-to-head failed: %s", e)
    return out


def recent_games(member_ids, limit: int = 12) -> list[dict]:
    """Members' newest Ranked results this season: who beat whom and when (no decks)."""
    ids = sorted({str(u) for u in member_ids if u})
    if not ids:
        return []
    try:
        conn, table, type_filter = _match_conn()
        try:
            marks = ",".join("?" * len(ids))
            season = current_season_clause(conn, table)
            rows = conn.execute(
                f"""SELECT winner_id, winner_display_name, losser_id, losser_display_name, timestamp
                    FROM {table} WHERE (winner_id IN ({marks}) OR losser_id IN ({marks})){type_filter}{season}
                    ORDER BY datetime(timestamp) DESC LIMIT ?""",
                [*ids, *ids, int(limit)],
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error as e:
        logger.warning("Guild recent games failed: %s", e)
        return []
    members = set(ids)
    return [{
        "winner_id": str(w), "winner_name": wn, "loser_id": str(l), "loser_name": ln, "at": ts,
        "member_won": str(w) in members, "both_members": str(w) in members and str(l) in members,
    } for w, wn, l, ln, ts in rows]


def avatar_wins(member_ids) -> dict:
    """{avatar: Ranked wins this season} for the members together (no deck lists, names only)."""
    ids = sorted({str(u) for u in member_ids if u})
    if not ids:
        return {}
    try:
        from utils.deck_sql import avatar_name
        conn, table, type_filter = _match_conn()
        try:
            marks = ",".join("?" * len(ids))
            season = current_season_clause(conn, table)
            rows = conn.execute(
                f"""SELECT {avatar_name('json_deck_data_winner')} AS av, COUNT(*) FROM {table}
                    WHERE winner_id IN ({marks}){type_filter}{season} GROUP BY av""",
                ids,
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error as e:
        logger.warning("Guild avatar wins failed: %s", e)
        return {}
    return {str(av): n for av, n in rows if av}


_SUMMARY_CACHE: dict = {}
SUMMARY_TTL_SECONDS = 120


def guild_summaries(by_guild: dict) -> dict:
    """For the /guilds tiles, per guild from members' Ranked games this season:
    {"top_avatar", "top_avatar_games", "week_wins", "latest_win" {winner_id, loser_id, loser_name, at},
     "streak" {user_id, wins}} (the member on the longest current win streak, 3+ only).

    Avatar names only (never deck lists). One query for every guild, cached briefly.
    """
    import time
    from datetime import datetime, timedelta, timezone

    member_of: dict[str, list] = {}
    for gid, ids in by_guild.items():
        for uid in ids:
            member_of.setdefault(str(uid), []).append(gid)
    out = {gid: {"top_avatar": None, "top_avatar_games": 0, "week_wins": 0, "latest_win": None, "streak": None}
           for gid in by_guild}
    if not member_of:
        return out
    cache_key = (str(webapp_config.MATCH_RECORDS_DB_PATH),
                 tuple(sorted((g, tuple(sorted(map(str, ids)))) for g, ids in by_guild.items())))
    hit = _SUMMARY_CACHE.get("v")
    if hit and hit[0] == cache_key and time.monotonic() - hit[1] < SUMMARY_TTL_SECONDS:
        return hit[2]
    ids = sorted(member_of)
    try:
        from utils.deck_sql import avatar_name
        conn, table, type_filter = _match_conn()
        try:
            marks = ",".join("?" * len(ids))
            season = current_season_clause(conn, table)
            rows = conn.execute(
                f"""SELECT winner_id, losser_id, losser_display_name, timestamp,
                           {avatar_name('json_deck_data_winner')}, {avatar_name('json_deck_data_loser')}
                    FROM {table} WHERE (winner_id IN ({marks}) OR losser_id IN ({marks})){type_filter}{season}
                    ORDER BY datetime(timestamp) DESC""",
                [*ids, *ids],
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error as e:
        logger.warning("Guild summaries failed: %s", e)
        return out
    week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    avatar_counts: dict = {gid: {} for gid in by_guild}
    streak: dict[str, int] = {}
    streak_done: set[str] = set()
    for w, l, lname, ts, w_av, l_av in rows:
        w, l = str(w), str(l)
        stamp = str(ts or "").replace("T", " ")[:19]
        for uid, av, won in ((w, w_av, True), (l, l_av, False)):
            for gid in member_of.get(uid, []):
                if av:
                    avatar_counts[gid][av] = avatar_counts[gid].get(av, 0) + 1
                if won:
                    if stamp >= week_ago:
                        out[gid]["week_wins"] += 1
                    if out[gid]["latest_win"] is None:
                        out[gid]["latest_win"] = {"winner_id": w, "loser_id": l, "loser_name": lname, "at": stamp}
            if uid in member_of and uid not in streak_done:  # rows are newest first
                if won:
                    streak[uid] = streak.get(uid, 0) + 1
                else:
                    streak_done.add(uid)
    for gid, counts in avatar_counts.items():
        if counts:
            name, n = max(counts.items(), key=lambda kv: (kv[1], kv[0]))
            out[gid]["top_avatar"], out[gid]["top_avatar_games"] = name, n
    for uid, n in streak.items():
        if n < 3:
            continue
        for gid in member_of[uid]:
            best = out[gid]["streak"]
            if best is None or n > best["wins"]:
                out[gid]["streak"] = {"user_id": uid, "wins": n}
    _SUMMARY_CACHE["v"] = (cache_key, time.monotonic(), out)
    return out
