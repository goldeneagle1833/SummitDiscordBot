"""Paying invited sellers through Stripe Connect.

Same setup as coaches (services/coaching_payouts.py): each seller has a v2
"recipient" account on Summit's Stripe platform with the Express dashboard,
opened from /sell ("Set up payouts"). Stripe's own pages ask for identity
and bank details; the site keeps only the account id.

Each payable sale (repositories/sellers.py) is paid with one Stripe transfer
of the seller's cents, with ``source_transaction`` set to the order's charge
so it never depends on Summit's available balance. Every transfer carries
an idempotency key and a sale records its transfer once, so a retry can't
pay twice.

Automatic payouts (on by default; a full admin can turn them off in Store
Admin > Sellers): every scheduler tick pays each ready seller for sales whose order
shipped at least hold_days ago. Sellers owed money without a ready payout
account get one admin alert a day.
"""

import logging
from datetime import datetime, timezone

import stripe

from repositories.sellers import SellerRepository
from repositories.store import StoreRepository
from utils.stripe_objects import stripe_get, stripe_id
from services.coaching_payouts import (account_ready, create_recipient_account,
                                       fetch_account_status, onboarding_url)

logger = logging.getLogger(__name__)

CURRENCY = "usd"


class SellerPayoutService:
    def __init__(self, store_repo: StoreRepository | None = None):
        self.store = store_repo or StoreRepository()
        self.repo = SellerRepository(self.store)

    @staticmethod
    def is_configured() -> bool:
        from services.store_checkout import STRIPE_SECRET_KEY
        return bool(STRIPE_SECRET_KEY)

    # ------------------------------------------------------------------
    # Payout accounts
    # ------------------------------------------------------------------

    def onboarding_link(self, seller: dict, return_url: str, refresh_url: str,
                        email: str = "", entity_type: str = "individual") -> str:
        account_id = seller.get("seller_account_id")
        if not account_id:
            if not email:
                raise ValueError("Enter the email Stripe should use for you")
            if entity_type not in ("individual", "company"):
                entity_type = "individual"
            account_id = create_recipient_account(
                email, seller["name"], entity_type,
                f"Summit seller storefront {seller['id']} ({seller['slug']}): "
                f"token sales through the Sorcerers Summit store")
            self.repo.set_account(seller["id"], account_id)
            self.store.log_action("sellers", "system", "seller_account_created",
                                  f"storefront={seller['id']} account={account_id}")
        return onboarding_url(account_id, return_url, refresh_url)

    def refresh_account(self, seller: dict) -> bool:
        if not seller.get("seller_account_id"):
            return False
        ready, submitted = fetch_account_status(seller["seller_account_id"])
        self.repo.set_account_status(seller["seller_account_id"], ready, submitted)
        return ready

    @staticmethod
    def dashboard_link(seller: dict) -> str:
        return stripe.Account.create_login_link(seller["seller_account_id"]).url

    # ------------------------------------------------------------------
    # Paying
    # ------------------------------------------------------------------

    def _charge_for(self, sale: dict) -> str | None:
        pi = sale.get("payment_intent")
        if not pi:
            order = self.store.get_order(sale["order_id"]) or {}
            if order.get("payment_provider") == "stripe" and order.get("payment_ref"):
                pi = stripe_id(stripe_get(
                    stripe.checkout.Session.retrieve(order["payment_ref"]),
                    "payment_intent"))
        if not pi:
            return None
        # Not .get(): Stripe objects aren't dicts in stripe-python 12+
        return stripe_id(stripe_get(stripe.PaymentIntent.retrieve(pi), "latest_charge"))

    def pay_seller(self, storefront_id: int, actor: str, kind: str = "manual") -> dict:
        """Pay one seller for every payable sale. Raises ValueError if it can't."""
        seller = self.repo.get_seller(storefront_id)
        if seller is None:
            raise ValueError("Seller not found")
        sales = self.repo.payable_sales(storefront_id)
        if not sales:
            raise ValueError(f"Nothing to pay {seller['name']} right now")
        if not seller.get("seller_account_id") or not seller["seller_payouts_enabled"]:
            raise ValueError(f"{seller['name']} hasn't finished setting up payouts on Stripe")

        payout_id = self.repo.create_payout(storefront_id, kind, actor)
        paid_cents, paid_count, errors = 0, 0, []
        for s in sales:
            try:
                params = {
                    "amount": s["seller_cents"],
                    "currency": CURRENCY,
                    "destination": seller["seller_account_id"],
                    "transfer_group": f"seller-{s['order_number']}",
                    "description": f"{seller['name']} sale {s['order_number']}"[:300],
                    "metadata": {"sale_id": str(s["id"]), "payout_id": str(payout_id),
                                 "order_number": s["order_number"],
                                 "storefront_id": str(storefront_id), "payee": "seller"},
                }
                charge = self._charge_for(s)
                if charge:
                    params["source_transaction"] = charge
                key = f"summit-seller-sale-{s['id']}"
                if s.get("transfer_error"):
                    key += f"-{s['updated_at']}"
                transfer = stripe.Transfer.create(**params, idempotency_key=key)
            except stripe.StripeError as e:
                message = getattr(e, "user_message", None) or str(e)
                errors.append(f"{s['order_number']}: {message}")
                self.repo.record_transfer_error(s["id"], message)
                logger.error(f"Seller transfer failed for sale {s['id']}: {e}")
                continue
            except Exception as e:
                # A bug on our side: the sale stays owed, the payout still
                # finishes (as failed), and the idempotency key is unchanged.
                errors.append(f"{s['order_number']}: payout error on our side "
                              f"({type(e).__name__}), nothing was sent")
                logger.exception(f"Seller transfer crashed for sale {s['id']}")
                continue
            if self.repo.record_transfer(s["id"], payout_id, transfer.id):
                paid_cents += s["seller_cents"]
                paid_count += 1

        status = "paid" if not errors else ("partial" if paid_count else "failed")
        self.repo.finish_payout(payout_id, paid_cents, paid_count, status,
                                "; ".join(errors) or None)
        self.store.log_action(actor, actor, "seller_payout",
                              f"storefront={storefront_id} payout={payout_id} kind={kind} "
                              f"amount={paid_cents} sales={paid_count} status={status}")
        if paid_count:
            from services.sellers import notify_paid_out
            notify_paid_out(self.store, storefront_id, paid_cents, paid_count)
        if errors:
            self.store.enqueue_notification(
                None, "discord_admin", "store-admins",
                f"Seller payout to {seller['name']} had problems",
                "Some transfers didn't go through:\n" + "\n".join(errors[:10]) +
                "\n\nThey stay owed and are tried again on the next payout.",
            )
        return {"payout_id": payout_id, "status": status, "amount_cents": paid_cents,
                "sales": paid_count, "errors": errors}

    def reverse_sale(self, sale_id: int, actor: str) -> dict:
        """Take back the transfer of a sale refunded after it was paid out."""
        s = self.repo.get_sale(sale_id)
        if s is None or not s.get("stripe_transfer_id"):
            raise ValueError("That sale wasn't paid out")
        if not s["reversal_needed"]:
            raise ValueError("That sale doesn't need a reversal")
        reversal = stripe.Transfer.create_reversal(
            s["stripe_transfer_id"], amount=s["seller_cents"],
            idempotency_key=f"summit-seller-reversal-{sale_id}",
        )
        self.repo.clear_reversal_flag(sale_id)
        self.store.log_action(actor, actor, "seller_transfer_reversed",
                              f"sale={sale_id} reversal={reversal.id}")
        return {"reversal_id": reversal.id}

    # ------------------------------------------------------------------
    # Automatic payouts
    # ------------------------------------------------------------------

    def run_auto(self, now: datetime | None = None) -> list[dict]:
        now = now or datetime.now(timezone.utc)
        if not self.repo.settings()["auto_payouts"] or not self.is_configured():
            return []
        try:
            from services.sellers import backfill_missing_sales
            backfill_missing_sales(self.store)
        except Exception:
            logger.exception("Seller sale backfill failed")
        results, not_ready = [], []
        for seller in self.repo.list_sellers():
            if not seller["payable_cents"]:
                continue
            if not seller["seller_payouts_enabled"]:
                not_ready.append(seller)
                continue
            try:
                results.append(self.pay_seller(seller["id"], "auto-payout", "auto"))
            except ValueError:
                continue
            except Exception:
                logger.exception(f"Automatic payout failed for seller {seller['id']}")
        today = now.strftime("%Y-%m-%d")
        if not_ready and self.repo.get_setting("last_not_ready_alert") != today:
            self.repo.set_setting("last_not_ready_alert", today)
            lines = "\n".join(f"{s['name']}: ${s['payable_cents'] / 100:,.2f}"
                              for s in not_ready)
            self.store.enqueue_notification(
                None, "discord_admin", "store-admins",
                "Sellers owed money but not set up for payouts",
                f"These sellers weren't paid because their Stripe payout setup isn't "
                f"finished:\n{lines}\n\nThey're paid automatically once it is.",
            )
        return results


__all__ = ["SellerPayoutService", "account_ready"]
