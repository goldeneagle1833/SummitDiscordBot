"""Which elements color a player's picture ring when they picked none.

Order (Bruce, 2026-11-29): the elements the player picked (Profile theme),
else the elements of their featured deck, else the element combination they
played most in their last five reported games with a deck (a tie goes to the
newest game's combination).

On the avatar leaderboard each row is one player + avatar, and that row's
ring shows what they played most in their last five games with that avatar
(falling back to the player's own ring when none of those had a deck).

Only element names leave this module (never a deck list or link), the same
avatar-and-elements rule as the profile's match history. Everything is read
from Summit's own match tables (live + archive). The build takes a few
seconds on a big database, so it is cached for ten minutes and, after the
first one, rebuilt in the background while the old copy is served.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections import Counter

import webapp_config
from services.public_match_history import deck_info
from utils.match_tables import live_matches

RECENT_GAMES = 5
CACHE_SECONDS = 600
ARCHIVE_TABLE = "match_records_archive"

_cache: dict = {"at": float("-inf"), "data": ({}, {}), "refreshing": False}
_lock = threading.Lock()


def clear_cache() -> None:
    with _lock:
        _cache["at"] = float("-inf")
        _cache["data"] = ({}, {})
        _cache["refreshing"] = False


def most_played(element_lists) -> list[str]:
    """The most common combination in ``element_lists`` (newest first); ties go to the newest."""
    combos = [tuple(e) for e in element_lists if e]
    if not combos:
        return []
    counts = Counter(combos)
    best = max(counts.values())
    for combo in combos:  # newest first, so the first one with the top count wins a tie
        if counts[combo] == best:
            return list(combo)
    return []


def _sides(conn, table: str) -> list[str]:
    """One SELECT per side of the table: who, when, which avatar, and where the deck is (not the deck)."""
    cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    parts = []
    for pid, deck, avatar in (
        ("winner_id", "json_deck_data_winner", "winner_avatar"),
        ("losser_id", "json_deck_data_loser", "loser_avatar"),
    ):
        if {pid, "timestamp", deck} <= cols:
            avatar_expr = avatar if avatar in cols else "NULL"
            parts.append(
                f"SELECT '{table}' AS tbl, '{deck}' AS col, rowid AS rid, {pid} AS pid,"
                f" timestamp AS ts, {avatar_expr} AS avatar FROM {table}"
                f" WHERE {deck} IS NOT NULL AND {deck} NOT IN ('', '{{}}', 'null')"
            )
    return parts


def _avatar_key(name) -> str:
    return str(name or "").strip().lower()


def _load_decks(conn, picks) -> dict:
    """{(table, column, rowid): deck JSON} for the chosen games only."""
    wanted: dict[tuple[str, str], list[int]] = {}
    for tbl, col, rid in picks:
        wanted.setdefault((tbl, col), []).append(rid)
    decks = {}
    for (tbl, col), rids in wanted.items():
        for start in range(0, len(rids), 900):
            chunk = rids[start:start + 900]
            marks = ",".join("?" * len(chunk))
            for rid, deck in conn.execute(f"SELECT rowid, {col} FROM {tbl} WHERE rowid IN ({marks})", chunk):
                decks[(tbl, col, rid)] = deck
    return decks


def _build(match_db) -> tuple[dict, dict]:
    """({bare id: elements}, {bare id: {avatar key: elements}}) from the last five games."""
    conn = sqlite3.connect(str(match_db))
    try:
        tables = [live_matches(match_db)]
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (ARCHIVE_TABLE,)
        ).fetchone():
            tables.append(ARCHIVE_TABLE)
        parts = [p for t in tables for p in _sides(conn, t)]
        if not parts:
            return {}, {}
        rows = conn.execute(
            f"""
            SELECT tbl, col, rid, pid, avatar, rn, rn_avatar FROM (
                SELECT tbl, col, rid, pid, ts, avatar,
                       ROW_NUMBER() OVER (PARTITION BY pid ORDER BY ts DESC) AS rn,
                       ROW_NUMBER() OVER (PARTITION BY pid, lower(avatar) ORDER BY ts DESC) AS rn_avatar
                  FROM ({' UNION ALL '.join(parts)})
                 WHERE pid IS NOT NULL
            ) WHERE rn <= ? OR (avatar IS NOT NULL AND rn_avatar <= ?)
            ORDER BY pid, ts DESC
            """,
            (RECENT_GAMES, RECENT_GAMES),
        ).fetchall()
        decks = _load_decks(conn, [(r[0], r[1], r[2]) for r in rows])
    except sqlite3.OperationalError:
        return {}, {}
    finally:
        conn.close()

    parsed: dict[str, tuple] = {}  # players replay the same deck, so read each copy once
    per_player: dict[str, list[list[str]]] = {}
    per_avatar: dict[str, dict[str, list[list[str]]]] = {}
    for tbl, col, rid, pid, avatar, rn, rn_avatar in rows:
        deck = decks.get((tbl, col, rid))
        if deck not in parsed:
            parsed[deck] = deck_info(deck)
        deck_avatar, elements = parsed[deck]
        bare = str(pid).removeprefix("google_")
        if rn <= RECENT_GAMES:
            per_player.setdefault(bare, []).append(elements)
        # Without an avatar column, the deck's avatar over the last five games overall
        in_avatar_window = rn_avatar <= RECENT_GAMES if avatar is not None else rn <= RECENT_GAMES
        key = _avatar_key(avatar or deck_avatar)
        if key and in_avatar_window:
            per_avatar.setdefault(bare, {}).setdefault(key, []).append(elements)
    players = {pid: c for pid, lists in per_player.items() if (c := most_played(lists))}
    avatars = {}
    for pid, by_avatar in per_avatar.items():
        picked = {key: c for key, lists in by_avatar.items() if (c := most_played(lists))}
        if picked:
            avatars[pid] = picked
    return players, avatars


def deck_elements(deck) -> list[str]:
    """Elements of a saved deck (a dict, e.g. the featured deck), standard order."""
    if not isinstance(deck, dict) or not deck:
        return []
    return deck_info(json.dumps(deck))[1]


def ring_elements(picked, featured_deck, recent) -> list[str]:
    """The ring's elements: the player's pick, else their featured deck's, else recent games'."""
    return list(picked or []) or deck_elements(featured_deck) or list(recent or [])


def _refresh() -> None:
    try:
        data = _build(webapp_config.MATCH_RECORDS_DB_PATH)
        with _lock:
            _cache["at"] = time.monotonic()
            _cache["data"] = data
    finally:
        with _lock:
            _cache["refreshing"] = False


def _cached() -> tuple[dict, dict]:
    """The last build. Once there is one, a stale copy is served while a new one builds in the background."""
    with _lock:
        fresh = time.monotonic() - _cache["at"] < CACHE_SECONDS
        have = _cache["at"] != float("-inf")
        if fresh or (have and _cache["refreshing"]):
            return _cache["data"]
        if have:
            _cache["refreshing"] = True
            threading.Thread(target=_refresh, daemon=True).start()
            return _cache["data"]
    data = _build(webapp_config.MATCH_RECORDS_DB_PATH)  # first read after a restart
    with _lock:
        _cache["at"] = time.monotonic()
        _cache["data"] = data
    return data


def all_recent_elements() -> dict[str, list[str]]:
    """{bare player id: elements played most in their last five games}. Cached."""
    return _cached()[0]


def all_recent_avatar_elements() -> dict[str, dict[str, list[str]]]:
    """{bare player id: {avatar (lower case): elements most played in the last five games with it}}."""
    return _cached()[1]


def recent_elements(player_id) -> list[str]:
    return list(all_recent_elements().get(str(player_id).removeprefix("google_"), []))
