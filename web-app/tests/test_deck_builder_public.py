"""Deck builder Public / Private decks: profile list + public deck view."""

import sqlite3

import pytest

import webapp_config
from routes.api import deck_builder as db_routes
from repositories.deck_builder_repo import DeckBuilderRepository


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    path = tmp_path / "deck_builder.db"
    monkeypatch.setattr(webapp_config, "DECK_BUILDER_DB_PATH", path)
    import migrations.create_deck_builder_tables as mig
    monkeypatch.setattr(mig, "DECK_BUILDER_DB_PATH", path)
    mig.create_deck_builder_tables()
    mig.create_deck_builder_tables()  # second run: column already there
    r = DeckBuilderRepository(path)
    monkeypatch.setattr(db_routes, "_repo", r)
    return r


def test_migration_adds_is_public(repo, tmp_path):
    cols = {row[1] for row in sqlite3.connect(tmp_path / "deck_builder.db").execute("PRAGMA table_info(saved_decks)")}
    assert "is_public" in cols


def test_create_empty_deck_with_avatar_and_public(user_session, repo):
    r = user_session.post("/api/deck-builder/save", json={
        "name": "New one", "mainboard": [], "avatar": {"name": "Sparkmage"}, "is_public": True})
    assert r.status_code == 201
    deck_id = r.get_json()["id"]
    assert user_session.post("/api/deck-builder/save", json={"name": "x", "mainboard": []}).status_code == 400
    mine = user_session.get("/api/deck-builder/my-decks").get_json()
    assert mine[0]["id"] == deck_id and mine[0]["is_public"] is True and mine[0]["avatar"] == "Sparkmage"


def test_public_list_and_view(client, repo):
    pub = repo.save_deck("regular_user_1", "Shown", [{"name": "A", "quantity": 2}], [], {}, {"name": "Sparkmage"}, is_public=True)
    priv = repo.save_deck("regular_user_1", "Hidden", [{"name": "B", "quantity": 1}], [], {}, None, is_public=False)

    decks = client.get("/api/deck-builder/player/regular_user_1/public").get_json()["decks"]
    assert [d["name"] for d in decks] == ["Shown"]

    shown = client.get(f"/api/deck-builder/public-deck/{pub}")
    assert shown.status_code == 200
    body = shown.get_json()
    assert body["name"] == "Shown" and body["is_owner"] is False and body["mainboard"][0]["name"] == "A"
    assert "card_tags" not in body
    assert client.get(f"/api/deck-builder/public-deck/{priv}").status_code == 404

    with client.session_transaction() as sess:
        sess["user_id"] = "regular_user_1"
    own = client.get(f"/api/deck-builder/public-deck/{priv}").get_json()
    assert own["is_owner"] is True


def test_update_switches_public(user_session, repo):
    deck_id = repo.save_deck("regular_user_1", "D", [{"name": "A"}], [], {})
    r = user_session.put(f"/api/deck-builder/{deck_id}", json={"name": "D", "mainboard": [{"name": "A"}], "is_public": True})
    assert r.status_code == 200
    assert repo.list_public_decks({"regular_user_1"})[0]["id"] == deck_id


def test_quick_visibility_switch(user_session, repo):
    deck_id = repo.save_deck("regular_user_1", "Mine", [{"name": "A", "quantity": 2}], [], {}, {"name": "Sparkmage"}, is_public=False)
    r = user_session.put(f"/api/deck-builder/{deck_id}/visibility", json={"is_public": True})
    assert r.status_code == 200 and r.get_json()["is_public"] is True
    mine = user_session.get("/api/deck-builder/my-decks").get_json()
    assert mine[0]["is_public"] is True and mine[0]["spellbook_count"] == 2  # cards untouched
    assert user_session.put(f"/api/deck-builder/{deck_id}/visibility", json={}).status_code == 400
    assert user_session.put("/api/deck-builder/99999/visibility", json={"is_public": True}).status_code == 404


def test_visibility_switch_refuses_other_players_deck(user_session, repo):
    other = repo.save_deck("someone_else", "Theirs", [], [], {}, {"name": "Sparkmage"}, is_public=False)
    assert user_session.put(f"/api/deck-builder/{other}/visibility", json={"is_public": True}).status_code == 404
    assert repo.list_public_decks(["someone_else"]) == []


def test_deck_ids_are_random_not_row_numbers(user_session, repo):
    """Deck links use a random id, so ?deck=36, 37, ... can't be walked."""
    ids = [user_session.post("/api/deck-builder/save", json={"name": f"D{i}", "mainboard": [{"name": "A"}]}).get_json()["id"]
           for i in range(3)]
    assert len(set(ids)) == 3
    for deck_id in ids:
        assert isinstance(deck_id, str) and not deck_id.isdigit() and len(deck_id) >= 12
    mine = user_session.get("/api/deck-builder/my-decks").get_json()
    assert {d["id"] for d in mine} == set(ids)
    loaded = user_session.get(f"/api/deck-builder/{ids[0]}").get_json()
    assert loaded["id"] == ids[0] and "public_id" not in loaded


