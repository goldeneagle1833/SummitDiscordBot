"""
Migration: Create deck_builder.db tables for user-saved decks.

Run with: python migrations/create_deck_builder_tables.py
"""

import logging
import secrets
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from webapp_config import DECK_BUILDER_DB_PATH

logger = logging.getLogger(__name__)


def new_public_id() -> str:
    """12 URL-safe random characters for a deck link."""
    return secrets.token_urlsafe(9)


def create_deck_builder_tables():
    """Create all deck builder tables if they don't exist."""
    conn = sqlite3.connect(str(DECK_BUILDER_DB_PATH))
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS saved_decks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            name TEXT NOT NULL,
            source_url TEXT,
            avatar_json TEXT,
            mainboard_json TEXT NOT NULL,
            sideboard_json TEXT NOT NULL DEFAULT '[]',
            card_tags_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        )
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_saved_decks_user
        ON saved_decks(user_id)
    """)

    # Public decks show on the owner's profile Decks tab (deck builder "Public")
    cols = {row[1] for row in cursor.execute("PRAGMA table_info(saved_decks)")}
    if "is_public" not in cols:
        cursor.execute("ALTER TABLE saved_decks ADD COLUMN is_public INTEGER NOT NULL DEFAULT 0")

    # Random link id so deck URLs can't be counted through (?deck=36, 37, ...)
    if "public_id" not in cols:
        cursor.execute("ALTER TABLE saved_decks ADD COLUMN public_id TEXT")
    cursor.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_saved_decks_public_id ON saved_decks(public_id)")
    for (row_id,) in cursor.execute("SELECT id FROM saved_decks WHERE public_id IS NULL").fetchall():
        cursor.execute("UPDATE saved_decks SET public_id = ? WHERE id = ?", (new_public_id(), row_id))

    conn.commit()
    conn.close()
    logger.info("deck_builder tables ready")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    create_deck_builder_tables()
    logger.info("Migration completed.")
