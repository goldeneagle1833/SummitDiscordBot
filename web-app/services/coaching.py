"""Coaching orders: what happens when one is paid, refunded, or a coach is added.

Paid: the session is marked paid and a ``coaching_session`` row goes into the
notifications outbox (recipient = coach's Discord id, body = JSON with the
session id). The bot's StoreNotificationsCog then DMs the coach the order,
opens a private channel for buyer and coach in the "Coaching" category, and
posts a "Mark session done" button there.

Money for the coach is paid by services/coaching_payouts.py.
"""

import json
import logging

from repositories.coaching import CoachingRepository
from repositories.store import StoreRepository

logger = logging.getLogger(__name__)

SESSION_CHANNEL = "coaching_session"


def _money(cents: int) -> str:
    return f"${(cents or 0) / 100:,.2f}"


def _site(path: str) -> str:
    from services.store_checkout import _site_url
    return _site_url(path)


def on_order_paid(repo: StoreRepository, order: dict,
                  payment_intent: str | None = None) -> bool:
    """Start the coaching session of a just-paid order. True if it was started."""
    coaching = CoachingRepository(repo)
    if not coaching.mark_session_paid(order["id"], payment_intent):
        return False  # duplicate webhook, or not a coaching order
    session = coaching.get_session_for_order(order["id"])
    if session is None:
        return False
    repo.enqueue_notification(
        order["id"], SESSION_CHANNEL, session["coach_user_id"],
        f"New coaching session: order {order['order_number']}",
        json.dumps({"session_id": session["id"]}),
    )
    repo.log_action("coaching", "system", "session_paid",
                    f"order={order['order_number']} session={session['id']} "
                    f"coach={session['coach_id']}")
    return True


def on_order_refunded(repo: StoreRepository, order: dict) -> None:
    """Tell the coach; if they were already paid for it, tell the store admins."""
    coaching = CoachingRepository(repo)
    session = coaching.get_session_for_order(order["id"])
    if session is None:
        return
    repo.enqueue_notification(
        order["id"], "discord_dm", session["coach_user_id"],
        f"Coaching order {order['order_number']} was refunded",
        f"The coaching session with **{session['buyer_username']}** "
        f"(order {order['order_number']}) was refunded, so it won't be paid out.",
    )
    if session["reversal_needed"]:
        repo.enqueue_notification(
            order["id"], "discord_admin", "store-admins",
            f"Refunded coaching order {order['order_number']} was already paid out",
            f"**{session['coach_name']}** was already paid "
            f"{_money(session['coach_cents'])} for this session "
            f"(Stripe transfer {session['stripe_transfer_id']}). Nothing was taken "
            f"back. To take it back, use Reverse in Store Admin > Coaching.",
        )


def notify_coach_added(repo: StoreRepository, coach: dict) -> None:
    repo.enqueue_notification(
        None, "discord_dm", coach["user_id"],
        "You're a Sorcerers Summit coach",
        "You've been added as a coach in the Summit Store. Players can now pick "
        "you when they book coaching.\n\n"
        "Set up your payouts so you get paid each month (Stripe asks for your "
        f"ID and bank details on its own page): {_site('/coaching')}",
    )
