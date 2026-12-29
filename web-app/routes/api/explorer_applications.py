"""Explorer Series host application API routes.

Public side: a logged-in Discord user submits applications to host Explorer
Series events (one person may apply more than once, e.g. for several stores). Admin side: Explorer admins review applications on a
map, score them on three criteria, leave notes and approve or reject.
"""

import csv
import datetime
import io
import logging
import re
import threading

from flask import Blueprint, Response, jsonify, request, session

from repositories.explorer_applications import (
    APPLICATION_FIELDS,
    DECIDED_STATUSES,
    SCORE_FIELDS,
    STATUSES,
    ExplorerApplicationRepository,
    dates_need_check,
)
from services.explorer import SORCERY_EVENT_URL_RE, SORCERY_STORE_URL_RE
from services.explorer_dates import (
    admin_rows,
    format_picked_dates,
    parse_picked_dates,
    sync_application_dates,
)
from services.explorer_pins import place_pin, place_pin_in_background
from services.explorer_notifications import (
    notify_new_application_in_background,
)
from services.explorer_publish import (
    DEFAULT_MESSAGES,
    PLACEHOLDERS,
    get_messages,
    publish_decisions,
    save_messages,
    summarize,
)
from services.lgs_attendance import lookup_attendance_in_background
from utils.auth import require_auth, require_explorer_admin

logger = logging.getLogger(__name__)

explorer_applications_bp = Blueprint("explorer_applications", __name__)

REQUIRED_FIELDS = ("first_name", "last_name", "email", "city", "state", "lgs_name")

MAX_FIELD_LENGTH = 5000


def _current_user():
    return str(session.get("user_id", "")), session.get("username")


def _clean(value) -> str:
    if value is None:
        return ""
    return str(value).strip()[:MAX_FIELD_LENGTH]


def _collect_fields(data: dict) -> dict:
    """Pull the known application fields out of a request body."""
    fields = {}
    for name in APPLICATION_FIELDS:
        if name not in data:
            continue
        if name == "read_navigator_role":
            fields[name] = 1 if data[name] else 0
        elif name == "events_run_count":
            try:
                fields[name] = int(data[name]) if data[name] not in (None, "") else None
            except (TypeError, ValueError):
                fields[name] = None
        else:
            fields[name] = _clean(data[name])
    return fields


def _picked_dates(data: dict, fields: dict):
    """Read the apply form's date pickers into fields.

    Returns (picked, error). picked is None when the request didn't send
    "proposed_date_list" (older clients, admin-added candidates), in which
    case the free-text proposed_dates is used as before. Picked dates are
    also written to proposed_dates as text so exports and the review page
    keep working.
    """
    if "proposed_date_list" not in data:
        return None, None
    try:
        picked = parse_picked_dates(data.get("proposed_date_list"))
    except ValueError as e:
        return None, str(e)
    fields["proposed_dates"] = format_picked_dates(picked)
    return picked, None


def _sync_dates(repo: ExplorerApplicationRepository, application_id: int, picked) -> None:
    """Refresh the structured date rows; never blocks saving the application."""
    try:
        sync_application_dates(repo, application_id, picked)
    except Exception:
        logger.exception("Could not update dates for Explorer application %s", application_id)


# What the form stores when the applicant ticks "the store isn't listed".
STORE_NOT_LISTED = "not registered"


def _store_url_error(lgs_url: str) -> str | None:
    """Check the store link is a sorcerytcg.com store page (or "not listed")."""
    if lgs_url.lower() == STORE_NOT_LISTED:
        return None
    if not lgs_url:
        return "Please link the store's page on sorcerytcg.com, or say it isn't listed."
    if not SORCERY_STORE_URL_RE.match(lgs_url):
        return (
            "The store link must be its sorcerytcg.com page, "
            "like https://sorcerytcg.com/stores/abc123."
        )
    return None


def _geocode_in_background(application_id: int):
    """Place the application's pin off the request path.

    Nominatim is rate limited and can be slow, and the app runs on a small
    number of sync workers — blocking a submission on it would tie one up.
    The pin goes on the store's address when we have one, else the town
    (services/explorer_pins.py). If this fails the row simply has no pin,
    and an admin can retry from the review page.
    """
    place_pin_in_background(application_id)


# ── Public (logged-in applicant) ──────────────────────────────────────────────


def _claim_candidate(repo: ExplorerApplicationRepository, user_id: str) -> dict | None:
    """Hand a Discord user the admin-added candidate row that carries their handle.

    Only a Discord login proves the username; a Google login's username is a
    display name, so it never claims anything.
    """
    if session.get("auth_provider") != "discord":
        return None
    return repo.claim_candidate(user_id, session.get("username"))


def _unfinished_candidate(repo: ExplorerApplicationRepository, user_id: str) -> dict | None:
    """An admin-added row this user already claimed but never filled in themselves."""
    for application in repo.list_by_discord_user(user_id):
        if (
            application.get("source") == "admin_added"
            and not application.get("read_navigator_role")
            and _is_editable(application)
        ):
            return application
    return None


