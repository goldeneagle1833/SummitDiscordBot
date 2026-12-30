"""Invited sellers in the Summit Store (repositories/sellers.py).

Store admins: Store Admin > Sellers (invite links, each seller's Summit cut,
              sales, payouts, Pay now, Reverse, automatic payouts)
Sellers:      /sell (accept an invite, set up Stripe payouts, see what
              they've earned). Listings and orders are in Store Admin, like
              any storefront they manage.
"""

import logging
import re

import stripe
from flask import Blueprint, jsonify, request, session

from repositories.sellers import MAX_HOLD_DAYS, SellerRepository, clean_percent
from repositories.store import StoreRepository
from utils.auth import require_auth
from utils.store_auth import require_store_admin

logger = logging.getLogger(__name__)

sellers_bp = Blueprint("sellers", __name__)

STRIPE_ERROR = "Stripe didn't accept that. Try again in a minute."
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

SALE_KEYS = ("id", "order_id", "order_number", "order_status", "buyer_username",
             "items_cents", "shipping_cents", "summit_percent", "summit_cents",
             "seller_cents", "status", "transfer_error", "reversal_needed",
             "paid_at", "shipped_at", "paid_out_at", "refunded_at", "payable_from",
             "storefront_id", "storefront_name")
SELLER_KEYS = ("id", "slug", "name", "is_active", "summit_percent",
               "seller_payouts_enabled", "seller_details_submitted", "owed_cents",
               "payable_cents", "paid_cents", "summit_cents", "sales",
               "reversals_needed", "active_listings", "team")


def _store() -> StoreRepository:
    return StoreRepository()


def _repo() -> SellerRepository:
    return SellerRepository(_store())


def _payouts():
    from services.seller_payouts import SellerPayoutService
    return SellerPayoutService(_store())


def _actor() -> tuple[str, str]:
    return str(session.get("user_id", 0)), session.get("username", "API")


def _stripe_error(e) -> str:
    message = getattr(e, "user_message", None) or getattr(e, "_message", None) or ""
    return f"Stripe said: {message}" if message else STRIPE_ERROR


def _seller_out(s: dict) -> dict:
    out = {k: s.get(k) for k in SELLER_KEYS}
    out["has_payout_account"] = bool(s.get("seller_account_id"))
    return out


def _sale_out(s: dict) -> dict:
    return {k: s.get(k) for k in SALE_KEYS}


def _invite_out(i: dict) -> dict:
    from services.sellers import invite_url
    keys = ("id", "store_name", "summit_percent", "note", "invited_user_id",
            "invited_username", "status", "storefront_id", "accepted_at",
            "created_at", "expires_at")
    out = {k: i.get(k) for k in keys}
    out["url"] = invite_url(i["token"]) if i["status"] == "open" else None
    return out


# ----------------------------------------------------------------------
# Store admins
# ----------------------------------------------------------------------

@sellers_bp.route("/store/admin/sellers", methods=["GET"])
@require_store_admin
def admin_sellers():
    repo = _repo()
    try:
        from services.sellers import backfill_missing_sales
        backfill_missing_sales(repo.store)
    except Exception:
        logger.exception("Seller sale backfill failed")
    return jsonify({
        "settings": repo.settings(),
        "sellers": [_seller_out(s) for s in repo.list_sellers()],
        "invites": [_invite_out(i) for i in repo.list_invites()],
        "sales": [_sale_out(s) for s in repo.list_sales(limit=200)],
        "payouts": repo.list_payouts(limit=50),
        "stripe_configured": _payouts().is_configured(),
    })


@sellers_bp.route("/store/admin/sellers/invites", methods=["POST"])
@require_store_admin
def admin_create_invite():
    data = request.get_json(silent=True) or {}
    repo = _repo()
    percent = data.get("summit_percent")
    if percent in (None, ""):
        percent = repo.settings()["default_percent"]
    actor_id, actor_name = _actor()
    try:
        invite = repo.create_invite(
            data.get("store_name"), percent, actor_id, note=data.get("note") or "",
            invited_user_id=(str(data["invited_user_id"])
                             if str(data.get("invited_user_id") or "").isdigit() else None),
            invited_username=str(data.get("invited_username") or "")[:100] or None,
        )
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    repo.store.log_action(actor_id, actor_name, "seller_invite",
                          f"invite={invite['id']} name={invite['store_name']} "
                          f"percent={invite['summit_percent']} "
                          f"for={invite['invited_user_id'] or 'anyone'}")
    try:
        from services.sellers import notify_invite
        notify_invite(repo.store, invite)
    except Exception:
        logger.exception(f"Seller invite DM failed for invite {invite['id']}")
    return jsonify(_invite_out(invite)), 201


