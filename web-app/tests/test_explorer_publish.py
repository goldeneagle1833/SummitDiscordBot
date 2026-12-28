"""Tests for publishing Explorer application decisions to applicants."""

from unittest.mock import patch

import pytest

from repositories.explorer_applications import ExplorerApplicationRepository
from repositories.store import StoreRepository

APPLICANT_ID = "555000111222333444"


@pytest.fixture()
def store(tmp_path):
    """A store.db of the test's own, standing in for the notification outbox."""
    repo = StoreRepository(tmp_path / "store.db")
    with patch("services.explorer_publish.StoreRepository", return_value=repo):
        yield repo


def make_application(discord_user_id=APPLICANT_ID, status="pending", **fields):
    repo = ExplorerApplicationRepository()
    application_id = repo.create_application(
        discord_user_id,
        {"first_name": "Ruben", "last_name": "Sanchez", "lgs_name": "Waterloo Games", **fields},
    )
    if status != "pending":
        repo.update_status(application_id, status)
    return application_id


def as_applicant(client, user_id=APPLICANT_ID):
    with client.session_transaction() as sess:
        sess.clear()
        sess["user_id"] = user_id
        sess["username"] = "Rubonic"
        sess["auth_provider"] = "discord"
    return client


def queued_dms(store):
    return store.fetch_pending_notifications(("discord_dm",))


def publish(client, confirm="publish"):
    return client.post("/api/explorer/applications/publish", json={"confirm": confirm})


class TestApplicantSeesOnlyPublishedDecisions:
    @pytest.mark.parametrize("status", ["pre_approved", "flagged", "approved", "rejected"])
    def test_an_unpublished_status_reads_as_pending(self, client, app, status):
        make_application(status=status)
        application = as_applicant(client).get(
            "/api/explorer/applications/mine"
        ).get_json()["application"]
        assert application["status"] == "pending"
        assert "published_status" not in application

    def test_a_decided_application_stays_editable_until_published(self, client, app):
        make_application(status="approved")
        application = as_applicant(client).get(
            "/api/explorer/applications/mine"
        ).get_json()["application"]
        assert application["editable"] is True

        res = client.put("/api/explorer/applications/mine", json={"city": "Richmond"})
        assert res.status_code == 200
        assert res.get_json()["application"]["status"] == "pending"

    def test_publishing_locks_the_application(self, admin_session, app, store):
        make_application(status="rejected")
        publish(admin_session)

        client = as_applicant(admin_session)
        application = client.get("/api/explorer/applications/mine").get_json()["application"]
        assert application["editable"] is False
        res = client.put("/api/explorer/applications/mine", json={"city": "Richmond"})
        assert res.status_code == 409

    def test_withdrawing_a_published_decision_reopens_editing(self, admin_session, app, store):
        application_id = make_application(status="approved")
        publish(admin_session)
        ExplorerApplicationRepository().update_status(application_id, "pending")
        publish(admin_session)

        client = as_applicant(admin_session)
        res = client.put("/api/explorer/applications/mine", json={"city": "Richmond"})
        assert res.status_code == 200

    def test_a_pending_application_is_editable(self, client, app):
        make_application()
        application = as_applicant(client).get(
            "/api/explorer/applications/mine"
        ).get_json()["application"]
        assert application["editable"] is True

    def test_the_decision_shows_once_published(self, admin_session, app, store):
        make_application(status="approved")
        assert publish(admin_session).status_code == 200

        application = as_applicant(admin_session).get(
            "/api/explorer/applications/mine"
        ).get_json()["application"]
        assert application["status"] == "approved"


