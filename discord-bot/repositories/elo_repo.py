"""Pure data access layer for ELO, match records, and event databases."""

from utils.match_tables import live_matches
import sqlite3
import datetime
import logging
from contextlib import contextmanager
from urllib.parse import urlparse

from repositories.avatar_elo_repo import ensure_avatar_elo_schema
from services import glicko2_season
from services.glicko2_season import ensure_elo_schema as ensure_glicko2_elo_schema
from services.glicko2_season import ensure_match_schema as ensure_glicko2_match_schema

logger = logging.getLogger("discord_bot")

# Match types that skip ELO updates. Do NOT reuse this for Curiosa deck-URL
# gates in match_reporting.py / persistent_confirm.py — those stay as
# ("testing", "rumble") because Omens ("points") still requires a deck.
# "precon" games never reach match_records (they have their own Glicko-2 ladder);
# listing it here keeps ranked ELO safe if one ever does.
NON_ELO_MATCH_TYPES = ("testing", "rumble", "points", "precon", "unranked")
NON_ELO_MATCH_TYPES_SQL = ", ".join(f"'{t}'" for t in NON_ELO_MATCH_TYPES)

# Sources that are rated but are not season games. Postseason bracket matches
# move lifetime ELO only, so they must not count toward event standings,
# participation or game counts.
NON_SEASON_SOURCES = ("Bracket",)
NON_SEASON_SOURCES_SQL = ", ".join(f"'{s}'" for s in NON_SEASON_SOURCES)

# Match columns written only in Avatar-mode events (NULL otherwise). The
# *_elo_change / *_lifetime_elo_change columns keep their meaning; these hold
# the per-avatar ladder's own change so each ladder can be reversed exactly.
AVATAR_MATCH_COLUMNS = (
    "winner_avatar TEXT",
    "loser_avatar TEXT",
    "winner_avatar_elo_change INTEGER",
    "loser_avatar_elo_change INTEGER",
    "winner_avatar_elo_after INTEGER",
    "loser_avatar_elo_after INTEGER",
)
AVATAR_MATCH_COLUMN_NAMES = tuple(col.split()[0] for col in AVATAR_MATCH_COLUMNS)

ELO_COUNTING_MATCH_FILTER = f"""
    (match_type IS NULL OR match_type NOT IN ({NON_ELO_MATCH_TYPES_SQL}))
    AND (source IS NULL OR source NOT IN ({NON_SEASON_SOURCES_SQL}))
    AND (
        winner_elo_change IS NULL
        OR loser_elo_change IS NULL
        OR winner_elo_change != 0
        OR loser_elo_change != 0
        OR rating_system = 'glicko2'
    )
"""


@contextmanager
def get_db_connection(db_name):
    """Context manager for database connections with automatic commit/rollback."""
    conn = sqlite3.connect(db_name)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# --- Table Creation / Migration ---


def create_db():
    """Create all required database tables if they don't exist."""
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()

    # Create match_records table with auto-increment match_id
    cur.execute("""CREATE TABLE IF NOT EXISTS match_records
                   (match_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    reporter_id INTEGER,
                    winner_id INTEGER,
                    winner_display_name TEXT,
                    losser_id INTEGER,
                    losser_display_name TEXT,
                    did_win BOOLEAN,
                    timestamp TEXT,
                    first_player TEXT,
                    match_time INTEGER,
                    curiosa_url TEXT,
                    match_comment TEXT,
                    json_deck_data TEXT,
                    winner_elo_change INTEGER,
                    loser_elo_change INTEGER
                   )""")

    # Add match_id column if it doesn't exist (migration for existing databases)
    try:
        cur.execute(
            "ALTER TABLE match_records ADD COLUMN match_id INTEGER PRIMARY KEY AUTOINCREMENT"
        )
    except sqlite3.OperationalError:
        pass  # Column already exists or table was created with it

    # Add elo_change columns if they don't exist (migration for existing databases)
    try:
        cur.execute("ALTER TABLE match_records ADD COLUMN winner_elo_change INTEGER")
    except sqlite3.OperationalError:
        pass  # Column already exists
    try:
        cur.execute("ALTER TABLE match_records ADD COLUMN loser_elo_change INTEGER")
    except sqlite3.OperationalError:
        pass  # Column already exists

    # Add lifetime elo_change columns (separate from event elo changes)
    try:
        cur.execute("ALTER TABLE match_records ADD COLUMN winner_lifetime_elo_change INTEGER")
    except sqlite3.OperationalError:
        pass  # Column already exists
    try:
        cur.execute("ALTER TABLE match_records ADD COLUMN loser_lifetime_elo_change INTEGER")
    except sqlite3.OperationalError:
        pass  # Column already exists

    # Add new deck columns for winner and loser (Phase 1 migration)
    try:
        cur.execute("ALTER TABLE match_records ADD COLUMN curiosa_url_winner TEXT")
    except sqlite3.OperationalError:
        pass  # Column already exists
    try:
        cur.execute("ALTER TABLE match_records ADD COLUMN curiosa_url_loser TEXT")
    except sqlite3.OperationalError:
        pass  # Column already exists
    try:
        cur.execute("ALTER TABLE match_records ADD COLUMN json_deck_data_winner TEXT")
    except sqlite3.OperationalError:
        pass  # Column already exists
    try:
        cur.execute("ALTER TABLE match_records ADD COLUMN json_deck_data_loser TEXT")
    except sqlite3.OperationalError:
        pass  # Column already exists

    # Add winner/loser went first columns (replaces ambiguous first_player)
    try:
        cur.execute("ALTER TABLE match_records ADD COLUMN winner_went_first TEXT")
    except sqlite3.OperationalError:
        pass  # Column already exists
    try:
        cur.execute("ALTER TABLE match_records ADD COLUMN loser_went_first TEXT")
    except sqlite3.OperationalError:
        pass  # Column already exists

    # Add source column (Discord vs external sources)
    try:
        cur.execute("ALTER TABLE match_records ADD COLUMN source TEXT DEFAULT 'Discord'")
    except sqlite3.OperationalError:
        pass  # Column already exists
    cur.execute(f"UPDATE {live_matches()} SET source = 'Discord' WHERE source IS NULL")

    # Add match_type column (ranked vs testing/casual)
    try:
        cur.execute("ALTER TABLE match_records ADD COLUMN match_type TEXT DEFAULT 'ranked'")
    except sqlite3.OperationalError:
        pass  # Column already exists
    cur.execute(f"UPDATE {live_matches()} SET match_type = 'ranked' WHERE match_type IS NULL")

    # Voice flag + originating queue pairing (voice ranked games count toward top cut)
    try:
        cur.execute("ALTER TABLE match_records ADD COLUMN voice INTEGER NOT NULL DEFAULT 0")
    except sqlite3.OperationalError:
        pass  # Column already exists
    try:
        cur.execute("ALTER TABLE match_records ADD COLUMN pairing_id INTEGER")
    except sqlite3.OperationalError:
        pass  # Column already exists
    # Play Sorcery Online replay link for games played at a Summit-opened table
    try:
        cur.execute("ALTER TABLE match_records ADD COLUMN replay_url TEXT")
    except sqlite3.OperationalError:
        pass  # Column already exists

    # Add lifetime elo_after columns to track absolute lifetime ELO at each match (for history graph)
    try:
        cur.execute("ALTER TABLE match_records ADD COLUMN winner_lifetime_elo_after INTEGER")
    except sqlite3.OperationalError:
        pass  # Column already exists
    try:
        cur.execute("ALTER TABLE match_records ADD COLUMN loser_lifetime_elo_after INTEGER")
    except sqlite3.OperationalError:
        pass  # Column already exists

    # Avatar-mode events: each side's avatar and its per-avatar event ELO.
    # event_k is the K-factor the season ladder used for this match.
    for col in (*AVATAR_MATCH_COLUMNS, "event_k INTEGER"):
        try:
            cur.execute(f"ALTER TABLE match_records ADD COLUMN {col}")
        except sqlite3.OperationalError:
            pass  # Column already exists

    # Create solo_match_reports table with auto-increment report_id
    cur.execute("""CREATE TABLE IF NOT EXISTS solo_match_reports
                   (report_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    reporter_id INTEGER,
                    reporter_name TEXT,
                    opponent_name TEXT,
                    is_winner BOOLEAN,
                    first_player TEXT,
                    match_time INTEGER,
                    curiosa_link TEXT,
                    match_comment TEXT,
                    report_date DATETIME,
                    json_deck_data TEXT
                   )""")

    # Create rumble_match_records table (separate from ranked matches)
    cur.execute("""CREATE TABLE IF NOT EXISTS rumble_match_records
                   (match_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    reporter_id INTEGER,
                    winner_id INTEGER,
                    winner_display_name TEXT,
                    losser_id INTEGER,
                    losser_display_name TEXT,
                    did_win BOOLEAN,
                    timestamp TEXT,
                    first_player TEXT,
                    match_time INTEGER,
                    curiosa_url_winner TEXT,
                    curiosa_url_loser TEXT,
                    match_comment TEXT,
                    json_deck_data_winner TEXT,
                    json_deck_data_loser TEXT,
                    winner_went_first TEXT,
                    loser_went_first TEXT
                   )""")

    # Season 9 on: each match carries its season and rating system
    ensure_glicko2_match_schema(conn)

    conn.commit()
    conn.close()

    # Create admin audit log table
    from repositories.audit_repo import create_audit_table
    create_audit_table()

    # Create user_links table
    create_user_links_table()



