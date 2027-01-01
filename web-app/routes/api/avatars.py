"""Avatar API routes."""

from utils.match_tables import SEASON_MATCH_TABLE, current_season_clause, live_matches
import json
import logging
import math
import os
import sqlite3
import threading
from collections import Counter
from urllib.parse import unquote

import functools
import re

from flask import Blueprint, current_app, jsonify, request

from repositories.card_catalog import CardCatalogRepository
from services.data_release import cutoff_timestamp, released_connection
from services.shared_stats_cache import SharedStatsCache, StatsBuilding
from utils.response_cache import shared_json_response
from services.elo_gap import current_ratings, pre_match_select, ratings_then
from services import provisional, rating_parity
from webapp_config import MATCH_RECORDS_DB_PATH, ELO_DB_PATH, SEASON_FILTERS, AVATAR_IMAGES_DIR
from utils.formatting import generate_pseudonym
from utils.auth import is_admin
from utils.deck_sql import AVATAR_DECKS, avatar_name as _avatar_name_sql
from services import deck_store

logger = logging.getLogger(__name__)

avatars_bp = Blueprint("avatars", __name__)

Z_SCORE = 1.96

# Who went first is only trusted for matches from this date onward
PLAY_DRAW_CUTOFF = "2026-02-07"
M_VALUE = 10


def calculate_wilson_lower_bound(wins, total_games):
    """Return the lower bound of the Wilson score interval as a decimal."""
    if total_games <= 0:
        return 0

    p = wins / total_games
    z_squared = Z_SCORE ** 2
    term_1 = p + (z_squared / (2 * total_games))
    term_2 = Z_SCORE * math.sqrt(
        (p * (1 - p) / total_games) + (z_squared / (4 * (total_games ** 2)))
    )
    denominator = 1 + (z_squared / total_games)
    return max(0, (term_1 - term_2) / denominator)


def calculate_avatar_score(wins, losses):
    """Calculate the Avatar Score for a player/avatar or avatar aggregate record."""
    total_games = wins + losses
    if total_games <= 0:
        return 0

    base_skill_score = calculate_wilson_lower_bound(wins, total_games) * 100
    volume_bonus = M_VALUE * math.log(total_games)
    raw_score = base_skill_score + volume_bonus
    return int((raw_score * 10) + 0.5)


# The public Avatars page only shows released batches (new data on the 1st
# and 15th), but its stats were worked out again on every visit (4-6 s each).
# Finished responses are saved per release and filter, shared by all workers,
# and refreshed every 30 minutes so fixes to old games (disputes, removed
# matches) still show up the same day.
_page_cache = SharedStatsCache("avatars-page", version=1, ttl=30 * 60)
# Same idea for each Avatar's own page (/avatar/<name>): stats, matchups and
# the rating matrix took 8-25 s a visit. One entry per Avatar and filter.
_avatar_cache = SharedStatsCache("avatar-detail", version=1, ttl=30 * 60, max_keys=256)
# The home page's season top player per Avatar (live data, 2-3 s to build):
# one shared copy, at most a minute old.
_season_top_cache = SharedStatsCache("season-top-players", version=1, ttl=60)
# The Top 16 Players page (/avatars/top-players) re-read every season game on
# each visit (about 6 s). One shared copy per filter, at most 2 minutes old.
_top_players_cache = SharedStatsCache("avatar-top-players", version=1, ttl=120, max_keys=64)
_TOP_PLAYERS_ARGS = {
    "source": r"[\w-]{1,40}",
    "event": r"all|current|season_\d{1,6}|\d{1,12}",
    "min_games": r"\d{1,3}",
    "limit": r"\d{1,3}",
}
_CACHE_ARGS = {
    "event": re.compile(r"^(all|current|season_\d{1,6}|\d{1,12})$"),
    "source": re.compile(r"^[\w-]{1,40}$"),
    "include_active": re.compile(r"^[01]$"),
}

_known_avatars: tuple[float, set[str]] = (0.0, set())


def _is_known_avatar(name: str) -> bool:
    """Only real Avatar names get saved copies, so made-up URLs can't fill
    the cache. Names come from the card catalog (re-read hourly)."""
    import time
    global _known_avatars
    loaded_at, names = _known_avatars
    if time.time() - loaded_at > 3600:
        try:
            from services.deck_guides import avatar_names
            names = {n.lower() for n in avatar_names()}
        except Exception:
            names = set()
        _known_avatars = (time.time(), names)
    return unquote(name).lower() in names


def _released_cache(cache):
    return lambda view: _released_page_cache(view, cache)


def _released_page_cache(view, cache=None):
    """Serve a saved copy of a released-data endpoint's JSON response.

    Only requests whose query args are all known and well formed are saved
    (so junk URLs can't fill the cache); anything else runs the view as before.
    For per-Avatar endpoints the Avatar must be a real one.
    Empty or failed responses are never saved.
    """
    cache = cache or _page_cache

    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        entry = _cache_entry(view, args, kwargs)
        if entry is None:
            return view(*args, **kwargs)
        key, build, built = entry
        try:
            data = cache.get(key, build)
        except StatsBuilding:
            return view(*args, **kwargs)
        if data is None:
            if "data" in built:
                return jsonify(built["data"])
            return view(*args, **kwargs)
        return jsonify(data)

    wrapper.cache_target = (view, cache)
    return wrapper


def _cache_entry(view, args, kwargs):
    """(key, build, built) for the current request, or None when this
    request must not be saved. Needs a request context."""
    params = request.args.to_dict()
    if any(k not in _CACHE_ARGS or not _CACHE_ARGS[k].match(v) for k, v in params.items()):
        return None
    if "avatar_name" in kwargs and not _is_known_avatar(kwargs["avatar_name"]):
        return None
    app = current_app._get_current_object()
    url = request.full_path
    built = {}

    def build():
        with app.test_request_context(url):
            resp = view(*args, **kwargs)
        if getattr(resp, "status_code", 200) != 200:
            return None
        data = resp.get_json(silent=True)
        built["data"] = data
        return data if data else None  # keep [] / {} uncached

    path = tuple(sorted((k, unquote(str(v)).lower()) for k, v in kwargs.items()))
    key = (view.__name__, path, tuple(sorted(params.items())), cutoff_timestamp())
    return key, build, built


@avatars_bp.route("/avatars/image-files")
def get_avatar_image_files():
    """List available avatar image filenames."""
    if not AVATAR_IMAGES_DIR.exists():
        return jsonify([])
    files = sorted(
        f for f in os.listdir(AVATAR_IMAGES_DIR)
        if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))
    )
    return jsonify(files)


@avatars_bp.route("/avatars/filters")
@_released_page_cache
def get_avatar_filters():
    """Return available events and sources for avatar page filtering.

    The running season is listed for everyone: its games only show up to the
    latest batch release (see services/data_release.py). ``?include_active=1``
    is still accepted from older clients and changes nothing.
    """
    events = []
    sources = []
    include_active = request.args.get("include_active") == "1"

    # Get events from elo.db
    try:
        conn = sqlite3.connect(str(ELO_DB_PATH))
        cur = conn.cursor()
        cur.execute("""
            SELECT name FROM sqlite_master
            WHERE type='table' AND name='events'
        """)
        if cur.fetchone():
            cur.execute("""
                SELECT event_id, event_name, start_date, end_date, is_active
                FROM events
                ORDER BY start_date DESC
            """)
            for row in cur.fetchall():
                active = bool(row[4])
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

    # Get sources from match_records (unified table)
    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur = conn.cursor()
        cur.execute(
            f"SELECT DISTINCT source FROM {live_matches()} WHERE source IS NOT NULL ORDER BY source"
        )
        sources = [row[0] for row in cur.fetchall()]
        conn.close()
    except sqlite3.OperationalError as e:
        logger.warning(f"Could not query sources: {e}")

    # Append season date-range filters at the end
    for sf in SEASON_FILTERS:
        events.append({
            "event_id": sf["id"],
            "event_name": sf["name"],
            "start_date": sf["start_date"],
            "end_date": sf["end_date"],
            "is_active": False,
        })

    return jsonify({"events": events, "sources": sources})


def _get_all_seasons():
    """Return all seasons: events from elo.db plus any SEASON_FILTERS not already in the DB."""
    seasons = []
    try:
        conn = sqlite3.connect(str(ELO_DB_PATH))
        cur = conn.cursor()
        cur.execute("""
            SELECT name FROM sqlite_master
            WHERE type='table' AND name='events'
        """)
        if cur.fetchone():
            cur.execute("""
                SELECT event_id, event_name, start_date, end_date, is_active
                FROM events
                ORDER BY start_date ASC
            """)
            for row in cur.fetchall():
                seasons.append({
                    "id": row[0],
                    "name": row[1],
                    "start_date": row[2],
                    "end_date": row[3],  # None while the season is active
                    "is_active": bool(row[4]),
                })
        conn.close()
    except sqlite3.OperationalError as e:
        logger.warning(f"Could not query events for seasons: {e}")

    # Include hardcoded season filters that don't match a DB event by name
    db_names = [s["name"].lower() for s in seasons]
    for sf in SEASON_FILTERS:
        if any(sf["name"].lower() in name for name in db_names):
            continue
        seasons.append({
            "id": sf["id"],
            "name": sf["name"],
            "start_date": sf["start_date"],
            "end_date": sf["end_date"],
            "is_active": False,
        })

    seasons.sort(key=lambda s: s["start_date"] or "")
    return seasons


@avatars_bp.route("/avatars/season-stats")
def get_season_stats():
    """Return game counts per season (events from elo.db + configured season filters)."""
    results = []
    try:
        conn = released_connection(MATCH_RECORDS_DB_PATH)
        cur = conn.cursor()
        for season in _get_all_seasons():
            total = 0
            for table in ("match_records", "match_records_archive", "season_match_records"):
                try:
                    if season["end_date"]:
                        cur.execute(
                            f"SELECT COUNT(*) FROM {table} WHERE timestamp >= ? AND timestamp < ?",
                            (season["start_date"], season["end_date"]),
                        )
                    else:
                        # Active season with no end date yet
                        cur.execute(
                            f"SELECT COUNT(*) FROM {table} WHERE timestamp >= ?",
                            (season["start_date"],),
                        )
                    total += cur.fetchone()[0]
                except sqlite3.OperationalError:
                    pass
            results.append({
                "id": season["id"],
                "name": season["name"],
                "total_games": total,
                "is_active": season["is_active"],
            })
        conn.close()
    except sqlite3.OperationalError as e:
        logger.warning(f"Could not query season stats: {e}")
    return jsonify(results)


def _get_event_date_range(event_id):
    """Get start/end dates for an event. Returns (start_date, end_date) or (None, None)."""
    # Check season filters first (string IDs like "season_gothic_1")
    if isinstance(event_id, str) and event_id.startswith("season_"):
        for sf in SEASON_FILTERS:
            if sf["id"] == event_id:
                return sf["start_date"], sf["end_date"]
        return None, None

    try:
        conn = sqlite3.connect(str(ELO_DB_PATH))
        cur = conn.cursor()
        cur.execute("""
            SELECT name FROM sqlite_master
            WHERE type='table' AND name='events'
        """)
        if not cur.fetchone():
            conn.close()
            return None, None

        if event_id == "current":
            cur.execute("SELECT start_date, end_date FROM events WHERE is_active = 1 LIMIT 1")
            if cur.fetchone() is None:
                # Between seasons "current" is the season that just ended,
                # as for the Discord games (see current_season_clause).
                cur.execute("SELECT start_date, end_date FROM events ORDER BY event_id DESC LIMIT 1")
            else:
                cur.execute("SELECT start_date, end_date FROM events WHERE is_active = 1 LIMIT 1")
        else:
            cur.execute("SELECT start_date, end_date FROM events WHERE event_id = ?", (int(event_id),))
        row = cur.fetchone()
        conn.close()
        if row:
            return row[0], row[1]
    except (sqlite3.OperationalError, ValueError) as e:
        logger.warning(f"Could not get event date range: {e}")
    return None, None


def _extract_avatar_from_deck(deck_str):
    """Extract avatar name from JSON deck data string."""
    if not deck_str or deck_str in ("", "{}"):
        return None
    try:
        deck_data = json.loads(deck_str)  # the avatar is on the stub too
        avatar = deck_data.get("avatar", [{}])
        name = avatar[0].get("name", "Unknown") if avatar else "Unknown"
        return name if name and name != "Unknown" else None
    except (json.JSONDecodeError, KeyError, IndexError, TypeError):
        return None


# Where a past season's games live when read by event_id. Seasons 1-8 were
# moved to match_records_archive at season end. From Season 9 (the first
# Glicko-2 season) every game stays in season_match_records tagged with its
# event_id and is never archived, so an ended Season 9 is only found there.
# A season is in one table or the other, so reading both never double counts.
# The season table also holds PSO/external games; keep it to Discord-queue
# games like the live reads do.
_PAST_EVENT_TABLES = (
    ("match_records_archive", ""),
    (SEASON_MATCH_TABLE, " AND (source = 'Discord' OR source IS NULL)"),
)


def _current_clause(cur, event_filter):
    """Keeps a live-table read to the current season when event_filter is "current".

    Every season from Season 9 stays in season_match_records, so without this
    "current" would count Season 9 games once Season 10 is running.
    """
    return current_season_clause(cur) if event_filter == "current" else ""


