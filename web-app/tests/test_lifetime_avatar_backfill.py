"""Seasons 1-8 games filling in lifetime Avatar ratings (scripts/lifetime_avatar_backfill.py)."""

import glob
import importlib.util
import json
import sqlite3
from pathlib import Path

from services import glicko2_season as g2

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "lifetime_avatar_backfill.py"


def _script():
    spec = importlib.util.spec_from_file_location("backfill_script", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _deck(avatar):
    return json.dumps({"avatar": [{"name": avatar, "type": "Avatar"}]})


def _setup(tmp_path):
    match_db, elo_db = tmp_path / "match_records.db", tmp_path / "elo.db"
    e = sqlite3.connect(elo_db)
    e.execute("CREATE TABLE overall_standings (user_id INTEGER PRIMARY KEY, user_display_name TEXT, "
              "online_elo INTEGER DEFAULT 1500)")
    e.execute("CREATE TABLE events (event_id INTEGER PRIMARY KEY, event_name TEXT)")
    e.executemany("INSERT INTO events VALUES (?, ?)", [(7, "Season 7"), (9, "Season 9")])
    e.executemany("INSERT INTO overall_standings (user_id, user_display_name) VALUES (?, ?)",
                  [(1, "Ann"), (2, "Bob"), (3, "Cat")])
    g2.ensure_lifetime_schema(e)
    g2.freeze_lifetime(e, "2026-11-13T00:00:00")
    e.commit()

    m = sqlite3.connect(match_db)
    m.execute("""CREATE TABLE match_records_archive (
        archive_id INTEGER PRIMARY KEY AUTOINCREMENT, event_id INTEGER NOT NULL, original_match_id INTEGER, timestamp TEXT, winner_id INTEGER,
        winner_display_name TEXT, losser_id INTEGER, losser_display_name TEXT, match_type TEXT,
        winner_avatar TEXT, loser_avatar TEXT, json_deck_data TEXT,
        json_deck_data_winner TEXT, json_deck_data_loser TEXT)""")
    # The live archive's layout: archive_id key, no match_id column
    m.executemany("INSERT INTO match_records_archive (archive_id, event_id, timestamp, winner_id, "
                  "winner_display_name, losser_id, losser_display_name, match_type, winner_avatar, loser_avatar, "
                  "json_deck_data, json_deck_data_winner, json_deck_data_loser) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", [
        (1, 7, "2026-09-01T10:00:00+00:00", 1, "Ann old", 2, "Bob", "ranked", None, None, None, _deck("Witch"), _deck("Seer")),
        (2, 7, "2026-09-02T10:00:00", 1, "Ann old", 2, "Bob", None, "Witch", "Seer", None, None, None),
        (3, 7, "2026-09-03T10:00:00Z", 3, "Cat old", 1, "Ann old", "ranked", None, None, _deck("Geomancer"), None, _deck("Witch")),
        (4, 7, "2026-09-04T10:00:00", 1, "Ann", 2, "Bob", "ranked", None, None, None, _deck("Witch"), None),  # one Avatar
        (5, 7, "2026-09-05T10:00:00", 1, "Ann", 2, "Bob", "casual", "Witch", "Seer", None, None, None),     # not Ranked
    ])
    # One Season 9 game on the Glicko-2 lifetime ladder
    m.execute("""CREATE TABLE match_records (
        winner_id TEXT, losser_id TEXT, winner_display_name TEXT, losser_display_name TEXT,
        timestamp TEXT, match_type TEXT, winner_avatar TEXT, loser_avatar TEXT)""")
    g2.ensure_match_schema(m)
    m.execute("""INSERT INTO match_records (winner_id, losser_id, winner_display_name, losser_display_name,
                 timestamp, match_type, winner_avatar, loser_avatar, lifetime_system,
                 winner_lifetime_mult, loser_lifetime_mult)
                 VALUES ('2', '1', 'Bob', 'Ann', '2026-11-20T12:00:00', 'ranked', 'Seer', 'Witch', 'glicko2', 1, 1)""")
    m.commit()
    g2.rebuild_lifetime(e, m)
    e.commit()
    m.commit()
    e.close()
    m.close()
    return str(match_db), str(elo_db)


def _entries(elo_db):
    c = sqlite3.connect(elo_db)
    try:
        return {(r[0], r[1]): (r[2], r[3]) for r in c.execute(
            "SELECT user_id, avatar, elo, games FROM lifetime_avatar_standings")}
    finally:
        c.close()


def _player(elo_db):
    c = sqlite3.connect(elo_db)
    try:
        return c.execute("SELECT user_id, online_elo, online_games FROM overall_standings ORDER BY user_id").fetchall()
    finally:
        c.close()


def test_dry_run_writes_nothing(tmp_path):
    match_db, elo_db = _setup(tmp_path)
    before, players = _entries(elo_db), _player(elo_db)
    text = _script().run(match_db, elo_db)
    assert "DRY RUN" in text
    season7 = next(l for l in text.splitlines() if l.startswith("Season 7"))
    assert season7.split()[2:] == ["4", "3"]  # 4 Ranked games, 3 with both Avatars
    assert "Player lifetime ratings changed: 0" in text
    assert _entries(elo_db) == before and _player(elo_db) == players
    c = sqlite3.connect(elo_db)
    assert c.execute("SELECT COUNT(*) FROM lifetime_avatar_backfill").fetchone()[0] == 0
    c.close()
    assert not glob.glob(f"{elo_db}.before-lifetime-backfill-*")


def test_write_fills_in_avatar_entries_only_and_survives_rebuilds(tmp_path):
    match_db, elo_db = _setup(tmp_path)
    players = _player(elo_db)
    text = _script().run(match_db, elo_db, write=True, stamp="t1")
    assert "WRITTEN: 3 Seasons 1-8 games saved" in text
    assert glob.glob(f"{elo_db}.before-lifetime-backfill-t1") and glob.glob(f"{match_db}.before-lifetime-backfill-t1")

    after = _entries(elo_db)
    assert after[(1, "Witch")][1] == 4      # 3 old games + the Season 9 one
    assert after[(2, "Seer")][1] == 3
    assert after[(3, "Geomancer")][1] == 1  # only played in Season 7
    assert _player(elo_db) == players       # player lifetime ladder untouched

    # The Season 9 game's lifetime Avatar numbers now start from the filled-in entry
    m = sqlite3.connect(match_db)
    before_w, games_w = m.execute(
        "SELECT winner_avatar_lifetime_before, winner_avatar_lifetime_games FROM match_records").fetchone()
    m.close()
    assert games_w == 3 and before_w != 1500

    # Any later rebuild (after a match fix) keeps the old games
    e, m = sqlite3.connect(elo_db), sqlite3.connect(match_db)
    g2.rebuild_lifetime(e, m)
    e.commit()
    e.close()
    m.close()
    assert _entries(elo_db) == after

    # Running it again gives the same numbers
    _script().run(match_db, elo_db, write=True, stamp="t2")
    assert _entries(elo_db) == after


def test_entry_only_from_old_seasons_takes_the_current_name(tmp_path):
    match_db, elo_db = _setup(tmp_path)
    _script().run(match_db, elo_db, write=True, stamp="t1")
    c = sqlite3.connect(elo_db)
    name = c.execute(
        "SELECT user_display_name FROM lifetime_avatar_standings WHERE user_id = 3 AND avatar = 'Geomancer'"
    ).fetchone()[0]
    c.close()
    assert name == "Cat"  # not the Season 7 "Cat old"
