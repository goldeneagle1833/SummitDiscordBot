"""Website queue join (Deck Rec "Try this Deck" > Join a queue)."""

import pytest

from routes.api import website_queue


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


@pytest.mark.parametrize("user_id,provider", [
    ("google_123456789012345678901", "google"),
    ("4821937465019283", "email"),  # email-only account = Summit player number
    ("4821937465019283", None),
])
def test_non_discord_logins_are_refused(client, relay, deck_url, user_id, provider):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["auth_provider"] = provider
    assert client.get("/api/queue/status").status_code == 403
    res = client.post("/api/queue/join", json={"queue_type": "ranked", "deck_id": "abc123"})
    assert res.status_code == 403
    assert "Discord" in res.get_json()["error"]
    assert relay == []


def test_email_code_login_to_discord_account_can_queue(client, relay):
    with client.session_transaction() as sess:
        sess["user_id"] = 111222333444555666
        sess["auth_provider"] = "discord"
    assert client.get("/api/queue/status").status_code == 200


def test_leave_relays_delete(client, relay):
    _login(client, 111222333444555666)
    assert client.delete("/api/queue").status_code == 200
    assert relay == [("DELETE", "/users/111222333444555666/queues", None)]


@pytest.fixture()
def builder_decks(monkeypatch):
    import routes.api.deck_builder as deck_builder

    monkeypatch.setattr(
        deck_builder._repo, "get_any_deck",
        lambda deck_id, viewer_id=None: {"id": deck_id, "user_id": "1"} if deck_id == "uiv_TkBDeGaw" else None,
    )


def test_join_with_deck_builder_deck_sends_summit_link(client, relay, builder_decks):
    _login(client, 111222333444555666)
    res = client.post("/api/queue/join", json={"queue_type": "casual", "summit_deck_id": "uiv_TkBDeGaw"})
    assert res.status_code == 200
    assert relay[0][2]["deck_url"] == "https://sorcererssummit.com/decks/uiv_TkBDeGaw"


@pytest.mark.parametrize("deck_id,code", [("nope_123456", 404), ("36", 400), ("bad id!", 400)])
def test_join_refuses_unknown_or_numeric_builder_deck(client, relay, builder_decks, deck_id, code):
    _login(client, 111222333444555666)
    res = client.post("/api/queue/join", json={"queue_type": "casual", "summit_deck_id": deck_id})
    assert res.status_code == code
    assert relay == []


def test_join_with_pso_deck_sends_pso_link(client, relay):
    _login(client, 111222333444555666)
    res = client.post("/api/queue/join", json={"queue_type": "ranked", "pso_deck_id": "pD-1gXa3cg8c"})
    assert res.status_code == 200
    assert relay[0][2]["deck_url"] == "https://playsorceryonline.com/?deck=pD-1gXa3cg8c"


def test_join_refuses_bad_pso_deck_id(client, relay):
    _login(client, 111222333444555666)
    res = client.post("/api/queue/join", json={"queue_type": "ranked", "pso_deck_id": "https://evil.example/x"})
    assert res.status_code == 400
    assert relay == []
