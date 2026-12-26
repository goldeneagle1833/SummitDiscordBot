"""Each deck list saved once, in its own database (decks.db).

Every game keeps a snapshot of both decks as they were played, because
players edit their decks afterwards. Until now that snapshot was a full copy
of the deck JSON on every game row (plus a third, legacy copy of the
winner's deck), so the same deck was stored thousands of times and
match_records.db grew to gigabytes.

Here each different deck list is stored once, keyed by a fingerprint (SHA-256
of the deck JSON with its keys sorted). A game points at it with
``winner_deck_id`` / ``loser_deck_id``. An edited deck has a different
fingerprint, so it gets a new row and every game still points at the exact
list that was played.

decks.db sits next to match_records.db and is never reset: a deck played in
two seasons is stored once and both seasons' games point at it. Season
starts copy the match_records layout (so new season tables get the id
columns) and archiving copies rows by column name (so the ids move with the
game).

During the move the game rows still carry their JSON as well; readers switch
to the ids before the old columns are emptied. ``index_new`` fills ids for
rows written by code that does not set them itself.

This file is kept identical in discord-bot/services and web-app/services
(the web app can't import the bot); a test checks that the copies match.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import sqlite3
import threading
import time
from collections import OrderedDict

DECKS_DB_NAME = "decks.db"

# Every match table that stores a winner and a loser deck, all in
# match_records.db. Tables that don't exist yet are skipped.
DECK_TABLES = (
    "match_records",
    "match_records_archive",
    "season_match_records",
    "match_reports_web",
    "rumble_match_records",
    "limited_match_records",
    "limited_match_records_archive",
    "external_matches",
)

# (deck JSON column, deck id column)
DECK_COLUMNS = (
    ("json_deck_data_winner", "winner_deck_id"),
    ("json_deck_data_loser", "loser_deck_id"),
)


def decks_db_path(match_db_path) -> str:
    """decks.db lives in the same folder as match_records.db."""
    return os.path.join(os.path.dirname(os.path.abspath(str(match_db_path))), DECKS_DB_NAME)


# --- decks.db -----------------------------------------------------------------

def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS decks (
               deck_id INTEGER PRIMARY KEY,
               fingerprint TEXT NOT NULL UNIQUE,
               avatar_name TEXT,
               json_data TEXT NOT NULL,
               size INTEGER,
               first_seen TEXT
           )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_decks_avatar ON decks (avatar_name)")
    # Switches stored with the decks (e.g. "stubs": game rows keep only stubs)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS deck_settings (
               name TEXT PRIMARY KEY,
               value TEXT
           )"""
    )
    # How far index_new has read each match table (by rowid)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS index_progress (
               table_name TEXT PRIMARY KEY,
               last_rowid INTEGER NOT NULL
           )"""
    )


def connect(path, timeout: float = 5.0) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), timeout=timeout)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.OperationalError:
        pass  # Locked right now; the mode is kept once set
    ensure_schema(conn)
    return conn


def _is_empty(text) -> bool:
    return text is None or (isinstance(text, str) and text.strip() in ("", "{}", "null"))


# --- short deck stubs on game rows ----------------------------------------------
#
# Once every game points at its decks, the full deck JSON on a game row is
# swapped for a stub that keeps only the deck id and the avatar:
#
#     {"_deck_id":123,"avatar":[...]}
#
# Stats that only need the avatar (most of them, many in SQL with
# json_extract('$.avatar')) keep working on the stub unchanged. Code that
# needs the whole list reads the column through ``loads`` / ``full_text``,
# which fetch the saved deck from decks.db when the value is a stub and
# return anything else as it is. Until stubs are written these are the same
# as json.loads / the plain value.

STUB_KEY = "_deck_id"
_STUB_PREFIX = '{"' + STUB_KEY + '":'

_decks_path = None  # set by configure(); a callable or a path
_full_cache: "OrderedDict[int, str]" = OrderedDict()  # deck_id -> deck JSON (decks never change)
_FULL_CACHE_MAX = 2000
_cache_lock = threading.Lock()


def configure(decks_path) -> None:
    """Where ``full_text`` finds decks.db: a path, or a callable returning one."""
    global _decks_path
    _decks_path = decks_path
    with _cache_lock:
        _full_cache.clear()


def _configured_path():
    path = _decks_path() if callable(_decks_path) else _decks_path
    return str(path) if path else None


def is_stub(text) -> bool:
    return isinstance(text, str) and text.startswith(_STUB_PREFIX)


def stub_id(text) -> int | None:
    """The deck id in a stub, or None for anything else."""
    if not is_stub(text):
        return None
    try:
        value = json.loads(text).get(STUB_KEY)
        return int(value) if value is not None else None
    except (TypeError, ValueError, AttributeError):
        return None


def make_stub(text, deck_id) -> str | None:
    """The short stub for a deck (its id + avatar), or None for an empty deck."""
    canon = canonical(text)
    if canon is None or deck_id is None:
        return None
    avatar = json.loads(canon).get("avatar")
    stub = {STUB_KEY: int(deck_id)}
    if avatar is not None:
        stub["avatar"] = avatar
    return json.dumps(stub, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _fetch_full(ids, decks_path) -> dict:
    found = {}
    missing = []
    with _cache_lock:
        for i in ids:
            if i in _full_cache:
                _full_cache.move_to_end(i)
                found[i] = _full_cache[i]
            else:
                missing.append(i)
    if missing and decks_path:
        fetched = get_decks(decks_path, missing)
        with _cache_lock:
            for i, data in fetched.items():
                _full_cache[i] = data
                _full_cache.move_to_end(i)
            while len(_full_cache) > _FULL_CACHE_MAX:
                _full_cache.popitem(last=False)
        found.update(fetched)
    return found


def full_text(text, decks_path=None):
    """The whole deck JSON for a game-row deck value.

    A stub comes back as the saved deck from decks.db (or the stub itself if
    that deck can't be found, so the avatar still shows); any other value,
    including None, '' and '{}', comes back unchanged.
    """
    deck_id = stub_id(text)
    if deck_id is None:
        return text
    found = _fetch_full([deck_id], decks_path or _configured_path())
    return found.get(deck_id, text)


def full_texts(texts, decks_path=None) -> list:
    """``full_text`` for many values, reading decks.db once."""
    texts = list(texts)
    ids = {stub_id(t) for t in texts}
    ids.discard(None)
    if not ids:
        return texts
    found = _fetch_full(sorted(ids), decks_path or _configured_path())
    return [found.get(stub_id(t), t) if is_stub(t) else t for t in texts]


def loads(text, decks_path=None):
    """json.loads for a game-row deck value, stubs filled in from decks.db.

    Raises the same errors as json.loads, so existing try/except blocks keep
    working. A value that is already a dict/list is returned as is.
    """
    if isinstance(text, (dict, list)):
        return text
    return json.loads(full_text(text, decks_path))


def canonical(text) -> str | None:
    """The deck JSON in one fixed form (sorted keys, no spaces), or None.

    None for empty values ('', '{}', NULL) and anything that isn't a JSON
    object, which stay on the game row untouched.
    """
    if _is_empty(text):
        return None
    try:
        deck = json.loads(text) if isinstance(text, (str, bytes)) else text
    except (TypeError, ValueError):
        return None
    if not isinstance(deck, dict) or not deck:
        return None
    return json.dumps(deck, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def fingerprint(text) -> str | None:
    canon = canonical(text)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest() if canon else None


def _avatar_name(canon: str) -> str | None:
    try:
        avatar = json.loads(canon).get("avatar")
    except (TypeError, ValueError, AttributeError):
        return None
    if isinstance(avatar, list) and avatar:
        avatar = avatar[0]
    if isinstance(avatar, dict):
        name = avatar.get("name")
        return name if isinstance(name, str) else None
    return None


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def save_deck(conn: sqlite3.Connection, text) -> int | None:
    """Store a deck once and return its deck_id (None for an empty deck). Does not commit."""
    if is_stub(text):
        return stub_id(text)  # already saved; the stub carries its id
    canon = canonical(text)
    if canon is None:
        return None
    fp = hashlib.sha256(canon.encode("utf-8")).hexdigest()
    row = conn.execute("SELECT deck_id FROM decks WHERE fingerprint = ?", (fp,)).fetchone()
    if row:
        return row[0]
    conn.execute(
        "INSERT OR IGNORE INTO decks (fingerprint, avatar_name, json_data, size, first_seen)"
        " VALUES (?, ?, ?, ?, ?)",
        (fp, _avatar_name(canon), canon, len(canon.encode("utf-8")), _now()),
    )
    return conn.execute("SELECT deck_id FROM decks WHERE fingerprint = ?", (fp,)).fetchone()[0]


def save_decks(decks_path, *texts) -> list:
    """Store each deck once (one short transaction) and return their ids in order."""
    if all(canonical(t) is None for t in texts):
        return [stub_id(t) for t in texts]
    conn = connect(decks_path)
    try:
        ids = [save_deck(conn, t) for t in texts]
        conn.commit()
        return ids
    finally:
        conn.close()


def get_decks(decks_path, ids) -> dict:
    """{deck_id: deck JSON} for the ids given (missing ids are left out)."""
    wanted = sorted({int(i) for i in ids if i is not None})
    if not wanted or not os.path.exists(str(decks_path)):
        return {}
    conn = connect(decks_path)
    try:
        found = {}
        for start in range(0, len(wanted), 500):
            chunk = wanted[start:start + 500]
            marks = ",".join("?" for _ in chunk)
            for deck_id, data in conn.execute(
                f"SELECT deck_id, json_data FROM decks WHERE deck_id IN ({marks})", chunk
            ):
                found[deck_id] = data
        return found
    finally:
        conn.close()


def stubs_on(decks_conn) -> bool:
    """Whether game rows keep only stubs (switched on by shrink_deck_copies.py --write)."""
    row = decks_conn.execute("SELECT value FROM deck_settings WHERE name = 'stubs'").fetchone()
    return bool(row and row[0] == "on")


def set_stubs_on(decks_conn, on=True) -> None:
    """Does not commit."""
    decks_conn.execute(
        "INSERT INTO deck_settings (name, value) VALUES ('stubs', ?)"
        " ON CONFLICT(name) DO UPDATE SET value = excluded.value",
        ("on" if on else "off",),
    )


def _saved_fingerprint(decks_conn, deck_id):
    row = decks_conn.execute("SELECT fingerprint FROM decks WHERE deck_id = ?", (deck_id,)).fetchone()
    return row[0] if row else None


# --- deck id columns on the match tables ----------------------------------------

def _table_exists(conn, table) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone() is not None


def _columns(conn, table) -> set:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def add_id_columns(conn: sqlite3.Connection, tables=DECK_TABLES) -> None:
    """Give each match table that exists winner_deck_id / loser_deck_id. Does not commit.

    ADD COLUMN only changes the table definition, so it is instant even on
    the big archive table.
    """
    for table in tables:
        if not _table_exists(conn, table):
            continue
        have = _columns(conn, table)
        for _, id_col in DECK_COLUMNS:
            if id_col not in have:
                try:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {id_col} INTEGER")
                except sqlite3.OperationalError as exc:
                    if "duplicate column" not in str(exc).lower():
                        raise  # another process added it a moment ago otherwise


def has_id_columns(conn, table) -> bool:
    return _table_exists(conn, table) and {c for _, c in DECK_COLUMNS} <= _columns(conn, table)


# --- filling ids for existing rows ------------------------------------------------

def _progress(decks_conn, table):
    row = decks_conn.execute(
        "SELECT last_rowid FROM index_progress WHERE table_name = ?", (table,)
    ).fetchone()
    return row[0] if row else None


def _set_progress(decks_conn, table, rowid) -> None:
    decks_conn.execute(
        "INSERT INTO index_progress (table_name, last_rowid) VALUES (?, ?)"
        " ON CONFLICT(table_name) DO UPDATE SET last_rowid = excluded.last_rowid",
        (table, rowid),
    )


def index_table(match_conn, decks_conn, table, after_rowid=0, batch=200,
                max_batches=None, write=True, pause=0.0, stats=None, seen=None,
                stub=False) -> int:
    """Fill the deck ids of one table's rows above ``after_rowid``; returns the last rowid read.

    Works in batches of ``batch`` rows. Each batch first saves its decks in
    decks.db (committed), then sets the ids on the game rows in one short
    transaction, so a game never points at a deck that isn't saved and the
    match table is never locked for long. Rows that already have ids, and
    empty decks, are left alone. With ``write=False`` nothing is written;
    ``stats`` still counts what would happen.

    With ``stub=True`` each full deck on a row is also swapped for its stub
    (after checking that the id points at that exact deck; a game whose deck
    was edited after it was indexed gets the right id first). ``stubbed`` and
    ``stub_bytes_saved`` count what that frees.
    """
    stats = stats if stats is not None else {}
    seen = seen if seen is not None else set()
    have = _columns(match_conn, table)
    json_cols = [j for j, _ in DECK_COLUMNS if j in have]
    if not json_cols:
        return after_rowid
    if write and not has_id_columns(match_conn, table):
        add_id_columns(match_conn, (table,))
        match_conn.commit()
        have = _columns(match_conn, table)
    id_cols = [c for j, c in DECK_COLUMNS if j in json_cols and c in have]
    pairs = [(j, c) for j, c in DECK_COLUMNS if j in json_cols]
    select_ids = ", ".join(c if c in id_cols else "NULL" for _, c in pairs)
    last = after_rowid
    batches = 0
    while max_batches is None or batches < max_batches:
        rows = match_conn.execute(
            f"SELECT rowid, {', '.join(json_cols)}, {select_ids} FROM {table}"
            " WHERE rowid > ? ORDER BY rowid LIMIT ?",
            (last, batch),
        ).fetchall()
        if not rows:
            break
        updates = []
        stub_updates = []
        n = len(pairs)
        for row in rows:
            rowid, texts, ids = row[0], row[1:1 + n], row[1 + n:1 + 2 * n]
            stats["rows"] = stats.get("rows", 0) + 1
            new_ids = []
            new_texts = [None] * n  # stub replacing a full deck, per column
            for text, current in zip(texts, ids):
                if _is_empty(text):
                    new_ids.append(current)
                    continue
                if is_stub(text):
                    # Already moved to decks.db: the stub carries the id
                    new_ids.append(current if current is not None else stub_id(text))
                    continue
                size = len(text.encode("utf-8")) if isinstance(text, str) else len(text)
                stats["deck_copies"] = stats.get("deck_copies", 0) + 1
                stats["copy_bytes"] = stats.get("copy_bytes", 0) + size
                canon = canonical(text)
                if canon is None:
                    stats["unreadable"] = stats.get("unreadable", 0) + 1
                    new_ids.append(current)
                    continue
                fp = hashlib.sha256(canon.encode("utf-8")).hexdigest()
                if fp not in seen:
                    seen.add(fp)
                    stats["unique_decks"] = stats.get("unique_decks", 0) + 1
                    stats["unique_bytes"] = stats.get("unique_bytes", 0) + len(canon.encode("utf-8"))
                if current is not None and stub and _saved_fingerprint(decks_conn, current) != fp:
                    stats["ids_fixed"] = stats.get("ids_fixed", 0) + 1
                    current = None  # the id is stale: point the game at the deck it holds
                if current is not None:
                    new_ids.append(current)
                else:
                    new_ids.append(save_deck(decks_conn, canon) if write else None)
                    stats["ids_set"] = stats.get("ids_set", 0) + 1
                if stub:
                    short = make_stub(canon, new_ids[-1] if write else 0)
                    stats["stubbed"] = stats.get("stubbed", 0) + 1
                    stats["stub_bytes_saved"] = stats.get("stub_bytes_saved", 0) + size - len(short.encode("utf-8"))
                    new_texts[len(new_ids) - 1] = short
            if write and list(new_ids) != list(ids):
                updates.append((*new_ids, rowid))
            if write and any(t is not None for t in new_texts):
                stub_updates.append((new_ids, new_texts, texts, rowid))
            last = rowid
        if write:
            decks_conn.commit()
            if updates and id_cols:
                sets = ", ".join(f"{c} = ?" for _, c in pairs)
                match_conn.executemany(f"UPDATE {table} SET {sets} WHERE rowid = ?", updates)
            if stub_updates and id_cols:
                for new_ids, new_texts, texts, rowid in stub_updates:
                    for (json_col, id_col), deck_id, short, old_text in zip(pairs, new_ids, new_texts, texts):
                        if short is None:
                            continue
                        # Only if the deck wasn't changed (e.g. a deck link edit) since it was read
                        match_conn.execute(
                            f"UPDATE {table} SET {json_col} = ?, {id_col} = ? WHERE rowid = ? AND {json_col} IS ?",
                            (short, deck_id, rowid, old_text),
                        )
            if (updates or stub_updates) and id_cols:
                match_conn.commit()
        batches += 1
        if pause:
            time.sleep(pause)
    return last


def index_new(match_db_path, decks_path=None, batch=200, max_batches=20) -> dict:
    """Fill deck ids for game rows written since the last run (all match tables).

    Picks up where it stopped last time (``index_progress``). On its very
    first run for a table it only notes the newest row: existing rows are
    left to the one-off backfill script, so this never turns into a long
    full-table pass at an unplanned time. Safe to call often.
    """
    decks_path = decks_path or decks_db_path(match_db_path)
    stats: dict = {}
    match_conn = sqlite3.connect(str(match_db_path), timeout=5)
    decks_conn = connect(decks_path)
    try:
        for table in DECK_TABLES:
            if not _table_exists(match_conn, table):
                continue
            start = _progress(decks_conn, table)
            if start is None:
                top = match_conn.execute(f"SELECT COALESCE(MAX(rowid), 0) FROM {table}").fetchone()[0]
                _set_progress(decks_conn, table, top)
                decks_conn.commit()
                continue
            last = index_table(match_conn, decks_conn, table, start, batch=batch,
                               max_batches=max_batches, stats=stats,
                               stub=stubs_on(decks_conn))
            if last != start:
                _set_progress(decks_conn, table, last)
                decks_conn.commit()
        return stats
    finally:
        decks_conn.close()
        match_conn.close()