def _collect_discord_rows(cur, event_filter):
    """Collect deck data rows from Discord match tables based on event filter.

    Returns (rows, use_new_columns) where rows are tuples of
    (winner_deck_json, loser_deck_json) for new columns or
    (reporter_won, deck_json) for legacy format.
    """
    all_rows = []
    use_new_columns = True

    if event_filter in ("all", "current"):
        # Query current match_records (Discord-only to avoid double-counting with external)
        try:
            cur.execute(f"""
                SELECT {AVATAR_DECKS}
                FROM {live_matches()}
                WHERE ((json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{{}}')
                   OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{{}}'))
                  AND (source = 'Discord' OR source IS NULL){_current_clause(cur, event_filter)}
            """)
            all_rows.extend(cur.fetchall())
        except sqlite3.OperationalError as e:
            logger.warning(f"Failed to query new columns format: {e}")
            try:
                cur.execute(f"""
                    SELECT
                        CASE WHEN reporter_id = winner_id THEN 1 ELSE 0 END as reporter_won,
                        json_deck_data
                    FROM {live_matches()}
                    WHERE json_deck_data IS NOT NULL AND json_deck_data != '' AND json_deck_data != '{{}}'
                """)
                all_rows.extend(cur.fetchall())
                use_new_columns = False
            except sqlite3.OperationalError as e2:
                logger.error(f"Failed to query match_records: {e2}")

    # Query archive for "all" or specific past event
    if event_filter == "all" and use_new_columns:
        try:
            cur.execute(f"""
                SELECT {AVATAR_DECKS}
                FROM match_records_archive
                WHERE (json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{{}}')
                   OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{{}}')
            """)
            all_rows.extend(cur.fetchall())
        except sqlite3.OperationalError:
            logger.info("Archive table not found - continuing without archive data")
    elif event_filter not in ("all", "current") and use_new_columns:
        if isinstance(event_filter, str) and event_filter.startswith("season_"):
            # Season date-range filter - query both tables by timestamp
            start_date, end_date = _get_event_date_range(event_filter)
            if start_date and end_date:
                deck_where = ("((json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{}')"
                              " OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{}'))")
                try:
                    cur.execute(f"""
                        SELECT {AVATAR_DECKS}
                        FROM {live_matches()}
                        WHERE {deck_where}
                          AND (source = 'Discord' OR source IS NULL)
                          AND timestamp >= ? AND timestamp <= ?
                    """, (start_date, end_date))
                    all_rows.extend(cur.fetchall())
                except sqlite3.OperationalError:
                    pass
                try:
                    cur.execute(f"""
                        SELECT {AVATAR_DECKS}
                        FROM match_records_archive
                        WHERE {deck_where}
                          AND timestamp >= ? AND timestamp <= ?
                    """, (start_date, end_date))
                    all_rows.extend(cur.fetchall())
                except sqlite3.OperationalError:
                    pass
        else:
            # Specific past event by event_id: Seasons 1-8 were archived;
            # Season 9 on (Glicko-2) stays in season_match_records, tagged
            # with its event (see _PAST_EVENT_TABLES).
            for table, source_clause in _PAST_EVENT_TABLES:
                try:
                    cur.execute(f"""
                        SELECT {AVATAR_DECKS}
                        FROM {table}
                        WHERE event_id = ?{source_clause}
                          AND ((json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{{}}')
                            OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{{}}'))
                    """, (int(event_filter),))
                    all_rows.extend(cur.fetchall())
                except (sqlite3.OperationalError, ValueError):
                    pass

    return all_rows, use_new_columns


def _collect_external_rows(cur, source_filter, event_start=None, event_end=None):
    f"""Collect deck data rows from {live_matches()} and external_matches for non-Discord sources.

    Returns rows as tuples of (winner_deck_json, loser_deck_json).
    """
    rows = []
    try:
        params = []
        where_parts = [
            "((json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{}')"
            " OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{}'))",
            "source != 'Discord'",
            "source IS NOT NULL",
        ]

        if source_filter not in ("all", "discord"):
            where_parts.append("source = ?")
            params.append(source_filter)

        if event_start:
            where_parts.append("timestamp >= ?")
            params.append(event_start)
        if event_end:
            where_parts.append("timestamp <= ?")
            params.append(event_end)

        query = f"SELECT {AVATAR_DECKS} FROM {live_matches()} WHERE {' AND '.join(where_parts)}"
        cur.execute(query, params)
        rows = cur.fetchall()
    except sqlite3.OperationalError as e:
        logger.warning(f"Could not query match_records for external sources: {e}")

    # Also collect from the dedicated external_matches table
    try:
        ext_params = []
        ext_where = [
            "((json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{}')"
            " OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{}'))",
        ]
        if source_filter not in ("all", "discord"):
            ext_where.append("source = ?")
            ext_params.append(source_filter)
        if event_start:
            ext_where.append("timestamp >= ?")
            ext_params.append(event_start)
        if event_end:
            ext_where.append("timestamp <= ?")
            ext_params.append(event_end)

        query = f"SELECT {AVATAR_DECKS} FROM external_matches WHERE {' AND '.join(ext_where)}"
        cur.execute(query, ext_params)
        rows += cur.fetchall()
    except sqlite3.OperationalError:
        pass  # Table may not exist yet

    return rows


def _deck_avatar_columns(cur):
    """SELECT list for the winner and loser decks, trimmed to their avatars.

    Avatar stats only need each deck's avatar, but the deck columns hold the
    whole card list (~15 KB each). Pulling every deck into Python took over
    ten seconds and ~1 GB per request. SQLite cuts each deck down to
    {"avatar": [...]} instead (see utils/deck_sql.py), which
    _extract_avatar_from_deck reads exactly like a full deck.
    """
    return AVATAR_DECKS


# The Avatars page asks for the same match rows from several endpoints at once.
# Rows are kept until match_records.db changes on disk, so repeat requests
# skip the scan entirely.
_ROWS_CACHE_SIZE = 16
_rows_cache = {}
_rows_cache_lock = threading.Lock()


def _match_db_signature():
    """Changes whenever match_records.db (or its WAL file) is written."""
    parts = [str(MATCH_RECORDS_DB_PATH)]
    for suffix in ("", "-wal"):
        try:
            st = os.stat(f"{MATCH_RECORDS_DB_PATH}{suffix}")
            parts.append((st.st_mtime_ns, st.st_size))
        except OSError:
            parts.append(None)
    return tuple(parts)


def _cached_rows(key, build):
    signature = _match_db_signature()
    key = (key, signature)
    with _rows_cache_lock:
        hit = _rows_cache.get(key)
    if hit is not None:
        return hit
    value = build()
    with _rows_cache_lock:
        # Every match the bot records changes the signature, so entries from
        # before it can never be hit again. Drop them rather than letting up
        # to 16 dead copies of the match archive sit in memory.
        for stale in [k for k in _rows_cache if k[1] != signature]:
            del _rows_cache[stale]
        if len(_rows_cache) >= _ROWS_CACHE_SIZE:
            _rows_cache.pop(next(iter(_rows_cache)))
        _rows_cache[key] = value
    return value


def reset_rows_cache():
    with _rows_cache_lock:
        _rows_cache.clear()


def _release_cutoff(cur):
    """The batch-release cutoff of the cursor's connection (None = live data).

    Part of the rows cache key, so the public Avatars page (released batches
    only) and the live Top Players endpoints never share cached rows.
    """
    return getattr(cur.connection, "release_cutoff", None)


def _collect_discord_rows_with_players(cur, event_filter, play_draw=False, pre_elo=False):
    """Like _collect_discord_rows but also includes player IDs and names.

    Cached until the database changes; see _query_discord_rows_with_players.
    """
    return _cached_rows(("discord", event_filter, play_draw, pre_elo, _release_cutoff(cur)),
                        lambda: _query_discord_rows_with_players(cur, event_filter, play_draw, pre_elo))


def _load_current_ratings(source):
    """Today's ratings ({user_id: rating}), the fallback for games that stored none; None on error."""
    try:
        elo_conn = sqlite3.connect(str(ELO_DB_PATH))
        try:
            return current_ratings(elo_conn, paper=source == "web")
        finally:
            elo_conn.close()
    except sqlite3.OperationalError as e:
        logger.warning(f"Could not load ELO standings: {e}")
        return None


def _row_ratings_then(row, lookup):
    """(winner, loser) rating at game time for a row from the *_rows_with_players collectors.

    Rows collected with pre_elo=True carry the stored pre-game ratings; others
    (and older games that stored none) use today's ratings. A side is None when
    its rating was provisional at the time or is unknown.
    """
    w_now = lookup.get(str(row[2])) if row[2] else None
    l_now = lookup.get(str(row[4])) if row[4] else None
    if len(row) > 9:
        return ratings_then(row[7], row[8], row[9], w_now, l_now)
    return ratings_then(None, None, 0, w_now, l_now)


def _query_discord_rows_with_players(cur, event_filter, play_draw=False, pre_elo=False):
    """Like _collect_discord_rows but also includes player IDs and names.

    Returns (rows, use_new_columns) where rows are tuples of
    (winner_deck_json, loser_deck_json, winner_id, winner_name, loser_id, loser_name).
    The deck JSON holds only the avatar (see _deck_avatar_columns).

    With play_draw=True each row gains a 7th column: whether the winner went
    first ('y'/'n'), or NULL when unknown or before PLAY_DRAW_CUTOFF.

    With pre_elo=True (needs play_draw=True) each row gains the winner's and
    loser's rating before the game (NULL where the record doesn't say) and
    whether the record stored pre-game standings (see elo_gap.pre_match_select).
    """
    all_rows = []
    use_new_columns = True

    base_cols = f"{_deck_avatar_columns(cur)}, winner_id, winner_display_name, losser_id, losser_display_name"
    if play_draw:
        base_cols += (f", CASE WHEN timestamp >= '{PLAY_DRAW_CUTOFF}'"
                      " THEN COALESCE(winner_went_first, first_player) END")

    def cols_for(table):
        if not pre_elo:
            return base_cols
        return base_cols + ", " + pre_match_select({r[1] for r in cur.execute(f"PRAGMA table_info({table})")})

    deck_where = ("((json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{}')"
                  " OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{}'))")

    if event_filter in ("all", "current"):
        try:
            cur.execute(f"""
                SELECT {cols_for(live_matches())}
                FROM {live_matches()}
                WHERE {deck_where}
                  AND (source = 'Discord' OR source IS NULL){_current_clause(cur, event_filter)}
            """)
            all_rows.extend(cur.fetchall())
        except sqlite3.OperationalError:
            use_new_columns = False
            return all_rows, use_new_columns

    if event_filter == "all" and use_new_columns:
        try:
            cur.execute(f"""
                SELECT {cols_for("match_records_archive")}
                FROM match_records_archive
                WHERE {deck_where}
            """)
            all_rows.extend(cur.fetchall())
        except sqlite3.OperationalError:
            logger.info("Archive table not found - continuing without archive data")
    elif event_filter not in ("all", "current") and use_new_columns:
        if isinstance(event_filter, str) and event_filter.startswith("season_"):
            start_date, end_date = _get_event_date_range(event_filter)
            if start_date and end_date:
                for table in ("match_records", "match_records_archive", "season_match_records"):
                    try:
                        cur.execute(f"""
                            SELECT {cols_for(table)}
                            FROM {table}
                            WHERE {deck_where} AND timestamp >= ? AND timestamp <= ?
                              AND (source = 'Discord' OR source IS NULL)
                        """, (start_date, end_date))
                        all_rows.extend(cur.fetchall())
                    except sqlite3.OperationalError:
                        pass
        else:
            # Past event by event_id: archive (Seasons 1-8) and
            # season_match_records (Season 9 on, never archived).
            for table, source_clause in _PAST_EVENT_TABLES:
                try:
                    event_id = int(event_filter)
                    cur.execute(f"""
                        SELECT {cols_for(table)}
                        FROM {table}
                        WHERE {deck_where} AND event_id = ?{source_clause}
                    """, (event_id,))
                    all_rows.extend(cur.fetchall())
                except (ValueError, sqlite3.OperationalError):
                    pass

    return all_rows, use_new_columns


def _collect_external_rows_with_players(cur, source_filter, event_start=None, event_end=None):
    """Like _collect_external_rows but also includes player IDs and names (avatar-only decks, cached)."""
    return _cached_rows(("external", source_filter, event_start, event_end, _release_cutoff(cur)),
                        lambda: _query_external_rows_with_players(cur, source_filter, event_start, event_end))


def _query_external_rows_with_players(cur, source_filter, event_start=None, event_end=None):
    rows = []
    try:
        params = []
        where_parts = [
            "((json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{}')"
            " OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{}'))",
            "source != 'Discord'",
            "source IS NOT NULL",
        ]

        if source_filter not in ("all", "discord"):
            where_parts.append("source = ?")
            params.append(source_filter)

        if event_start:
            where_parts.append("timestamp >= ?")
            params.append(event_start)
        if event_end:
            where_parts.append("timestamp <= ?")
            params.append(event_end)

        query = f"""SELECT {_deck_avatar_columns(cur)},
                           winner_id, winner_display_name, losser_id, losser_display_name
                    FROM {live_matches()} WHERE {' AND '.join(where_parts)}"""
        cur.execute(query, params)
        rows = cur.fetchall()
    except sqlite3.OperationalError as e:
        logger.warning(f"Could not query match_records for external sources: {e}")

    # Also collect from the dedicated external_matches table
    try:
        ext_params = []
        ext_where = [
            "((json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{}')"
            " OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{}'))",
        ]
        if source_filter not in ("all", "discord"):
            ext_where.append("source = ?")
            ext_params.append(source_filter)
        if event_start:
            ext_where.append("timestamp >= ?")
            ext_params.append(event_start)
        if event_end:
            ext_where.append("timestamp <= ?")
            ext_params.append(event_end)

        query = f"""SELECT {_deck_avatar_columns(cur)},
                           winner_id, winner_display_name, loser_id, loser_display_name
                    FROM external_matches WHERE {' AND '.join(ext_where)}"""
        cur.execute(query, ext_params)
        rows += cur.fetchall()
    except sqlite3.OperationalError:
        pass  # Table may not exist yet

    return rows


