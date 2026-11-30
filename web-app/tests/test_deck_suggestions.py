"""Deck Builder suggestions: weighted share of similar public Top 8 decks."""

import pytest

import routes.api.deck_builder as deck_routes
from services import deck_suggestions

DECKS = [
    {"avatar": "Sparkmage", "cards": {"Blaze", "Burning Hands", "Arid Desert"}},
    {"avatar": "Sparkmage", "cards": {"Blaze", "Lightning Bolt", "Arid Desert"}},
    {"avatar": "Sparkmage", "cards": {"Blaze", "Lightning Bolt", "Spire"}},
    {"avatar": "Druid", "cards": {"Raging Taurus", "Arid Desert", "Bear"}},
]


def test_avatar_only_gets_that_avatars_usual_cards():
    result = deck_suggestions.suggest("Sparkmage", [], decks=DECKS, win_rates={})
    names = [s["name"] for s in result["suggestions"]]
    assert names[0] == "Blaze"           # in all three Sparkmage decks
    assert names.index("Lightning Bolt") < names.index("Raging Taurus")
    assert result["same_avatar_decks"] == 3
    assert result["decks_considered"] == 4


def test_cards_already_in_the_deck_are_left_out_and_overlap_counts():
    result = deck_suggestions.suggest("Sparkmage", ["Blaze", "Burning Hands"], decks=DECKS, win_rates={})
    names = [s["name"] for s in result["suggestions"]]
    assert "Blaze" not in names and "Burning Hands" not in names
    # The deck sharing both cards plays Arid Desert, so it beats Lightning Bolt
    assert names[0] == "Arid Desert"
    top = result["suggestions"][0]
    assert 0 < top["share"] <= 100
    assert top["decks"] == 3


def test_win_rates_are_added_when_saved():
    rates = {"blaze": {"win_rate": 54.2, "games": 900}}
    result = deck_suggestions.suggest("Sparkmage", [], decks=DECKS, win_rates=rates)
    blaze = result["suggestions"][0]
    assert blaze["win_rate"] == 54.2 and blaze["win_rate_games"] == 900
    assert "win_rate" not in result["suggestions"][1]


def test_win_rates_come_only_from_the_saved_snapshot(monkeypatch):
    body = {"cards": [
        {"cardName": "Blaze", "inDeck": {"winRate": 0.5421, "playerGames": 900}},
        {"cardName": "Rare Thing", "inDeck": {"winRate": 0.9, "playerGames": 3}},
    ]}
    monkeypatch.setattr(deck_suggestions.card_snapshots, "saved", lambda key: body if key == "recent" else None)
    rates = deck_suggestions._win_rates()
    assert rates == {"blaze": {"win_rate": 54.2, "games": 900}}  # small samples hidden


def test_limit_is_capped():
    many = [{"avatar": "A", "cards": {f"Card {i}" for i in range(100)}}]
    result = deck_suggestions.suggest(None, [], decks=many, win_rates={}, limit=999)
    assert len(result["suggestions"]) == deck_suggestions.MAX_LIMIT


@pytest.fixture
def pilot(monkeypatch):
    state = {"on": True}
    monkeypatch.setattr(deck_routes, "is_pilot_active", lambda name: state["on"])
    monkeypatch.setattr(deck_suggestions, "_top8_decks", lambda: DECKS)
    monkeypatch.setattr(deck_suggestions, "_win_rates", lambda: {})
    return state


def test_endpoint(client, pilot):
    res = client.post("/api/deck-builder/suggestions", json={"avatar": "Sparkmage", "cards": ["Blaze"]})
    assert res.status_code == 200
    body = res.get_json()
    assert body["suggestions"][0]["name"] in {"Arid Desert", "Lightning Bolt"}
    assert "image" in body["suggestions"][0]
    # No deck lists or players in the answer
    assert set(body) == {"decks_considered", "same_avatar_decks", "suggestions"}


def test_endpoint_off_while_pilot_is_off(client, pilot):
    pilot["on"] = False
    assert client.post("/api/deck-builder/suggestions", json={}).status_code == 404


def test_endpoint_ignores_bad_input(client, pilot):
    res = client.post("/api/deck-builder/suggestions", json={"avatar": 5, "cards": [1, None, "Blaze"], "limit": "x"})
    assert res.status_code == 200
