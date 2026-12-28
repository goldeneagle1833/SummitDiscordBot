"""Navigator event fees for the Explorer Series.

After each Explorer Series event, its Navigator pays the Explorer Series LLC
$10 for every player. The player count comes from the event's imported
results: the Navigator's sorcerytcg.com event link carries the same id as the
imported explorer_events row (cardeio_event_id). The LLC absorbs Stripe's
fees, so the Navigator pays exactly $10 x players.

Payment goes through Stripe Checkout on the Explorer Series' own Stripe
account (EXPLORER_STRIPE_SECRET_KEY), with whatever methods that account has
turned on (card, bank/ACH, wallets). Stripe's word is never final on its own:
an Explorer admin ("payment checker") checks the money arrived in Stripe and
presses Confirm. Until then the Navigator is reminded by Discord DM the
morning after the event, on day 3, on day 7 and every day after that. Once
Stripe reports the payment, the Navigator reminders stop and the payment
checkers are DMed to confirm it.

Statuses: unpaid -> processing (a bank payment is settling) -> paid (Stripe
says the money is in) -> confirmed (an admin checked it). An admin can also
confirm a fee paid some other way (cash, check), straight from unpaid.

The web app has no bot token: DMs are queued in store.db notifications
(channel discord_dm) and the bot's store_notifications cog sends them.
"""

import datetime
import fcntl
import json
import logging
import os
import threading
import time
from zoneinfo import ZoneInfo

import stripe

from repositories.explorer import ExplorerRepository
from repositories.explorer_fees import ExplorerFeeRepository
from repositories.store import StoreRepository
from services.explorer import SORCERY_EVENT_URL_RE

logger = logging.getLogger(__name__)

FEE_PER_PLAYER_CENTS = 1000
STRIPE_KEY_ENV = "EXPLORER_STRIPE_SECRET_KEY"
# Fees apply to Season 3 events on. Older events never owed a fee here.
FEES_START_DATE = "2027-03-01"

EASTERN = ZoneInfo("America/New_York")
REMINDER_HOUR_ET = 9
FIRST_REMINDER_DAY = 1
REMINDER_DAYS = (3, 7)
DAILY_AFTER_DAY = 7

CHECKERS_SETTING = "fee_checkers"
NOTIFICATION_TYPE = "explorer_fee"

NAVIGATOR_PATH = "/explorer-series/navigators"
ADMIN_PATH = "/explorer-series/admin/fees"
CHECKOUT_EXPIRES_MINUTES = 60


def _site_url(path: str) -> str:
    from services.store_checkout import _site_url as store_site_url
    return store_site_url(path)


def dollars(cents: int | None) -> str:
    cents = int(cents or 0)
    return f"${cents // 100:,}" if cents % 100 == 0 else f"${cents / 100:,.2f}"


def event_id_from_url(url: str | None) -> str | None:
    match = SORCERY_EVENT_URL_RE.match((url or "").strip())
    return match.group(1) if match else None


def navigator_name(app: dict) -> str:
    name = " ".join(p for p in (app.get("first_name"), app.get("last_name")) if p).strip()
    return name or app.get("discord_handle") or "A Navigator"


def _player_count(event: dict) -> int:
    return int(event.get("total_players") or event.get("result_count") or 0)


def _event_day(app: dict, event: dict) -> str | None:
    day = (event.get("event_date") or "")[:10] or (app.get("confirmed_date") or "")[:10]
    return day or None


# ── Working out what each Navigator owes ─────────────────────────────────────

