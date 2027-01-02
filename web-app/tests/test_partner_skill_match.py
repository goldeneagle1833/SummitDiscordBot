"""Partner (Play Sorcery Online) Skill matching setting: /api/partner/skill-match."""

import sqlite3

KEY = {"X-API-Key": "test-api-key-123"}
URL = "/api/partner/skill-match"
P = "111111111111111111"


def test_needs_the_api_key(client):
    assert client.get(f"{URL}/{P}").status_code == 401
    assert client.post(URL, json={"user_id": P, "skill_match": True}).status_code == 401
    assert client.get(f"{URL}/{P}/wait-estimate").status_code == 401


def test_default_is_off_with_the_default_range(client):
    body = client.get(f"{URL}/{P}", headers=KEY).get_json()
    assert body["success"] and body["user_id"] == P
    assert body["skill_match"] is False
    assert (body["skill_start_gap"], body["skill_max_gap"]) == (120, 400)
    assert body["limits"]["largest_max"] == 800


def test_turn_on_and_set_range_then_read_back(client, match_db):
    r = client.post(URL, json={"user_id": P, "skill_match": True,
                               "skill_start_gap": 104, "skill_max_gap": 9999}, headers=KEY)
    assert r.status_code == 200, r.get_json()
    body = r.get_json()
    # Rounded to 10s and kept inside the limits
    assert (body["skill_match"], body["skill_start_gap"], body["skill_max_gap"]) == (True, 100, 800)
    again = client.get(f"{URL}/{P}", headers=KEY).get_json()
    assert (again["skill_match"], again["skill_start_gap"], again["skill_max_gap"]) == (True, 100, 800)
    conn = sqlite3.connect(str(match_db))
    try:
        assert conn.execute("SELECT source FROM skill_match_players WHERE user_id = ?",
                            (P,)).fetchone() == ("sorcery-online",)
    finally:
        conn.close()
    # Turning it off keeps the range for next time
    off = client.post(URL, json={"user_id": P, "skill_match": False}, headers=KEY).get_json()
    assert (off["skill_match"], off["skill_start_gap"], off["skill_max_gap"]) == (False, 100, 800)


def test_bad_requests(client):
    assert client.post(URL, json={"user_id": int(P), "skill_match": True}, headers=KEY).status_code == 400
    assert client.post(URL, json={"user_id": "abc", "skill_match": True}, headers=KEY).status_code == 400
    assert client.post(URL, json={"user_id": P}, headers=KEY).status_code == 400
    assert client.post(URL, json={"user_id": P, "skill_match": "yes"}, headers=KEY).status_code == 400
    assert client.post(URL, json={"user_id": P, "skill_start_gap": 100}, headers=KEY).status_code == 400
    assert client.get(f"{URL}/abc", headers=KEY).status_code == 400
    assert client.get(f"{URL}/{P}/wait-estimate?queue=limited", headers=KEY).status_code == 400


def test_wait_estimate_answers(client, monkeypatch):
    import services.skill_match_estimate as est

    seen = {}

    def fake(user_id, start, top, queue):
        seen.update(user_id=user_id, start=start, top=top, queue=queue)
        return {"queue": queue, "rating": 1600, "avatar": None, "start_gap": start, "max_gap": top,
                "ready": True, "estimate": {"median_seconds": 20}, "without_skill_matching": None}

    monkeypatch.setattr(est, "estimate_wait", fake)
    body = client.get(f"{URL}/{P}/wait-estimate?start=150&max=300&queue=unranked", headers=KEY).get_json()
    assert body["success"] and body["rating"] == 1600 and "avatar" not in body
    assert seen == {"user_id": P, "start": 150, "top": 300, "queue": "unranked"}


def test_on_for_everyone_shows_on_until_the_player_turns_it_off(client):
    from repositories.skill_match_repo import SkillMatchRepository

    SkillMatchRepository().set_everyone("ranked", True)
    body = client.get(f"{URL}/{P}", headers=KEY).get_json()
    assert body["skill_match"] is True and body["skill_match_everyone"] == ["ranked"]
    off = client.post(URL, json={"user_id": P, "skill_match": False}, headers=KEY).get_json()
    assert off["skill_match"] is False and off["skill_match_opted_out"] is True