def _tally_avatar_stats_with_players(rows, use_new_columns, avatar_stats, avatar_player_stats):
    """Process rows with player info into avatar stats and per-avatar player stats.

    Rows are (winner_deck_json, loser_deck_json, winner_id, winner_name, loser_id, loser_name).
    Mutates avatar_stats and avatar_player_stats in place.
    """
    if not use_new_columns:
        return

    for row in rows:
        winner_deck_str, loser_deck_str = row[0], row[1]
        winner_id, winner_name = str(row[2]) if row[2] else None, row[3]
        loser_id, loser_name = str(row[4]) if row[4] else None, row[5]

        name = _extract_avatar_from_deck(winner_deck_str)
        if name:
            if name not in avatar_stats:
                avatar_stats[name] = {"wins": 0, "losses": 0}
            avatar_stats[name]["wins"] += 1
            if winner_id:
                if name not in avatar_player_stats:
                    avatar_player_stats[name] = {}
                if winner_id not in avatar_player_stats[name]:
                    avatar_player_stats[name][winner_id] = {"wins": 0, "losses": 0, "name": winner_name or f"Player {winner_id}"}
                avatar_player_stats[name][winner_id]["wins"] += 1

        name = _extract_avatar_from_deck(loser_deck_str)
        if name:
            if name not in avatar_stats:
                avatar_stats[name] = {"wins": 0, "losses": 0}
            avatar_stats[name]["losses"] += 1
            if loser_id:
                if name not in avatar_player_stats:
                    avatar_player_stats[name] = {}
                if loser_id not in avatar_player_stats[name]:
                    avatar_player_stats[name][loser_id] = {"wins": 0, "losses": 0, "name": loser_name or f"Player {loser_id}"}
                avatar_player_stats[name][loser_id]["losses"] += 1


def _tally_avatar_stats(rows, use_new_columns=True):
    """Process deck data rows into avatar win/loss stats dict."""
    avatar_stats = {}

    if use_new_columns:
        for row in rows:
            winner_deck_str = row[0]
            loser_deck_str = row[1]

            name = _extract_avatar_from_deck(winner_deck_str)
            if name:
                if name not in avatar_stats:
                    avatar_stats[name] = {"wins": 0, "losses": 0}
                avatar_stats[name]["wins"] += 1

            name = _extract_avatar_from_deck(loser_deck_str)
            if name:
                if name not in avatar_stats:
                    avatar_stats[name] = {"wins": 0, "losses": 0}
                avatar_stats[name]["losses"] += 1
    else:
        for row in rows:
            reporter_won = row[0]
            deck_data_str = row[1]
            if not deck_data_str:
                continue
            try:
                deck_data = deck_store.loads(deck_data_str)
                avatar = deck_data.get("avatar", [{}])
                avatar_name = avatar[0].get("name", "Unknown") if avatar else "Unknown"
                if not avatar_name or avatar_name == "Unknown":
                    continue
                if avatar_name not in avatar_stats:
                    avatar_stats[avatar_name] = {"wins": 0, "losses": 0}
                if reporter_won:
                    avatar_stats[avatar_name]["wins"] += 1
                else:
                    avatar_stats[avatar_name]["losses"] += 1
            except (json.JSONDecodeError, KeyError, IndexError, TypeError):
                continue

    return avatar_stats


TOP_PLAYER_MIN_GAMES = 10


def _pick_top_player(players, min_games=TOP_PLAYER_MIN_GAMES, strict=False):
    """Pick the top player for one avatar by Avatar Score.

    ``players`` is ``{player_id: {"wins", "losses", "name"}}``. Players with at
    least ``min_games`` games are preferred; if nobody qualifies, everyone is
    considered (or ``None`` is returned when ``strict``). Ties break on win rate, then wins. Returns
    ``(player_id, stats)`` or ``None`` when there are no players.
    """
    if not players:
        return None
    qualified = [
        (pid, p) for pid, p in players.items()
        if p["wins"] + p["losses"] >= min_games
    ]
    if not qualified and strict:
        return None
    candidates = qualified or list(players.items())
    return max(
        candidates,
        key=lambda item: (
            calculate_avatar_score(item[1]["wins"], item[1]["losses"]),
            item[1]["wins"] / (item[1]["wins"] + item[1]["losses"])
            if item[1]["wins"] + item[1]["losses"] > 0 else 0,
            item[1]["wins"],
        ),
    )


@avatars_bp.route("/avatars")
@_released_page_cache
def get_all_avatars():
    """API endpoint for global avatar stats from all matches with deck data.

    Supports optional query params:
      ?event=all (default) | current | <event_id>
      ?source=all (default) | discord | <source_name>
    """
    event_filter = request.args.get("event", "all")
    source_filter = request.args.get("source", "all")


    if not MATCH_RECORDS_DB_PATH.exists():
        logger.warning(f"Database not found at {MATCH_RECORDS_DB_PATH}")
        return jsonify([])

    # Determine event date range for external match filtering
    event_start, event_end = None, None
    if event_filter not in ("all",):
        event_start, event_end = _get_event_date_range(event_filter)

    try:
        conn = released_connection(MATCH_RECORDS_DB_PATH)
        cur = conn.cursor()

        avatar_stats = {}
        # Per-avatar per-player stats: {avatar_name: {player_id: {"wins": N, "losses": N, "name": str}}}
        avatar_player_stats = {}

        # Collect Discord bot matches (unless source is a specific external source)
        if source_filter in ("all", "discord"):
            discord_rows, use_new_columns = _collect_discord_rows_with_players(cur, event_filter)
            _tally_avatar_stats_with_players(discord_rows, use_new_columns, avatar_stats, avatar_player_stats)

        # Collect external source matches (unless source is "discord")
        if source_filter != "discord":
            ext_rows = _collect_external_rows_with_players(cur, source_filter, event_start, event_end)
            _tally_avatar_stats_with_players(ext_rows, True, avatar_stats, avatar_player_stats)

        conn.close()
    except sqlite3.OperationalError as e:
        logger.error(f"Database error: {e}")
        return jsonify([])
    except Exception as e:
        logger.error(f"Unexpected error in get_all_avatars: {e}")
        return jsonify([])

    avatar_list = []
    for name, stats in avatar_stats.items():
        total = stats["wins"] + stats["losses"]
        if total > 0:
            win_rate = stats["wins"] / total * 100
            entry = {
                "name": name,
                "wins": stats["wins"],
                "losses": stats["losses"],
                "total": total,
                "win_rate": round(win_rate, 1),
                "avatar_score": calculate_avatar_score(stats["wins"], stats["losses"]),
            }
            # Find top player by Avatar Score with this avatar
            picked = _pick_top_player(avatar_player_stats.get(name, {}))
            if picked:
                top_id, top = picked
                top_total = top["wins"] + top["losses"]
                entry["top_player"] = {
                    "player_id": top_id,
                    "name": top["name"],
                    "wins": top["wins"],
                    "losses": top["losses"],
                    "total": top_total,
                    "win_rate": round(top["wins"] / top_total * 100, 1) if top_total > 0 else 0,
                    "avatar_score": calculate_avatar_score(top["wins"], top["losses"]),
                }
            avatar_list.append(entry)

    avatar_list.sort(key=lambda x: x["total"], reverse=True)
    return jsonify(avatar_list)


def _has_active_event():
    """True when elo.db has an active (current) season."""
    try:
        conn = sqlite3.connect(str(ELO_DB_PATH))
        try:
            cur = conn.cursor()
            cur.execute("SELECT 1 FROM events WHERE is_active = 1 LIMIT 1")
            return cur.fetchone() is not None
        finally:
            conn.close()
    except sqlite3.OperationalError:
        return False


@avatars_bp.route("/avatars/season-top-players")
@shared_json_response(_season_top_cache)
def get_season_avatar_badges():
    """Top player per avatar for the current season, for leaderboard badges.

    Public on purpose: it only names the single best player per avatar (the
    same "Top Player" the Avatar Win Rates page shows), without the per-avatar
    win rates that stay admin-only while a season is running.

    Only players with at least TOP_PLAYER_MIN_GAMES games on an avatar are
    eligible. Returns ``{"badges": [{"avatar", "player_id", "player_name",
    "wins", "losses", "avatar_score"}, ...]}``. A player can hold several.
    """
    if not MATCH_RECORDS_DB_PATH.exists() or not _has_active_event():
        return jsonify({"badges": []})

    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        try:
            cur = conn.cursor()
            avatar_stats = {}
            avatar_player_stats = {}
            # Same data the Avatar Win Rates page uses by default
            # (online/Discord-reported matches, current season).
            rows, use_new_columns = _collect_discord_rows_with_players(cur, "current")
            _tally_avatar_stats_with_players(rows, use_new_columns, avatar_stats, avatar_player_stats)
        finally:
            conn.close()
    except sqlite3.OperationalError as e:
        logger.error(f"Database error in get_season_avatar_badges: {e}")
        return jsonify({"badges": []})

    badges = []
    for avatar_name, players in avatar_player_stats.items():
        # Strict: a badge needs a real sample, not a lone 1-0 game.
        picked = _pick_top_player(players, strict=True)
        if not picked:
            continue
        player_id, stats = picked
        badges.append({
            "avatar": avatar_name,
            "player_id": player_id,
            "player_name": stats["name"],
            "wins": stats["wins"],
            "losses": stats["losses"],
            "avatar_score": calculate_avatar_score(stats["wins"], stats["losses"]),
        })

    badges.sort(key=lambda b: (-b["avatar_score"], b["avatar"]))
    return jsonify({"badges": badges})


@avatars_bp.route("/avatars/top-players")
@shared_json_response(_top_players_cache, _TOP_PLAYERS_ARGS)
def get_avatar_top_players():
    """Return the top players for each avatar, ranked by Avatar Score.

    The current season is public here: the home leaderboard's per-avatar
    ranks link to it, so everyone needs to see the same season.
    """
    source_filter = request.args.get("source", "discord")
    event_filter = request.args.get("event", "all")
    try:
        limit = max(1, min(100, int(request.args.get("limit", 16))))
    except (TypeError, ValueError):
        limit = 16
    try:
        min_games = max(1, int(request.args.get("min_games", 10)))
    except (TypeError, ValueError):
        min_games = 10

    if not MATCH_RECORDS_DB_PATH.exists():
        logger.warning(f"Database not found at {MATCH_RECORDS_DB_PATH}")
        return jsonify({"avatars": []})

    event_start, event_end = None, None
    if event_filter not in ("all",):
        event_start, event_end = _get_event_date_range(event_filter)

    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur = conn.cursor()

        avatar_stats = {}
        avatar_player_stats = {}

        if source_filter in ("all", "discord"):
            discord_rows, use_new_columns = _collect_discord_rows_with_players(cur, event_filter)
            _tally_avatar_stats_with_players(discord_rows, use_new_columns, avatar_stats, avatar_player_stats)

        if source_filter != "discord":
            ext_rows = _collect_external_rows_with_players(cur, source_filter, event_start, event_end)
            _tally_avatar_stats_with_players(ext_rows, True, avatar_stats, avatar_player_stats)

        conn.close()
    except sqlite3.OperationalError as e:
        logger.error(f"Database error: {e}")
        return jsonify({"avatars": []})
    except Exception as e:
        logger.error(f"Unexpected error in get_avatar_top_players: {e}")
        return jsonify({"avatars": []})

    avatars = []
    for avatar_name, players in avatar_player_stats.items():
        ranked_players = []
        for player_id, stats in players.items():
            total = stats["wins"] + stats["losses"]
            if total < min_games:
                continue

            win_rate = stats["wins"] / total * 100 if total > 0 else 0
            ranked_players.append({
                "player_id": player_id,
                "name": stats["name"] or f"Player {player_id}",
                "wins": stats["wins"],
                "losses": stats["losses"],
                "total": total,
                "win_rate": round(win_rate, 1),
                "avatar_score": calculate_avatar_score(stats["wins"], stats["losses"]),
            })

        ranked_players.sort(
            key=lambda p: (p["avatar_score"], p["win_rate"], p["wins"], p["total"]),
            reverse=True,
        )
        ranked_players = ranked_players[:limit]
        for idx, player in enumerate(ranked_players, start=1):
            player["rank"] = idx

        if ranked_players:
            total_stats = avatar_stats.get(avatar_name, {"wins": 0, "losses": 0})
            total_games = total_stats["wins"] + total_stats["losses"]
            avatars.append({
                "name": avatar_name,
                "wins": total_stats["wins"],
                "losses": total_stats["losses"],
                "total": total_games,
                "win_rate": round(total_stats["wins"] / total_games * 100, 1) if total_games > 0 else 0,
                "avatar_score": calculate_avatar_score(total_stats["wins"], total_stats["losses"]),
                "players": ranked_players,
            })

    avatars.sort(key=lambda a: (a["avatar_score"], a["total"], a["name"]), reverse=True)
    return jsonify({
        "avatars": avatars,
        "limit": limit,
        "min_games": min_games,
        "source": source_filter,
        "event": event_filter,
    })


