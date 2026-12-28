"""
Migration: Create explorer.db tables for Explorer Series host applications.

Covers the public "apply to host an Explorer event" form, the per-admin
scoring used to review applicants, and reviewer comments.

Run with: python migrations/create_explorer_application_tables.py
"""

import logging
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import webapp_config

logger = logging.getLogger(__name__)


def create_explorer_application_tables(db_path=None):
    """Create the Explorer application tables if they don't exist."""
    # Resolved at call time so tests can point webapp_config at a temp DB.
    path = db_path or webapp_config.EXPLORER_DB_PATH
    conn = sqlite3.connect(str(path))
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS explorer_applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            -- Applicant identity. discord_user_id is the verified session user
            -- for real applications, and NULL for candidates an admin added by
            -- hand before the person has applied.
            discord_user_id TEXT,
            discord_handle TEXT,
            first_name TEXT,
            last_name TEXT,
            email TEXT,

            -- Location, geocoded once on submission for the review map.
            city TEXT,
            state TEXT,
            country TEXT,
            latitude REAL,
            longitude REAL,
            geocoded_at TEXT,

            -- Venue
            lgs_name TEXT,
            lgs_url TEXT,
            lgs_confirmed TEXT,

            -- Application answers
            expected_attendance TEXT,
            proposed_dates TEXT,
            events_run TEXT,
            events_run_count INTEGER,
            avg_headcount TEXT,
            motivation TEXT,
            read_navigator_role INTEGER DEFAULT 0,
            reference_contact TEXT,
            anything_else TEXT,
            referral TEXT,

            -- Review workflow
            status TEXT NOT NULL DEFAULT 'pending',
            source TEXT NOT NULL DEFAULT 'application',
            created_by TEXT,
            submitted_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        )
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_explorer_applications_status
        ON explorer_applications (status)
    """)

    # One person may submit several applications (e.g. for different stores),
    # so this index is no longer unique. Drop the old unique one if present.
    cursor.execute("DROP INDEX IF EXISTS idx_explorer_applications_user")
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_explorer_applications_user_id
        ON explorer_applications (discord_user_id)
        WHERE discord_user_id IS NOT NULL
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS explorer_application_votes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            application_id INTEGER NOT NULL
                REFERENCES explorer_applications(id) ON DELETE CASCADE,
            voter_user_id TEXT NOT NULL,
            voter_name TEXT,
            enthusiasm INTEGER,
            track_record INTEGER,
            local_activity INTEGER,
            updated_at TEXT DEFAULT (datetime('now')),
            UNIQUE (application_id, voter_user_id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS explorer_application_comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            application_id INTEGER NOT NULL
                REFERENCES explorer_applications(id) ON DELETE CASCADE,
            author_user_id TEXT NOT NULL,
            author_name TEXT,
            body TEXT NOT NULL,
            created_at TEXT DEFAULT (datetime('now'))
        )
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_explorer_application_comments_app
        ON explorer_application_comments (application_id)
    """)

    # Local game store attendance, looked up from the applicant's sorcerytcg.com
    # store link. Added after the table shipped, so ensure them here.
    lgs_columns = {
        "lgs_store_name": "TEXT",
        "lgs_median_players": "INTEGER",
        "lgs_event_count": "INTEGER",
        "lgs_history": "TEXT",
        "lgs_checked_at": "TEXT",
        "lgs_lookup_error": "TEXT",
        # Suggested 1-5 Local activity score worked out from the median above.
        "lgs_activity_score": "INTEGER",
        # The decision the applicant has been told about. Status changes stay
        # internal to the Council until an admin publishes them.
        "published_status": "TEXT",
        "published_at": "TEXT",
        # Free-text note beside the date pickers ("flexible", "any weekend in
        # June"). Older applications put everything in proposed_dates.
        "proposed_dates_notes": "TEXT",
        # The approved Navigator's sorcerytcg.com event page and its date,
        # shown on the public Explorer Series map and calendar.
        "event_url": "TEXT",
        "event_date": "TEXT",
        "event_link_updated_at": "TEXT",
        # Where the store is, so its pin sits on the shop and not the town
        # centre. store_address is typed by the applicant; the lgs_* ones come
        # from the store's sorcerytcg.com page.
        "store_address": "TEXT",
        "lgs_address": "TEXT",
        "lgs_latitude": "REAL",
        "lgs_longitude": "REAL",
        # The event's final date, set by an Explorer admin only. Kept apart
        # from the dates the applicant proposed and the Navigator's own
        # event_date, and never editable by the Navigator.
        "confirmed_date": "TEXT",
        "confirmed_date_set_at": "TEXT",
        "confirmed_date_set_by": "TEXT",
    }
    # The $10-per-player fee a Navigator pays the Explorer Series LLC after
    # their event. One row per application; the amount is worked out from the
    # imported results and saved when the Navigator starts paying.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS explorer_fee_payments (
            application_id INTEGER PRIMARY KEY REFERENCES explorer_applications(id),
            cardeio_event_id TEXT,
            player_count INTEGER,
            amount_cents INTEGER,
            status TEXT NOT NULL DEFAULT 'unpaid',
            stripe_session_id TEXT,
            paid_at TEXT,
            confirmed_at TEXT,
            confirmed_by TEXT,
            note TEXT,
            reminders_sent INTEGER NOT NULL DEFAULT 0,
            last_reminder_on TEXT,
            checkers_told_at TEXT,
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        )
    """)

    cursor.execute("PRAGMA table_info(explorer_applications)")
    existing = {row[1] for row in cursor.fetchall()}
    for column, column_type in lgs_columns.items():
        if column not in existing:
            cursor.execute(
                f"ALTER TABLE explorer_applications ADD COLUMN {column} {column_type}"
            )
            logger.info("Added %s to explorer_applications", column)

    # Stores checked before the suggested score existed: work it out from the
    # median we already saved, so nobody has to re-check every store.
    from services.lgs_attendance import activity_score
    rows = cursor.execute(
        """SELECT id, lgs_median_players FROM explorer_applications
           WHERE lgs_activity_score IS NULL AND lgs_median_players IS NOT NULL"""
    ).fetchall()
    for application_id, median in rows:
        score = activity_score(median)
        if score is not None:
            cursor.execute(
                "UPDATE explorer_applications SET lgs_activity_score = ? WHERE id = ?",
                (score, application_id),
            )

    # Each application's preferred event dates as structured rows, read from
    # the free-text answer (source 'parser') or the apply form's date pickers
    # ('applicant'), or set by a Council member ('admin'). Feeds the events
    # calendar. The applicant's proposed_dates text is never changed.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS explorer_application_dates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            application_id INTEGER NOT NULL
                REFERENCES explorer_applications(id) ON DELETE CASCADE,
            choice_rank INTEGER NOT NULL,
            start_date TEXT,
            end_date TEXT,
            precision TEXT NOT NULL,
            confidence TEXT NOT NULL,
            raw_text TEXT,
            source TEXT NOT NULL DEFAULT 'parser',
            confirmed_by TEXT,
            confirmed_at TEXT,
            created_at TEXT DEFAULT (datetime('now'))
        )
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_explorer_application_dates_app
        ON explorer_application_dates (application_id)
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_explorer_application_dates_start
        ON explorer_application_dates (start_date)
    """)

    conn.commit()
    conn.close()
    logger.info("Explorer application tables ensured at %s", path)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    create_explorer_application_tables()
    print("Explorer application tables created.")
