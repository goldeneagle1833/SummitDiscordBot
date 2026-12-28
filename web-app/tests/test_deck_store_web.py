"""decks.db on the web side: startup migration, the one-off backfill script,
and the profile "edit deck link" keeping the game's deck id right.

The match tables are built with the bot's own create_db, so they have the
real production layout (test fixtures with made-up columns once hid a bug).
"""

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from migrations.add_deck_id_columns import migrate
from scripts import backfill_deck_ids
from services import deck_store

BOT_DIR = Path(__file__).resolve().parents[2] / "discord-bot"

DECK_A = json.dumps({"avatar": [{"name": "Sparkmage"}], "spellbook": [{"name": "Fireball", "quantity": 4}]})
DECK_A_REORDERED = json.dumps({"spellbook": [{"quantity": 4, "name": "Fireball"}], "avatar": [{"name": "Sparkmage"}]})
DECK_B = json.dumps({"avatar": [{"name": "Witch"}], "spellbook": [{"name": "Hex", "quantity": 2}]})


@pytest.fixture()
def real_db(tmp_path):
    """match_records.db with the bot's real tables (live + archive)."""
    subprocess.run(
        [sys.executable, "-c", "from utils.database import create_db; create_db()"],
        cwd=tmp_path, env={**os.environ, "PYTHONPATH": str(BOT_DIR)}, check=True,
        capture_output=True,
    )
    db = tmp_path / "match_records.db"
    conn = sqlite3.connect(str(db))
    if not deck_store._table_exists(conn, "match_records_archive"):
        conn.execute("CREATE TABLE match_records_archive AS SELECT * FROM match_records WHERE 0")
        conn.execute("ALTER TABLE match_records_archive ADD COLUMN original_match_id INTEGER")
    conn.commit()
    conn.close()
    return db


def _insert(db, table, winner_json, loser_json):
    conn = sqlite3.connect(str(db))
    try:
        cur = conn.execute(
            f"INSERT INTO {table} (winner_id, losser_id, timestamp, json_deck_data, json_deck_data_winner, json_deck_data_loser)"
            " VALUES (1, 2, '2026-12-01T10:00:00', ?, ?, ?)",
            (winner_json, winner_json, loser_json),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def _ids(db, table, rowid):
    conn = sqlite3.connect(str(db))
    try:
        return conn.execute(
            f"SELECT winner_deck_id, loser_deck_id FROM {table} WHERE rowid = ?", (rowid,)
        ).fetchone()
    finally:
        conn.close()


def test_migration_adds_columns_everywhere_and_creates_decks_db(real_db):
    migrate(real_db)
    migrate(real_db)  # safe to re-run
    conn = sqlite3.connect(str(real_db))
    for table in ("match_records", "match_records_archive"):
        assert deck_store.has_id_columns(conn, table)
    conn.close()
    assert (real_db.parent / "decks.db").exists()


def test_backfill_dry_run_writes_nothing(real_db):
    migrate(real_db)
    (real_db.parent / "decks.db").unlink()
    live = _insert(real_db, "match_records", DECK_A, DECK_B)
    _insert(real_db, "match_records", DECK_A_REORDERED, DECK_B)
    lines = []
    result = backfill_deck_ids.run(real_db, write=False, out=lines.append)

    assert result["totals"]["deck_copies"] == 4
    assert result["totals"]["unique_decks"] == 2
    assert _ids(real_db, "match_records", live) == (None, None)
    assert not (real_db.parent / "decks.db").exists()
    assert any("dry run" in line for line in lines)


def test_backfill_write_stores_each_deck_once_and_sets_ids(real_db):
    migrate(real_db)
    live = _insert(real_db, "match_records", DECK_A, DECK_B)
    again = _insert(real_db, "match_records", DECK_A_REORDERED, DECK_B)
    archived = _insert(real_db, "match_records_archive", DECK_B, "{}")

    backfill_deck_ids.run(real_db, write=True, pause=0, out=lambda *_: None)

    a, b = _ids(real_db, "match_records", live)
    assert _ids(real_db, "match_records", again) == (a, b)
    assert _ids(real_db, "match_records_archive", archived) == (b, None)
    decks_db = deck_store.decks_db_path(real_db)
    found = deck_store.get_decks(decks_db, [a, b])
    assert json.loads(found[a]) == json.loads(DECK_A)
    assert len(found) == 2
    # The JSON on the game rows is untouched
    conn = sqlite3.connect(str(real_db))
    assert conn.execute("SELECT json_deck_data_winner FROM match_records WHERE rowid = ?", (live,)).fetchone()[0] == DECK_A
    conn.close()
    # A second run finds nothing left to do, and the 10-minute index carries on after the last row
    result = backfill_deck_ids.run(real_db, write=True, pause=0, out=lambda *_: None)
    assert result["totals"].get("ids_set", 0) == 0
    new = _insert(real_db, "match_records", DECK_B, DECK_A)
    assert deck_store.index_new(real_db)["ids_set"] == 2
    assert _ids(real_db, "match_records", new) == (b, a)


def test_editing_a_deck_link_points_the_game_at_the_new_deck(user_session, real_db, monkeypatch):
    import routes.api.games as games

    migrate(real_db)
    monkeypatch.setattr(games, "MATCH_RECORDS_DB_PATH", real_db)
    monkeypatch.setattr(games.CuriosaService, "fetch_deck_data", lambda self, url: DECK_B)
    conn = sqlite3.connect(str(real_db))
    cur = conn.execute(
        "INSERT INTO match_records (winner_id, winner_display_name, losser_id, losser_display_name, timestamp,"
        " json_deck_data_winner, winner_deck_id) VALUES ('regular_user_1', 'W', 'other_player', 'L',"
        " '2026-12-01T10:00:00', ?, 77)",
        (DECK_A,),
    )
    rowid = cur.lastrowid
    conn.commit()
    conn.close()

    resp = user_session.put("/api/update-match-deck", json={
        "match_id": rowid, "deck_url": "https://sorcerytcg.com/decks/cmwmoypnu014c08jpp9jtiu", "source": "bot",
    })
    assert resp.status_code == 200, resp.get_json()
    winner_id, _ = _ids(real_db, "match_records", rowid)
    found = deck_store.get_decks(deck_store.decks_db_path(real_db), [winner_id])
    assert json.loads(found[winner_id]) == json.loads(DECK_B)
