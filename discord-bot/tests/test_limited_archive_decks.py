"""Archiving a Limited season keeps the card lists, and seasons save their format."""

import json
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from repositories import limited_repo  # noqa: E402


@pytest.fixture()
def fresh_dbs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    limited_repo.create_limited_tables()
    return tmp_path


DECK = json.dumps({"avatar": [], "spellbook": [{"name": "Accusation", "quantity": 1}]})


def test_archiving_keeps_run_card_lists_and_copies_them_onto_games(fresh_dbs):
    run_a = limited_repo.create_arena_run(1, "A", "https://playsorceryonline.com/?deck=1", DECK, 1500)
    run_b = limited_repo.create_arena_run(2, "B", "https://playsorceryonline.com/?deck=2", "{}", 1500)
    conn = sqlite3.connect("match_records.db")
    conn.execute(
        """INSERT INTO limited_match_records (winner_id, loser_id, timestamp, json_deck_data_winner,
               json_deck_data_loser, winner_run_id, loser_run_id) VALUES (1, 2, '2026-12-03T12:00:00', '{}', '{}', ?, ?)""",
        (run_a, run_b))
    conn.commit()
    conn.close()

    assert limited_repo.archive_limited_matches(5, "2026-12-17T00:00:00") == 1
    assert limited_repo.archive_limited_arena_runs(5, "2026-12-17T00:00:00") == 2

    conn = sqlite3.connect("match_records.db")
    game = conn.execute("SELECT json_deck_data_winner, json_deck_data_loser FROM limited_match_records_archive").fetchone()
    runs = dict(conn.execute("SELECT original_run_id, json_deck_data FROM limited_arena_runs_archive"))
    conn.close()
    assert game == (DECK, "{}")
    assert runs == {run_a: DECK, run_b: "{}"}


def test_old_run_archive_gets_the_card_list_column(fresh_dbs):
    conn = sqlite3.connect("match_records.db")
    conn.execute("""CREATE TABLE limited_arena_runs_archive (archive_id INTEGER PRIMARY KEY AUTOINCREMENT,
        event_id INTEGER NOT NULL, original_run_id INTEGER, user_id INTEGER, user_display_name TEXT,
        deck_url TEXT, wins INTEGER, losses INTEGER, starting_elo INTEGER, status TEXT, created_at TEXT,
        completed_at TEXT, archived_at TEXT)""")
    conn.commit()
    conn.close()
    limited_repo.create_limited_archive_tables()
    conn = sqlite3.connect("match_records.db")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(limited_arena_runs_archive)")}
    conn.close()
    assert "json_deck_data" in cols


def test_season_saves_and_updates_its_format(fresh_dbs):
    event = limited_repo.start_limited_event("Season 5", "Frogimago's Cube")
    assert event["format"] == "Frogimago's Cube"
    assert limited_repo.set_limited_event_format("Gothic")["format"] == "Gothic"
    conn = sqlite3.connect("elo.db")
    assert conn.execute("SELECT format FROM limited_events WHERE event_id = ?", (event["event_id"],)).fetchone() == ("Gothic",)
    conn.close()


def test_season_name_and_format_split():
    from cogs.lfg.cog import split_season_format
    assert split_season_format("Season 5 format: Frogimago's Cube") == ("Season 5", "Frogimago's Cube")
    assert split_season_format("Gothic season") == ("Gothic season", None)
