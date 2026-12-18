"""Each deck saved once in decks.db, games pointing at it by id.

Uses the bot's real match_records layout (create_db in conftest).
"""

import json
import os
import sqlite3

import pytest

from services import deck_store, glicko2_season
from services import elo_service
from services.elo_service import (
    _write_deck_data,
    backfill_deck_data,
    correct_match_record,
    record_match,
)

DECK_A = json.dumps({"avatar": [{"name": "Sparkmage"}], "spellbook": [{"name": "Fireball", "quantity": 4}]})
DECK_A_REORDERED = json.dumps({"spellbook": [{"quantity": 4, "name": "Fireball"}], "avatar": [{"name": "Sparkmage"}]})
DECK_A_EDITED = json.dumps({"avatar": [{"name": "Sparkmage"}], "spellbook": [{"name": "Fireball", "quantity": 3}]})
DECK_B = json.dumps({"avatar": [{"name": "Witch"}], "spellbook": [{"name": "Hex", "quantity": 2}]})


@pytest.fixture(autouse=True)
def fresh_decks_db(monkeypatch):
    # record_match starts a background deck fetch that would write '{}' decks
    # over the ones these tests save; the tests call the deck write themselves.
    async def no_fetch(*_a, **_k):
        return None

    monkeypatch.setattr(elo_service, "_update_deck_data", no_fetch)
    for suffix in ("", "-wal", "-shm"):
        if os.path.exists("decks.db" + suffix):
            os.remove("decks.db" + suffix)
    yield


async def _record(winner=111, loser=222):
    match_id, *_ = await record_match(
        reporter_id=winner, winner_id=winner, winner_global=f"P{winner}",
        loser_id=loser, loser_global=f"P{loser}", first_player="y", match_time=20,
        match_comment="", winner_deck_url=None, loser_deck_url=None,
        winner_went_first="y", loser_went_first="n",
    )
    return match_id


def _row(match_id, table="match_records"):
    conn = sqlite3.connect("match_records.db")
    conn.row_factory = sqlite3.Row
    try:
        return dict(conn.execute(f"SELECT * FROM {table} WHERE rowid = ?", (match_id,)).fetchone())
    finally:
        conn.close()


def _deck_count():
    conn = sqlite3.connect("decks.db")
    try:
        return conn.execute("SELECT COUNT(*) FROM decks").fetchone()[0]
    finally:
        conn.close()


def test_same_deck_is_stored_once_and_an_edit_is_a_new_deck():
    a, a2, edited, empty = deck_store.save_decks("decks.db", DECK_A, DECK_A_REORDERED, DECK_A_EDITED, "{}")
    assert a == a2
    assert edited != a
    assert empty is None
    assert _deck_count() == 2
    found = deck_store.get_decks("decks.db", [a, edited, 999])
    assert json.loads(found[a]) == json.loads(DECK_A)
    assert json.loads(found[edited]) == json.loads(DECK_A_EDITED)
    assert 999 not in found


@pytest.mark.asyncio
async def test_reported_game_saves_deck_ids_and_no_third_copy():
    first = await _record()
    second = await _record()
    w, l = await elo_service._save_decks_once(DECK_A, DECK_B)
    _write_deck_data("match_records", first, DECK_A, DECK_B, w, l)
    w2, l2 = await elo_service._save_decks_once(DECK_A_REORDERED, DECK_B)
    _write_deck_data("match_records", second, DECK_A_REORDERED, DECK_B, w2, l2)

    row = _row(first)
    assert (row["winner_deck_id"], row["loser_deck_id"]) == (w, l)
    assert row["json_deck_data_winner"] == DECK_A  # the row copy stays until readers move
    assert row["json_deck_data"] in (None, "{}")  # the old third copy is no longer written
    assert (w2, l2) == (w, l)
    assert _deck_count() == 2


@pytest.mark.asyncio
async def test_flipping_a_result_swaps_the_deck_ids():
    match_id = await _record()
    w, l = await elo_service._save_decks_once(DECK_A, DECK_B)
    _write_deck_data("match_records", match_id, DECK_A, DECK_B, w, l)

    correct_match_record(match_id)

    row = _row(match_id)
    assert (row["winner_deck_id"], row["loser_deck_id"]) == (l, w)
    assert row["json_deck_data_winner"] == DECK_B


