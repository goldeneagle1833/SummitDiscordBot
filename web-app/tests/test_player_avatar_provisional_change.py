"""The player Avatar page shows the avatar entry's change in Avatar-mode Glicko-2 seasons.

Its match list once showed the player-ladder change, so a player with 9+
games overall saw gains on an avatar that was still provisional (n/8).
"""

import json
import sqlite3

from services import glicko2_season as g2
from tests.conftest import seed_elo_data

EVENT_ID = 9


def _deck(avatar):
    return json.dumps({"avatar": [{"name": avatar, "type": "Avatar"}]})


def _season(elo_db, match_db):
    """Player 1: 5 games on Witch, then 5 on Pathfinder (player ladder 10 games, Pathfinder 5)."""
    seed_elo_data(elo_db, [{"user_id": "1", "name": "P1"}, {"user_id": "2", "name": "P2"}])
    conn = sqlite3.connect(str(elo_db))
    conn.execute(
        "INSERT INTO events (event_id, event_name, start_date, is_active, elo_mode, rating_system) "
        "VALUES (?, 'Season 9', '2027-01-01T00:00:00', 1, 'avatar', 'glicko2')",
        (EVENT_ID,),
    )
    conn.commit()
    conn.close()

    conn = sqlite3.connect(str(match_db))
    g2.create_season_match_table(conn)
    if "replay_url" not in {r[1] for r in conn.execute("PRAGMA table_info(season_match_records)")}:
        conn.execute("ALTER TABLE season_match_records ADD COLUMN replay_url TEXT")  # the bot adds it live
    for i in range(10):
        avatar = "Witch" if i < 5 else "Pathfinder"
        conn.execute(
            """INSERT INTO season_match_records
               (winner_id, winner_display_name, losser_id, losser_display_name,
                winner_elo_change, loser_elo_change, timestamp, source, match_type,
                json_deck_data_winner, json_deck_data_loser, event_id, rating_system,
                winner_avatar, loser_avatar)
               VALUES ('1', 'P1', '2', 'P2', 16, -16, ?, 'Discord', 'ranked', ?, ?, ?, 'glicko2', ?, 'Druid')""",
            (f"2027-01-02T10:{i:02d}:00", _deck(avatar), _deck("Druid"), EVENT_ID, avatar),
        )
    conn.commit()
    conn.close()

    elo_conn, match_conn = sqlite3.connect(str(elo_db)), sqlite3.connect(str(match_db))
    g2.rebuild_season(elo_conn, match_conn, g2.get_event(elo_conn))
    elo_conn.commit()
    match_conn.commit()
    elo_conn.close()
    match_conn.close()


def test_provisional_avatar_hides_changes_even_when_player_ladder_is_settled(client, elo_db, match_db):
    _season(elo_db, match_db)

    data = client.get("/api/player/1/avatar/Pathfinder?event=current").get_json()

    matches = data["matches"]
    assert len(matches) == 5
    # Player ladder games 6-10 (9 and 10 settled there), but Pathfinder has only 5
    assert all(m["elo_change"] is None and m.get("elo_change_hidden") is True for m in matches)


def test_settled_avatar_shows_the_avatar_change(client, elo_db, match_db):
    _season(elo_db, match_db)
    conn = sqlite3.connect(str(match_db))
    expected = {
        ts: change for ts, change in conn.execute(
            "SELECT timestamp, loser_avatar_elo_change FROM season_match_records"
        )
    }
    conn.close()

    # Player 2 played all 10 on Druid: games 9 and 10 settled, avatar change shown
    data = client.get("/api/player/2/avatar/Druid?event=current").get_json()

    matches = sorted(data["matches"], key=lambda m: m["date"])
    assert [m.get("elo_change_hidden", False) for m in matches] == [True] * 8 + [False] * 2
    for m in matches[8:]:
        assert m["elo_change"] == expected[m["date"]]


def test_match_history_page_shows_the_avatar_change(client, elo_db, match_db):
    """/api/match-history: Avatar-mode games show each side's avatar change, hidden while provisional."""
    _season(elo_db, match_db)
    conn = sqlite3.connect(str(match_db))
    stored = {
        ts: (w, l) for ts, w, l in conn.execute(
            "SELECT timestamp, winner_avatar_elo_change, loser_avatar_elo_change FROM season_match_records"
        )
    }
    conn.close()

    matches = sorted(client.get("/api/match-history?date=2027-01-02").get_json(),
                     key=lambda m: m["timestamp"])

    assert len(matches) == 10
    # Player 1: Witch games 1-5, then Pathfinder 1-5, all provisional on the avatar
    # (games 9 and 10 settled on the player ladder used to show here)
    assert all(m["winner_elo_change"] is None and m["winner_elo_change_hidden"] for m in matches)
    # Player 2: Druid all ten, so games 9 and 10 show Druid's change
    assert [m.get("loser_elo_change_hidden", False) for m in matches] == [True] * 8 + [False] * 2
    for m in matches[8:]:
        assert m["loser_elo_change"] == stored[m["timestamp"]][1]
