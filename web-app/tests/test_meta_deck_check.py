"""Casual queue meta deck check (services/meta_deck_check.py + its API route)."""

import datetime
import json

import pytest

from services import meta_deck_check

BASE_CARDS = [f"Card {i}" for i in range(40)]


def _deck(deck_id, cards, avatar="Archimago", name="Dust Archi"):
    return {
        "id": deck_id,
        "name": name,
        "username": "someone",
        "avatar": [{"name": avatar}],
        "spellbook": [{"name": c, "quantity": 1, "type": "Magic"} for c in cards],
        "atlas": [],
        "sideboard": [],
    }


def _event(root, folder, decks, file_suffix="top8"):
    path = root / folder
    path.mkdir(parents=True)
    (path / f"{folder}{file_suffix}.json").write_text(json.dumps(decks), encoding="utf-8")


def _folder(name, when):
    return f"{name} {when.year} {when.month} {when.day}"


@pytest.fixture
def top8(tmp_path, monkeypatch):
    today = datetime.date.today()
    _event(tmp_path, _folder("Recent Cornerstone", today - datetime.timedelta(days=10)),
           [_deck("recent-1", BASE_CARDS)])
    _event(tmp_path, _folder("Old Cornerstone", today - datetime.timedelta(days=200)),
           [_deck("old-1", [f"Old {i}" for i in range(40)], avatar="Seer")])
    _event(tmp_path, _folder("Sealed Night", today - datetime.timedelta(days=5)),
           [_deck("sealed-1", [f"Sealed {i}" for i in range(40)], avatar="Druid")])
    monkeypatch.setattr(meta_deck_check, "TOP_8_DIR", tmp_path)
    monkeypatch.delenv("META_DECK_THRESHOLD", raising=False)
    monkeypatch.delenv("META_DECK_WINDOW_DAYS", raising=False)
    meta_deck_check.clear_cache()
    yield tmp_path
    meta_deck_check.clear_cache()


def test_near_copy_of_recent_top8_deck_is_meta(top8):
    cards = BASE_CARDS[:-3] + ["Spice 1", "Spice 2", "Spice 3"]  # 37 shared of 43 = 0.86
    result = meta_deck_check.check_deck(cards)
    assert result["meta"] is True
    assert result["match"]["avatar"] == "Archimago"
    assert result["match"]["percent"] == 86
    assert result["match"]["event"].startswith("Recent Cornerstone")


def test_card_names_compared_without_case(top8):
    assert meta_deck_check.check_deck([c.upper() for c in BASE_CARDS])["meta"] is True


def test_homebrew_deck_is_not_meta(top8):
    cards = BASE_CARDS[:20] + [f"Brew {i}" for i in range(20)]  # 20/60 = 0.33
    result = meta_deck_check.check_deck(cards)
    assert result == {"meta": False, "threshold": 0.8, "match": None}


def test_old_events_and_limited_events_are_ignored(top8):
    assert meta_deck_check.check_deck([f"Old {i}" for i in range(40)])["meta"] is False
    assert meta_deck_check.check_deck([f"Sealed {i}" for i in range(40)])["meta"] is False


def test_tiny_deck_never_meta(top8):
    assert meta_deck_check.check_deck(BASE_CARDS[:5])["meta"] is False


def test_threshold_and_window_from_env(top8, monkeypatch):
    cards = BASE_CARDS[:-3] + ["Spice 1", "Spice 2", "Spice 3"]
    monkeypatch.setenv("META_DECK_THRESHOLD", "0.9")
    assert meta_deck_check.check_deck(cards)["meta"] is False
    monkeypatch.setenv("META_DECK_THRESHOLD", "0.8")
    monkeypatch.setenv("META_DECK_WINDOW_DAYS", "365")
    meta_deck_check.clear_cache()
    assert meta_deck_check.check_deck([f"Old {i}" for i in range(40)])["meta"] is True


def test_full_list_file_ignored_when_top8_file_exists(tmp_path):
    today = datetime.date.today()
    folder = _folder("Big Event", today - datetime.timedelta(days=3))
    _event(tmp_path, folder, [_deck("top-1", BASE_CARDS)])
    (tmp_path / folder / f"{folder}.json").write_text(
        json.dumps([_deck("ninth", [f"Ninth {i}" for i in range(40)])]), encoding="utf-8"
    )
    decks = meta_deck_check.load_recent_top8_decks(tmp_path, today=today)
    assert [d.deck_id for d in decks] == ["top-1"]


def test_route_needs_api_key(client, top8):
    response = client.post("/api/internal/meta-deck-check", json={"cards": BASE_CARDS})
    assert response.status_code == 401


def test_route_answers_with_key(client, top8):
    response = client.post(
        "/api/internal/meta-deck-check",
        json={"cards": BASE_CARDS},
        headers={"X-API-Key": "test-api-key-123"},
    )
    assert response.status_code == 200
    body = response.get_json()
    assert body["meta"] is True
    assert body["match"]["percent"] == 100


@pytest.mark.parametrize("payload", [{}, {"cards": "Card 1"}, {"cards": [1, 2]}, {"cards": ["x"] * 201}])
def test_route_rejects_bad_input(client, top8, payload):
    response = client.post(
        "/api/internal/meta-deck-check", json=payload, headers={"X-API-Key": "test-api-key-123"}
    )
    assert response.status_code == 400
