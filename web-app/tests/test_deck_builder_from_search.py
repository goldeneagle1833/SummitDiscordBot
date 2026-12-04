"""Deck Visualizer: load a deck picked from site search / the deck finder."""

import json
from types import SimpleNamespace

import pytest

from repositories.deck_rec_repo import DeckRecRepository
from routes.api import deck_builder as db_routes
from routes.api import deck_recommendations as deck_rec_routes


def _card(name, card_type="Minion", qty=1):
    return {"name": name, "quantity": qty, "type": card_type}


EVENT_DECK = {
    "id": "cmevent0001",
    "name": "Thirst Trap",
    "username": "jams",
    "avatar": [{"name": "Avatar of Water", "quantity": 1}],
    "spellbook": [_card("Poison Nova", "Magic", 2)],
    "atlas": [_card("Spring River", "Site", 3)],
    "sideboard": [],
}


@pytest.fixture()
def events_dir(tmp_path, monkeypatch):
    root = tmp_path / "events"
    folder = root / "Trials"
    folder.mkdir(parents=True)
    (folder / "Trials.json").write_text(json.dumps([EVENT_DECK]))
    monkeypatch.setattr(DeckRecRepository, "__init__",
                        lambda self, top8_dir=None, db_path=None: setattr(self, "_top8_dir", root)
                        or setattr(self, "_db_path", tmp_path / "none.db"))
    staff = SimpleNamespace(deck_id="staff1", deck_name="Staff Pick", curiosa_url="https://curiosa.io/decks/staff1")
    monkeypatch.setattr(deck_rec_routes, "_load_seeds", lambda: (DeckRecRepository(), [staff]))
    monkeypatch.setattr(db_routes, "_get_card_metadata", lambda: {})
    monkeypatch.setattr(db_routes, "_resolve_card_image", lambda name: None)
    return root


def test_event_deck_loads_from_saved_copy(client, events_dir, monkeypatch):
    class NoCuriosa:
        def fetch_deck_data(self, url):
            raise AssertionError("should not fetch")

    monkeypatch.setattr(db_routes, "CuriosaService", NoCuriosa)
    resp = client.post("/api/deck-builder/from-search", json={"deck_id": "cmevent0001"})
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["name"] == "Thirst Trap"
    assert body["avatar"][0]["name"] == "Avatar of Water"
    assert [c["name"] for c in body["spellbook"]] == ["Poison Nova"]
    assert body["atlas"][0]["quantity"] == 3


def test_staff_pick_fetches_its_deck_link(client, events_dir, monkeypatch):
    seen = []

    class FakeCuriosa:
        def fetch_deck_data(self, url):
            seen.append(url)
            return json.dumps({"id": "staff1", "avatar": [], "spellbook": [_card("Lightning Bolt", "Magic")],
                               "atlas": [], "sideboard": []})

    monkeypatch.setattr(db_routes, "CuriosaService", FakeCuriosa)
    resp = client.post("/api/deck-builder/from-search", json={"deck_id": "staff1"})
    assert resp.status_code == 200
    assert seen == ["https://curiosa.io/decks/staff1"]
    assert resp.get_json()["name"] == "Staff Pick"


def test_unknown_or_bad_ids(client, events_dir):
    assert client.post("/api/deck-builder/from-search", json={"deck_id": "nope"}).status_code == 404
    assert client.post("/api/deck-builder/from-search", json={"deck_id": "../x"}).status_code == 400
    assert client.post("/api/deck-builder/from-search", json={}).status_code == 400


def test_featured_deck(client, events_dir, monkeypatch):
    monkeypatch.setattr(db_routes, "_featured_deck_raw",
                        lambda uid: dict(EVENT_DECK, name="My Featured") if uid == "123" else None)
    resp = client.post("/api/deck-builder/from-search", json={"deck_id": "featured-123"})
    assert resp.status_code == 200
    assert resp.get_json()["name"] == "My Featured"
    assert client.post("/api/deck-builder/from-search", json={"deck_id": "featured-999"}).status_code == 404
