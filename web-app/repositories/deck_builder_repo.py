"""Repository for saved deck builder decks."""

import json
import secrets
import sqlite3
from pathlib import Path

from webapp_config import DECK_BUILDER_DB_PATH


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
        """List all decks for a user, optionally filtered by name search."""
        conn = self._conn()
        cursor = conn.cursor()
        if search:
            cursor.execute(
                """SELECT id, name, source_url, share_token, show_on_profile, created_at, updated_at
                   FROM saved_decks WHERE user_id = ? AND name LIKE ?
                   ORDER BY updated_at DESC""",
                (str(user_id), f"%{search}%"),
            )
        else:
            cursor.execute(
                """SELECT id, name, source_url, share_token, show_on_profile, created_at, updated_at
                   FROM saved_decks WHERE user_id = ? ORDER BY updated_at DESC""",
                (str(user_id),),
            )
        rows = [dict(r) for r in cursor.fetchall()]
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

    # -- Share links (deck_builder pilot) ---------------------------------

    def set_share_token(self, deck_id: int, user_id: str, enabled: bool) -> str | None | bool:
        """Turn a deck's share link on (returns the token, reusing an existing
        one) or off (returns None). Returns False when the deck is not the
        user's."""
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT share_token FROM saved_decks WHERE id = ? AND user_id = ?",
                (deck_id, str(user_id)),
            ).fetchone()
            if not row:
                return False
            token = None
            if enabled:
                token = row["share_token"] or secrets.token_urlsafe(9)
                conn.execute(
                    "UPDATE saved_decks SET share_token = ? WHERE id = ? AND user_id = ?",
                    (token, deck_id, str(user_id)),
                )
            else:
                # No link means visitors can't open it, so it leaves the profile too
                conn.execute(
                    "UPDATE saved_decks SET share_token = NULL, show_on_profile = 0 WHERE id = ? AND user_id = ?",
                    (deck_id, str(user_id)),
                )
            conn.commit()
            return token
        finally:
            conn.close()

    def get_shared_deck(self, token: str) -> dict | None:
        """A deck by its share token, without the owner's id."""
        if not token:
            return None
        conn = self._conn()
        try:
            row = conn.execute(
                """SELECT name, avatar_json, mainboard_json, sideboard_json,
                          card_tags_json, updated_at
                   FROM saved_decks WHERE share_token = ?""",
                (token,),
            ).fetchone()
        finally:
            conn.close()
        if not row:
            return None
        d = dict(row)
        return {
            "name": d["name"],
            "avatar": json.loads(d["avatar_json"] or "null"),
            "mainboard": json.loads(d["mainboard_json"]),
            "sideboard": json.loads(d["sideboard_json"]),
            "card_tags": json.loads(d["card_tags_json"] or "{}"),
            "updated_at": d["updated_at"],
        }

    # -- Decks tab on player profiles (deck_builder pilot) -----------------

    def set_show_on_profile(self, deck_id: int, user_id: str, enabled: bool) -> dict | bool:
        """Show or hide a deck on its owner's profile. Showing it makes sure it
        has a share token (visitors open it with that). False when the deck is
        not the user's."""
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT share_token FROM saved_decks WHERE id = ? AND user_id = ?",
                (deck_id, str(user_id)),
            ).fetchone()
            if not row:
                return False
            token = row["share_token"]
            if enabled and not token:
                token = secrets.token_urlsafe(9)
            conn.execute(
                "UPDATE saved_decks SET show_on_profile = ?, share_token = ? WHERE id = ? AND user_id = ?",
                (1 if enabled else 0, token, deck_id, str(user_id)),
            )
            conn.commit()
            return {"show_on_profile": bool(enabled), "share_token": token}
        finally:
            conn.close()

    def list_profile_decks(self, user_ids: list[str], include_hidden: bool) -> list[dict]:
        """Decks for a profile's Decks tab: a summary per deck, newest first.
        Visitors (include_hidden False) get only decks shown on the profile."""
        ids = [str(u) for u in user_ids if u]
        if not ids:
            return []
        marks = ",".join("?" for _ in ids)
        where = f"user_id IN ({marks})" + ("" if include_hidden else " AND show_on_profile = 1 AND share_token IS NOT NULL")
        conn = self._conn()
        try:
            rows = conn.execute(
                f"""SELECT id, name, avatar_json, mainboard_json, sideboard_json, share_token,
                           show_on_profile, updated_at
                    FROM saved_decks WHERE {where} ORDER BY updated_at DESC LIMIT 100""",
                ids,
            ).fetchall()
        finally:
            conn.close()
        out = []
        for r in rows:
            try:
                avatar = json.loads(r["avatar_json"] or "null") or {}
                main = json.loads(r["mainboard_json"] or "[]")
                side = json.loads(r["sideboard_json"] or "[]")
            except ValueError:
                continue
            qty = lambda c: int(c.get("quantity") or 1) if isinstance(c, dict) else 0
            atlas = sum(qty(c) for c in main if "site" in str((c or {}).get("type", "")).lower())
            elements = set()
            for c in main:
                for e in str((c or {}).get("elements") or "").split(","):
                    e = e.strip()
                    if e and e != "None":
                        elements.add(e)
            item = {
                "id": r["id"],
                "name": r["name"],
                "avatar": {"name": avatar.get("name"), "image": avatar.get("image")} if avatar.get("name") else None,
                "spellbook": sum(qty(c) for c in main) - atlas,
                "atlas": atlas,
                "collection": sum(qty(c) for c in side),
                "elements": sorted(elements),
                "updated_at": r["updated_at"],
                "share_token": r["share_token"] if (include_hidden or r["show_on_profile"]) else None,
            }
            if include_hidden:
                item["show_on_profile"] = bool(r["show_on_profile"])
            out.append(item)
        return out