@avatars_bp.route("/avatar/<avatar_name>")
@_released_cache(_avatar_cache)
def get_avatar(avatar_name):
    """API endpoint for a specific avatar's stats and match history.

    Includes both current event matches and archived matches for lifetime stats.

    Supports optional query params:
      ?event=all (default) | current | <event_id>
      ?source=all (default) | discord | <source_name>
    """
    avatar_name = unquote(avatar_name)
    event_filter = request.args.get("event", "all")
    source_filter = request.args.get("source", "all")


    # Determine event date range for external match filtering
    event_start, event_end = None, None
    if event_filter not in ("all",):
        event_start, event_end = _get_event_date_range(event_filter)

    try:
        conn = released_connection(MATCH_RECORDS_DB_PATH)
        cur = conn.cursor()

        all_rows = []
        use_new_columns = True

        # Source filter clause for Discord matches
        discord_source_clause = "AND (source = 'Discord' OR source IS NULL)"

        # Season game counts after each live match (Glicko-2), to hide provisional changes
        live_games = provisional.event_games_select(cur, live_matches())

        # Query current match_records (Discord matches)
        if source_filter in ("all", "discord"):
            if event_filter in ("all", "current"):
                try:
                    cur.execute(f"""
                        SELECT
                            winner_id,
                            winner_display_name,
                            losser_id,
                            losser_display_name,
                            timestamp,
                            winner_elo_change,
                            loser_elo_change,
                            first_player,
                            match_time,
                            {AVATAR_DECKS},
                            curiosa_url_winner,
                            curiosa_url_loser,
                            rowid as match_id,
                            winner_went_first,
                            loser_went_first,
                            {live_games}
                        FROM {live_matches()}
                        WHERE (json_deck_data_winner IS NOT NULL OR json_deck_data_loser IS NOT NULL)
                          {discord_source_clause}{_current_clause(cur, event_filter)}
                        ORDER BY timestamp DESC
                    """)
                    all_rows.extend(cur.fetchall())
                except sqlite3.OperationalError:
                    cur.execute(f"""
                        SELECT
                            winner_id,
                            winner_display_name,
                            losser_id,
                            losser_display_name,
                            timestamp,
                            winner_elo_change,
                            loser_elo_change,
                            first_player,
                            match_time,
                            json_deck_data,
                            curiosa_url,
                            rowid as match_id
                        FROM {live_matches()}
                        WHERE json_deck_data IS NOT NULL
                        ORDER BY timestamp DESC
                    """)
                    all_rows.extend(cur.fetchall())
                    use_new_columns = False

            # Query archive for "all" or specific past event
            if use_new_columns:
                if event_filter == "all":
                    try:
                        cur.execute(f"""
                            SELECT
                                winner_id,
                                winner_display_name,
                                losser_id,
                                losser_display_name,
                                timestamp,
                                winner_elo_change,
                                loser_elo_change,
                                first_player,
                                match_time,
                                {AVATAR_DECKS},
                                curiosa_url_winner,
                                curiosa_url_loser,
                                rowid as match_id,
                                COALESCE(winner_went_first, first_player) as winner_went_first,
                                COALESCE(loser_went_first,
                                    CASE WHEN first_player = 'y' THEN 'n'
                                         WHEN first_player = 'n' THEN 'y'
                                         ELSE NULL END) as loser_went_first
                            FROM match_records_archive
                            WHERE json_deck_data_winner IS NOT NULL OR json_deck_data_loser IS NOT NULL
                            ORDER BY timestamp DESC
                        """)
                        all_rows.extend(cur.fetchall())
                    except sqlite3.OperationalError:
                        pass  # Archive table may not exist
                elif event_filter != "current":
                    if isinstance(event_filter, str) and event_filter.startswith("season_"):
                        # Season date-range filter - query both tables by timestamp
                        start_date, end_date = _get_event_date_range(event_filter)
                        if start_date and end_date:
                            select_cols = f"""
                                winner_id,
                                winner_display_name,
                                losser_id,
                                losser_display_name,
                                timestamp,
                                winner_elo_change,
                                loser_elo_change,
                                first_player,
                                match_time,
                                {AVATAR_DECKS},
                                curiosa_url_winner,
                                curiosa_url_loser,
                                rowid as match_id,
                                winner_went_first,
                                loser_went_first,
                                {live_games}
                            """
                            try:
                                cur.execute(f"""
                                    SELECT {select_cols}
                                    FROM {live_matches()}
                                    WHERE (json_deck_data_winner IS NOT NULL OR json_deck_data_loser IS NOT NULL)
                                      {discord_source_clause}
                                      AND timestamp >= ? AND timestamp <= ?
                                    ORDER BY timestamp DESC
                                """, (start_date, end_date))
                                all_rows.extend(cur.fetchall())
                            except sqlite3.OperationalError:
                                pass
                            try:
                                cur.execute(f"""
                                    SELECT
                                        winner_id,
                                        winner_display_name,
                                        losser_id,
                                        losser_display_name,
                                        timestamp,
                                        winner_elo_change,
                                        loser_elo_change,
                                        first_player,
                                        match_time,
                                        {AVATAR_DECKS},
                                        curiosa_url_winner,
                                        curiosa_url_loser,
                                        rowid as match_id,
                                        COALESCE(winner_went_first, first_player) as winner_went_first,
                                        COALESCE(loser_went_first,
                                            CASE WHEN first_player = 'y' THEN 'n'
                                                 WHEN first_player = 'n' THEN 'y'
                                                 ELSE NULL END) as loser_went_first
                                    FROM match_records_archive
                                    WHERE (json_deck_data_winner IS NOT NULL OR json_deck_data_loser IS NOT NULL)
                                      AND timestamp >= ? AND timestamp <= ?
                                    ORDER BY timestamp DESC
                                """, (start_date, end_date))
                                all_rows.extend(cur.fetchall())
                            except sqlite3.OperationalError:
                                pass
                    else:
                        # Specific past event - query archive by event_id
                        try:
                            cur.execute(f"""
                                SELECT
                                    winner_id,
                                    winner_display_name,
                                    losser_id,
                                    losser_display_name,
                                    timestamp,
                                    winner_elo_change,
                                    loser_elo_change,
                                    first_player,
                                    match_time,
                                    {AVATAR_DECKS},
                                    curiosa_url_winner,
                                    curiosa_url_loser,
                                    rowid as match_id,
                                    COALESCE(winner_went_first, first_player) as winner_went_first,
                                    COALESCE(loser_went_first,
                                        CASE WHEN first_player = 'y' THEN 'n'
                                             WHEN first_player = 'n' THEN 'y'
                                             ELSE NULL END) as loser_went_first
                                FROM match_records_archive
                                WHERE (json_deck_data_winner IS NOT NULL OR json_deck_data_loser IS NOT NULL)
                                  AND event_id = ?
                                ORDER BY timestamp DESC
                            """, (int(event_filter),))
                            all_rows.extend(cur.fetchall())
                        except (sqlite3.OperationalError, ValueError):
                            pass
                        # Season 9 on: never archived, read by event_id from
                        # season_match_records (see _PAST_EVENT_TABLES).
                        try:
                            season_games = provisional.event_games_select(cur, SEASON_MATCH_TABLE)
                            cur.execute(f"""
                                SELECT
                                    winner_id,
                                    winner_display_name,
                                    losser_id,
                                    losser_display_name,
                                    timestamp,
                                    winner_elo_change,
                                    loser_elo_change,
                                    first_player,
                                    match_time,
                                    {AVATAR_DECKS},
                                    curiosa_url_winner,
                                    curiosa_url_loser,
                                    rowid as match_id,
                                    winner_went_first,
                                    loser_went_first,
                                    {season_games}
                                FROM {SEASON_MATCH_TABLE}
                                WHERE (json_deck_data_winner IS NOT NULL OR json_deck_data_loser IS NOT NULL)
                                  {discord_source_clause}
                                  AND event_id = ?
                                ORDER BY timestamp DESC
                            """, (int(event_filter),))
                            all_rows.extend(cur.fetchall())
                        except (sqlite3.OperationalError, ValueError):
                            pass

        # Query external source matches (non-Discord)
        if source_filter != "discord" and use_new_columns:
            try:
                params = []
                where_parts = [
                    "(json_deck_data_winner IS NOT NULL OR json_deck_data_loser IS NOT NULL)",
                    "source != 'Discord'",
                    "source IS NOT NULL",
                ]

                if source_filter not in ("all", "discord"):
                    where_parts.append("source = ?")
                    params.append(source_filter)

                if event_start:
                    where_parts.append("timestamp >= ?")
                    params.append(event_start)
                if event_end:
                    where_parts.append("timestamp <= ?")
                    params.append(event_end)

                cur.execute(f"""
                    SELECT
                        winner_id,
                        winner_display_name,
                        losser_id,
                        losser_display_name,
                        timestamp,
                        winner_elo_change,
                        loser_elo_change,
                        first_player,
                        match_time,
                        {AVATAR_DECKS},
                        curiosa_url_winner,
                        curiosa_url_loser,
                        rowid as match_id,
                        winner_went_first,
                        loser_went_first,
                        {live_games}
                    FROM {live_matches()}
                    WHERE {' AND '.join(where_parts)}
                    ORDER BY timestamp DESC
                """, params)
                all_rows.extend(cur.fetchall())
            except sqlite3.OperationalError as e:
                logger.warning(f"Could not query external sources for avatar: {e}")

        rows = all_rows
        conn.close()
    except sqlite3.OperationalError:
        return jsonify({"error": "Database not found"}), 404

    wins_matches = []
    losses_matches = []
    total_wins = 0
    total_losses = 0

    # Per-player stats tracking: {player_id: {"wins": X, "losses": Y, "name": str}}
    player_stats = {}

    # Stats for play/draw win rates (from 2/7/2026 onward)
    cutoff_date = "2026-02-07"
    play_wins = 0
    play_losses = 0
    draw_wins = 0
    draw_losses = 0

    if use_new_columns:
        for row in rows:
            winner_json = row[9]
            loser_json = row[10]

            avatar_in_winner = False
            if winner_json and winner_json not in ("", "{}"):
                try:
                    deck_data = deck_store.loads(winner_json)
                    if deck_data.get("avatar") and len(deck_data["avatar"]) > 0:
                        if deck_data["avatar"][0].get("name") == avatar_name:
                            avatar_in_winner = True
                except (json.JSONDecodeError, KeyError, IndexError, TypeError):
                    pass

            avatar_in_loser = False
            if loser_json and loser_json not in ("", "{}"):
                try:
                    deck_data = deck_store.loads(loser_json)
                    if deck_data.get("avatar") and len(deck_data["avatar"]) > 0:
                        if deck_data["avatar"][0].get("name") == avatar_name:
                            avatar_in_loser = True
                except (json.JSONDecodeError, KeyError, IndexError, TypeError):
                    pass

            match_obj = {
                "match_id": row[13],
                "winner_id": str(row[0]),
                "winner_name": generate_pseudonym(row[0]),
                "loser_id": str(row[2]),
                "loser_name": generate_pseudonym(row[2]),
                "date": row[4],
                "winner_elo_change": row[5] if row[5] else 0,
                "loser_elo_change": row[6] if row[6] else 0,
                "first_player": "Play" if row[7] and "y" in str(row[7]).lower() else "Draw",
                "match_time": row[8] if row[8] else None,
                "winner_deck_url": row[11] if len(row) > 11 else None,
                "loser_deck_url": row[12] if len(row) > 12 else None,
            }
            # Live rows end with each side's season games: hide provisional changes
            if len(row) > 17:
                provisional.mask_pair(match_obj, row[16], row[17])

            if avatar_in_winner:
                total_wins += 1
                wins_matches.append(match_obj.copy())

                # Track per-player stats (winner used this avatar and won)
                pid = str(row[0])
                if pid not in player_stats:
                    player_stats[pid] = {"wins": 0, "losses": 0, "name": row[1]}
                player_stats[pid]["wins"] += 1

                # Track play/draw stats from cutoff date onward
                if row[4] >= cutoff_date:
                    # Use new columns if available, fall back to first_player
                    winner_went_first = row[14] if len(row) > 14 else None
                    loser_went_first = row[15] if len(row) > 15 else None
                    first_player = row[7]

                    # Determine if avatar (winner) was on play using symmetric logic
                    if winner_went_first is not None or loser_went_first is not None:
                        if winner_went_first is not None:
                            winner_on_play = 'y' in str(winner_went_first).lower()
                        elif loser_went_first is not None:
                            # If loser went first ('y'), winner was on draw
                            # If loser went second ('n'), winner was on play
                            winner_on_play = 'y' not in str(loser_went_first).lower()
                        else:
                            winner_on_play = False
                    elif first_player:
                        winner_on_play = 'y' in str(first_player).lower()
                    else:
                        winner_on_play = False

                    if winner_on_play:
                        play_wins += 1
                    else:
                        draw_wins += 1

            if avatar_in_loser:
                total_losses += 1
                losses_matches.append(match_obj.copy())

                # Track per-player stats (loser used this avatar and lost)
                pid = str(row[2])
                if pid not in player_stats:
                    player_stats[pid] = {"wins": 0, "losses": 0, "name": row[3]}
                player_stats[pid]["losses"] += 1

                # Track play/draw stats from cutoff date onward
                if row[4] >= cutoff_date:
                    # Use new columns if available, fall back to first_player
                    winner_went_first = row[14] if len(row) > 14 else None
                    loser_went_first = row[15] if len(row) > 15 else None
                    first_player = row[7]

                    # Determine if avatar (loser) was on play using symmetric logic
                    if winner_went_first is not None or loser_went_first is not None:
                        if loser_went_first is not None:
                            loser_on_play = 'y' in str(loser_went_first).lower()
                        elif winner_went_first is not None:
                            # If winner went first ('y'), loser was on draw
                            # If winner went second ('n'), loser was on play
                            loser_on_play = 'y' not in str(winner_went_first).lower()
                        else:
                            loser_on_play = False
                    elif first_player:
                        # If winner went first ('y'), loser was on draw (not on play)
                        # If winner went second ('n'), loser was on play
                        loser_on_play = 'y' not in str(first_player).lower()
                    else:
                        loser_on_play = False

                    if loser_on_play:
                        play_losses += 1
                    else:
                        draw_losses += 1
    else:
        for row in rows:
            deck_json = row[9]

            if not deck_json or deck_json in ("", "{}"):
                continue

            try:
                deck_data = deck_store.loads(deck_json)
                if deck_data.get("avatar") and len(deck_data["avatar"]) > 0:
                    if deck_data["avatar"][0].get("name") == avatar_name:
                        match_obj = {
                            "match_id": row[11],
                            "winner_id": str(row[0]),
                            "winner_name": generate_pseudonym(row[0]),
                            "loser_id": str(row[2]),
                            "loser_name": generate_pseudonym(row[2]),
                            "date": row[4],
                            "winner_elo_change": row[5] if row[5] else 0,
                            "loser_elo_change": row[6] if row[6] else 0,
                            "first_player": "Play" if row[7] and "y" in str(row[7]).lower() else "Draw",
                            "match_time": row[8] if row[8] else None,
                            "winner_deck_url": row[10] if len(row) > 10 else None,
                            "loser_deck_url": None,
                        }
                        wins_matches.append(match_obj)

                        # Track play/draw stats from cutoff date onward
                        if row[4] >= cutoff_date:
                            if row[7] and "y" in str(row[7]).lower():
                                play_wins += 1
                            else:
                                draw_wins += 1
            except (json.JSONDecodeError, KeyError, IndexError, TypeError):
                continue

    total_matches = total_wins + total_losses
    win_rate = (total_wins / total_matches * 100) if total_matches > 0 else 0

    # Calculate play/draw win rates (from 2/7/2026 onward)
    play_total = play_wins + play_losses
    draw_total = draw_wins + draw_losses
    play_win_rate = (play_wins / play_total * 100) if play_total > 0 else 0
    draw_win_rate = (draw_wins / draw_total * 100) if draw_total > 0 else 0

    result = {
        "name": avatar_name,
        "total_matches": total_matches,
        "wins": total_wins,
        "losses": total_losses,
        "win_rate": round(win_rate, 1),
        "wins_matches": wins_matches[:100],
        "losses_matches": losses_matches[:100],
        "play_stats": {
            "wins": play_wins,
            "losses": play_losses,
            "total": play_total,
            "win_rate": round(play_win_rate, 1)
        },
        "draw_stats": {
            "wins": draw_wins,
            "losses": draw_losses,
            "total": draw_total,
            "win_rate": round(draw_win_rate, 1)
        }
    }

    # Include top players per ranking method: avatar_score, winrate, total_wins
    if player_stats:
        min_games = 10
        qualified = []
        for pid, stats in player_stats.items():
            total = stats["wins"] + stats["losses"]
            if total >= min_games:
                wr = stats["wins"] / total * 100
                qualified.append({
                    "player_id": pid,
                    "name": stats["name"] or f"Player {pid}",
                    "wins": stats["wins"],
                    "losses": stats["losses"],
                    "total": total,
                    "win_rate": round(wr, 1),
                    "avatar_score": calculate_avatar_score(stats["wins"], stats["losses"]),
                    "wins_score": stats["wins"],
                })

        if qualified:
            top_by_avatar_score = max(qualified, key=lambda p: (p["avatar_score"], p["win_rate"], p["total"]))
            top_by_winrate = max(qualified, key=lambda p: (p["win_rate"], p["total"]))
            top_by_wins = max(qualified, key=lambda p: (p["wins"], p["win_rate"]))
            result["top_players"] = {
                "avatar_score": top_by_avatar_score,
                "accuracy": top_by_avatar_score,
                "winrate": top_by_winrate,
                "total_wins": top_by_wins,
            }

    return jsonify(result)


