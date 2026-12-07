"""Pilots (feature flags): the public on/off list the React app reads, and the
Admin > Pilots page that turns them on or off."""

import logging

from flask import Blueprint, jsonify, request, session

from repositories.audit import AuditRepository
from services import pilots as pilots_service
from utils.auth import require_admin

pilots_bp = Blueprint("pilots", __name__)
logger = logging.getLogger(__name__)


@pilots_bp.route("/pilots", methods=["GET"])
def public_pilots():
    """On/off for the front-end pilots (no login needed)."""
    return jsonify({"pilots": pilots_service.public_pilots()})


@pilots_bp.route("/admin/pilots", methods=["GET"])
@require_admin
def list_pilots():
    """Every known or saved pilot with its label, description and state."""
    return jsonify({"pilots": pilots_service.admin_list()})


@pilots_bp.route("/admin/pilots", methods=["POST"])
@require_admin
def set_pilot():
    """Turn a pilot on or off: {name, enabled}. A new name creates it."""
    data = request.get_json(silent=True) or {}
    name = str(data.get("name") or "").strip()
    enabled = data.get("enabled")
    if not pilots_service.NAME_RE.match(name):
        return jsonify({"error": "Pilot name must be letters, numbers or _ (2-64 characters)"}), 400
    if not isinstance(enabled, bool):
        return jsonify({"error": "enabled must be true or false"}), 400
    pilots_service.set_pilot(name, enabled)
    try:
        AuditRepository().log_action(
            session.get("user_id", 0), session.get("username", "API/localhost"),
            "web_pilot_on" if enabled else "web_pilot_off",
            target_id=name, target_name=name, new_state={"enabled": enabled},
        )
    except Exception:
        logger.warning("pilot audit log failed", exc_info=True)
    return jsonify({"success": True, "pilots": pilots_service.admin_list()})
