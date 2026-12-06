"""Four Cores account link for the signed-in player (see services/four_cores.py).

GET    /api/four-cores/account              link status (enabled, linked, username)
DELETE /api/four-cores/account              unlink (revokes the token at Four Cores)
GET    /api/four-cores/decks                the player's Four Cores decks (saved copy)
GET    /api/four-cores/decks/<id>           one deck in the Deck Visualizer's shape

All need a signed-in player; an API key alone gets 401 because these are
about the person in the browser. Nobody can read another player's link.
"""

import logging
import re

from flask import Blueprint, jsonify, session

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