# ── Open / closed for new applications ────────────────────────────────────────

APPLICATIONS_OPEN_SETTING = "applications_open"


def _applications_open() -> bool:
    """Open unless an Explorer admin has switched new applications off."""
    try:
        from repositories.explorer import ExplorerRepository
        return ExplorerRepository().get_setting(APPLICATIONS_OPEN_SETTING, "1") != "0"
    except Exception:
        logger.exception("Could not read whether Explorer applications are open")
        return True


@explorer_applications_bp.route("/open", methods=["GET"])
def applications_open():
    """Whether the Host page takes new applications. Public."""
    return jsonify({"success": True, "open": _applications_open()}), 200


@explorer_applications_bp.route("/open", methods=["POST"])
@require_explorer_admin
def set_applications_open():
    """Switch new applications on or off. Existing applicants can still edit."""
    from repositories.explorer import ExplorerRepository

    data = request.get_json(silent=True) or {}
    if not isinstance(data.get("open"), bool):
        return jsonify({"success": False, "error": "open must be true or false"}), 400
    ExplorerRepository().set_setting(APPLICATIONS_OPEN_SETTING, "1" if data["open"] else "0")
    _, admin_name = _current_user()
    logger.info("Explorer applications %s by %s", "opened" if data["open"] else "closed", admin_name)
    return jsonify({"success": True, "open": _applications_open()}), 200


@explorer_applications_bp.route("", methods=["POST"])
@require_auth
def submit_application():
    """Submit an Explorer Series host application. Requires a Discord login."""
    user_id, username = _current_user()
    if not user_id:
        return jsonify({"success": False, "error": "You must be logged in to apply"}), 401
    if not _applications_open():
        return jsonify({
            "success": False,
            "error": "We're not taking new applications right now.",
        }), 403

    data = request.get_json(silent=True) or {}
    fields = _collect_fields(data)
    picked, dates_error = _picked_dates(data, fields)
    if dates_error:
        return jsonify({"success": False, "error": dates_error}), 400

    missing = [name for name in REQUIRED_FIELDS if not fields.get(name)]
    if missing:
        return jsonify({
            "success": False,
            "error": f"Missing required field(s): {', '.join(missing)}",
        }), 400

    store_error = _store_url_error(fields.get("lgs_url", ""))
    if store_error:
        return jsonify({"success": False, "error": store_error}), 400

    if not fields.get("read_navigator_role"):
        return jsonify({
            "success": False,
            "error": "Please confirm you have read the Navigator role summary",
        }), 400

    repo = ExplorerApplicationRepository()

    if session.get("auth_provider") == "discord":
        fields.setdefault("discord_handle", username or "")

    # An admin may have pencilled this person in by handle already. Fill in
    # that row rather than creating a second one for the same person.
    candidate = _unfinished_candidate(repo, user_id) or _claim_candidate(repo, user_id)
    if candidate:
        application_id = candidate["id"]
        repo.update_application(application_id, fields)
    else:
        application_id = repo.create_application(user_id, fields, source="application")
    _sync_dates(repo, application_id, picked)

    _geocode_in_background(application_id)
    lookup_attendance_in_background(application_id, fields.get("lgs_url"))
    notify_new_application_in_background({**fields, "id": application_id})

    return jsonify({"success": True, "application_id": application_id}), 201


@explorer_applications_bp.route("/mine", methods=["GET"])
@require_auth
def my_application():
    """Return the logged-in user's own applications, newest first.

    "application" is the newest one, kept for older clients.
    """
    user_id, _ = _current_user()
    if not user_id:
        return jsonify({"success": True, "application": None, "applications": []}), 200

    repo = ExplorerApplicationRepository()
    applications = repo.list_by_discord_user(user_id)
    if not applications:
        candidate = _claim_candidate(repo, user_id)
        applications = [candidate] if candidate else []
    views = [_applicant_view(a) for a in applications]
    return jsonify({
        "success": True,
        "application": views[0] if views else None,
        "applications": views,
    }), 200


# Applicants can keep editing until a decision is published: the Council may
# ask them for updates while it reviews.
def _is_editable(application: dict) -> bool:
    return application.get("published_status") not in DECIDED_STATUSES


def _applicant_view(application: dict | None) -> dict | None:
    """What an applicant may see of their own application.

    The Council's working status stays hidden until an admin publishes it, so
    the applicant sees their last published decision, or "pending".
    """
    if not application:
        return None
    view = dict(application)
    published = view.pop("published_status", None)
    view.pop("published_at", None)
    view["editable"] = _is_editable(application)
    view["status"] = published if published in DECIDED_STATUSES else "pending"
    view.update(_date_picker_values(application))
    return view


