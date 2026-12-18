"""Repository for saved deck builder decks."""

import json
import secrets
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


def _link_id(row: dict) -> None:
    """Show the random link id as the deck's id; the row number stays internal."""
    public_id = row.pop("public_id", None)
    if public_id:
        row["id"] = public_id


def _summary(row: dict) -> dict:
    """Swap the raw JSON columns for an Avatar name and card counts."""
    _link_id(row)
    avatar = _loads(row.pop("avatar_json", None), None)
    mainboard = _loads(row.pop("mainboard_json", None), [])
    sideboard = _loads(row.pop("sideboard_json", None), [])
    is_site = lambda c: isinstance(c, dict) and "site" in str(c.get("type") or "").lower()
    row["avatar"] = avatar.get("name") if isinstance(avatar, dict) else (avatar or None)
    row["spellbook_count"] = sum(_qty(c) for c in mainboard if isinstance(c, dict) and not is_site(c))
    row["atlas_count"] = sum(_qty(c) for c in mainboard if is_site(c))
    row["collection_count"] = sum(_qty(c) for c in sideboard if isinstance(c, dict))
    row["is_public"] = bool(row.get("is_public"))
    return row


def _full(d: dict) -> dict:
    _link_id(d)
    d["avatar"] = _loads(d.pop("avatar_json", None), None)
    d["mainboard"] = _loads(d.pop("mainboard_json", None), [])
    d["sideboard"] = _loads(d.pop("sideboard_json", None), [])
    d["card_tags"] = _loads(d.pop("card_tags_json", None), {})
    d["is_public"] = bool(d.get("is_public"))
    return d


