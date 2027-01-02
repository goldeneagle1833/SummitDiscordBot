"""Stripe checkout service for the token-card store.

Flow:
  1. POST /api/store/checkout creates a pending order (stock reserved) and a
     Stripe Checkout Session, returning the hosted payment URL.
  2. Stripe redirects the buyer back to FRONTEND_URL success/cancel pages.
  3. Stripe calls POST /api/store/webhooks/stripe; we verify the signature,
     confirm the amount, and mark the order paid. Expired sessions restock.

Storefronts:
  Summit Store takes payments on Summit's own Stripe account. Every other
  storefront takes them on its own Stripe account, connected to Summit's
  through Stripe Connect (Standard accounts, direct charges): the session
  is created on the connected account, and its events arrive on the
  Connect webhook endpoint with ``event.account`` set. A storefront can't
  check out until its account can take charges.

  A storefront can instead use its own Stripe secret or restricted key set
  on the server (``stripe_key_env`` names the variable, e.g.
  EXPLORER_STRIPE_SECRET_KEY). Its sessions are created with that key, and
  its events arrive on its own endpoint, /api/store/webhooks/stripe/<slug>,
  signed with the matching ..._STRIPE_WEBHOOK_SECRET.

Security invariants:
  - Prices always come from the database, never the client.
  - The webhook is the ONLY thing that marks an order paid. The success
    redirect page must never be trusted as proof of payment.
  - Amount and currency from Stripe are checked against the order before
    fulfillment; mismatches are flagged for manual review, not auto-paid.
"""

import logging
import os

import stripe

from repositories.store import StoreRepository, webhook_secret_env
from utils.stripe_objects import stripe_get
from services.store_shipping import listing_shipping_cents
from services.store_ship_area import (
    AREA_DETAIL, REFUSED_MESSAGE, US_REGIONS, address_ships, clean_state, state_ships,
)
from services.ticket_roles import ticket_free_shipping_role_ids
from webapp_config import FRONTEND_URL, FREE_SHIPPING_ROLE_IDS

logger = logging.getLogger(__name__)

STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY", "")
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
# Signing secret of the separate "connected accounts" webhook endpoint
STRIPE_CONNECT_WEBHOOK_SECRET = os.environ.get("STRIPE_CONNECT_WEBHOOK_SECRET", "")
# Connect OAuth client ID (ca_...), lets a storefront link a Stripe account
# it already has instead of opening a new one
STRIPE_CONNECT_CLIENT_ID = os.environ.get("STRIPE_CONNECT_CLIENT_ID", "")
OAUTH_CALLBACK_PATH = "/api/store/stripe/oauth/callback"
FLAT_SHIPPING_CENTS = int(os.environ.get("STORE_FLAT_SHIPPING_CENTS", "599"))
CHECKOUT_EXPIRES_MINUTES = 60  # Stripe minimum is 30

# Every storefront ships within the continental US only. Stripe Checkout
# can only limit the country; the state is checked by services/store_ship_area.
SHIP_COUNTRIES = ["US"]

# Stripe Shipping Rate IDs (create via Stripe Dashboard or API)
STRIPE_SHIPPING_RATE_DOMESTIC = os.environ.get("STRIPE_SHIPPING_RATE_DOMESTIC", "")
STRIPE_SHIPPING_RATE_INTERNATIONAL = os.environ.get("STRIPE_SHIPPING_RATE_INTERNATIONAL", "")
STRIPE_SHIPPING_RATE_FREE = os.environ.get("STRIPE_SHIPPING_RATE_FREE", "")

stripe.api_key = STRIPE_SECRET_KEY


def free_shipping_role_ids() -> set[str]:
    """Patreon and ticket roles from config, plus this and next season's ticket."""
    return set(FREE_SHIPPING_ROLE_IDS) | ticket_free_shipping_role_ids()


def _site_url(path: str) -> str:
    base = FRONTEND_URL if FRONTEND_URL != "/" else os.environ.get(
        "PUBLIC_SITE_URL", "http://localhost:5173"
    )
    return base.rstrip("/") + path


