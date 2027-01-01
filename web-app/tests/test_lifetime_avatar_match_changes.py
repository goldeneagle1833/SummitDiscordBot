"""Match history's lifetime avatar change (get_player_avatar_changes values 8-15)."""

import sqlite3

from services.avatar_elo import get_player_avatar_changes

COLUMNS = (
    "timestamp TEXT, winner_id INTEGER, losser_id INTEGER, "
    "winner_avatar_elo_change INTEGER, loser_avatar_elo_change INTEGER, "
    "winner_avatar_games INTEGER, loser_avatar_games INTEGER, "
    "winner_avatar_elo_after INTEGER, loser_avatar_elo_after INTEGER"
)
LIFETIME = (
    ", winner_avatar_lifetime_change INTEGER, loser_avatar_lifetime_change INTEGER, "
    "winner_avatar_lifetime_after INTEGER, loser_avatar_lifetime_after INTEGER, "
    "winner_avatar_lifetime_before INTEGER, loser_avatar_lifetime_before INTEGER, "
    "winner_avatar_lifetime_games INTEGER, loser_avatar_lifetime_games INTEGER"
)


def _db(tmp_path, lifetime=True):
    path = tmp_path / "m.db"
    conn = sqlite3.connect(path)
    conn.execute(f"CREATE TABLE season_match_records ({COLUMNS}{LIFETIME if lifetime else ''})")
    return path, conn


def test_lifetime_values_follow_the_season_ones(tmp_path):
    path, conn = _db(tmp_path)
    # Winner settled on lifetime (20 games), loser still provisional (5)
    conn.execute(
        "INSERT INTO season_match_records VALUES ('2027-01-02', 1, 2, 12, -12, 10, 10, 1612, 1488, "
        "9, -20, 1709, 1480, 1700, 1500, 20, 5)"
    )
    conn.commit()
    conn.close()
    found = get_player_avatar_changes(1, path)[("2027-01-02", "1", "2")]
    assert found[:8] == (12, -12, False, False, 1600, 1500, 1612, 1488)
    # winner change/before/after shown, loser hidden while provisional
    assert found[8:] == (9, None, 1700, None, 1709, None, False, True)


def test_no_lifetime_columns_means_no_lifetime_values(tmp_path):
    path, conn = _db(tmp_path, lifetime=False)
    conn.execute("INSERT INTO season_match_records VALUES ('2027-01-02', 1, 2, 12, -12, 10, 10, 1612, 1488)")
    conn.commit()
    conn.close()
    found = get_player_avatar_changes(1, path)[("2027-01-02", "1", "2")]
    assert found[8:] == (None,) * 6 + (False, False)
