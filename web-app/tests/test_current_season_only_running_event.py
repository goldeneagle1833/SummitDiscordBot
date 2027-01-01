""""Current season" reads only the running season from season_match_records.

From Season 9 every season stays in season_match_records (never archived).
Once Season 10 starts, a "current" read of that table without naming the
season would count Season 9 games too.
"""

import json
import sqlite3

import pytest

from routes.api import avatars
from utils import match_tables

S9, S10 = 9, 10


@pytest.fixture(autouse=True)
def _paths(monkeypatch, match_db, elo_db):
    monkeypatch.setattr(avatars, "MATCH_RECORDS_DB_PATH", match_db)
    monkeypatch.setattr(avatars, "ELO_DB_PATH", elo_db)
    avatars.reset_rows_cache()
    yield
    avatars.reset_rows_cache()


def _deck(avatar):
    return json.dumps({"avatar": [{"name": avatar}], "spellbook": []})


def _events(elo_db, s10_active=True):
    conn = sqlite3.connect(str(elo_db))
    conn.execute(
        "INSERT INTO events (event_id, event_name, start_date, end_date, is_active)"
        " VALUES (?, 'Gothic Season 9', '2026-11-14 05:00:00', '2026-12-29 04:59:00', 0)", (S9,))
    if s10_active:
        conn.execute(
            "INSERT INTO events (event_id, event_name, start_date, end_date, is_active)"
            " VALUES (?, 'Season 10', '2026-12-29 05:00:00', NULL, 1)", (S10,))
    conn.commit()
    conn.close()


def _season_table(match_db):
    conn = sqlite3.connect(str(match_db))
    conn.execute("CREATE TABLE IF NOT EXISTS season_match_records AS SELECT * FROM match_records WHERE 0")
    if "event_id" not in {r[1] for r in conn.execute("PRAGMA table_info(season_match_records)")}:
        conn.execute("ALTER TABLE season_match_records ADD COLUMN event_id INTEGER")
    conn.commit()
    conn.close()


def _games(match_db, event_id, wins, losses, month):
    conn = sqlite3.connect(str(match_db))
    rows = []
    for i, won in enumerate([True] * wins + [False] * losses):
        me = ("111", "Pilot", _deck("Sparkmage"))
        them = ("222", "Rival", _deck("Druid"))
        w, l = (me, them) if won else (them, me)
        rows.append((w[0], w[1], l[0], l[1], w[2], l[2], f"2026-{month}-{i + 1:02d} 12:00:00", event_id))
    conn.executemany(
        "INSERT INTO season_match_records (winner_id, winner_display_name, losser_id, losser_display_name,"
        " json_deck_data_winner, json_deck_data_loser, timestamp, event_id, source)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Discord')",
        rows,
    )
    conn.commit()
    conn.close()


def _pilot(client, event):
    resp = client.get(f"/api/avatars/top-players?source=discord&event={event}&min_games=1&limit=16")
    assert resp.status_code == 200
    spark = {a["name"]: a for a in resp.get_json()["avatars"]}.get("Sparkmage")
    return (spark["players"][0]["wins"], spark["players"][0]["losses"]) if spark else None


def test_current_is_only_the_running_season(client, elo_db, match_db):
    _events(elo_db)
    _season_table(match_db)
    _games(match_db, S9, 9, 3, "11")
    _games(match_db, S10, 2, 1, "12")

    assert _pilot(client, "current") == (2, 1)
    assert _pilot(client, str(S9)) == (9, 3)
    assert _pilot(client, "all") == (11, 4)


def test_between_seasons_current_is_the_season_that_just_ended(client, elo_db, match_db):
    _events(elo_db, s10_active=False)
    _season_table(match_db)
    _games(match_db, 8, 4, 4, "10")  # an older season in the same table
    _games(match_db, S9, 9, 3, "11")

    assert _pilot(client, "current") == (9, 3)


def test_clause_is_empty_for_the_old_table(match_db):
    conn = sqlite3.connect(str(match_db))
    try:
        assert match_tables.current_season_clause(conn, "match_records") == ""
    finally:
        conn.close()


def test_clause_names_the_active_season(client, elo_db, match_db):
    _events(elo_db)
    _season_table(match_db)
    conn = sqlite3.connect(str(match_db))
    try:
        assert match_tables.current_season_clause(conn) == f" AND event_id = {S10}"
    finally:
        conn.close()


def test_player_avatar_page_current_and_past_season(client, elo_db, match_db):
    _events(elo_db)
    _season_table(match_db)
    _games(match_db, S9, 9, 3, "11")
    _games(match_db, S10, 2, 1, "12")

    def record(event):
        resp = client.get(f"/api/player/111/avatar/Sparkmage?event={event}")
        assert resp.status_code == 200, resp.get_json()
        data = resp.get_json()
        return data.get("wins"), data.get("losses")

    assert record("current") == (2, 1)
    assert record(str(S9)) == (9, 3)
