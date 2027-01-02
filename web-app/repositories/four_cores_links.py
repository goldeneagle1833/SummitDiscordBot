"""Four Cores accounts players linked to their Summit profile.

One table in match_records.db, four_cores_links, one row per Summit player:
the Four Cores account (id + username), the per-player token Four Cores
issued when the player pressed Allow, and the last copy of their deck list
(with its ETag) so pages read our copy instead of calling Four Cores.

four_cores_shown_decks lists the decks a player chose to show on their
profile's Decks tab.

four_cores_prompt_dismissed remembers players who closed the "Link your
Four Cores account" bar on their profile, so it never comes back. Visitors see only those (and only while the deck is
public on Four Cores); everything else stays visible to the owner alone.

The token only reads and edits that player's Four Cores decks, and the
player can revoke it from Four Cores (Profile Settings > Linked Apps) or by
unlinking on Summit, which deletes the row.
"""

import datetime
import json
import sqlite3
from pathlib import Path

from webapp_config import MATCH_RECORDS_DB_PATH


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


class FourCoresLinkRepository:
    def __init__(self, db_path: Path | str | None = None):
        self._db_path = str(db_path or MATCH_RECORDS_DB_PATH)
        self._ensure_table()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_table(self):
        conn = self._get_connection()
        try:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS four_cores_links (
                    user_id TEXT PRIMARY KEY,
                    fc_user_id TEXT,
                    fc_username TEXT,
                    token TEXT NOT NULL,
                    linked_at TEXT NOT NULL,
                    decks_json TEXT,
                    decks_etag TEXT,
                    decks_fetched_at TEXT
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS four_cores_shown_decks (
                    user_id TEXT NOT NULL,
                    deck_id TEXT NOT NULL,
                    shown_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, deck_id)
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS four_cores_prompt_dismissed (
                    user_id TEXT PRIMARY KEY,
                    dismissed_at TEXT NOT NULL
                )
            """)
            conn.commit()
        finally:
            conn.close()

    def find_any(self, user_ids) -> dict | None:
        """The link saved under any of one player's ids (Discord, google_<id>, number)."""
        ids = [str(i) for i in user_ids if str(i or "").strip()]
        if not ids:
            return None
        conn = self._get_connection()
        try:
            row = conn.execute(
                f"SELECT * FROM four_cores_links WHERE user_id IN ({','.join('?' * len(ids))})"
                " ORDER BY linked_at DESC LIMIT 1",
                ids,
            ).fetchone()
        finally:
            conn.close()
        return dict(row) if row else None

    def shown_ids(self, user_id: str) -> set[str]:
        conn = self._get_connection()
        try:
            rows = conn.execute("SELECT deck_id FROM four_cores_shown_decks WHERE user_id = ?",
                                (str(user_id),)).fetchall()
        finally:
            conn.close()
        return {r[0] for r in rows}

    def set_shown(self, user_id: str, deck_id: str, shown: bool) -> None:
        conn = self._get_connection()
        try:
            if shown:
                conn.execute("INSERT OR IGNORE INTO four_cores_shown_decks (user_id, deck_id, shown_at)"
                             " VALUES (?, ?, ?)", (str(user_id), str(deck_id), _now()))
            else:
                conn.execute("DELETE FROM four_cores_shown_decks WHERE user_id = ? AND deck_id = ?",
                             (str(user_id), str(deck_id)))
            conn.commit()
        finally:
            conn.close()

    def find_by_fc_user(self, fc_user_id: str) -> dict | None:
        """The Summit login linked to this Four Cores user, if any."""
        conn = self._get_connection()
        try:
            row = conn.execute(
                "SELECT * FROM four_cores_links WHERE fc_user_id = ? ORDER BY linked_at DESC LIMIT 1",
                (str(fc_user_id),),
            ).fetchone()
        finally:
            conn.close()
        return dict(row) if row else None

    def get(self, user_id: str) -> dict | None:
        conn = self._get_connection()
        try:
            row = conn.execute("SELECT * FROM four_cores_links WHERE user_id = ?", (str(user_id),)).fetchone()
        finally:
            conn.close()
        return dict(row) if row else None

    def save_link(self, user_id: str, token: str, fc_user_id: str | None, fc_username: str | None) -> None:
        """A new link replaces any earlier one (and its cached decks)."""
        conn = self._get_connection()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO four_cores_links"
                " (user_id, fc_user_id, fc_username, token, linked_at, decks_json, decks_etag, decks_fetched_at)"
                " VALUES (?, ?, ?, ?, ?, NULL, NULL, NULL)",
                (str(user_id), fc_user_id, fc_username, token, _now()),
            )
            conn.commit()
        finally:
            conn.close()

    def save_decks(self, user_id: str, decks: list | None, etag: str | None) -> None:
        """decks=None keeps the saved list (a 304) and only stamps the time."""
        conn = self._get_connection()
        try:
            if decks is None:
                conn.execute("UPDATE four_cores_links SET decks_fetched_at = ? WHERE user_id = ?",
                             (_now(), str(user_id)))
            else:
                conn.execute(
                    "UPDATE four_cores_links SET decks_json = ?, decks_etag = ?, decks_fetched_at = ?"
                    " WHERE user_id = ?",
                    (json.dumps(decks), etag, _now(), str(user_id)),
                )
            conn.commit()
        finally:
            conn.close()

    def delete(self, user_id: str) -> bool:
        conn = self._get_connection()
        try:
            cur = conn.execute("DELETE FROM four_cores_links WHERE user_id = ?", (str(user_id),))
            conn.execute("DELETE FROM four_cores_shown_decks WHERE user_id = ?", (str(user_id),))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()

    def prompt_dismissed(self, user_id: str) -> bool:
        conn = self._get_connection()
        try:
            row = conn.execute("SELECT 1 FROM four_cores_prompt_dismissed WHERE user_id = ?",
                               (str(user_id),)).fetchone()
        finally:
            conn.close()
        return row is not None

    def dismiss_prompt(self, user_id: str) -> None:
        conn = self._get_connection()
        try:
            conn.execute("INSERT OR IGNORE INTO four_cores_prompt_dismissed (user_id, dismissed_at) VALUES (?, ?)",
                         (str(user_id), _now()))
            conn.commit()
        finally:
            conn.close()
