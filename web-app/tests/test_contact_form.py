"""Contact us form: saved with feedback as type "contact", with the sender's email."""

import pytest

import webapp_config
from repositories.feedback import FeedbackRepository
from tests.test_feedback_auto_pr import KEY, admin_client, claim  # noqa: F401


@pytest.fixture(autouse=True)
def feedback_db(tmp_path, monkeypatch):
    monkeypatch.setattr(webapp_config, "FEEDBACK_DB_PATH", tmp_path / "feedback.db")
    import repositories.feedback as feedback_module
    monkeypatch.setattr(feedback_module, "FEEDBACK_DB_PATH", tmp_path / "feedback.db")
    monkeypatch.setattr(webapp_config, "FEEDBACK_AUTOMATION_KEY", KEY)


def send(client, **body):
    payload = {"type": "contact", "title": "Store order: Late package",
               "description": "Where is it?", "email": "buyer@example.com"}
    payload.update(body)
    return client.post("/api/feedback/feedback", json=payload)


class TestContactForm:
    def test_saves_email_and_skips_auto_pr(self, client):
        resp = send(client)
        assert resp.status_code == 201
        item = FeedbackRepository().get_by_id(resp.get_json()["id"])
        assert item["type"] == "contact"
        assert item["contact_email"] == "buyer@example.com"
        assert item["auto_status"] is None
        assert claim(client).get_json()["items"] == []

    def test_email_required(self, client):
        assert send(client, email="").status_code == 400

    def test_bad_email_refused(self, client):
        assert send(client, email="not-an-email").status_code == 400
        assert send(client, email="a@b").status_code == 400

    def test_spam_trap_saves_nothing(self, client):
        resp = send(client, website="http://spam.test")
        assert resp.status_code == 201
        assert FeedbackRepository().get_all() == []

    def test_contact_cannot_be_sent_to_auto_pr(self, admin_client, client):
        fid = send(client).get_json()["id"]
        assert admin_client.post(f"/api/feedback/feedback/{fid}/auto-queue").status_code == 400
        assert claim(client).get_json()["items"] == []

    def test_regular_feedback_unchanged(self, client):
        resp = client.post("/api/feedback/feedback",
                           json={"type": "bug_report", "title": "Broken", "description": "x"})
        assert resp.status_code == 201
        item = FeedbackRepository().get_by_id(resp.get_json()["id"])
        assert item["auto_status"] == "pending"
        assert item["contact_email"] is None
