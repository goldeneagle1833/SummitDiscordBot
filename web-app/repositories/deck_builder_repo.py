"""Repository for saved deck builder decks."""

import json
import sqlite3
from pathlib import Path

from webapp_config import DECK_BUILDER_DB_PATH


def _loads(raw, default):
    try:
        value = json.loads(raw) if raw else default
    except (TypeError, ValueError):
        return default
    return value if value is not None else default


def _qty(card) -> int:
    try:
        return int(card.get("quantity") or card.get("qty") or 1)
    except (TypeError, ValueError, AttributeError):
        return 0


def _summary(row: dict) -> dict:
    """Swap the raw JSON columns for an Avatar name and card counts."""
    avatar = _loads(row.pop("avatar_json", None), None)
    mainboard = _loads(row.pop("mainboard_json", None), [])
    sideboard = _loads(row.pop("sideboard_json", None), [])
    is_site = lambda c: isinstance(c, dict) and "site" in str(c.get("type") or "").lower()
    row["avatar"] = avatar.get("name") if isinstance(avatar, dict) else (avatar or None)
    row["spellbook_count"] = sum(_qty(c) for c in mainboard if isinstance(c, dict) and not is_site(c))
    row["atlas_count"] = sum(_qty(c) for c in mainboard if is_site(c))
    row["collection_count"] = sum(_qty(c) for c in sideboard if isinstance(c, dict))
    return row


class DeckBuilderRepository:
    def __init__(self, db_path: Path | str | None = None):
        self._db_path = str(db_path or DECK_BUILDER_DB_PATH)

    def _conn(self):
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def save_deck(self, user_id: str, name: str, mainboard: list, sideboard: list,
                  card_tags: dict, avatar: dict | None = None, source_url: str | None = None) -> int:
        """Save a new deck. Returns the deck id."""
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute(
            """INSERT INTO saved_decks (user_id, name, source_url, avatar_json, mainboard_json, sideboard_json, card_tags_json)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (str(user_id), name, source_url, json.dumps(avatar), json.dumps(mainboard),
             json.dumps(sideboard), json.dumps(card_tags)),
        )
        deck_id = cursor.lastrowid
        conn.commit()
        conn.close()
        return deck_id

    def update_deck(self, deck_id: int, user_id: str, name: str, mainboard: list,
                    sideboard: list, card_tags: dict, avatar: dict | None = None) -> bool:
        """Update an existing deck. Returns True if updated."""
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute(
            """UPDATE saved_decks
               SET name = ?, avatar_json = ?, mainboard_json = ?, sideboard_json = ?,
                   card_tags_json = ?, updated_at = datetime('now')
               WHERE id = ? AND user_id = ?""",
            (name, json.dumps(avatar), json.dumps(mainboard), json.dumps(sideboard),
             json.dumps(card_tags), deck_id, str(user_id)),
        )
        updated = cursor.rowcount > 0
        conn.commit()
        conn.close()
        return updated

    def list_decks(self, user_id: str, search: str | None = None) -> list[dict]:
        """List all decks for a user, optionally filtered by name search.

        Each row also carries the Avatar name and spellbook / atlas /
        collection card counts so lists (profile My decks) can show them
        without loading every deck.
        """
        conn = self._conn()
        cursor = conn.cursor()
        cols = "id, name, source_url, created_at, updated_at, avatar_json, mainboard_json, sideboard_json"
        if search:
            cursor.execute(
                f"""SELECT {cols}
                   FROM saved_decks WHERE user_id = ? AND name LIKE ?
                   ORDER BY updated_at DESC""",
                (str(user_id), f"%{search}%"),
            )
        else:
            cursor.execute(
                f"""SELECT {cols}
                   FROM saved_decks WHERE user_id = ? ORDER BY updated_at DESC""",
                (str(user_id),),
            )
        rows = [_summary(dict(r)) for r in cursor.fetchall()]
        conn.close()
        return rows

    def get_deck(self, deck_id: int, user_id: str) -> dict | None:
        """Get a single deck by id, only if owned by user_id."""
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM saved_decks WHERE id = ? AND user_id = ?", (deck_id, str(user_id)))
        row = cursor.fetchone()
        conn.close()
        if not row:
            return None
        d = dict(row)
        d["avatar"] = json.loads(d.pop("avatar_json") or "null")
        d["mainboard"] = json.loads(d.pop("mainboard_json"))
        d["sideboard"] = json.loads(d.pop("sideboard_json"))
        d["card_tags"] = json.loads(d.pop("card_tags_json"))
        return d

    def delete_deck(self, deck_id: int, user_id: str) -> bool:
        """Delete a deck. Returns True if deleted."""
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM saved_decks WHERE id = ? AND user_id = ?", (deck_id, str(user_id)))
        deleted = cursor.rowcount > 0
        conn.commit()
        conn.close()
        return deleted
