"""Analytics API routes for banner click tracking, site stats, and promo banners."""

import json
import os
import re
import uuid
from datetime import datetime

from flask import Blueprint, jsonify, request, session
from werkzeug.utils import secure_filename

from repositories.analytics import AnalyticsRepository
from repositories.audit import AuditRepository
from utils.auth import require_admin
from webapp_config import BANNER_UPLOADS_DIR

ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
MAX_IMAGE_SIZE = 5 * 1024 * 1024  # 5MB

import logging

logger = logging.getLogger(__name__)

analytics_bp = Blueprint("analytics", __name__)


@analytics_bp.route("/analytics/page-view", methods=["POST"])
def page_view():
    """Record a page view from the React SPA (public endpoint)."""
    data = request.get_json(silent=True) or {}
    path = data.get("path", "/")
    repo = AnalyticsRepository()
    repo.log_page_view(
        path,
        request.headers.get("User-Agent"),
        data.get("referrer"),
    )
    # Record session-level page view for journey tracking
    sid = data.get("sid", "")
    if sid and len(sid) <= 64:
        repo.record_session_page_view(
            session_id=sid,
            path=path,
            user_id=data.get("user_id"),
            username=data.get("username"),
        )
    return "", 204


@analytics_bp.route("/analytics/page-visit", methods=["POST"])
def page_visit():
    """Time on page, scroll depth, next page and clicks for one page visit (public endpoint).

    Sent by the React app as the visit goes on (same visit_id each time).
    Bots, admin/checkout/account pages and anything typed into a field are never saved.
    """
    from services import page_activity
    from utils.view_counting import is_bot_request

    if not is_bot_request():
        try:
            page_activity.record(request.get_json(silent=True, force=True) or {})
        except Exception as e:  # never break the page over analytics
            logger.debug("page-visit not saved: %s", e)
    return "", 204


@analytics_bp.route("/admin/page-activity", methods=["GET"])
@require_admin
def page_activity_pages():
    """Pages by visits with average time, exits, scroll and clicks (admin only).

    ?days=1|7|30|90|0 (0 = all kept), ?device=desktop|tablet|phone.
    """
    from repositories.page_activity import PageActivityRepository

    days = _days_arg()
    device = request.args.get("device") or None
    return jsonify({"days": days, "pages": PageActivityRepository().pages(days or None, device)})


@analytics_bp.route("/admin/page-activity/page", methods=["GET"])
@require_admin
def page_activity_detail():
    """One page: time on page, where people went next, most clicked, heat map points (admin only).

    ?page=/store&days=7&device=desktop|tablet|phone
    """
    from repositories.page_activity import PageActivityRepository

    page = (request.args.get("page") or "")[:200]
    if not page.startswith("/"):
        return jsonify({"error": "Pick a page"}), 400
    device = request.args.get("device") or None
    return jsonify(PageActivityRepository().page_detail(page, _days_arg() or None, device))


def _days_arg() -> int:
    try:
        days = int(request.args.get("days", 7))
    except ValueError:
        days = 7
    return days if days in (0, 1, 7, 30, 90) else 7


@analytics_bp.route("/analytics/banner-click", methods=["POST"])
def banner_click():
    """Record a banner click (public endpoint)."""
    data = request.get_json(silent=True) or {}
    banner_type = data.get("banner_type", "new_event")
    AnalyticsRepository().log_banner_click(banner_type)
    return "", 204


@analytics_bp.route("/analytics/heartbeat", methods=["POST"])
def heartbeat():
    """Record a heartbeat from an active browser session (public endpoint)."""
    data = request.get_json(silent=True) or {}
    session_id = data.get("sid", "")
    if not session_id or len(session_id) > 64:
        return "", 204
    ip = request.headers.get("CF-Connecting-IP") or request.headers.get("X-Forwarded-For", "").split(",")[0].strip() or request.remote_addr
    ua = request.headers.get("User-Agent")
    path = data.get("path", "")[:200] if data.get("path") else None
    tz = data.get("timezone", "")[:60] if data.get("timezone") else None
    repo = AnalyticsRepository()
    repo.record_heartbeat(session_id, ip=ip, user_agent=ua, path=path, timezone=tz)
    repo.record_unique_visitor(ip, user_agent=ua, timezone=tz)
    return "", 204


@analytics_bp.route("/analytics/active-users", methods=["GET"])
@require_admin
def active_users():
    """Get the number of currently active site users (admin only)."""
    count = AnalyticsRepository().get_active_user_count()
    return jsonify({"success": True, "active_users": count})


