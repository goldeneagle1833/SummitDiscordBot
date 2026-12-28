"""shrink_deck_copies.py: full decks on game rows -> stubs, readers unchanged.

Match tables come from the bot's own create_db (real production layout).
"""

import json
import sqlite3

from scripts import backfill_deck_ids, shrink_deck_copies
from services import deck_store
from tests.test_deck_store_web import DECK_A, DECK_B, _ids, _insert, real_db  # noqa: F401
from migrations.add_deck_id_columns import migrate

EDITED = json.dumps({"avatar": [{"name": "Sparkmage"}], "spellbook": [{"name": "Fireball", "quantity": 3}]})


def _cell(db, table, col, rowid):
    conn = sqlite3.connect(str(db))
    try:
        return conn.execute(f"SELECT {col} FROM {table} WHERE rowid = ?", (rowid,)).fetchone()[0]
    finally:
        conn.close()


def _set(db, table, col, value, rowid):
    conn = sqlite3.connect(str(db))
    conn.execute(f"UPDATE {table} SET {col} = ? WHERE rowid = ?", (value, rowid))
    conn.commit()
    conn.close()


def _prepare(db):
    migrate(db)
    live = _insert(db, "match_records", DECK_A, DECK_B)
    archived = _insert(db, "match_records_archive", DECK_B, "{}")
    backfill_deck_ids.run(db, write=True, pause=0, out=lambda *_: None)
    return live, archived


def test_dry_run_changes_nothing(real_db):
    live, _ = _prepare(real_db)
    lines = []
    totals = shrink_deck_copies.shrink(real_db, write=False, out=lines.append)
    assert totals["stubbed"] == 3  # winner + loser + archive winner
    assert totals["legacy_stubbed"] == 2  # json_deck_data copies
    assert totals["stub_bytes_saved"] > 0
    assert _cell(real_db, "match_records", "json_deck_data_winner", live) == DECK_A
    conn = deck_store.connect(deck_store.decks_db_path(real_db))
    assert not deck_store.stubs_on(conn)
    conn.close()


def test_write_stubs_rows_and_readers_get_the_full_deck(real_db):
    live, archived = _prepare(real_db)
    a, b = _ids(real_db, "match_records", live)
    shrink_deck_copies.shrink(real_db, write=True, pause=0, out=lambda *_: None)

    winner = _cell(real_db, "match_records", "json_deck_data_winner", live)
    assert deck_store.is_stub(winner) and deck_store.stub_id(winner) == a
    assert json.loads(winner)["avatar"] == json.loads(DECK_A)["avatar"]
    assert deck_store.stub_id(_cell(real_db, "match_records_archive", "json_deck_data_winner", archived)) == b
    assert _cell(real_db, "match_records_archive", "json_deck_data_loser", archived) == "{}"
    assert deck_store.is_stub(_cell(real_db, "match_records", "json_deck_data", live))
    assert _ids(real_db, "match_records", live) == (a, b)

    decks_path = deck_store.decks_db_path(real_db)
    assert deck_store.loads(winner, decks_path) == json.loads(DECK_A)

    # Stubs are now on: the 10-minute index stubs new games as well
    new = _insert(real_db, "match_records", DECK_B, DECK_A)
    deck_store.index_new(real_db)
    assert deck_store.stub_id(_cell(real_db, "match_records", "json_deck_data_winner", new)) == b

    # Running again is safe and finds nothing left
    again = shrink_deck_copies.shrink(real_db, write=True, pause=0, out=lambda *_: None)
    assert again.get("stubbed", 0) == 0


def test_stale_id_is_fixed_before_stubbing(real_db):
    live, _ = _prepare(real_db)
    a, _ = _ids(real_db, "match_records", live)
    _set(real_db, "match_records", "json_deck_data_winner", EDITED, live)  # deck changed, id not
    totals = shrink_deck_copies.shrink(real_db, write=True, pause=0, out=lambda *_: None)
    assert totals["ids_fixed"] == 1
    stub = _cell(real_db, "match_records", "json_deck_data_winner", live)
    assert deck_store.stub_id(stub) != a
    assert deck_store.loads(stub, deck_store.decks_db_path(real_db)) == json.loads(EDITED)


def test_undo_puts_the_full_decks_back(real_db):
    live, _ = _prepare(real_db)
    shrink_deck_copies.shrink(real_db, write=True, pause=0, out=lambda *_: None)
    shrink_deck_copies.undo(real_db, out=lambda *_: None)
    assert json.loads(_cell(real_db, "match_records", "json_deck_data_winner", live)) == json.loads(DECK_A)
    assert json.loads(_cell(real_db, "match_records", "json_deck_data", live)) == json.loads(DECK_A)
    conn = deck_store.connect(deck_store.decks_db_path(real_db))
    assert not deck_store.stubs_on(conn)
    conn.close()


def test_vacuum_shrinks_the_file(real_db):
    _prepare(real_db)
    shrink_deck_copies.shrink(real_db, write=True, pause=0, out=lambda *_: None)
    lines = []
    shrink_deck_copies.vacuum(real_db, out=lines.append)
    assert any(line.startswith("Done") for line in lines)
