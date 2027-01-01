"""Dragonlord ladder: one Glicko-2 rating per (player, champion dragon)."""

import json
import sqlite3

import pytest

from services import dragonlord_ladder as dl

DRAGONS = {"ignis rex", "talamh dreig"}


def _deck(*collection):
    return json.dumps({
        "avatar": [{"name": "Dragonlord"}],
        "spellbook": [{"name": "Colicky Dragonettes", "rarity": "Exceptional", "type": "Minion"}],
        "sideboard": [{"name": n, "rarity": "Unique", "type": "Minion"} for n in collection],
    })


def _game(mid, w, l, ts, w_deck, l_deck, w_name=None, l_name=None):
    return {"match_id": mid, "winner_id": w, "winner_name": w_name or f"P{w}", "loser_id": l,
            "loser_name": l_name or f"P{l}", "timestamp": ts, "winner_deck": w_deck, "loser_deck": l_deck}


def test_champion_is_the_one_unique_dragon_in_the_collection():
    assert dl.deck_champion(_deck("Ignis Rex", "Boudicca"), DRAGONS) == "Ignis Rex"
    assert dl.deck_champion(_deck("Boudicca"), DRAGONS) is None
    assert dl.deck_champion(_deck("Ignis Rex", "Talamh Dreig"), DRAGONS) is None
    # Without catalog sub types: any Unique minion in the collection
    assert dl.deck_champion(_deck("Ignis Rex"), None) == "Ignis Rex"


def test_each_player_champion_pair_is_its_own_entry():
    games = [
        _game(1, "1", "2", "2026-12-22 10:00:00", _deck("Ignis Rex"), _deck("Talamh Dreig")),
        _game(2, "1", "2", "2026-12-22T11:00:00+00:00", _deck("Talamh Dreig"), _deck("Talamh Dreig")),
        _game(3, "2", "1", "2026-12-22 12:00:00", _deck("Talamh Dreig"), _deck("Ignis Rex"), l_name="Bruce"),
    ]
    ladder = dl.build_ladder(games, DRAGONS)
    rows = {(r["player_id"], r["champion"]): r for r in ladder["standings"]}
    assert set(rows) == {("1", "Ignis Rex"), ("1", "Talamh Dreig"), ("2", "Talamh Dreig")}
    assert (rows[("1", "Ignis Rex")]["wins"], rows[("1", "Ignis Rex")]["losses"]) == (1, 1)
    assert rows[("2", "Talamh Dreig")]["games"] == 3
    # Latest name is used for the player tag
    assert rows[("1", "Ignis Rex")]["player_name"] == "Bruce"
    assert ladder["stats"] == {"games": 3, "players": 2, "entries": 3, "champions": 2}
    # Nobody has 8 games yet: provisional like the main board, no rating or rank
    assert all(r["rank"] is None and r["provisional"] and r["event_elo"] is None for r in ladder["standings"])
    row = rows[("1", "Ignis Rex")]
    assert (row["id"], row["name"], row["avatar"], row["entry_id"]) == ("1", "Bruce", "Ignis Rex", "1:Ignis Rex")


def test_winners_rise_and_ranks_need_eight_games():
    games = [
        _game(i, "1", "2", f"2026-12-{10 + i} 10:00:00", _deck("Ignis Rex"), _deck("Talamh Dreig"))
        for i in range(8)
    ]
    rows = dl.build_ladder(games, DRAGONS)["standings"]
    assert [(r["champion"], r["rank"]) for r in rows] == [("Ignis Rex", 1), ("Talamh Dreig", 2)]
    assert rows[0]["event_elo"] > 1500 > rows[1]["event_elo"]
    assert dl.build_ladder(games[:7], DRAGONS)["standings"][0]["provisional"]


def test_games_without_a_clear_champion_are_skipped():
    games = [_game(1, "1", "2", "2026-12-22 10:00:00", _deck(), _deck("Ignis Rex"))]
    ladder = dl.build_ladder(games, DRAGONS)
    assert ladder["standings"] == [] and ladder["stats"]["games"] == 0


@pytest.fixture
def dbs(tmp_path, monkeypatch):
    from services import shared_stats_cache

    monkeypatch.setattr(shared_stats_cache, "CACHE_DIR", tmp_path / "stats-cache")
    match_db, elo_db = tmp_path / "match_records.db", tmp_path / "elo.db"
    conn = sqlite3.connect(match_db)
    # Like production: no match_id column, games are addressed by rowid
    conn.execute("""CREATE TABLE match_records (
        winner_id TEXT, winner_display_name TEXT,
        losser_id TEXT, losser_display_name TEXT, timestamp TEXT, match_type TEXT,
        json_deck_data_winner TEXT, json_deck_data_loser TEXT)""")
    conn.executemany(
        "INSERT INTO match_records VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("1", "Ann", "2", "Ben", "2026-12-22 10:00:00", "dragonlord", _deck("Ignis Rex"), _deck("Talamh Dreig")),
            ("1", "Ann", "2", "Ben", "2026-12-22 11:00:00", "ranked", _deck("Ignis Rex"), _deck("Talamh Dreig")),
        ],
    )
    conn.commit()
    conn.close()
    conn = sqlite3.connect(elo_db)
    conn.execute("CREATE TABLE card_catalog (name TEXT, rarity TEXT, sub_types TEXT)")
    conn.executemany("INSERT INTO card_catalog VALUES (?, ?, ?)", [
        ("Ignis Rex", "Unique", "Dragon"), ("Talamh Dreig", "Unique", "Dragon"), ("Boudicca", "Unique", "Mortal"),
    ])
    conn.commit()
    conn.close()
    dl.clear_cache()
    yield match_db, elo_db
    dl.clear_cache()


