"""Explorer admins set an approved event's Confirmed Date; Navigators can only read it."""

import datetime

import pytest

from repositories.explorer_applications import ExplorerApplicationRepository
from tests.test_explorer_event_links import as_user, make_application


def put_confirmed(client, application_id, value):
    return client.put(f"/api/explorer/applications/{application_id}/confirmed-date",
                      json={"confirmed_date": value})


class TestAdminSetsConfirmedDate:
    def test_admin_sets_and_clears(self, admin_session, app):
        application_id = make_application()
        resp = put_confirmed(admin_session, application_id, "2027-04-17")
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["confirmed_date"] == "2027-04-17"
        assert body["confirmed_date_set_by"]
        saved = ExplorerApplicationRepository().get_application(application_id)
        assert saved["confirmed_date"] == "2027-04-17"
        # Kept apart from the Navigator's own date and the proposed dates
        assert saved["event_date"] is None

        resp = put_confirmed(admin_session, application_id, "")
        assert resp.status_code == 200
        assert resp.get_json()["confirmed_date"] is None

    @pytest.mark.parametrize("value", [
        "2027-02-30",      # no such day
        "2027-13-01",      # no such month
        "04/17/2027",      # wrong form
        "2027-4-7",        # not zero padded
        "April 17",
        "2025-12-31",      # before 2026
        f"{datetime.date.today().year + 3}-01-01",  # too far ahead
        "2027-04-17T10:00",
    ])
    def test_illegal_values_are_refused(self, admin_session, app, value):
        application_id = make_application()
        resp = put_confirmed(admin_session, application_id, value)
        assert resp.status_code == 400
        assert ExplorerApplicationRepository().get_application(application_id)["confirmed_date"] is None

    def test_only_approved_applications(self, admin_session, app):
        application_id = make_application(status="pending", published=False)
        assert put_confirmed(admin_session, application_id, "2027-04-17").status_code == 409

    def test_unknown_application(self, admin_session, app):
        assert put_confirmed(admin_session, 99999, "2027-04-17").status_code == 404


class TestNavigatorCannotChangeIt:
    def test_player_cannot_use_admin_route(self, user_session, app):
        application_id = make_application()
        assert put_confirmed(user_session, application_id, "2027-04-17").status_code == 403

    def test_navigator_sees_it_read_only(self, client, app):
        application_id = make_application()
        ExplorerApplicationRepository().set_confirmed_date(application_id, "2027-04-17", "admin")
        navigator = as_user(client)
        mine = navigator.get("/api/explorer/applications/mine").get_json()["application"]
        assert mine["confirmed_date"] == "2027-04-17"

    def test_navigator_edit_and_event_link_never_touch_it(self, client, app):
        application_id = make_application()
        repo = ExplorerApplicationRepository()
        repo.set_confirmed_date(application_id, "2027-04-17", "admin")
        navigator = as_user(client)
        navigator.put(f"/api/explorer/applications/mine/{application_id}",
                      json={"confirmed_date": "2027-09-09", "city": "Waterloo"})
        navigator.put(f"/api/explorer/applications/mine/{application_id}/event",
                      json={"event_url": "https://sorcerytcg.com/events/abc123",
                            "event_date": "2027-09-09", "confirmed_date": "2027-09-09"})
        assert repo.get_application(application_id)["confirmed_date"] == "2027-04-17"
