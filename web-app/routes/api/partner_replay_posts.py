"""Partner (Play Sorcery Online) endpoint for sharing a match replay on Discord.

Same as a player pressing **Post Replay** on their Discord match message:
the bot opens a post in the Summit replay forum channel with who played,
which Avatars, the match type, season, the result (spoiler-tagged) and the
replay link, and tags it (queue type + Avatars). One post per match: asking
again returns the existing post. Either player may ask; no deck lists or
deck links are ever posted.

The bot does the posting (it holds the Discord connection), so this endpoint
relays to the bot's loopback API and returns its answer, usually within a
couple of seconds. Same API key as /api/report-external-match.
"""

import logging
import sqlite3

from flask import Blueprint, jsonify, request

from utils.api_auth import require_integration_api_key

logger = logging.getLogger(__name__)

partner_replay_posts_bp = Blueprint("partner_replay_posts", __name__)

MAX_ID_LENGTH = 64
MAX_COMMENT_LENGTH = 500

# Bot status -> HTTP status
STATUS_CODES = {
    "posted": 201,
    "already_posted": 200,
    "not_found": 404,
    "not_a_player": 403,
    "no_replay": 409,
    "bad_request": 400,
    "forum_unavailable": 503,
    "failed": 502,
}


def _int_or_none(value):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError
    return int(value)


@partner_replay_posts_bp.route("/partner/replay-post", methods=["POST"])
@require_integration_api_key
def partner_replay_post():
    """Post a match's replay in the Summit replay forum.

    Body: ``player_id`` (Discord user ID of the player asking; must be one of
    the two players) and ``match_id`` (Summit's match ID) or ``pairing_id``
    (the Summit pairing the table was opened for). Optional ``comment``:
    the player's "why was this game cool" text (up to 500 characters),
    shown in the post.
    """
    from routes.api.matchmaking import relay_to_bot

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"success": False, "error": "Request body must be JSON"}), 400
    player_id = str(
        data.get("player_id") or data.get("playerId") or data.get("discord_user_id")
        or data.get("discordUserId") or ""
    ).strip()
    if not player_id or len(player_id) > MAX_ID_LENGTH:
        return jsonify({"success": False, "error": "player_id is required"}), 400
    try:
        match_id = _int_or_none(data.get("match_id", data.get("matchId")))
        pairing_id = _int_or_none(data.get("pairing_id", data.get("pairingId")))
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "match_id and pairing_id must be whole numbers"}), 400
    if match_id is None and pairing_id is None:
        return jsonify({"success": False, "error": "Send match_id or pairing_id"}), 400

    comment = data.get("comment")
    if comment is not None and not isinstance(comment, str):
        return jsonify({"success": False, "error": "comment must be text"}), 400
    comment = (comment or "").strip()[:MAX_COMMENT_LENGTH] or None

    body, status = relay_to_bot(
        "POST", "/replay-forum-post",
        {"match_id": match_id, "pairing_id": pairing_id, "requester_id": player_id,
         "source": "sorcery-online", "comment": comment},
        unavailable_body={"status": "unavailable"},
        timeout=20,
    )
    result = body.get("status") if isinstance(body, dict) else None
    if status >= 500 or result in (None, "unavailable"):
        return jsonify({"success": False, "status": "unavailable",
                        "error": "The Summit bot is unavailable right now. Try again in a few minutes."}), 503
    code = STATUS_CODES.get(result, 502)
    out = {
        "success": code < 400,
        "status": result,
        "match_id": body.get("match_id"),
        "thread_url": body.get("thread_url"),
    }
    if body.get("tags"):
        out["tags"] = body["tags"]
    if code >= 400:
        out["error"] = body.get("message") or "Could not post the replay"
    if result == "posted":
        logger.info("PSO posted the replay of match #%s for %s", body.get("match_id"), player_id)
    return jsonify(out), code


@partner_replay_posts_bp.route("/partner/replay-post/<int:match_id>", methods=["GET"])
@require_integration_api_key
def partner_replay_post_status(match_id):
    """Whether a match already has a replay post, and its link (reads our database only)."""
    import webapp_config

    conn = sqlite3.connect(str(webapp_config.MATCH_RECORDS_DB_PATH))
    try:
        row = conn.execute(
            "SELECT thread_url, created_at FROM replay_forum_posts WHERE match_id = ?", (match_id,)
        ).fetchone()
    except sqlite3.OperationalError:
        row = None  # the bot hasn't created the table yet: nothing posted
    finally:
        conn.close()
    if not row:
        return jsonify({"success": True, "match_id": match_id, "posted": False, "thread_url": None}), 200
    return jsonify({"success": True, "match_id": match_id, "posted": True,
                    "thread_url": row[0], "posted_at": row[1]}), 200
