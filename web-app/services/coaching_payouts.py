"""Paying coaches through Stripe Connect.

Each coach has an Express connected account on Summit's Stripe platform.
They open it themselves from /coaching ("Set up payouts"): Stripe's own page
asks for their identity and bank details, and the site keeps only the
account id. account.updated events (Connect webhook) or "Refresh" tell us
when the account can take transfers.

A payout pays a coach for every payable session (repositories/coaching.py)
with one Stripe transfer per session, made with ``source_transaction`` set
to that order's charge. That ties the money to the buyer's payment, so it
works whatever Summit's available balance is (Stripe's automatic payouts
to Summit's bank don't get in the way). Every transfer carries an
idempotency key, and a session records its transfer once, so a retry can't
pay twice.

Monthly run: once auto pay is on (Store Admin > Coaching), the first tick on
or after day 1 of a month pays every coach for sessions paid before that
month. Coaches with money owed but no payout account get an admin alert.
"""

import fcntl
import logging
import os
import threading
import time
from datetime import datetime, timezone

import stripe

from repositories.coaching import CoachingRepository
from repositories.store import StoreRepository

logger = logging.getLogger(__name__)

CURRENCY = "usd"


def account_ready(account) -> tuple[bool, bool]:
    """(can be paid, finished sign-up) from a Stripe Account object or dict."""
    caps = account.get("capabilities") or {}
    transfers = caps.get("transfers")
    ready = transfers == "active" and bool(account.get("payouts_enabled"))
    return ready, bool(account.get("details_submitted"))


