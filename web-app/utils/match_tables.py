"""Which table holds the current matches (the site's side).

Seasons 1-8 used ``match_records`` (archived to ``match_records_archive`` at
each season's end). The first Glicko-2 season creates ``season_match_records``
(see services/glicko2_season.py) and from then on every match is written to
and read from there, tagged with its event, and never archived.
``live_matches()`` names whichever applies, so queries read
``FROM {live_matches()}`` and work before and after the switch.

Kept free of services/ and repositories/ imports so any module can use it.
"""

import sqlite3

import webapp_config

LEGACY_MATCH_TABLE = "match_records"
SEASON_MATCH_TABLE = "season_match_records"

# Games the data pages (Meta Report, deck archetypes, Fun Stats) count:
# Ranked, plus Competitive Unranked, which plays by Ranked rules but moves no
# rating. Player stats and ratings stay Ranked only. Rows from before
# match_type existed (NULL) are ranked.
DATA_MATCH_FILTER = "(match_type IN ('ranked', 'unranked') OR match_type IS NULL)"


def live_matches(db_path=None) -> str:
    """The current match table's name (a cheap catalog lookup, never cached)."""
    conn = sqlite3.connect(str(db_path or webapp_config.MATCH_RECORDS_DB_PATH))
    try:
        found = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (SEASON_MATCH_TABLE,)
        ).fetchone()
    finally:
        conn.close()
    return SEASON_MATCH_TABLE if found else LEGACY_MATCH_TABLE


def current_season_id(conn) -> int | None:
    """The season "current" means in ``season_match_records``, or None.

    The running season (``events.is_active``); between seasons, the newest
    season that has games in the table, so "current" keeps showing the season
    that just ended until the next one starts. None when the connection has
    no season table with event tags (Seasons 1-8 layout).
    """
    try:
        columns = {row[1] for row in conn.execute(f"PRAGMA table_info({SEASON_MATCH_TABLE})")}
    except sqlite3.Error:
        return None
    if "event_id" not in columns:
        return None
    try:
        elo = sqlite3.connect(str(webapp_config.ELO_DB_PATH))
        try:
            row = elo.execute(
                "SELECT event_id FROM events WHERE is_active = 1 ORDER BY event_id DESC LIMIT 1"
            ).fetchone()
        finally:
            elo.close()
        if row and row[0] is not None:
            return int(row[0])
    except sqlite3.Error:
        pass
    row = conn.execute(f"SELECT MAX(event_id) FROM {SEASON_MATCH_TABLE}").fetchone()
    return int(row[0]) if row and row[0] is not None else None


def current_season_clause(conn, table: str | None = None) -> str:
    """``" AND event_id = N"`` keeping a read of ``table`` to the current season.

    From Season 9 every season stays in ``season_match_records`` (never
    archived), so a "current season" read of the live table must name its
    season or it counts every season since Season 9. Returns "" for the old
    ``match_records`` table (one season at a time) or when there is no season
    to name. N comes from the database as an int, so it is safe inline.
    """
    if (table or live_matches()) != SEASON_MATCH_TABLE:
        return ""
    event_id = current_season_id(conn)
    return f" AND event_id = {int(event_id)}" if event_id is not None else ""
