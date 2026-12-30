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