def test_leaderboard_reads_only_dragonlord_games(dbs):
    ladder = dl.leaderboard(*dbs)
    assert ladder["stats"]["games"] == 1
    assert [(r["champion"], r["player_name"]) for r in ladder["standings"]] == [
        ("Ignis Rex", "Ann"), ("Talamh Dreig", "Ben"),
    ]


def test_leaderboard_is_built_once_and_shared(dbs, monkeypatch):
    # Production 2026-12-31: rebuilt per worker every minute at 7 s a build
    calls = []
    real = dl.build_leaderboard
    monkeypatch.setattr(dl, "build_leaderboard", lambda *a: calls.append(1) or real(*a))
    first = dl.leaderboard(*dbs)
    dl.clear_cache()  # a fresh worker: nothing in memory, reads the saved copy
    again = dl.leaderboard(*dbs)
    assert len(calls) == 1
    assert again["stats"] == first["stats"]


def test_match_type_index_serves_the_dragonlord_query(tmp_path):
    from migrations.add_match_records_indexes import migrate

    db = tmp_path / "m.db"
    conn = sqlite3.connect(db)
    for table in ("match_records", "season_match_records"):
        conn.execute(f"""CREATE TABLE {table} (winner_id TEXT, losser_id TEXT, timestamp TEXT,
            match_type TEXT, json_deck_data_winner TEXT, json_deck_data_loser TEXT)""")
    conn.commit()
    conn.close()
    migrate(db)
    conn = sqlite3.connect(db)
    for table in ("match_records", "season_match_records"):
        plan = " ".join(str(r[-1]) for r in conn.execute(
            f"EXPLAIN QUERY PLAN SELECT rowid FROM {table} WHERE match_type = ? ORDER BY timestamp",
            ("dragonlord",),
        ))
        assert "match_type" in plan and "SCAN" not in plan.split("USING")[0].replace("TEMP B-TREE", ""), plan
    conn.close()


def test_api(client, monkeypatch):
    monkeypatch.setattr(dl, "leaderboard", lambda: {"standings": [], "stats": {"games": 0}})
    data = client.get("/api/leaderboard/dragonlord").get_json()
    assert data["standings"] == [] and data["queue_open"] is False


def test_api_still_answers_queue_open_when_the_ladder_fails(client, monkeypatch):
    # Production 2026-12-22: a 500 here hid the home page tab even with the queue on
    def boom():
        raise RuntimeError("database is locked")

    monkeypatch.setattr(dl, "leaderboard", boom)
    monkeypatch.setattr("services.pilots.is_pilot_active", lambda name, user_id=None: True)
    resp = client.get("/api/leaderboard/dragonlord")
    data = resp.get_json()
    assert resp.status_code == 200
    assert data["queue_open"] is True and data["standings"] == [] and data["unavailable"] is True


def test_catalog_with_odd_values_still_reads():
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE card_catalog (name, rarity, sub_types)")
    conn.executemany("INSERT INTO card_catalog VALUES (?, ?, ?)", [
        ("Ignis Rex", "Unique", "Dragon"), (None, "Unique", "Dragon"), ("Odd", 3, 7),
    ])
    assert dl.unique_dragon_names(conn) == {"ignis rex"}


def test_rows_carry_the_dragon_card_image():
    games = [_game(1, "1", "2", "2026-12-10 10:00:00", _deck("Ignis Rex"), _deck("Talamh Dreig"))]
    ladder = dl.add_champion_images(
        dl.build_ladder(games, DRAGONS), {dl.card_image_key("Ignis Rex"): "bet-ignis_rex-b-s.webp"}
    )
    images = {r["champion"]: r["champion_image"] for r in ladder["standings"]}
    assert images == {"Ignis Rex": "bet-ignis_rex-b-s.webp", "Talamh Dreig": None}
    assert {c["champion"]: c["champion_image"] for c in ladder["champions"]}["Ignis Rex"] == "bet-ignis_rex-b-s.webp"


def test_same_dragon_in_different_decks_counts_for_one_entry():
    # Bruce 2026-12-22: the entry is player + champion dragon, never the deck link
    deck_a = json.loads(_deck("Ignis Rex"))
    deck_a["url"] = "https://curiosa.io/decks/aaa"
    deck_b = json.loads(_deck("Ignis Rex", "Boudicca"))
    deck_b["url"] = "https://curiosa.io/decks/bbb"
    deck_b["spellbook"].append({"name": "Firebolts", "rarity": "Ordinary", "type": "Magic"})
    games = [
        _game(1, "1", "2", "2026-12-10 10:00:00", json.dumps(deck_a), _deck("Talamh Dreig")),
        _game(2, "1", "2", "2026-12-11 10:00:00", json.dumps(deck_b), _deck("Talamh Dreig")),
        _game(3, "2", "1", "2026-12-12 10:00:00", _deck("Talamh Dreig"), _deck("Ignis Rex")),
    ]
    rows = [r for r in dl.build_ladder(games, DRAGONS)["standings"] if r["player_id"] == "1"]
    assert [(r["champion"], r["wins"], r["losses"]) for r in rows] == [("Ignis Rex", 2, 1)]


def test_champion_in_the_maybe_board_counts():
    deck = json.dumps({"avatar": [{"name": "Dragonlord"}], "sideboard": [],
                       "maybeboard": [{"name": "Ignis Rex", "rarity": "Unique", "type": "Minion"}]})
    assert dl.deck_champion(deck, DRAGONS) == "Ignis Rex"