class TestPublishing:
    def test_requires_the_typed_confirmation(self, admin_session, app, store):
        make_application(status="approved")
        for confirm in (None, "", "yes", "publis"):
            assert publish(admin_session, confirm).status_code == 400
        assert queued_dms(store) == []

    def test_confirmation_ignores_case_and_spaces(self, admin_session, app, store):
        make_application(status="approved")
        assert publish(admin_session, "  Publish ").status_code == 200

    def test_only_explorer_admins_can_publish(self, user_session, app, store):
        make_application(status="approved")
        assert publish(user_session).status_code == 403
        assert user_session.get("/api/explorer/applications/publish").status_code == 403

    def test_explorer_admins_can_publish(self, explorer_admin_session, app, store):
        make_application(status="approved")
        assert publish(explorer_admin_session).status_code == 200

    def test_dms_and_notifies_each_decided_applicant(self, admin_session, app, store):
        make_application("111", status="approved")
        make_application("222", status="rejected")
        make_application("333", status="pending")
        make_application("444", status="pre_approved")

        result = publish(admin_session).get_json()["published"]
        assert result["approved"] == 1
        assert result["rejected"] == 1
        assert result["dms_queued"] == 2

        dms = {n["recipient"]: n for n in queued_dms(store)}
        assert set(dms) == {"111", "222"}
        assert "approved" in dms["111"]["subject"]
        assert "not able to accept" in dms["222"]["body"]

        assert len(store.list_web_notifications("111")) == 1
        assert store.list_web_notifications("111")[0]["type"] == "explorer_application"
        assert store.list_web_notifications("333") == []

    def test_flagged_is_never_sent_and_does_not_hold_up_others(self, admin_session, app, store):
        make_application("111", status="approved")
        flagged = make_application("555", status="flagged")

        preview = admin_session.get("/api/explorer/applications/publish").get_json()["pending"]
        assert preview["total"] == 1

        result = publish(admin_session).get_json()["published"]
        assert result["approved"] == 1
        assert {n["recipient"] for n in queued_dms(store)} == {"111"}
        assert store.list_web_notifications("555") == []
        stored = ExplorerApplicationRepository().get_application(flagged)
        assert stored["status"] == "flagged"
        assert stored["published_status"] is None

        # Clearing the flag later and approving sends it on the next publish.
        ExplorerApplicationRepository().update_status(flagged, "approved")
        publish(admin_session)
        assert {n["recipient"] for n in queued_dms(store)} == {"111", "555"}

    def test_publishing_twice_does_not_message_twice(self, admin_session, app, store):
        make_application(status="approved")
        publish(admin_session)
        result = publish(admin_session).get_json()["published"]
        assert result["total"] == 0
        assert len(queued_dms(store)) == 1

    def test_a_changed_decision_is_sent_again(self, admin_session, app, store):
        application_id = make_application(status="rejected")
        publish(admin_session)
        ExplorerApplicationRepository().update_status(application_id, "approved")
        publish(admin_session)
        subjects = [n["subject"] for n in queued_dms(store)]
        assert len(subjects) == 2
        assert "approved" in subjects[-1]

    def test_a_decision_taken_back_to_review_is_hidden_quietly(self, admin_session, app, store):
        application_id = make_application(status="approved")
        publish(admin_session)
        ExplorerApplicationRepository().update_status(application_id, "pending")

        preview = admin_session.get("/api/explorer/applications/publish").get_json()["pending"]
        assert preview["withdrawn"] == 1

        publish(admin_session)
        assert len(queued_dms(store)) == 1  # only the original approval
        application = as_applicant(admin_session).get(
            "/api/explorer/applications/mine"
        ).get_json()["application"]
        assert application["status"] == "pending"

    def test_google_applicants_get_a_site_notification_but_no_dm(self, admin_session, app, store):
        make_application("google_998877", status="approved")
        result = publish(admin_session).get_json()["published"]
        assert result["dms_queued"] == 0
        assert result["web_notifications"] == 1
        assert len(store.list_web_notifications("google_998877")) == 1

    def test_admin_added_candidates_are_published_without_messages(self, admin_session, app, store):
        make_application(None, status="approved")
        preview = admin_session.get("/api/explorer/applications/publish").get_json()["pending"]
        assert preview["no_account"] == 1

        result = publish(admin_session).get_json()["published"]
        assert result["approved"] == 1
        assert result["dms_queued"] == 0

    def test_preview_counts_pending_changes(self, admin_session, app, store):
        make_application("111", status="approved")
        make_application("222", status="rejected")
        make_application("333", status="pre_approved")
        preview = admin_session.get("/api/explorer/applications/publish").get_json()["pending"]
        assert preview == {
            "approved": 1, "rejected": 1, "withdrawn": 0, "no_account": 0, "with_email": 0, "total": 2,
        }


