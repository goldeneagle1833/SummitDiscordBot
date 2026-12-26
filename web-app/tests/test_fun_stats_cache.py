"""Fun Stats reads the games once per few minutes, not on every visit."""

from routes.api import fun_stats


def test_rows_read_once_and_shared_by_visitors(client, monkeypatch):
    calls = []

    def fake_rows(event_filter, source_filter):
        calls.append((event_filter, source_filter))
        return [{
            "winner_id": "111", "winner_display_name": "Ann", "losser_id": "222",
            "losser_display_name": "Bob", "timestamp": "2026-12-20T10:00:00",
            "match_time": 30, "json_deck_data_winner": '{"avatar": [{"name": "Seer"}]}',
            "json_deck_data_loser": '{"avatar": [{"name": "Pathfinder"}]}',
            "winner_elo_change": 10, "loser_elo_change": -10,
            "winner_lifetime_elo_change": 10, "loser_lifetime_elo_change": -10,
            "winner_went_first": "y", "loser_went_first": "n", "match_type": "ranked",
        }]

    monkeypatch.setattr(fun_stats, "_collect_match_rows", fake_rows)

    first = client.get("/api/fun-stats?event=current")
    assert first.status_code == 200
    again = client.get("/api/fun-stats?event=current")
    assert again.get_json() == first.get_json()
    assert "me" not in first.get_json()["stats"]

    with client.session_transaction() as sess:
        sess["user_id"] = "111"
    mine = client.get("/api/fun-stats?event=current")
    assert mine.status_code == 200
    assert "no-store" in mine.headers.get("Cache-Control", "")
    assert mine.get_json()["stats"]["me"]["rival"]["opponent_name"] == "Bob"

    # One read of the games served all three visits
    assert calls == [("current", "")]


def test_sources_list_is_cached(client, monkeypatch):
    calls = []
    monkeypatch.setattr(fun_stats, "_read_sources", lambda: calls.append(1) or ["bot", "pso"])
    for _ in range(3):
        r = client.get("/api/fun-stats/filters")
        assert r.get_json()["sources"] == ["bot", "pso"]
    assert len(calls) == 1