def create_events_table():
    """Create the events table for tracking event-based ELO seasons."""
    conn = sqlite3.connect("elo.db")
    cur = conn.cursor()

    cur.execute("""CREATE TABLE IF NOT EXISTS events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_name TEXT NOT NULL,
                    start_date TEXT NOT NULL,
                    end_date TEXT,
                    is_active BOOLEAN DEFAULT 1
                   )""")

    # Create event standings archive table
    cur.execute("""CREATE TABLE IF NOT EXISTS event_standings_archive (
                    archive_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    user_display_name TEXT,
                    final_event_elo INTEGER,
                    final_rank INTEGER,
                    archived_at TEXT
                   )""")

    # Add paper/online event ELO columns to archive if they don't exist
    cur.execute("PRAGMA table_info(event_standings_archive)")
    archive_columns = {col[1] for col in cur.fetchall()}

    if "final_paper_event_elo" not in archive_columns:
        cur.execute("ALTER TABLE event_standings_archive ADD COLUMN final_paper_event_elo INTEGER")
        logger.info("Added final_paper_event_elo to event_standings_archive")

    if "final_online_event_elo" not in archive_columns:
        cur.execute("ALTER TABLE event_standings_archive ADD COLUMN final_online_event_elo INTEGER")
        logger.info("Added final_online_event_elo to event_standings_archive")

    if "final_paper_rank" not in archive_columns:
        cur.execute("ALTER TABLE event_standings_archive ADD COLUMN final_paper_rank INTEGER")
        logger.info("Added final_paper_rank to event_standings_archive")

    if "final_online_rank" not in archive_columns:
        cur.execute("ALTER TABLE event_standings_archive ADD COLUMN final_online_rank INTEGER")
        logger.info("Added final_online_rank to event_standings_archive")

    # Player/Avatar mode per event, and the per-avatar ladder
    ensure_avatar_elo_schema(conn)
    # Elo or Glicko-2 per event, and the Glicko-2 columns
    ensure_glicko2_elo_schema(conn)

    # When the season ends by itself (unix seconds; NULL = ends only by hand)
    cur.execute("PRAGMA table_info(events)")
    if "scheduled_end_at" not in {col[1] for col in cur.fetchall()}:
        cur.execute("ALTER TABLE events ADD COLUMN scheduled_end_at INTEGER")

    conn.commit()
    conn.close()


def create_match_records_archive():
    """Create the match_records_archive table for archived event matches."""
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()

    cur.execute("""CREATE TABLE IF NOT EXISTS match_records_archive (
                    archive_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id INTEGER NOT NULL,
                    original_match_id INTEGER,
                    reporter_id INTEGER,
                    winner_id INTEGER,
                    winner_display_name TEXT,
                    losser_id INTEGER,
                    losser_display_name TEXT,
                    did_win BOOLEAN,
                    timestamp TEXT,
                    first_player TEXT,
                    match_time INTEGER,
                    curiosa_url TEXT,
                    curiosa_url_winner TEXT,
                    curiosa_url_loser TEXT,
                    match_comment TEXT,
                    json_deck_data TEXT,
                    json_deck_data_winner TEXT,
                    json_deck_data_loser TEXT,
                    winner_elo_change INTEGER,
                    loser_elo_change INTEGER,
                    winner_lifetime_elo_change INTEGER,
                    loser_lifetime_elo_change INTEGER,
                    archived_at TEXT
                   )""")

    # Add lifetime elo_change columns to archive table if they don't exist (migration)
    try:
        cur.execute("ALTER TABLE match_records_archive ADD COLUMN winner_lifetime_elo_change INTEGER")
    except sqlite3.OperationalError:
        pass  # Column already exists
    try:
        cur.execute("ALTER TABLE match_records_archive ADD COLUMN loser_lifetime_elo_change INTEGER")
    except sqlite3.OperationalError:
        pass  # Column already exists

    # Add winner_went_first/loser_went_first columns (migration for play/draw stats in archive)
    try:
        cur.execute("ALTER TABLE match_records_archive ADD COLUMN winner_went_first TEXT")
    except sqlite3.OperationalError:
        pass  # Column already exists
    try:
        cur.execute("ALTER TABLE match_records_archive ADD COLUMN loser_went_first TEXT")
    except sqlite3.OperationalError:
        pass  # Column already exists

    # Add lifetime elo_after columns to archive table (for history graph)
    try:
        cur.execute("ALTER TABLE match_records_archive ADD COLUMN winner_lifetime_elo_after INTEGER")
    except sqlite3.OperationalError:
        pass  # Column already exists
    try:
        cur.execute("ALTER TABLE match_records_archive ADD COLUMN loser_lifetime_elo_after INTEGER")
    except sqlite3.OperationalError:
        pass  # Column already exists

    # Add match_type column to archive table
    try:
        cur.execute("ALTER TABLE match_records_archive ADD COLUMN match_type TEXT DEFAULT 'ranked'")
    except sqlite3.OperationalError:
        pass
    try:
        cur.execute("ALTER TABLE match_records_archive ADD COLUMN voice INTEGER NOT NULL DEFAULT 0")
    except sqlite3.OperationalError:
        pass  # Column already exists
    for col in (*AVATAR_MATCH_COLUMNS, "event_k INTEGER"):
        try:
            cur.execute(f"ALTER TABLE match_records_archive ADD COLUMN {col}")
        except sqlite3.OperationalError:
            pass  # Column already exists

    conn.commit()
    conn.close()


