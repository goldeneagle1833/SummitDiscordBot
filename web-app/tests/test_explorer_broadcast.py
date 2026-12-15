"""Explorer admins message a group of applicants at once."""

from unittest.mock import patch

import pytest

from repositories.explorer_applications import ExplorerApplicationRepository
from repositories.store import StoreRepository


@pytest.fixture()
def store(tmp_path):
    repo = StoreRepository(tmp_path / "store.db")
    with patch("services.explorer_broadcast.StoreRepository", return_value=repo), \
            patch("services.explorer_broadcast._send_emails") as send_emails:
        repo.sent = send_emails
        yield repo


def make(user_id, status="pending", published=None, email=None, event_url=None, **fields):
    repo = ExplorerApplicationRepository()
    application_id = repo.create_application(user_id, {
        "first_name": "Ruben", "lgs_name": "Waterloo Games", "email": email, **fields,
    })
    repo.update_status(application_id, status)
    if published:
        repo.mark_published(application_id, published)
    if event_url:
        repo.set_event_link(application_id, event_url, "2027-04-10")
    return application_id


def send(client, **body):
    payload = {"audience": "all", "subject": "Timeline", "body": "Hi {first_name}!", "confirm": "send", **body}
    return client.post("/api/explorer/applications/broadcast", json=payload)


def groups(client):
    data = client.get("/api/explorer/applications/broadcast").get_json()
    return {g["value"]: g for g in data["groups"]}


class TestGroups:
    def test_groups_follow_what_applicants_were_told(self, admin_session, app, store):
        make("111", "approved", "approved", email="a@example.com")
        make("222", "approved", "approved", event_url="https://sorcerytcg.com/events/x")
        make("333", "rejected")  # decided but not published: still "waiting"
        make("444", "rejected", "rejected")
        make(None, "approved", source="admin_added")  # never applied

        g = groups(admin_session)
        assert g["all"]["people"] == 4
        assert g["approved"]["people"] == 2
        assert g["needs_event_link"]["people"] == 1
        assert g["awaiting"]["people"] == 1
        assert g["rejected"]["people"] == 1
        assert g["approved"]["emails"] == 1

    def test_one_message_per_person_with_several_applications(self, admin_session, app, store):
        make("111", email="a@example.com")
        make("111", email="a@example.com")
        assert groups(admin_session)["all"]["people"] == 1


class TestSending:
    def test_sends_dm_site_and_email_and_logs_it(self, admin_session, app, store):
        make("111", "approved", "approved", email="a@example.com")
        make("google_9", "approved", "approved")

        result = send(admin_session, audience="approved").get_json()["sent"]
        assert result == {"people": 2, "dms": 1, "emails": 1, "site": 2}
        dm = store.fetch_pending_notifications(("discord_dm",))[0]
        assert dm["recipient"] == "111"
        assert dm["subject"] == "Timeline"
        assert dm["body"] == "Hi Ruben!"
        assert store.sent.call_count == 1
        assert len(store.list_web_notifications("google_9")) == 1

        log = admin_session.get("/api/explorer/applications/broadcast").get_json()["sent"]
        assert log[0]["audience"] == "approved"
        assert log[0]["people"] == 2

    def test_needs_typed_confirmation(self, admin_session, app, store):
        make("111")
        assert send(admin_session, confirm="nope").status_code == 400
        assert store.fetch_pending_notifications(("discord_dm",)) == []

    @pytest.mark.parametrize("body", [
        {"audience": "everyone"}, {"subject": ""}, {"body": ""}, {"body": "x" * 2000},
    ])
    def test_bad_requests_are_refused(self, admin_session, app, store, body):
        assert send(admin_session, **body).status_code == 400

    def test_only_explorer_admins(self, user_session, app, store):
        assert user_session.get("/api/explorer/applications/broadcast").status_code == 403
        assert send(user_session).status_code == 403
