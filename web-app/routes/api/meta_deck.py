"""Casual queue meta deck check, called by the bot when a Casual pairing is made."""

from flask import Blueprint, jsonify, request

from services import meta_deck_check
from utils.auth import require_api_key

meta_deck_bp = Blueprint("meta_deck", __name__)

MAX_CARDS = 200


@meta_deck_bp.route("/internal/meta-deck-check", methods=["POST"])
@require_api_key
def check_meta_deck():
    """How alike a Spellbook is to the current meta decks (services/meta_deck_check.py).

    Body: {"cards": ["Card name", ...]}. Answers {"meta", "threshold", "match"}.
    """
    data = request.get_json(silent=True) or {}
    cards = data.get("cards")
    if not isinstance(cards, list) or not all(isinstance(c, str) for c in cards):
        return jsonify({"error": "cards must be a list of card names"}), 400
    if len(cards) > MAX_CARDS:
        return jsonify({"error": f"at most {MAX_CARDS} cards"}), 400
    return jsonify(meta_deck_check.check_deck(cards))