def create_ladder_challenge_table():
    """Create the ladder_challenges table if it doesn't exist."""
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()

    cur.execute("""CREATE TABLE IF NOT EXISTS ladder_challenges
                   (challenge_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    challenger_id INTEGER NOT NULL,
                    selected_opponent_id INTEGER,
                    status TEXT NOT NULL DEFAULT 'open',
                    created_at TEXT NOT NULL,
                    completed_at TEXT,
                    winner_id INTEGER,
                    match_id INTEGER
                   )""")

    conn.commit()
    conn.close()


def create_active_pairings_table():
    """Create the active_pairings table if it doesn't exist."""
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()

    cur.execute("""CREATE TABLE IF NOT EXISTS active_pairings
                   (pairing_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    player1_id INTEGER NOT NULL,
                    player2_id INTEGER NOT NULL,
                    player1_deck_url TEXT,
                    player2_deck_url TEXT,
                    created_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active'
                   )""")

    # Migration: add guild_id column if it doesn't exist (for existing tables)
    try:
        cur.execute("ALTER TABLE active_pairings ADD COLUMN guild_id INTEGER")
    except sqlite3.OperationalError:
        pass  # Column already exists

    # Migration: add match_type column (ranked/testing/limited)
    try:
        cur.execute("ALTER TABLE active_pairings ADD COLUMN match_type TEXT DEFAULT 'ranked'")
    except sqlite3.OperationalError:
        pass  # Column already exists

    # Migration: voice flag (1 when either player queued asking for voice)
    try:
        cur.execute("ALTER TABLE active_pairings ADD COLUMN voice INTEGER NOT NULL DEFAULT 0")
    except sqlite3.OperationalError:
        pass  # Column already exists

    # Migration: avatars read from each deck when the match was made (Avatar mode)
    for col in ("player1_avatar", "player2_avatar"):
        try:
            cur.execute(f"ALTER TABLE active_pairings ADD COLUMN {col} TEXT")
        except sqlite3.OperationalError:
            pass  # Column already exists

    # Migration: Play Sorcery Online replay link handed back with the table
    try:
        cur.execute("ALTER TABLE active_pairings ADD COLUMN replay_url TEXT")
    except sqlite3.OperationalError:
        pass  # Column already exists

    # Migration: Play Sorcery Online table link (the live game's shared room)
    try:
        cur.execute("ALTER TABLE active_pairings ADD COLUMN table_url TEXT")
    except sqlite3.OperationalError:
        pass  # Column already exists

    conn.commit()
    conn.close()


_dual_elo_migrated = False


def migrate_to_dual_elo_system():
    """Ensure overall_standings has all required ELO columns.

    Creates the table on first run (without legacy elo/event_elo columns).
    Idempotent — safe to call on every startup.  Uses a module-level flag
    to skip the PRAGMA check after the first successful run.
    """
    global _dual_elo_migrated
    if _dual_elo_migrated:
        return

    conn = sqlite3.connect("elo.db")
    cur = conn.cursor()

    # Create table without legacy columns for new databases
    cur.execute("""CREATE TABLE IF NOT EXISTS overall_standings
                   (user_id           INTEGER PRIMARY KEY,
                    user_display_name TEXT,
                    online_elo        INTEGER DEFAULT 1500,
                    online_event_elo  INTEGER DEFAULT 1500,
                    paper_elo         INTEGER DEFAULT 1500,
                    paper_event_elo   INTEGER DEFAULT 1500
                   )""")

    # Add any missing columns to existing databases (ALTER TABLE is idempotent via try/except)
    for col, default in (
        ("paper_elo", 1500),
        ("online_elo", 1500),
        ("paper_event_elo", 1500),
        ("online_event_elo", 1500),
    ):
        try:
            cur.execute(
                f"ALTER TABLE overall_standings ADD COLUMN {col} INTEGER DEFAULT {default}"
            )
            logger.info("Added %s column to overall_standings", col)
        except sqlite3.OperationalError:
            pass  # Column already exists

    # Rated games this season: the player's event K-factor ramps up with it
    try:
        cur.execute("ALTER TABLE overall_standings ADD COLUMN online_event_games INTEGER DEFAULT 0")
        logger.info("Added online_event_games column to overall_standings")
    except sqlite3.OperationalError:
        pass  # Column already exists

    # Glicko-2 season columns (Season 9 on)
    ensure_glicko2_elo_schema(conn)

    conn.commit()
    conn.close()
    _dual_elo_migrated = True
    logger.info("overall_standings schema verified")


def create_user_links_table():
    """Create the user_links table for cross-source account linking."""
    conn = sqlite3.connect("elo.db")
    cur = conn.cursor()

    cur.execute("""CREATE TABLE IF NOT EXISTS user_links
                   (discord_user_id INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    source_user_id TEXT NOT NULL,
                    linked_at TEXT NOT NULL,
                    PRIMARY KEY (source, source_user_id)
                   )""")

    conn.commit()
    conn.close()


# --- Read Operations ---