def fee_rows(repo: ExplorerFeeRepository | None = None) -> list[dict]:
    """Every fee that is due or paid: approved events whose results are in."""
    repo = repo or ExplorerFeeRepository()
    apps = repo.approved_events_with_links()
    payments = repo.all()
    # Once a fee is under way (reminded, checkout started, confirmed) its
    # event is locked: editing the link later can't change or hide the fee,
    # and nobody else's link can claim that event.
    locked = {a: p["cardeio_event_id"] for a, p in payments.items() if p.get("cardeio_event_id")}
    claimed = set(locked.values())
    ids = {}
    for a in apps:
        if a["id"] in locked:
            ids[a["id"]] = locked[a["id"]]
        else:
            event_id = event_id_from_url(a["event_url"])
            ids[a["id"]] = None if event_id in claimed else event_id
    events = repo.events_by_cardeio_ids(sorted({i for i in ids.values() if i}))

    rows = []
    for app in apps:
        event = events.get(ids[app["id"]] or "")
        if not event:
            continue
        payment = payments.get(app["id"]) or {}
        day = _event_day(app, event)
        if not day or (day < FEES_START_DATE and not payment.get("cardeio_event_id")):
            continue
        status = payment.get("status") or "unpaid"
        players = _player_count(event)
        if status == "unpaid" or payment.get("amount_cents") is None:
            amount = players * FEE_PER_PLAYER_CENTS
        else:
            # Once a payment is under way, the amount it was for stays put
            players = payment.get("player_count") or players
            amount = payment["amount_cents"]
        rows.append({
            "application_id": app["id"],
            "cardeio_event_id": event["cardeio_event_id"],
            "navigator": navigator_name(app),
            "discord_user_id": app.get("discord_user_id"),
            "discord_handle": app.get("discord_handle"),
            "email": app.get("email"),
            "store": app.get("lgs_name"),
            "city": app.get("city"),
            "state": app.get("state"),
            "event_name": event.get("event_name"),
            "event_date": day,
            "event_url": app.get("event_url"),
            "player_count": players,
            "amount_cents": amount,
            "status": status,
            "paid_at": payment.get("paid_at"),
            "confirmed_at": payment.get("confirmed_at"),
            "confirmed_by": payment.get("confirmed_by"),
            "note": payment.get("note"),
            "reminders_sent": payment.get("reminders_sent") or 0,
            "last_reminder_on": payment.get("last_reminder_on"),
            "stripe_session_id": payment.get("stripe_session_id"),
        })
    rows.sort(key=lambda r: (r["event_date"], r["application_id"]))
    return rows


def fee_for(application_id: int, repo: ExplorerFeeRepository | None = None) -> dict | None:
    for row in fee_rows(repo):
        if row["application_id"] == application_id:
            return row
    return None


def lock_event(row: dict, repo: ExplorerFeeRepository | None = None) -> None:
    """Tie the fee to its event for good (see fee_rows)."""
    repo = repo or ExplorerFeeRepository()
    payment = repo.ensure(row["application_id"])
    if not payment.get("cardeio_event_id"):
        repo.update(row["application_id"], cardeio_event_id=row["cardeio_event_id"])


def is_locked(application_id: int, repo: ExplorerFeeRepository | None = None) -> bool:
    payment = (repo or ExplorerFeeRepository()).get(application_id)
    return bool(payment and payment.get("cardeio_event_id"))


def navigator_view(row: dict | None) -> dict:
    """What the Navigator sees: no other Navigator's data, no Stripe ids."""
    if not row:
        return {"due": False}
    return {
        "due": True,
        "event_name": row["event_name"],
        "event_date": row["event_date"],
        "player_count": row["player_count"],
        "per_player_cents": FEE_PER_PLAYER_CENTS,
        "amount_cents": row["amount_cents"],
        "status": row["status"],
        "paid_at": row["paid_at"],
        "confirmed_at": row["confirmed_at"],
        "can_pay": row["status"] == "unpaid" and row["amount_cents"] > 0 and is_configured(),
    }


# ── Stripe ───────────────────────────────────────────────────────────────────

def is_configured() -> bool:
    return bool(os.environ.get(STRIPE_KEY_ENV))


def _stripe_key() -> str:
    key = os.environ.get(STRIPE_KEY_ENV, "")
    if not key:
        raise LookupError("Explorer Series payments aren't set up yet")
    return key