def _date_picker_values(application: dict) -> dict:
    """Prefill the apply form's date pickers when an applicant edits.

    Exact days go into the pickers. If an older free-text answer had vaguer
    parts ("mid-June", "TBD"), the original words go into the notes box so
    nothing the applicant wrote is lost.
    """
    if not application.get("id"):
        return {"proposed_date_list": []}
    try:
        rows = ExplorerApplicationRepository().get_dates(application["id"])
    except Exception:
        rows = []
    days = [r["start_date"] for r in rows if r["precision"] == "day" and r["start_date"]]
    values = {"proposed_date_list": days[:3]}
    vague = any(r["precision"] != "day" for r in rows) or len(days) > 3
    from_text = not rows or all(r["source"] == "parser" for r in rows)
    if (
        not application.get("proposed_dates_notes")
        and from_text
        and (vague or not rows)
        and application.get("proposed_dates")
    ):
        values["proposed_dates_notes"] = application["proposed_dates"]
    return values


@explorer_applications_bp.route("/mine", methods=["PUT"])
@explorer_applications_bp.route("/mine/<int:application_id>", methods=["PUT"])
@require_auth
def update_my_application(application_id=None):
    """Let an applicant correct one of their applications until a decision is published.

    Without an id this edits their newest application.
    """
    user_id, _ = _current_user()
    if not user_id:
        return jsonify({"success": False, "error": "You must be logged in"}), 401

    repo = ExplorerApplicationRepository()
    if application_id is None:
        existing = repo.get_by_discord_user(user_id)
    else:
        existing = repo.get_application(application_id)
        if existing and str(existing.get("discord_user_id") or "") != user_id:
            existing = None
    if not existing:
        return jsonify({"success": False, "error": "Application not found"}), 404

    if not _is_editable(existing):
        return jsonify({
            "success": False,
            "error": "This application has already been decided and can no longer be edited.",
        }), 409

    data = request.get_json(silent=True) or {}
    fields = _collect_fields(data)
    picked, dates_error = _picked_dates(data, fields)
    if dates_error:
        return jsonify({"success": False, "error": dates_error}), 400

    missing = [name for name in REQUIRED_FIELDS if name in fields and not fields[name]]
    if missing:
        return jsonify({
            "success": False,
            "error": f"These cannot be blank: {', '.join(missing)}",
        }), 400

    if "lgs_url" in fields:
        store_error = _store_url_error(fields["lgs_url"])
        if store_error:
            return jsonify({"success": False, "error": store_error}), 400

    repo.update_application(existing["id"], fields)
    if picked is not None or "proposed_dates" in fields or "proposed_dates_notes" in fields:
        _sync_dates(repo, existing["id"], picked)

    def changed(name):
        return name in fields and (fields[name] or "") != (existing.get(name) or "")

    # A new store link: re-read its attendance and location (that re-pins too).
    if changed("lgs_url"):
        from services.explorer_pins import save_store_location
        save_store_location(existing["id"], None, None)
        lookup_attendance_in_background(existing["id"], fields["lgs_url"])
    # Re-place the pin if they moved or gave the store's address.
    if any(changed(name) for name in ("city", "state", "country", "store_address", "lgs_url")):
        _geocode_in_background(existing["id"])

    return jsonify({
        "success": True,
        "application": _applicant_view(repo.get_application(existing["id"])),
    }), 200


# ── Event link: approved Navigators share their sorcerytcg.com event ──────────

EVENT_URL_FORMAT = "https://sorcerytcg.com/events/..."


def _clean_event_link(data: dict) -> tuple[str | None, str | None, str | None]:
    """Returns (event_url, event_date, error). A blank link clears both."""
    url = _clean(data.get("event_url"))
    if not url:
        return None, None, None
    match = SORCERY_EVENT_URL_RE.match(url)
    if not match:
        return None, None, f"Paste the event page link from sorcerytcg.com ({EVENT_URL_FORMAT})."
    url = f"https://sorcerytcg.com/events/{match.group(1)}"
    day = _clean(data.get("event_date"))
    if not day:
        return None, None, "Add the event date."
    try:
        day = datetime.date.fromisoformat(day[:10]).isoformat()
    except ValueError:
        return None, None, "The event date must be a date (YYYY-MM-DD)."
    return url, day, None


def _event_view(application: dict) -> dict:
    return {
        "event_url": application.get("event_url") or None,
        "event_date": application.get("event_date") or None,
    }


