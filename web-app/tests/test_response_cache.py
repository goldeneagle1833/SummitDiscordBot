"""Shared JSON response cache for the busy season endpoints + season table indexes."""
import sqlite3

from flask import Blueprint, Flask, jsonify

from services.shared_stats_cache import SharedStatsCache
from utils.response_cache import shared_json_response


def _app(cache, allowed=None):
    calls = {"n": 0}
    bp = Blueprint("t", __name__)

    @bp.route("/thing")
    @shared_json_response(cache, allowed)
    def thing():
        calls["n"] += 1
        return jsonify({"n": calls["n"]})

    @bp.route("/broken")
    @shared_json_response(cache)
    def broken():
        calls["n"] += 1
        return jsonify({"error": "x"}), 500

    app = Flask(__name__)
    app.register_blueprint(bp)
    return app.test_client(), calls


def test_second_call_is_served_from_cache():
    client, calls = _app(SharedStatsCache("t-cache-hit", version=1, ttl=60))
    assert client.get("/thing").get_json() == {"n": 1}
    assert client.get("/thing").get_json() == {"n": 1}
    assert calls["n"] == 1


def test_unknown_or_bad_args_skip_the_cache():
    client, calls = _app(SharedStatsCache("t-cache-args", version=1, ttl=60), {"limit": r"\d{1,3}"})
    client.get("/thing?limit=5")
    client.get("/thing?limit=5")
    assert calls["n"] == 1
    client.get("/thing?limit=abc")
    client.get("/thing?other=1")
    assert calls["n"] == 3


def test_error_responses_are_not_saved():
    client, calls = _app(SharedStatsCache("t-cache-err", version=1, ttl=60))
    assert client.get("/broken").status_code == 500
    assert client.get("/broken").status_code == 500
    assert calls["n"] >= 2


def test_season_leaderboard_endpoints_answer_twice_the_same(client):
    for url in ("/api/leaderboard/event", "/api/leaderboard/avatars",
                "/api/avatars/season-top-players", "/api/avatar-honours"):
        first = client.get(url)
        second = client.get(url)
        assert first.status_code == 200, url
        assert second.get_json() == first.get_json(), url


def test_avatar_top_players_is_saved_per_filter(client, monkeypatch):
    import routes.api.avatars as avatars

    calls = {"n": 0}
    real = avatars._collect_discord_rows_with_players

    def counting(*args, **kwargs):
        calls["n"] += 1
        return real(*args, **kwargs)

    monkeypatch.setattr(avatars, "_collect_discord_rows_with_players", counting)
    url = "/api/avatars/top-players?source=discord&event=current&min_games=10&limit=16"
    first = client.get(url)
    second = client.get(url)
    assert first.status_code == second.status_code == 200
    assert second.get_json() == first.get_json()
    assert calls["n"] == 1
    # Unknown args still work, just without the saved copy
    assert client.get("/api/avatars/top-players?x=1").status_code == 200


def test_season_table_gets_covering_and_replay_indexes(tmp_path):
    from migrations.add_match_records_indexes import migrate

    db = tmp_path / "m.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE season_match_records (winner_id, losser_id, timestamp, json_deck_data_winner, "
        "json_deck_data_loser, source, match_type, voice, winner_avatar, loser_avatar, replay_url)"
    )
    conn.commit()
    conn.close()
    migrate(db)
    conn = sqlite3.connect(db)
    names = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='season_match_records'")}
    assert {"idx_season_match_records_season_stats", "idx_season_match_records_replay"} <= names
    plan = " ".join(r[3] for r in conn.execute(
        "EXPLAIN QUERY PLAN SELECT winner_id, winner_avatar FROM season_match_records "
        "WHERE timestamp >= ? AND winner_avatar IS NOT NULL", ("2026",)))
    assert "COVERING INDEX idx_season_match_records_season_stats" in plan
    conn.close()


def test_dragonlord_and_honours_queries_use_their_indexes(tmp_path):
    from migrations.add_match_records_indexes import migrate

    db = tmp_path / "m.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE season_match_records (winner_id, losser_id, timestamp, json_deck_data_winner, "
        "json_deck_data_loser, source, match_type, voice, winner_avatar, loser_avatar, replay_url, event_id)"
    )
    conn.commit()
    conn.close()
    migrate(db)
    conn = sqlite3.connect(db)
    plan = " ".join(r[3] for r in conn.execute(
        "EXPLAIN QUERY PLAN SELECT rowid, json_deck_data_winner FROM season_match_records"
        " WHERE match_type = 'dragonlord' ORDER BY timestamp ASC, rowid ASC"))
    assert "idx_season_match_records_match_type" in plan
    plan = " ".join(r[3] for r in conn.execute(
        "EXPLAIN QUERY PLAN SELECT winner_id, winner_avatar FROM season_match_records"
        " WHERE event_id = 9 AND winner_avatar IS NOT NULL AND (source IS NULL OR source != 'Bracket')"))
    assert "COVERING INDEX idx_season_match_records_event_winner_avatar" in plan
    conn.close()
