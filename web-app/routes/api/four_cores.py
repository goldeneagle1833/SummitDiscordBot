"""Four Cores account link for the signed-in player (see services/four_cores.py).

GET    /api/four-cores/account              link status (enabled, linked, username)
DELETE /api/four-cores/account              unlink (revokes the token at Four Cores)
POST   /api/four-cores/account/dismiss-prompt  close the profile's link bar for good
GET    /api/four-cores/decks                the player's Four Cores decks (saved copy)
GET    /api/four-cores/decks/<id>           one deck in the Deck Visualizer's shape
PUT    /api/four-cores/decks/<id>/shown     owner: show / hide a deck on their profile
GET    /api/four-cores/profile/<player_id>  a profile's Decks tab (public: shown decks only)
GET    /api/four-cores/profile/<player_id>/decks/<deck_id>/info|recommendations  deck page (same privacy)

All need a signed-in player; an API key alone gets 401 because these are
about the person in the browser. Nobody can read another player's link.
"""

import logging
import re

from flask import Blueprint, jsonify, request, session

from services import four_cores
from utils.auth import require_auth

logger = logging.getLogger(__name__)

four_cores_bp = Blueprint("four_cores", __name__)

_DECK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


def _me() -> str | None:
    user_id = session.get("user_id")
    return str(user_id) if user_id else None


def _login_needed():
    return jsonify({"success": False, "error": "Log in to link Four Cores"}), 401


def _fail(e: four_cores.FourCoresError):
    return jsonify({"success": False, "error": str(e), "code": e.code}), e.status


@four_cores_bp.route("/account", methods=["GET"])
@require_auth
def get_account():
    me = _me()
    if not me:
        return _login_needed()
    return jsonify({"success": True, **four_cores.status(me)}), 200


@four_cores_bp.route("/account/dismiss-prompt", methods=["POST"])
@require_auth
def dismiss_prompt():
    """The profile's "Link your Four Cores account" bar was closed: don't show it again."""
    me = _me()
    if not me:
        return _login_needed()
    four_cores.dismiss_prompt(me)
    return jsonify({"success": True}), 200


@four_cores_bp.route("/account", methods=["DELETE"])
@require_auth
def unlink_account():
    me = _me()
    if not me:
        return _login_needed()
    if not four_cores.unlink(me):
        return jsonify({"success": False, "error": "No Four Cores account is linked"}), 404
    logger.info("Player %s unlinked Four Cores", me)
    return jsonify({"success": True}), 200


@four_cores_bp.route("/decks", methods=["GET"])
@require_auth
def list_decks():
    me = _me()
    if not me:
        return _login_needed()
    try:
        return jsonify({"success": True, "decks": four_cores.deck_summaries(me)}), 200
    except four_cores.FourCoresError as e:
        return _fail(e)


@four_cores_bp.route("/decks/<deck_id>", methods=["GET"])
@require_auth
def load_deck(deck_id):
    me = _me()
    if not me:
        return _login_needed()
    if not _DECK_ID_RE.match(deck_id):
        return jsonify({"success": False, "error": "Bad deck id"}), 400
    try:
        raw = four_cores.deck_raw(me, deck_id)
    except four_cores.FourCoresError as e:
        return _fail(e)
    if not raw:
        return jsonify({"success": False, "error": "Deck not found"}), 404
    from routes.api.deck_builder import _deck_result, _expire_caches
    _expire_caches()
    result = _deck_result(raw, raw.get("url") or "")
    return jsonify(result), 200


@four_cores_bp.route("/decks/<deck_id>/shown", methods=["PUT"])
@require_auth
def set_deck_shown(deck_id):
    me = _me()
    if not me:
        return _login_needed()
    if not _DECK_ID_RE.match(deck_id):
        return jsonify({"success": False, "error": "Bad deck id"}), 400
    body = request.get_json(silent=True) or {}
    try:
        return jsonify({"success": True, **four_cores.set_shown(me, deck_id, bool(body.get("shown")))}), 200
    except four_cores.FourCoresError as e:
        return _fail(e)


_PLAYER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


@four_cores_bp.route("/profile/<player_id>", methods=["GET"])
def profile_decks(player_id):
    """Public: visitors get only decks the owner chose to show (saved copy, no Four Cores call)."""
    if not _PLAYER_ID_RE.match(player_id):
        return jsonify({"success": False, "error": "Bad player id"}), 400
    try:
        result = four_cores.profile_decks(player_id, _me())
    except four_cores.FourCoresError as e:
        return _fail(e)
    from routes.api.deck_builder import _enrich_card, _expire_caches
    _expire_caches()
    for deck in result["decks"]:
        for section in ("spellbook", "atlas", "collection"):
            deck[section] = [_enrich_card(c) for c in deck[section]]
    return jsonify({"success": True, **result}), 200


def _profile_deck_or_404(player_id, deck_id):
    """One deck from a profile's Decks tab, with the same privacy as the tab."""
    if not _PLAYER_ID_RE.match(player_id) or not _DECK_ID_RE.match(deck_id):
        return None, (jsonify({"success": False, "error": "Bad id"}), 400)
    try:
        result = four_cores.profile_decks(player_id, _me())
    except four_cores.FourCoresError as e:
        return None, _fail(e)
    deck = next((d for d in result["decks"] if d["id"] == deck_id), None)
    if deck is None:
        return None, (jsonify({"success": False, "error": "Deck not found"}), 404)
    return deck, None


def _deck_page(player_id, deck_id, with_archetype):
    from routes.api.deck_recommendations import deck_page_for_cards

    deck, error = _profile_deck_or_404(player_id, deck_id)
    if error:
        return error
    try:
        page = deck_page_for_cards(
            deck["id"], deck["name"], deck["avatar"], "",
            deck["spellbook"], deck["atlas"], deck["collection"], with_archetype,
        )
    except Exception:
        logger.exception("four_cores: deck page failed for %s/%s", player_id, deck_id)
        return jsonify({"success": False, "error": "Could not load this deck"}), 500
    page["seed"].update({
        "fourcores_url": deck["url"],
        "player_id": player_id,
        "record": deck.get("record"),
        "elements": deck.get("elements") or [],
        "format": deck.get("format"),
    })
    return jsonify({"success": True, **page}), 200


@four_cores_bp.route("/profile/<player_id>/decks/<deck_id>/info", methods=["GET"])
def profile_deck_info(player_id, deck_id):
    """Public: one profile deck for its deck page (same privacy as the Decks tab)."""
    return _deck_page(player_id, deck_id, with_archetype=False)


@four_cores_bp.route("/profile/<player_id>/decks/<deck_id>/recommendations", methods=["GET"])
def profile_deck_recommendations(player_id, deck_id):
    """Public: community builds like this profile deck (card tiers, similar Top 8 decks)."""
    return _deck_page(player_id, deck_id, with_archetype=True)