@analytics_bp.route("/analytics/active-sessions", methods=["GET"])
@require_admin
def active_sessions_list():
    """Get all active sessions with metadata (admin only)."""
    sessions = AnalyticsRepository().get_active_sessions()
    return jsonify({"success": True, "sessions": sessions})


@analytics_bp.route("/analytics/unique-visitors", methods=["GET"])
@require_admin
def unique_visitors():
    """Get unique visitor statistics (admin only)."""
    stats = AnalyticsRepository().get_unique_visitor_stats()
    return jsonify({"success": True, **stats})


@analytics_bp.route("/analytics/session-analytics", methods=["GET"])
@require_admin
def session_analytics():
    """Get session-level analytics: journeys, bounce rate, duration, referrers (admin only)."""
    hours = request.args.get("hours", type=int)
    repo = AnalyticsRepository()
    data = repo.get_session_analytics(hours=hours)
    return jsonify({"success": True, **data})


@analytics_bp.route("/analytics/stats", methods=["GET"])
@require_admin
def analytics_stats():
    """Get site analytics (admin only)."""
    hours = request.args.get("hours", type=int)
    repo = AnalyticsRepository()
    return jsonify({
        "success": True,
        "page_views": repo.get_page_view_stats(hours=hours),
        "active_users": repo.get_daily_active_users(hours=hours),
        "banner_clicks": repo.get_banner_click_stats(),
    })


@analytics_bp.route("/analytics/page-views.csv", methods=["GET"])
@require_admin
def page_views_csv():
    """Download every page's views and visitors (admin only).

    ?hours= limits the window (omit for all time). ?by=url lists every exact
    URL; the default folds ids together so each page is one row.
    """
    import csv
    import io
    from flask import Response

    hours = request.args.get("hours", type=int)
    data = AnalyticsRepository().get_page_view_export(hours=hours)
    buf = io.StringIO()
    writer = csv.writer(buf)
    if request.args.get("by") == "url":
        writer.writerow(["url", "page", "views", "visitors"])
        for r in data["paths"]:
            writer.writerow([r["path"], r["page"], r["views"], r["visitors"]])
        kind = "urls"
    else:
        writer.writerow(["page", "views", "visitors", "urls"])
        for r in data["pages"]:
            writer.writerow([r["page"], r["views"], r["visitors"], r["urls"]])
        kind = "pages"
    window = f"last-{hours // 24}-days" if hours else "all-time"
    filename = f"summit-{kind}-{window}-{datetime.utcnow():%Y-%m-%d}.csv"
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# --- Banner Image Upload ---

@analytics_bp.route("/analytics/banners/upload-image", methods=["POST"])
@require_admin
def upload_banner_image():
    """Upload a banner image. Returns the URL path."""
    file = request.files.get("image")
    if not file or not file.filename:
        return jsonify({"success": False, "error": "No image file provided"}), 400

    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        return jsonify({"success": False, "error": f"Invalid format. Allowed: {', '.join(ALLOWED_IMAGE_EXTENSIONS)}"}), 400

    file.seek(0, os.SEEK_END)
    size = file.tell()
    file.seek(0)
    if size > MAX_IMAGE_SIZE:
        return jsonify({"success": False, "error": "Image too large. Maximum 5MB"}), 400

    filename = f"{uuid.uuid4()}{ext}"
    file.save(str(BANNER_UPLOADS_DIR / filename))

    url = f"/static/uploads/banners/{filename}"
    return jsonify({"success": True, "url": url})


# --- Promo Banners ---

@analytics_bp.route("/analytics/banners/active", methods=["GET"])
def active_banners():
    """Get all active, non-expired promo banners (public endpoint)."""
    banners = AnalyticsRepository().get_active_banners()
    try:
        from services.meta_report import fill_banner_art
        fill_banner_art(banners)
    except Exception:
        pass  # art is optional; the slide keeps its plain background
    try:
        layout = AnalyticsRepository().get_promo_layout()
    except Exception:
        layout = {"order": [], "hidden": []}  # carousel falls back to its default order
    return jsonify({"success": True, "banners": banners, "layout": layout})


@analytics_bp.route("/analytics/banners", methods=["GET"])
@require_admin
def list_banners():
    """Get all banners for admin management."""
    banners = AnalyticsRepository().get_all_banners()
    return jsonify({"success": True, "banners": banners})


