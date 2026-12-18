"""Create decks.db and give every match table winner_deck_id / loser_deck_id.

Each deck list is stored once in decks.db (see services/deck_store.py) and a
game points at it by id. ADD COLUMN only changes the table definition, so
this is instant even on the big archive table, and safe to re-run. Existing
games get their ids from scripts/backfill_deck_ids.py, run by hand.
"""
import logging
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from services import deck_store
from webapp_config import MATCH_RECORDS_DB_PATH

logger = logging.getLogger(__name__)


def migrate(db_path=None):
    db_path = str(db_path or MATCH_RECORDS_DB_PATH)
    conn = sqlite3.connect(db_path, timeout=30)
    try:
        deck_store.add_id_columns(conn)
        conn.commit()
    finally:
        conn.close()
    deck_store.connect(deck_store.decks_db_path(db_path)).close()


if __name__ == "__main__":
    migrate()
    print("deck id columns added; decks.db ready")
