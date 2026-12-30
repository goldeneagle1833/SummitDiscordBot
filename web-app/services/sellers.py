"""Invited sellers' orders: what happens when one is paid or refunded.

Paid: the sale's split is saved (repositories/sellers.py). The seller's team
already gets the usual sale DM from the store notifications, and ships the
order from Store Admin like any storefront. Paying the seller is
services/seller_payouts.py.
"""

import logging

from repositories.sellers import SellerRepository, is_seller_storefront
from repositories.store import StoreRepository

logger = logging.getLogger(__name__)


def _money(cents: int) -> str:
    return f"${(cents or 0) / 100:,.2f}"


def _site(path: str) -> str:
    from services.store_checkout import _site_url
    return _site_url(path)


def on_order_paid(repo: StoreRepository, order: dict,
                  payment_intent: str | None = None) -> bool:
    """Save the split of a seller storefront's just-paid order."""
    storefront = repo.get_storefront(order.get("storefront_id"))
    if not is_seller_storefront(storefront):
        return False
    saved = SellerRepository(repo).record_sale(order, storefront, payment_intent)
    if saved:
        repo.log_action("sellers", "system", "seller_sale",
                        f"order={order['order_number']} storefront={storefront['id']}")
    return saved


def backfill_missing_sales(repo: StoreRepository) -> int:
    """Save a sale for any paid seller order that has none (a failed hook)."""
    with repo._connect() as conn:
        rows = conn.execute(
            """SELECT o.id FROM orders o JOIN storefronts s ON s.id = o.storefront_id
               LEFT JOIN seller_sales ss ON ss.order_id = o.id
               WHERE s.seller_mode = 1 AND ss.id IS NULL
                 AND o.status IN ('paid', 'shipped', 'delivered')"""
        ).fetchall()
    added = 0
    for row in rows:
        order = repo.get_order(row["id"])
        if order and on_order_paid(repo, order):
            added += 1
    return added


def on_order_refunded(repo: StoreRepository, order: dict) -> None:
    """Tell the seller; if they were already paid for it, tell the store admins."""
    sale = SellerRepository(repo).get_sale_for_order(order["id"])
    if sale is None:
        return
    for user_id in repo.sale_alert_recipients(sale["storefront_id"]):
        repo.enqueue_notification(
            order["id"], "discord_dm", user_id,
            f"Order {order['order_number']} was refunded",
            f"Order {order['order_number']} from **{sale['buyer_username']}** in "
            f"{sale['storefront_name']} was refunded"
            + (", so it won't be paid out." if not sale["reversal_needed"] else "."),
        )
    if sale["reversal_needed"]:
        repo.enqueue_notification(
            order["id"], "discord_admin", "store-admins",
            f"Refunded seller order {order['order_number']} was already paid out",
            f"**{sale['storefront_name']}** was already paid "
            f"{_money(sale['seller_cents'])} for this order (Stripe transfer "
            f"{sale['stripe_transfer_id']}). Nothing was taken back. To take it "
            f"back, use Reverse in Store Admin > Sellers.",
        )


def invite_url(token: str) -> str:
    return _site(f"/sell?invite={token}")


def notify_invite(repo: StoreRepository, invite: dict) -> None:
    """DM the invited player their link, when the invite names one."""
    if not invite.get("invited_user_id"):
        return
    repo.enqueue_notification(
        None, "discord_dm", invite["invited_user_id"],
        "You're invited to sell on the Sorcerers Summit store",
        f"Summit invited you to sell your tokens in the Summit Store as "
        f"**{invite['store_name']}**. Buyers pay through the Summit website and "
        f"Summit pays you, keeping {invite['summit_percent']}% of item sales "
        f"(and pays Stripe's card fee from that). You keep the rest plus the "
        f"shipping you charge. Your listings show in the store's Tokens tab, and "
        f"you ship your own orders.\n\nSet it up here (the link works once, for 14 "
        f"days): {invite_url(invite['token'])}",
    )


def notify_paid_out(repo: StoreRepository, storefront_id: int, cents: int, count: int) -> None:
    for user_id in {a["user_id"] for a in repo.list_storefront_admins(storefront_id)
                    if a["role"] == "manager"}:
        repo.enqueue_notification(
            None, "discord_dm", user_id,
            "Sorcerers Summit store payout sent",
            f"You've been paid **{_money(cents)}** for {count} "
            f"order{'s' if count != 1 else ''}. Stripe sends it to your bank on its "
            f"usual schedule (often 2 business days). Details: {_site('/sell')}",
        )
