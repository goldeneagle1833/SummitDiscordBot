"""Pilots (feature flags): public list, admin list and switch."""

import sqlite3

import pytest

import webapp_config


@pytest.fixture()
def elo_db(tmp_path, monkeypatch):
    path = tmp_path / "elo.db"
    monkeypatch.setattr(webapp_config, "ELO_DB_PATH", path)
    return path


def _bot_table(path, rows):
    """The table exactly as the Discord bot creates it (pilots_repo.py)."""
    conn = sqlite3.connect(str(path))
    conn.execute("""CREATE TABLE IF NOT EXISTS pilots (
        name TEXT PRIMARY KEY,
        enabled INTEGER NOT NULL DEFAULT 0
    )""")
    conn.executemany("INSERT INTO pilots (name, enabled) VALUES (?, ?)", rows)
    conn.commit()
    conn.close()


def test_public_pilots_off_without_table(client, elo_db):
    r = client.get("/api/pilots")
    assert r.status_code == 200
    assert r.get_json()["pilots"] == {
        "deck_builder_layout": False, "token_creator": False, "community_groups": False,
        "lifetime_avatar_ratings": False,
    }


def test_public_pilots_reads_bot_table(client, elo_db):
    _bot_table(elo_db, [("deck_page_layout", 1), ("RankedQueue", 1)])
    pilots = client.get("/api/pilots").get_json()["pilots"]
    # queue pilots are not exposed; deck_page_layout is retired
    assert pilots == {
        "deck_builder_layout": False, "token_creator": False, "community_groups": False,
        "lifetime_avatar_ratings": False,
    }


def test_admin_list_includes_known_and_saved(admin_session, elo_db):
    _bot_table(elo_db, [("RankedQueue", 1), ("SomeOldPilot", 0), ("deck_page_layout", 1)])
    r = admin_session.get("/api/admin/pilots")
    assert r.status_code == 200
    by_name = {p["name"]: p for p in r.get_json()["pilots"]}
    assert by_name["RankedQueue"]["enabled"] is True
    assert by_name["limited_leaderboard"]["enabled"] is False
    assert by_name["limited_leaderboard"]["saved"] is False
    assert by_name["SomeOldPilot"]["where"] == "unknown"
    # The new deck page is live for everyone; its old switch is not listed
    assert "deck_page_layout" not in by_name


def test_admin_switch_on_and_off(admin_session, elo_db):
    def enabled():
        pilots = admin_session.get("/api/admin/pilots").get_json()["pilots"]
        return {p["name"]: p["enabled"] for p in pilots}["limited_leaderboard"]

    r = admin_session.post("/api/admin/pilots", json={"name": "limited_leaderboard", "enabled": True})
    assert r.status_code == 200
    assert enabled() is True
    admin_session.post("/api/admin/pilots", json={"name": "limited_leaderboard", "enabled": False})
    assert enabled() is False


def test_switch_rejects_bad_input(admin_session, elo_db):
    assert admin_session.post("/api/admin/pilots", json={"name": "bad name!", "enabled": True}).status_code == 400
    assert admin_session.post("/api/admin/pilots", json={"name": "ok_name", "enabled": "yes"}).status_code == 400


def test_admin_routes_need_admin(client, user_session, elo_db):
    assert user_session.get("/api/admin/pilots").status_code in (401, 403)
    assert user_session.post("/api/admin/pilots", json={"name": "x_y", "enabled": True}).status_code in (401, 403)


def test_admin_routes_logged_out(client, elo_db):
    assert client.get("/api/admin/pilots").status_code in (401, 403)


def test_pilot_on_for_added_player_only(client, admin_session, elo_db):
    _bot_table(elo_db, [("limited_leaderboard", 0)])
    r = admin_session.post("/api/admin/pilots/limited_leaderboard/users",
                           json={"user_id": "555", "display_name": "Tester"})
    assert r.status_code == 200
    row = {p["name"]: p for p in r.get_json()["pilots"]}["limited_leaderboard"]
    assert row["enabled"] is False
    assert [u["user_id"] for u in row["users"]] == ["555"]
    assert row["users"][0]["display_name"] == "Tester"

    from services import pilots as svc
    assert svc.is_pilot_active("limited_leaderboard", "555") is True
    assert svc.is_pilot_active("limited_leaderboard", "556") is False
    assert svc.is_pilot_active("limited_leaderboard") is False

    # Adding twice keeps one row; removing turns it back off for them
    admin_session.post("/api/admin/pilots/limited_leaderboard/users", json={"user_id": "555", "display_name": "T2"})
    row = {p["name"]: p for p in admin_session.get("/api/admin/pilots").get_json()["pilots"]}["limited_leaderboard"]
    assert len(row["users"]) == 1 and row["users"][0]["display_name"] == "T2"
    r = admin_session.delete("/api/admin/pilots/limited_leaderboard/users/555")
    assert r.status_code == 200
    assert svc.is_pilot_active("limited_leaderboard", "555") is False


def test_public_pilots_follow_signed_in_player(client, elo_db, monkeypatch):
    from services import pilots as svc
    monkeypatch.setattr(svc, "PUBLIC_PILOTS", ("some_pilot",))
    svc.add_user("some_pilot", "777", "P")
    assert client.get("/api/pilots").get_json()["pilots"] == {"some_pilot": False}
    with client.session_transaction() as s:
        s["user_id"] = "777"
    assert client.get("/api/pilots").get_json()["pilots"] == {"some_pilot": True}


def test_pilot_user_routes_need_admin(client, user_session, elo_db):
    assert user_session.post("/api/admin/pilots/x_y/users", json={"user_id": "1"}).status_code in (401, 403)
    assert user_session.delete("/api/admin/pilots/x_y/users/1").status_code in (401, 403)
    assert client.post("/api/admin/pilots/x_y/users", json={"user_id": "1"}).status_code in (401, 403)


def test_add_user_rejects_bad_input(admin_session, elo_db):
    assert admin_session.post("/api/admin/pilots/bad name!/users", json={"user_id": "1"}).status_code in (400, 404)
    assert admin_session.post("/api/admin/pilots/ok_name/users", json={}).status_code == 400


def test_token_creator_pilot_listed_and_per_player(client, admin_session, elo_db):
    """Summit Token Creator: on Admin > Pilots, off by default, on for an added player."""
    by_name = {p["name"]: p for p in admin_session.get("/api/admin/pilots").get_json()["pilots"]}
    assert by_name["token_creator"]["where"] == "website"
    assert by_name["token_creator"]["enabled"] is False

    r = admin_session.post("/api/admin/pilots/token_creator/users", json={"user_id": "888", "display_name": "Maker"})
    assert r.status_code == 200
    with client.session_transaction() as s:
        s["user_id"] = "888"
    assert client.get("/api/pilots").get_json()["pilots"]["token_creator"] is True
    with client.session_transaction() as s:
        s["user_id"] = "889"
    assert client.get("/api/pilots").get_json()["pilots"]["token_creator"] is False
