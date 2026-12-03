"""New feature announcements: the bar under the menu, the /new-features page
and the admin editor."""

import logging

from flask import Blueprint, jsonify, request, session

from repositories.audit import AuditRepository
from repositories.site_features import (
    BODY_MAX, TITLE_MAX, SiteFeaturesRepository, clean_link,
)
from utils.auth import require_admin

site_features_bp = Blueprint("site_features", __name__)
logger = logging.getLogger(__name__)


@site_features_bp.route("/features/bar", methods=["GET"])
def features_bar():
    """Recent feature announcements (newest first) and, when logged in, the
    newest one this person has dismissed. Logged-out visitors keep "seen" in
    their browser."""
    repo = SiteFeaturesRepository()
    features = repo.bar_features()
    seen_id = None
    user_id = session.get("user_id")
    if user_id is not None and features:
        try:
            seen_id = repo.get_seen(str(user_id))
        except Exception:
            logger.warning("feature seen lookup failed", exc_info=True)
    return jsonify({"features": features, "seen_id": seen_id})


@site_features_bp.route("/features", methods=["GET"])
def list_features():
    """Every visible feature announcement, newest first (the /new-features page)."""
    return jsonify({"features": SiteFeaturesRepository().list_features()})


@site_features_bp.route("/features/seen", methods=["POST"])
def mark_features_seen():
    """The logged-in person dismissed the bar: everything up to this id is seen."""
    user_id = session.get("user_id")
    if user_id is None:
        return jsonify({"error": "Authentication required"}), 401
    data = request.get_json(silent=True) or {}
    try:
        feature_id = int(data.get("id"))
    except (TypeError, ValueError):
        return jsonify({"error": "id must be a number"}), 400
    if feature_id < 1:
        return jsonify({"error": "id must be a number"}), 400
    seen_id = SiteFeaturesRepository().mark_seen(str(user_id), feature_id)
    return jsonify({"success": True, "seen_id": seen_id})


# -- Admin ------------------------------------------------------------------

def _fields(data: dict, partial: bool):
    """Validated title/body/link/hidden from a request body, or an error string."""
    out = {}
    if "title" in data or not partial:
        title = (data.get("title") or "").strip()
        if not title:
            return None, "Title is required"
        if len(title) > TITLE_MAX:
            return None, f"Title must be {TITLE_MAX} characters or less"
        out["title"] = title
    if "body" in data or not partial:
        body = (data.get("body") or "").strip()
        if len(body) > BODY_MAX:
            return None, f"Description must be {BODY_MAX} characters or less"
        out["body"] = body
    if "link" in data or not partial:
        raw = (data.get("link") or "").strip()
        link = clean_link(raw)
        if raw and not link:
            return None, "Link must be a site path like /meta-report or an https:// address"
        out["link"] = link
    if "hidden" in data:
        out["hidden"] = bool(data.get("hidden"))
    return out, None


def _audit(action: str, feature: dict, details: str):
    try:
        AuditRepository().log_action(
            session.get("user_id", 0), session.get("username", "API/localhost"), action,
            target_id=str(feature["id"]), target_name=feature["title"],
            new_state=feature, details=details,
        )
    except Exception:
        logger.warning("feature audit log failed", exc_info=True)


@site_features_bp.route("/admin/features", methods=["GET"])
@require_admin
def admin_list_features():
    return jsonify({"features": SiteFeaturesRepository().list_features(include_hidden=True, limit=500)})


@site_features_bp.route("/admin/features", methods=["POST"])
@require_admin
def admin_create_feature():
    fields, error = _fields(request.get_json(silent=True) or {}, partial=False)
    if error:
        return jsonify({"error": error}), 400
    feature = SiteFeaturesRepository().create(
        fields["title"], fields["body"], fields["link"], str(session.get("user_id") or ""),
    )
    _audit("web_feature_posted", feature, f"Posted new feature: {feature['title']}")
    return jsonify({"success": True, "feature": feature}), 201


@site_features_bp.route("/admin/features/<int:feature_id>", methods=["PUT"])
@require_admin
def admin_update_feature(feature_id):
    repo = SiteFeaturesRepository()
    if not repo.get(feature_id):
        return jsonify({"error": "Not found"}), 404
    fields, error = _fields(request.get_json(silent=True) or {}, partial=True)
    if error:
        return jsonify({"error": error}), 400
    feature = repo.update(feature_id, **fields)
    _audit("web_feature_edited", feature, f"Edited new feature: {feature['title']}")
    return jsonify({"success": True, "feature": feature})


@site_features_bp.route("/admin/features/<int:feature_id>", methods=["DELETE"])
@require_admin
def admin_delete_feature(feature_id):
    repo = SiteFeaturesRepository()
    feature = repo.get(feature_id)
    if not feature:
        return jsonify({"error": "Not found"}), 404
    repo.delete(feature_id)
    _audit("web_feature_deleted", feature, f"Deleted new feature: {feature['title']}")
    return jsonify({"success": True})
