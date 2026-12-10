"""Year in Review: the logged-in player's own yearly recap.

GET /api/me/year-review?year=2026 answers only for the signed-in player
(never another player's review, not even for admins or API keys). The
review is built from saved tables and kept in year_review.db, so most visits
read one saved row (see services/year_review.py).
"""

import logging
from datetime import datetime, timezone

from flask import Blueprint, jsonify, request, session

from services import year_review
from utils.auth import require_auth
from utils.card_images import attach_images

logger = logging.getLogger(__name__)

year_review_bp = Blueprint("year_review", __name__)


@year_review_bp.route("/me/year-review", methods=["GET"])
@require_auth
def get_my_year_review():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"error": "Log in to see your Year in Review"}), 401

    now = datetime.now(timezone.utc)
    years = year_review.available_years(user_id, now=now)
    raw = request.args.get("year")
    try:
        year = int(raw) if raw else now.year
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
    resp = jsonify({"years": years, "review": review})
    resp.headers["Cache-Control"] = "private, no-store"
    return resp
