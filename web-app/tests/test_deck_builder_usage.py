"""Admin > Deck Builder Usage: visits, saved decks and builder actions (counts only)."""

import sqlite3
from datetime import datetime, timezone

import pytest

import webapp_config
from repositories.builder_usage import BuilderUsageRepository
from repositories.deck_builder_repo import DeckBuilderRepository
from routes.api import deck_builder as db_routes
from services import builder_usage

TODAY = datetime.now(timezone.utc).strftime("%Y-%m-%d")


@pytest.fixture()
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(webapp_config, "ANALYTICS_DB_PATH", tmp_path / "analytics-usage.db")
    path = tmp_path / "deck_builder.db"
    monkeypatch.setattr(webapp_config, "DECK_BUILDER_DB_PATH", path)
    import migrations.create_deck_builder_tables as mig
    import repositories.deck_builder_repo as repo_mod
    monkeypatch.setattr(mig, "DECK_BUILDER_DB_PATH", path)
    monkeypatch.setattr(repo_mod, "DECK_BUILDER_DB_PATH", path)
    mig.create_deck_builder_tables()
    repo = DeckBuilderRepository(path)
    monkeypatch.setattr(db_routes, "_repo", repo)

    conn = sqlite3.connect(str(webapp_config.ANALYTICS_DB_PATH))
    conn.execute("""CREATE TABLE IF NOT EXISTS session_page_views (
        id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, path TEXT NOT NULL,
        timestamp TEXT NOT NULL, user_id TEXT, username TEXT)""")
    conn.commit()
    conn.close()

    def visit(sid, path, day=TODAY, user_id=None):
        conn = sqlite3.connect(str(webapp_config.ANALYTICS_DB_PATH))
        conn.execute("INSERT INTO session_page_views (session_id, path, timestamp, user_id) VALUES (?, ?, ?, ?)",
                     (sid, path, f"{day} 12:00:00", user_id))
        conn.commit()
        conn.close()
    return visit


def test_visits_once_a_day_per_person_and_admins_left_out(setup):
    setup("s1", "/deck-builder/build")
    setup("s1", "/deck-builder/build")           # same person, same day
    setup("s2", "/deck-builder", user_id="p2")
    setup("s3", "/deck-builder/build", user_id="admin_user_1")
    setup("s4", "/decks/abc", user_id="p4")        # saved deck page, not a builder page
    setup("s5", "/deck-recs")                     # not ours
    out = builder_usage.summary(7)
    pages = {p["key"]: p for p in out["visits"]["pages"]}
    assert pages["build"]["visits"] == 1 and pages["visualizer"]["visits"] == 1
    assert pages["saved"]["visits"] == 1
    assert out["visits"]["people"] == 2 and out["visits"]["logged_in"] == 1
    assert out["visits"]["builder_visits"] == 2
    assert out["daily"][-1] == {"day": TODAY, "people": 2, "visits": 2, "decks": 0}
    with_admins = builder_usage.summary(7, include_admins=True)
    assert with_admins["visits"]["people"] == 3


def test_server_logs_saves_with_origin_and_legality(user_session, setup):
    r = user_session.post("/api/deck-builder/save", json={
        "name": "Zoo", "mainboard": [{"name": "X", "quantity": 1}], "avatar": {"name": "Sparkmage"},
        "origin": "builder", "legal": False})
    assert r.status_code == 201
    deck_id = r.get_json()["id"]
    user_session.post("/api/deck-builder/save", json={
        "name": "Empty", "mainboard": [], "avatar": {"name": "Sparkmage"}, "origin": "create_form"})
    user_session.put(f"/api/deck-builder/{deck_id}", json={
        "name": "Zoo", "mainboard": [{"name": "X", "quantity": 1}], "origin": "builder", "legal": True})
    user_session.put(f"/api/deck-builder/{deck_id}/visibility", json={"is_public": True})
    user_session.delete(f"/api/deck-builder/{deck_id}")

    out = builder_usage.summary(7)
    acts = {a["key"]: a for a in out["actions"]}
    assert acts["deck_created"]["count"] == 2 and acts["deck_created"]["people"] == 1
    assert {d["key"]: d["count"] for d in acts["deck_created"]["details"]} == {"builder": 1, "create_form": 1}
    assert {d["key"]: d["count"] for d in acts["save_legal"]["details"]} == {"legal": 1, "not_legal": 1}
    assert acts["deck_updated"]["count"] == 1
    assert acts["made_public"]["count"] == 1 and acts["deck_deleted"]["count"] == 1
    # Saved decks come from the decks table (the deleted one is gone)
    assert out["decks"]["saved_total"] == 1 and out["decks"]["created"] == 1
    assert out["decks"]["empty"] == 1 and out["decks"]["avatars"] == [{"name": "Sparkmage", "count": 1}]
    assert out["daily"][-1]["decks"] == 1


def test_track_endpoint_allow_list(client, setup):
    assert client.post("/api/deck-builder/track", json={"event": "export", "detail": "copy"}).status_code == 204
    client.post("/api/deck-builder/track", json={"event": "copy_to_builder", "detail": "weird-page"})
    client.post("/api/deck-builder/track", json={"event": "drop_tables", "detail": "x"})
    client.post("/api/deck-builder/track", json={"event": "export", "detail": "something-else"})
    client.post("/api/deck-builder/track", json={"event": "deck_created", "detail": "builder"})  # server-only
    rows = BuilderUsageRepository().rows()
    got = sorted((r[1], r[2]) for r in rows)
    assert got == [("copy_to_builder", "other"), ("export", "copy")]


def test_bots_not_counted(client, setup):
    client.post("/api/deck-builder/track", json={"event": "export", "detail": "copy"},
                headers={"User-Agent": "Googlebot/2.1"})
    assert BuilderUsageRepository().rows() == []


def test_admin_endpoint(client, setup):
    assert client.get("/api/admin/deck-builder-usage").status_code in (401, 403)
    with client.session_transaction() as sess:
        sess["user_id"] = "admin_user_1"
    setup("s1", "/deck-builder/build", day="2026-01-01")
    body = client.get("/api/admin/deck-builder-usage?days=0").get_json()
    assert body["days"] == 0 and body["visits"]["builder_visits"] == 1
    assert body["daily"][0]["day"] == "2026-01-01"
    body = client.get("/api/admin/deck-builder-usage?days=7&admins=1").get_json()
    assert body["include_admins"] is True and body["visits"]["builder_visits"] == 0
