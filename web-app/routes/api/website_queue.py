"""Join the Summit LFG queues from the website (Deck Rec "Try this Deck").

The bot keeps the queues in memory, so these routes relay to the same
loopback bot API that Play Sorcery Online uses (routes/api/matchmaking.py),
but for the logged-in player only: the player id always comes from the
session, never from the request. Discord accounts only.

  GET    /api/queue/status   — the player's queues (joined, waiting counts, voice choices) and any match
  POST   /api/queue/join     — join one queue with the page's deck: a Deck Rec /
                               Top 8 deck (deck_id), a Summit deck builder deck
                               (summit_deck_id) or a Play Sorcery Online deck (pso_deck_id)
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


# The deck links the bot reads (utils/deck_checker.py)
SUMMIT_DECK_URL = "https://sorcererssummit.com/decks/{}"
PSO_DECK_URL = "https://playsorceryonline.com/?deck={}"
_LINK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")


def _page_deck_url(data):
    """(deck_url, log label, error) for the deck the page sent.

    One of: deck_id (Deck Rec / Top 8 / Curiosa deck), summit_deck_id (a saved
    deck builder deck, by its random link id) or pso_deck_id (a Play Sorcery
    Online deck, e.g. a match snapshot). The link is built here, so the bot
    only ever gets one of its own known deck sites.
    """
    summit_id = str(data.get("summit_deck_id") or "").strip()
    pso_id = str(data.get("pso_deck_id") or "").strip()
    deck_id = str(data.get("deck_id") or "").strip()

    if summit_id:
        # Link ids only, never the row number (same rule as the bot's deck reader)
        if not _LINK_ID_RE.match(summit_id) or summit_id.isdigit():
            return None, None, ("Invalid deck id", 400)
        from routes.api.deck_builder import _repo
        try:
            found = _repo.get_any_deck(summit_id)
        except Exception:
            logger.exception("Could not load builder deck %s for a website queue join", summit_id)
            return None, None, ("Failed to load that deck", 500)
        if not found:
            return None, None, ("Save the deck first, then join a queue with it.", 404)
        return SUMMIT_DECK_URL.format(summit_id), f"summit:{summit_id}", None

    if pso_id:
        if not _LINK_ID_RE.match(pso_id):
            return None, None, ("Invalid deck id", 400)
        return PSO_DECK_URL.format(pso_id), f"pso:{pso_id}", None

    if not _DECK_ID_RE.match(deck_id):
        return None, None, ("Invalid deck id", 400)
    # Same deck link "Try this Deck" loads into Play Sorcery Online
    from routes.api.deck_recommendations import _resolve_deck_url

    try:
        deck_url, _deck_name = _resolve_deck_url(deck_id)
    except Exception:
        logger.exception("Could not resolve deck %s for a website queue join", deck_id)
        return None, None, ("Failed to load that deck", 500)
    if not deck_url:
        return None, None, ("This deck can't be used in a queue", 404)
    return deck_url, deck_id, None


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
    deck_url, deck_ref, error = _page_deck_url(data)
    if error:
        message, code = error
        return jsonify({"error": message}), code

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
            player_id, queue_type, deck_ref, payload.get("voice"),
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
