"""Approved Navigators share their sorcerytcg.com event link for the public map/calendar."""

from unittest.mock import patch

import pytest

from repositories.explorer_applications import ExplorerApplicationRepository
from repositories.store import StoreRepository

NAVIGATOR = "555000111222333444"
EVENT = "https://sorcerytcg.com/events/abc123"


@pytest.fixture()
def store(tmp_path):
    repo = StoreRepository(tmp_path / "store.db")
    with patch("services.explorer_publish.StoreRepository", return_value=repo):
        yield repo


def make_application(user_id=NAVIGATOR, status="approved", published=True, **fields):
    repo = ExplorerApplicationRepository()
    application_id = repo.create_application(user_id, {
        "first_name": "Ruben", "last_name": "Sanchez", "email": "r@example.com",
        "lgs_name": "Waterloo Games", "city": "Waterloo", "state": "IA", **fields,
    })
    repo.update_status(application_id, status)
    if published:
        repo.mark_published(application_id, status)
    repo.set_coordinates(application_id, 42.49, -92.34)
    return application_id


def as_user(client, user_id=NAVIGATOR):
    with client.session_transaction() as sess:
        sess.clear()
        sess["user_id"] = user_id
        sess["username"] = "Rubonic"
        sess["auth_provider"] = "discord"
    return client


def put_mine(client, application_id, **body):
    return client.put(f"/api/explorer/applications/mine/{application_id}/event", json=body)


class TestNavigatorSubmitsLink:
    def test_approved_navigator_adds_link_and_date(self, client, app):
        application_id = make_application()
        resp = put_mine(as_user(client), application_id,
                        event_url="https://play.sorcerytcg.com/events/abc123?tab=info",
                        event_date="2027-04-10")
        assert resp.status_code == 200
        assert resp.get_json()["event"] == {"event_url": EVENT, "event_date": "2027-04-10"}
        mine = client.get("/api/explorer/applications/mine").get_json()["application"]
        assert mine["event_url"] == EVENT

    def test_not_yet_published_cannot_add(self, client, app):
        application_id = make_application(published=False)
        assert put_mine(as_user(client), application_id, event_url=EVENT, event_date="2027-04-10").status_code == 409

    def test_rejected_cannot_add(self, client, app):
        application_id = make_application(status="rejected")
        assert put_mine(as_user(client), application_id, event_url=EVENT, event_date="2027-04-10").status_code == 409

    def test_someone_elses_application_is_not_found(self, client, app):
        application_id = make_application()
        assert put_mine(as_user(client, "999"), application_id, event_url=EVENT, event_date="2027-04-10").status_code == 404

    @pytest.mark.parametrize("body", [
        {"event_url": "https://example.com/events/1", "event_date": "2027-04-10"},
        {"event_url": EVENT, "event_date": ""},
        {"event_url": EVENT, "event_date": "April"},
    ])
    def test_bad_link_or_date_is_refused(self, client, app, body):
        application_id = make_application()
        assert put_mine(as_user(client), application_id, **body).status_code == 400

    def test_blank_link_clears_it(self, client, app):
        application_id = make_application()
        put_mine(as_user(client), application_id, event_url=EVENT, event_date="2027-04-10")
        resp = put_mine(client, application_id, event_url="")
        assert resp.get_json()["event"] == {"event_url": None, "event_date": None}


class TestAdminSetsLink:
    def test_admin_sets_link(self, admin_session, app):
        application_id = make_application()
        resp = admin_session.put(f"/api/explorer/applications/{application_id}/event",
                                 json={"event_url": EVENT, "event_date": "2027-05-01"})
        assert resp.status_code == 200

    def test_players_cannot_use_admin_route(self, user_session, app):
        application_id = make_application()
        resp = user_session.put(f"/api/explorer/applications/{application_id}/event",
                                json={"event_url": EVENT, "event_date": "2027-05-01"})
        assert resp.status_code == 403


class TestUpcomingEvents:
    def test_lists_every_approved_published_event_and_no_personal_details(self, client, app):
        repo = ExplorerApplicationRepository()
        linked = make_application(store_address="123 Main St, Waterloo, IA 50701")
        repo.set_event_link(linked, EVENT, "2027-04-10")
        repo.set_confirmed_date(linked, "2027-04-17", "admin")
        no_link = make_application("222")  # approved, no link yet: still listed
        unpublished = make_application("333", published=False)
        repo.set_event_link(unpublished, "https://sorcerytcg.com/events/x", "2027-05-10")
        taken_back = make_application("444")
        repo.set_event_link(taken_back, "https://sorcerytcg.com/events/y", "2027-06-10")
        repo.update_status(taken_back, "pending")

        events = client.get("/api/explorer/applications/upcoming-events").get_json()["events"]
        assert [e["id"] for e in events] == [linked, no_link]  # confirmed first
        event = events[0]
        assert event["store"] == "Waterloo Games"
        assert event["event_url"] == EVENT
        assert event["confirmed_date"] == "2027-04-17"
        assert event["address"] == "123 Main St, Waterloo, IA 50701"
        assert event["latitude"] == 42.49
        for private in ("first_name", "last_name", "email", "discord_user_id", "discord_handle",
                        "confirmed_date_set_by"):
            assert private not in event
        assert events[1]["event_url"] is None
        assert events[1]["confirmed_date"] is None
        assert events[1]["address"] == "Waterloo Games, Waterloo, IA"