@analytics_bp.route("/analytics/banners", methods=["POST"])
@require_admin
def create_banner():
    """Create a new promo banner."""
    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()
    link = (data.get("link") or "").strip()
    expires_at = (data.get("expires_at") or "").strip()

    if not title or not link or not expires_at:
        return jsonify({"success": False, "error": "title, link, and expires_at are required"}), 400

    # Parse images list - filter out empty strings
    raw_images = data.get("images") or []
    images = [url.strip() for url in raw_images if url and url.strip()]
    images_json = json.dumps(images) if images else None

    repo = AnalyticsRepository()
    admin_name = session.get("username", "API/localhost")
    banner_id = repo.create_banner(
        title=title,
        link=link,
        expires_at=expires_at,
        subtitle=(data.get("subtitle") or "").strip() or None,
        badge_text=(data.get("badge_text") or "NEW").strip(),
        color=(data.get("color") or "blue").strip(),
        created_by=admin_name,
        images=images_json,
    )

    AuditRepository().log_action(
        session.get("user_id", 0), admin_name, "create_promo_banner",
        target_id=str(banner_id),
        new_state={"title": title, "link": link, "expires_at": expires_at, "images": len(images)},
        details=f"Created promo banner '{title}' -> {link} (expires {expires_at}, {len(images)} images)",
    )

    return jsonify({"success": True, "id": banner_id}), 201


@analytics_bp.route("/analytics/banners/<int:banner_id>", methods=["DELETE"])
@require_admin
def delete_banner(banner_id):
    """Delete a promo banner."""
    repo = AnalyticsRepository()
    deleted = repo.delete_banner(banner_id)
    if not deleted:
        return jsonify({"success": False, "error": "Banner not found"}), 404

    admin_name = session.get("username", "API/localhost")
    AuditRepository().log_action(
        session.get("user_id", 0), admin_name, "delete_promo_banner",
        target_id=str(banner_id),
        details=f"Deleted promo banner ID {banner_id}",
    )

    return jsonify({"success": True})


@analytics_bp.route("/analytics/banners/<int:banner_id>/toggle", methods=["POST"])
@require_admin
def toggle_banner(banner_id):
    """Toggle a banner's active state."""
    repo = AnalyticsRepository()
    new_state = repo.toggle_banner(banner_id)
    if new_state is None:
        return jsonify({"success": False, "error": "Banner not found"}), 404

    admin_name = session.get("username", "API/localhost")
    AuditRepository().log_action(
        session.get("user_id", 0), admin_name, "toggle_promo_banner",
        target_id=str(banner_id),
        new_state={"active": new_state},
        details=f"{'Activated' if new_state else 'Deactivated'} promo banner ID {banner_id}",
    )

    return jsonify({"success": True, "active": new_state})


# --- Home promo carousel order + on/off (Admin > Home Promos) ---

_SLOT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


@analytics_bp.route("/analytics/promo-layout", methods=["GET"])
@require_admin
def get_promo_layout():
    """Saved carousel order plus every unexpired banner, on or off."""
    repo = AnalyticsRepository()
    banners = repo.get_unexpired_banners()
    try:
        from services.meta_report import fill_banner_art
        fill_banner_art(banners)
    except Exception:
        pass
    return jsonify({"success": True, "layout": repo.get_promo_layout(), "banners": banners})


@analytics_bp.route("/analytics/promo-layout", methods=["POST"])
@require_admin
def save_promo_layout():
    """Save the carousel order and which slides are off.

    Body: {"order": [slot, ...], "off": [slot, ...]}. Banner slots
    ("promo-<id>") are switched with the banner's own active flag so the
    Promo Banners list stays in step; every other slot is saved as hidden.
    """
    data = request.get_json(silent=True) or {}
    order = data.get("order")
    off = data.get("off") or []
    if not isinstance(order, list) or not isinstance(off, list):
        return jsonify({"success": False, "error": "order and off must be lists"}), 400
    slots = [str(s) for s in order] + [str(s) for s in off]
    if len(slots) > 400 or any(not _SLOT_RE.match(s) for s in slots):
        return jsonify({"success": False, "error": "Invalid slide name"}), 400

    repo = AnalyticsRepository()
    off_set = {str(s) for s in off}
    hidden = []
    banner_ids = set()
    for slot in [str(s) for s in order] + sorted(off_set):
        if slot.startswith("promo-") and slot[6:].isdigit():
            banner_ids.add(int(slot[6:]))
        elif slot in off_set:
            hidden.append(slot)
    for banner_id in banner_ids:
        repo.set_banner_active(banner_id, f"promo-{banner_id}" not in off_set)
    repo.save_promo_layout([str(s) for s in order], hidden)

    admin_name = session.get("username", "API/localhost")
    AuditRepository().log_action(
        session.get("user_id", 0), admin_name, "save_promo_layout",
        new_state={"order": [str(s) for s in order], "off": sorted(off_set)},
        details=f"Home promos: order {', '.join(str(s) for s in order)}"
                + (f"; off {', '.join(sorted(off_set))}" if off_set else ""),
    )
    return jsonify({"success": True, "layout": repo.get_promo_layout()})
