"""Join the Summit LFG queues from the website (Deck Rec "Try this Deck").

The bot keeps the queues in memory, so these routes relay to the same
loopback bot API that Play Sorcery Online uses (routes/api/matchmaking.py),
but for the logged-in player only: the player id always comes from the
session, never from the request. Discord accounts only.

  GET    /api/queue/status   — the player's queues (joined, waiting counts, voice choices) and any match
  POST   /api/queue/join     — join one queue with a Deck Rec deck
  DELETE /api/queue          — leave every queue (same as Leave in Discord)

A match made from here works like one made from Play Sorcery Online: the
bot opens the table and the status answer carries the player's game link
(Discord members also get the usual Summit Bot match DM).
"""

import logging
import re

from flask import Blueprint, jsonify, request, session

from routes.api.matchmaking import relay_to_bot
from utils.auth import require_auth
from utils.player_ids import is_summit_player_number

website_queue_bp = Blueprint("website_queue", __name__)
logger = logging.getLogger(__name__)

_DECK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
# Queues whose deck does not come from the page: Limited plays the drafted
# deck of the player's run, precon decks are handed out at pairing time.
DECKLESS_QUEUES = {"limited", "precon"}


DISCORD_ONLY_MESSAGE = "Log in with Discord to join a queue."


def _queue_player_id():
    """The Discord id the bot queues this login under, or None.

    Website queue joins are for Discord accounts only (Bruce, 2026-12-25):
    a Discord login, or an email-code login to a Discord account. Google and
    email-only accounts (Summit player numbers) are refused.
    """
    user_id = str(session.get("user_id") or "").strip()
    provider = session.get("auth_provider")
    if provider not in (None, "discord"):
        return None
    if not user_id.isdigit() or is_summit_player_number(user_id):
        return None
    return user_id


def _with_site_fields(body):
    """Mark queues that can't use a deck from the page."""
    for queue in body.get("queues") or []:
        queue["uses_page_deck"] = queue.get("type") not in DECKLESS_QUEUES
    return body


@website_queue_bp.route("/status", methods=["GET"])
@require_auth
def queue_status():
    player_id = _queue_player_id()
    if not player_id:
        return jsonify({"error": DISCORD_ONLY_MESSAGE}), 403
    body, status = relay_to_bot("GET", f"/users/{player_id}/status")
    return jsonify(_with_site_fields(body)), status


@website_queue_bp.route("/join", methods=["POST"])
@require_auth
def join_queue():
    player_id = _queue_player_id()
    if not player_id:
        return jsonify({"error": DISCORD_ONLY_MESSAGE}), 403
    data = request.get_json(silent=True) or {}
    queue_type = str(data.get("queue_type") or "").strip()
    if not queue_type:
        return jsonify({"error": "Pick a queue"}), 400
    if queue_type in DECKLESS_QUEUES:
        return jsonify({"error": "That queue doesn't use this deck. Join it from Discord."}), 400
    deck_id = str(data.get("deck_id") or "").strip()
    if not _DECK_ID_RE.match(deck_id):
        return jsonify({"error": "Invalid deck id"}), 400

    # Same deck link "Try this Deck" loads into Play Sorcery Online
    from routes.api.deck_recommendations import _resolve_deck_url

    try:
        deck_url, _deck_name = _resolve_deck_url(deck_id)
    except Exception:
        logger.exception("Could not resolve deck %s for a website queue join", deck_id)
        return jsonify({"error": "Failed to load that deck"}), 500
    if not deck_url:
        return jsonify({"error": "This deck can't be used in a queue"}), 404

    try:
        duration = int(data.get("duration_minutes") or 30)
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid queue duration"}), 400
    payload = {
        "queue_type": queue_type,
        "deck_url": deck_url,
        "duration_minutes": duration,
        "display_name": session.get("username") or "",
    }
    if data.get("voice"):
        payload["voice"] = str(data["voice"])
    if data.get("voice_flexible"):
        payload["voice_flexible"] = True

    body, status = relay_to_bot("POST", f"/users/{player_id}/queues", payload)
    if status < 400:
        logger.info(
            "Website queue join: player=%s queue=%s deck=%s voice=%s",
            player_id, queue_type, deck_id, payload.get("voice"),
        )
    return jsonify(_with_site_fields(body)), status


@website_queue_bp.route("", methods=["DELETE"])
@require_auth
def leave_queues():
    player_id = _queue_player_id()
    if not player_id:
        return jsonify({"error": DISCORD_ONLY_MESSAGE}), 403
    body, status = relay_to_bot("DELETE", f"/users/{player_id}/queues")
    return jsonify(_with_site_fields(body)), status
