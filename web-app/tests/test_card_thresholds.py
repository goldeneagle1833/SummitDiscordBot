"""Deck snapshot cards get threshold icons/cost from card_catalog for the new deck page."""

import routes.api.deck_recommendations as deck_recs
from utils.card_thresholds import add_card_thresholds


def test_snapshot_cards_get_thresholds_and_missing_cost(monkeypatch):
    meta = {
        "vile imp": {"cost": 2, "rarity": "Ordinary", "elements": "Fire", "attack": 1, "defence": 1,
                     "thresholds": {"air": 0, "earth": 0, "fire": 1, "water": 0}},
        "oasis": {"cost": None, "rarity": "Exceptional", "elements": "Water",
                  "thresholds": {"air": 0, "earth": 0, "fire": 0, "water": 1}},
    }
    monkeypatch.setattr(deck_recs, "_get_card_metadata", lambda: meta)
    deck = {
        "avatar": [{"name": "Imposter"}],
        "spellbook": [{"name": "Vile Imp", "quantity": 3, "cost": 5}, {"name": "Unknown Card", "quantity": 1}],
        "atlas": [{"name": "Oasis", "quantity": 2}],
        "sideboard": None,
    }
    add_card_thresholds(deck)
    add_card_thresholds(None)  # hidden bracket decks come back as None
    imp, unknown = deck["spellbook"]
    assert imp["thresholds"]["fire"] == 1
    assert imp["cost"] == 5  # what the snapshot saved wins
    assert imp["rarity"] == "Ordinary"
    assert "thresholds" not in unknown
    assert deck["atlas"][0]["thresholds"]["water"] == 1
    assert "cost" not in deck["atlas"][0]