def shipping_address_from_session(session_obj) -> dict | None:
    """Pull the buyer's shipping address out of a Checkout Session.

    Stripe API versions from 2025-03-31 onward moved the address from the
    top-level ``shipping_details`` to ``collected_information.shipping_details``.
    Which shape arrives depends on the API version pinned on the webhook
    endpoint (and on the SDK for retrieves), so accept both. Returns the
    address in the repository's key format, or None if none was collected.
    """
    shipping = (
        session_obj.get("shipping_details")
        or (session_obj.get("collected_information") or {}).get("shipping_details")
        or session_obj.get("shipping")
        or {}
    )
    addr = shipping.get("address") if shipping else None
    if not addr:
        return None
    return {
        "name": shipping.get("name") or "",
        "line1": addr.get("line1") or "",
        "line2": addr.get("line2") or "",
        "city": addr.get("city") or "",
        "state": addr.get("state") or "",
        "postal": addr.get("postal_code") or "",
        "country": addr.get("country") or "US",
    }


class StoreCheckoutService:
    """Creates checkout sessions and processes Stripe webhook events."""

    def __init__(self, repo: StoreRepository | None = None):
        self.repo = repo or StoreRepository()

    def is_configured(self) -> bool:
        return bool(STRIPE_SECRET_KEY and STRIPE_WEBHOOK_SECRET)

    # ------------------------------------------------------------------
    # Checkout
    # ------------------------------------------------------------------

    def create_checkout(
        self,
        user_id: str,
        username: str,
        items: list[dict],
        shipping_address: dict | None = None,
        email: str | None = None,
        auth_provider: str = "discord",
        address_validated: bool = False,
        discord_roles: list[str] | None = None,
        ship_state: str | None = None,
    ) -> dict:
        """Create a pending order and a Stripe Checkout Session.

        ship_state is the US state the buyer says they ship to; orders with
        anything to ship are refused unless it is inside the shipping area.

        Returns {order_number, checkout_url}. Raises ValueError for stock or
        validation problems (caller maps these to HTTP 400/409).
        """
        storefront = self._storefront_for_items(items)
        if storefront and not self.repo.accepts_payments(storefront):
            raise ValueError(f"{storefront['name']} isn't taking orders yet")
        if self._items_are_digital(items):
            # Only Discord roles: nothing to ship, no address to collect
            shipping_options, shipping_cents = None, 0
        else:
            state = clean_state(ship_state or (shipping_address or {}).get("state"))
            if not state:
                raise ValueError("Pick the state your order ships to")
            if not state_ships(state):
                raise ValueError(REFUSED_MESSAGE)
            if not shipping_address:
                # Kept until Stripe sends the full address after payment
                shipping_address = {"state": state, "country": "US"}
            shipping_options, shipping_cents = self._shipping_plan(
                storefront, discord_roles, items
            )

        order = self.repo.create_order(
            user_id=user_id,
            username=username,
            items=items,
            shipping_address=shipping_address or {},
            email=email,
            auth_provider=auth_provider,
            shipping_cents=shipping_cents,
            tax_cents=0,  # TODO phase 5+: Stripe Tax for Ohio nexus
            address_validated=address_validated,
        )

        full_order = self.repo.get_order(order["id"])
        storefront = self.repo.get_storefront(full_order["storefront_id"]) or {}
        try:
            checkout_session = self._create_session(
                full_order, storefront, shipping_options, email
            )
        except stripe.StripeError:
            # Stripe rejected the session: release the reserved stock.
            self.repo.cancel_order(order["id"], from_statuses=("pending_payment",))
            logger.exception(
                f"Stripe session creation failed for order {order['order_number']}"
            )
            raise

        self.repo.attach_payment(order["id"], "stripe", checkout_session.id)
        logger.info(
            f"Checkout created: order {order['order_number']} "
            f"session {checkout_session.id}"
        )
        return {
            "order_number": order["order_number"],
            "checkout_url": checkout_session.url,
        }

    def resume_checkout(self, order: dict, discord_roles: list[str] | None = None) -> str:
        """Payment URL for an order still awaiting payment ("Continue payment").

        Reuses the order's Checkout Session while it is open. Once that
        session has expired (or never got created) a new one is made for the
        same order, on the same storefront's Stripe account, at the prices
        and shipping already on the order; its stock is still reserved.
        Raises ValueError when the order can't be paid any more.
        """
        if order["status"] != "pending_payment":
            raise ValueError("This order is no longer awaiting payment")
        storefront = self._order_storefront(order) or {}
        if not self.repo.accepts_payments(storefront):
            raise ValueError(
                f"{storefront.get('name') or 'This store'} isn't taking payments "
                "right now"
            )
        account = self._stripe_kwargs(storefront)

        if order.get("payment_provider") == "stripe" and order.get("payment_ref"):
            existing = stripe.checkout.Session.retrieve(order["payment_ref"], **account)
            if existing.status == "open" and existing.url:
                return existing.url
            if existing.status == "complete":
                raise ValueError(
                    "Payment for this order already went through. "
                    "It will show as paid shortly."
                )

        if order["shipping_cents"] or self.repo.order_is_digital(order):
            # Shipping was priced when the order was placed; charge the same.
            # Orders of only Discord roles have nothing to ship.
            shipping_options = None
        else:
            shipping_options, shipping_cents = self._shipping_plan(
                storefront, discord_roles, order.get("items")
            )
            if shipping_cents:
                # Placed before its listings had shipping set: charge it now
                self.repo.set_order_shipping(order["id"], shipping_cents)
        full_order = self.repo.get_order(order["id"])
        checkout_session = self._create_session(
            full_order, storefront, shipping_options, full_order.get("email")
        )
        if not self.repo.attach_payment(order["id"], "stripe", checkout_session.id):
            # Paid or cancelled meanwhile: close the session we just made
            try:
                stripe.checkout.Session.expire(checkout_session.id, **account)
            except stripe.StripeError:
                logger.exception(f"Could not close spare session {checkout_session.id}")
            raise ValueError("This order is no longer awaiting payment")
        logger.info(
            f"Checkout resumed: order {order['order_number']} "
            f"new session {checkout_session.id}"
        )
        return checkout_session.url

    def _cart_lines(self, items: list[dict] | None) -> list[tuple[dict, int]]:
        """(product, quantity) for each cart item; unknown products skipped."""
        lines = []
        for item in items or []:
            try:
                product = self.repo.get_product(int(item["product_id"]))
                qty = int(item["quantity"])
            except (KeyError, TypeError, ValueError):
                continue
            if product:
                lines.append((product, qty))
        return lines

    def _shipping_plan(
        self, storefront: dict | None, discord_roles: list[str] | None,
        items: list[dict] | None = None,
    ) -> tuple[list[dict] | None, int]:
        """(Stripe shipping_options, shipping_cents to store on the order).

        With shipping_options Stripe prices shipping at checkout and the
        order stores 0; without them shipping_cents is charged as a line item.
        Listings with a card count or their own shipping price set the price
        (services/store_shipping.py) unless shipping is free.
        """
        # Connected storefronts and ones with their own API key take payments
        # on their own Stripe account rather than Summit's
        # Invited sellers' listings are theirs too, though Summit takes the
        # payment: no Summit free shipping or Summit shipping rates
        own_account = (self._payee(storefront) is not None
                       or bool((storefront or {}).get("seller_mode")))

        # Free shipping for Patreon / Summit ticket holders, on Summit's
        # own products only
        has_free_shipping = bool(
            not own_account
            and discord_roles and free_shipping_role_ids().intersection(discord_roles)
        )

        if has_free_shipping and STRIPE_SHIPPING_RATE_FREE:
            return [{"shipping_rate": STRIPE_SHIPPING_RATE_FREE}], 0

        # Every listing in the cart has its shipping set: cards per item
        # (envelope vs Ground Advantage) and/or the listing's own price
        by_listing = listing_shipping_cents(self._cart_lines(items))
        if by_listing is not None:
            return None, 0 if has_free_shipping else by_listing

        # Shipping Rate objects live on Summit's account, so connected
        # storefronts use their own flat rate instead.
        if own_account:
            return None, (
                storefront["shipping_cents"]
                if storefront.get("shipping_cents") is not None
                else FLAT_SHIPPING_CENTS
            )
        if STRIPE_SHIPPING_RATE_DOMESTIC:
            # US only, so the international rate is never offered.
            # Actual shipping cost determined by Stripe at checkout;
            # store 0 now, update from webhook when payment completes.
            return [{"shipping_rate": STRIPE_SHIPPING_RATE_DOMESTIC}], 0
        # Fallback: flat-rate domestic-only (legacy / unconfigured)
        return None, 0 if has_free_shipping else FLAT_SHIPPING_CENTS

    def _create_session(
        self,
        full_order: dict,
        storefront: dict,
        shipping_options: list[dict] | None,
        email: str | None,
    ):
        """Create a Stripe Checkout Session for an order, on its storefront's account."""
        import time

        line_items = [
            {
                "price_data": {
                    "currency": full_order["currency"].lower(),
                    "product_data": {"name": item["product_name"]},
                    "unit_amount": item["unit_price_cents"],
                },
                "quantity": item["quantity"],
            }
            for item in full_order["items"]
        ]
        # Shipping is a line item unless Stripe Shipping Rates price it
        if not shipping_options and full_order["shipping_cents"]:
            line_items.append(
                {
                    "price_data": {
                        "currency": full_order["currency"].lower(),
                        "product_data": {"name": "Shipping"},
                        "unit_amount": full_order["shipping_cents"],
                    },
                    "quantity": 1,
                }
            )

        digital = self.repo.order_is_digital(full_order)

        # The success/cancel pages clear or keep this storefront's cart only
        sf = f"&storefront={storefront.get('slug', '')}" if storefront else ""
        # A private (link only) listing is bought outside the cart: the
        # pages leave the cart alone and lead back to the listing's link
        for item in full_order["items"]:
            product = self.repo.get_product(item["product_id"]) or {}
            if product.get("is_private") and product.get("private_token"):
                sf += f"&p={product['private_token']}"
                break
        if self.repo.order_is_coaching(full_order):
            # Booked from the coaching window: the pages leave the cart alone
            sf += "&coaching=1"
        number = full_order["order_number"]

        session_params = {
            "mode": "payment",
            "line_items": line_items,
            "customer_email": email,
            "metadata": {
                "order_id": str(full_order["id"]),
                "order_number": number,
                "storefront": storefront.get("slug", ""),
            },
            "success_url": _site_url(f"/store/success?order={number}{sf}"),
            "cancel_url": _site_url(f"/store/cancelled?order={number}{sf}"),
            "expires_at": int(time.time()) + CHECKOUT_EXPIRES_MINUTES * 60,
        }
        if not digital:
            # Collect a shipping address, US only. Orders of only Discord
            # roles have nothing to ship.
            session_params["shipping_address_collection"] = {
                "allowed_countries": SHIP_COUNTRIES
            }
            # Stripe can't hide states, so say the rule beside its form
            session_params["custom_text"] = {
                "shipping_address": {"message": AREA_DETAIL}
            }
            if shipping_options:
                session_params["shipping_options"] = shipping_options

        return stripe.checkout.Session.create(
            **session_params, **self._stripe_kwargs(storefront)
        )

    def _items_are_digital(self, items: list[dict]) -> bool:
        """True when every cart item is a role-only product (bundles ship)."""
        products = []
        for item in items:
            try:
                products.append(self.repo.get_product(int(item.get("product_id"))))
            except (TypeError, ValueError):
                return False
        from repositories.store import DIGITAL_PRODUCT_TYPES
        return bool(products) and all(
            p and p.get("product_type") in DIGITAL_PRODUCT_TYPES for p in products
        )

    def _storefront_for_items(self, items: list[dict]) -> dict | None:
        for item in items:
            try:
                product = self.repo.get_product(int(item.get("product_id")))
            except (TypeError, ValueError):
                continue
            if product:
                return self.repo.get_storefront(product.get("storefront_id"))
        return None

    def _payee(self, storefront: dict | None) -> str | None:
        """Which Stripe account takes this storefront's payments.

        None for Summit's own account, the connected account id for a
        Connect storefront, or "key:<ENV NAME>" for one using its own key.
        Webhook events must come from the same payee as the order.
        """
        key_env = self.repo.stripe_key_env_for(storefront)
        if key_env:
            return f"key:{key_env}"
        return self.repo.stripe_account_for(storefront)

    def _stripe_kwargs(self, storefront: dict | None) -> dict:
        """Extra Stripe API arguments to act on the storefront's account."""
        key_env = self.repo.stripe_key_env_for(storefront)
        if key_env:
            key = os.environ.get(key_env, "")
            if not key:
                raise ValueError(f"{storefront['name']} isn't taking orders yet")
            return {"api_key": key}
        account = self.repo.stripe_account_for(storefront)
        return {"stripe_account": account} if account else {}

    def _order_storefront(self, order: dict) -> dict | None:
        return self.repo.get_storefront(order.get("storefront_id"))

    def _order_account(self, order: dict) -> str | None:
        return self._payee(self._order_storefront(order))

    # ------------------------------------------------------------------
    # Stripe Connect onboarding (one Standard account per storefront)
    # ------------------------------------------------------------------

    def start_onboarding(self, storefront: dict, return_url: str, refresh_url: str) -> str:
        """Return a Stripe onboarding link, creating the account if needed."""
        account_id = storefront.get("stripe_account_id")
        if not account_id:
            account = stripe.Account.create(
                type="standard",
                email=storefront.get("contact_email") or None,
                business_profile={"name": storefront["name"]},
                metadata={"storefront_id": str(storefront["id"]),
                          "storefront": storefront["slug"]},
            )
            account_id = account.id
            self.repo.set_storefront_stripe(storefront["id"], account_id, False)
        link = stripe.AccountLink.create(
            account=account_id,
            type="account_onboarding",
            return_url=return_url,
            refresh_url=refresh_url,
        )
        return link.url

    @staticmethod
    def can_link_existing_account() -> bool:
        return bool(STRIPE_CONNECT_CLIENT_ID)

    @staticmethod
    def link_existing_url(state: str) -> str:
        """Stripe's page where someone signs in and approves an existing account."""
        from urllib.parse import urlencode
        return "https://connect.stripe.com/oauth/authorize?" + urlencode({
            "response_type": "code",
            "client_id": STRIPE_CONNECT_CLIENT_ID,
            "scope": "read_write",
            "state": state,
            "redirect_uri": _site_url(OAUTH_CALLBACK_PATH),
        })

    def finish_link(self, storefront: dict, code: str) -> str:
        """Swap the OAuth code for the account id and attach it to the storefront."""
        token = stripe.OAuth.token(grant_type="authorization_code", code=code)
        account_id = token["stripe_user_id"]
        self.repo.set_storefront_stripe(storefront["id"], account_id, False)
        self.refresh_account_status({**storefront, "stripe_account_id": account_id})
        return account_id

    def refresh_account_status(self, storefront: dict) -> bool:
        """Ask Stripe whether the storefront's account can take charges."""
        account_id = storefront.get("stripe_account_id")
        if not account_id:
            return False
        account = stripe.Account.retrieve(account_id)
        enabled = bool(stripe_get(account, "charges_enabled"))
        self.repo.set_stripe_charges_enabled(account_id, enabled)
        return enabled

    # ------------------------------------------------------------------
    # Cancel (buyer backs out of an unpaid checkout)
    # ------------------------------------------------------------------

    def cancel_order(self, order: dict) -> bool:
        """Cancel an order and return its stock.

        For unpaid orders the Stripe Checkout Session is expired first, so
        the buyer can't pay for an order that no longer exists. Returns False
        if the order was not in a cancellable status (nothing changed).
        Raises ValueError if the buyer completed payment in the meantime.
        """
        if order["status"] == "pending_payment":
            self._expire_checkout_session(order)
        return self.repo.cancel_order(order["id"])

    def _expire_checkout_session(self, order: dict) -> None:
        if order.get("payment_provider") != "stripe" or not order.get("payment_ref"):
            return  # Session was never created, nothing to close
        account = self._stripe_kwargs(self._order_storefront(order))
        try:
            stripe.checkout.Session.expire(order["payment_ref"], **account)
        except stripe.StripeError:
            # Expire only works on open sessions; find out why it wasn't.
            status = stripe.checkout.Session.retrieve(
                order["payment_ref"], **account
            ).status
            if status == "complete":
                raise ValueError(
                    "The buyer just completed payment for this order. "
                    "Refresh the order queue before cancelling."
                )
            if status != "expired":
                raise

    # ------------------------------------------------------------------
    # Webhook
    # ------------------------------------------------------------------

    def construct_event(self, payload: bytes, sig_header: str):
        """Verify webhook signature; raises on tampering or bad signature.

        Summit's own events and connected-account events come from two
        endpoints with different signing secrets; either one is accepted.
        """
        secrets = [s for s in (STRIPE_WEBHOOK_SECRET, STRIPE_CONNECT_WEBHOOK_SECRET) if s]
        for secret in secrets[:-1]:
            try:
                return stripe.Webhook.construct_event(payload, sig_header, secret)
            except stripe.SignatureVerificationError:
                continue
        return stripe.Webhook.construct_event(payload, sig_header, secrets[-1])

    @staticmethod
    def construct_storefront_event(storefront: dict, payload: bytes, sig_header: str):
        """Verify an event sent from a storefront's own (API key) Stripe account.

        Raises LookupError if the storefront has no webhook secret set up.
        """
        key_env = StoreRepository.stripe_key_env_for(storefront)
        secret = os.environ.get(webhook_secret_env(key_env), "") if key_env else ""
        if not secret:
            raise LookupError("storefront webhook not configured")
        return stripe.Webhook.construct_event(payload, sig_header, secret)

    def handle_event(self, event, payee: str | None = None) -> dict:
        """Process a verified Stripe event. Returns a status summary dict.

        payee is "key:<ENV NAME>" for events from a storefront's own
        endpoint; otherwise it comes from the event (connected account id,
        or None for Summit's own).
        """
        etype = event["type"]
        # Set on events from a storefront's connected account; None for Summit's
        try:
            account = event["account"] or None
        except (KeyError, TypeError):
            account = None
        if payee:
            account = payee
        # Stripe Event objects don't support .get(); convert to plain dict
        # so our handlers can use dict.get() safely.
        raw = event["data"]["object"]
        if not isinstance(raw, dict):
            import json
            obj = json.loads(str(raw))
        else:
            obj = raw

        if (obj.get("metadata") or {}).get("kind") == "explorer_fee":
            # A Navigator's event fee (services/explorer_fees.py), not an
            # order. Only the Explorer Series' own account can settle one.
            from services.explorer_fees import STRIPE_KEY_ENV, handle_stripe_event
            if payee != f"key:{STRIPE_KEY_ENV}":
                logger.error(f"Explorer fee event {etype} from the wrong account: {account}")
                return {"handled": False, "reason": "explorer fee from wrong account"}
            return handle_stripe_event(etype, obj)

        if etype == "checkout.session.completed":
            return self._handle_completed(obj, account)
        if etype == "checkout.session.expired":
            return self._handle_expired(obj, account)
        if etype == "account.updated" and not payee:
            if self.repo.set_stripe_charges_enabled(
                obj.get("id"), bool(obj.get("charges_enabled"))
            ):
                return {"handled": True, "reason": "storefront account updated"}
            # A coach's payout account (Express) finished or changed sign-up
            from services.coaching_payouts import account_ready
            from repositories.coaching import CoachingRepository
            ready, submitted = account_ready(obj)
            if CoachingRepository(self.repo).set_coach_account_status(
                obj.get("id"), ready, submitted
            ):
                return {"handled": True, "reason": "coach account updated"}
            if CoachingRepository(self.repo).set_partner_account_status(
                obj.get("id"), ready, submitted
            ):
                return {"handled": True, "reason": "coaching partner account updated"}
            from repositories.sellers import SellerRepository
            if SellerRepository(self.repo).set_account_status(
                obj.get("id"), ready, submitted
            ):
                return {"handled": True, "reason": "seller account updated"}
            return {"handled": False, "reason": "unknown account"}

        logger.debug(f"Ignoring Stripe event type: {etype}")
        return {"handled": False, "reason": f"ignored event {etype}"}

    def _order_from_session(self, session_obj, account: str | None = None) -> dict | None:
        order = None
        order_id = (session_obj.get("metadata") or {}).get("order_id")
        if order_id:
            order = self.repo.get_order(int(order_id))
        if order is None:
            # Fallback: look up by attached session id
            order = self.repo.get_order_by_payment_ref("stripe", session_obj["id"])
        if order is None:
            return None
        # A storefront owner controls their own Stripe account, so a session
        # from it may only ever settle that storefront's orders.
        expected = self._order_account(order)
        if (account or None) != expected:
            logger.error(
                f"Stripe account mismatch for {order['order_number']}: "
                f"event from {account or 'platform'}, order belongs to "
                f"{expected or 'platform'}"
            )
            self.repo.log_action(
                "stripe-webhook", "system", "account_mismatch",
                f"order={order['order_number']} event_account={account} "
                f"expected={expected} session={session_obj.get('id')}",
            )
            return None
        return order

    def _handle_completed(self, session_obj, account: str | None = None) -> dict:
        order = self._order_from_session(session_obj, account)
        if order is None:
            logger.error(f"Webhook for unknown order: session {session_obj['id']}")
            return {"handled": False, "reason": "order not found"}

        if session_obj.get("payment_status") != "paid":
            # Delayed methods would surface here; card payments are 'paid'.
            logger.info(
                f"Session completed but not paid yet: {order['order_number']}"
            )
            return {"handled": False, "reason": "payment not settled"}

        # Verify what Stripe charged matches what we expected.
        amount = session_obj.get("amount_total")
        currency = (session_obj.get("currency") or "").upper()

        # When using Stripe Shipping Rates, the order's shipping_cents is 0
        # at creation time because Stripe determines it. Update the order
        # with the actual shipping cost before comparing totals.
        stripe_shipping = session_obj.get("shipping_cost") or {}
        stripe_shipping_cents = stripe_shipping.get("amount_total", 0)
        if stripe_shipping_cents and order["shipping_cents"] == 0:
            new_total = order["subtotal_cents"] + stripe_shipping_cents + order["tax_cents"]
            with self.repo._connect() as conn:
                conn.execute(
                    """UPDATE orders SET shipping_cents = ?, total_cents = ?,
                       updated_at = ? WHERE id = ?""",
                    (stripe_shipping_cents, new_total,
                     self.repo._now(), order["id"]),
                )
            order["shipping_cents"] = stripe_shipping_cents
            order["total_cents"] = new_total

        if amount != order["total_cents"] or currency != order["currency"]:
            self.repo.log_action(
                "stripe-webhook", "system", "amount_mismatch",
                f"order={order['order_number']} expected={order['total_cents']} "
                f"{order['currency']} got={amount} {currency}",
            )
            logger.error(
                f"AMOUNT MISMATCH on {order['order_number']}: "
                f"expected {order['total_cents']} {order['currency']}, "
                f"got {amount} {currency} - flagged for manual review"
            )
            return {"handled": False, "reason": "amount mismatch"}

        # Save the shipping address collected by Stripe Checkout BEFORE the
        # paid transition: if anything below fails, the webhook returns 500
        # and Stripe retries, but a retry skips everything after mark_paid.
        address = shipping_address_from_session(session_obj)
        if address:
            self.repo.update_shipping_address(order["id"], address)

        if self.repo.mark_paid(order["id"]):
            if address and not address_ships(address):
                self._flag_outside_area(order, address)
            self.repo.log_action(
                "stripe-webhook", "system", "order_paid",
                f"order={order['order_number']} amount={amount}",
            )
            logger.info(f"Order paid: {order['order_number']}")
            paid_order = self.repo.get_order(order["id"])
            try:
                from services.store_roles import queue_role_grants
                queue_role_grants(self.repo, paid_order)
                if self.repo.order_is_digital(paid_order):
                    # Nothing to ship: the bot hands over the role
                    self.repo.set_status(order["id"], "delivered")
            except Exception:
                logger.exception(
                    f"Discord role grant enqueue failed for {order['order_number']}"
                )
            try:
                from services.sellers import on_order_paid as seller_order_paid
                seller_order_paid(self.repo, paid_order, session_obj.get("payment_intent"))
            except Exception:
                logger.exception(
                    f"Seller sale record failed for {order['order_number']}"
                )
            if self.repo.order_is_coaching(paid_order):
                try:
                    from services.coaching import on_order_paid
                    on_order_paid(self.repo, paid_order, session_obj.get("payment_intent"))
                except Exception:
                    logger.exception(
                        f"Coaching session start failed for {order['order_number']}"
                    )
            try:
                from services.store_notifications import StoreNotificationService
                StoreNotificationService(self.repo).notify_order_paid(
                    self.repo.get_order(order["id"])
                )
            except Exception:
                logger.exception(
                    f"Notification enqueue failed for {order['order_number']}"
                )
            return {"handled": True, "order_number": order["order_number"]}

        status = self.repo.get_order(order["id"])["status"]
        if status in ("paid", "shipped", "delivered"):
            # Already paid: webhook retry/duplicate. Fine.
            return {"handled": True, "reason": "already paid (duplicate event)"}

        # The buyer was charged for an order that is no longer pending
        # (cancelled by an admin, or refunded). Its stock has already been
        # released, so a human has to refund or restore it.
        charged = f"{(amount or 0) / 100:.2f} {currency}"
        self.repo.log_action(
            "stripe-webhook", "system", "paid_after_cancel",
            f"order={order['order_number']} status={status} "
            f"amount={amount} session={session_obj['id']}",
        )
        self.repo.enqueue_notification(
            order["id"], "discord_admin", "store-admins",
            f"Payment received for {status} order {order['order_number']}",
            f"**{order['username']}** ({order['user_id']}) was charged {charged} "
            f"for an order that is **{status}**. Its stock was already released.\n"
            f"Refund the payment in Stripe, or restore the order manually.",
        )
        logger.error(
            f"PAYMENT FOR {status.upper()} ORDER {order['order_number']}: "
            f"charged {charged}, session {session_obj['id']} - needs manual action"
        )
        return {"handled": False, "reason": f"payment received for {status} order"}

    def _flag_outside_area(self, order: dict, address: dict) -> None:
        """Tell the store admins a paid order's address is one we don't ship to.

        The buyer changed their state on Stripe's page after picking an
        allowed one. The order stays paid; an admin refunds or sorts it out.
        """
        state = clean_state(address.get("state"))
        country = clean_state(address.get("country") or "US")
        where = (US_REGIONS.get(state, state) or "no state") if country == "US" else country
        try:
            self.repo.log_action(
                "stripe-webhook", "system", "outside_ship_area",
                f"order={order['order_number']} state={state} country={country}",
            )
            self.repo.enqueue_notification(
                order["id"], "discord_admin", "store-admins",
                f"Order {order['order_number']} ships outside the continental US",
                f"**{order['username']}** paid for order {order['order_number']} "
                f"with a shipping address in **{where}**, which we don't ship to.\n"
                f"Refund it in Store Admin, or contact the buyer.",
            )
        except Exception:
            logger.exception(
                f"Outside-area alert failed for {order['order_number']}"
            )

    def _handle_expired(self, session_obj, account: str | None = None) -> dict:
        order = self._order_from_session(session_obj, account)
        if (order is not None and order.get("payment_ref")
                and order["payment_ref"] != session_obj.get("id")):
            # An older session the buyer replaced with "Continue payment";
            # the order still has a live one, so keep it.
            return {"handled": False, "reason": "replaced checkout session"}
        if order is None or not self.repo.cancel_order(
            order["id"], from_statuses=("pending_payment",)
        ):
            return {"handled": False, "reason": "no pending order to expire"}

        self.repo.log_action(
            "stripe-webhook", "system", "checkout_expired",
            f"order={order['order_number']} restocked",
        )
        logger.info(f"Checkout expired, restocked: {order['order_number']}")
        return {"handled": True, "order_number": order["order_number"]}
