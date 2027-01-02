"""Paying coaches through Stripe Connect.

Each coach has a connected account on Summit's Stripe platform, made with
Stripe's Accounts v2 API as a "recipient" (it can only receive transfers
from Summit) with the Express dashboard. Stripe refuses the old v1
``type=express`` accounts for platforms that carry losses, so v2 it is.
Summit is the losses and fees collector, as a marketplace paying sellers
with separate charges and transfers. Coaches open it themselves from
/coaching ("Set up payouts"): Stripe's own page asks for their identity
and bank details, and the site keeps only the account id. account.updated
events (Connect webhook) or "Check again" tell us when it can be paid.

The v2 calls go over plain HTTPS (``_v2``) so they don't depend on the
installed stripe-python version; transfers stay on v1.

A payout pays a coach for every payable session (repositories/coaching.py)
with one Stripe transfer per session, made with ``source_transaction`` set
to that order's charge. That ties the money to the buyer's payment, so it
works whatever Summit's available balance is (Stripe's automatic payouts
to Summit's bank don't get in the way). Every transfer carries an
idempotency key, and a session records its transfer once, so a retry can't
pay twice.

PSO (the partner) gets its cut of every session the same way, to its own
connected account (a company Express account opened from a private setup
link Store Admin gives out), or an admin records it as paid outside Stripe.

Monthly run: once auto pay is on (Store Admin > Coaching), the first tick on
or after day 1 of a month pays every coach for sessions paid before that
month, and PSO for its cut of the same sessions. Anyone owed money without
a payout account gets an admin alert.
"""

import fcntl
import logging
import os
import threading
import time
from datetime import datetime, timezone

import requests
import stripe

from repositories.coaching import PARTNER_NAME, CoachingRepository
from repositories.store import StoreRepository
from utils.stripe_objects import stripe_get, stripe_id

logger = logging.getLogger(__name__)

CURRENCY = "usd"
STRIPE_V2_URL = "https://api.stripe.com/v2"
STRIPE_V2_VERSION = os.environ.get("STRIPE_V2_API_VERSION", "2026-11-18.endive")
RECIPIENT_INCLUDE = ["configuration.recipient", "requirements"]


def _v2(method: str, path: str, body: dict | None = None,
        params: list | None = None) -> dict:
    """Call Stripe's v2 API. Raises stripe.InvalidRequestError with Stripe's reason."""
    from services.store_checkout import STRIPE_SECRET_KEY
    resp = requests.request(
        method, f"{STRIPE_V2_URL}{path}", json=body, params=params, timeout=30,
        headers={"Authorization": f"Bearer {STRIPE_SECRET_KEY}",
                 "Stripe-Version": STRIPE_V2_VERSION},
    )
    try:
        data = resp.json()
    except ValueError:
        data = {}
    if resp.status_code >= 400:
        err = data.get("error") or {}
        message = err.get("message") or f"Stripe answered {resp.status_code}"
        raise stripe.InvalidRequestError(message, None, http_status=resp.status_code)
    return data


def create_recipient_account(email: str, display_name: str, entity_type: str,
                             description: str) -> str:
    """A v2 recipient account with the Express dashboard. Returns its id."""
    account = _v2("POST", "/core/accounts", {
        "contact_email": email,
        "display_name": display_name[:100],
        "dashboard": "express",
        "identity": {"country": "us", "entity_type": entity_type},
        "defaults": {"responsibilities": {"fees_collector": "application",
                                          "losses_collector": "application"}},
        "configuration": {"recipient": {"capabilities": {
            "stripe_balance": {"stripe_transfers": {"requested": True}}}}},
        "metadata": {"purpose": description[:200]},
        "include": RECIPIENT_INCLUDE,
    })
    return account["id"]


def onboarding_url(account_id: str, return_url: str, refresh_url: str) -> str:
    link = _v2("POST", "/core/account_links", {
        "account": account_id,
        "use_case": {"type": "account_onboarding", "account_onboarding": {
            "return_url": return_url, "refresh_url": refresh_url}},
    })
    return link["url"]


def fetch_account_status(account_id: str) -> tuple[bool, bool]:
    """(can be paid, finished sign-up) for a v2 recipient account."""
    account = _v2("GET", f"/core/accounts/{account_id}",
                  params=[("include", i) for i in RECIPIENT_INCLUDE])
    return recipient_ready(account)


