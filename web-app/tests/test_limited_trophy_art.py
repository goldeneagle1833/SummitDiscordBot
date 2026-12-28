"""Limited leaderboard: trophy run Avatar/background art and per-player trophies."""

import json
import sqlite3

import pytest

import repositories.limited_repo as limited_repo
import services.limited_run_art as run_art_mod
import webapp_config
from services.limited_run_art import run_art


def _deck(avatar, spells):
    return json.dumps({
        "avatar": [{"name": avatar, "type": "Avatar"}],
        "spellbook": [
            {"name": n, "cost": c, "quantity": q, "type": "Minion", "elements": e} for n, c, q, e in spells
        ],
        "atlas": [{"name": "Spire", "type": "Site", "elements": "Water"}],
    })


@pytest.fixture(autouse=True)
def images(monkeypatch):
    monkeypatch.setattr(run_art_mod, "get_card_image_map", lambda: {"mountain_giant": "bet-mountain_giant-b-s.webp", "lavamancer": "pre-lavamancer-b-s.webp"})


def test_real_avatar_is_the_background():
    art = run_art(_deck("Sparkmage", [("Mountain Giant", 7, 1, "Earth")]))
    assert art == {"avatar": "Sparkmage", "avatar_image": None, "art_card": None, "art_image": None,
                   "elements": ["Earth", "Water"]}


def test_avatar_card_picture_is_the_fallback_art():
    assert run_art(_deck("Lavamancer", []))["avatar_image"] == "pre-lavamancer-b-s.webp"


def test_spellslinger_uses_costliest_spell():
    art = run_art(_deck("Spellslinger", [("Pit Vipers", 2, 3, "Fire"), ("Mountain Giant", 7, 1, "Earth"),
                                         ("Wicker Manikin", 1, 1, "")]))
    assert art["avatar"] == "Spellslinger"
    assert art["art_card"] == "Mountain Giant"
    assert art["art_image"] == "bet-mountain_giant-b-s.webp"


def test_cost_tie_takes_more_copies_and_missing_image_is_none():
    art = run_art(_deck("Spellslinger", [("Apprentice Wizard", 3, 1, "Air"), ("Sea Serpent", 3, 2, "Water")]))
    assert art["art_card"] == "Sea Serpent"
    assert art["art_image"] is None


@pytest.mark.parametrize("bad", [None, "", "{}", "not json"])
def test_unreadable_deck_is_empty(bad):
    assert run_art(bad) == {"avatar": None, "avatar_image": None, "art_card": None, "art_image": None, "elements": []}


@pytest.fixture()
def dbs(tmp_path, monkeypatch):
    monkeypatch.setattr(webapp_config, "ELO_DB_PATH", tmp_path / "elo.db")
    monkeypatch.setattr(webapp_config, "MATCH_RECORDS_DB_PATH", tmp_path / "match_records.db")
    limited_repo.create_limited_tables()
    limited_repo.create_limited_archive_tables()
    conn = sqlite3.connect(str(tmp_path / "match_records.db"))
    # Archive layout as the bot creates it (discord-bot/repositories/limited_repo.py)
    conn.execute(
        """CREATE TABLE limited_arena_runs_archive (archive_id INTEGER PRIMARY KEY AUTOINCREMENT,
               event_id INTEGER NOT NULL, original_run_id INTEGER, user_id INTEGER, user_display_name TEXT,
               deck_url TEXT, wins INTEGER, losses INTEGER, starting_elo INTEGER, status TEXT,
               created_at TEXT, completed_at TEXT, archived_at TEXT)"""
    )
    runs = [
        # run_id, user, deck, wins, losses, status, completed
        (1, 100, _deck("Sparkmage", [("Mountain Giant", 7, 1, "Earth")]), 4, 0, "completed", "2026-12-20T10:00"),
        (2, 100, _deck("Spellslinger", [("Mountain Giant", 7, 1, "Earth")]), 4, 1, "completed", "2026-12-24T10:00"),
        (3, 100, _deck("Geomancer", []), 2, 3, "completed", "2026-12-25T10:00"),
        (4, 200, _deck("Deathspeaker", []), 3, 1, "active", None),
        (5, 400, "", 4, 0, "completed", "2026-12-21T10:00"),
        (6, 400, _deck("Lavamancer", []), 1, 3, "completed", "2026-12-23T10:00"),
    ]
    for r in runs:
        conn.execute(
            """INSERT INTO limited_arena_runs (run_id, user_id, user_display_name, deck_url, json_deck_data,
                   wins, losses, status, created_at, completed_at)
               VALUES (?, ?, 'P', 'https://curiosa.io/decks/x', ?, ?, ?, ?, '2026-12-01', ?)""",
            r,
        )
    conn.execute(
        """INSERT INTO limited_arena_runs_archive (event_id, original_run_id, user_id, user_display_name,
               deck_url, wins, losses, status, created_at, completed_at, archived_at)
           VALUES (1, 9, 300, 'Old', 'u', 4, 0, 'completed', '2026-10-01', '2026-10-02', '2026-10-03')"""
    )
    conn.commit()
    conn.close()


