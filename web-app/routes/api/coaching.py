"""Coaching sessions in the Summit Store (repositories/coaching.py).

Public:       a coaching listing's options and coaches (for the booking modal)
Coaches:      /coaching/me (sessions, earnings, Stripe payout setup),
              mark a session done
Store admins: Store Admin > Coaching (coaches, options, sessions, payouts,
              PSO's cut, monthly auto pay, CSV for the books)
PSO:          a private setup link (key in the URL) that opens Stripe sign-up
              for PSO's payout account

Booking itself goes through POST /api/store/checkout with one item:
{product_id, quantity: 1, option_ids, coach_id, note}.
"""

import csv
import hmac
import io
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone

import stripe
from flask import Blueprint, Response, jsonify, request, session

from repositories.coaching import (DEFAULT_PAYOUT_PERCENT, MAX_COACH_SERVICES,
                                   PARTNER_NAME, SUGGESTED_TAGS, CoachingRepository,
                                   coach_booking_state, coach_offers)
from repositories.store import StoreRepository
from utils.auth import require_auth
from utils.store_auth import is_store_admin, require_store_admin

logger = logging.getLogger(__name__)

coaching_bp = Blueprint("coaching", __name__)

STRIPE_ERROR = "Stripe didn't accept that. Try again in a minute."
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _stripe_error(e) -> str:
    """Stripe's own reason when it gave one (it never holds card or bank data)."""
    message = getattr(e, "user_message", None) or getattr(e, "_message", None) or ""
    return f"Stripe said: {message}" if message else STRIPE_ERROR


def _clean_email(raw) -> str | None:
    email = str(raw or "").strip()[:200]
    return email if EMAIL_RE.match(email) else None


def _profile_email(user_id: str) -> str:
    try:
        from repositories.user_profiles import UserProfileRepository
        profile = UserProfileRepository().get_by_user_id(str(user_id)) or {}
        return profile.get("email") or ""
    except Exception:
        return ""


def _store() -> StoreRepository:
    return StoreRepository()


def _repo() -> CoachingRepository:
    return CoachingRepository(_store())


def _payouts():
    from services.coaching_payouts import CoachPayoutService
    return CoachPayoutService(_repo().store)


def _actor() -> tuple[str, str]:
    return str(session.get("user_id", 0)), session.get("username", "API")


def _picture(user_id: str) -> str | None:
    try:
        from repositories.user_profiles import UserProfileRepository
        from routes.api.players import _profile_picture_url
        return _profile_picture_url(UserProfileRepository().get_by_user_id(str(user_id)))
    except Exception:
        return None


def _public_coach(coach: dict) -> dict:
    return {
        "id": coach["id"], "user_id": coach["user_id"],
        "display_name": coach["display_name"], "bio": coach.get("bio") or "",
        "option_ids": coach.get("option_ids"), "picture": _picture(coach["user_id"]),
        "availability": coach.get("availability") or "",
        "timezone": coach.get("timezone") or "",
        "tags": coach.get("tags") or [],
    }


SERVICE_KEYS = ("id", "name", "description", "price_cents", "is_active", "delivery",
                "turnaround_days", "duration_minutes", "questions", "avatars")
SERVICE_DETAIL_KEYS = ("delivery", "turnaround_days", "duration_minutes", "questions",
                       "avatars")


def _avatar_choices() -> list[str]:
    from services.event_avatar_badges import avatar_names
    try:
        return avatar_names()
    except Exception:
        logger.warning("avatar list failed", exc_info=True)
        from services.event_avatar_badges import KNOWN_AVATARS
        return list(KNOWN_AVATARS)


def _canon_avatars(data: dict) -> None:
    """Swap a service's "only these Avatars" list for the real Avatar names. Raises ValueError."""
    if not data.get("avatars"):
        return
    if not isinstance(data["avatars"], (list, tuple)):
        raise ValueError("Avatars must be a list")
    names = {n.lower(): n for n in _avatar_choices()}
    out = []
    for a in data["avatars"]:
        name = names.get(" ".join(str(a or "").split()).lower())
        if name is None:
            raise ValueError(f"{a} isn't an Avatar")
        out.append(name)
    data["avatars"] = out


def _session_done_notice(repo, s: dict) -> None:
    """Tell the bot a session is done: it DMs the buyer (link + rating buttons)
    and posts in the private channel."""
    import json as _json
    repo.store.enqueue_notification(
        s["order_id"], "coaching_done", s["buyer_user_id"],
        f"Coaching session {s['order_number']} done",
        _json.dumps({"session_id": s["id"]}))