def recipient_ready(account: dict) -> tuple[bool, bool]:
    transfers = (((((account.get("configuration") or {}).get("recipient") or {})
                   .get("capabilities") or {}).get("stripe_balance") or {})
                 .get("stripe_transfers") or {})
    ready = transfers.get("status") == "active"
    summary = (account.get("requirements") or {}).get("summary") or {}
    deadline = summary.get("minimum_deadline") or {}
    submitted = ready or deadline.get("status") in (None, "eventually_due")
    return ready, bool(submitted)


def account_ready(account) -> tuple[bool, bool]:
    """(can be paid, finished sign-up) from a Stripe Account object or dict."""
    caps = account.get("capabilities") or {}
    transfers = caps.get("transfers")
    ready = transfers == "active" and bool(account.get("payouts_enabled"))
    if not ready and account.get("configuration"):
        return recipient_ready(account)  # a v2 account object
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

    def onboarding_link(self, coach: dict, return_url: str, refresh_url: str,
                        email: str = "") -> str:
        """Stripe's sign-up page for the coach, opening their account if needed."""
        account_id = coach.get("stripe_account_id")
        if not account_id:
            if not email:
                raise ValueError("Enter the email Stripe should use for you")
            account_id = create_recipient_account(
                email, coach["display_name"], "individual",
                f"Summit coach {coach['id']} (Discord {coach['user_id']}): "
                f"coaching sessions sold through the Sorcerers Summit store")
            self.repo.set_coach_stripe(coach["id"], account_id)
            self.store.log_action("coaching", "system", "coach_account_created",
                                  f"coach={coach['id']} account={account_id}")
        return onboarding_url(account_id, return_url, refresh_url)

    def refresh_account(self, coach: dict) -> bool:
        if not coach.get("stripe_account_id"):
            return False
        ready, submitted = fetch_account_status(coach["stripe_account_id"])
        self.repo.set_coach_account_status(coach["stripe_account_id"], ready, submitted)
        return ready

    @staticmethod
    def dashboard_link(coach: dict) -> str:
        """Express dashboard, where the coach sees their payouts and bank."""
        return stripe.Account.create_login_link(coach["stripe_account_id"]).url

    # ------------------------------------------------------------------
    # Partner (PSO) payout account
    # ------------------------------------------------------------------

    def partner_onboarding_link(self, return_url: str, refresh_url: str,
                                email: str = "") -> str:
        """Stripe's sign-up page for PSO's company account, opening it if needed."""
        account_id = self.repo.partner_account()["stripe_account_id"]
        if not account_id:
            if not email:
                raise ValueError("Enter the email Stripe should use for your company")
            account_id = create_recipient_account(
                email, PARTNER_NAME, "company",
                f"{PARTNER_NAME}: replay service share of Sorcerers Summit coaching")
            self.repo.set_setting("partner_stripe_account_id", account_id)
            self.repo.set_partner_account_status(account_id, False, False)
            self.store.log_action("coaching", "system", "partner_account_created",
                                  f"account={account_id}")
        return onboarding_url(account_id, return_url, refresh_url)

    def refresh_partner(self) -> bool:
        account_id = self.repo.partner_account()["stripe_account_id"]
        if not account_id:
            return False
        ready, submitted = fetch_account_status(account_id)
        self.repo.set_partner_account_status(account_id, ready, submitted)
        return ready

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
        # Not intent.get(): Stripe objects aren't dicts in stripe-python 12+
        return stripe_id(stripe_get(intent, "latest_charge"))

    def partner_owed(self, paid_before: str | None = None) -> dict:
        sessions = self.repo.partner_payable_sessions(paid_before=paid_before)
        return {"amount_cents": sum(s["partner_cents"] for s in sessions),
                "sessions": len(sessions)}

    def _transfer_sessions(self, sessions: list[dict], destination: str, payout_id: int,
                           partner: bool) -> tuple[int, int, list[str]]:
        """One transfer per session to destination. (cents paid, count, errors)."""
        cents_key = "partner_cents" if partner else "coach_cents"
        error_key = "partner_transfer_error" if partner else "transfer_error"
        key_prefix = "summit-coaching-pso" if partner else "summit-coaching-session"
        record = (self.repo.record_partner_transfer if partner
                  else self.repo.record_transfer)
        record_error = (self.repo.record_partner_transfer_error if partner
                        else self.repo.record_transfer_error)
        paid_cents, paid_count, errors = 0, 0, []
        for s in sessions:
            what = f"{PARTNER_NAME} share of coaching" if partner else "Coaching"
            try:
                params = {
                    "amount": s[cents_key],
                    "currency": CURRENCY,
                    "destination": destination,
                    "transfer_group": f"coaching-{s['order_number']}",
                    "description": f"{what} {s['order_number']} "
                                   f"({', '.join(o['name'] for o in s['options'])})"[:300],
                    "metadata": {"session_id": str(s["id"]), "payout_id": str(payout_id),
                                 "order_number": s["order_number"],
                                 "payee": "partner" if partner else "coach"},
                }
                charge = self._charge_for(s)
                if charge:
                    params["source_transaction"] = charge
                # Same key for two clicks at once (one transfer); a new key
                # once an attempt has failed, so a fix can be retried
                key = f"{key_prefix}-{s['id']}"
                if s.get(error_key):
                    key += f"-{s['updated_at']}"
                transfer = stripe.Transfer.create(**params, idempotency_key=key)
            except stripe.StripeError as e:
                message = getattr(e, "user_message", None) or str(e)
                errors.append(f"{s['order_number']}: {message}")
                record_error(s["id"], message)
                logger.error(f"Coaching transfer failed for session {s['id']} "
                             f"(partner={partner}): {e}")
                continue
            except Exception as e:
                # A bug on our side (not a Stripe refusal). The session stays
                # owed and the payout is still finished as failed instead of
                # sitting on "Sending". No record_error: the idempotency key
                # stays the same, so if Stripe did make a transfer, a retry
                # gets that one back rather than paying twice.
                errors.append(f"{s['order_number']}: payout error on our side "
                              f"({type(e).__name__}), nothing was sent")
                logger.exception(f"Coaching transfer crashed for session {s['id']} "
                                 f"(partner={partner})")
                continue
            if record(s["id"], payout_id, transfer.id):
                paid_cents += s[cents_key]
                paid_count += 1
        return paid_cents, paid_count, errors

    def _transfer_sessions_safely(self, sessions: list[dict], destination: str,
                                  payout_id: int, partner: bool) -> tuple[int, int, list[str]]:
        """_transfer_sessions, but a crash still closes the payout row as failed."""
        try:
            return self._transfer_sessions(sessions, destination, payout_id, partner)
        except Exception as e:
            self.repo.finish_payout(payout_id, 0, 0, "failed",
                                    f"Stopped by an error on our side ({type(e).__name__})")
            raise

    def pay_partner(self, actor: str, kind: str = "manual", period: str | None = None,
                    paid_before: str | None = None, note: str = "") -> dict:
        """Pay PSO its cut of everything payable. Raises ValueError if it can't."""
        sessions = self.repo.partner_payable_sessions(paid_before=paid_before)
        if not sessions:
            raise ValueError(f"Nothing to pay {PARTNER_NAME} right now")
        account = self.repo.partner_account()
        if not account["stripe_account_id"] or not account["payouts_enabled"]:
            raise ValueError(f"{PARTNER_NAME} hasn't finished setting up payouts on Stripe")
        payout_id = self.repo.create_payout(None, kind, period, actor, note, payee="partner")
        paid_cents, paid_count, errors = self._transfer_sessions_safely(
            sessions, account["stripe_account_id"], payout_id, partner=True)
        status = "paid" if not errors else ("partial" if paid_count else "failed")
        self.repo.finish_payout(payout_id, paid_cents, paid_count, status,
                                "; ".join(errors) or None)
        self.store.log_action(actor, actor, "partner_payout",
                              f"payout={payout_id} kind={kind} amount={paid_cents} "
                              f"sessions={paid_count} status={status}")
        if errors:
            self.store.enqueue_notification(
                None, "discord_admin", "store-admins",
                f"{PARTNER_NAME} coaching payout had problems",
                "Some transfers didn't go through:\n" + "\n".join(errors[:10]) +
                "\n\nThey stay owed and are tried again on the next payout.",
            )
        return {"payout_id": payout_id, "status": status, "amount_cents": paid_cents,
                "sessions": paid_count, "errors": errors}

    def record_partner_paid_outside(self, actor: str, note: str = "") -> dict:
        """PSO was paid another way (bank transfer, invoice): mark its cut paid."""
        sessions = self.repo.partner_payable_sessions()
        if not sessions:
            raise ValueError(f"Nothing owed to {PARTNER_NAME} right now")
        payout_id = self.repo.create_payout(None, "outside", None, actor, note,
                                            payee="partner")
        paid_cents, paid_count = 0, 0
        for s in sessions:
            if self.repo.record_partner_transfer(s["id"], payout_id, f"manual-{payout_id}"):
                paid_cents += s["partner_cents"]
                paid_count += 1
        self.repo.finish_payout(payout_id, paid_cents, paid_count, "paid")
        self.store.log_action(actor, actor, "partner_paid_outside",
                              f"payout={payout_id} amount={paid_cents} sessions={paid_count}")
        return {"payout_id": payout_id, "status": "paid", "amount_cents": paid_cents,
                "sessions": paid_count, "errors": []}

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
        paid_cents, paid_count, errors = self._transfer_sessions_safely(
            sessions, coach["stripe_account_id"], payout_id, partner=False)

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
        """Take back the transfers of a session refunded after it was paid out.

        Reverses the coach's transfer and PSO's (when PSO was paid through
        Stripe; a cut paid outside Stripe has to be settled with PSO).
        """
        s = self.repo.get_session(session_id)
        if s is None or not (s.get("stripe_transfer_id") or s.get("partner_transfer_id")):
            raise ValueError("That session wasn't paid out")
        if not s["reversal_needed"]:
            raise ValueError("That session doesn't need a reversal")
        reversal_ids = []
        if s.get("stripe_transfer_id"):
            reversal = stripe.Transfer.create_reversal(
                s["stripe_transfer_id"], amount=s["coach_cents"],
                idempotency_key=f"summit-coaching-reversal-{session_id}",
            )
            reversal_ids.append(reversal.id)
        partner_transfer = s.get("partner_transfer_id") or ""
        if partner_transfer.startswith("tr_"):
            reversal = stripe.Transfer.create_reversal(
                partner_transfer, amount=s["partner_cents"],
                idempotency_key=f"summit-coaching-pso-reversal-{session_id}",
            )
            reversal_ids.append(reversal.id)
        self.repo.clear_reversal_flag(session_id)
        self.store.log_action(actor, actor, "coach_transfer_reversed",
                              f"session={session_id} reversals={','.join(reversal_ids)}")
        return {"reversal_ids": reversal_ids,
                "partner_paid_outside": partner_transfer.startswith("manual-")}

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
        partner_due = self.partner_owed(paid_before=month_start)
        if partner_due["sessions"] and not self.repo.partner_monthly_payout_exists(period):
            if self.repo.partner_account()["payouts_enabled"]:
                try:
                    results.append(self.pay_partner("auto-payout", "monthly", period,
                                                    paid_before=month_start))
                except Exception:
                    logger.exception("Monthly PSO payout failed")
            else:
                not_ready.append({"coach_name": PARTNER_NAME, **partner_due})
        self.repo.set_setting("last_auto_period", period)
        if not_ready:
            lines = "\n".join(f"{r['coach_name']}: ${r['amount_cents'] / 100:,.2f} "
                              f"({r['sessions']} sessions)" for r in not_ready)
            self.store.enqueue_notification(
                None, "discord_admin", "store-admins",
                "Coaching payees owed money but not set up for payouts",
                f"These weren't paid this month because they haven't finished "
                f"Stripe sign-up:\n{lines}\n\nThey're paid on the next run once "
                f"they do, or use Pay now in Store Admin > Coaching.",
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
                    try:
                        # Invited sellers are paid on the same tick and lock
                        from services.seller_payouts import SellerPayoutService
                        SellerPayoutService().run_auto()
                    except Exception:
                        logger.exception("Seller payout run failed")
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