def start_checkout(row: dict, repo: ExplorerFeeRepository | None = None) -> str:
    """Stripe Checkout link for the Navigator's fee. Reuses an open session."""
    repo = repo or ExplorerFeeRepository()
    key = _stripe_key()
    application_id = row["application_id"]
    lock_event(row, repo)
    payment = repo.ensure(application_id)
    if payment["status"] != "unpaid":
        raise ValueError("This fee is already paid.")
    if row["amount_cents"] <= 0:
        raise ValueError("There's nothing to pay for this event.")

    old = payment.get("stripe_session_id")
    if old:
        # Never start a second payment while the first could still be paid:
        # if Stripe can't tell us, or can't close it, stop here.
        existing = stripe.checkout.Session.retrieve(old, api_key=key)
        if existing.get("status") == "open" and existing.get("amount_total") == row["amount_cents"]:
            return existing["url"]
        if existing.get("status") == "complete":
            apply_session(existing, repo)
            raise ValueError("This fee is already paid.")
        if existing.get("status") == "open":
            stripe.checkout.Session.expire(old, api_key=key)

    when = row["event_date"]
    description = f"{row['store']} event on {when}: {row['player_count']} players x $10"
    metadata = {"kind": "explorer_fee", "application_id": str(application_id)}
    session = stripe.checkout.Session.create(
        api_key=key,
        mode="payment",
        line_items=[{
            "price_data": {
                "currency": "usd",
                "product_data": {
                    "name": "Explorer Series event fee ($10 per player)",
                    "description": description,
                },
                "unit_amount": FEE_PER_PLAYER_CENTS,
            },
            "quantity": row["player_count"],
        }],
        customer_email=(row.get("email") or None),
        metadata=metadata,
        payment_intent_data={"metadata": metadata, "description": description},
        success_url=_site_url(
            f"{NAVIGATOR_PATH}?fee={application_id}&session_id={{CHECKOUT_SESSION_ID}}"
        ),
        cancel_url=_site_url(f"{NAVIGATOR_PATH}?fee={application_id}"),
        expires_at=int(time.time()) + CHECKOUT_EXPIRES_MINUTES * 60,
    )
    repo.update(
        application_id,
        stripe_session_id=session["id"],
        player_count=row["player_count"],
        amount_cents=row["amount_cents"],
    )
    return session["url"]


def apply_session(session_obj, repo: ExplorerFeeRepository | None = None,
                  etype: str | None = None) -> dict:
    """Move a fee along from a Stripe Checkout Session (webhook or a check).

    Only the session saved on the fee counts, and only for the amount saved
    with it, so a session can't settle some other Navigator's fee.
    """
    repo = repo or ExplorerFeeRepository()
    obj = session_obj if isinstance(session_obj, dict) else json.loads(str(session_obj))
    session_id = obj.get("id")
    payment = repo.get_by_session(session_id) if session_id else None
    if not payment:
        # A session that was replaced (two clicks at once) but still paid.
        # Events reaching here are signed by the Explorer account itself.
        try:
            app_id = int((obj.get("metadata") or {}).get("application_id") or 0)
        except (TypeError, ValueError):
            app_id = 0
        payment = repo.get(app_id) if app_id else None
        if not payment or payment["status"] not in ("unpaid", "processing") or etype in (
            "checkout.session.expired", "checkout.session.async_payment_failed"
        ):
            if session_id:
                logger.error("Explorer fee event for unknown session %s", session_id)
            return {"handled": False, "reason": "fee not found"}
        logger.warning("Explorer fee %s paid through replaced session %s", app_id, session_id)
        repo.update(app_id, stripe_session_id=session_id)
    application_id = payment["application_id"]
    if obj.get("amount_total") is not None and obj.get("amount_total") != payment.get("amount_cents"):
        logger.error("Explorer fee session %s amount %s != saved %s",
                     session_id, obj.get("amount_total"), payment.get("amount_cents"))
        return {"handled": False, "reason": "amount mismatch"}

    now = _now()
    if etype == "checkout.session.async_payment_failed":
        repo.move_status(application_id, ("processing",), status="unpaid", stripe_session_id=None)
        return {"handled": True, "reason": "explorer fee bank payment failed"}
    if etype == "checkout.session.expired":
        repo.move_status(application_id, ("unpaid",), stripe_session_id=None)
        return {"handled": True, "reason": "explorer fee session expired"}

    if obj.get("payment_status") == "paid":
        if repo.move_status(application_id, ("unpaid", "processing"), status="paid", paid_at=now):
            tell_checkers_in_background(application_id)
        return {"handled": True, "reason": "explorer fee paid"}
    if obj.get("status") == "complete":
        repo.move_status(application_id, ("unpaid",), status="processing")
        return {"handled": True, "reason": "explorer fee processing"}
    return {"handled": False, "reason": "not paid"}


def handle_stripe_event(etype: str, obj: dict) -> dict:
    """Called by the Explorer storefront's webhook for explorer_fee sessions."""
    if etype in (
        "checkout.session.completed",
        "checkout.session.async_payment_succeeded",
        "checkout.session.async_payment_failed",
        "checkout.session.expired",
    ):
        return apply_session(obj, etype=etype)
    return {"handled": False, "reason": f"ignored event {etype}"}