def test_old_number_links_only_work_for_owner(client, user_session, repo):
    link_id = repo.save_deck("regular_user_1", "Mine", [{"name": "A"}], [], {}, is_public=True)
    row = sqlite3.connect(repo._db_path).execute("SELECT id FROM saved_decks WHERE public_id = ?", (link_id,)).fetchone()[0]
    # Owner: the old number still opens the deck and answers with the random id
    assert user_session.get(f"/api/deck-builder/{row}").get_json()["id"] == link_id
    assert user_session.get(f"/api/deck-builder/public-deck/{row}").get_json()["id"] == link_id
    # Anyone else: the number finds nothing, even for a Public deck
    with client.session_transaction() as sess:
        sess["user_id"] = "someone_else"
    assert client.get(f"/api/deck-builder/public-deck/{row}").status_code == 404
    assert client.get(f"/api/deck-builder/public-deck/{link_id}").status_code == 200


def test_migration_backfills_link_ids(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("""CREATE TABLE saved_decks (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL,
                    name TEXT NOT NULL, source_url TEXT, avatar_json TEXT, mainboard_json TEXT NOT NULL,
                    sideboard_json TEXT NOT NULL DEFAULT '[]', card_tags_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT, updated_at TEXT)""")
    conn.executemany("INSERT INTO saved_decks (user_id, name, mainboard_json) VALUES (?, ?, '[]')", [("1", "a"), ("2", "b")])
    conn.commit()
    conn.close()
    import migrations.create_deck_builder_tables as mig
    monkeypatch.setattr(mig, "DECK_BUILDER_DB_PATH", path)
    mig.create_deck_builder_tables()
    links = [r[0] for r in sqlite3.connect(path).execute("SELECT public_id FROM saved_decks")]
    assert len(links) == 2 and all(links) and len(set(links)) == 2


KEY = {"X-API-Key": "test-api-key-123"}


def test_link_deck_for_the_bot_queue(client, repo, monkeypatch):
    # Bruce 2026-12-22: join the LFG queue with a Summit deck link
    monkeypatch.setattr(db_routes, "_get_card_metadata", lambda: {
        "ignisrex": {"type": "Minion", "rarity": "Unique", "sub_types": "Dragon"},
        "aridDesert".lower(): {"type": "Site", "rarity": "Ordinary"},
    })
    monkeypatch.setattr(db_routes, "_resolve_card_image", lambda name: None)
    deck_id = repo.save_deck(
        "u1", "Dragons", [{"name": "Arid Desert", "quantity": 2}, {"name": "Firebolts", "quantity": 4}],
        [{"name": "Ignis Rex", "quantity": 1}], {}, avatar={"name": "Dragonlord"}, is_public=False,
    )
    r = client.get(f"/api/deck-builder/link-deck/{deck_id}", headers=KEY)
    assert r.status_code == 200
    deck = r.get_json()
    assert deck["avatar"][0]["name"] == "Dragonlord"
    assert [c["name"] for c in deck["atlas"]] == ["Arid Desert"]
    assert [(c["name"], c["quantity"]) for c in deck["spellbook"]] == [("Firebolts", 4)]
    assert deck["sideboard"][0]["name"] == "Ignis Rex" and deck["sideboard"][0]["rarity"] == "Unique"
    assert deck["maybeboard"] == [] and deck["is_public"] is False


def test_link_deck_needs_key_and_link_id(client, repo):
    deck_id = repo.save_deck("u1", "D", [], [], {}, avatar={"name": "Dragonlord"}, is_public=True)
    assert client.get(f"/api/deck-builder/link-deck/{deck_id}").status_code in (401, 403)
    assert client.get("/api/deck-builder/link-deck/1", headers=KEY).status_code == 404
    assert client.get("/api/deck-builder/link-deck/nope", headers=KEY).status_code == 404


def test_link_deck_carries_the_builder_champion_pick(client, repo, monkeypatch):
    # The builder keeps "Dragonlord's Dragon" on the Avatar, outside the deck
    monkeypatch.setattr(db_routes, "_get_card_metadata", lambda: {
        "talamhdreig": {"type": "Minion", "rarity": "Unique", "sub_types": "Dragon"}})
    monkeypatch.setattr(db_routes, "_resolve_card_image", lambda name: None)
    deck_id = repo.save_deck("u1", "AoE", [], [{"name": "Wild Boars", "quantity": 1}], {},
                             avatar={"name": "Dragonlord", "champion": "Talamh Dreig"}, is_public=True)
    deck = client.get(f"/api/deck-builder/link-deck/{deck_id}", headers=KEY).get_json()
    assert [(c["name"], c["rarity"]) for c in deck["maybeboard"]] == [("Talamh Dreig", "Unique")]
    # Already in the collection: not added twice
    deck_id = repo.save_deck("u1", "AoE", [], [{"name": "Talamh Dreig", "quantity": 1}], {},
                             avatar={"name": "Dragonlord", "champion": "Talamh Dreig"}, is_public=True)
    assert client.get(f"/api/deck-builder/link-deck/{deck_id}", headers=KEY).get_json()["maybeboard"] == []
