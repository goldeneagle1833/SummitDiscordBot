"""Tag me queue setting: repository and owner-only API."""

from repositories.tag_me_repo import TagMeRepository
from repositories.voice_only_repo import VoiceOnlyRepository


def _discord_user(client, user_id="123456789"):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["username"] = "TagPlayer"
    return client


def _toggles(body):
    return {k: body[k] for k in ("voice_only", "tag_me", "skill_match")}


class TestTagMeRepository:
    def test_on_by_default_and_round_trip(self, match_db):
        repo = TagMeRepository(db_path=match_db)
        assert repo.wants_tag("1") is True
        repo.set_tag_me("1", False)
        repo.set_tag_me("1", False)
        assert repo.wants_tag("1") is False
        repo.set_tag_me("1", True)
        assert repo.wants_tag("1") is True


class TestTagMeApi:
    def test_default_is_on(self, client):
        c = _discord_user(client)
        assert _toggles(c.get("/api/player/123456789/queue-settings").get_json()) == {
            "voice_only": False, "tag_me": True, "skill_match": False,
        }

    def test_turn_off_and_on_leaves_voice_only_alone(self, client):
        c = _discord_user(client)
        c.post("/api/player/123456789/queue-settings", json={"voice_only": True})
        resp = c.post("/api/player/123456789/queue-settings", json={"tag_me": False})
        assert resp.status_code == 200
        assert resp.get_json() == {"success": True, "tag_me": False}
        assert TagMeRepository().wants_tag("123456789") is False
        assert VoiceOnlyRepository().is_voice_only("123456789") is True
        c.post("/api/player/123456789/queue-settings", json={"tag_me": True, "voice_only": False})
        assert _toggles(c.get("/api/player/123456789/queue-settings").get_json()) == {
            "voice_only": False, "tag_me": True, "skill_match": False,
        }

    def test_other_players_cannot_change_it(self, client):
        c = _discord_user(client, "111")
        resp = c.post("/api/player/123456789/queue-settings", json={"tag_me": False})
        assert resp.status_code == 403
        assert TagMeRepository().wants_tag("123456789") is True

    def test_bad_bodies(self, client):
        c = _discord_user(client)
        assert c.post("/api/player/123456789/queue-settings", json={"tag_me": "no"}).status_code == 400
        assert c.post("/api/player/123456789/queue-settings", json={}).status_code == 400


class TestSkillMatchSetting:
    def test_off_by_default_and_round_trip(self, match_db):
        from repositories.skill_match_repo import SkillMatchRepository

        repo = SkillMatchRepository(db_path=match_db)
        assert repo.wants_skill_match("1") is False
        repo.set_skill_match("1", True)
        repo.set_skill_match("1", True)
        assert repo.wants_skill_match("1") is True
        repo.set_skill_match("1", False)
        assert repo.wants_skill_match("1") is False

    def test_api_turns_it_on_and_off_without_touching_other_settings(self, client):
        c = _discord_user(client)
        resp = c.post("/api/player/123456789/queue-settings", json={"skill_match": True})
        assert resp.get_json() == {"success": True, "skill_match": True}
        assert _toggles(c.get("/api/player/123456789/queue-settings").get_json()) == {
            "voice_only": False, "tag_me": True, "skill_match": True,
        }
        c.post("/api/player/123456789/queue-settings", json={"skill_match": False})
        assert c.get("/api/player/123456789/queue-settings").get_json()["skill_match"] is False

    def test_rejects_non_boolean_and_other_players(self, client):
        c = _discord_user(client)
        assert c.post("/api/player/123456789/queue-settings", json={"skill_match": "yes"}).status_code == 400
        c = _discord_user(client, "111")
        assert c.post("/api/player/123456789/queue-settings", json={"skill_match": True}).status_code == 403


class TestSkillMatchRange:
    def test_default_range_and_limits_in_settings(self, client):
        c = _discord_user(client)
        body = c.get("/api/player/123456789/queue-settings").get_json()
        assert body["skill_start_gap"] == 120 and body["skill_max_gap"] == 400
        assert body["skill_range_limits"]["largest_max"] == 800

    def test_save_range_kept_when_turned_off_and_on(self, client):
        c = _discord_user(client)
        resp = c.post("/api/player/123456789/queue-settings",
                      json={"skill_match": True, "skill_start_gap": 80, "skill_max_gap": 250})
        assert resp.get_json() == {"success": True, "skill_match": True, "skill_start_gap": 80, "skill_max_gap": 250}
        c.post("/api/player/123456789/queue-settings", json={"skill_match": False})
        c.post("/api/player/123456789/queue-settings", json={"skill_match": True})
        body = c.get("/api/player/123456789/queue-settings").get_json()
        assert (body["skill_start_gap"], body["skill_max_gap"]) == (80, 250)

    def test_range_is_cleaned_to_limits(self, client):
        c = _discord_user(client)
        resp = c.post("/api/player/123456789/queue-settings", json={"skill_start_gap": 5, "skill_max_gap": 5000})
        assert (resp.get_json()["skill_start_gap"], resp.get_json()["skill_max_gap"]) == (50, 800)
        resp = c.post("/api/player/123456789/queue-settings", json={"skill_start_gap": 300, "skill_max_gap": 100})
        assert (resp.get_json()["skill_start_gap"], resp.get_json()["skill_max_gap"]) == (300, 300)
        resp = c.post("/api/player/123456789/queue-settings", json={"skill_start_gap": 123, "skill_max_gap": 456})
        assert (resp.get_json()["skill_start_gap"], resp.get_json()["skill_max_gap"]) == (120, 460)

    def test_bad_range_bodies(self, client):
        c = _discord_user(client)
        assert c.post("/api/player/123456789/queue-settings", json={"skill_start_gap": 100}).status_code == 400
        assert c.post("/api/player/123456789/queue-settings",
                      json={"skill_start_gap": "100", "skill_max_gap": 200}).status_code == 400
        c = _discord_user(client, "111")
        assert c.post("/api/player/123456789/queue-settings",
                      json={"skill_start_gap": 100, "skill_max_gap": 200}).status_code == 403

    def test_wait_estimate_owner_only_and_empty_log(self, client):
        c = _discord_user(client)
        body = c.get("/api/player/123456789/queue-settings/wait-estimate?start=100&max=300").get_json()
        assert body["success"] is True
        assert body["start_gap"] == 100 and body["max_gap"] == 300
        assert body["ready"] is False and body["estimate"] is None  # not built yet
        c = _discord_user(client, "111")
        assert c.get("/api/player/123456789/queue-settings/wait-estimate").status_code == 403


class TestSkillMatchOptOut:
    def test_profile_shows_the_opt_out_and_a_tag_me_save_leaves_it_alone(self, client):
        c = _discord_user(client)
        body = c.get("/api/player/123456789/queue-settings").get_json()
        assert body["skill_match_opted_out"] is False
        # Saving another setting without skill_match doesn't count as turning it off
        c.post("/api/player/123456789/queue-settings", json={"tag_me": False})
        assert c.get("/api/player/123456789/queue-settings").get_json()["skill_match_opted_out"] is False
        c.post("/api/player/123456789/queue-settings", json={"skill_match": False})
        assert c.get("/api/player/123456789/queue-settings").get_json()["skill_match_opted_out"] is True
