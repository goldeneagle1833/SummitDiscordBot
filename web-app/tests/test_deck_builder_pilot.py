"""deck_builder pilot: pilot status, share links on saved decks.

Tables come from the real migration (old layout first, then upgraded), so the
tests run against the same saved_decks layout production has.
"""

import sqlite3

import pytest

import migrations.create_deck_builder_tables as deck_migration
import routes.api.deck_builder as deck_routes
from repositories.deck_builder_repo import DeckBuilderRepository

# saved_decks as it was before this change (production today)
OLD_LAYOUT = """
    CREATE TABLE saved_decks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL,
        name TEXT NOT NULL,
        source_url TEXT,
        avatar_json TEXT,
        mainboard_json TEXT NOT NULL,
        sideboard_json TEXT NOT NULL DEFAULT '[]',
        card_tags_json TEXT NOT NULL DEFAULT '{}',
        created_at TEXT DEFAULT (datetime('now')),
        updated_at TEXT DEFAULT (datetime('now'))
    )
"""

DECK = {
    "name": "Fire Druid",
    "avatar": {"name": "Druid", "type": "Avatar"},
    "mainboard": [
        {"name": "Raging Taurus", "quantity": 2, "type": "Minion"},
        {"name": "Arid Desert", "quantity": 4, "type": "Site"},
    ],
    "sideboard": [],
    "card_tags": {},
}


@pytest.fixture
def deck_db(tmp_path, monkeypatch):
    db = tmp_path / "deck_builder.db"
    conn = sqlite3.connect(db)
    conn.execute(OLD_LAYOUT)
    conn.execute(
        "INSERT INTO saved_decks (user_id, name, mainboard_json) VALUES ('u_old', 'Old deck', '[]')"
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(deck_migration, "DECK_BUILDER_DB_PATH", db)
    deck_migration.create_deck_builder_tables()
    deck_migration.create_deck_builder_tables()  # safe to run twice
    monkeypatch.setattr(deck_routes, "_repo", DeckBuilderRepository(db))
    return db


@pytest.fixture
def pilot(monkeypatch):
    state = {"on": False}
    monkeypatch.setattr(deck_routes, "is_pilot_active", lambda name: name == "deck_builder" and state["on"])
    return state


def _login(client, user_id):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["username"] = user_id


def _save(client):
    res = client.post("/api/deck-builder/save", json=DECK)
    assert res.status_code == 201
    return res.get_json()["id"]


def test_migration_adds_share_token_and_keeps_old_decks(deck_db):
    conn = sqlite3.connect(deck_db)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(saved_decks)")}
    rows = conn.execute("SELECT name, share_token FROM saved_decks").fetchall()
    conn.close()
    assert "share_token" in cols
    assert rows == [("Old deck", None)]


def test_pilot_status(client, deck_db, pilot):
    assert client.get("/api/deck-builder/pilot").get_json() == {"enabled": False}
    pilot["on"] = True
    assert client.get("/api/deck-builder/pilot").get_json() == {"enabled": True}


def test_admins_always_get_the_builder(admin_session, deck_db, pilot):
    assert admin_session.get("/api/deck-builder/pilot").get_json() == {"enabled": True}


def test_share_link_round_trip(client, deck_db, pilot):
    pilot["on"] = True
    _login(client, "owner_1")
    deck_id = _save(client)

    token = client.post(f"/api/deck-builder/{deck_id}/share", json={"enabled": True}).get_json()["share_token"]
    assert token
    # Turning it on again keeps the same link
    again = client.post(f"/api/deck-builder/{deck_id}/share", json={"enabled": True}).get_json()["share_token"]
    assert again == token
    # The owner's list and deck show the token
    assert client.get("/api/deck-builder/my-decks").get_json()[0]["share_token"] == token
    assert client.get(f"/api/deck-builder/{deck_id}").get_json()["share_token"] == token

    # Anyone (logged out) can open it, without the owner's id
    with client.session_transaction() as sess:
        sess.clear()
    shared = client.get(f"/api/deck-builder/shared/{token}")
    assert shared.status_code == 200
    body = shared.get_json()
    assert body["name"] == "Fire Druid"
    assert body["avatar"]["name"] == "Druid"
    assert len(body["mainboard"]) == 2
    assert "user_id" not in body

    # Stop sharing: the link stops working
    _login(client, "owner_1")
    off = client.post(f"/api/deck-builder/{deck_id}/share", json={"enabled": False}).get_json()
    assert off["share_token"] is None
    assert client.get(f"/api/deck-builder/shared/{token}").status_code == 404


def test_cannot_share_someone_elses_deck(client, deck_db, pilot):
    pilot["on"] = True
    _login(client, "owner_1")
    deck_id = _save(client)
    _login(client, "someone_else")
    res = client.post(f"/api/deck-builder/{deck_id}/share", json={"enabled": True})
    assert res.status_code == 404


def test_share_needs_login(client, deck_db, pilot):
    pilot["on"] = True
    assert client.post("/api/deck-builder/1/share", json={"enabled": True}).status_code == 401


def test_sharing_is_off_while_pilot_is_off(client, deck_db, pilot):
    pilot["on"] = True
    _login(client, "owner_1")
    deck_id = _save(client)
    token = client.post(f"/api/deck-builder/{deck_id}/share", json={"enabled": True}).get_json()["share_token"]

    pilot["on"] = False
    assert client.get(f"/api/deck-builder/shared/{token}").status_code == 404
    assert client.post(f"/api/deck-builder/{deck_id}/share", json={"enabled": False}).status_code == 404


def test_unknown_share_token(client, deck_db, pilot):
    pilot["on"] = True
    assert client.get("/api/deck-builder/shared/nope").status_code == 404