@explorer_applications_bp.route("/mine/<int:application_id>/event", methods=["PUT"])
@require_auth
def set_my_event_link(application_id):
    """An approved Navigator adds or changes their event page link and date."""
    user_id, username = _current_user()
    repo = ExplorerApplicationRepository()
    application = repo.get_application(application_id)
    if not application or str(application.get("discord_user_id") or "") != user_id:
        return jsonify({"success": False, "error": "Application not found"}), 404
    if application.get("published_status") != "approved" or application.get("status") != "approved":
        return jsonify({
            "success": False,
            "error": "You can add an event link once your application is approved.",
        }), 409

    url, day, error = _clean_event_link(request.get_json(silent=True) or {})
    if error:
        return jsonify({"success": False, "error": error}), 400
    from services import explorer_fees
    if explorer_fees.is_locked(application_id):
        return jsonify({
            "success": False,
            "error": "Your event is over and its fee is under way, so the link can't change. "
                     "Message an Explorer admin if it's wrong.",
        }), 409
    if url and repo.event_link_taken(url, application_id):
        return jsonify({
            "success": False,
            "error": "Another Navigator already linked that event. Check the link, or message an Explorer admin.",
        }), 409
    repo.set_event_link(application_id, url, day)
    logger.info("Explorer application %s event link set by %s: %s", application_id, username, url)
    return jsonify({"success": True, "event": _event_view(repo.get_application(application_id))}), 200


def _public_address(row: dict) -> str:
    """The store's street address for the public event card, or its town."""
    for key in ("store_address", "lgs_address"):
        value = (row.get(key) or "").strip()
        if value:
            return value
    return ", ".join(p for p in (row.get("lgs_name"), row.get("city"), row.get("state")) if p)


@explorer_applications_bp.route("/upcoming-events", methods=["GET"])
def upcoming_events():
    """Every approved Series event, for the public map, calendar and lists.

    Store and place details only, never the Navigator's name or contact
    details. ``confirmed_date`` is the admin-confirmed date (None until set);
    ``event_url`` is the sorcerytcg.com page (None until the Navigator adds
    it). ``event_date`` is the date the Navigator typed beside their link.
    """
    try:
        rows = ExplorerApplicationRepository().list_public_events()
    except Exception:
        logger.exception("Could not list Explorer upcoming events")
        rows = []
    from services.explorer_pins import bundled_point, plausible

    def pin(r):
        coords = (r.get("latitude"), r.get("longitude"))
        if plausible(coords, r.get("country")):
            return coords
        # A pin that can't be right (0, 0 puts it off Africa): use the ZIP
        # code or town from the bundled list, else leave it off the map.
        fallback = bundled_point(r)
        return fallback if plausible(fallback, r.get("country")) else (None, None)

    pins = {r["id"]: pin(r) for r in rows}
    events = [
        {
            "id": r["id"],
            "store": r.get("lgs_name") or "",
            "address": _public_address(r),
            "city": r.get("city") or "",
            "state": r.get("state") or "",
            "country": r.get("country") or "",
            "latitude": pins[r["id"]][0],
            "longitude": pins[r["id"]][1],
            "event_url": r.get("event_url") or None,
            "event_date": r.get("event_date") or None,
            "confirmed_date": r.get("confirmed_date") or None,
        }
        for r in rows
    ]
    return jsonify({"success": True, "events": events}), 200


@explorer_applications_bp.route("/locate", methods=["GET"])
def locate_place():
    """Coordinates for a typed ZIP code or "City, State", for the Events page
    "within X miles" filter. Uses the bundled ZIP list, never an outside
    service, so a visitor's search can't hit anyone else's API."""
    from services.explorer_locate import locate

    found = locate(request.args.get("q"))
    if not found:
        return jsonify({
            "success": False,
            "error": "Couldn't find that place. Try a 5-digit ZIP code or City, State.",
        }), 404
    return jsonify({"success": True, **found}), 200


# ── Explorer admin review ─────────────────────────────────────────────────────


@explorer_applications_bp.route("", methods=["GET"])
@require_explorer_admin
def list_applications():
    """List every application with vote aggregates, for the review board."""
    status = request.args.get("status") or None
    if status and status not in STATUSES:
        return jsonify({"success": False, "error": f"Unknown status '{status}'"}), 400

    voter_id, _ = _current_user()
    applications = ExplorerApplicationRepository().list_applications(status, voter_id or None)
    return jsonify({"success": True, "applications": applications}), 200


@explorer_applications_bp.route("/<int:application_id>", methods=["GET"])
@require_explorer_admin
def get_application(application_id):
    """Full detail for one application, with every reviewer's scores and notes."""
    repo = ExplorerApplicationRepository()
    application = repo.get_application(application_id)
    if not application:
        return jsonify({"success": False, "error": "Application not found"}), 404

    dates = repo.get_dates(application_id)
    return jsonify({
        "success": True,
        "application": application,
        "votes": repo.get_votes(application_id),
        "comments": repo.get_comments(application_id),
        "dates": dates,
        "dates_need_check": dates_need_check(application, dates),
    }), 200


def _admin_name() -> str:
    user_id, username = _current_user()
    return username or user_id or "admin"


