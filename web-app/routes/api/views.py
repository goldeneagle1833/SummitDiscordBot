"""Count a page view for Top 8 events, cards, Avatars and Meta Reports.

POST /api/views/<kind> {"id": ...} counts the visit (once per visitor per
day, bots skipped) and returns {"views": all-time views} so the page can
show its count.
"""

from flask import Blueprint, jsonify, request

from repositories.item_views import ItemViewsRepository
from services.view_targets import GENERIC_KINDS, resolve
from utils.view_counting import current_visitor_key

views_bp = Blueprint("views", __name__)


@views_bp.route("/views/<kind>", methods=["POST"])
def record_view(kind):
    if kind not in GENERIC_KINDS:
        return jsonify({"error": "Unknown page type"}), 404
    data = request.get_json(silent=True) or {}
    item_id = resolve(kind, data.get("id"))
    if not item_id:
        return jsonify({"views": 0})
    repo = ItemViewsRepository()
    key = current_visitor_key()
    if key:
        repo.record(kind, item_id, key)
    return jsonify({"views": repo.total(kind, item_id)})
