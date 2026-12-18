"""Explorer admins switch new host applications on and off."""

from repositories.explorer_applications import ExplorerApplicationRepository
from tests.test_explorer_applications import valid_application

APPLICANT = "555000111222333444"
FORM = {
    "first_name": "Ruben", "last_name": "Sanchez", "email": "r@example.com",
    "city": "Waterloo", "state": "IA", "lgs_name": "Waterloo Games",
}


def as_user(client, user_id=APPLICANT):
    with client.session_transaction() as sess:
        sess.clear()
        sess["user_id"] = user_id
        sess["username"] = "Rubonic"
        sess["auth_provider"] = "discord"
    return client


def test_open_by_default(client, app):
    assert client.get("/api/explorer/applications/open").get_json()["open"] is True


def test_closing_blocks_new_applications_but_not_edits(admin_session, app):
    application_id = ExplorerApplicationRepository().create_application(APPLICANT, FORM)
    assert admin_session.post("/api/explorer/applications/open", json={"open": False}).get_json()["open"] is False

    client = as_user(admin_session)
    assert client.get("/api/explorer/applications/open").get_json()["open"] is False
    assert client.post("/api/explorer/applications", json=valid_application()).status_code == 403
    edit = client.put(f"/api/explorer/applications/mine/{application_id}", json={"city": "Cedar Falls"})
    assert edit.status_code == 200


def test_reopening(admin_session, app):
    admin_session.post("/api/explorer/applications/open", json={"open": False})
    admin_session.post("/api/explorer/applications/open", json={"open": True})
    resp = as_user(admin_session).post("/api/explorer/applications", json=valid_application())
    assert resp.status_code == 201


def test_only_explorer_admins_can_switch(user_session, app):
    assert user_session.post("/api/explorer/applications/open", json={"open": False}).status_code == 403


def test_needs_a_boolean(admin_session, app):
    assert admin_session.post("/api/explorer/applications/open", json={"open": "no"}).status_code == 400
