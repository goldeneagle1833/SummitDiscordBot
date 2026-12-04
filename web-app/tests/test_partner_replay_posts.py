"""Partner (Play Sorcery Online) replay posts: POST/GET /api/partner/replay-post."""

import sqlite3
from unittest.mock import patch

KEY = {"X-API-Key": "test-api-key-123"}
URL = "/api/partner/replay-post"
P1 = "111111111111111111"


def test_needs_the_api_key(client):
    assert client.post(URL, json={"match_id": 1, "player_id": P1}).status_code == 401
    assert client.get(f"{URL}/1").status_code == 401


def test_requires_player_and_match(client):
    assert client.post(URL, json={"match_id": 1}, headers=KEY).status_code == 400
    assert client.post(URL, json={"player_id": P1}, headers=KEY).status_code == 400
    assert client.post(URL, json={"player_id": P1, "match_id": "x"}, headers=KEY).status_code == 400


def test_relays_to_the_bot_and_returns_the_post(client):
    bot_body = {"status": "posted", "match_id": 42, "thread_url": "https://discord.com/channels/1/2",
                "tags": ["Ranked", "Sparkmage"]}
    with patch("routes.api.matchmaking.relay_to_bot", return_value=(bot_body, 200)) as relay:
        r = client.post(URL, json={"matchId": 42, "playerId": P1}, headers=KEY)
    assert r.status_code == 201, r.get_json()
    body = r.get_json()
    assert body["success"] and body["thread_url"] == bot_body["thread_url"]
    assert body["tags"] == ["Ranked", "Sparkmage"]
    method, path, payload = relay.call_args.args[:3]
    assert (method, path) == ("POST", "/replay-forum-post")
    assert payload == {"match_id": 42, "pairing_id": None, "requester_id": P1, "source": "sorcery-online",
                       "comment": None}


def test_passes_the_comment_along(client):
    with patch("routes.api.matchmaking.relay_to_bot",
               return_value=({"status": "posted", "match_id": 42, "thread_url": "u"}, 200)) as relay:
        r = client.post(URL, json={"match_id": 42, "player_id": P1, "comment": "  Wild last turn  "},
                        headers=KEY)
    assert r.status_code == 201
    assert relay.call_args.args[2]["comment"] == "Wild last turn"
    assert client.post(URL, json={"match_id": 42, "player_id": P1, "comment": 5}, headers=KEY).status_code == 400


def test_already_posted_is_200(client):
    with patch("routes.api.matchmaking.relay_to_bot",
               return_value=({"status": "already_posted", "match_id": 42, "thread_url": "u"}, 200)):
        r = client.post(URL, json={"match_id": 42, "player_id": P1}, headers=KEY)
    assert r.status_code == 200 and r.get_json()["thread_url"] == "u"


def test_bot_refusals_map_to_http_codes(client):
    for status, code in (("not_found", 404), ("not_a_player", 403), ("no_replay", 409)):
        with patch("routes.api.matchmaking.relay_to_bot",
                   return_value=({"status": status, "message": "nope"}, 200)):
            r = client.post(URL, json={"match_id": 42, "player_id": P1}, headers=KEY)
        assert r.status_code == code
        assert r.get_json()["error"] == "nope"


def test_bot_down_is_503(client):
    with patch("routes.api.matchmaking.relay_to_bot", return_value=({"status": "unavailable"}, 503)):
        r = client.post(URL, json={"match_id": 42, "player_id": P1}, headers=KEY)
    assert r.status_code == 503


def test_status_reads_saved_post(client, match_db):
    r = client.get(f"{URL}/7", headers=KEY).get_json()
    assert r["posted"] is False
    conn = sqlite3.connect(str(match_db))
    conn.execute("CREATE TABLE IF NOT EXISTS replay_forum_posts (match_id INTEGER PRIMARY KEY, thread_id TEXT, "
                 "thread_url TEXT, requested_by TEXT, source TEXT, tags TEXT, created_at TEXT)")
    conn.execute("INSERT INTO replay_forum_posts VALUES (7, '9', 'https://discord.com/x', ?, 'discord', '[]', "
                 "'2026-12-03 18:00:00')", (P1,))
    conn.commit()
    conn.close()
    r = client.get(f"{URL}/7", headers=KEY).get_json()
    assert r["posted"] is True and r["thread_url"] == "https://discord.com/x"