class TestDecisionMessages:
    def test_default_approval_message_is_the_navigator_invite(self, admin_session, app, store):
        make_application("111", status="approved")
        publish(admin_session)
        dm = queued_dms(store)[0]
        assert "approved to host an Explorer Series event in 2027" in dm["body"]
        assert "https://discord.gg/" in dm["body"]

    def test_admins_can_read_and_set_the_messages(self, admin_session, app, store):
        data = admin_session.get("/api/explorer/applications/messages").get_json()
        assert set(data["messages"]) == {"approved", "rejected"}
        assert data["placeholders"] == ["first_name", "store", "link"]

        resp = admin_session.put("/api/explorer/applications/messages", json={
            "approved": {"subject": "Welcome aboard {first_name}", "body": "Hi {first_name} from {store}! {link} {unknown}"},
            "rejected": {"subject": "Sorry", "body": "Not this time, {first_name}."},
        })
        assert resp.status_code == 200

        make_application("111", status="approved")
        make_application("222", status="rejected")
        publish(admin_session)
        dms = {n["recipient"]: n for n in queued_dms(store)}
        assert dms["111"]["subject"] == "Welcome aboard Ruben"
        assert dms["111"]["body"].startswith("Hi Ruben from Waterloo Games! http")
        assert dms["111"]["body"].endswith("/explorer-series/host {unknown}")
        assert dms["222"]["body"] == "Not this time, Ruben."

    def test_blank_or_too_long_messages_are_refused(self, admin_session, app, store):
        ok = {"subject": "s", "body": "b"}
        resp = admin_session.put("/api/explorer/applications/messages", json={
            "approved": {"subject": "", "body": "x"}, "rejected": ok,
        })
        assert resp.status_code == 400
        resp = admin_session.put("/api/explorer/applications/messages", json={
            "approved": {"subject": "s", "body": "x" * 2000}, "rejected": ok,
        })
        assert resp.status_code == 400

    def test_only_explorer_admins_can_set_messages(self, user_session, app, store):
        assert user_session.get("/api/explorer/applications/messages").status_code == 403
        assert user_session.put("/api/explorer/applications/messages", json={}).status_code == 403


class TestDecisionEmails:
    def test_applicants_with_an_email_also_get_it_by_email(self, admin_session, app, store):
        make_application("111", status="approved", email="ruben@example.com")
        make_application("222", status="rejected", email="not-an-email")
        make_application(None, status="approved", email="candidate@example.com")

        preview = admin_session.get("/api/explorer/applications/publish").get_json()["pending"]
        assert preview["with_email"] == 1

        sent = []
        with patch("services.explorer_publish._send_emails", lambda s, q: sent.extend(q)), \
                patch("services.explorer_publish.threading.Thread") as thread:
            thread.side_effect = lambda target, args, daemon: type(
                "T", (), {"start": lambda self: target(*args)})()
            result = publish(admin_session).get_json()["published"]

        assert result["emails_queued"] == 1
        assert [to for _, to, _, _ in sent] == ["ruben@example.com"]
        dm = next(n for n in queued_dms(store) if n["recipient"] == "111")
        email = store.fetch_pending_notifications(("email",))[0]
        assert email["recipient"] == "ruben@example.com"
        assert email["subject"] == dm["subject"]
        assert email["body"] == dm["body"]

    def test_email_is_sent_through_smtp(self, app, store):
        from services import explorer_publish
        nid = store.enqueue_notification(None, "email", "a@b.co", "Subj", "Body")
        with patch("services.store_notifications.StoreNotificationService._try_send_email") as send:
            explorer_publish._send_emails(store, [(nid, "a@b.co", "Subj", "Body")])
        send.assert_called_once_with(nid, "a@b.co", "Subj", "Body")
