"""PSO event tables (pairing id "pso-event-...") are recorded as Limited Elo games."""

from unittest.mock import Mock, patch

HEADERS = {"X-API-Key": "test-api-key-123"}


def _payload(**overrides):
    base = {
        "winner_id": "10",
        "loser_id": "20",
        "source": "Sorcery Online",
        "pairing_id": "pso-event-abc-r1-t3",
    }
    base.update(overrides)
    return base


def _bot(body, status=200):
    upstream = Mock(status_code=status)
    upstream.json.return_value = body
    return upstream


def _recorded(match_id=55):
    return _bot({"recorded": True, "duplicate": False, "match_id": match_id,
                 "winner_id": "10", "loser_id": "20"})


def _post(client, payload):
    return client.post("/api/report-external-match", json=payload, headers=HEADERS)


def test_event_result_goes_to_bot_event_endpoint(client, match_db):
    with patch("routes.api.matchmaking.requests.request", return_value=_recorded()) as req, \
         patch("routes.api.external_matches.ExternalMatchService") as service:
        resp = _post(client, _payload(
            winner_went_first=False, match_time=1200,
            replay_url="https://playsorcery.online/replay/1",
            winner_deck_url="https://curiosa.io/decks/a",
        ))
    body = resp.get_json()
    assert resp.status_code == 200, body
    assert body["success"] is True
    assert body["pipeline"] == "event"
    assert body["queue_type"] == "limited"
    assert body["match_id"] == 55
    assert body["duplicate"] is False
    service.assert_not_called()
    assert req.call_args.args[1].endswith("/event-results")
    sent = req.call_args.kwargs["json"]
    assert sent["pairing_id"] == "pso-event-abc-r1-t3"
    assert sent["winner_id"] == "10" and sent["loser_id"] == "20"
    assert sent["winner_went_first"] is False
    assert sent["match_time"] == 1200
    assert sent["winner_deck_url"] == "https://curiosa.io/decks/a"
    assert sent["loser_deck_url"] == ""
    assert sent["replay_url"] == "https://playsorcery.online/replay/1"


def test_camel_case_pairing_id_is_accepted(client, match_db):
    payload = _payload()
    payload["pairingId"] = payload.pop("pairing_id")
    with patch("routes.api.matchmaking.requests.request", return_value=_recorded()):
        resp = _post(client, payload)
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["pipeline"] == "event"


def test_repeat_pairing_id_is_already_recorded(client, match_db):
    dup = _bot({"recorded": False, "duplicate": True, "match_id": 55,
                "winner_id": "10", "loser_id": "20"})
    with patch("routes.api.matchmaking.requests.request", return_value=dup):
        resp = _post(client, _payload())
    body = resp.get_json()
    assert resp.status_code == 200, body
    assert body["success"] is True
    assert body["duplicate"] is True
    assert body["pipeline"] == "event"
    assert body["match_id"] == 55
    assert body["message"] == "Match already recorded for this pairing"


def test_repeat_with_other_winner_is_refused(client, match_db):
    dup = _bot({"recorded": False, "duplicate": True, "match_id": 55,
                "winner_id": "20", "loser_id": "10"})
    with patch("routes.api.matchmaking.requests.request", return_value=dup):
        resp = _post(client, _payload())
    assert resp.status_code == 409
    assert resp.get_json()["success"] is False


def test_bot_down_returns_retryable_error(client, match_db):
    import requests
    with patch("routes.api.matchmaking.requests.request", side_effect=requests.ConnectionError()):
        resp = _post(client, _payload())
    assert resp.status_code >= 500
    body = resp.get_json()
    assert body["success"] is False
    assert body["pipeline"] == "event"


def test_same_player_twice_is_refused(client, match_db):
    with patch("routes.api.matchmaking.requests.request") as req:
        resp = _post(client, _payload(loser_id="10"))
    assert resp.status_code == 400
    req.assert_not_called()


def test_other_unknown_pairing_ids_still_refused(client, match_db):
    """Only pso-event- ids skip the Summit pairing check."""
    with patch("routes.api.matchmaking.requests.request") as req:
        resp = _post(client, _payload(
            pairing_id="pso-other-1",
            winner_deck_url="https://curiosa.io/decks/a",
            loser_deck_url="https://curiosa.io/decks/b",
        ))
    assert resp.status_code == 400
    req.assert_not_called()
