"""Fill in a saved deck's cards from card_catalog for the shared deck display.

Saved decks (match snapshots, featured decks, bracket decks, deck stats) keep
only what the deck site sent. The deck list shows threshold icons and cost per
card, and Deck Stats needs rarity/elements, so those come from card_catalog.
Values already on a card are kept.
"""


def add_card_thresholds(deck: dict | None) -> None:
    if not isinstance(deck, dict):
        return
    from routes.api.deck_recommendations import _get_card_metadata

    meta = _get_card_metadata()
    for section in ("spellbook", "atlas", "sideboard"):
        for card in deck.get(section) or []:
            if not isinstance(card, dict) or not card.get("name"):
                continue
            info = meta.get(card["name"].strip().lower())
            if not info:
                continue
            card["thresholds"] = info.get("thresholds") or {}
            if card.get("cost") is None and info.get("cost") is not None:
                card["cost"] = info["cost"]
            for key in ("rarity", "elements", "attack", "defence"):
                if card.get(key) is None and info.get(key) is not None:
                    card[key] = info[key]