def test_trophy_runs_carry_art(dbs):
    runs = limited_repo.get_trophy_runs()
    assert [r["run_id"] for r in runs] == [2, 5, 1]
    assert runs[0]["art_card"] == "Mountain Giant"
    assert runs[0]["user_id"] == "100"  # strings: Discord ids overflow JS numbers
    assert runs[2]["avatar"] == "Sparkmage"


def test_trophy_summary_counts_and_newest_art(dbs):
    s = limited_repo.get_trophy_summary_by_user(include_archived=True)
    assert s["100"]["trophies"] == 2
    assert s["100"]["last_trophy"]["avatar"] == "Spellslinger"
    assert s["100"]["last_trophy"]["art_image"] == "bet-mountain_giant-b-s.webp"
    assert s["100"]["last_trophy"]["from_trophy"] is True
    assert s["300"] == {"trophies": 1, "last_trophy": None}
    # Trophy run kept no deck: newest run with one stands in
    assert s["400"]["trophies"] == 1
    assert s["400"]["last_trophy"]["avatar"] == "Lavamancer"
    assert s["400"]["last_trophy"]["from_trophy"] is False
    # No trophies, active run only: art but no trophies
    assert s["200"]["trophies"] == 0
    assert "300" not in limited_repo.get_trophy_summary_by_user(include_archived=False)


def test_leaderboard_rows_carry_trophies(dbs):
    from services.leaderboard import LeaderboardService

    conn = sqlite3.connect(str(webapp_config.ELO_DB_PATH))
    conn.execute("INSERT INTO limited_elo VALUES (100, 'P', 1600, 1650)")
    conn.commit()
    conn.close()
    conn = sqlite3.connect(str(webapp_config.MATCH_RECORDS_DB_PATH))
    conn.execute(
        """INSERT INTO limited_match_records (winner_id, winner_display_name, loser_id, loser_display_name,
               did_win, timestamp) VALUES (100, 'P', 200, 'Q', 1, '2026-12-20')"""
    )
    conn.commit()
    conn.close()
    rows = LeaderboardService().get_limited_leaderboard(view="lifetime")
    assert len(rows) == 1
    assert rows[0]["trophies"] == 2
    assert rows[0]["last_trophy"]["art_card"] == "Mountain Giant"


def test_limited_endpoint_saved_copy_keeps_pilot_gate(admin_session, monkeypatch):
    from services.leaderboard import LeaderboardService

    calls = []

    def fake(self, view="lifetime"):
        calls.append(view)
        return [{"user_id": "1", "trophies": 0}]

    monkeypatch.setattr(LeaderboardService, "get_limited_leaderboard", fake)
    first = admin_session.get("/api/leaderboard/limited")
    assert first.status_code == 200
    assert first.get_json()["leaderboard"] == [{"user_id": "1", "trophies": 0}]
    assert admin_session.get("/api/leaderboard/limited").status_code == 200
    assert calls == ["lifetime"]  # second call served from the saved copy
    # A viewer outside the pilot is still turned away, saved copy or not
    with admin_session.session_transaction() as sess:
        sess.clear()
    monkeypatch.setattr("services.pilots.is_pilot_active_for_viewer", lambda key: False)
    assert admin_session.get("/api/leaderboard/limited").status_code == 403
