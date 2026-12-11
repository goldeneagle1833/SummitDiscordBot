"""Year in Review: the logged-in player's own yearly recap.

GET /api/me/year-review?year=2026 answers only for the signed-in player
(never another player's review, not even for admins or API keys). The
review is built from saved tables and kept in year_review.db, so most visits
read one saved row (see services/year_review.py).

Open in December and January only (services.year_review.review_year); admins
can open it any time to check it. GET /status and POST /dismiss drive the
"Your Year in Review is ready" notice on the player's own profile.
"""

import logging
from datetime import datetime, timezone

from flask import Blueprint, jsonify, request, session

from services import year_review, year_review_stats
from utils.auth import is_admin, require_auth
from utils.card_images import attach_images

logger = logging.getLogger(__name__)

year_review_bp = Blueprint("year_review", __name__)


def _now():
    return datetime.now(timezone.utc)


def _no_store(resp):
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


@year_review_bp.route("/me/year-review", methods=["GET"])
@require_auth
def get_my_year_review():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"error": "Log in to see your Year in Review"}), 401

    now = _now()
    live_year = year_review.review_year(now)
    admin = is_admin()
    if live_year is None and not admin:
        return jsonify({"error": "closed", "message": "Year in Review opens in December and stays up through January."}), 404

    if admin:
        # Admins can look at any year they have games in, any time
        years = year_review.available_years(user_id, now=now)
        if live_year is not None and live_year not in years:
            years = sorted({*years, live_year}, reverse=True)
    else:
        years = [live_year]
    raw = request.args.get("year")
    try:
        year = int(raw) if raw else (live_year or years[0])
    except ValueError:
        return jsonify({"error": "Unknown year"}), 400
    if year not in years:
        return jsonify({"error": "Unknown year"}), 400

    try:
        review = year_review.get_year_review(user_id, year, now=now)
    except Exception as e:
        logger.error("Year review failed for %s/%s: %s", user_id, year, e, exc_info=True)
        return jsonify({"error": "Could not build your Year in Review, please try again"}), 500

    if review.get("cards"):
        attach_images(review["cards"].get("top"))
        if review["cards"].get("pet"):
            attach_images([review["cards"]["pet"]])
    if not review["player"].get("name"):
        review["player"]["name"] = session.get("username")
    try:
        year_review_stats.log_event(user_id, year, "open")
    except Exception:
        pass
    return _no_store(jsonify({"years": years, "live_year": live_year, "review": review}))


@year_review_bp.route("/me/year-review/status", methods=["GET"])
@require_auth
def get_my_year_review_status():
    """Whether to show the profile notice: open now and not closed by this player."""
    user_id = session.get("user_id")
    live_year = year_review.review_year(_now())
    if not user_id or live_year is None:
        return _no_store(jsonify({"live": False, "year": None, "dismissed": False}))
    return _no_store(jsonify({
        "live": True,
        "year": live_year,
        "dismissed": year_review.is_dismissed(user_id, live_year),
    }))


@year_review_bp.route("/me/year-review/dismiss", methods=["POST"])
@require_auth
def dismiss_my_year_review_notice():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"error": "Log in first"}), 401
    live_year = year_review.review_year(_now())
    if live_year is not None:
        year_review.dismiss(user_id, live_year)
    return jsonify({"ok": True})


@year_review_bp.route("/me/year-review/track", methods=["POST"])
@require_auth
def track_my_year_review():
    """Count a share image tap or profile notice tap for Admin > Year in Review Stats.

    Body {"kind": "share" | "share_cancel" | "download" | "preview" | "notice_click", "year": 2026}.
    Counts only; the year must be one this player can open.
    """
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"error": "Log in first"}), 401
    body = request.get_json(silent=True) or {}
    kind = str(body.get("kind") or "")
    if kind not in year_review_stats.CLIENT_EVENTS:
        return jsonify({"error": "Unknown kind"}), 400
    live_year = year_review.review_year(_now())
    try:
        year = int(body.get("year") or live_year or 0)
    except (TypeError, ValueError):
        return jsonify({"error": "Unknown year"}), 400
    if year != live_year and not is_admin():
        return jsonify({"ok": False})
    year_review_stats.log_event(user_id, year, kind)
    return jsonify({"ok": True})