@sellers_bp.route("/store/admin/sellers/invites/<int:invite_id>", methods=["DELETE"])
@require_store_admin
def admin_cancel_invite(invite_id: int):
    repo = _repo()
    if not repo.cancel_invite(invite_id):
        return jsonify({"error": "Only open invites can be cancelled"}), 409
    actor_id, actor_name = _actor()
    repo.store.log_action(actor_id, actor_name, "seller_invite_cancelled",
                          f"invite={invite_id}")
    return jsonify({"success": True})


@sellers_bp.route("/store/admin/sellers/settings", methods=["PUT"])
@require_store_admin
def admin_seller_settings():
    data = request.get_json(silent=True) or {}
    repo = _repo()
    if "auto_payouts" in data:
        repo.set_setting("auto_payouts", "1" if data["auto_payouts"] else "0")
    if "hold_days" in data:
        try:
            days = int(data["hold_days"])
            if not 0 <= days <= MAX_HOLD_DAYS:
                raise ValueError
        except (TypeError, ValueError):
            return jsonify({"error": f"Hold days must be 0 to {MAX_HOLD_DAYS}"}), 400
        repo.set_setting("hold_days", days)
    if "default_percent" in data:
        try:
            repo.set_setting("default_percent", clean_percent(data["default_percent"]))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
    actor_id, actor_name = _actor()
    repo.store.log_action(actor_id, actor_name, "seller_settings",
                          ", ".join(f"{k}={v}" for k, v in data.items())[:300])
    return jsonify(repo.settings())


@sellers_bp.route("/store/admin/sellers/<int:storefront_id>", methods=["PATCH"])
@require_store_admin
def admin_update_seller(storefront_id: int):
    """Change a seller's Summit cut. Sales already made keep theirs."""
    data = request.get_json(silent=True) or {}
    repo = _repo()
    try:
        if not repo.set_percent(storefront_id, data.get("summit_percent")):
            return jsonify({"error": "Seller not found"}), 404
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    actor_id, actor_name = _actor()
    repo.store.log_action(actor_id, actor_name, "seller_percent",
                          f"storefront={storefront_id} percent={data.get('summit_percent')}")
    return jsonify(_seller_out(repo.get_seller(storefront_id)))


@sellers_bp.route("/store/admin/sellers/<int:storefront_id>/refresh", methods=["POST"])
@require_store_admin
def admin_refresh_seller(storefront_id: int):
    seller = _repo().get_seller(storefront_id)
    if seller is None:
        return jsonify({"error": "Seller not found"}), 404
    try:
        ready = _payouts().refresh_account(seller)
    except stripe.StripeError as e:
        logger.exception(f"Seller account refresh failed for storefront {storefront_id}")
        return jsonify({"error": _stripe_error(e)}), 502
    return jsonify({"payouts_enabled": ready})


@sellers_bp.route("/store/admin/sellers/<int:storefront_id>/pay", methods=["POST"])
@require_store_admin
def admin_pay_seller(storefront_id: int):
    actor_id, _ = _actor()
    try:
        result = _payouts().pay_seller(storefront_id, actor_id)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except stripe.StripeError as e:
        logger.exception(f"Seller payout failed for storefront {storefront_id}")
        return jsonify({"error": _stripe_error(e)}), 502
    return jsonify(result)


@sellers_bp.route("/store/admin/seller-sales/<int:sale_id>/reverse", methods=["POST"])
@require_store_admin
def admin_reverse_sale(sale_id: int):
    actor_id, _ = _actor()
    try:
        return jsonify(_payouts().reverse_sale(sale_id, actor_id))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except stripe.StripeError as e:
        logger.exception(f"Seller reversal failed for sale {sale_id}")
        return jsonify({"error": _stripe_error(e)}), 502


# ----------------------------------------------------------------------
# Sellers (/sell)
# ----------------------------------------------------------------------

def _my_seller(storefront_id: int) -> dict | None:
    user_id = str(session.get("user_id"))
    for s in _repo().sellers_for_user(user_id):
        if s["id"] == storefront_id and s.get("my_role") == "manager":
            return s
    return None


@sellers_bp.route("/store/sell/invite/<token>", methods=["GET"])
@require_auth
def view_invite(token: str):
    invite = _repo().get_invite_by_token(token)
    if invite is None:
        return jsonify({"error": "That invite link isn't valid"}), 404
    mine = (not invite["invited_user_id"]
            or invite["invited_user_id"] == str(session.get("user_id")))
    return jsonify({
        "store_name": invite["store_name"],
        "summit_percent": invite["summit_percent"],
        "note": invite["note"] or "",
        "status": invite["status"],
        "expires_at": invite["expires_at"],
        "for_you": mine,
        "storefront_id": (invite["storefront_id"]
                          if invite["accepted_by"] == str(session.get("user_id")) else None),
    })


