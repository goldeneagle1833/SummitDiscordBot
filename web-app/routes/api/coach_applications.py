"""Applications to become a coach (repositories/coach_applications.py).

Players:      GET/POST/DELETE /coaching/application (their own, on /coaching)
Store admins: Store Admin > Coaching > Coach applications (approve = add coach)
"""

import logging

from flask import Blueprint, jsonify, request, session

from repositories.coach_applications import (DELIVERY, FORMATS, TEXT_FIELDS,
                                             CoachApplicationRepository)
from repositories.coaching import DEFAULT_PAYOUT_PERCENT, CoachingRepository
from repositories.store import StoreRepository
from utils.auth import require_auth
from utils.store_auth import require_store_admin

logger = logging.getLogger(__name__)

coach_applications_bp = Blueprint("coach_applications", __name__)

ADMIN_PATH = "/admin/store?tab=coaching"


def _store() -> StoreRepository:
    return StoreRepository()


def _site(path: str) -> str:
    from services.store_checkout import _site_url
    return _site_url(path)


def _me() -> tuple[str, str] | None:
    user_id = session.get("user_id")
    if not user_id or not str(user_id).isdigit():
        return None  # Discord players only (the bot DMs them)
    return str(user_id), session.get("username") or "Player"


def _questions() -> list[dict]:
    return [{"key": k, "label": label, "max": limit, "required": required}
            for k, (label, limit, required) in TEXT_FIELDS.items()]


def _picture(user_id: str) -> str | None:
    try:
        from repositories.user_profiles import UserProfileRepository
        from routes.api.players import _profile_picture_url
        return _profile_picture_url(UserProfileRepository().get_by_user_id(str(user_id)))
    except Exception:
        return None


def _player_view(app: dict | None) -> dict | None:
    if app is None:
        return None
    keys = ["id", "status", "display_name", "formats", "delivery", "admin_note",
            "created_at", "updated_at", "reviewed_at", *TEXT_FIELDS]
    out = {k: app.get(k) for k in keys}
    if app["status"] != "rejected":
        out["admin_note"] = None  # notes on approvals stay internal
    return out


# ----------------------------------------------------------------------
# Players
# ----------------------------------------------------------------------

@coach_applications_bp.route("/coaching/application", methods=["GET"])
@require_auth
def my_application():
    me = _me()
    if me is None:
        return jsonify({"error": "Log in with Discord to apply"}), 401
    store = _store()
    coach = CoachingRepository(store).get_coach_by_user(me[0])
    app = CoachApplicationRepository(store).latest_for_user(me[0])
    return jsonify({
        "is_coach": bool(coach and coach["is_active"]),
        "application": _player_view(app),
        "questions": _questions(),
        "formats": list(FORMATS),
        "delivery": list(DELIVERY),
    })


@coach_applications_bp.route("/coaching/application", methods=["POST"])
@require_auth
def submit_application():
    me = _me()
    if me is None:
        return jsonify({"error": "Log in with Discord to apply"}), 401
    store = _store()
    coach = CoachingRepository(store).get_coach_by_user(me[0])
    if coach and coach["is_active"]:
        return jsonify({"error": "You're already a coach"}), 400
    repo = CoachApplicationRepository(store)
    try:
        app, is_new = repo.submit(me[0], me[1], request.get_json(silent=True) or {})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    store.log_action(me[0], me[1], "coach_application_submit" if is_new
                     else "coach_application_edit", f"application={app['id']}")
    if is_new:
        store.enqueue_notification(
            None, "discord_admin", "store-admins",
            f"New coach application: {app['display_name']}",
            f"**{app['display_name']}** (<@{me[0]}>) applied to be a coach.\n"
            f"Formats: {', '.join(app['formats'])}\n\n"
            f"Review it in Store Admin > Coaching: {_site(ADMIN_PATH)}",
        )
    return jsonify({"application": _player_view(app)}), 201 if is_new else 200


