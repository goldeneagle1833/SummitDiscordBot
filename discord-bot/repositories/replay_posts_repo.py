"""Replay forum posts: which matches already have a post.

Either player (from the **Post Replay** button on their match message, or
from Play Sorcery Online through the partner API) can share a match's replay
in the replay forum channel. Each match gets at most one post
(``replay_forum_posts``); Bruce decided 2026-12-03 that no opponent check is
needed.

The table lives in match_records.db. The web app reads them for the partner
status endpoint (web-app/routes/api/partner_replay_posts.py).
"""

import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from utils.avatars import avatar_from_deck
from utils.match_tables import live_matches

logger = logging.getLogger("discord_bot")

DB_NAME = "match_records.db"
ELO_DB_NAME = "elo.db"

# The button looks for the players' match this far back when the pairing
# itself has no recorded match (same window as Give Kudos).
RECENT_MATCH_DAYS = 14


@contextmanager
def _connect(db_name=None):
    conn = sqlite3.connect(db_name or DB_NAME, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _table_exists(conn, name) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone() is not None


def create_replay_post_tables():
    with _connect() as conn:
        if _table_exists(conn, "replay_forum_posts"):
            return
        conn.execute("""
            CREATE TABLE IF NOT EXISTS replay_forum_posts (
                match_id INTEGER PRIMARY KEY,
                thread_id TEXT NOT NULL,
                thread_url TEXT,
                requested_by TEXT,
                source TEXT,
                tags TEXT,
                created_at TEXT NOT NULL
            )
        """)


# ── matches ──


def _event_name(event_id):
    if not event_id:
        return None
    try:
        with _connect(ELO_DB_NAME) as conn:
            row = conn.execute(
                "SELECT event_name FROM events WHERE event_id = ?", (int(event_id),)
            ).fetchone()
    except sqlite3.Error:
        return None
    return row["event_name"] if row else None


def _pairing_extras(conn, pairing_id):
    """(replay_url, {player_id: avatar}) saved on the queue pairing."""
    if not pairing_id or not _table_exists(conn, "active_pairings"):
        return None, {}
    cols = {r[1] for r in conn.execute("PRAGMA table_info(active_pairings)")}
    pick = [c for c in ("replay_url", "player1_id", "player1_avatar", "player2_id", "player2_avatar") if c in cols]
    if not pick:
        return None, {}
    row = conn.execute(
        f"SELECT {', '.join(pick)} FROM active_pairings WHERE pairing_id = ?", (int(pairing_id),)
    ).fetchone()
    if not row:
        return None, {}
    row = dict(row)
    avatars = {}
    for n in ("1", "2"):
        if row.get(f"player{n}_id") and row.get(f"player{n}_avatar"):
            avatars[str(row[f"player{n}_id"])] = row[f"player{n}_avatar"]
    return row.get("replay_url") or None, avatars


def find_replay_match(match_id=None, pairing_id=None, player_id=None, opponent_id=None):
    """One recorded match with what a replay post needs, or None.

    Found by ``match_id``; else by ``pairing_id`` (and the two players when
    given); else the two players' newest match in the last RECENT_MATCH_DAYS.
    Returns match_id, match_type, timestamp, event_name, replay_url,
    winner/loser id + name + avatar (ids as strings). Never deck data.
    """
    table = live_matches()
    with _connect() as conn:
        if not _table_exists(conn, table):
            return None
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        optional = {
            "match_type": "match_type", "replay_url": "replay_url", "pairing_id": "pairing_id",
            "winner_avatar": "winner_avatar", "loser_avatar": "loser_avatar", "event_id": "event_id",
            # Read only to name each side's Avatar when the row has none
            # (Casual games, or any game while no season is running, keep
            # no Avatar columns). Dropped before returning: never deck data.
            "json_deck_data_winner": "_winner_deck", "json_deck_data_loser": "_loser_deck",
        }
        # Production's match_records predates match_id: the id is the rowid.
        select = [
            "rowid AS match_id", "CAST(winner_id AS TEXT) AS winner_id",
            "CAST(losser_id AS TEXT) AS loser_id", "winner_display_name",
            "losser_display_name AS loser_display_name", "timestamp",
        ]
        select += [f"{c} AS {alias}" for c, alias in optional.items() if c in cols]
        players_where = (
            "((CAST(winner_id AS TEXT) = :a AND CAST(losser_id AS TEXT) = :b)"
            " OR (CAST(winner_id AS TEXT) = :b AND CAST(losser_id AS TEXT) = :a))"
        )
        params = {"a": str(player_id or ""), "b": str(opponent_id or "")}
        row = None
        if match_id:
            row = conn.execute(
                f"SELECT {', '.join(select)} FROM {table} WHERE rowid = :id",
                {**params, "id": int(match_id)},
            ).fetchone()
        elif pairing_id and "pairing_id" in cols:
            where = "pairing_id = :pairing"
            if player_id and opponent_id:
                where += f" AND {players_where}"
            row = conn.execute(
                f"SELECT {', '.join(select)} FROM {table} WHERE {where} ORDER BY rowid DESC LIMIT 1",
                {**params, "pairing": int(pairing_id)},
            ).fetchone()
        if row is None and not match_id and player_id and opponent_id:
            since = (datetime.now(timezone.utc) - timedelta(days=RECENT_MATCH_DAYS)).strftime("%Y-%m-%d")
            row = conn.execute(
                f"SELECT {', '.join(select)} FROM {table} WHERE {players_where} AND timestamp >= :since "
                "ORDER BY rowid DESC LIMIT 1",
                {**params, "since": since},
            ).fetchone()
        if row is None:
            return None
        match = dict(row)
        pairing_replay, pairing_avatars = _pairing_extras(conn, match.get("pairing_id") or pairing_id)
    match.setdefault("match_type", None)
    match["match_type"] = match["match_type"] or "ranked"
    match["replay_url"] = match.get("replay_url") or pairing_replay
    match["winner_avatar"] = match.get("winner_avatar") or pairing_avatars.get(match["winner_id"])
    match["loser_avatar"] = match.get("loser_avatar") or pairing_avatars.get(match["loser_id"])
    for side in ("winner", "loser"):
        deck = match.pop(f"_{side}_deck", None)
        if not match[f"{side}_avatar"]:
            match[f"{side}_avatar"] = avatar_from_deck(deck)
    match["event_name"] = _event_name(match.pop("event_id", None))
    return match


# ── posts ──


def get_replay_post(match_id):
    create_replay_post_tables()
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM replay_forum_posts WHERE match_id = ?", (int(match_id),)
        ).fetchone()
    return dict(row) if row else None


def save_replay_post(match_id, thread_id, thread_url, *, requested_by=None, source=None, tags=()):
    create_replay_post_tables()
    with _connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO replay_forum_posts "
            "(match_id, thread_id, thread_url, requested_by, source, tags, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (int(match_id), str(thread_id), thread_url,
             str(requested_by) if requested_by else None,
             source, json.dumps(list(tags)), _now()),
        )


def delete_replay_post(match_id):
    """Forget a post (its thread was deleted in Discord) so it can be posted again."""
    create_replay_post_tables()
    with _connect() as conn:
        conn.execute("DELETE FROM replay_forum_posts WHERE match_id = ?", (int(match_id),))
