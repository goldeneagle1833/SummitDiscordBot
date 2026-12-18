"""Coach applications: apply on /coaching, store admins approve or reject."""

from unittest.mock import patch

import pytest

from repositories.coach_applications import CoachApplicationRepository, clean_application
from repositories.coaching import CoachingRepository
from repositories.store import StoreRepository

PLAYER = "444444444444444444"
ADMIN = "store_admin_1"

GOOD = {
    "display_name": "Coach Bea",
    "about": "Playing Sorcery since Alpha, run the local Thursday night league.",
    "finishes": "1st at Ohio Regional (64 players), Top 8 at Gen Con 2026.",
    "formats": ["Constructed", "Limited"],
    "delivery": ["written", "live"],
    "feedback_focus": "Mulligans, threshold sequencing and when to race versus defend.",
    "feedback_method": "Timestamped written notes on the replay, then a short voice call.",
    "scenario": "Watch the whole game first, find the turn it was lost, then explain the line.",
    "communication": "Ask them to walk me through it turn by turn, then rewatch it together.",
    "hard_truth": "Start with what works, then show the problem with games where it cost them.",
    "disagreement": "Listen first, explain my reasoning, and offer a follow-up or a refund.",
}


@pytest.fixture()
def store_repo(tmp_path):
    repo = StoreRepository(db_path=tmp_path / "store.db")
    with patch("routes.api.coach_applications._store", return_value=repo), \
            patch("routes.api.coaching._store", return_value=repo), \
            patch("utils.store_auth.STORE_ADMIN_IDS", [ADMIN]):
        yield repo


def _login(client, user_id):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["username"] = "Someone"
        sess["auth_provider"] = "discord"


class TestCleaning:
    def test_good_answers_pass(self):
        out = clean_application(GOOD)
        assert out["formats"] == ["Constructed", "Limited"]
        assert out["why"] == ""

    @pytest.mark.parametrize("change", [
        {"display_name": ""}, {"about": "me"}, {"finishes": ""},
        {"formats": []}, {"formats": ["Vintage"]}, {"delivery": []},
        {"scenario": "x" * 2001}, {"hard_truth": ""},
    ])
    def test_missing_or_bad_refused(self, change):
        with pytest.raises(ValueError):
            clean_application({**GOOD, **change})


class TestRepository:
    def test_one_pending_edited_in_place(self, tmp_path):
        repo = CoachApplicationRepository(StoreRepository(db_path=tmp_path / "s.db"))
        a, new = repo.submit(PLAYER, "bea", GOOD)
        b, new2 = repo.submit(PLAYER, "bea", {**GOOD, "display_name": "Bea"})
        assert new and not new2 and a["id"] == b["id"] and b["display_name"] == "Bea"
        assert repo.pending_count() == 1

    def test_apply_again_after_reject(self, tmp_path):
        repo = CoachApplicationRepository(StoreRepository(db_path=tmp_path / "s.db"))
        a, _ = repo.submit(PLAYER, "bea", GOOD)
        assert repo.review(a["id"], "rejected", "1", "Admin", "Not yet")
        assert not repo.review(a["id"], "approved", "1", "Admin")  # only pending
        b, new = repo.submit(PLAYER, "bea", GOOD)
        assert new and b["id"] != a["id"]


class TestApi:
    def test_must_log_in(self, client, store_repo):
        assert client.get("/api/coaching/application").status_code == 401
        assert client.post("/api/coaching/application", json=GOOD).status_code == 401

    def test_apply_alerts_admins(self, client, store_repo):
        _login(client, PLAYER)
        data = client.get("/api/coaching/application").get_json()
        assert data["application"] is None and not data["is_coach"]
        assert len(data["questions"]) >= 5
        r = client.post("/api/coaching/application", json=GOOD)
        assert r.status_code == 201
        assert r.get_json()["application"]["status"] == "pending"
        alerts = store_repo.fetch_pending_notifications(("discord_admin",))
        assert any("Coach Bea" in a["subject"] for a in alerts)
        # Editing doesn't alert again
        assert client.post("/api/coaching/application", json=GOOD).status_code == 200
        assert len(store_repo.fetch_pending_notifications(("discord_admin",))) == 1

    def test_bad_answers_400(self, client, store_repo):
        _login(client, PLAYER)
        r = client.post("/api/coaching/application", json={**GOOD, "formats": []})
        assert r.status_code == 400 and "format" in r.get_json()["error"]

    def test_withdraw(self, client, store_repo):
        _login(client, PLAYER)
        client.post("/api/coaching/application", json=GOOD)
        assert client.delete("/api/coaching/application").status_code == 200
        app = client.get("/api/coaching/application").get_json()["application"]
        assert app["status"] == "withdrawn"
        assert client.delete("/api/coaching/application").status_code == 404

    def test_admin_only(self, client, store_repo):
        _login(client, PLAYER)
        assert client.get("/api/store/admin/coaching/applications").status_code == 403
        assert client.post("/api/store/admin/coaching/applications/1/approve").status_code == 403

    def test_approve_makes_coach_and_dms(self, client, store_repo):
        _login(client, PLAYER)
        client.post("/api/coaching/application", json={**GOOD, "availability": "Weeknights"})
        _login(client, ADMIN)
        data = client.get("/api/store/admin/coaching/applications").get_json()
        assert data["pending"] == 1
        app_id = data["applications"][0]["id"]
        r = client.post(f"/api/store/admin/coaching/applications/{app_id}/approve",
                        json={"payout_percent": 70})
        assert r.status_code == 200
        coach = CoachingRepository(store_repo).get_coach_by_user(PLAYER)
        assert coach["display_name"] == "Coach Bea" and coach["payout_percent"] == 70
        assert coach["tags"] == ["Constructed", "Limited"]
        assert coach["availability"] == "Weeknights"
        assert "Sorcery since Alpha" in coach["bio"]
        dms = store_repo.fetch_pending_notifications(("discord_dm",))
        assert any(d["recipient"] == PLAYER and "approved" in d["body"] for d in dms)
        # Done once only
        again = client.post(f"/api/store/admin/coaching/applications/{app_id}/approve")
        assert again.status_code == 400
        # The player now sees the coach page, not the form
        _login(client, PLAYER)
        assert client.get("/api/coaching/application").get_json()["is_coach"]
        assert client.get("/api/coaching/me").get_json()["coach"]["display_name"] == "Coach Bea"
        assert client.post("/api/coaching/application", json=GOOD).status_code == 400

    def test_reject_with_note(self, client, store_repo):
        _login(client, PLAYER)
        client.post("/api/coaching/application", json=GOOD)
        _login(client, ADMIN)
        app_id = client.get("/api/store/admin/coaching/applications").get_json()["applications"][0]["id"]
        r = client.post(f"/api/store/admin/coaching/applications/{app_id}/reject",
                        json={"note": "Come back after another big event"})
        assert r.status_code == 200
        assert CoachingRepository(store_repo).get_coach_by_user(PLAYER) is None
        dms = store_repo.fetch_pending_notifications(("discord_dm",))
        assert any("another big event" in d["body"] for d in dms)
        _login(client, PLAYER)
        app = client.get("/api/coaching/application").get_json()["application"]
        assert app["status"] == "rejected" and app["admin_note"] == "Come back after another big event"