@coach_applications_bp.route("/coaching/application", methods=["DELETE"])
@require_auth
def withdraw_application():
    me = _me()
    if me is None:
        return jsonify({"error": "Log in with Discord"}), 401
    store = _store()
    if not CoachApplicationRepository(store).withdraw(me[0]):
        return jsonify({"error": "No application waiting"}), 404
    store.log_action(me[0], me[1], "coach_application_withdraw", "")
    return jsonify({"success": True})


# ----------------------------------------------------------------------
# Store admins
# ----------------------------------------------------------------------

@coach_applications_bp.route("/store/admin/coaching/applications", methods=["GET"])
@require_store_admin
def admin_applications():
    repo = CoachApplicationRepository(_store())
    status = request.args.get("status") or None
    apps = repo.list(status=status)
    return jsonify({
        "applications": [{**a, "picture": _picture(a["user_id"])} for a in apps],
        "pending": repo.pending_count(),
        "questions": _questions(),
        "default_coach_percent": DEFAULT_PAYOUT_PERCENT,
    })


@coach_applications_bp.route("/store/admin/coaching/applications/<int:app_id>/<action>",
                             methods=["POST"])
@require_store_admin
def admin_review_application(app_id: int, action: str):
    if action not in ("approve", "reject"):
        return jsonify({"error": "action must be approve or reject"}), 404
    data = request.get_json(silent=True) or {}
    note = str(data.get("note") or "").strip()[:1000]
    store = _store()
    repo = CoachApplicationRepository(store)
    app = repo.get(app_id)
    if app is None:
        return jsonify({"error": "Application not found"}), 404
    if app["status"] != "pending":
        return jsonify({"error": f"This application is already {app['status']}"}), 400
    actor_id = str(session.get("user_id", 0))
    actor_name = session.get("username", "API")

    if action == "reject":
        repo.review(app_id, "rejected", actor_id, actor_name, note)
        store.log_action(actor_id, actor_name, "coach_application_reject",
                         f"application={app_id} user={app['user_id']}")
        body = ("Thanks for applying to coach on Sorcerers Summit. We're not adding "
                "you as a coach right now.")
        if note:
            body += f"\n\n**Note from the Summit team:** {note}"
        body += f"\n\nYou're welcome to apply again later: {_site('/coaching')}"
        store.enqueue_notification(None, "discord_dm", app["user_id"],
                                   "Your coach application", body)
        return jsonify({"success": True, "status": "rejected"})

    coaching = CoachingRepository(store)
    was_coach = coaching.get_coach_by_user(app["user_id"]) is not None
    try:
        coach = coaching.add_coach(
            app["user_id"], app["username"], display_name=app["display_name"],
            bio=app["about"],
            payout_percent=data.get("payout_percent", DEFAULT_PAYOUT_PERCENT),
            added_by=actor_id,
        )
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    # Start their coach profile from the application; they can change it on /coaching
    extra = {"tags": app["formats"]}
    if app.get("availability") and not coach.get("availability"):
        extra["availability"] = app["availability"]
    try:
        coaching.update_coach(coach["id"], **extra)
    except ValueError:
        logger.warning(f"Couldn't copy application {app_id} details onto coach {coach['id']}")
    repo.review(app_id, "approved", actor_id, actor_name, note, coach_id=coach["id"])
    store.log_action(actor_id, actor_name, "coach_application_approve",
                     f"application={app_id} coach={coach['id']} user={app['user_id']}"
                     f"{' (re-added)' if was_coach else ''}")
    store.enqueue_notification(
        None, "discord_dm", app["user_id"], "You're a Sorcerers Summit coach",
        "Your coach application was approved. Welcome aboard!\n\n"
        "Next steps on your coach page:\n"
        "1. Set up payouts (Stripe asks for your ID and bank details on its own page)\n"
        "2. Add your services and prices\n"
        "3. Fill in your availability and tags\n\n"
        f"{_site('/coaching')}",
    )
    return jsonify({"success": True, "status": "approved", "coach_id": coach["id"]})