class DeckBuilderRepository:
    def __init__(self, db_path: Path | str | None = None):
        self._db_path = str(db_path or DECK_BUILDER_DB_PATH)

    def _conn(self):
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _has_public(self, conn) -> bool:
        return any(row[1] == "is_public" for row in conn.execute("PRAGMA table_info(saved_decks)"))

    def _has_link_id(self, conn) -> bool:
        return any(row[1] == "public_id" for row in conn.execute("PRAGMA table_info(saved_decks)"))

    def _row_id(self, conn, key, user_id: str | None = None) -> int | None:
        """Internal row number for a deck link id.

        Old numeric links (?deck=36) still work, but only for the deck's
        owner (user_id given), so row numbers can't be used to browse decks.
        """
        key = str(key or "").strip()
        if not key:
            return None
        if self._has_link_id(conn):
            row = conn.execute("SELECT id, user_id FROM saved_decks WHERE public_id = ?", (key,)).fetchone()
            if row and (user_id is None or row["user_id"] == str(user_id)):
                return row["id"]
        if key.isdigit() and user_id is not None:
            row = conn.execute("SELECT id FROM saved_decks WHERE id = ? AND user_id = ?",
                               (int(key), str(user_id))).fetchone()
            if row:
                return row["id"]
        return None

    def save_deck(self, user_id: str, name: str, mainboard: list, sideboard: list,
                  card_tags: dict, avatar: dict | None = None, source_url: str | None = None,
                  is_public: bool | None = None):
        """Save a new deck. Returns its link id (row number on old tables)."""
        conn = self._conn()
        cursor = conn.cursor()
        values = (str(user_id), name, source_url, json.dumps(avatar), json.dumps(mainboard),
                  json.dumps(sideboard), json.dumps(card_tags))
        if is_public is not None and self._has_public(conn):
            cursor.execute(
                """INSERT INTO saved_decks (user_id, name, source_url, avatar_json, mainboard_json, sideboard_json,
                                           card_tags_json, is_public)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                values + (1 if is_public else 0,),
            )
        else:
            cursor.execute(
                """INSERT INTO saved_decks (user_id, name, source_url, avatar_json, mainboard_json, sideboard_json, card_tags_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                values,
            )
        deck_id = cursor.lastrowid
        if self._has_link_id(conn):
            link_id = secrets.token_urlsafe(9)
            cursor.execute("UPDATE saved_decks SET public_id = ? WHERE id = ?", (link_id, deck_id))
            deck_id = link_id
        conn.commit()
        conn.close()
        return deck_id

    def update_deck(self, deck_id, user_id: str, name: str, mainboard: list,
                    sideboard: list, card_tags: dict, avatar: dict | None = None,
                    is_public: bool | None = None) -> bool:
        """Update an existing deck. Returns True if updated."""
        conn = self._conn()
        deck_id = self._row_id(conn, deck_id, user_id)
        if deck_id is None:
            conn.close()
            return False
        cursor = conn.cursor()
        if is_public is not None and self._has_public(conn):
            cursor.execute("UPDATE saved_decks SET is_public = ? WHERE id = ? AND user_id = ?",
                           (1 if is_public else 0, deck_id, str(user_id)))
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
        if self._has_public(conn):
            cols += ", is_public"
        if self._has_link_id(conn):
            cols += ", public_id"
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

    def list_public_decks(self, user_ids) -> list[dict]:
        """Public decks of one player (any of their id forms), newest first."""
        ids = [str(u) for u in user_ids if str(u)]
        if not ids:
            return []
        conn = self._conn()
        if not self._has_public(conn):
            conn.close()
            return []
        marks = ",".join("?" * len(ids))
        link = ", public_id" if self._has_link_id(conn) else ""
        rows = conn.execute(
            f"""SELECT id, name, source_url, created_at, updated_at, avatar_json, mainboard_json,
                       sideboard_json, is_public{link}
                FROM saved_decks WHERE is_public = 1 AND user_id IN ({marks})
                ORDER BY updated_at DESC""",
            ids,
        ).fetchall()
        conn.close()
        return [_summary(dict(r)) for r in rows]

    def get_any_deck(self, deck_id, viewer_id: str | None = None) -> dict | None:
        """A deck by link id with its owner, whoever owns it (callers check is_public / owner).

        An old numeric id only finds the deck when viewer_id owns it.
        """
        conn = self._conn()
        row_id = self._row_id(conn, deck_id)
        if row_id is None and viewer_id is not None:
            row_id = self._row_id(conn, deck_id, viewer_id)
        row = conn.execute("SELECT * FROM saved_decks WHERE id = ?", (row_id,)).fetchone() if row_id else None
        conn.close()
        return _full(dict(row)) if row else None

    def get_deck(self, deck_id, user_id: str) -> dict | None:
        """Get a single deck by id, only if owned by user_id."""
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM saved_decks WHERE id = ? AND user_id = ?",
                       (self._row_id(conn, deck_id, user_id), str(user_id)))
        row = cursor.fetchone()
        conn.close()
        if not row:
            return None
        return _full(dict(row))

    def set_public(self, deck_id, user_id: str, is_public: bool) -> bool:
        """Switch a deck between Public and Private without touching its cards."""
        conn = self._conn()
        deck_id = self._row_id(conn, deck_id, user_id)
        if deck_id is None or not self._has_public(conn):
            conn.close()
            return False
        cur = conn.execute("UPDATE saved_decks SET is_public = ? WHERE id = ? AND user_id = ?",
                           (1 if is_public else 0, deck_id, str(user_id)))
        changed = cur.rowcount > 0
        conn.commit()
        conn.close()
        return changed

    def delete_deck(self, deck_id, user_id: str) -> bool:
        """Delete a deck. Returns True if deleted."""
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM saved_decks WHERE id = ? AND user_id = ?",
                       (self._row_id(conn, deck_id, user_id), str(user_id)))
        deleted = cursor.rowcount > 0
        conn.commit()
        conn.close()
        return deleted

    def usage_rows(self) -> list[dict]:
        """Every saved deck as counts only (admin Deck Builder Usage page).

        Owner, created / updated day, public flag, Avatar name and card count;
        never the card list itself.
        """
        conn = self._conn()
        try:
            public = "is_public" if self._has_public(conn) else "0 AS is_public"
            rows = conn.execute(
                f"""SELECT user_id, substr(created_at, 1, 10) AS created, substr(updated_at, 1, 10) AS updated,
                           {public}, avatar_json, mainboard_json, sideboard_json FROM saved_decks"""
            ).fetchall()
        except sqlite3.Error:
            return []
        finally:
            conn.close()
        out = []
        for r in rows:
            d = dict(r)
            avatar = _loads(d.pop("avatar_json", None), None)
            main = _loads(d.pop("mainboard_json", None), [])
            side = _loads(d.pop("sideboard_json", None), [])
            d["avatar"] = avatar.get("name") if isinstance(avatar, dict) else None
            d["cards"] = sum(_qty(c) for c in list(main) + list(side) if isinstance(c, dict))
            d["is_public"] = bool(d.get("is_public"))
            out.append(d)
        return out