@pytest.mark.asyncio
async def test_startup_backfill_leaves_games_whose_deck_is_saved(monkeypatch):
    match_id = await _record()
    w, l = await elo_service._save_decks_once(DECK_A, DECK_B)
    conn = sqlite3.connect("match_records.db")
    # Deck JSON already cleared from the row, deck still saved in decks.db
    conn.execute(
        "UPDATE match_records SET curiosa_url_winner = ?, curiosa_url_loser = ?,"
        " json_deck_data_winner = '{}', json_deck_data_loser = '{}',"
        " winner_deck_id = ?, loser_deck_id = ? WHERE rowid = ?",
        ("https://curiosa.io/decks/aaa", "https://curiosa.io/decks/bbb", w, l, match_id),
    )
    conn.commit()
    conn.close()
    fetched = []

    async def fake_scrape(url):
        fetched.append(url)
        return DECK_A

    monkeypatch.setattr(elo_service, "scrape_curosa_async", fake_scrape)
    monkeypatch.setattr(elo_service, "_is_valid_deck_url", lambda url: bool(url))
    await backfill_deck_data()
    assert fetched == []


@pytest.mark.asyncio
async def test_startup_backfill_saves_a_fetched_deck_once(monkeypatch):
    match_id = await _record()
    conn = sqlite3.connect("match_records.db")
    conn.execute(
        "UPDATE match_records SET curiosa_url_winner = ?, json_deck_data_winner = '{}' WHERE rowid = ?",
        ("https://curiosa.io/decks/aaa", match_id),
    )
    conn.commit()
    conn.close()

    async def fake_scrape(url):
        return DECK_A

    monkeypatch.setattr(elo_service, "scrape_curosa_async", fake_scrape)
    monkeypatch.setattr(elo_service, "_is_valid_deck_url", lambda url: bool(url) and "curiosa" in url)
    monkeypatch.setattr("asyncio.sleep", _no_sleep)
    await backfill_deck_data()
    row = _row(match_id)
    assert row["json_deck_data_winner"] == DECK_A
    assert row["winner_deck_id"] == deck_store.save_decks("decks.db", DECK_A)[0]


async def _no_sleep(*_a, **_k):
    return None


@pytest.mark.asyncio
async def test_index_new_only_picks_up_games_after_its_first_run():
    old = await _record()
    conn = sqlite3.connect("match_records.db")
    conn.execute("UPDATE match_records SET json_deck_data_winner = ? WHERE rowid = ?", (DECK_A, old))
    conn.commit()
    conn.close()

    # First run notes where the table ends; old rows are the backfill script's job
    assert deck_store.index_new("match_records.db", "decks.db") == {}
    assert _row(old)["winner_deck_id"] is None

    new = await _record()
    conn = sqlite3.connect("match_records.db")
    conn.execute(
        "UPDATE match_records SET json_deck_data_winner = ?, json_deck_data_loser = ? WHERE rowid = ?",
        (DECK_B, DECK_A_REORDERED, new),
    )
    conn.commit()
    conn.close()
    stats = deck_store.index_new("match_records.db", "decks.db")
    assert stats["ids_set"] == 2
    row = _row(new)
    assert row["winner_deck_id"] and row["loser_deck_id"]
    # Running again changes nothing
    assert deck_store.index_new("match_records.db", "decks.db").get("ids_set", 0) == 0


def test_new_season_table_gets_the_deck_id_columns():
    conn = sqlite3.connect("match_records.db")
    try:
        assert glicko2_season.create_season_match_table(conn)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(season_match_records)")}
        assert {"winner_deck_id", "loser_deck_id"} <= cols
    finally:
        conn.close()


@pytest.mark.asyncio
async def test_season_table_rows_keep_their_deck_ids_when_moved():
    match_id = await _record()
    w, l = await elo_service._save_decks_once(DECK_A, DECK_B)
    _write_deck_data("match_records", match_id, DECK_A, DECK_B, w, l)
    conn = sqlite3.connect("match_records.db")
    try:
        glicko2_season.create_season_match_table(conn)
        conn.commit()
        row = conn.execute(
            "SELECT winner_deck_id, loser_deck_id FROM season_match_records WHERE rowid = ?", (match_id,)
        ).fetchone()
    finally:
        conn.close()
    assert row == (w, l)


def test_bot_and_web_copies_match():
    import filecmp
    here = os.path.dirname(os.path.abspath(deck_store.__file__))
    web = os.path.join(here, "..", "..", "web-app", "services", "deck_store.py")
    assert filecmp.cmp(deck_store.__file__, web, shallow=False), "keep both deck_store.py copies identical"