@explorer_applications_bp.route("/<int:application_id>/dates/confirm", methods=["POST"])
@require_explorer_admin
def confirm_dates(application_id):
    """A Council member says the dates read from this application look right."""
    repo = ExplorerApplicationRepository()
    if not repo.get_application(application_id):
        return jsonify({"success": False, "error": "Application not found"}), 404
    if not repo.get_dates(application_id):
        return jsonify({"success": False, "error": "There are no dates to confirm. Add them instead."}), 400
    repo.confirm_dates(application_id, _admin_name())
    return jsonify({"success": True, "dates": repo.get_dates(application_id)}), 200


@explorer_applications_bp.route("/<int:application_id>/dates", methods=["PUT"])
@require_explorer_admin
def set_dates(application_id):
    """A Council member fixes the dates by hand: [{start, end}, ...], up to 3.

    These are never replaced by re-reading the applicant's answer.
    """
    repo = ExplorerApplicationRepository()
    if not repo.get_application(application_id):
        return jsonify({"success": False, "error": "Application not found"}), 404
    data = request.get_json(silent=True) or {}
    try:
        rows = admin_rows(data.get("dates"))
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 400
    repo.set_admin_dates(application_id, rows, _admin_name())
    return jsonify({"success": True, "dates": repo.get_dates(application_id)}), 200


@explorer_applications_bp.route("/<int:application_id>/vote", methods=["POST"])
@require_explorer_admin
def vote_application(application_id):
    """Record the current admin's 1-5 scores for an application."""
    repo = ExplorerApplicationRepository()
    if not repo.get_application(application_id):
        return jsonify({"success": False, "error": "Application not found"}), 404

    data = request.get_json(silent=True) or {}
    scores = {}
    for field in SCORE_FIELDS:
        raw = data.get(field)
        if raw in (None, ""):
            scores[field] = None
            continue
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return jsonify({"success": False, "error": f"{field} must be a number 1-5"}), 400
        if not 1 <= value <= 5:
            return jsonify({"success": False, "error": f"{field} must be between 1 and 5"}), 400
        scores[field] = value

    voter_id, voter_name = _current_user()
    repo.upsert_vote(application_id, voter_id, voter_name, scores)

    return jsonify({
        "success": True,
        "votes": repo.get_votes(application_id),
    }), 200


@explorer_applications_bp.route("/<int:application_id>/status", methods=["POST"])
@require_explorer_admin
def set_status(application_id):
    """Move an application through pending / pre-approved / approved / rejected."""
    data = request.get_json(silent=True) or {}
    status = _clean(data.get("status"))
    if status not in STATUSES:
        return jsonify({
            "success": False,
            "error": f"status must be one of: {', '.join(STATUSES)}",
        }), 400

    repo = ExplorerApplicationRepository()
    if not repo.update_status(application_id, status):
        return jsonify({"success": False, "error": "Application not found"}), 404

    _, admin_name = _current_user()
    logger.info("Explorer application %s set to %s by %s", application_id, status, admin_name)
    return jsonify({"success": True, "status": status}), 200


@explorer_applications_bp.route("/publish", methods=["GET"])
@require_explorer_admin
def publish_preview():
    """Count the decisions a publish would send out."""
    changes = ExplorerApplicationRepository().list_unpublished()
    return jsonify({"success": True, "pending": summarize(changes)}), 200


# Typed by the admin in the confirmation modal, and checked here too so a
# stray request can't message every applicant.
PUBLISH_CONFIRMATION = "publish"


@explorer_applications_bp.route("/publish", methods=["POST"])
@require_explorer_admin
def publish():
    """Reveal new decisions to applicants and DM each of them."""
    data = request.get_json(silent=True) or {}
    if _clean(data.get("confirm")).lower() != PUBLISH_CONFIRMATION:
        return jsonify({
            "success": False,
            "error": f"Type '{PUBLISH_CONFIRMATION}' to confirm.",
        }), 400

    result = publish_decisions()
    _, admin_name = _current_user()
    logger.info("Explorer decisions published by %s: %s", admin_name, result)
    return jsonify({"success": True, "published": result}), 200


@explorer_applications_bp.route("/<int:application_id>/event", methods=["PUT"])
@require_explorer_admin
def set_event_link(application_id):
    """An Explorer admin adds or fixes a Navigator's event link and date."""
    repo = ExplorerApplicationRepository()
    if not repo.get_application(application_id):
        return jsonify({"success": False, "error": "Application not found"}), 404
    url, day, error = _clean_event_link(request.get_json(silent=True) or {})
    if error:
        return jsonify({"success": False, "error": error}), 400
    from services import explorer_fees
    if explorer_fees.is_locked(application_id):
        return jsonify({
            "success": False,
            "error": "Your event is over and its fee is under way, so the link can't change. "
                     "Message an Explorer admin if it's wrong.",
        }), 409
    if url and repo.event_link_taken(url, application_id):
        return jsonify({
            "success": False,
            "error": "Another Navigator already linked that event. Check the link, or message an Explorer admin.",
        }), 409
    repo.set_event_link(application_id, url, day)
    _, admin_name = _current_user()
    logger.info("Explorer application %s event link set by %s: %s", application_id, admin_name, url)
    return jsonify({"success": True, "event": _event_view(repo.get_application(application_id))}), 200


