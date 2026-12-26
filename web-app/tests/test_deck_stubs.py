"""Short deck stubs on game rows ({"_deck_id": N, "avatar": [...]}).

Nothing writes stubs yet; these pin down that every reader going through
deck_store.loads / full_text gets the whole deck back once they do, and that
anything that isn't a stub passes through exactly as before.
"""

import json
import sqlite3

import pytest

from services import deck_store
from services.public_match_history import deck_info

DECK = {
    "avatar": [{"name": "Sparkmage", "type": "Avatar"}],
    "spellbook": [{"name": "Fireball", "quantity": 4, "elements": "Fire"}],
    "atlas": [{"name": "Volcano", "quantity": 2, "elements": "Fire"}],
}


@pytest.fixture()
def saved(tmp_path):
    path = tmp_path / "decks.db"
    deck_id = deck_store.save_decks(path, json.dumps(DECK))[0]
    deck_store.configure(path)
    yield path, deck_id, deck_store.make_stub(json.dumps(DECK), deck_id)
    deck_store.configure(None)


def test_stub_is_short_and_keeps_the_avatar(saved):
    _, deck_id, stub = saved
    assert deck_store.is_stub(stub)
    assert deck_store.stub_id(stub) == deck_id
    assert json.loads(stub) == {"_deck_id": deck_id, "avatar": DECK["avatar"]}
    assert len(stub) < 100


def test_loads_fills_in_the_whole_deck(saved):
    _, _, stub = saved
    assert deck_store.loads(stub) == DECK
    assert json.loads(deck_store.full_text(stub)) == DECK
    assert [json.loads(t) for t in deck_store.full_texts([stub, None, "{}", stub])[::3]] == [DECK, DECK]


@pytest.mark.parametrize("value", [None, "", "{}", json.dumps(DECK), "not json"])
def test_anything_else_is_unchanged(saved, value):
    assert deck_store.full_text(value) == value
    if value and value != "not json":
        assert deck_store.loads(value) == json.loads(value)


def test_loads_raises_like_json_loads():
    with pytest.raises(json.JSONDecodeError):
        deck_store.loads("not json")
    with pytest.raises(TypeError):
        deck_store.loads(None)


def test_missing_deck_falls_back_to_the_stub(saved):
    stub = json.dumps({"_deck_id": 999999, "avatar": [{"name": "Witch"}]}, separators=(",", ":"))
    assert deck_store.loads(stub)["avatar"] == [{"name": "Witch"}]


def test_saving_a_stub_returns_its_deck_not_a_new_one(saved):
    path, deck_id, stub = saved
    assert deck_store.save_decks(path, stub) == [deck_id]
    conn = sqlite3.connect(str(path))
    assert conn.execute("SELECT COUNT(*) FROM decks").fetchone()[0] == 1
    conn.close()


def test_reader_gets_the_same_answer_from_a_stub(saved):
    _, _, stub = saved
    assert deck_info(stub) == deck_info(json.dumps(DECK)) == ("Sparkmage", ["Fire"])


def test_sql_avatar_reads_work_on_a_stub(saved):
    """Most stats read only the avatar in SQL; the stub keeps it."""
    from utils.deck_sql import avatar_name, avatar_only
    _, _, stub = saved
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE t (d TEXT)")
    conn.execute("INSERT INTO t VALUES (?)", (stub,))
    assert conn.execute(f"SELECT {avatar_name('d')} FROM t").fetchone()[0] == "Sparkmage"
    assert json.loads(conn.execute(f"SELECT {avatar_only('d')} FROM t").fetchone()[0]) == {"avatar": DECK["avatar"]}


def test_indexing_a_stubbed_row_keeps_its_deck(saved, tmp_path):
    path, deck_id, stub = saved
    match = sqlite3.connect(str(tmp_path / "match_records.db"))
    match.execute("CREATE TABLE match_records (json_deck_data_winner TEXT, json_deck_data_loser TEXT,"
                  " winner_deck_id INTEGER, loser_deck_id INTEGER)")
    match.execute("INSERT INTO match_records VALUES (?, '{}', NULL, NULL)", (stub,))
    match.commit()
    decks = deck_store.connect(path)
    deck_store.index_table(match, decks, "match_records")
    assert match.execute("SELECT winner_deck_id, loser_deck_id FROM match_records").fetchone() == (deck_id, None)
    assert decks.execute("SELECT COUNT(*) FROM decks").fetchone()[0] == 1
    decks.close()
    match.close()
