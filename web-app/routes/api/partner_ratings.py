"""Partner lookup of players' Summit ratings (Play Sorcery Online, Four Cores).

GET /api/partner/player-rating?user_id=<id>[,<id>...]

Same numbers the player's Summit profile shows: their season rating (best
avatar in Avatar-mode seasons, plus each avatar) and lifetime rating.
"""

import logging

from flask import Blueprint, jsonify, request

from services.four_cores_players import lookup_partner_player
from services.partner_ratings import player_ratings
from utils.api_auth import current_partner, require_reporting_api_key

logger = logging.getLogger(__name__)

partner_ratings_bp = Blueprint("partner_ratings", __name__)

MAX_IDS = 200
MAX_ID_LENGTH = 200


@partner_ratings_bp.route("/partner/player-rating", methods=["GET"])
@require_reporting_api_key
def get_player_rating():
    raw = request.args.get("user_id") or request.args.get("user_ids") or ""
    ids = [i.strip() for i in raw.split(",") if i.strip()]
    if not ids:
        return jsonify({"success": False, "error": "user_id is required"}), 400
    if len(ids) > MAX_IDS:
        return jsonify({"success": False, "error": f"At most {MAX_IDS} user ids per call"}), 400
    if any(len(i) > MAX_ID_LENGTH for i in ids):
        return jsonify({"success": False, "error": "user_id is too long"}), 400
    # "fourcores:<id>" names a player by their linked Four Cores account;
    # summit_account says whether Summit knows the player at all.
    resolved = [lookup_partner_player(i) for i in ids]
    try:
        players = player_ratings([r or i for i, r in zip(ids, resolved)])
        for player, asked, summit_id in zip(players, ids, resolved):
            player["user_id"] = asked
            player["summit_user_id"] = summit_id
            player["summit_account"] = summit_id is not None
            if summit_id is None:
                player["found"] = False
    except Exception as e:
        logger.error("Partner player rating lookup failed (%s): %s", current_partner(), e, exc_info=True)
        return jsonify({"success": False, "error": "Could not read ratings"}), 500
    return jsonify({"success": True, "players": players})