# ── Confirmed date (Explorer admins only) ─────────────────────────────────

CONFIRMED_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CONFIRMED_DATE_FIRST_YEAR = 2026
CONFIRMED_DATE_YEARS_AHEAD = 2


def clean_confirmed_date(value) -> tuple[str | None, str | None]:
    """Returns (date, error). Blank clears the date.

    Only a real calendar day in YYYY-MM-DD form, from 2026 up to two years
    past the current one, is accepted.
    """
    text = str(value or "").strip()
    if not text:
        return None, None
    if not CONFIRMED_DATE_RE.match(text):
        return None, "The confirmed date must be a date in YYYY-MM-DD form."
    try:
        day = datetime.date.fromisoformat(text)
    except ValueError:
        return None, "That day doesn't exist. Check the month and day."
    last_year = datetime.date.today().year + CONFIRMED_DATE_YEARS_AHEAD
    if not CONFIRMED_DATE_FIRST_YEAR <= day.year <= last_year:
        return None, f"The confirmed date must be between {CONFIRMED_DATE_FIRST_YEAR} and {last_year}."
    return day.isoformat(), None


@explorer_applications_bp.route("/<int:application_id>/confirmed-date", methods=["PUT"])
@require_explorer_admin
def set_confirmed_date(application_id):
    """An Explorer admin sets or clears an approved event's confirmed date.

    Navigators can't reach this: their own endpoints never write it.
    """
    repo = ExplorerApplicationRepository()
    application = repo.get_application(application_id)
    if not application:
        return jsonify({"success": False, "error": "Application not found"}), 404
    data = request.get_json(silent=True) or {}
    day, error = clean_confirmed_date(data.get("confirmed_date"))
    if error:
        return jsonify({"success": False, "error": error}), 400
    if day and application.get("status") != "approved":
        return jsonify({
            "success": False,
            "error": "Approve the application before confirming its date.",
        }), 409
    _, admin_name = _current_user()
    repo.set_confirmed_date(application_id, day, admin_name if day else None)
    logger.info("Explorer application %s confirmed date set to %s by %s", application_id, day, admin_name)
    saved = repo.get_application(application_id)
    return jsonify({
        "success": True,
        "confirmed_date": saved.get("confirmed_date") or None,
        "confirmed_date_set_at": saved.get("confirmed_date_set_at") or None,
        "confirmed_date_set_by": saved.get("confirmed_date_set_by") or None,
    }), 200


# ── Message a group of applicants ───────────────────────────────────────────

BROADCAST_CONFIRMATION = "send"


@explorer_applications_bp.route("/broadcast", methods=["GET"])
@require_explorer_admin
def broadcast_preview():
    """Groups with how many people each would reach, plus recent messages."""
    from services import explorer_broadcast as broadcast

    groups = [
        {"value": key, "label": label, **broadcast.summarize(broadcast.recipients(key))}
        for key, label in broadcast.AUDIENCES.items()
    ]
    return jsonify({"success": True, "groups": groups, "sent": broadcast.sent_log()}), 200


@explorer_applications_bp.route("/broadcast", methods=["POST"])
@require_explorer_admin
def broadcast_send():
    """Send one message to a group of applicants (DM, email, site notification)."""
    from services import explorer_broadcast as broadcast

    data = request.get_json(silent=True) or {}
    if _clean(data.get("confirm")).lower() != BROADCAST_CONFIRMATION:
        return jsonify({"success": False, "error": f"Type '{BROADCAST_CONFIRMATION}' to confirm."}), 400
    audience = _clean(data.get("audience"))
    if audience not in broadcast.AUDIENCES:
        return jsonify({"success": False, "error": "Pick who gets the message."}), 400
    subject = _clean(data.get("subject"))
    body = str(data.get("body") or "").strip()
    error = broadcast.validate(subject, body)
    if error:
        return jsonify({"success": False, "error": error}), 400

    result = broadcast.send(audience, subject, body, _admin_name())
    return jsonify({"success": True, "sent": result}), 200


@explorer_applications_bp.route("/messages", methods=["GET"])
@require_explorer_admin
def get_decision_messages():
    """The approved/rejected messages Publish sends by Discord DM and email."""
    return jsonify({
        "success": True,
        "messages": get_messages(),
        "defaults": DEFAULT_MESSAGES,
        "placeholders": list(PLACEHOLDERS),
    }), 200


@explorer_applications_bp.route("/messages", methods=["PUT"])
@require_explorer_admin
def put_decision_messages():
    """Save the approved/rejected messages."""
    data = request.get_json(silent=True) or {}
    messages, error = save_messages(data)
    if error:
        return jsonify({"success": False, "error": error}), 400
    _, admin_name = _current_user()
    logger.info("Explorer decision messages updated by %s", admin_name)
    return jsonify({"success": True, "messages": messages}), 200


