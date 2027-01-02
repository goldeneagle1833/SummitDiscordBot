"""Partner (Play Sorcery Online) endpoints for a player's Skill matching setting.

The same setting players change on their Summit profile (Queue Settings >
Skill matching): on/off plus their own starting and max rating range. The
Summit bot reads it when pairing Ranked, Unranked and Casual games, so a
change made here applies to the player's next queue join.

GET  /api/partner/skill-match/<user_id>                -> current setting
POST /api/partner/skill-match                          -> change it
GET  /api/partner/skill-match/<user_id>/wait-estimate  -> rough wait for a range

Players are Discord user IDs sent as strings (Skill matching is a Discord
queue setting, like it is on the profile).
"""

import logging

from flask import Blueprint, jsonify, request

from repositories import skill_match_repo as r
from repositories.skill_match_repo import SkillMatchRepository, clean_range
from routes.api.partner_blocks import _discord_id_problem
from utils.api_auth import require_integration_api_key

logger = logging.getLogger(__name__)

partner_skill_match_bp = Blueprint("partner_skill_match", __name__)

SOURCE = "sorcery-online"
QUEUES = ("ranked", "unranked", "testing")


def _limits() -> dict:
    return {
        "min_start": r.MIN_START_GAP, "max_start": r.MAX_START_GAP,
        "largest_max": r.LARGEST_MAX_GAP, "step": r.RANGE_STEP,
        "default_start": r.DEFAULT_START_GAP, "default_max": r.DEFAULT_MAX_GAP,
    }


def _setting(user_id: str) -> dict:
    repo = SkillMatchRepository()
    start, top = repo.get_range(user_id)
    everyone = sorted(repo.everyone_queues())
    opted_out = repo.opted_out(user_id)
    # On if the player turned it on, or an admin turned it on for everyone and
    # the player hasn't turned it off themselves (same as the profile shows)
    return {
        "user_id": user_id,
        "skill_match": repo.wants_skill_match(user_id) or (bool(everyone) and not opted_out),
        "skill_match_everyone": everyone,
        "skill_match_opted_out": opted_out,
        "skill_start_gap": start,
        "skill_max_gap": top,
        "limits": _limits(),
    }


def _id_error(value):
    problem = _discord_id_problem("user_id", value)
    if problem:
        return jsonify({"success": False, "error": problem}), 400
    return None


@partner_skill_match_bp.route("/partner/skill-match/<user_id>", methods=["GET"])
@require_integration_api_key
def get_skill_match(user_id):
    """The player's Skill matching setting (off with the default range if never set)."""
    error = _id_error(user_id)
    if error:
        return error
    return jsonify({"success": True, **_setting(user_id.strip())})


@partner_skill_match_bp.route("/partner/skill-match", methods=["POST"])
@require_integration_api_key
def set_skill_match():
    """Change a player's Skill matching setting.

    Body: user_id (string), and any of skill_match (true/false) and
    skill_start_gap + skill_max_gap (whole numbers, sent together). Left-out
    settings stay as they are. The range is rounded to 10s and kept inside
    the limits (start 50-400, max start-800); the saved values come back.
    """
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"success": False, "error": "Request body must be JSON"}), 400
    error = _id_error(data.get("user_id"))
    if error:
        return error
    user_id = str(data["user_id"]).strip()
    has_toggle = "skill_match" in data
    has_range = "skill_start_gap" in data or "skill_max_gap" in data
    if not has_toggle and not has_range:
        return jsonify({"success": False,
                        "error": "Send skill_match and/or skill_start_gap + skill_max_gap"}), 400
    if has_toggle and not isinstance(data["skill_match"], bool):
        return jsonify({"success": False, "error": "skill_match must be true or false"}), 400
    if has_range:
        gaps = (data.get("skill_start_gap"), data.get("skill_max_gap"))
        if not all(isinstance(g, int) and not isinstance(g, bool) for g in gaps):
            return jsonify({"success": False,
                            "error": "skill_start_gap and skill_max_gap must both be whole numbers"}), 400
    repo = SkillMatchRepository()
    if has_range:
        repo.set_range(user_id, data["skill_start_gap"], data["skill_max_gap"])
    if has_toggle:
        repo.set_skill_match(user_id, data["skill_match"], source=SOURCE)
    logger.info("Partner skill match change for %s: %s", user_id,
                {k: data[k] for k in ("skill_match", "skill_start_gap", "skill_max_gap") if k in data})
    return jsonify({"success": True, **_setting(user_id)})


@partner_skill_match_bp.route("/partner/skill-match/<user_id>/wait-estimate", methods=["GET"])
@require_integration_api_key
def skill_match_wait_estimate(user_id):
    """Rough queue wait for a range at the player's lifetime rating, vs Skill matching off.

    ``start`` / ``max`` (default: the player's saved range), ``queue``
    (ranked / unranked / testing, default ranked). Read from a table the
    site rebuilds every few days, so it is a quick lookup.
    """
    error = _id_error(user_id)
    if error:
        return error
    from services.skill_match_estimate import estimate_wait

    user_id = user_id.strip()
    saved = SkillMatchRepository().get_range(user_id)
    start = request.args.get("start", saved[0], type=int)
    top = request.args.get("max", saved[1], type=int)
    start, top = clean_range(start, top)
    queue = (request.args.get("queue") or "ranked").strip().lower()
    if queue not in QUEUES:
        return jsonify({"success": False, "error": "queue must be ranked, unranked or testing"}), 400
    out = estimate_wait(user_id, start, top, queue)
    out.pop("avatar", None)
    return jsonify({"success": True, **out})