def check_session(application_id: int, session_id: str,
                  repo: ExplorerFeeRepository | None = None) -> None:
    """Back from Checkout: ask Stripe, rather than wait for the webhook."""
    repo = repo or ExplorerFeeRepository()
    payment = repo.get(application_id)
    if not payment or payment.get("stripe_session_id") != session_id:
        return
    try:
        session = stripe.checkout.Session.retrieve(session_id, api_key=_stripe_key())
    except (stripe.StripeError, LookupError):
        logger.warning("Could not check Explorer fee session %s", session_id, exc_info=True)
        return
    apply_session(session, repo)


def recheck_processing(repo: ExplorerFeeRepository | None = None) -> None:
    """Bank payments settle days later; catch them if a webhook was missed."""
    repo = repo or ExplorerFeeRepository()
    if not is_configured():
        return
    for payment in repo.with_status("processing"):
        session_id = payment.get("stripe_session_id")
        if session_id:
            try:
                session = stripe.checkout.Session.retrieve(session_id, api_key=_stripe_key())
                apply_session(session, repo)
            except stripe.StripeError:
                logger.warning("Could not recheck Explorer fee %s", session_id, exc_info=True)


# ── Admin confirmation ───────────────────────────────────────────────────────

def confirm(application_id: int, confirmed_by: str, note: str = "",
            repo: ExplorerFeeRepository | None = None) -> bool:
    repo = repo or ExplorerFeeRepository()
    row = fee_for(application_id, repo)
    if not row:
        return False
    lock_event(row, repo)
    changed = repo.move_status(
        application_id, ("unpaid", "processing", "paid"),
        status="confirmed", confirmed_at=_now(), confirmed_by=confirmed_by,
        note=(note or None),
        player_count=row["player_count"], amount_cents=row["amount_cents"],
    )
    if changed:
        _send_to(
            [row["discord_user_id"]],
            "Explorer Series fee received",
            f"Thanks! The Explorer Series has confirmed your {dollars(row['amount_cents'])} "
            f"event fee for {row['store']} ({row['event_date']}). No more reminders.",
        )
    return changed


def undo_confirm(application_id: int, repo: ExplorerFeeRepository | None = None) -> bool:
    """Put a fee confirmed by mistake back. Back to paid if Stripe had it."""
    repo = repo or ExplorerFeeRepository()
    payment = repo.get(application_id)
    if not payment or payment["status"] != "confirmed":
        return False
    back = "paid" if payment.get("paid_at") else "unpaid"
    return repo.move_status(application_id, ("confirmed",), status=back,
                            confirmed_at=None, confirmed_by=None)


# ── Payment checkers ─────────────────────────────────────────────────────────

def checker_ids() -> list[str]:
    """Who checks Stripe: the chosen Explorer admins, else every Explorer admin."""
    repo = ExplorerRepository()
    admins = [str(a.get("discord_user_id")) for a in repo.get_explorer_admins()
              if a.get("discord_user_id")]
    try:
        chosen = json.loads(repo.get_setting(CHECKERS_SETTING) or "[]")
    except (TypeError, ValueError):
        chosen = []
    chosen = [str(c) for c in chosen if str(c) in admins]
    return chosen or admins


def chosen_checker_ids() -> list[str]:
    try:
        return [str(c) for c in json.loads(ExplorerRepository().get_setting(CHECKERS_SETTING) or "[]")]
    except (TypeError, ValueError):
        return []


def set_checkers(ids: list[str]) -> list[str]:
    admins = {str(a.get("discord_user_id")) for a in ExplorerRepository().get_explorer_admins()}
    clean = [str(i) for i in ids if str(i) in admins]
    ExplorerRepository().set_setting(CHECKERS_SETTING, json.dumps(clean))
    return clean


def tell_checkers(application_id: int) -> int:
    row = fee_for(application_id)
    if not row:
        return 0
    repo = ExplorerFeeRepository()
    sent = _send_to(
        checker_ids(),
        f"Check Stripe: {dollars(row['amount_cents'])} from {row['navigator']}",
        f"Stripe says {row['navigator']} ({row['store']}, {row['city']}, {row['state']}) paid "
        f"{dollars(row['amount_cents'])} for their {row['event_date']} event "
        f"({row['player_count']} players x $10).\n\n"
        f"Please sign in to the Explorer Series Stripe account (https://dashboard.stripe.com/payments), "
        f"check the {dollars(row['amount_cents'])} arrived, then press Confirm here: "
        f"{_site_url(ADMIN_PATH)}",
    )
    repo.update(application_id, checkers_told_at=_now())
    return sent