def get_active_event():
    """
    Get the currently active event, if any.

    Returns:
        dict with event info or None if no active event
    """
    create_events_table()
    conn = sqlite3.connect("elo.db")
    cur = conn.cursor()

    cur.execute("""SELECT event_id, event_name, start_date, elo_mode, scheduled_end_at, rating_system
                   FROM events
                   WHERE is_active = 1
                   LIMIT 1""")
    row = cur.fetchone()
    conn.close()

    if row:
        return {
            "event_id": row[0],
            "event_name": row[1],
            "start_date": datetime.datetime.fromisoformat(row[2]),
            "elo_mode": row[3] or "player",
            "scheduled_end_at": row[4],
            "rating_system": row[5] or "elo",
        }
    return None


def set_event_scheduled_end(event_id: int, scheduled_end_at: int | None) -> None:
    """Set (or clear, with None) when an event ends by itself, as unix seconds."""
    create_events_table()
    conn = sqlite3.connect("elo.db")
    try:
        conn.execute(
            "UPDATE events SET scheduled_end_at = ? WHERE event_id = ?",
            (scheduled_end_at, event_id),
        )
        conn.commit()
    finally:
        conn.close()


def get_user_elo(user_id: int) -> int:
    """
    Get a user's current online ELO from the database (Discord bot games).

    Args:
        user_id: The Discord user ID

    Returns:
        The user's current online ELO, or 1500 if not found
    """
    migrate_to_dual_elo_system()
    conn = sqlite3.connect("elo.db")
    cur = conn.cursor()
    cur.execute("SELECT online_elo FROM overall_standings WHERE user_id=?", (user_id,))
    row = cur.fetchone()
    conn.close()
    return row[0] if row and row[0] else 1500


def get_user_event_elo(user_id: int) -> int:
    """
    Get a user's current online event ELO from the database (Discord bot games).

    Args:
        user_id: The Discord user ID

    Returns:
        The user's current online event ELO, or 1500 if not found
    """
    migrate_to_dual_elo_system()
    conn = sqlite3.connect("elo.db")
    cur = conn.cursor()
    cur.execute("SELECT online_event_elo FROM overall_standings WHERE user_id=?", (user_id,))
    row = cur.fetchone()
    conn.close()
    return row[0] if row and row[0] else 1500


def get_user_event_games(user_id: int) -> int:
    """Rated games a player has played this season (sets their event K-factor)."""
    migrate_to_dual_elo_system()
    conn = sqlite3.connect("elo.db")
    try:
        row = conn.execute(
            "SELECT online_event_games FROM overall_standings WHERE user_id=?", (user_id,)
        ).fetchone()
    finally:
        conn.close()
    return (row[0] or 0) if row else 0


def get_user_paper_elo(user_id: int) -> int:
    """
    Get a user's current paper ELO from the database (web-reported games).

    Args:
        user_id: The Discord user ID

    Returns:
        The user's current paper ELO, or 1500 if not found
    """
    migrate_to_dual_elo_system()
    conn = sqlite3.connect("elo.db")
    cur = conn.cursor()
    cur.execute("SELECT paper_elo FROM overall_standings WHERE user_id=?", (user_id,))
    row = cur.fetchone()
    conn.close()
    return row[0] if row and row[0] else 1500


def get_user_paper_event_elo(user_id: int) -> int:
    """
    Get a user's current paper event ELO from the database (web-reported games).

    Args:
        user_id: The Discord user ID

    Returns:
        The user's current paper event ELO, or 1500 if not found
    """
    migrate_to_dual_elo_system()
    conn = sqlite3.connect("elo.db")
    cur = conn.cursor()
    cur.execute("SELECT paper_event_elo FROM overall_standings WHERE user_id=?", (user_id,))
    row = cur.fetchone()
    conn.close()
    return row[0] if row and row[0] else 1500


def get_past_events():
    """
    Get a list of all past (ended) events.

    Returns:
        List of dicts with event info
    """
    create_events_table()
    conn = sqlite3.connect("elo.db")
    cur = conn.cursor()

    cur.execute("""SELECT event_id, event_name, start_date, end_date
                   FROM events
                   WHERE is_active = 0
                   ORDER BY end_date DESC""")
    rows = cur.fetchall()
    conn.close()

    return [
        {
            "event_id": row[0],
            "event_name": row[1],
            "start_date": row[2],
            "end_date": row[3],
        }
        for row in rows
    ]


def get_event_archive_standings(event_id: int):
    """
    Get archived standings for a specific event.

    Args:
        event_id: The event ID to get standings for

    Returns:
        List of tuples (rank, display_name, final_elo), best first
    """
    conn = sqlite3.connect("elo.db")
    cur = conn.cursor()

    # Events are rated on the online ladder. Older archives filled the legacy
    # final_event_elo column with max(paper, online), so prefer the online
    # columns and fall back to the legacy ones where they are NULL.
    cur.execute(
        """SELECT user_display_name, COALESCE(final_online_event_elo, final_event_elo)
                   FROM event_standings_archive
                   WHERE event_id = ?
                   ORDER BY COALESCE(final_online_event_elo, final_event_elo) DESC,
                            COALESCE(final_online_rank, final_rank) ASC
                   LIMIT 16""",
        (event_id,),
    )
    rows = cur.fetchall()
    conn.close()

    return [(rank, name, elo) for rank, (name, elo) in enumerate(rows, start=1)]


def get_top_16_user_ids():
    """
    Get the user IDs of the top 16 players by current online event ELO (Discord bot).

    Only counts players who have played at least one online event match.
    In Avatar mode a player counts once, at their best avatar entry.
    Falls back to online lifetime ELO if no active event.

    Returns:
        List of user_id integers for the top 16 players
    """
    return _top_unique_player_ids(16)


def _top_unique_player_ids(limit: int) -> list[int]:
    from services.avatar_mode import get_event_ladder, top_cut_eligible, unique_players

    migrate_to_dual_elo_system()
    active_event = get_active_event()
    if active_event:
        ladder = top_cut_eligible(get_event_ladder(active_event), active_event)
        return [entry.user_id for entry in unique_players(ladder)[:limit]]

    conn = sqlite3.connect("elo.db")
    try:
        rows = conn.execute(
            "SELECT user_id FROM overall_standings ORDER BY online_elo DESC LIMIT ?", (limit,)
        ).fetchall()
    finally:
        conn.close()
    return [row[0] for row in rows]


def get_top_8_user_ids():
    """
    Get the user IDs of the top 8 players by current online event ELO (Discord bot).

    Only counts players who have played at least one online event match.
    In Avatar mode a player counts once, at their best avatar entry.
    Falls back to online lifetime ELO if no active event.

    Returns:
        List of user_id integers for the top 8 players
    """
    return _top_unique_player_ids(8)


