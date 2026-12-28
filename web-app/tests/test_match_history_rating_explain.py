"""Profile match history carries the avatar ratings at game time, to explain each change."""

import sqlite3

from tests.conftest import seed_elo_data
from tests.test_avatar_elo_mode import _seed_avatar_match, avatar_db  # noqa: F401 (fixture)


def _set_games(match_db, w_games, l_games):
    conn = sqlite3.connect(str(match_db))
    cols = {row[1] for row in conn.execute("PRAGMA table_info(match_records)")}
    for col in ("winner_avatar_games", "loser_avatar_games"):
        if col not in cols:  # the bot's live table has them
            conn.execute(f"ALTER TABLE match_records ADD COLUMN {col} INTEGER")
    conn.execute("UPDATE match_records SET winner_avatar_games = ?, loser_avatar_games = ?",
                 (w_games, l_games))
    conn.commit()
    conn.close()


def test_loss_shows_own_before_after_and_opponent_rating(client, avatar_db):  # noqa: F811
    elo_db, match_db = avatar_db
    seed_elo_data(elo_db, [{"user_id": "1", "name": "Alice"}, {"user_id": "2", "name": "Bob"}])
    _seed_avatar_match(match_db, "1", "Imposter", "2", "Witch", w_after=1530, l_after=1598,
                       w_change=18, l_change=-22)
    _set_games(match_db, 15, 30)

    m = client.get("/api/player/2?event=current").get_json()["matches"][0]
    assert m["elo_change"] == -22
    assert (m["rating_before"], m["rating_after"]) == (1620, 1598)
    assert m["opponent_rating"] == 1512
    assert "opponent_rating_provisional" not in m

    winner = client.get("/api/player/1?event=current").get_json()["matches"][0]
    assert (winner["rating_before"], winner["rating_after"]) == (1512, 1530)
    assert winner["opponent_rating"] == 1620


def test_provisional_opponent_is_flagged_not_shown(client, avatar_db):  # noqa: F811
    elo_db, match_db = avatar_db
    seed_elo_data(elo_db, [{"user_id": "1", "name": "Alice"}, {"user_id": "2", "name": "Bob"}])
    _seed_avatar_match(match_db, "1", "Imposter", "2", "Witch", w_after=1700, l_after=1560,
                       w_change=150, l_change=-25)
    _set_games(match_db, 3, 40)

    m = client.get("/api/player/2?event=current").get_json()["matches"][0]
    assert m["elo_change"] == -25
    assert m["opponent_rating_provisional"] is True
    assert "opponent_rating" not in m
    assert (m["rating_before"], m["rating_after"]) == (1585, 1560)

    # The provisional side's own numbers stay hidden, like its change
    w = client.get("/api/player/1?event=current").get_json()["matches"][0]
    assert w["elo_change"] is None and w["elo_change_hidden"] is True
    assert "rating_before" not in w and "rating_after" not in w
    assert w["opponent_rating"] == 1585