def _session_view(s: dict, for_admin: bool = False) -> dict:
    keys = ["id", "order_number", "order_status", "status", "coach_id", "coach_name",
            "buyer_user_id", "buyer_username", "options", "buyer_note", "amount_cents",
            "coach_cents", "payout_percent", "channel_id", "created_at", "paid_at",
            "done_at", "paid_out_at", "refunded_at", "reversal_needed", "payout_id",
            "transfer_error", "answers", "delivery_url", "rating", "rating_comment"]
    if for_admin:
        keys += ["stripe_transfer_id", "partner_percent", "partner_cents",
                 "partner_transfer_id", "partner_paid_out_at", "partner_transfer_error"]
    return {k: s.get(k) for k in keys}


# ----------------------------------------------------------------------
# Public: the booking modal
# ----------------------------------------------------------------------

@coaching_bp.route("/store/coaching/<int:product_id>", methods=["GET"])
def coaching_listing(product_id: int):
    store = _store()
    product = store.get_product(product_id)
    if (not product or not store.is_coaching_product(product)
            or not product.get("is_active") or product.get("is_private")):
        return jsonify({"error": "Coaching listing not found"}), 404
    repo = CoachingRepository(store)
    options = repo.list_options(product_id)
    open_counts = repo.open_counts()
    ratings = repo.coach_ratings()
    coaches = []
    for coach in repo.list_coaches():
        offers = [o["id"] for o in options if coach_offers(coach, o)]
        if not offers:
            continue  # offers nothing on this listing
        coaches.append({**_public_coach(coach), "offers": offers,
                        "state": coach_booking_state(coach, open_counts.get(coach["id"], 0)),
                        "rating": ratings.get(coach["id"])})
    # Buyers pick the coach first, then see that coach's services
    offered_ids = {i for c in coaches for i in c["offers"]}
    return jsonify({
        "product": {"id": product["id"], "name": product["name"],
                    "description": product.get("description") or "",
                    "base_price_cents": product["price_cents"]},
        "options": [{k: o.get(k) for k in ("id", "name", "description", "price_cents",
                                            "coach_id", *SERVICE_DETAIL_KEYS)}
                    for o in options if o["id"] in offered_ids],
        "coaches": coaches,
    })


@coaching_bp.route("/coaching/coach-card/<user_id>", methods=["GET"])
def coach_card(user_id: str):
    """Profile marker: is this player a coach taking bookings, and where to book them."""
    store = _store()
    repo = CoachingRepository(store)
    coach = repo.get_coach_by_user(str(user_id)[:40])
    if coach is None or not coach["is_active"]:
        return jsonify({"coach": None})
    product = repo.coaching_listing_for_services()
    if (not product or not product.get("is_active") or product.get("is_private")):
        return jsonify({"coach": None})
    if not any(coach_offers(coach, o) for o in repo.list_options(product["id"])):
        return jsonify({"coach": None})
    if repo.booking_state(coach) != "open":
        return jsonify({"coach": None})  # paused or fully booked
    return jsonify({"coach": {"id": coach["id"], "display_name": coach["display_name"]},
                    "product_id": product["id"]})


# ----------------------------------------------------------------------
# Coaches
# ----------------------------------------------------------------------

def _my_coach() -> dict | None:
    return _repo().get_coach_by_user(str(session.get("user_id")))


@coaching_bp.route("/coaching/me", methods=["GET"])
@require_auth
def my_coaching():
    repo = _repo()
    coach = repo.get_coach_by_user(str(session.get("user_id")))
    if coach is None:
        return jsonify({"coach": None})
    totals = repo.coach_totals().get(coach["id"], {})
    owed = sum(s["coach_cents"] for s in repo.payable_sessions(coach_id=coach["id"]))
    listing = repo.coaching_listing_for_services()
    return jsonify({
        "coach": {
            "id": coach["id"], "display_name": coach["display_name"],
            "bio": coach.get("bio") or "", "payout_percent": coach["payout_percent"],
            "is_active": coach["is_active"],
            "has_stripe": bool(coach.get("stripe_account_id")),
            "payouts_enabled": coach["payouts_enabled"],
            "details_submitted": coach["details_submitted"],
            "email": _profile_email(coach["user_id"]),
            "availability": coach.get("availability") or "",
            "timezone": coach.get("timezone") or "",
            "bookings_paused": coach["bookings_paused"],
            "max_open": coach.get("max_open"),
            "tags": coach.get("tags") or [],
            "open_count": repo.open_counts().get(coach["id"], 0),
            "rating": repo.coach_ratings().get(coach["id"]),
        },
        "suggested_tags": list(SUGGESTED_TAGS),
        "totals": {
            "sessions": totals.get("sessions", 0),
            "earned_cents": totals.get("earned_cents") or 0,
            "paid_cents": totals.get("paid_cents") or 0,
            "unpaid_cents": totals.get("unpaid_cents") or 0,
            "ready_cents": owed,
        },
        "services": [{k: o.get(k) for k in SERVICE_KEYS}
                     for o in repo.coach_services(coach["id"])],
        "max_services": MAX_COACH_SERVICES,
        "avatar_choices": _avatar_choices(),
        "store_open": listing is not None,
        "store_live": bool(listing and listing.get("is_active") and not listing.get("is_private")),
        "hold_days": repo.hold_days(),
        "sessions": [_session_view(s) for s in repo.list_sessions(coach_id=coach["id"])
                     if s["status"] != "pending_payment" and s["status"] != "cancelled"],
        "payouts": [
            {k: p[k] for k in ("id", "created_at", "amount_cents", "sessions", "kind", "period")}
            for p in repo.list_payouts(coach_id=coach["id"]) if p["status"] in ("paid", "partial")
        ],
    })


