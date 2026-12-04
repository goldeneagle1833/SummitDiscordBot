"""Partner (Play Sorcery Online) streaming endpoints: /api/partner/discord-activity/*."""

from unittest.mock import MagicMock, patch

import requests

KEY = {"X-API-Key": "test-api-key-123"}
TOKEN_URL = "/api/partner/discord-activity/token"
STREAM_URL = "/api/partner/discord-activity/stream"
PLAYER = "111111111111111111"
MODULE = "routes.api.partner_discord_activity"


def _response(status=200, body=None):
    response = MagicMock()
    response.status_code = status
    response.json.return_value = body or {}
    if status >= 400:
        response.raise_for_status.side_effect = requests.HTTPError(str(status))
    return response


def test_both_need_the_api_key(client):
    assert client.post(TOKEN_URL, json={"code": "abc"}).status_code == 401
    assert client.post(STREAM_URL, json={"discord_id": PLAYER}).status_code == 401


def test_token_exchanges_the_code_without_a_redirect(client):
    user = {"id": PLAYER, "username": "ada", "global_name": "Ada", "avatar": "a1", "email": "x@y.z"}
    with patch(f"{MODULE}.webapp_config.DISCORD_ACTIVITY_CLIENT_ID", "42"), \
         patch(f"{MODULE}.webapp_config.DISCORD_ACTIVITY_CLIENT_SECRET", "shh"), \
         patch(f"{MODULE}.requests.post", return_value=_response(body={"access_token": "tok"})) as post, \
         patch(f"{MODULE}.requests.get", return_value=_response(body=user)) as get:
        response = client.post(TOKEN_URL, json={"code": "abc"}, headers=KEY)
    assert response.status_code == 200
    assert response.get_json() == {
        "success": True,
        "access_token": "tok",
        "user": {"id": PLAYER, "username": "ada", "global_name": "Ada", "avatar": "a1"},
    }
    sent = post.call_args.kwargs["data"]
    assert sent == {"client_id": "42", "client_secret": "shh", "grant_type": "authorization_code", "code": "abc"}
    assert get.call_args.kwargs["headers"] == {"Authorization": "Bearer tok"}


def test_token_rejects_a_missing_or_refused_code(client):
    assert client.post(TOKEN_URL, json={}, headers=KEY).status_code == 400
    with patch(f"{MODULE}.webapp_config.DISCORD_ACTIVITY_CLIENT_ID", "42"), \
         patch(f"{MODULE}.webapp_config.DISCORD_ACTIVITY_CLIENT_SECRET", "shh"), \
         patch(f"{MODULE}.requests.post", return_value=_response(status=400)):
        assert client.post(TOKEN_URL, json={"code": "bad"}, headers=KEY).status_code == 400


def test_token_is_503_when_not_configured(client):
    with patch(f"{MODULE}.webapp_config.DISCORD_ACTIVITY_CLIENT_ID", None), \
         patch(f"{MODULE}.webapp_config.DISCORD_ACTIVITY_CLIENT_SECRET", None):
        assert client.post(TOKEN_URL, json={"code": "abc"}, headers=KEY).status_code == 503


def test_stream_needs_a_string_discord_id(client):
    for bad in ({}, {"discord_id": 111111111111111111}, {"discord_id": "abc"}):
        assert client.post(STREAM_URL, json=bad, headers=KEY).status_code == 400


def test_stream_relays_to_the_bot(client):
    reply = {"invite_url": "https://discord.gg/x", "channel_id": "5", "channel_name": "The Summit", "announced": True}
    with patch(f"{MODULE}.relay_to_bot", return_value=(reply, 200)) as relay:
        response = client.post(
            STREAM_URL,
            json={"discord_id": PLAYER, "avatar_name": "Sorcerer", "opponent_name": "Bo", "table_code": "K7QF"},
            headers=KEY,
        )
    assert response.status_code == 200
    assert response.get_json() == {"success": True, **reply}
    method, path, payload = relay.call_args.args
    assert (method, path) == ("POST", "/pso-stream")
    assert payload["discord_id"] == PLAYER and payload["avatar_name"] == "Sorcerer"


def test_stream_passes_the_bot_refusal_on(client):
    with patch(f"{MODULE}.relay_to_bot", return_value=({"error": "Join the Summit Discord server to stream there"}, 403)):
        response = client.post(STREAM_URL, json={"discord_id": PLAYER}, headers=KEY)
    assert response.status_code == 403
    assert "Summit Discord" in response.get_json()["error"]


def _configured():
    return (
        patch(f"{MODULE}.webapp_config.DISCORD_ACTIVITY_CLIENT_ID", "42"),
        patch(f"{MODULE}.webapp_config.DISCORD_ACTIVITY_CLIENT_SECRET", "shh"),
    )


def test_token_names_discords_reason_for_a_bad_code(client):
    a, b = _configured()
    with a, b, patch(f"{MODULE}.requests.post",
                     return_value=_response(status=400, body={"error": "invalid_grant"})):
        res = client.post(TOKEN_URL, json={"code": "bad"}, headers=KEY)
    assert res.status_code == 400
    assert res.get_json()["discord_error"] == "invalid_grant"


def test_token_reports_a_wrong_secret_separately(client):
    a, b = _configured()
    with a, b, patch(f"{MODULE}.requests.post",
                     return_value=_response(status=401, body={"error": "invalid_client"})):
        res = client.post(TOKEN_URL, json={"code": "abc"}, headers=KEY)
    assert res.status_code == 503
    body = res.get_json()
    assert body["discord_error"] == "invalid_client"
    assert "shh" not in res.get_data(as_text=True)
