"""Partner (Play Sorcery Online) endpoints for streaming PSO games in Summit voice.

The Summit bot's Discord Activity shows a Play Sorcery Online game to everyone
in a voice channel. The Activity page is served by PSO, so PSO calls these:

- ``/partner/discord-activity/token``: sign the viewer in. The Activity gets a
  one-time code from Discord for the Summit application; only Summit holds
  that application's secret, so the exchange happens here.
- ``/partner/discord-activity/stream``: the "Stream to Summit" button in a PSO
  game. The bot picks the voice channel and posts a join link in the channel
  of the Avatar being played.

Same auth and conventions as partner_blocks.py. See pso-game-streaming-api.md.
"""

import logging

import requests
from flask import Blueprint, jsonify, request

import webapp_config
from routes.api.matchmaking import relay_to_bot
from utils.api_auth import require_integration_api_key

logger = logging.getLogger(__name__)

partner_discord_activity_bp = Blueprint("partner_discord_activity", __name__)

DISCORD_API = "https://discord.com/api"
DISCORD_TIMEOUT_S = 8
MAX_CODE_LENGTH = 200
MAX_NAME_LENGTH = 100
STREAM_UNAVAILABLE = {"success": False, "error": "The Summit bot is unavailable. Try again in a moment."}


def _text(value, limit=MAX_NAME_LENGTH) -> str:
    return str(value or "").strip()[:limit]


def _discord_error(response) -> str:
    """Discord's OAuth2 error name (invalid_grant, invalid_client, ...), never a secret."""
    try:
        body = response.json()
    except ValueError:
        body = None
    error = body.get("error") if isinstance(body, dict) else None
    return _text(error, 60) or "unknown"


@partner_discord_activity_bp.route("/partner/discord-activity/token", methods=["POST"])
@require_integration_api_key
def exchange_activity_code():
    """Exchange an Activity's authorization code for an access token and the user.

    Body: code. Returns access_token (the Activity passes it to Discord's
    ``authenticate``) and user {id, username, global_name, avatar}.
    """
    data = request.get_json(silent=True)
    code = _text(data.get("code") if isinstance(data, dict) else "", MAX_CODE_LENGTH + 1)
    if not code or len(code) > MAX_CODE_LENGTH:
        return jsonify({"success": False, "error": "code is required"}), 400
    client_id = webapp_config.DISCORD_ACTIVITY_CLIENT_ID
    client_secret = webapp_config.DISCORD_ACTIVITY_CLIENT_SECRET
    if not client_id or not client_secret:
        return jsonify({"success": False, "error": "The Discord Activity is not configured"}), 503

    try:
        # Activities exchange the code without a redirect_uri.
        token_response = requests.post(
            f"{DISCORD_API}/oauth2/token",
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "grant_type": "authorization_code",
                "code": code,
            },
            timeout=DISCORD_TIMEOUT_S,
        )
        if token_response.status_code in (400, 401):
            reason = _discord_error(token_response)
            logger.warning(
                "Discord Activity code exchange refused (HTTP %s, %s) for client %s",
                token_response.status_code, reason, client_id,
            )
            if reason == "invalid_client" or token_response.status_code == 401:
                # Summit's client id/secret is wrong, not the player's code.
                return jsonify({
                    "success": False,
                    "error": "Summit's Discord Activity settings are wrong (Discord: invalid_client)",
                    "discord_error": "invalid_client",
                }), 503
            return jsonify({
                "success": False,
                "error": f"Discord did not accept that code ({reason})",
                "discord_error": reason,
            }), 400
        token_response.raise_for_status()
        access_token = token_response.json().get("access_token")
        if not access_token:
            return jsonify({"success": False, "error": "Discord did not accept that code"}), 400
        user_response = requests.get(
            f"{DISCORD_API}/users/@me",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=DISCORD_TIMEOUT_S,
        )
        user_response.raise_for_status()
        user = user_response.json()
    except (requests.RequestException, ValueError) as exc:
        logger.error("Discord Activity sign-in failed: %s", exc)
        return jsonify({"success": False, "error": "Discord sign-in is unavailable"}), 502

    return jsonify({
        "success": True,
        "access_token": access_token,
        "user": {
            "id": str(user.get("id") or ""),
            "username": user.get("username"),
            "global_name": user.get("global_name"),
            "avatar": user.get("avatar"),
        },
    })


@partner_discord_activity_bp.route("/partner/discord-activity/stream", methods=["POST"])
@require_integration_api_key
def start_stream():
    """Start a stream from a PSO game.

    Body: discord_id (string), optional display_name, table_code, avatar_name,
    opponent_name. Returns invite_url, channel_id, channel_name, announced.
    403: not a member of the Summit Discord. 409: no voice channel available.
    """
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"success": False, "error": "Request body must be JSON"}), 400
    discord_id = data.get("discord_id")
    if not isinstance(discord_id, str) or not (discord_id.isdigit() and 15 <= len(discord_id) <= 20):
        return jsonify({
            "success": False,
            "error": "discord_id must be a Discord user ID sent as a string (15-20 digits)",
        }), 400

    body, status = relay_to_bot(
        "POST",
        "/pso-stream",
        {
            "discord_id": discord_id,
            "display_name": _text(data.get("display_name")),
            "table_code": _text(data.get("table_code"), 40),
            "avatar_name": _text(data.get("avatar_name")),
            "opponent_name": _text(data.get("opponent_name")),
        },
        unavailable_body=STREAM_UNAVAILABLE,
    )
    if status >= 400:
        error = body.get("error") if isinstance(body, dict) else None
        return jsonify({"success": False, "error": error or "Could not start the stream"}), status
    return jsonify({"success": True, **body}), 200