@coaching_bp.route("/coaching/me/profile", methods=["PATCH"])
@require_auth
def update_my_coach_profile():
    """A coach sets their availability, time zone, tags, booking limit or pause."""
    coach = _my_coach()
    if coach is None or not coach["is_active"]:
        return jsonify({"error": "You're not a Summit coach"}), 403
    data = request.get_json(silent=True) or {}
    fields = {k: data[k] for k in ("availability", "timezone", "bookings_paused",
                                   "max_open", "tags") if k in data}
    repo = _repo()
    try:
        if not repo.update_coach(coach["id"], **fields):
            return jsonify({"error": "Nothing to change"}), 400
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    repo.store.log_action(coach["user_id"], coach["username"], "coach_profile_update",
                          f"coach={coach['id']} fields={sorted(fields)}")
    return jsonify({"success": True})


def _stripe_urls() -> tuple[str, str]:
    from services.store_checkout import _site_url
    return _site_url("/coaching?stripe=done"), _site_url("/coaching?stripe=refresh")


@coaching_bp.route("/coaching/me/services", methods=["POST"])
@require_auth
def add_my_service():
    """A coach adds one of their own services (name, description, price)."""
    coach = _my_coach()
    if coach is None or not coach["is_active"]:
        return jsonify({"error": "You're not a Summit coach"}), 403
    data = request.get_json(silent=True) or {}
    repo = _repo()
    try:
        _canon_avatars(data)
        option_id = repo.add_coach_service(
            coach["id"], data.get("name"), data.get("price_cents"),
            str(data.get("description") or ""),
            **{k: data[k] for k in SERVICE_DETAIL_KEYS if k in data})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    repo.store.log_action(coach["user_id"], coach["username"], "coach_service_add",
                          f"coach={coach['id']} option={option_id} "
                          f"price={data.get('price_cents')}")
    return jsonify({"id": option_id}), 201


@coaching_bp.route("/coaching/me/services/<int:option_id>", methods=["PATCH"])
@require_auth
def update_my_service(option_id: int):
    coach = _my_coach()
    if coach is None or not coach["is_active"]:
        return jsonify({"error": "You're not a Summit coach"}), 403
    data = request.get_json(silent=True) or {}
    repo = _repo()
    try:
        _canon_avatars(data)
        updated = repo.update_coach_service(coach["id"], option_id, **data)
    except LookupError as e:
        return jsonify({"error": str(e)}), 404
    except (TypeError, ValueError) as e:
        return jsonify({"error": str(e)}), 400
    if not updated:
        return jsonify({"error": "No valid fields to update"}), 400
    repo.store.log_action(coach["user_id"], coach["username"], "coach_service_update",
                          f"coach={coach['id']} option={option_id} "
                          f"fields={sorted(data.keys())}")
    return jsonify({"success": True})


@coaching_bp.route("/coaching/me/payouts/onboard", methods=["POST"])
@require_auth
def my_payout_onboarding():
    coach = _my_coach()
    if coach is None:
        return jsonify({"error": "You're not a Summit coach"}), 403
    service = _payouts()
    if not service.is_configured():
        return jsonify({"error": "Payments are not configured"}), 503
    data = request.get_json(silent=True) or {}
    email = ""
    if not coach.get("stripe_account_id"):
        email = _clean_email(data.get("email") or _profile_email(coach["user_id"]))
        if not email:
            return jsonify({"error": "Enter the email Stripe should use for you",
                            "needs_email": True}), 400
    return_url, refresh_url = _stripe_urls()
    try:
        url = service.onboarding_link(coach, return_url, refresh_url, email=email)
    except ValueError as e:
        return jsonify({"error": str(e), "needs_email": True}), 400
    except stripe.StripeError as e:
        logger.exception(f"Coach onboarding link failed for coach {coach['id']}")
        return jsonify({"error": _stripe_error(e)}), 502
    return jsonify({"url": url})