@explorer_applications_bp.route("/<int:application_id>/comments", methods=["POST"])
@require_explorer_admin
def add_comment(application_id):
    """Leave a note on an application for the other Explorer admins."""
    repo = ExplorerApplicationRepository()
    if not repo.get_application(application_id):
        return jsonify({"success": False, "error": "Application not found"}), 404

    body = _clean((request.get_json(silent=True) or {}).get("body"))
    if not body:
        return jsonify({"success": False, "error": "Comment body is required"}), 400

    author_id, author_name = _current_user()
    repo.add_comment(application_id, author_id, author_name, body)
    return jsonify({"success": True, "comments": repo.get_comments(application_id)}), 201


@explorer_applications_bp.route("/candidates", methods=["POST"])
@require_explorer_admin
def add_candidate():
    """Add a prospective Navigator by Discord handle before they've applied.

    These rows carry no discord_user_id, so the person can still submit a real
    application later without colliding with the placeholder.
    """
    data = request.get_json(silent=True) or {}
    fields = _collect_fields(data)

    if not fields.get("discord_handle") and not fields.get("first_name"):
        return jsonify({
            "success": False,
            "error": "A Discord handle or a first name is required",
        }), 400

    _, admin_name = _current_user()
    repo = ExplorerApplicationRepository()
    already = repo.get_by_handle(fields.get("discord_handle"))
    if already:
        who = already.get("discord_handle") or already.get("first_name")
        return jsonify({
            "success": False,
            "error": f"{who} is already on the board (application #{already['id']})."
                     " Open that one instead of adding a second.",
            "application_id": already["id"],
        }), 409

    application_id = repo.create_application(
        None, fields, source="admin_added", created_by=admin_name
    )
    _sync_dates(repo, application_id, None)

    if fields.get("city") or fields.get("state") or fields.get("store_address"):
        _geocode_in_background(application_id)

    return jsonify({"success": True, "application_id": application_id}), 201


@explorer_applications_bp.route("/<int:application_id>", methods=["DELETE"])
@require_explorer_admin
def delete_application(application_id):
    """Remove an application or candidate row."""
    if not ExplorerApplicationRepository().delete_application(application_id):
        return jsonify({"success": False, "error": "Application not found"}), 404
    return jsonify({"success": True}), 200


@explorer_applications_bp.route("/<int:application_id>/geocode", methods=["POST"])
@require_explorer_admin
def regeocode(application_id):
    """Re-place an application's pin: on the store if we know where it is,
    else the town.

    Runs inline so the admin sees the outcome immediately.
    """
    repo = ExplorerApplicationRepository()
    application = repo.get_application(application_id)
    if not application:
        return jsonify({"success": False, "error": "Application not found"}), 404

    coords, source = place_pin(application_id)
    if not coords:
        return jsonify({
            "success": False,
            "error": "Could not find that location. Check the city and state.",
        }), 404

    return jsonify({
        "success": True, "latitude": coords[0], "longitude": coords[1],
        "pin_source": source,
    }), 200


@explorer_applications_bp.route("/<int:application_id>/lgs-attendance", methods=["POST"])
@require_explorer_admin
def refresh_lgs_attendance(application_id):
    """Re-check the applicant's store on sorcerytcg.com. Runs inline so the
    admin sees the result straight away."""
    from services.lgs_attendance import lookup_attendance

    repo = ExplorerApplicationRepository()
    application = repo.get_application(application_id)
    if not application:
        return jsonify({"success": False, "error": "Application not found"}), 404

    summary = lookup_attendance(application_id, application.get("lgs_url"))
    if summary is None:
        return jsonify({
            "success": False,
            "error": "This applicant did not give a sorcerytcg.com store link.",
        }), 400

    return jsonify({"success": True, "application": repo.get_application(application_id)}), 200


CSV_COLUMNS = (
    "id", "status", "source", "first_name", "last_name", "discord_handle", "email",
    "city", "state", "country", "lgs_name", "store_address", "lgs_address",
    "lgs_url", "lgs_confirmed",
    "expected_attendance", "proposed_dates", "proposed_dates_notes", "events_run_count", "avg_headcount",
    "events_run", "motivation", "reference_contact", "anything_else", "referral",
    "lgs_store_name", "lgs_median_players", "lgs_event_count", "lgs_activity_score",
    "vote_count", "avg_enthusiasm", "avg_track_record", "avg_local_activity",
    "average_score", "submitted_at",
)


@explorer_applications_bp.route("/export.csv", methods=["GET"])
@require_explorer_admin
def export_csv():
    """Download every application with its scores as CSV."""
    applications = ExplorerApplicationRepository().list_applications()

    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for application in applications:
        writer.writerow({key: application.get(key, "") for key in CSV_COLUMNS})

    return Response(
        buffer.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=explorer-applications.csv"},
    )


