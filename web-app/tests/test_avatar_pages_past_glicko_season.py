"""Avatar pages filtered to an ended Glicko-2 season (Season 9 on).

Seasons 1-8 were moved to match_records_archive at season end. From Season 9
every game stays in season_match_records tagged with its event_id and is never
archived, so picking an ended Season 9 on Top 16 Players / Win Rates / an
Avatar page found nothing while those pages only read the archive.
"""

import json
import sqlite3

import pytest

from routes.api import avatars

SEASON9 = 9


@pytest.fixture(autouse=True)
def _fresh_rows_cache(monkeypatch, match_db, elo_db):
    monkeypatch.setattr(avatars, "MATCH_RECORDS_DB_PATH", match_db)
    monkeypatch.setattr(avatars, "ELO_DB_PATH", elo_db)
    avatars.reset_rows_cache()
    yield
    avatars.reset_rows_cache()


def _deck(avatar):
    return json.dumps({"avatar": [{"name": avatar}], "spellbook": []})


def _setup(elo_db, match_db, *, archived=False):
    conn = sqlite3.connect(str(elo_db))
    conn.execute(
        "INSERT INTO events (event_id, event_name, start_date, end_date, is_active)"
        " VALUES (?, 'Gothic Season 9', '2026-11-14', '2026-12-29', 0)",
        (SEASON9,),
    )
    conn.commit()
    conn.close()

    conn = sqlite3.connect(str(match_db))
    # Same layout as match_records plus the event tag (as glicko2_season adds it).
    for table in ("season_match_records", "match_records_archive"):
        conn.execute(f"CREATE TABLE IF NOT EXISTS {table} AS SELECT * FROM match_records WHERE 0")
        if "event_id" not in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN event_id INTEGER")
    table = "match_records_archive" if archived else "season_match_records"
    rows = []
    for i in range(12):
        won = i < 9
        me = ("111", "Pilot", _deck("Sparkmage"))
        them = ("222", "Rival", _deck("Druid"))
        w, l = (me, them) if won else (them, me)
        rows.append((w[0], w[1], l[0], l[1], w[2], l[2], f"2026-11-{i + 15:02d} 12:00:00", SEASON9))
    # A PSO/external game in the same season must not count as Discord.
    rows_ext = [("333", "Outsider", "111", "Pilot", _deck("Sparkmage"), _deck("Sparkmage"),
                 "2026-11-30 12:00:00", SEASON9)]
    conn.executemany(
        f"INSERT INTO {table} (winner_id, winner_display_name, losser_id, losser_display_name,"
        " json_deck_data_winner, json_deck_data_loser, timestamp, event_id, source)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Discord')",
        rows,
    )
    if not archived:
        conn.executemany(
            f"INSERT INTO {table} (winner_id, winner_display_name, losser_id, losser_display_name,"
            " json_deck_data_winner, json_deck_data_loser, timestamp, event_id, source)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'PSO')",
            rows_ext,
        )
    conn.commit()
    conn.close()


def _top(client, avatar="Sparkmage"):
    resp = client.get(f"/api/avatars/top-players?source=discord&event={SEASON9}&min_games=10&limit=16")
    assert resp.status_code == 200
    by_avatar = {a["name"]: a for a in resp.get_json()["avatars"]}
    return by_avatar.get(avatar)


def test_top16_finds_ended_season_in_season_table(client, elo_db, match_db):
    _setup(elo_db, match_db)
    spark = _top(client)
    assert spark is not None, "Season 9 games in season_match_records were not read"
    pilot = spark["players"][0]
    assert pilot["player_id"] == "111"
    # 12 Discord games only; the PSO game in the same season is left out.
    assert (pilot["wins"], pilot["losses"]) == (9, 3)


def test_top16_still_reads_archived_seasons(client, elo_db, match_db):
    _setup(elo_db, match_db, archived=True)
    spark = _top(client)
    assert spark is not None
    assert (spark["players"][0]["wins"], spark["players"][0]["losses"]) == (9, 3)


def test_matchups_and_avatar_page_read_season_table(client, elo_db, match_db):
    _setup(elo_db, match_db)
    conn = sqlite3.connect(str(match_db))
    try:
        rows, new_cols = avatars._collect_discord_rows(conn.cursor(), str(SEASON9))
    finally:
        conn.close()
    assert new_cols and len(rows) == 12

    resp = client.get(f"/api/avatar/Sparkmage?event={SEASON9}&source=discord")
    assert resp.status_code == 200
    data = resp.get_json()
    assert (data.get("wins"), data.get("losses")) == (9, 3)