class CoachPayoutService:
    def __init__(self, store_repo: StoreRepository | None = None):
        self.store = store_repo or StoreRepository()
        self.repo = CoachingRepository(self.store)

    @staticmethod
    def is_configured() -> bool:
        from services.store_checkout import STRIPE_SECRET_KEY
        return bool(STRIPE_SECRET_KEY)

    # ------------------------------------------------------------------
    # Coach payout accounts
    # ------------------------------------------------------------------

    def onboarding_link(self, coach: dict, return_url: str, refresh_url: str) -> str:
        """Stripe's sign-up page for the coach, opening their account if needed."""
        account_id = coach.get("stripe_account_id")
        if not account_id:
            account = stripe.Account.create(
                type="express",
                country="US",
                business_type="individual",
                capabilities={"transfers": {"requested": True}},
                business_profile={
                    "product_description": "Sorcery: Contested Realm coaching sessions "
                                           "sold through the Sorcerers Summit store",
                },
                metadata={"coach_id": str(coach["id"]),
                          "discord_id": str(coach["user_id"])},
            )
            account_id = account.id
            self.repo.set_coach_stripe(coach["id"], account_id)
            self.store.log_action("coaching", "system", "coach_account_created",
                                  f"coach={coach['id']} account={account_id}")
        link = stripe.AccountLink.create(
            account=account_id, type="account_onboarding",
            return_url=return_url, refresh_url=refresh_url,
        )
        return link.url

    def refresh_account(self, coach: dict) -> bool:
        if not coach.get("stripe_account_id"):
            return False
        account = stripe.Account.retrieve(coach["stripe_account_id"])
        ready, submitted = account_ready(account)
        self.repo.set_coach_account_status(coach["stripe_account_id"], ready, submitted)
        return ready

    @staticmethod
    def dashboard_link(coach: dict) -> str:
        """Express dashboard, where the coach sees their payouts and bank."""
        return stripe.Account.create_login_link(coach["stripe_account_id"]).url

    # ------------------------------------------------------------------
    # Paying
    # ------------------------------------------------------------------

    def owed(self, paid_before: str | None = None) -> list[dict]:
        """Per coach: what a payout now would pay (payable sessions)."""
        by_coach: dict[int, dict] = {}
        for s in self.repo.payable_sessions(paid_before=paid_before):
            row = by_coach.setdefault(s["coach_id"], {
                "coach_id": s["coach_id"], "coach_name": s["coach_name"],
                "amount_cents": 0, "sessions": 0,
            })
            row["amount_cents"] += s["coach_cents"]
            row["sessions"] += 1
        return list(by_coach.values())

    def _charge_for(self, session: dict) -> str | None:
        pi = session.get("payment_intent")
        if not pi:
            return None
        intent = stripe.PaymentIntent.retrieve(pi)
        charge = intent.get("latest_charge")
        if isinstance(charge, dict):
            charge = charge.get("id")
        return charge

    def pay_coach(self, coach_id: int, actor: str, kind: str = "manual",
                  period: str | None = None, paid_before: str | None = None,
                  note: str = "") -> dict:
        """Pay one coach for everything payable. Returns the payout summary.

        Raises ValueError when there's nothing to pay or no payout account.
        """
        coach = self.repo.get_coach(coach_id)
        if coach is None:
            raise ValueError("Coach not found")
        sessions = self.repo.payable_sessions(coach_id=coach_id, paid_before=paid_before)
        if not sessions:
            raise ValueError(f"Nothing to pay {coach['display_name']} right now")
        if not coach.get("stripe_account_id") or not coach.get("payouts_enabled"):
            raise ValueError(
                f"{coach['display_name']} hasn't finished setting up payouts on Stripe")

        payout_id = self.repo.create_payout(coach_id, kind, period, actor, note)
        paid_cents, paid_count, errors = 0, 0, []
        for s in sessions:
            try:
                params = {
                    "amount": s["coach_cents"],
                    "currency": CURRENCY,
                    "destination": coach["stripe_account_id"],
                    "transfer_group": f"coaching-{s['order_number']}",
                    "description": f"Coaching {s['order_number']} "
                                   f"({', '.join(o['name'] for o in s['options'])})"[:300],
                    "metadata": {"session_id": str(s["id"]), "payout_id": str(payout_id),
                                 "order_number": s["order_number"]},
                }
                charge = self._charge_for(s)
                if charge:
                    params["source_transaction"] = charge
                # Same key for two clicks at once (one transfer); a new key
                # once an attempt has failed, so a fix can be retried
                key = f"summit-coaching-session-{s['id']}"
                if s.get("transfer_error"):
                    key += f"-{s['updated_at']}"
                transfer = stripe.Transfer.create(**params, idempotency_key=key)
            except stripe.StripeError as e:
                message = getattr(e, "user_message", None) or str(e)
                errors.append(f"{s['order_number']}: {message}")
                self.repo.record_transfer_error(s["id"], message)
                logger.error(f"Coach transfer failed for session {s['id']}: {e}")
                continue
            if self.repo.record_transfer(s["id"], payout_id, transfer.id):
                paid_cents += s["coach_cents"]
                paid_count += 1

        status = "paid" if not errors else ("partial" if paid_count else "failed")
        self.repo.finish_payout(payout_id, paid_cents, paid_count, status,
                                "; ".join(errors) or None)
        self.store.log_action(actor, actor, "coach_payout",
                              f"coach={coach_id} payout={payout_id} kind={kind} "
                              f"amount={paid_cents} sessions={paid_count} status={status}")
        if paid_count:
            self.store.enqueue_notification(
                None, "discord_dm", coach["user_id"],
                "Sorcerers Summit coaching payout sent",
                f"You've been paid **${paid_cents / 100:,.2f}** for {paid_count} "
                f"coaching session{'s' if paid_count != 1 else ''}. Stripe sends it "
                f"to your bank on its usual schedule (often 2 business days).",
            )
        if errors:
            self.store.enqueue_notification(
                None, "discord_admin", "store-admins",
                f"Coach payout to {coach['display_name']} had problems",
                "Some transfers didn't go through:\n" + "\n".join(errors[:10]) +
                "\n\nThey stay owed and are tried again on the next payout.",
            )
        return {"payout_id": payout_id, "status": status, "amount_cents": paid_cents,
                "sessions": paid_count, "errors": errors}

    def reverse_session(self, session_id: int, actor: str) -> dict:
        """Take back the transfer of a session refunded after its coach was paid."""
        s = self.repo.get_session(session_id)
        if s is None or not s.get("stripe_transfer_id"):
            raise ValueError("That session wasn't paid out")
        if not s["reversal_needed"]:
            raise ValueError("That session doesn't need a reversal")
        reversal = stripe.Transfer.create_reversal(
            s["stripe_transfer_id"], amount=s["coach_cents"],
            idempotency_key=f"summit-coaching-reversal-{session_id}",
        )
        self.repo.clear_reversal_flag(session_id)
        self.store.log_action(actor, actor, "coach_transfer_reversed",
                              f"session={session_id} transfer={s['stripe_transfer_id']} "
                              f"reversal={reversal.id}")
        return {"reversal_id": reversal.id}

    # ------------------------------------------------------------------
    # Monthly run
    # ------------------------------------------------------------------

    def run_monthly(self, now: datetime | None = None) -> list[dict]:
        """Pay every coach for sessions paid before this month, once a month."""
        now = now or datetime.now(timezone.utc)
        period = now.strftime("%Y-%m")
        if not self.repo.auto_payouts_on() or not self.is_configured():
            return []
        if self.repo.get_setting("last_auto_period") == period:
            return []
        month_start = now.replace(day=1, hour=0, minute=0, second=0,
                                  microsecond=0).isoformat()
        results, not_ready = [], []
        for row in self.owed(paid_before=month_start):
            coach = self.repo.get_coach(row["coach_id"])
            if self.repo.monthly_payout_exists(row["coach_id"], period):
                continue
            if not coach or not coach.get("payouts_enabled"):
                not_ready.append(row)
                continue
            try:
                results.append(self.pay_coach(row["coach_id"], "auto-payout", "monthly",
                                              period, paid_before=month_start))
            except Exception:
                logger.exception(f"Monthly payout failed for coach {row['coach_id']}")
        self.repo.set_setting("last_auto_period", period)
        if not_ready:
            lines = "\n".join(f"{r['coach_name']}: ${r['amount_cents'] / 100:,.2f} "
                              f"({r['sessions']} sessions)" for r in not_ready)
            self.store.enqueue_notification(
                None, "discord_admin", "store-admins",
                "Coaches owed money but not set up for payouts",
                f"These coaches weren't paid this month because they haven't "
                f"finished Stripe sign-up:\n{lines}\n\nThey're paid on the next "
                f"run once they do, or use Pay now in Store Admin > Coaching.",
            )
        return results


# ---------------------------------------------------------------------- #
# Background schedule (one worker at a time via a file lock)              #
# ---------------------------------------------------------------------- #

TICK_SECONDS = 30 * 60
_scheduler_pid = None
_scheduler_lock = threading.Lock()


def _loop() -> None:
    from repositories.store import STORE_DB_PATH
    lock_path = STORE_DB_PATH.with_suffix(".coaching.lock")
    time.sleep(60)
    while True:
        try:
            with open(lock_path, "w") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    pass  # another worker is on it
                else:
                    CoachPayoutService().run_monthly()
        except Exception:
            logger.exception("Coaching payout scheduler iteration failed")
        time.sleep(TICK_SECONDS)


def start_scheduler() -> None:
    """Start the background thread once per process (gunicorn forks workers)."""
    global _scheduler_pid
    if os.environ.get("COACHING_PAYOUT_SCHEDULER", "1") != "1":
        return
    pid = os.getpid()
    if _scheduler_pid == pid:
        return
    with _scheduler_lock:
        if _scheduler_pid == pid:
            return
        threading.Thread(target=_loop, name="coaching-payouts", daemon=True).start()
        _scheduler_pid = pid