def tell_checkers_in_background(application_id: int) -> None:
    def run():
        try:
            tell_checkers(application_id)
        except Exception:
            logger.exception("Could not tell Explorer payment checkers about %s", application_id)

    threading.Thread(target=run, daemon=True).start()


# ── Navigator reminders ──────────────────────────────────────────────────────

def reminder_due(row: dict, today: datetime.date) -> bool:
    """Morning after the event, day 3, day 7, then every day until paid.

    A fee whose results came in late gets its first reminder straight away.
    """
    if row["status"] != "unpaid" or row["amount_cents"] <= 0:
        return False
    try:
        days = (today - datetime.date.fromisoformat(row["event_date"])).days
    except ValueError:
        return False
    if days < FIRST_REMINDER_DAY or row.get("last_reminder_on") == today.isoformat():
        return False
    if not row.get("reminders_sent"):
        return True
    return days in REMINDER_DAYS or days > DAILY_AFTER_DAY


def reminder_text(row: dict, today: datetime.date) -> tuple[str, str]:
    days = (today - datetime.date.fromisoformat(row["event_date"])).days
    when = "yesterday" if days == 1 else f"{days} days ago"
    subject = f"Explorer Series event fee: {dollars(row['amount_cents'])} due"
    body = (
        f"Thanks for running the Explorer Series event at {row['store']} {when}! "
        f"Your event had {row['player_count']} players, so the event fee is "
        f"{row['player_count']} x $10 = {dollars(row['amount_cents'])}.\n\n"
        f"Pay it on your Navigator page: {_site_url(NAVIGATOR_PATH)}\n"
        f"You can pay by card or bank transfer. Reminders stop once the payment is in."
    )
    return subject, body


def send_reminders(now: datetime.datetime | None = None,
                   repo: ExplorerFeeRepository | None = None) -> int:
    """Send today's reminders. Runs from 9 AM Eastern; safe to call often."""
    repo = repo or ExplorerFeeRepository()
    now = (now or datetime.datetime.now(EASTERN)).astimezone(EASTERN)
    if now.hour < REMINDER_HOUR_ET:
        return 0
    today = now.date()
    sent = 0
    for row in fee_rows(repo):
        if not reminder_due(row, today):
            continue
        lock_event(row, repo)
        subject, body = reminder_text(row, today)
        _send_to([row["discord_user_id"]], subject, body)
        repo.update(
            row["application_id"],
            reminders_sent=(row.get("reminders_sent") or 0) + 1,
            last_reminder_on=today.isoformat(),
        )
        sent += 1
    if sent:
        logger.info("Sent %s Explorer fee reminder(s)", sent)
    return sent


# ── Delivery ─────────────────────────────────────────────────────────────────

def _send_to(user_ids: list[str | None], subject: str, body: str) -> int:
    """Discord DM (sent by the bot) plus a bell notification on the site."""
    store = StoreRepository()
    sent = 0
    for user_id in user_ids:
        user_id = str(user_id or "").strip()
        if not user_id:
            continue
        try:
            store.create_web_notification(user_id, NOTIFICATION_TYPE, subject, body[:500])
            if user_id.isdigit():
                store.enqueue_notification(None, "discord_dm", user_id, subject, body)
                sent += 1
        except Exception:
            logger.exception("Could not queue Explorer fee message to %s", user_id)
    return sent


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


# ── Background schedule (one worker at a time via a file lock) ───────────────

TICK_SECONDS = 30 * 60
_scheduler_pid = None
_scheduler_lock = threading.Lock()


def run_once() -> None:
    recheck_processing()
    send_reminders()


def _loop() -> None:
    import webapp_config
    lock_path = str(webapp_config.EXPLORER_DB_PATH) + ".fees.lock"
    time.sleep(90)
    while True:
        try:
            with open(lock_path, "w") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    pass  # another worker is on it
                else:
                    run_once()
        except Exception:
            logger.exception("Explorer fee scheduler iteration failed")
        time.sleep(TICK_SECONDS)


def start_scheduler() -> None:
    """Start the background thread once per process (gunicorn forks workers)."""
    global _scheduler_pid
    if os.environ.get("EXPLORER_FEE_SCHEDULER", "1") != "1":
        return
    pid = os.getpid()
    if _scheduler_pid == pid:
        return
    with _scheduler_lock:
        if _scheduler_pid == pid:
            return
        threading.Thread(target=_loop, name="explorer-fees", daemon=True).start()
        _scheduler_pid = pid