@sellers_bp.route("/store/sell/invite/<token>/accept", methods=["POST"])
@require_auth
def accept_invite(token: str):
    data = request.get_json(silent=True) or {}
    user_id = str(session.get("user_id"))
    if not user_id.isdigit():
        return jsonify({"error": "Sign in with Discord to sell in the store, so "
                                 "the bot can DM you your orders"}), 400
    username = session.get("username") or user_id
    repo = _repo()
    try:
        storefront_id = repo.accept_invite(token, user_id, username,
                                           store_name=data.get("store_name"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    repo.store.log_action(user_id, username, "seller_invite_accepted",
                          f"storefront={storefront_id}")
    repo.store.enqueue_notification(
        None, "discord_admin", "store-admins",
        f"{username} accepted a seller invite",
        f"**{username}** set up the seller storefront "
        f"**{repo.store.get_storefront(storefront_id)['name']}**. It shows in the "
        f"store once their Stripe payout setup is finished.",
    )
    return jsonify({"storefront_id": storefront_id}), 201


@sellers_bp.route("/store/sell/mine", methods=["GET"])
@require_auth
def my_seller_stores():
    repo = _repo()
    user_id = str(session.get("user_id"))
    out = []
    for s in repo.sellers_for_user(user_id):
        row = _seller_out(s)
        row["my_role"] = s.get("my_role")
        if s.get("my_role") == "manager":
            row["recent_sales"] = [_sale_out(x) for x in repo.list_sales(s["id"], limit=50)]
            row["payouts"] = repo.list_payouts(s["id"], limit=20)
        out.append(row)
    return jsonify({"sellers": out, "hold_days": repo.settings()["hold_days"],
                    "auto_payouts": repo.settings()["auto_payouts"]})


def _stripe_urls() -> tuple[str, str]:
    from services.store_checkout import _site_url
    return _site_url("/sell?stripe=done"), _site_url("/sell?stripe=refresh")


@sellers_bp.route("/store/sell/<int:storefront_id>/payouts/setup", methods=["POST"])
@require_auth
def my_payout_setup(storefront_id: int):
    seller = _my_seller(storefront_id)
    if seller is None:
        return jsonify({"error": "Only the store's manager can set up its payouts"}), 403
    service = _payouts()
    if not service.is_configured():
        return jsonify({"error": "Payments are not configured"}), 503
    data = request.get_json(silent=True) or {}
    email = ""
    if not seller.get("seller_account_id"):
        email = str(data.get("email") or "").strip()[:200]
        if not EMAIL_RE.match(email):
            return jsonify({"error": "Enter the email Stripe should use for you",
                            "needs_email": True}), 400
    return_url, refresh_url = _stripe_urls()
    try:
        url = service.onboarding_link(seller, return_url, refresh_url, email=email,
                                      entity_type=data.get("entity_type") or "individual")
    except ValueError as e:
        return jsonify({"error": str(e), "needs_email": True}), 400
    except stripe.StripeError as e:
        logger.exception(f"Seller onboarding link failed for storefront {storefront_id}")
        return jsonify({"error": _stripe_error(e)}), 502
    return jsonify({"url": url})


@sellers_bp.route("/store/sell/<int:storefront_id>/payouts/refresh", methods=["POST"])
@require_auth
def my_payout_refresh(storefront_id: int):
    seller = _my_seller(storefront_id)
    if seller is None:
        return jsonify({"error": "Seller not found"}), 404
    try:
        ready = _payouts().refresh_account(seller)
    except stripe.StripeError as e:
        logger.exception(f"Seller account refresh failed for storefront {storefront_id}")
        return jsonify({"error": _stripe_error(e)}), 502
    return jsonify({"payouts_enabled": ready})


@sellers_bp.route("/store/sell/<int:storefront_id>/payouts/dashboard", methods=["POST"])
@require_auth
def my_payout_dashboard(storefront_id: int):
    seller = _my_seller(storefront_id)
    if seller is None or not seller.get("seller_account_id"):
        return jsonify({"error": "Set up payouts first"}), 400
    try:
        url = _payouts().dashboard_link(seller)
    except stripe.StripeError as e:
        logger.exception(f"Seller dashboard link failed for storefront {storefront_id}")
        return jsonify({"error": _stripe_error(e)}), 502
    return jsonify({"url": url})