def get_event_participant_ids(event_start_str: str) -> set:
    """Get player IDs who have played ELO-counting matches since event start.

    Queries match_records to find all players (winners and losers) with
    ranked matches recorded after the given event start date that affected ELO.

    Args:
        event_start_str: ISO format date string for event start

    Returns:
        Set of user_id integers who have participated
    """
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()
    cur.execute(f"""
        SELECT DISTINCT player_id FROM (
            SELECT winner_id AS player_id FROM {live_matches()}
            WHERE timestamp >= ? AND {ELO_COUNTING_MATCH_FILTER}
            UNION
            SELECT losser_id AS player_id FROM {live_matches()}
            WHERE timestamp >= ? AND {ELO_COUNTING_MATCH_FILTER}
        )
    """, (event_start_str, event_start_str))
    ids = {row[0] for row in cur.fetchall()}
    conn.close()
    return ids


def has_player_played_event(user_id: int, event_start_str: str) -> bool:
    """Check if a player has played an ELO-counting match since event start.

    Args:
        user_id: The player's user ID
        event_start_str: ISO format date string for event start

    Returns:
        True if the player has at least one ELO-counting match in the event period
    """
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()
    cur.execute(
        f"""
        SELECT 1 FROM {live_matches()}
        WHERE (winner_id = ? OR losser_id = ?)
          AND timestamp >= ?
          AND {ELO_COUNTING_MATCH_FILTER}
        LIMIT 1
        """,
        (user_id, user_id, event_start_str),
    )
    result = cur.fetchone() is not None
    conn.close()
    return result


def get_event_match_count(event_start_str: str) -> int:
    """Get the number of ELO-counting matches since event start."""
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()
    cur.execute(
        f"""
        SELECT COUNT(*) FROM {live_matches()}
        WHERE timestamp >= ? AND {ELO_COUNTING_MATCH_FILTER}
        """,
        (event_start_str,),
    )
    count = cur.fetchone()[0]
    conn.close()
    return count


def get_player_event_match_count(user_id: int, event_start_str: str) -> int:
    """Get a player's number of ELO-counting matches since event start."""
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()
    cur.execute(
        f"""
        SELECT COUNT(*) FROM {live_matches()}
        WHERE (winner_id = ? OR losser_id = ?)
          AND timestamp >= ?
          AND {ELO_COUNTING_MATCH_FILTER}
        """,
        (user_id, user_id, event_start_str),
    )
    count = cur.fetchone()[0]
    conn.close()
    return count


def get_total_match_count():
    """Get the total number of matches recorded in the database."""
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()
    cur.execute(f"SELECT COUNT(*) FROM {live_matches()}")
    count = cur.fetchone()[0]
    conn.close()
    return count