@avatars_bp.route("/avatar/<avatar_name>/popularity")
def get_avatar_popularity(avatar_name):
    """API endpoint for avatar popularity over time.

    Returns daily counts of how many matches used this avatar.
    """
    if not is_admin():
        return jsonify({"error": "Unauthorized"}), 403

    from datetime import datetime, timedelta
    from collections import defaultdict

    avatar_name = unquote(avatar_name)

    if not MATCH_RECORDS_DB_PATH.exists():
        logger.warning(f"Database not found at {MATCH_RECORDS_DB_PATH}")
        return jsonify({"avatar_name": avatar_name, "timeline": [], "total_days": 0})

    try:
        conn = released_connection(MATCH_RECORDS_DB_PATH)
        cur = conn.cursor()

        all_rows = []
        use_new_columns = True

        try:
            cur.execute(f"""
                SELECT {AVATAR_DECKS}, timestamp
                FROM {live_matches()}
                WHERE (json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{{}}')
                   OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{{}}')
            """)
            all_rows.extend(cur.fetchall())
        except sqlite3.OperationalError as e:
            logger.warning(f"Failed to query new columns format: {e}")
            try:
                cur.execute(f"""
                    SELECT json_deck_data, '', timestamp
                    FROM {live_matches()}
                    WHERE json_deck_data IS NOT NULL AND json_deck_data != '' AND json_deck_data != '{{}}'
                """)
                all_rows.extend(cur.fetchall())
                use_new_columns = False
            except sqlite3.OperationalError as e2:
                logger.error(f"Failed to query match_records: {e2}")
                conn.close()
                return jsonify({"avatar_name": avatar_name, "timeline": [], "total_days": 0})

        if use_new_columns:
            try:
                cur.execute(f"""
                    SELECT {AVATAR_DECKS}, timestamp
                    FROM match_records_archive
                    WHERE (json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{{}}')
                       OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{{}}')
                """)
                all_rows.extend(cur.fetchall())
            except sqlite3.OperationalError:
                pass

        conn.close()
    except sqlite3.OperationalError as e:
        logger.error(f"Database error: {e}")
        return jsonify({"avatar_name": avatar_name, "timeline": [], "total_days": 0})

    daily_counts = defaultdict(int)
    daily_deck_totals = defaultdict(int)

    def has_deck_data(deck_str):
        return deck_str and deck_str not in ("", "{}")

    def check_avatar_in_deck(deck_str):
        """Check if avatar matches in deck data."""
        if not deck_str or deck_str in ("", "{}"):
            return False
        try:
            deck_data = deck_store.loads(deck_str)
            deck = deck_data[0] if isinstance(deck_data, list) else deck_data
            avatar = deck.get("avatar", [{}])
            name = avatar[0].get("name", "") if avatar else ""
            return name.lower() == avatar_name.lower()
        except (json.JSONDecodeError, KeyError, IndexError, TypeError):
            return False

    for row in all_rows:
        match_date = row[2] if len(row) > 2 else None
        if not match_date:
            continue

        try:
            date_obj = datetime.fromisoformat(match_date.replace('Z', '+00:00'))
        except (ValueError, AttributeError):
            try:
                date_obj = datetime.strptime(match_date, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                try:
                    date_obj = datetime.strptime(match_date, "%Y-%m-%d")
                except ValueError:
                    continue

        date_key = date_obj.strftime("%Y-%m-%d")

        if use_new_columns:
            if has_deck_data(row[0]):
                daily_deck_totals[date_key] += 1
                if check_avatar_in_deck(row[0]):
                    daily_counts[date_key] += 1
            if has_deck_data(row[1]):
                daily_deck_totals[date_key] += 1
                if check_avatar_in_deck(row[1]):
                    daily_counts[date_key] += 1
        else:
            if has_deck_data(row[0]):
                daily_deck_totals[date_key] += 1
                if check_avatar_in_deck(row[0]):
                    daily_counts[date_key] += 1

    timeline = []
    for date_str, count in sorted(daily_counts.items()):
        timeline.append({"date": date_str, "count": count})

    if timeline:
        start_date = datetime.strptime(timeline[0]["date"], "%Y-%m-%d")
        end_date = datetime.strptime(timeline[-1]["date"], "%Y-%m-%d")
        complete_timeline = []
        current_date = start_date
        date_counts = {item["date"]: item["count"] for item in timeline}
        while current_date <= end_date:
            date_str = current_date.strftime("%Y-%m-%d")
            complete_timeline.append({"date": date_str, "count": date_counts.get(date_str, 0)})
            current_date += timedelta(days=1)
        timeline = complete_timeline

    # Build daily totals for normalization
    if timeline:
        daily_totals_list = [daily_deck_totals.get(item["date"], 0) for item in timeline]
    else:
        daily_totals_list = []

    return jsonify({"avatar_name": avatar_name, "timeline": timeline, "total_days": len(timeline), "daily_totals": daily_totals_list})


@avatars_bp.route("/avatars/popularity")
def get_all_avatars_popularity():
    """API endpoint for all avatars' popularity over time.

    Returns daily counts for every avatar in a single response.
    Admin only.
    """
    if not is_admin():
        return jsonify({"error": "Unauthorized"}), 403

    from datetime import datetime, timedelta
    from collections import defaultdict

    if not MATCH_RECORDS_DB_PATH.exists():
        return jsonify({"avatars": {}})

    try:
        conn = released_connection(MATCH_RECORDS_DB_PATH)
        cur = conn.cursor()

        all_rows = []
        use_new_columns = True

        try:
            cur.execute(f"""
                SELECT {AVATAR_DECKS}, timestamp
                FROM {live_matches()}
                WHERE (json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{{}}')
                   OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{{}}')
            """)
            all_rows.extend(cur.fetchall())
        except sqlite3.OperationalError:
            try:
                cur.execute(f"""
                    SELECT json_deck_data, '', timestamp
                    FROM {live_matches()}
                    WHERE json_deck_data IS NOT NULL AND json_deck_data != '' AND json_deck_data != '{{}}'
                """)
                all_rows.extend(cur.fetchall())
                use_new_columns = False
            except sqlite3.OperationalError:
                conn.close()
                return jsonify({"avatars": {}})

        if use_new_columns:
            try:
                cur.execute(f"""
                    SELECT {AVATAR_DECKS}, timestamp
                    FROM match_records_archive
                    WHERE (json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{{}}')
                       OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{{}}')
                """)
                all_rows.extend(cur.fetchall())
            except sqlite3.OperationalError:
                pass

        conn.close()
    except sqlite3.OperationalError:
        return jsonify({"avatars": {}})

    # {avatar_name: {date_str: count}}
    avatar_daily_counts = defaultdict(lambda: defaultdict(int))
    # {date_str: total_decks} for normalization
    daily_deck_totals = defaultdict(int)

    def extract_avatar_name(deck_str):
        if not deck_str or deck_str in ("", "{}"):
            return None
        try:
            deck_data = deck_store.loads(deck_str)
            deck = deck_data[0] if isinstance(deck_data, list) else deck_data
            avatar = deck.get("avatar", [{}])
            name = avatar[0].get("name", "") if avatar else ""
            return name if name else None
        except (json.JSONDecodeError, KeyError, IndexError, TypeError):
            return None

    def has_deck_data(deck_str):
        return deck_str and deck_str not in ("", "{}")

    for row in all_rows:
        match_date = row[2] if len(row) > 2 else None
        if not match_date:
            continue

        try:
            date_obj = datetime.fromisoformat(match_date.replace('Z', '+00:00'))
        except (ValueError, AttributeError):
            try:
                date_obj = datetime.strptime(match_date, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                try:
                    date_obj = datetime.strptime(match_date, "%Y-%m-%d")
                except ValueError:
                    continue

        date_key = date_obj.strftime("%Y-%m-%d")

        if use_new_columns:
            if has_deck_data(row[0]):
                daily_deck_totals[date_key] += 1
                name = extract_avatar_name(row[0])
                if name:
                    avatar_daily_counts[name][date_key] += 1
            if has_deck_data(row[1]):
                daily_deck_totals[date_key] += 1
                name = extract_avatar_name(row[1])
                if name:
                    avatar_daily_counts[name][date_key] += 1
        else:
            if has_deck_data(row[0]):
                daily_deck_totals[date_key] += 1
                name = extract_avatar_name(row[0])
                if name:
                    avatar_daily_counts[name][date_key] += 1

    # Find global date range
    all_dates = set()
    for counts in avatar_daily_counts.values():
        all_dates.update(counts.keys())

    if not all_dates:
        return jsonify({"avatars": {}})

    sorted_dates = sorted(all_dates)
    start_date = datetime.strptime(sorted_dates[0], "%Y-%m-%d")
    end_date = datetime.strptime(sorted_dates[-1], "%Y-%m-%d")

    # Build complete date list
    complete_dates = []
    current_date = start_date
    while current_date <= end_date:
        complete_dates.append(current_date.strftime("%Y-%m-%d"))
        current_date += timedelta(days=1)

    # Build response per avatar
    result = {}
    for avatar_name, daily in avatar_daily_counts.items():
        timeline = [{"date": d, "count": daily.get(d, 0)} for d in complete_dates]
        result[avatar_name] = timeline

    # Build daily totals for normalization
    totals = [daily_deck_totals.get(d, 0) for d in complete_dates]

    return jsonify({"avatars": result, "dates": complete_dates, "daily_totals": totals})


@avatars_bp.route("/avatar/<avatar_name>/elo-matrix")
@_released_cache(_avatar_cache)
def get_avatar_elo_matrix(avatar_name):
    """Win rate matrix by ELO bracket for a specific avatar.

    Rows = ELO bracket of the player using this avatar.
    Columns = ELO bracket of the opponent.
    Cells = win rate when row-bracket plays against column-bracket.
    """

    avatar_name = unquote(avatar_name)
    source = request.args.get("source", "discord")

    if not MATCH_RECORDS_DB_PATH.exists() or not ELO_DB_PATH.exists():
        return jsonify({"avatar_name": avatar_name, "brackets": [], "matrix": []})

    # 1) Today's ratings: the fallback for older games that stored no pre-game rating
    elo_lookup = _load_current_ratings(source)
    if elo_lookup is None:
        return jsonify({"avatar_name": avatar_name, "brackets": [], "matrix": []})

    # 2) Collect match rows with player IDs, deck data and pre-game ratings
    try:
        conn = released_connection(MATCH_RECORDS_DB_PATH)
        cur = conn.cursor()

        event_filter = request.args.get("event", "all")
        if source in ("all", "discord"):
            rows, use_new = _collect_discord_rows_with_players(cur, event_filter, play_draw=True, pre_elo=True)
        else:
            event_start, event_end = None, None
            if event_filter != "all":
                event_start, event_end = _get_event_date_range(event_filter)
            rows = _collect_external_rows_with_players(cur, source, event_start, event_end)
            use_new = True

        conn.close()
    except sqlite3.OperationalError as e:
        logger.error(f"Database error in elo-matrix: {e}")
        return jsonify({"avatar_name": avatar_name, "brackets": [], "matrix": []})

    if not use_new:
        return jsonify({"avatar_name": avatar_name, "brackets": [], "matrix": []})

    # 3) For each match, check if this avatar was used and record win/loss by ELO bracket pair
    def elo_bracket(elo):
        """Return the lower bound of the 100-point bracket (e.g. 1523 -> 1500)."""
        return (elo // 100) * 100

    # {(player_bracket, opponent_bracket): {"wins": n, "losses": n}}
    bracket_data = {}
    # Evenly matched / vs lower / vs higher rated, on the actual rating gap
    parity = rating_parity.new_tally()

    for row in rows:
        winner_deck_str, loser_deck_str = row[0], row[1]
        if not row[2] or not row[4]:
            continue

        # Each side's rating at game time (today's for older games)
        winner_elo, loser_elo = _row_ratings_then(row, elo_lookup)
        if winner_elo is None or loser_elo is None:
            continue

        winner_bracket = elo_bracket(winner_elo)
        loser_bracket = elo_bracket(loser_elo)

        # Check if the winner used this avatar
        winner_avatar = _extract_avatar_from_deck(winner_deck_str)
        if winner_avatar and winner_avatar.lower() == avatar_name.lower():
            key = (winner_bracket, loser_bracket)
            if key not in bracket_data:
                bracket_data[key] = {"wins": 0, "losses": 0}
            bracket_data[key]["wins"] += 1
            rating_parity.add_game(parity, winner_elo, loser_elo, True)

        # Check if the loser used this avatar
        loser_avatar = _extract_avatar_from_deck(loser_deck_str)
        if loser_avatar and loser_avatar.lower() == avatar_name.lower():
            key = (loser_bracket, winner_bracket)
            if key not in bracket_data:
                bracket_data[key] = {"wins": 0, "losses": 0}
            bracket_data[key]["losses"] += 1
            rating_parity.add_game(parity, loser_elo, winner_elo, False)

    if not bracket_data:
        return jsonify({"avatar_name": avatar_name, "brackets": [], "matrix": []})

    # 4) Determine all brackets that appear and build sorted list
    all_brackets = set()
    for (pb, ob) in bracket_data:
        all_brackets.add(pb)
        all_brackets.add(ob)
    brackets = sorted(all_brackets)

    # 5) Build matrix: rows = player brackets (high to low), cols = opponent brackets
    matrix = []
    for pb in reversed(brackets):
        row_total_wins = 0
        row_total_losses = 0
        cells = []
        for ob in brackets:
            d = bracket_data.get((pb, ob), {"wins": 0, "losses": 0})
            wins, losses = d["wins"], d["losses"]
            total = wins + losses
            wr = round(wins / total * 100, 1) if total > 0 else None
            cells.append({"wins": wins, "losses": losses, "total": total, "win_rate": wr})
            row_total_wins += wins
            row_total_losses += losses
        row_total = row_total_wins + row_total_losses
        row_wr = round(row_total_wins / row_total * 100, 1) if row_total > 0 else None
        matrix.append({
            "player_bracket": pb,
            "cells": cells,
            "total": {"wins": row_total_wins, "losses": row_total_losses, "total": row_total, "win_rate": row_wr},
        })

    return jsonify({
        "avatar_name": avatar_name,
        "brackets": brackets,
        "matrix": matrix,
        "parity": rating_parity.summarize(parity),
    })


@avatars_bp.route("/avatars/parity")
@_released_page_cache
def get_avatars_parity():
    """Each Avatar's evenly matched win rate next to its overall one.

    Evenly matched = both players' ratings at game time within
    rating_parity.EVEN_GAP points. Also gives the share of games against
    lower / higher rated opponents and how far to trust the sample. Only
    games where both players had a (non-provisional) rating count.

    Query params: ?event=all (default) | current | season_<id> | <event_id>,
    ?source=discord (default) | all | <source_name>
    """
    source = request.args.get("source", "discord")
    event_filter = request.args.get("event", "all")
    empty = {"avatars": [], "even_gap": rating_parity.EVEN_GAP}

    if not MATCH_RECORDS_DB_PATH.exists() or not ELO_DB_PATH.exists():
        return jsonify(empty)

    elo_lookup = _load_current_ratings(source)
    if elo_lookup is None:
        return jsonify(empty)

    try:
        conn = released_connection(MATCH_RECORDS_DB_PATH)
        cur = conn.cursor()
        if source in ("all", "discord"):
            rows, use_new = _collect_discord_rows_with_players(cur, event_filter, play_draw=True, pre_elo=True)
        else:
            event_start, event_end = None, None
            if event_filter != "all":
                event_start, event_end = _get_event_date_range(event_filter)
            rows = _collect_external_rows_with_players(cur, source, event_start, event_end)
            use_new = True
        conn.close()
    except sqlite3.OperationalError as e:
        logger.error(f"Database error in avatars/parity: {e}")
        return jsonify(empty)

    if not use_new:
        return jsonify(empty)

    tallies = {}
    for row in rows:
        if not row[2] or not row[4]:
            continue
        winner_elo, loser_elo = _row_ratings_then(row, elo_lookup)
        if winner_elo is None or loser_elo is None:
            continue
        winner_avatar = _extract_avatar_from_deck(row[0])
        if winner_avatar:
            t = tallies.setdefault(winner_avatar, rating_parity.new_tally())
            rating_parity.add_game(t, winner_elo, loser_elo, True)
        loser_avatar = _extract_avatar_from_deck(row[1])
        if loser_avatar:
            t = tallies.setdefault(loser_avatar, rating_parity.new_tally())
            rating_parity.add_game(t, loser_elo, winner_elo, False)

    avatars = []
    for name, t in tallies.items():
        summary = rating_parity.summarize(t)
        if summary["even"]["total"] == 0:
            continue
        summary["name"] = name
        avatars.append(summary)
    avatars.sort(key=lambda a: (-(a["even"]["win_rate"] or 0), a["name"]))
    return jsonify({"avatars": avatars, "even_gap": rating_parity.EVEN_GAP,
                    "solid_games": rating_parity.SOLID_GAMES, "rough_games": rating_parity.ROUGH_GAMES})


@avatars_bp.route("/avatars/elo-breakdown")
@_released_page_cache
def get_avatars_elo_breakdown():
    """Cross-avatar win rate breakdown by ELO bracket.

    Returns each avatar's overall win rate per player-ELO bracket so users
    can compare performance across avatars at each skill level.
    """

    source = request.args.get("source", "discord")

    if not MATCH_RECORDS_DB_PATH.exists() or not ELO_DB_PATH.exists():
        return jsonify({"brackets": [], "avatars": []})

    # 1) Today's ratings: the fallback for older games that stored no pre-game rating
    elo_lookup = _load_current_ratings(source)
    if elo_lookup is None:
        return jsonify({"brackets": [], "avatars": []})

    # 2) Collect all match rows with player IDs, deck data and pre-game ratings
    try:
        conn = released_connection(MATCH_RECORDS_DB_PATH)
        cur = conn.cursor()
        if source in ("all", "discord"):
            rows, use_new = _collect_discord_rows_with_players(cur, "all", play_draw=True, pre_elo=True)
        else:
            rows = _collect_external_rows_with_players(cur, source)
            use_new = True
        conn.close()
    except sqlite3.OperationalError as e:
        logger.error(f"Database error in elo-breakdown: {e}")
        return jsonify({"brackets": [], "avatars": []})

    if not use_new:
        return jsonify({"brackets": [], "avatars": []})

    def elo_bracket(elo):
        return (elo // 100) * 100

    # 3) Tally: {avatar_name: {player_bracket: {"wins": n, "losses": n}}}
    avatar_bracket_data = {}

    for row in rows:
        winner_deck_str, loser_deck_str = row[0], row[1]
        if not row[2] or not row[4]:
            continue

        # Each side's rating at game time (today's for older games); a side
        # whose rating was still provisional then is left out
        winner_elo, loser_elo = _row_ratings_then(row, elo_lookup)

        winner_avatar = _extract_avatar_from_deck(winner_deck_str)
        if winner_avatar and winner_elo is not None:
            abd = avatar_bracket_data.setdefault(winner_avatar, {})
            b = abd.setdefault(elo_bracket(winner_elo), {"wins": 0, "losses": 0})
            b["wins"] += 1

        loser_avatar = _extract_avatar_from_deck(loser_deck_str)
        if loser_avatar and loser_elo is not None:
            abd = avatar_bracket_data.setdefault(loser_avatar, {})
            b = abd.setdefault(elo_bracket(loser_elo), {"wins": 0, "losses": 0})
            b["losses"] += 1

    if not avatar_bracket_data:
        return jsonify({"brackets": [], "avatars": []})

    # 4) Determine all brackets
    all_brackets = set()
    for bd in avatar_bracket_data.values():
        all_brackets.update(bd.keys())
    brackets = sorted(all_brackets)

    # 5) Build response per avatar
    min_games = 5
    avatars_result = []
    for avatar_name, bd in sorted(avatar_bracket_data.items()):
        total_wins = sum(d["wins"] for d in bd.values())
        total_losses = sum(d["losses"] for d in bd.values())
        total_games = total_wins + total_losses
        if total_games < 10:
            continue

        bracket_rates = []
        for brk in brackets:
            d = bd.get(brk, {"wins": 0, "losses": 0})
            t = d["wins"] + d["losses"]
            if t >= min_games:
                bracket_rates.append({"wins": d["wins"], "losses": d["losses"], "total": t, "win_rate": round(d["wins"] / t * 100, 1)})
            else:
                bracket_rates.append({"wins": d["wins"], "losses": d["losses"], "total": t, "win_rate": None})

        overall_wr = round(total_wins / total_games * 100, 1) if total_games > 0 else None
        avatars_result.append({
            "name": avatar_name,
            "bracket_rates": bracket_rates,
            "overall": {"wins": total_wins, "losses": total_losses, "total": total_games, "win_rate": overall_wr},
        })

    # 6) Compute per-bracket averages across all avatars (for comparison baseline)
    bracket_avgs = []
    for i, brk in enumerate(brackets):
        rates = [a["bracket_rates"][i]["win_rate"] for a in avatars_result if a["bracket_rates"][i]["win_rate"] is not None]
        bracket_avgs.append(round(sum(rates) / len(rates), 1) if rates else None)

    return jsonify({
        "brackets": brackets,
        "avatars": avatars_result,
        "bracket_averages": bracket_avgs,
    })


def _rank_then_sql(side, columns):
    """SQL for a side's season rank just before the game, NULL when not stored.

    The avatar entry's rank in Avatar mode, else the player's. NULL for older
    games and for a side that was unranked (provisional) at the time.
    """
    ranks = [c for c in (f"{side}_avatar_rank", f"{side}_event_rank") if c in columns]
    if not ranks:
        return f"NULL AS {side}_rank_then"
    return f"COALESCE({', '.join(ranks)}, NULL) AS {side}_rank_then"


@avatars_bp.route("/avatars/elo-breakdown/matches")
def get_elo_breakdown_matches():
    """Return detailed match list for a specific avatar + player ELO bracket cell.

    Query params: avatar, bracket (lower bound e.g. 1500), source (discord/web).
    """

    avatar_name = request.args.get("avatar", "")
    bracket_param = request.args.get("bracket", "0")
    if bracket_param == "all":
        bracket = None  # No bracket filter
    else:
        try:
            bracket = int(bracket_param)
        except (ValueError, TypeError):
            return jsonify({"error": "Invalid bracket"}), 400
    source = request.args.get("source", "discord")

    if not avatar_name:
        return jsonify({"error": "Missing avatar parameter"}), 400

    if not MATCH_RECORDS_DB_PATH.exists() or not ELO_DB_PATH.exists():
        return jsonify({"matches": []})

    # 1) Today's ratings: the fallback for older games that stored no pre-game rating
    elo_lookup = _load_current_ratings(source)
    if elo_lookup is None:
        return jsonify({"matches": []})

    def elo_bracket(elo):
        return (elo // 100) * 100

    # 2) Query all matches with full detail
    deck_where = (
        "((json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{}')"
        " OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{}'))"
    )

    all_rows = []
    try:
        conn = released_connection(MATCH_RECORDS_DB_PATH)
        cur = conn.cursor()
        source_filter = "(source = 'Discord' OR source IS NULL)" if source in ("all", "discord") else "source = ?"
        params = [] if source in ("all", "discord") else [source]

        for table in ("match_records", "match_records_archive", "season_match_records"):
            try:
                # Detect available columns for this table
                cur.execute(f"PRAGMA table_info({table})")
                table_cols = {row[1] for row in cur.fetchall()}

                # Skip tables without new deck columns
                if "json_deck_data_winner" not in table_cols:
                    continue

                archive_offset = 1_000_000_000 if table == "match_records_archive" else 0
                base_cols = f"rowid + {archive_offset}, winner_id, losser_id, winner_display_name, losser_display_name, json_deck_data_winner, json_deck_data_loser, curiosa_url_winner, curiosa_url_loser, timestamp"
                optional = [
                    ("final_player1_life", "NULL"),
                    ("final_player2_life", "NULL"),
                    ("winner_went_first", "NULL"),
                    ("loser_went_first", "NULL"),
                    ("match_time", "NULL"),
                    ("winner_elo_change", "NULL"),
                    ("loser_elo_change", "NULL"),
                    ("winner_event_games", "NULL"),
                    ("loser_event_games", "NULL"),
                ]
                extra_cols = ", ".join(
                    col if col in table_cols else f"{fallback} as {col}"
                    for col, fallback in optional
                )
                # Each side's rating and season rank just before the game
                # (the avatar entry's in Avatar mode); see _rank_then_sql
                extra_cols += ", " + pre_match_select(table_cols)
                extra_cols += ", " + ", ".join(_rank_then_sql(side, table_cols) for side in ("winner", "loser"))

                # Build source filter - handle tables without source column
                if "source" not in table_cols:
                    tbl_source_filter = "1=1"
                    tbl_params = []
                else:
                    tbl_source_filter = source_filter
                    tbl_params = params

                # Only rows where this avatar played leave SQLite; the rest
                # would be ~38 KB of deck JSON each, only to be skipped below.
                avatar_where = (
                    f"(lower({_avatar_name_sql('json_deck_data_winner')}) = lower(?)"
                    f" OR lower({_avatar_name_sql('json_deck_data_loser')}) = lower(?))"
                )
                cur.execute(
                    f"SELECT {base_cols}, {extra_cols} FROM {table}"
                    f" WHERE {deck_where} AND {tbl_source_filter} AND {avatar_where}",
                    [*tbl_params, avatar_name, avatar_name],
                )
                all_rows.extend(cur.fetchall())
            except sqlite3.OperationalError as e:
                logger.warning(f"Could not query {table} for elo-breakdown matches: {e}")
        conn.close()
    except sqlite3.OperationalError:
        return jsonify({"matches": []})

    # 3) Filter to matches where the avatar was used by a player in the target bracket
    matches = []
    for row in all_rows:
        (match_id, winner_id, loser_id, winner_name, loser_name,
         w_deck_json, l_deck_json, w_url, l_url,
         timestamp, _life1, _life2, w_first, l_first, match_time,
         w_elo_change, l_elo_change, w_games, l_games,
         w_pre, l_pre, has_snapshot, w_rank, l_rank) = row
        # Glicko-2: a change made while that side was provisional stays hidden
        w_hidden, l_hidden = provisional.change_hidden(w_games), provisional.change_hidden(l_games)
        if w_hidden:
            w_elo_change = None
        if l_hidden:
            l_elo_change = None

        w_id_str = str(winner_id) if winner_id else None
        l_id_str = str(loser_id) if loser_id else None
        if not w_id_str or not l_id_str:
            continue

        # Ratings at game time (today's for older games that stored none). A
        # side still provisional then has no rating: it shows without one and
        # falls in no bracket.
        w_elo, l_elo = ratings_then(w_pre, l_pre, has_snapshot,
                                    elo_lookup.get(w_id_str), elo_lookup.get(l_id_str))
        if w_elo is None and not has_snapshot:
            continue  # an older game with a player no longer on the ladder

        def in_bracket(elo):
            return bracket is None or (elo is not None and elo_bracket(elo) == bracket)

        # Check winner side
        w_avatar = _extract_avatar_from_deck(w_deck_json)
        if w_avatar and w_avatar.lower() == avatar_name.lower() and in_bracket(w_elo):
            l_avatar = _extract_avatar_from_deck(l_deck_json)
            matches.append({
                "match_id": match_id,
                "result": "win",
                "player_name": winner_name,
                "player_id": w_id_str,
                "player_elo": w_elo,
                "player_rank_then": w_rank,
                "player_avatar": w_avatar,
                "player_deck_url": w_url,
                "player_deck_json": w_deck_json or None,
                "opponent_name": loser_name,
                "opponent_id": l_id_str,
                "opponent_elo": l_elo,
                "opponent_rank_then": l_rank,
                "opponent_avatar": l_avatar,
                "opponent_deck_url": l_url,
                "opponent_deck_json": l_deck_json or None,
                "timestamp": timestamp,
                "went_first": w_first == "y" if w_first else None,
                "match_time": match_time,
                "elo_change": w_elo_change,
                **({"elo_change_hidden": True} if w_hidden else {}),
            })

        # Check loser side
        l_avatar = _extract_avatar_from_deck(l_deck_json)
        if l_avatar and l_avatar.lower() == avatar_name.lower() and in_bracket(l_elo):
            if not w_avatar:
                w_avatar = _extract_avatar_from_deck(w_deck_json)
            matches.append({
                "match_id": match_id,
                "result": "loss",
                "player_name": loser_name,
                "player_id": l_id_str,
                "player_elo": l_elo,
                "player_rank_then": l_rank,
                "player_avatar": l_avatar,
                "player_deck_url": l_url,
                "player_deck_json": l_deck_json or None,
                "opponent_name": winner_name,
                "opponent_id": w_id_str,
                "opponent_elo": w_elo,
                "opponent_rank_then": w_rank,
                "opponent_avatar": w_avatar,
                "opponent_deck_url": w_url,
                "opponent_deck_json": w_deck_json or None,
                "timestamp": timestamp,
                "went_first": l_first == "y" if l_first else None,
                "match_time": match_time,
                "elo_change": l_elo_change,
                **({"elo_change_hidden": True} if l_hidden else {}),
            })

    # Sort by timestamp descending
    matches.sort(key=lambda m: m.get("timestamp") or "", reverse=True)

    return jsonify({
        "avatar": avatar_name,
        "bracket": bracket,
        "matches": matches,
    })


@avatars_bp.route("/avatar/<avatar_name>/deck-composition")
def get_avatar_deck_composition(avatar_name):
    """API endpoint for deck element composition for a specific avatar."""
    if not is_admin():
        return jsonify({"error": "Forbidden"}), 403

    avatar_name = unquote(avatar_name)

    # Load card elements lookup from DB
    try:
        catalog = CardCatalogRepository()
        card_elements = catalog.get_card_elements_map()
    except Exception as e:
        logger.error(f"Failed to load card elements from DB: {e}")
        card_elements = {}

    try:
        conn = released_connection(MATCH_RECORDS_DB_PATH)
        cur = conn.cursor()

        all_rows = []
        use_new_columns = True

        # Only this avatar's decks leave SQLite; the other side comes back NULL.
        # Reading every full deck into Python cost ~600 MB per request.
        w_name = _avatar_name_sql("json_deck_data_winner")
        l_name = _avatar_name_sql("json_deck_data_loser")
        avatar_decks_sql = f"""
            SELECT CASE WHEN {w_name} = :avatar THEN json_deck_data_winner END,
                   CASE WHEN {l_name} = :avatar THEN json_deck_data_loser END
            FROM {{table}}
            WHERE {w_name} = :avatar OR {l_name} = :avatar
        """

        # Query current match_records
        try:
            cur.execute(avatar_decks_sql.format(table=live_matches()), {"avatar": avatar_name})
            all_rows.extend(cur.fetchall())
        except sqlite3.OperationalError:
            cur.execute(f"""
                SELECT json_deck_data
                FROM {live_matches()}
                WHERE json_deck_data IS NOT NULL AND json_deck_data != '' AND json_deck_data != '{{}}'
            """)
            all_rows.extend(cur.fetchall())
            use_new_columns = False

        # Also query match_records_archive for lifetime stats
        if use_new_columns:
            try:
                cur.execute(avatar_decks_sql.format(table="match_records_archive"), {"avatar": avatar_name})
                all_rows.extend(cur.fetchall())
            except sqlite3.OperationalError:
                pass  # Archive table may not exist

        rows = all_rows
        conn.close()
    except sqlite3.OperationalError:
        return jsonify({"error": "Database not found"}), 404

    sections = ["spellbook"]

    def get_deck_elements(deck_json):
        elements = set()
        if not deck_json or deck_json in ("", "{}"):
            return elements
        try:
            deck_data = deck_store.loads(deck_json)
            deck = deck_data[0] if isinstance(deck_data, list) else deck_data
            for sec in sections:
                for card in deck.get(sec, []) or []:
                    card_name = (card.get("name") or "").lower()
                    if card_name in card_elements:
                        elements.update(card_elements[card_name])
        except (json.JSONDecodeError, KeyError, IndexError, TypeError):
            pass
        return elements

    def get_avatar_from_deck(deck_json):
        if not deck_json or deck_json in ("", "{}"):
            return None
        try:
            deck_data = deck_store.loads(deck_json)
            deck = deck_data[0] if isinstance(deck_data, list) else deck_data
            if deck.get("avatar") and len(deck["avatar"]) > 0:
                return deck["avatar"][0].get("name")
        except (json.JSONDecodeError, KeyError, IndexError, TypeError):
            pass
        return None

    element_combo_counter = Counter()
    total_decks = 0

    if use_new_columns:
        for row in rows:
            winner_json = row[0]
            loser_json = row[1]

            if winner_json and get_avatar_from_deck(winner_json) == avatar_name:
                elements = get_deck_elements(winner_json)
                if elements:
                    combo = ", ".join(sorted(elements))
                    element_combo_counter[combo] += 1
                    total_decks += 1

            if loser_json and get_avatar_from_deck(loser_json) == avatar_name:
                elements = get_deck_elements(loser_json)
                if elements:
                    combo = ", ".join(sorted(elements))
                    element_combo_counter[combo] += 1
                    total_decks += 1
    else:
        for row in rows:
            deck_json = row[0]
            if get_avatar_from_deck(deck_json) == avatar_name:
                elements = get_deck_elements(deck_json)
                if elements:
                    combo = ", ".join(sorted(elements))
                    element_combo_counter[combo] += 1
                    total_decks += 1

    composition_data = []
    for combo, count in element_combo_counter.most_common():
        percent = (count / total_decks * 100) if total_decks > 0 else 0
        composition_data.append({
            "elements": combo,
            "count": count,
            "percent": round(percent, 1),
        })

    return jsonify({"total_decks": total_decks, "composition": composition_data})


@avatars_bp.route("/avatars/play-draw-stats")
@_released_page_cache
def get_play_draw_stats():
    """API endpoint for on-the-play vs on-the-draw win rates.

    Only matches from 2/7/2026 onward count (when play/draw was tracked).

    Supports optional query param, matching the avatar table's event filter:
      ?event=all (default) | current | season_<id> | <event_id>
    """
    cutoff_date = PLAY_DRAW_CUTOFF
    event_filter = request.args.get("event", "all")


    # Which tables to read, and the extra WHERE clause for each.
    # None means "skip this table".
    current_where, current_params = "", ()
    archive_where, archive_params = "", ()
    if event_filter == "current":
        archive_where = None
    elif isinstance(event_filter, str) and event_filter.startswith("season_"):
        start_date, end_date = _get_event_date_range(event_filter)
        if not (start_date and end_date):
            current_where = archive_where = None
        else:
            current_where = archive_where = " AND timestamp >= ? AND timestamp <= ?"
            current_params = archive_params = (start_date, end_date)
    elif event_filter != "all":
        try:
            event_id = int(event_filter)
        except ValueError:
            return jsonify({"error": "Invalid event"}), 400
        # Seasons 1-8 are archived; Season 9 on stays in season_match_records.
        current_where, current_params = (
            (" AND event_id = ?", (event_id,)) if live_matches() == SEASON_MATCH_TABLE else (None, ())
        )
        archive_where, archive_params = " AND event_id = ?", (event_id,)

    try:
        conn = released_connection(MATCH_RECORDS_DB_PATH)
        cur = conn.cursor()
        if event_filter == "current":
            current_where = _current_clause(cur, event_filter)

        all_rows = []

        # Query current match_records with date filter
        if current_where is not None:
            try:
                cur.execute(f"""
                    SELECT
                        winner_went_first,
                        loser_went_first,
                        first_player,
                        timestamp
                    FROM {live_matches()}
                    WHERE timestamp >= ?{current_where}
                """, (cutoff_date, *current_params))
                all_rows.extend(cur.fetchall())
            except sqlite3.OperationalError:
                # Fallback to old schema
                try:
                    cur.execute(f"""
                        SELECT
                            first_player,
                            NULL as loser_went_first,
                            first_player,
                            timestamp
                        FROM {live_matches()}
                        WHERE timestamp >= ?{current_where}
                    """, (cutoff_date, *current_params))
                    all_rows.extend(cur.fetchall())
                except sqlite3.OperationalError as e:
                    logger.error(f"Failed to query match_records: {e}")
                    conn.close()
                    return jsonify({"error": "Database error"}), 500

        # Query archive table with date filter
        # Use winner_went_first/loser_went_first if available (new records),
        # otherwise derive from first_player (old records)
        if archive_where is not None:
            try:
                cur.execute(f"""
                    SELECT
                        COALESCE(winner_went_first, first_player) as winner_went_first,
                        COALESCE(loser_went_first,
                            CASE WHEN first_player = 'y' THEN 'n'
                                 WHEN first_player = 'n' THEN 'y'
                                 ELSE NULL END) as loser_went_first,
                        first_player,
                        timestamp
                    FROM match_records_archive
                    WHERE timestamp >= ?{archive_where}
                """, (cutoff_date, *archive_params))
                all_rows.extend(cur.fetchall())
            except sqlite3.OperationalError:
                pass  # Archive may not exist

        conn.close()
    except sqlite3.OperationalError as e:
        logger.error(f"Database error: {e}")
        return jsonify({"error": "Database error"}), 500

    # Count play/draw wins and losses
    play_wins = 0
    play_losses = 0
    draw_wins = 0
    draw_losses = 0

    for row in all_rows:
        winner_went_first = row[0] if len(row) > 0 else None
        loser_went_first = row[1] if len(row) > 1 else None
        first_player = row[2] if len(row) > 2 else None

        # Use new columns if available (derive complementary values to maintain symmetry)
        if winner_went_first is not None or loser_went_first is not None:
            # Determine who went first from whichever column is available
            if winner_went_first is not None:
                winner_on_play = 'y' in str(winner_went_first).lower()
            elif loser_went_first is not None:
                # If loser went first ('y'), winner was on draw (loser_went_first='y' → winner_on_play=False)
                # If loser went second ('n'), winner was on play (loser_went_first='n' → winner_on_play=True)
                winner_on_play = 'y' not in str(loser_went_first).lower()
            else:
                continue  # Skip if both are None

            # Increment symmetrical counters (every win has a corresponding loss)
            if winner_on_play:
                play_wins += 1
                draw_losses += 1
            else:
                draw_wins += 1
                play_losses += 1
        # Fallback to old first_player column
        elif first_player:
            fp_lower = str(first_player).lower()
            if "y" in fp_lower:
                # Winner went first
                play_wins += 1
                draw_losses += 1
            else:
                # Loser went first
                play_losses += 1
                draw_wins += 1

    play_total = play_wins + play_losses
    draw_total = draw_wins + draw_losses
    play_win_rate = (play_wins / play_total * 100) if play_total > 0 else 0
    draw_win_rate = (draw_wins / draw_total * 100) if draw_total > 0 else 0

    return jsonify({
        "cutoff_date": cutoff_date,
        "event": event_filter,
        "play_stats": {
            "wins": play_wins,
            "losses": play_losses,
            "total": play_total,
            "win_rate": round(play_win_rate, 1)
        },
        "draw_stats": {
            "wins": draw_wins,
            "losses": draw_losses,
            "total": draw_total,
            "win_rate": round(draw_win_rate, 1)
        }
    })


@avatars_bp.route("/avatar/<avatar_name>/matchups")
@_released_cache(_avatar_cache)
def get_avatar_matchups(avatar_name):
    """API endpoint for avatar vs avatar matchup statistics.

    Returns win/loss record and winrate for the specified avatar against all other avatars.

    Supports optional query params:
      ?event=all (default) | current | <event_id>
      ?source=all (default) | discord | <source_name>
    """
    avatar_name = unquote(avatar_name)
    event_filter = request.args.get("event", "all")
    source_filter = request.args.get("source", "all")


    # Determine event date range for external match filtering
    event_start, event_end = None, None
    if event_filter not in ("all",):
        event_start, event_end = _get_event_date_range(event_filter)

    try:
        conn = released_connection(MATCH_RECORDS_DB_PATH)
        cur = conn.cursor()

        all_rows = []
        use_new_columns = True

        # Collect Discord bot matches
        if source_filter in ("all", "discord"):
            discord_rows, use_new_columns = _collect_discord_rows(cur, event_filter)
            all_rows.extend(discord_rows)

        # Collect external source matches
        if source_filter != "discord" and use_new_columns:
            ext_rows = _collect_external_rows(cur, source_filter, event_start, event_end)
            all_rows.extend(ext_rows)

        conn.close()
    except sqlite3.OperationalError:
        return jsonify({"error": "Database not found"}), 404

    # Track matchup stats: {opponent_avatar: {"wins": X, "losses": Y}}
    matchup_stats = {}

    def extract_avatar_name(deck_json):
        if not deck_json or deck_json in ("", "{}"):
            return None
        try:
            deck_data = deck_store.loads(deck_json)
            if deck_data.get("avatar") and len(deck_data["avatar"]) > 0:
                return deck_data["avatar"][0].get("name")
        except (json.JSONDecodeError, KeyError, IndexError, TypeError):
            pass
        return None

    if use_new_columns:
        for row in all_rows:
            winner_avatar = extract_avatar_name(row[0])
            loser_avatar = extract_avatar_name(row[1])

            # Match where our avatar won
            if winner_avatar == avatar_name and loser_avatar and loser_avatar != avatar_name:
                if loser_avatar not in matchup_stats:
                    matchup_stats[loser_avatar] = {"wins": 0, "losses": 0}
                matchup_stats[loser_avatar]["wins"] += 1

            # Match where our avatar lost
            elif loser_avatar == avatar_name and winner_avatar and winner_avatar != avatar_name:
                if winner_avatar not in matchup_stats:
                    matchup_stats[winner_avatar] = {"wins": 0, "losses": 0}
                matchup_stats[winner_avatar]["losses"] += 1
    else:
        # Old schema - can't reliably get opponent avatar without more info
        # Would need to query full match data with both players' decks
        pass

    # Convert to list format with winrate
    # Filter out matchups with less than 10 matches for statistical significance
    matchups = []
    for opponent, stats in matchup_stats.items():
        total = stats["wins"] + stats["losses"]
        if total >= 10:
            win_rate = (stats["wins"] / total) * 100
            matchups.append({
                "opponent": opponent,
                "wins": stats["wins"],
                "losses": stats["losses"],
                "total": total,
                "win_rate": round(win_rate, 1)
            })

    # Sort by total matches (most common matchups first)
    matchups.sort(key=lambda x: x["total"], reverse=True)

    return jsonify({
        "avatar_name": avatar_name,
        "matchups": matchups,
        "total_matchups": len(matchups)
    })


@avatars_bp.route("/avatar/<avatar_name>/guide-cards")
def get_avatar_guide_cards(avatar_name):
    """Cards most often in this Avatar's ranked decks over the last 90 days of
    released data, with the win rate of those games (Guide tab).

    Totals only: never a deck list.  Built once per release for every Avatar
    and cached (services/deck_guides.py).
    """
    from services import deck_guides
    avatar_name = unquote(avatar_name)[:60]
    try:
        return jsonify(deck_guides.key_cards(avatar_name))
    except StatsBuilding:
        return jsonify({"avatar": avatar_name, "building": True, "spells": [], "sites": []}), 202


@avatars_bp.route("/list-all-avatars")
def list_all_avatars():
    """API endpoint to list all unique avatar names from match records.

    Includes both current event matches and archived matches for lifetime stats.
    """
    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur = conn.cursor()

        all_rows = []
        use_new_columns = True

        # Query current match_records
        try:
            cur.execute(f"""
                SELECT {AVATAR_DECKS}
                FROM {live_matches()}
                WHERE (json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{{}}')
                   OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{{}}')
            """)
            all_rows.extend(cur.fetchall())
        except sqlite3.OperationalError:
            cur.execute(f"""
                SELECT json_deck_data
                FROM {live_matches()}
                WHERE json_deck_data IS NOT NULL AND json_deck_data != '' AND json_deck_data != '{{}}'
            """)
            all_rows.extend(cur.fetchall())
            use_new_columns = False

        # Also query match_records_archive for lifetime stats
        if use_new_columns:
            try:
                cur.execute(f"""
                    SELECT {AVATAR_DECKS}
                    FROM match_records_archive
                    WHERE (json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{{}}')
                       OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{{}}')
                """)
                all_rows.extend(cur.fetchall())
            except sqlite3.OperationalError:
                pass  # Archive table may not exist

        rows = all_rows
        conn.close()
    except sqlite3.OperationalError:
        return jsonify([])

    avatar_names = set()

    def extract_avatar(deck_json):
        if not deck_json or deck_json in ("", "{}"):
            return None
        try:
            deck_data = deck_store.loads(deck_json)
            if deck_data.get("avatar") and len(deck_data["avatar"]) > 0:
                return deck_data["avatar"][0].get("name")
        except (json.JSONDecodeError, KeyError, IndexError, TypeError):
            pass
        return None

    if use_new_columns:
        for row in rows:
            name = extract_avatar(row[0])
            if name:
                avatar_names.add(name)
            name = extract_avatar(row[1])
            if name:
                avatar_names.add(name)
    else:
        for row in rows:
            name = extract_avatar(row[0])
            if name:
                avatar_names.add(name)

    return jsonify(sorted(list(avatar_names)))


@avatars_bp.route("/avatars/elo-bracket-matrix")
@_released_page_cache
def get_elo_bracket_matrix():
    """Win rate matrix: player ELO bracket vs opponent ELO bracket.

    Each cell shows how often players in one ELO bracket beat opponents
    in another ELO bracket. Rows = player bracket, columns = opponent bracket.
    Each row also has the bracket's win rate on the play and on the draw.

    Supports optional query params:
      ?event=all (default) | current | season_<id> | <event_id>
      ?source=discord (default) | all | <source_name>
    """
    source = request.args.get("source", "discord")
    event_filter = request.args.get("event", "all")


    if not MATCH_RECORDS_DB_PATH.exists() or not ELO_DB_PATH.exists():
        return jsonify({"brackets": [], "rows": []})

    # 1) Today's ratings: the fallback for older games that stored no pre-game rating
    elo_lookup = _load_current_ratings(source)
    if elo_lookup is None:
        return jsonify({"brackets": [], "rows": []})

    # 2) Collect match rows with player IDs
    try:
        conn = released_connection(MATCH_RECORDS_DB_PATH)
        cur = conn.cursor()
        if source in ("all", "discord"):
            rows, use_new = _collect_discord_rows_with_players(cur, event_filter, play_draw=True, pre_elo=True)
        else:
            event_start, event_end = (None, None)
            if event_filter != "all":
                event_start, event_end = _get_event_date_range(event_filter)
            rows = _collect_external_rows_with_players(cur, source, event_start, event_end)
            use_new = True
        conn.close()
    except sqlite3.OperationalError as e:
        logger.error(f"Database error in elo-bracket-matrix: {e}")
        return jsonify({"brackets": [], "rows": []})

    if not use_new:
        return jsonify({"brackets": [], "rows": []})

    def elo_bracket(elo):
        return (elo // 100) * 100

    min_games = 5

    # 3) Tally: {player_bracket: {opponent_bracket: {"wins": n, "losses": n}}}
    bracket_data = {}
    # {player_bracket: {"play": {"wins", "losses"}, "draw": {...}}}
    play_draw_data = {}

    def _empty_play_draw():
        return {"play": {"wins": 0, "losses": 0}, "draw": {"wins": 0, "losses": 0}}

    def _rate(d):
        t = d["wins"] + d["losses"]
        return {"wins": d["wins"], "losses": d["losses"], "total": t,
                "win_rate": round(d["wins"] / t * 100, 1) if t >= min_games else None}

    pre_match_games = 0
    counted_games = 0

    for row in rows:
        if not row[2] or not row[4]:
            continue

        # Rating before the game when the record stores it, else today's rating;
        # games where either side was still provisional are left out
        winner_elo, loser_elo = _row_ratings_then(row, elo_lookup)
        if winner_elo is None or loser_elo is None:
            continue
        if len(row) > 8 and row[7] is not None and row[8] is not None:
            pre_match_games += 1
        counted_games += 1

        w_bracket = elo_bracket(winner_elo)
        l_bracket = elo_bracket(loser_elo)

        # Winner's perspective: win against loser's bracket
        wd = bracket_data.setdefault(w_bracket, {})
        cell = wd.setdefault(l_bracket, {"wins": 0, "losses": 0})
        cell["wins"] += 1

        # Loser's perspective: loss against winner's bracket
        ld = bracket_data.setdefault(l_bracket, {})
        cell = ld.setdefault(w_bracket, {"wins": 0, "losses": 0})
        cell["losses"] += 1

        # On the play / on the draw, from each player's side
        winner_went_first = row[6] if len(row) > 6 else None
        if winner_went_first is not None:
            winner_on_play = "y" in str(winner_went_first).lower()
            w_pd = play_draw_data.setdefault(w_bracket, _empty_play_draw())
            l_pd = play_draw_data.setdefault(l_bracket, _empty_play_draw())
            w_pd["play" if winner_on_play else "draw"]["wins"] += 1
            l_pd["draw" if winner_on_play else "play"]["losses"] += 1

    if not bracket_data:
        return jsonify({"brackets": [], "rows": []})

    # 4) Determine all brackets
    all_brackets = set()
    for player_b, opponents in bracket_data.items():
        all_brackets.add(player_b)
        all_brackets.update(opponents.keys())
    brackets = sorted(all_brackets)

    # 5) Build response rows
    result_rows = []
    for brk in brackets:
        opp_data = bracket_data.get(brk, {})
        total_wins = sum(d["wins"] for d in opp_data.values())
        total_losses = sum(d["losses"] for d in opp_data.values())
        total_games = total_wins + total_losses
        if total_games < 10:
            continue

        cells = []
        for opp_brk in brackets:
            d = opp_data.get(opp_brk, {"wins": 0, "losses": 0})
            t = d["wins"] + d["losses"]
            if t >= min_games:
                cells.append({"wins": d["wins"], "losses": d["losses"], "total": t, "win_rate": round(d["wins"] / t * 100, 1)})
            else:
                cells.append({"wins": d["wins"], "losses": d["losses"], "total": t, "win_rate": None})

        overall_wr = round(total_wins / total_games * 100, 1) if total_games > 0 else None
        result_rows.append({
            "bracket": brk,
            "label": f"{brk}-{brk + 99}",
            "cells": cells,
            "overall": {"wins": total_wins, "losses": total_losses, "total": total_games, "win_rate": overall_wr},
            "on_play": _rate(play_draw_data.get(brk, _empty_play_draw())["play"]),
            "on_draw": _rate(play_draw_data.get(brk, _empty_play_draw())["draw"]),
        })

    return jsonify({
        "event": event_filter,
        "brackets": brackets,
        "rows": result_rows,
        "games": counted_games,
        "pre_match_games": pre_match_games,
    })


# ---------------------------------------------------------------------------
# Pre-building every Avatar page
# ---------------------------------------------------------------------------
#
# Saved copies only exist once someone has opened an Avatar, so the first
# visit to each Avatar after a new data release (or to one nobody had opened
# yet) still waited 6-25 s. A background thread on one worker builds the
# default view (all events, online games) of every Avatar's stats, matchups
# and rating matrix ahead of time: after the worker starts, and again whenever
# a new batch is released on the 1st/15th. It pauses between builds so the
# worker keeps serving visitors.

_PREWARM_LOCK_NAME = "avatar-prewarm.lock"
_PREWARM_VIEWS = (
    (lambda: get_avatar, ""),
    (lambda: get_avatar_matchups, "/matchups"),
    (lambda: get_avatar_elo_matrix, "/elo-matrix"),
)
_prewarm_tried: set = set()
_prewarm_started = False


def _avatars_by_play():
    """Catalog Avatar names, most played first (so busy pages are ready soonest)."""
    from services.deck_guides import avatar_names
    names = avatar_names()
    counts = {}
    try:
        conn = released_connection(MATCH_RECORDS_DB_PATH)
        try:
            table = live_matches()
            rows = conn.execute(
                f"SELECT a, COUNT(*) FROM ("
                f" SELECT {_avatar_name_sql('json_deck_data_winner')} AS a FROM {table}"
                f" UNION ALL SELECT {_avatar_name_sql('json_deck_data_loser')} FROM {table})"
                f" WHERE a IS NOT NULL GROUP BY a"
            ).fetchall()
        finally:
            conn.close()
        counts = {str(a).lower(): n for a, n in rows}
    except Exception as e:
        logger.info(f"Avatar prewarm: play counts unavailable ({e}); using name order")
    return sorted(names, key=lambda n: -counts.get(n.lower(), 0))


def prewarm_avatar_pages(app, pause=1.0, stop=None):
    """Build any missing saved copies of the Avatar pages. Returns builds run."""
    from urllib.parse import quote
    import time
    builds = 0
    for name in _avatars_by_play():
        for get_view, suffix in _PREWARM_VIEWS:
            if stop is not None and stop.is_set():
                return builds
            view, cache = get_view().cache_target
            url = f"/api/avatar/{quote(name, safe='')}{suffix}?source=discord"
            try:
                with app.test_request_context(url):
                    entry = _cache_entry(view, (), {"avatar_name": name})
                    if entry is None:
                        continue
                    key, build, _ = entry
                    if key in _prewarm_tried:
                        continue
                    _prewarm_tried.add(key)
                    started = time.monotonic()
                    if cache.prime(key, build):
                        builds += 1
                        # Rest as long as the build took (at least `pause`) so
                        # this worker spends at most half its time on it.
                        time.sleep(max(pause, time.monotonic() - started))
            except Exception as e:
                logger.warning(f"Avatar prewarm failed for {name}{suffix}: {e}")
    return builds


def _prewarm_loop(app, delay, interval):
    import fcntl
    import time
    from services import shared_stats_cache
    time.sleep(delay)  # let the worker's start-up caches go first
    while True:
        try:
            shared_stats_cache.CACHE_DIR.mkdir(parents=True, exist_ok=True)
            with open(shared_stats_cache.CACHE_DIR / _PREWARM_LOCK_NAME, "w") as lock:
                try:
                    # One worker at a time; the other finds the files saved.
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    pass
                else:
                    started = time.monotonic()
                    n = prewarm_avatar_pages(app)
                    if n:
                        logger.info(f"Avatar prewarm: built {n} pages in {time.monotonic() - started:.0f}s")
        except Exception as e:
            logger.warning(f"Avatar prewarm pass failed: {e}")
        time.sleep(interval)


def start_avatar_prewarm(app, delay=120, interval=600):
    """Start the background pre-build (once per worker)."""
    global _prewarm_started
    if _prewarm_started:
        return
    _prewarm_started = True
    threading.Thread(target=_prewarm_loop, args=(app, delay, interval),
                     name="avatar-prewarm", daemon=True).start()