# ── Navigator event fees ($10 per player, services/explorer_fees.py) ─────────

def _own_approved_application(application_id: int):
    user_id, _ = _current_user()
    application = ExplorerApplicationRepository().get_application(application_id)
    if not application or str(application.get("discord_user_id") or "") != user_id:
        return None
    return application


@explorer_applications_bp.route("/mine/<int:application_id>/fee", methods=["GET"])
@require_auth
def my_event_fee(application_id):
    """The Navigator's own event fee. ?session_id= after Stripe Checkout
    asks Stripe straight away instead of waiting for the webhook."""
    from services import explorer_fees

    if not _own_approved_application(application_id):
        return jsonify({"success": False, "error": "Application not found"}), 404
    session_id = (request.args.get("session_id") or "").strip()
    if session_id:
        explorer_fees.check_session(application_id, session_id[:255])
    row = explorer_fees.fee_for(application_id)
    return jsonify({"success": True, "fee": explorer_fees.navigator_view(row)}), 200


@explorer_applications_bp.route("/mine/<int:application_id>/fee/checkout", methods=["POST"])
@require_auth
def pay_my_event_fee(application_id):
    """Start Stripe Checkout for the fee. The amount comes from the imported
    results, never from the browser."""
    from services import explorer_fees

    if not _own_approved_application(application_id):
        return jsonify({"success": False, "error": "Application not found"}), 404
    row = explorer_fees.fee_for(application_id)
    if not row:
        return jsonify({
            "success": False,
            "error": "Your fee shows here once your event's results are in.",
        }), 409
    try:
        url = explorer_fees.start_checkout(row)
    except LookupError as e:
        return jsonify({"success": False, "error": str(e)}), 503
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 409
    except Exception:
        logger.exception("Explorer fee checkout failed for application %s", application_id)
        return jsonify({"success": False, "error": "Couldn't reach Stripe. Try again in a minute."}), 502
    return jsonify({"success": True, "url": url}), 200


def _admin_fee_view(row: dict) -> dict:
    view = {k: v for k, v in row.items() if k not in ("email", "stripe_session_id")}
    view["has_stripe_payment"] = bool(row.get("stripe_session_id"))
    return view


@explorer_applications_bp.route("/fees", methods=["GET"])
@require_explorer_admin
def list_event_fees():
    """Every Navigator fee that is due or paid, plus who checks Stripe."""
    from repositories.explorer import ExplorerRepository
    from services import explorer_fees

    admins = [
        {"discord_user_id": str(a.get("discord_user_id")), "display_name": a.get("display_name")}
        for a in ExplorerRepository().get_explorer_admins()
    ]
    return jsonify({
        "success": True,
        "fees": [_admin_fee_view(r) for r in explorer_fees.fee_rows()],
        "admins": admins,
        "checkers": explorer_fees.chosen_checker_ids(),
        "per_player_cents": explorer_fees.FEE_PER_PLAYER_CENTS,
        "stripe_ready": explorer_fees.is_configured(),
    }), 200


@explorer_applications_bp.route("/fees/<int:application_id>/confirm", methods=["POST"])
@require_explorer_admin
def confirm_event_fee(application_id):
    """An admin checked Stripe (or took cash/check) and confirms the fee.
    {"undo": true} puts a fee confirmed by mistake back."""
    from services import explorer_fees

    data = request.get_json(silent=True) or {}
    _, username = _current_user()
    if data.get("undo"):
        changed = explorer_fees.undo_confirm(application_id)
    else:
        note = _clean(data.get("note"))[:300]
        fee = explorer_fees.fee_for(application_id)
        user_id, _ = _current_user()
        if fee and user_id and str(fee.get("discord_user_id") or "") == user_id:
            return jsonify({
                "success": False,
                "error": "You can't confirm your own fee. Ask another Explorer admin.",
            }), 403
        changed = explorer_fees.confirm(application_id, username or "admin", note)
    row = explorer_fees.fee_for(application_id)
    if not row:
        return jsonify({"success": False, "error": "No fee for that event"}), 404
    if not changed:
        return jsonify({"success": False, "error": "That fee already changed. Reload the page."}), 409
    logger.info("Explorer fee %s %s by %s", application_id,
                "unconfirmed" if data.get("undo") else "confirmed", username)
    return jsonify({"success": True, "fee": _admin_fee_view(row)}), 200


@explorer_applications_bp.route("/fees/checkers", methods=["PUT"])
@require_explorer_admin
def set_fee_checkers():
    """Which Explorer admins are DMed to check Stripe when a fee comes in."""
    from services import explorer_fees

    ids = (request.get_json(silent=True) or {}).get("checkers")
    if not isinstance(ids, list):
        return jsonify({"success": False, "error": "checkers must be a list"}), 400
    return jsonify({"success": True, "checkers": explorer_fees.set_checkers(ids[:50])}), 200
