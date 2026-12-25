"""Website queue join (Deck Rec "Try this Deck" > Join a queue)."""

import pytest

import webapp_config
from routes.api import website_queue
from services import summit_player_numbers


@pytest.fixture()
def relay(monkeypatch):
    calls = []

    def fake_relay(method, path, payload=None, unavailable_body=None, timeout=None):
        calls.append((method, path, payload))
        return {"membership": "member", "queues": [
            {"type": "ranked", "joined": method == "POST"},
            {"type": "limited", "joined": False},
        ], "result": None}, 200

    monkeypatch.setattr(website_queue, "relay_to_bot", fake_relay)
    return calls


@pytest.fixture()
def deck_url(monkeypatch):
    import routes.api.deck_recommendations as deck_rec

    monkeypatch.setattr(
        deck_rec, "_resolve_deck_url",
        lambda deck_id: (f"https://curiosa.io/decks/{deck_id}", "Deck") if deck_id != "frozen1" else (None, ""),
    )


def _login(client, user_id):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["username"] = "Player"
    return client


def test_logged_out_is_refused(client, relay):
    assert client.get("/api/queue/status").status_code == 401
    assert client.post("/api/queue/join", json={"queue_type": "ranked", "deck_id": "abc123"}).status_code == 401
    assert client.delete("/api/queue").status_code == 401
    assert relay == []


def test_status_uses_session_player_and_marks_deckless_queues(client, relay):
    _login(client, 111222333444555666)
    res = client.get("/api/queue/status")
    assert res.status_code == 200
    assert relay == [("GET", "/users/111222333444555666/status", None)]
    queues = {q["type"]: q for q in res.get_json()["queues"]}
    assert queues["ranked"]["uses_page_deck"] is True
    assert queues["limited"]["uses_page_deck"] is False


def test_join_sends_resolved_deck_link(client, relay, deck_url):
    _login(client, 111222333444555666)
    res = client.post("/api/queue/join", json={
        "queue_type": "ranked", "deck_id": "abc123", "voice": "no_voice",
        "voice_flexible": True, "duration_minutes": 60,
        # A player id in the body is ignored
        "user_id": "999",
    })
    assert res.status_code == 200
    method, path, payload = relay[0]
    assert (method, path) == ("POST", "/users/111222333444555666/queues")
    assert payload["deck_url"] == "https://curiosa.io/decks/abc123"
    assert payload["queue_type"] == "ranked"
    assert payload["voice"] == "no_voice"
    assert payload["voice_flexible"] is True
    assert payload["duration_minutes"] == 60


def test_join_refuses_bad_input(client, relay, deck_url):
    _login(client, 111222333444555666)
    assert client.post("/api/queue/join", json={"deck_id": "abc123"}).status_code == 400
    assert client.post("/api/queue/join", json={"queue_type": "limited", "deck_id": "abc123"}).status_code == 400
    assert client.post("/api/queue/join", json={"queue_type": "ranked", "deck_id": "bad id!"}).status_code == 400
    assert client.post("/api/queue/join", json={"queue_type": "ranked", "deck_id": "frozen1"}).status_code == 404
    assert client.post(
        "/api/queue/join", json={"queue_type": "ranked", "deck_id": "abc123", "duration_minutes": "x"},
    ).status_code == 400
    assert relay == []


def test_bot_refusal_is_passed_through(client, monkeypatch, deck_url):
    monkeypatch.setattr(
        website_queue, "relay_to_bot",
        lambda *a, **k: ({"error": "Play 2 Casual or Unranked games first"}, 403),
    )
    _login(client, 111222333444555666)
    res = client.post("/api/queue/join", json={"queue_type": "ranked", "deck_id": "abc123"})
    assert res.status_code == 403
    assert "Casual" in res.get_json()["error"]


def test_google_login_queues_under_its_player_number(client, relay, tmp_path, monkeypatch):
    monkeypatch.setattr(webapp_config, "MATCH_RECORDS_DB_PATH", tmp_path / "match_records.db")
    summit_player_numbers.clear_cache()
    _login(client, "google_123456789012345678901")
    assert client.get("/api/queue/status").status_code == 200
    number = summit_player_numbers.number_for_google("google_123456789012345678901")
    assert number is not None
    assert relay[0][1] == f"/users/{number}/status"
    summit_player_numbers.clear_cache()


def test_leave_relays_delete(client, relay):
    _login(client, 111222333444555666)
    assert client.delete("/api/queue").status_code == 200
    assert relay == [("DELETE", "/users/111222333444555666/queues", None)]