@coaching_bp.route("/coaching/me/payouts/refresh", methods=["POST"])
@require_auth
def my_payout_refresh():
    coach = _my_coach()
    if coach is None:
        return jsonify({"error": "You're not a Summit coach"}), 403
    try:
        ready = _payouts().refresh_account(coach)
    except stripe.StripeError as e:
        logger.exception(f"Coach account refresh failed for coach {coach['id']}")
        return jsonify({"error": _stripe_error(e)}), 502
    return jsonify({"payouts_enabled": ready})


@coaching_bp.route("/coaching/me/payouts/dashboard", methods=["POST"])
@require_auth
def my_payout_dashboard():
    coach = _my_coach()
    if coach is None or not coach.get("stripe_account_id"):
        return jsonify({"error": "Set up payouts first"}), 400
    try:
        url = _payouts().dashboard_link(coach)
    except stripe.StripeError as e:
        logger.exception(f"Coach dashboard link failed for coach {coach['id']}")
        return jsonify({"error": _stripe_error(e)}), 502
    return jsonify({"url": url})


@coaching_bp.route("/coaching/sessions/<int:session_id>/done", methods=["POST"])
@require_auth
def mark_my_session_done(session_id: int):
    repo = _repo()
    s = repo.get_session(session_id)
    user_id = str(session.get("user_id"))
    if s is None or (s["coach_user_id"] != user_id and not is_store_admin()):
        return jsonify({"error": "Session not found"}), 404
    data = request.get_json(silent=True) or {}
    try:
        done = repo.mark_session_done(session_id, user_id, data.get("delivery_url"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    if not done:
        return jsonify({"error": "Only paid sessions that aren't done yet can be marked done"}), 409
    _session_done_notice(repo, s)
    repo.store.log_action(user_id, session.get("username", ""), "coaching_session_done",
                          f"session={session_id}")
    return jsonify({"success": True})


@coaching_bp.route("/coaching/sessions/<int:session_id>/rate", methods=["POST"])
@require_auth
def rate_my_session(session_id: int):
    """The buyer rates their coach after the session is done."""
    repo = _repo()
    data = request.get_json(silent=True) or {}
    comment = data.get("comment")
    try:
        ok = repo.rate_session(session_id, str(session.get("user_id")), data.get("rating"),
                               None if comment is None else str(comment))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    if not ok:
        return jsonify({"error": "You can rate a session once your coach marks it done"}), 404
    return jsonify({"success": True})


# ----------------------------------------------------------------------
# Store Admin > Coaching
# ----------------------------------------------------------------------

@coaching_bp.route("/store/admin/coaching/setup", methods=["POST"])
@require_store_admin
def admin_setup_coaching():
    """Set coaching up in one click: makes the listing the Coaching tab books
    against. It starts HIDDEN from players (no Coaching tab, no "new in the
    store" dot) so coaches can add services first; Go live shows it."""
    repo = _repo()
    existing = repo.coaching_listing_for_services()
    if existing is not None:
        if not existing.get("is_active"):
            repo.store.update_product(existing["id"], is_active=True)
        return jsonify({"product_id": existing["id"], "created": False})
    product_id = repo.store.create_product(
        sku="SUMMIT-COACHING", name="Summit Coaching", price_cents=0,
        stock_quantity=1_000_000, product_type="coaching",
        description="One-on-one help from a Summit coach.")
    repo.store.set_private(product_id, True)
    actor_id, actor_name = _actor()
    repo.store.log_action(actor_id, actor_name, "coaching_setup", f"product={product_id}")
    return jsonify({"product_id": product_id, "created": True}), 201


@coaching_bp.route("/store/admin/coaching/live", methods=["POST"])
@require_store_admin
def admin_coaching_live():
    """Show coaching to players ({"live": true}) or hide it again."""
    repo = _repo()
    product = repo.coaching_listing_for_services()
    if product is None:
        return jsonify({"error": "Set coaching up first"}), 404
    live = bool((request.get_json(silent=True) or {}).get("live"))
    if live and not product.get("is_active"):
        repo.store.update_product(product["id"], is_active=True)
    was_live = product.get("is_active") and not product.get("is_private")
    repo.store.set_private(product["id"], not live)
    if live and not was_live and not repo.get_setting("live_at"):
        # First Go live: this is when the Store menu dot / "What's new" fires
        repo.set_setting("live_at", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))
    actor_id, actor_name = _actor()
    repo.store.log_action(actor_id, actor_name, "coaching_live" if live else "coaching_hidden",
                          f"product={product['id']}")
    return jsonify({"product_id": product["id"], "live": live})


@coaching_bp.route("/store/admin/coaching", methods=["GET"])
@require_store_admin
def admin_coaching():
    repo = _repo()
    store = repo.store
    products = [p for p in store.list_products(include_inactive=True)
                if store.is_coaching_product(p)]
    totals = repo.coach_totals()
    owed = {row["coach_id"]: row for row in _payouts().owed()}
    coach_names = {c["id"]: c["display_name"]
                   for c in repo.list_coaches(include_inactive=True)}
    coaches = []
    for c in repo.list_coaches(include_inactive=True):
        t = totals.get(c["id"], {})
        coaches.append({
            **{k: c.get(k) for k in ("id", "user_id", "username", "display_name", "bio",
                                     "payout_percent", "option_ids", "is_active",
                                     "payouts_enabled", "details_submitted", "created_at",
                                     "availability", "timezone", "bookings_paused",
                                     "max_open", "tags")},
            "has_stripe": bool(c.get("stripe_account_id")),
            "picture": _picture(c["user_id"]),
            "sessions": t.get("sessions", 0),
            "open_sessions": t.get("open_sessions", 0),
            "earned_cents": t.get("earned_cents") or 0,
            "paid_cents": t.get("paid_cents") or 0,
            "ready_cents": owed.get(c["id"], {}).get("amount_cents", 0),
            "ready_sessions": owed.get(c["id"], {}).get("sessions", 0),
        })
    from services.coaching_payouts import CoachPayoutService
    partner_account = repo.partner_account()
    partner_owed = _payouts().partner_owed()
    return jsonify({
        "partner": {
            "name": PARTNER_NAME,
            "percent": repo.partner_percent(),
            "has_stripe": bool(partner_account["stripe_account_id"]),
            "payouts_enabled": partner_account["payouts_enabled"],
            "details_submitted": partner_account["details_submitted"],
            "has_setup_link": bool(repo.get_setting("partner_setup_key")),
            "ready_cents": partner_owed["amount_cents"],
            "ready_sessions": partner_owed["sessions"],
        },
        "split": repo.split_totals(),
        "default_coach_percent": DEFAULT_PAYOUT_PERCENT,
        "products": [{
            "id": p["id"], "name": p["name"], "price_cents": p["price_cents"],
            "is_active": bool(p["is_active"]),
            "is_private": bool(p.get("is_private")),
            "options": [{**o, "coach_name": coach_names.get(o.get("coach_id"))}
                        for o in repo.list_options(p["id"], include_inactive=True)],
        } for p in products],
        "coaches": coaches,
        "sessions": [_session_view(s, True) for s in repo.list_sessions(limit=300)
                     if s["status"] != "pending_payment"],
        "payouts": repo.list_payouts(),
        "settings": {
            "auto_payouts": repo.auto_payouts_on(),
            "hold_days": repo.hold_days(),
            "last_auto_period": repo.get_setting("last_auto_period"),
        },
        "stripe_configured": CoachPayoutService.is_configured(),
    })


@coaching_bp.route("/store/admin/coaching/stats", methods=["GET"])
@require_store_admin
def admin_coaching_stats():
    """Coaching stats card: bookings, buyers, ratings, turnaround, page views.

    ?days=30|90|365|0 (0 = all time). Counts only.
    """
    try:
        days = int(request.args.get("days", 30))
    except ValueError:
        days = 30
    if days not in (0, 7, 30, 90, 365):
        days = 30
    since = None
    if days:
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    data = _repo().stats(since)

    # Page views (once per visitor per day) for the same window
    views = {"store_tab": 0, "apply": 0, "coach_links": {}, "since": None}
    try:
        from repositories.item_views import ItemViewsRepository

        summary = ItemViewsRepository().summary(days or None, kinds=("coaching",))["coaching"]
        items = summary["items"]
        views["store_tab"] = items.get("store_tab", 0)
        views["apply"] = items.get("apply", 0)
        views["coach_links"] = {int(k[6:]): v for k, v in items.items()
                                if k.startswith("coach-") and k[6:].isdigit()}
        views["since"] = summary["since"]
    except Exception as e:
        logger.warning("Coaching stats: could not read view counts: %s", e)
    # Active coaches with nothing booked yet still get a row
    listed = {c["coach_id"] for c in data["coaches"]}
    empty = {k: None if k.startswith("avg_turnaround") or k == "avg_rating" else 0
             for k in data["totals"]}
    for coach in _repo().list_coaches():
        if coach["id"] not in listed:
            data["coaches"].append({"coach_id": coach["id"], "name": coach["display_name"], **empty})
    for c in data["coaches"]:
        c["link_views"] = views["coach_links"].get(c["coach_id"], 0)
    views["coach_links"] = sum(views["coach_links"].values())
    data["views"] = views
    data["days"] = days
    return jsonify(data)


def _int_or_400(value, name: str):
    try:
        return int(value), None
    except (TypeError, ValueError):
        return None, (jsonify({"error": f"{name} must be a whole number"}), 400)


@coaching_bp.route("/store/admin/coaching/options", methods=["POST"])
@require_store_admin
def admin_create_option():
    data = request.get_json(silent=True) or {}
    product_id, err = _int_or_400(data.get("product_id"), "product_id")
    if err:
        return err
    price, err = _int_or_400(data.get("price_cents"), "price_cents")
    if err:
        return err
    repo = _repo()
    try:
        option_id = repo.create_option(product_id, data.get("name"), price,
                                       data.get("description") or "")
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    actor_id, actor_name = _actor()
    repo.store.log_action(actor_id, actor_name, "coaching_option_create",
                          f"id={option_id} product={product_id} price={price}")
    return jsonify({"id": option_id}), 201


@coaching_bp.route("/store/admin/coaching/options/<int:option_id>", methods=["PATCH"])
@require_store_admin
def admin_update_option(option_id: int):
    data = request.get_json(silent=True) or {}
    repo = _repo()
    if repo.get_option(option_id) is None:
        return jsonify({"error": "Option not found"}), 404
    try:
        updated = repo.update_option(option_id, **data)
    except (TypeError, ValueError) as e:
        return jsonify({"error": str(e)}), 400
    if not updated:
        return jsonify({"error": "No valid fields to update"}), 400
    actor_id, actor_name = _actor()
    repo.store.log_action(actor_id, actor_name, "coaching_option_update",
                          f"id={option_id} fields={sorted(data.keys())}")
    return jsonify({"success": True})


@coaching_bp.route("/store/admin/coaching/coaches", methods=["POST"])
@require_store_admin
def admin_add_coach():
    data = request.get_json(silent=True) or {}
    user_id = str(data.get("user_id") or "").strip()
    if not user_id.isdigit():
        return jsonify({"error": "Coaches need a Discord account"}), 400
    repo = _repo()
    actor_id, actor_name = _actor()
    is_new = repo.get_coach_by_user(user_id) is None  # deleted coaches count as new
    try:
        coach = repo.add_coach(
            user_id, str(data.get("username") or "").strip(),
            display_name=str(data.get("display_name") or ""),
            bio=str(data.get("bio") or ""),
            payout_percent=data.get("payout_percent", DEFAULT_PAYOUT_PERCENT),
            added_by=actor_id,
        )
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    repo.store.log_action(actor_id, actor_name, "coach_add",
                          f"coach={coach['id']} user={user_id}")
    if is_new:
        try:
            from services.coaching import notify_coach_added
            notify_coach_added(repo.store, coach)
        except Exception:
            logger.exception(f"Coach welcome DM failed for {user_id}")
    return jsonify({"id": coach["id"]}), 201


@coaching_bp.route("/store/admin/coaching/coaches/<int:coach_id>", methods=["PATCH"])
@require_store_admin
def admin_update_coach(coach_id: int):
    data = request.get_json(silent=True) or {}
    repo = _repo()
    if repo.get_coach(coach_id) is None:
        return jsonify({"error": "Coach not found"}), 404
    try:
        updated = repo.update_coach(coach_id, **data)
    except (TypeError, ValueError) as e:
        return jsonify({"error": str(e)}), 400
    if not updated:
        return jsonify({"error": "No valid fields to update"}), 400
    actor_id, actor_name = _actor()
    repo.store.log_action(actor_id, actor_name, "coach_update",
                          f"coach={coach_id} fields={sorted(data.keys())}")
    return jsonify({"success": True})


@coaching_bp.route("/store/admin/coaching/coaches/<int:coach_id>", methods=["DELETE"])
@require_store_admin
def admin_delete_coach(coach_id: int):
    """Delete a past coach's account (records of their sessions stay)."""
    repo = _repo()
    coach = repo.get_coach(coach_id)
    if coach is None or coach.get("deleted_at"):
        return jsonify({"error": "Coach not found"}), 404
    actor_id, actor_name = _actor()
    try:
        repo.delete_coach(coach_id, actor_id)
    except LookupError:
        return jsonify({"error": "Coach not found"}), 404
    except ValueError as e:
        return jsonify({"error": str(e)}), 409
    repo.store.log_action(actor_id, actor_name, "coach_delete",
                          f"coach={coach_id} user={coach['user_id']} "
                          f"stripe={coach.get('stripe_account_id') or '-'}")
    return jsonify({"success": True})


@coaching_bp.route("/store/admin/coaching/coaches/<int:coach_id>/pay", methods=["POST"])
@require_store_admin
def admin_pay_coach(coach_id: int):
    data = request.get_json(silent=True) or {}
    service = _payouts()
    if not service.is_configured():
        return jsonify({"error": "Payments are not configured"}), 503
    actor_id, actor_name = _actor()
    try:
        result = service.pay_coach(coach_id, actor_name or actor_id, "manual",
                                   note=str(data.get("note") or ""))
    except ValueError as e:
        return jsonify({"error": str(e)}), 409
    return jsonify(result), 200 if result["sessions"] else 502


@coaching_bp.route("/store/admin/coaching/coaches/<int:coach_id>/refresh", methods=["POST"])
@require_store_admin
def admin_refresh_coach(coach_id: int):
    repo = _repo()
    coach = repo.get_coach(coach_id)
    if coach is None:
        return jsonify({"error": "Coach not found"}), 404
    try:
        ready = _payouts().refresh_account(coach)
    except stripe.StripeError as e:
        logger.exception(f"Coach account refresh failed for coach {coach_id}")
        return jsonify({"error": _stripe_error(e)}), 502
    return jsonify({"payouts_enabled": ready})


@coaching_bp.route("/store/admin/coaching/sessions/<int:session_id>/<action>",
                   methods=["POST"])
@require_store_admin
def admin_session_action(session_id: int, action: str):
    repo = _repo()
    if repo.get_session(session_id) is None:
        return jsonify({"error": "Session not found"}), 404
    actor_id, actor_name = _actor()
    if action == "done":
        ok = repo.mark_session_done(session_id, actor_id)
        error = "Only paid sessions that aren't done yet can be marked done"
        if ok:
            _session_done_notice(repo, repo.get_session(session_id))
    elif action == "reopen":
        ok = repo.reopen_session(session_id)
        error = "Only done sessions that haven't been paid out can be reopened"
    elif action == "reverse":
        try:
            _payouts().reverse_session(session_id, actor_name or actor_id)
            ok, error = True, ""
        except ValueError as e:
            ok, error = False, str(e)
        except stripe.StripeError as e:
            logger.exception(f"Coach transfer reversal failed for session {session_id}")
            ok, error = False, getattr(e, "user_message", None) or STRIPE_ERROR
    elif action == "reversal-handled":
        # Sorted out another way (e.g. the coach paid it back)
        ok = repo.clear_reversal_flag(session_id)
        error = "That session doesn't need a reversal"
    else:
        return jsonify({"error": "Unknown action"}), 404
    if not ok:
        return jsonify({"error": error}), 409
    repo.store.log_action(actor_id, actor_name, f"coaching_session_{action}",
                          f"session={session_id}")
    return jsonify({"success": True})


@coaching_bp.route("/store/admin/coaching/settings", methods=["PUT"])
@require_store_admin
def admin_coaching_settings():
    data = request.get_json(silent=True) or {}
    repo = _repo()
    if "auto_payouts" in data:
        repo.set_setting("auto_payouts", "1" if data["auto_payouts"] else "0")
        if data["auto_payouts"] and repo.get_setting("last_auto_period") is None:
            # Turning it on mid-month doesn't pay out today; the first run is
            # on the 1st of next month
            repo.set_setting("last_auto_period",
                             datetime.now(timezone.utc).strftime("%Y-%m"))
    if "partner_percent" in data:
        try:
            repo.set_partner_percent(data["partner_percent"])
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
    if "hold_days" in data:
        days, err = _int_or_400(data["hold_days"], "hold_days")
        if err:
            return err
        if not 0 <= days <= 60:
            return jsonify({"error": "Hold days must be 0 to 60"}), 400
        repo.set_setting("hold_days", str(days))
    actor_id, actor_name = _actor()
    repo.store.log_action(actor_id, actor_name, "coaching_settings",
                          f"fields={sorted(data.keys())}")
    return jsonify({"auto_payouts": repo.auto_payouts_on(), "hold_days": repo.hold_days(),
                    "partner_percent": repo.partner_percent()})


# ----------------------------------------------------------------------
# PSO's cut (the partner)
# ----------------------------------------------------------------------

def _partner_setup_url(key: str) -> str:
    from services.store_checkout import _site_url
    return _site_url(f"/coaching/partner-setup?key={key}")


@coaching_bp.route("/store/admin/coaching/partner/setup-link", methods=["POST"])
@require_store_admin
def admin_partner_setup_link():
    """The private link to send PSO. new=true makes a new one (old one stops)."""
    data = request.get_json(silent=True) or {}
    repo = _repo()
    key = repo.get_setting("partner_setup_key")
    if not key or data.get("new"):
        key = secrets.token_urlsafe(24)
        repo.set_setting("partner_setup_key", key)
        actor_id, actor_name = _actor()
        repo.store.log_action(actor_id, actor_name, "partner_setup_link", "new link")
    return jsonify({"url": _partner_setup_url(key)})


@coaching_bp.route("/coaching/partner-setup", methods=["POST"])
def partner_setup():
    """PSO opens its setup link: send it on to Stripe sign-up (key checked)."""
    data = request.get_json(silent=True) or {}
    repo = _repo()
    key = repo.get_setting("partner_setup_key") or ""
    given = str(data.get("key") or "")
    if not key or not given or not hmac.compare_digest(key, given):
        return jsonify({"error": "This setup link isn't valid. Ask Sorcerers Summit "
                                 "for a new one."}), 403
    service = _payouts()
    if not service.is_configured():
        return jsonify({"error": "Payments are not configured"}), 503
    account = repo.partner_account()
    if data.get("check"):
        # Back from Stripe: read where sign-up stands
        ready = False
        if account["stripe_account_id"]:
            try:
                ready = service.refresh_partner()
            except stripe.StripeError:
                logger.exception("Partner account refresh failed")
        return jsonify({"name": PARTNER_NAME, "payouts_enabled": ready,
                        "has_stripe": bool(account["stripe_account_id"])})
    email = ""
    if not account["stripe_account_id"]:
        email = _clean_email(data.get("email"))
        if not email:
            return jsonify({"error": "Enter the email Stripe should use for your company",
                            "needs_email": True}), 400
    url = _partner_setup_url(key)
    try:
        link = service.partner_onboarding_link(url + "&stripe=done", url, email=email)
    except stripe.StripeError as e:
        logger.exception("Partner onboarding link failed")
        return jsonify({"error": _stripe_error(e)}), 502
    return jsonify({"url": link, "name": PARTNER_NAME})


@coaching_bp.route("/store/admin/coaching/partner/refresh", methods=["POST"])
@require_store_admin
def admin_refresh_partner():
    try:
        ready = _payouts().refresh_partner()
    except stripe.StripeError as e:
        logger.exception("Partner account refresh failed")
        return jsonify({"error": _stripe_error(e)}), 502
    return jsonify({"payouts_enabled": ready})


@coaching_bp.route("/store/admin/coaching/partner/pay", methods=["POST"])
@require_store_admin
def admin_pay_partner():
    data = request.get_json(silent=True) or {}
    service = _payouts()
    actor_id, actor_name = _actor()
    note = str(data.get("note") or "")
    try:
        if data.get("outside"):
            # Paid another way (bank transfer, invoice): just record it
            result = service.record_partner_paid_outside(actor_name or actor_id, note)
        else:
            if not service.is_configured():
                return jsonify({"error": "Payments are not configured"}), 503
            result = service.pay_partner(actor_name or actor_id, "manual", note=note)
    except ValueError as e:
        return jsonify({"error": str(e)}), 409
    return jsonify(result), 200 if result["sessions"] else 502


@coaching_bp.route("/store/admin/coaching/payouts.csv", methods=["GET"])
@require_store_admin
def admin_coaching_payouts_csv():
    year = request.args.get("year", type=int)
    rows = _repo().payout_rows_for_export(year)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Paid out (UTC)", "Coach", "Coach Discord ID", "Order", "Buyer",
                     "Options", "Sale", "Coach %", "Paid to coach", "Stripe transfer",
                     "Payout", "Run", "Month", f"{PARTNER_NAME} %",
                     f"{PARTNER_NAME} cut", f"{PARTNER_NAME} paid (UTC)",
                     f"{PARTNER_NAME} transfer", "Summit keeps",
                     "Refunded after payout"])
    for r in rows:
        writer.writerow([
            r["paid_out_at"] or "", r["coach_name"], r["coach_user_id"], r["order_number"],
            r["buyer_username"], r["options"], f"{r['amount_cents'] / 100:.2f}",
            r["payout_percent"], f"{r['coach_cents'] / 100:.2f}", r["stripe_transfer_id"] or "",
            r["payout_id"], r["kind"] or "", r["period"] or "",
            r["partner_percent"], f"{r['partner_cents'] / 100:.2f}",
            r["partner_paid_out_at"] or "", r["partner_transfer_id"] or "",
            f"{(r['amount_cents'] - r['coach_cents'] - r['partner_cents']) / 100:.2f}",
            "yes" if r["reversal_needed"] else "",
        ])
    name = f"coach-payouts-{year or 'all'}.csv"
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={name}"})