def get_user_latest_deck_url(user_id: int) -> str | None:
    """Get the deck URL from the user's most recent pairing.

    Checks active_pairings (any status) ordered by most recent first,
    returning the deck URL belonging to this user.
    """
    create_active_pairings_table()
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()
    cur.execute(
        """
        SELECT player1_id, player1_deck_url, player2_deck_url
        FROM active_pairings
        WHERE (player1_id = ? OR player2_id = ?)
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (user_id, user_id),
    )
    row = cur.fetchone()
    conn.close()

    if not row:
        return None

    player1_id, p1_url, p2_url = row
    deck_url = p1_url if player1_id == user_id else p2_url

    if not deck_url or not deck_url.strip():
        return None
    return deck_url


def get_ladder_challenge_today(user_id: int) -> bool:
    """
    Check if a user has already issued a ladder challenge today.

    Args:
        user_id: The Discord user ID

    Returns:
        True if they already used their challenge today, False otherwise
    """
    create_ladder_challenge_table()
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()

    today = datetime.datetime.now().strftime("%Y-%m-%d")
    cur.execute(
        "SELECT COUNT(*) FROM ladder_challenges WHERE challenger_id = ? AND created_at LIKE ?",
        (user_id, f"{today}%"),
    )
    count = cur.fetchone()[0]
    conn.close()
    return count > 0


# --- Write Operations ---


def save_ladder_challenge(challenger_id: int, selected_opponent_id: int = None) -> int:
    """
    Save a ladder challenge to the database.

    Args:
        challenger_id: ID of the Top 16 player who issued the challenge
        selected_opponent_id: ID of the randomly selected opponent (if any)

    Returns:
        The challenge_id
    """
    create_ladder_challenge_table()
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()

    cur.execute(
        """INSERT INTO ladder_challenges (challenger_id, selected_opponent_id, status, created_at)
           VALUES (?, ?, 'open', ?)""",
        (challenger_id, selected_opponent_id, datetime.datetime.now().isoformat()),
    )

    challenge_id = cur.lastrowid
    conn.commit()
    conn.close()
    return challenge_id


def delete_ladder_challenge(challenge_id: int):
    """Delete a ladder challenge record (used when no one joins so it doesn't count as daily use)."""
    create_ladder_challenge_table()
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()
    cur.execute("DELETE FROM ladder_challenges WHERE challenge_id = ?", (challenge_id,))
    conn.commit()
    conn.close()


def reset_ladder_challenge_today(user_id: int) -> int:
    """Delete all of a user's ladder challenges from today, allowing them to issue a new one.

    Args:
        user_id: The Discord user ID

    Returns:
        Number of challenges deleted
    """
    create_ladder_challenge_table()
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()

    today = datetime.datetime.now().strftime("%Y-%m-%d")
    cur.execute(
        "DELETE FROM ladder_challenges WHERE challenger_id = ? AND created_at LIKE ?",
        (user_id, f"{today}%"),
    )
    deleted = cur.rowcount
    conn.commit()
    conn.close()
    return deleted


def complete_ladder_challenge(challenge_id: int, winner_id: int, match_id: int = None):
    """Mark a ladder challenge as completed."""
    create_ladder_challenge_table()
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()

    cur.execute(
        """UPDATE ladder_challenges SET status = 'completed', completed_at = ?, winner_id = ?, match_id = ?
           WHERE challenge_id = ?""",
        (datetime.datetime.now().isoformat(), winner_id, match_id, challenge_id),
    )

    conn.commit()
    conn.close()


def update_both_player_elos(
    winner_id: int,
    winner_display_name: str,
    new_winner_elo: int,
    new_winner_event_elo: int,
    loser_id: int,
    loser_display_name: str,
    new_loser_elo: int,
    new_loser_event_elo: int,
):
    """Update winner and loser ELO in elo.db in a single transaction.

    Handles new-player INSERT and existing-player UPDATE for both players
    without opening a second connection. Each player's season game count
    (which sets their event K-factor) goes up by one.

    Raises sqlite3.Error on failure (caller should not swallow it).
    """
    conn = sqlite3.connect("elo.db")
    cur = conn.cursor()
    try:
        for uid, name, new_elo, new_event_elo in (
            (winner_id, winner_display_name, new_winner_elo, new_winner_event_elo),
            (loser_id, loser_display_name, new_loser_elo, new_loser_event_elo),
        ):
            cur.execute("SELECT 1 FROM overall_standings WHERE user_id=?", (uid,))
            if cur.fetchone():
                cur.execute(
                    "UPDATE overall_standings "
                    "SET online_elo=?, online_event_elo=?, user_display_name=?, "
                    "online_event_games = COALESCE(online_event_games, 0) + 1 "
                    "WHERE user_id=?",
                    (new_elo, new_event_elo, name, uid),
                )
            else:
                cur.execute(
                    "INSERT INTO overall_standings "
                    "(user_id, user_display_name, online_elo, online_event_elo, online_event_games) "
                    "VALUES (?,?,?,?,1)",
                    (uid, name, new_elo, new_event_elo),
                )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def set_player_event_elo(user_id: int, user_display_name: str, elo: int) -> int | None:
    """Set a player's event ELO to a specific value.

    Inserts the player with default lifetime ELO if they don't exist yet.

    Returns:
        Previous online_event_elo value (None if player was newly created).
    """
    conn = sqlite3.connect("elo.db")
    cur = conn.cursor()

    cur.execute(
        "SELECT online_event_elo FROM overall_standings WHERE user_id = ?", (user_id,)
    )
    result = cur.fetchone()
    old_elo = result[0] if result else None

    event = glicko2_season.get_event(conn)
    if glicko2_season.is_glicko2(event):
        # Stored as an adjustment so a later season rebuild applies it again
        if not result:
            cur.execute(
                "INSERT INTO overall_standings (user_id, user_display_name, online_elo) VALUES (?, ?, 1500)",
                (user_id, user_display_name),
            )
        glicko2_season.add_adjustment(conn, event, user_id, user_display_name, elo)
    elif result:
        cur.execute(
            "UPDATE overall_standings SET online_event_elo = ?, user_display_name = ? WHERE user_id = ?",
            (elo, user_display_name, user_id),
        )
    else:
        cur.execute(
            "INSERT INTO overall_standings (user_id, user_display_name, online_elo, online_event_elo) "
            "VALUES (?, ?, 1500, ?)",
            (user_id, user_display_name, elo),
        )

    conn.commit()
    conn.close()
    return old_elo


# --- Active Pairings Operations ---


def save_pairing(
    guild_id: int,
    player1_id: int,
    player2_id: int,
    player1_deck_url: str = None,
    player2_deck_url: str = None,
    match_type: str = "ranked",
    voice: bool = False,
    player1_avatar: str = None,
    player2_avatar: str = None,
) -> int:
    """
    Save a new active pairing to the database.

    Args:
        guild_id: Discord guild/server ID
        player1_id: Discord ID of first player
        player2_id: Discord ID of second player
        player1_deck_url: Optional deck URL for player 1
        player2_deck_url: Optional deck URL for player 2
        match_type: Match type (ranked, testing, limited)
        voice: True when the pairing is a voice match
        player1_avatar / player2_avatar: Avatars locked to the match (Avatar mode)

    Returns:
        The pairing_id of the created record

    Raises:
        ValueError: If guild_id is None or invalid
        sqlite3.Error: If database operation fails
    """
    if guild_id is None:
        raise ValueError("guild_id cannot be None")

    create_active_pairings_table()

    # Use context manager for automatic commit/rollback
    try:
        with get_db_connection("match_records.db") as conn:
            cur = conn.cursor()

            cur.execute(
                """INSERT INTO active_pairings
                   (guild_id, player1_id, player2_id, player1_deck_url, player2_deck_url, created_at, status,
                    match_type, voice, player1_avatar, player2_avatar)
                   VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?)""",
                (
                    guild_id,
                    player1_id,
                    player2_id,
                    player1_deck_url,
                    player2_deck_url,
                    datetime.datetime.now().isoformat(),
                    match_type,
                    1 if voice else 0,
                    player1_avatar,
                    player2_avatar,
                ),
            )

            pairing_id = cur.lastrowid
            logger.info(
                f"Saved pairing {pairing_id}: guild={guild_id}, player1={player1_id}, player2={player2_id}, match_type={match_type}"
            )
            return pairing_id
    except sqlite3.Error as e:
        logger.error(
            f"Database error saving pairing (guild={guild_id}, p1={player1_id}, p2={player2_id}): {e}",
            exc_info=True,
        )
        raise


def get_active_pairing_for_user(guild_id: int, user_id: int) -> dict | None:
    """
    Get the active pairing for a user in a specific guild.

    Args:
        guild_id: Discord guild/server ID
        user_id: Discord ID of the user

    Returns:
        Dict with pairing info or None if no active pairing
    """
    create_active_pairings_table()
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()

    cur.execute(
        """SELECT pairing_id, guild_id, player1_id, player2_id, player1_deck_url, player2_deck_url, created_at, match_type,
                  player1_avatar, player2_avatar
           FROM active_pairings
           WHERE guild_id = ? AND (player1_id = ? OR player2_id = ?) AND status = 'active'
           ORDER BY created_at DESC
           LIMIT 1""",
        (guild_id, user_id, user_id),
    )
    row = cur.fetchone()
    conn.close()

    if row:
        return {
            "pairing_id": row[0],
            "guild_id": row[1],
            "player1_id": row[2],
            "player2_id": row[3],
            "player1_deck_url": row[4],
            "player2_deck_url": row[5],
            "created_at": row[6],
            "match_type": row[7] or "ranked",
            "player1_avatar": row[8],
            "player2_avatar": row[9],
        }
    return None


def get_pairing_by_id(guild_id: int, pairing_id: int) -> dict | None:
    """Get a pairing by its stable ID, including already reported pairings."""
    create_active_pairings_table()
    conn = sqlite3.connect("match_records.db")
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        """SELECT pairing_id, guild_id, player1_id, player2_id,
                  player1_deck_url, player2_deck_url, created_at, status, match_type, voice,
                  player1_avatar, player2_avatar
           FROM active_pairings
           WHERE guild_id = ? AND pairing_id = ?""",
        (guild_id, pairing_id),
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def get_pairing_voice(pairing_id: int) -> bool:
    """Whether a queue pairing was a voice match (False when unknown)."""
    if not pairing_id:
        return False
    create_active_pairings_table()
    conn = sqlite3.connect("match_records.db")
    try:
        row = conn.execute(
            "SELECT voice FROM active_pairings WHERE pairing_id = ?", (pairing_id,)
        ).fetchone()
    finally:
        conn.close()
    return bool(row and row[0])


# How long before a pairing a queue join still counts as "the join that led to it"
VOICE_UPGRADE_JOIN_WINDOW = datetime.timedelta(hours=6)


def _queued_voice_willing(conn, user_id, paired_at: str) -> bool:
    """Whether the player's last queue join before the pairing ticked the voice box."""
    try:
        paired = datetime.datetime.fromisoformat(paired_at)
    except (TypeError, ValueError):
        return False
    # A few seconds of slack: the join is logged around the moment of pairing
    latest = (paired + datetime.timedelta(seconds=30)).isoformat()
    earliest = (paired - VOICE_UPGRADE_JOIN_WINDOW).isoformat()
    try:
        row = conn.execute(
            """SELECT voice FROM queue_voice_joins
               WHERE user_id = ? AND joined_at <= ? AND joined_at >= ?
               ORDER BY joined_at DESC LIMIT 1""",
            (str(user_id), latest, earliest),
        ).fetchone()
    except sqlite3.OperationalError:  # queue_voice_joins not created yet
        return False
    return bool(row and row[0])


def upgrade_pairing_to_voice(pairing_id: int) -> str:
    """Mark a no-voice queue pairing as a voice game, as reported by Play Sorcery Online.

    Only ever goes no-voice -> voice, and only when at least one of the two
    players queued willing to play voice (their last queue join before the
    pairing ticked the voice box). Play Sorcery Online asks the other player
    before it reports. Also updates the match record when the result was
    recorded first, so counts (top-cut voice games, admin voice stats) follow.

    Returns one of: "updated", "already_voice", "not_found", "limited",
    "no_voice_willing_player".
    """
    if not pairing_id:
        return "not_found"
    create_active_pairings_table()
    create_db()
    conn = sqlite3.connect("match_records.db")
    try:
        row = conn.execute(
            "SELECT player1_id, player2_id, created_at, match_type, voice "
            "FROM active_pairings WHERE pairing_id = ?",
            (pairing_id,),
        ).fetchone()
        if not row:
            return "not_found"
        player1_id, player2_id, created_at, match_type, voice = row
        if (match_type or "ranked") == "limited":
            return "limited"
        if voice:
            return "already_voice"
        if not (
            _queued_voice_willing(conn, player1_id, created_at)
            or _queued_voice_willing(conn, player2_id, created_at)
        ):
            return "no_voice_willing_player"
        conn.execute("UPDATE active_pairings SET voice = 1 WHERE pairing_id = ?", (pairing_id,))
        conn.execute(
            f"UPDATE {live_matches()} SET voice = 1 "
            "WHERE pairing_id = ? AND COALESCE(match_type, 'ranked') != 'limited'",
            (pairing_id,),
        )
        conn.commit()
    finally:
        conn.close()
    logger.info("Pairing %s changed from no-voice to voice by Play Sorcery Online report", pairing_id)
    return "updated"


REPLAY_HOSTS = ("playsorceryonline.com",)


def clean_replay_url(url) -> str | None:
    """A Play Sorcery Online replay link, or None for anything else."""
    url = str(url or "").strip()
    if not url:
        return None
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    if parsed.scheme not in ("http", "https") or host not in REPLAY_HOSTS:
        return None
    return url[:500]


def set_pairing_replay(pairing_id: int, replay_url) -> bool:
    """Remember a queue pairing's Play Sorcery Online replay link.

    Also fills it in on the match record when the result was recorded
    first. Limited pairings live in their own table with their own ids, so
    callers only pass queue (active_pairings) pairings here.
    """
    replay_url = clean_replay_url(replay_url)
    if not pairing_id or not replay_url:
        return False
    create_active_pairings_table()
    create_db()
    conn = sqlite3.connect("match_records.db")
    try:
        conn.execute(
            "UPDATE active_pairings SET replay_url = ? WHERE pairing_id = ?",
            (replay_url, pairing_id),
        )
        conn.execute(
            f"UPDATE {live_matches()} SET replay_url = ? "
            "WHERE pairing_id = ? AND replay_url IS NULL "
            "AND COALESCE(match_type, 'ranked') != 'limited'",
            (replay_url, pairing_id),
        )
        conn.commit()
    finally:
        conn.close()
    return True


def get_pairing_replay(pairing_id: int) -> str | None:
    """The Play Sorcery Online replay link saved for a queue pairing, if any."""
    if not pairing_id:
        return None
    create_active_pairings_table()
    conn = sqlite3.connect("match_records.db")
    try:
        row = conn.execute(
            "SELECT replay_url FROM active_pairings WHERE pairing_id = ?", (pairing_id,)
        ).fetchone()
    finally:
        conn.close()
    return row[0] if row and row[0] else None


def set_pairing_table(pairing_id: int, table_url: str) -> bool:
    """Remember a queue pairing's Play Sorcery Online table link (shared, not a seat link)."""
    if not pairing_id or not table_url:
        return False
    create_active_pairings_table()
    with get_db_connection("match_records.db") as conn:
        conn.execute(
            "UPDATE active_pairings SET table_url = ? WHERE pairing_id = ?",
            (table_url, pairing_id),
        )
    return True


def get_pairing_table(pairing_id: int) -> str | None:
    """The Play Sorcery Online table link saved for a queue pairing, if any."""
    if not pairing_id:
        return None
    create_active_pairings_table()
    conn = sqlite3.connect("match_records.db")
    try:
        row = conn.execute(
            "SELECT table_url FROM active_pairings WHERE pairing_id = ?", (pairing_id,)
        ).fetchone()
    finally:
        conn.close()
    return row[0] if row and row[0] else None


def get_pairing_avatars(pairing_id: int) -> dict:
    """{player_id: avatar} locked to a pairing when the match was made ({} when none)."""
    if not pairing_id:
        return {}
    create_active_pairings_table()
    conn = sqlite3.connect("match_records.db")
    try:
        row = conn.execute(
            "SELECT player1_id, player1_avatar, player2_id, player2_avatar "
            "FROM active_pairings WHERE pairing_id = ?",
            (pairing_id,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return {}
    return {pid: avatar for pid, avatar in ((row[0], row[1]), (row[2], row[3])) if avatar}


def set_pairing_avatars(pairing_id: int, player1_avatar: str | None, player2_avatar: str | None) -> None:
    """Replace the avatars locked to a pairing (the match-time deck re-read runs after pairing)."""
    with get_db_connection("match_records.db") as conn:
        conn.execute(
            "UPDATE active_pairings SET player1_avatar = ?, player2_avatar = ? WHERE pairing_id = ?",
            (player1_avatar, player2_avatar, pairing_id),
        )


def get_opponent_from_pairing(guild_id: int, user_id: int) -> int | None:
    """
    Get the opponent ID from an active pairing in a specific guild.

    Args:
        guild_id: Discord guild/server ID
        user_id: Discord ID of the user

    Returns:
        The opponent's Discord ID or None if no active pairing
    """
    pairing = get_active_pairing_for_user(guild_id, user_id)
    if pairing:
        if pairing["player1_id"] == user_id:
            return pairing["player2_id"]
        return pairing["player1_id"]
    return None


def get_pairing_between_players(guild_id: int, user_id: int, opponent_id: int) -> dict | None:
    """
    Get the most recent active pairing between two specific players.

    Searches by both player IDs to find the exact pairing, ordered by
    most recent first. This handles cases where old pairings were never reported.

    Args:
        guild_id: Discord guild/server ID
        user_id: Discord ID of one player
        opponent_id: Discord ID of the other player

    Returns:
        Dict with pairing info or None if no active pairing between these players
    """
    create_active_pairings_table()
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()

    cur.execute(
        """SELECT pairing_id, guild_id, player1_id, player2_id, player1_deck_url, player2_deck_url, created_at, match_type,
                  player1_avatar, player2_avatar
           FROM active_pairings
           WHERE guild_id = ? AND status = 'active'
           AND ((player1_id = ? AND player2_id = ?) OR (player1_id = ? AND player2_id = ?))
           ORDER BY created_at DESC
           LIMIT 1""",
        (guild_id, user_id, opponent_id, opponent_id, user_id),
    )
    row = cur.fetchone()
    conn.close()

    if row:
        return {
            "pairing_id": row[0],
            "guild_id": row[1],
            "player1_id": row[2],
            "player2_id": row[3],
            "player1_deck_url": row[4],
            "player2_deck_url": row[5],
            "created_at": row[6],
            "match_type": row[7] or "ranked",
            "player1_avatar": row[8],
            "player2_avatar": row[9],
        }
    return None


def validate_pairing(guild_id: int, user_id: int, opponent_id: int) -> bool:
    """
    Validate that a user has an active pairing with a specific opponent in a guild.

    Args:
        guild_id: Discord guild/server ID
        user_id: Discord ID of the user
        opponent_id: Discord ID of the claimed opponent

    Returns:
        True if there's an active pairing between these users, False otherwise
    """
    pairing = get_active_pairing_for_user(guild_id, user_id)
    if not pairing:
        return False

    # Check if the opponent matches either player in the pairing
    players = {pairing["player1_id"], pairing["player2_id"]}
    return user_id in players and opponent_id in players


def mark_pairing_reported(guild_id: int, user_id: int, opponent_id: int, pairing_id: int = None) -> bool:
    """
    Mark a pairing as reported (match result submitted).

    When pairing_id is provided, only that specific pairing is marked.
    Otherwise falls back to marking the most recent active pairing between the two players.

    Args:
        guild_id: Discord guild/server ID
        user_id: Discord ID of one player
        opponent_id: Discord ID of the other player
        pairing_id: Optional specific pairing ID to mark

    Returns:
        True if a pairing was updated, False otherwise
    """
    create_active_pairings_table()
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()

    if pairing_id:
        cur.execute(
            """UPDATE active_pairings
               SET status = 'reported'
               WHERE pairing_id = ? AND status = 'active' AND guild_id = ?""",
            (pairing_id, guild_id),
        )
    else:
        # Fallback: mark only the most recent active pairing between these players
        cur.execute(
            """UPDATE active_pairings
               SET status = 'reported'
               WHERE pairing_id = (
                   SELECT pairing_id FROM active_pairings
                   WHERE status = 'active' AND guild_id = ?
                   AND ((player1_id = ? AND player2_id = ?) OR (player1_id = ? AND player2_id = ?))
                   ORDER BY created_at DESC LIMIT 1
               )""",
            (guild_id, user_id, opponent_id, opponent_id, user_id),
        )

    updated = cur.rowcount > 0
    conn.commit()
    conn.close()
    return updated


def create_pairing_announcements_table():
    """Create the table that remembers each pairing's LFG channel announcement."""
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS pairing_announcements
                   (pairing_id INTEGER NOT NULL,
                    match_type TEXT NOT NULL DEFAULT 'ranked',
                    channel_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (pairing_id, match_type)
                   )""")
    conn.commit()
    conn.close()


def save_pairing_announcement(pairing_id: int, match_type: str, channel_id: int, message_id: int):
    """Remember where a pairing was announced so the match id can be added once reported.

    Limited pairings live in their own table with their own ids, so the key
    includes ``match_type``.
    """
    create_pairing_announcements_table()
    with get_db_connection("match_records.db") as conn:
        conn.execute(
            """INSERT OR REPLACE INTO pairing_announcements
               (pairing_id, match_type, channel_id, message_id, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (pairing_id, match_type or "ranked", channel_id, message_id, datetime.datetime.now().isoformat()),
        )


def get_pairing_announcement(pairing_id: int, match_type: str) -> dict | None:
    """Return {channel_id, message_id} for a pairing's announcement, or None."""
    create_pairing_announcements_table()
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()
    cur.execute(
        "SELECT channel_id, message_id FROM pairing_announcements WHERE pairing_id = ? AND match_type = ?",
        (pairing_id, match_type or "ranked"),
    )
    row = cur.fetchone()
    conn.close()
    if not row:
        return None
    return {"channel_id": row[0], "message_id": row[1]}


def delete_pairing_announcement(pairing_id: int, match_type: str):
    """Forget a pairing's announcement once the match id has been written into it."""
    create_pairing_announcements_table()
    with get_db_connection("match_records.db") as conn:
        conn.execute(
            "DELETE FROM pairing_announcements WHERE pairing_id = ? AND match_type = ?",
            (pairing_id, match_type or "ranked"),
        )


def cancel_pairing(guild_id: int, user_id: int) -> bool:
    """
    Cancel an active pairing for a user in a specific guild.

    Args:
        guild_id: Discord guild/server ID
        user_id: Discord ID of the user

    Returns:
        True if a pairing was cancelled, False otherwise
    """
    create_active_pairings_table()
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()

    cur.execute(
        """UPDATE active_pairings
           SET status = 'cancelled'
           WHERE status = 'active'
           AND guild_id = ?
           AND (player1_id = ? OR player2_id = ?)""",
        (guild_id, user_id, user_id),
    )

    updated = cur.rowcount > 0
    conn.commit()
    conn.close()
    return updated


def cleanup_old_pairings(hours: int = 24):
    """
    Clean up pairings older than the specified hours.
    Marks them as 'expired' if still active.

    Args:
        hours: Number of hours after which to expire pairings
    """
    create_active_pairings_table()
    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()

    cutoff = (datetime.datetime.now() - datetime.timedelta(hours=hours)).isoformat()

    cur.execute(
        """UPDATE active_pairings
           SET status = 'expired'
           WHERE status = 'active' AND created_at < ?""",
        (cutoff,),
    )

    conn.commit()
    conn.close()
