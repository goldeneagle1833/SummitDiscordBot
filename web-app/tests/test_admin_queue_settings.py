"""Admin Queue Settings counts: on/off per setting, defaults for players who never changed it."""

import sqlite3

import pytest


@pytest.fixture
def admin(client, elo_db, match_db, monkeypatch):
    import routes.api.admin as admin_routes

    monkeypatch.setattr(admin_routes, "ELO_DB_PATH", elo_db)
    monkeypatch.setattr(admin_routes, "MATCH_RECORDS_DB_PATH", match_db)
    conn = sqlite3.connect(str(elo_db))
    conn.executemany(
        "INSERT OR REPLACE INTO overall_standings (user_id, user_display_name) VALUES (?, ?)",
        [("100", "A"), ("200", "B"), ("300", "C"), ("google_x", "G")],
    )
    conn.commit()
    conn.close()
    with client.session_transaction() as sess:
        sess["user_id"] = "admin_user_1"
        sess["username"] = "Admin"
    return client


def _counts(resp):
    data = resp.get_json()
    return data["players"], {s["key"]: (s["on"], s["off"]) for s in data["settings"]}


def test_defaults_when_nobody_changed_anything(admin):
    players, counts = _counts(admin.get("/api/admin/queue-settings"))
    assert players == 3  # Discord ids only
    assert counts == {"voice_only": (0, 3), "tag_me": (3, 0), "skill_match": (0, 3)}


def test_counts_follow_the_saved_settings(admin):
    from repositories.skill_match_repo import SkillMatchRepository
    from repositories.tag_me_repo import TagMeRepository
    from repositories.voice_only_repo import VoiceOnlyRepository

    SkillMatchRepository().set_skill_match("100", True)
    SkillMatchRepository().set_skill_match("200", True)
    TagMeRepository().set_tag_me("300", False)
    VoiceOnlyRepository().set_voice_only("100", True)

    resp = admin.get("/api/admin/queue-settings")
    players, counts = _counts(resp)
    assert counts == {"voice_only": (1, 2), "tag_me": (2, 1), "skill_match": (2, 1)}
    skill = next(s for s in resp.get_json()["settings"] if s["key"] == "skill_match")
    assert {p["user_id"] for p in skill["players"]} == {"100", "200"}
    assert skill["changed_last_7_days"] == 2


def test_admin_only(client):
    with client.session_transaction() as sess:
        sess["user_id"] = "123"
    assert client.get("/api/admin/queue-settings").status_code in (401, 403)


def test_skill_match_for_everyone_switch(admin):
    assert admin.get("/api/admin/queue-settings").get_json()["skill_match_everyone"] == {}
    r = admin.post("/api/admin/skill-match-everyone", json={"queue": "ranked", "on": True})
    assert r.status_code == 200, r.get_json()
    assert set(r.get_json()["skill_match_everyone"]) == {"ranked"}
    everyone = admin.get("/api/admin/queue-settings").get_json()["skill_match_everyone"]
    assert everyone["ranked"]["set_by"] == "admin_user_1" and everyone["ranked"]["set_at"]
    # Audit log row
    from repositories.audit import AuditRepository
    conn = AuditRepository()._get_connection()
    try:
        assert conn.execute(
            "SELECT COUNT(*) FROM admin_audit_log WHERE action = 'web_skill_match_everyone'"
        ).fetchone()[0] == 1
    finally:
        conn.close()
    off = admin.post("/api/admin/skill-match-everyone", json={"queue": "ranked", "on": False}).get_json()
    assert off["skill_match_everyone"] == {}


def test_skill_match_for_everyone_bad_requests(admin):
    assert admin.post("/api/admin/skill-match-everyone", json={"queue": "limited", "on": True}).status_code == 400
    assert admin.post("/api/admin/skill-match-everyone", json={"queue": "ranked", "on": "yes"}).status_code == 400


def test_skill_match_for_everyone_needs_admin(client):
    assert client.post("/api/admin/skill-match-everyone", json={"queue": "ranked", "on": True}).status_code in (401, 403)


def test_turning_skill_matching_off_is_remembered(admin):
    from repositories.skill_match_repo import SkillMatchRepository

    repo = SkillMatchRepository()
    assert not repo.opted_out("100")
    repo.set_skill_match("100", False)
    assert repo.opted_out("100")
    assert admin.get("/api/admin/queue-settings").get_json()["skill_match_opted_out"] == 1
    repo.set_skill_match("100", True)
    assert not repo.opted_out("100")
    assert repo.wants_skill_match("100")
