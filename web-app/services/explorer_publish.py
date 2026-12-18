"""Publishing Explorer Series application decisions to applicants.

Approving or rejecting an application is Council-internal until an Explorer
admin publishes. Publishing reveals each new decision on the applicant's
application page, drops a notification in their site bell, queues a
Discord DM, and emails the address on the application. The DM/email text is
set by Explorer admins (explorer_settings key "decision_messages").

Both notifications go through the store's notification tables in store.db:
the bot's StoreNotificationsCog already polls that outbox for discord_dm rows
(the web app has no bot token of its own), and the nav bell already reads
web_notifications.
"""

import json
import logging
import re
import threading

from repositories.explorer_applications import (
    DECIDED_STATUSES,
    ExplorerApplicationRepository,
)
from repositories.store import StoreRepository
from services.explorer_notifications import PUBLIC_SITE_URL

logger = logging.getLogger(__name__)

APPLICATION_PATH = "/explorer-series/host"

WEB_NOTIFICATION_TYPE = "explorer_application"

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def application_url() -> str:
    return f"{PUBLIC_SITE_URL.rstrip('/')}{APPLICATION_PATH}"


def _can_dm(discord_user_id: str | None) -> bool:
    """Only real Discord accounts can be DMed; Google logins have no snowflake."""
    return bool(discord_user_id) and str(discord_user_id).isdigit()


def summarize(changes: list[dict]) -> dict:
    """What a publish would do, for the confirmation prompt."""
    approved = sum(1 for c in changes if c["status"] == "approved")
    rejected = sum(1 for c in changes if c["status"] == "rejected")
    decided = [c for c in changes if c["status"] in DECIDED_STATUSES]
    return {
        "approved": approved,
        "rejected": rejected,
        # Published decisions the Council has since reopened.
        "withdrawn": len(changes) - len(decided),
        # Admin-added candidates never applied, so there is no one to tell.
        "no_account": sum(1 for c in decided if not c.get("discord_user_id")),
        # Applicants who will also get the message by email.
        "with_email": sum(
            1 for c in decided if c.get("discord_user_id") and _valid_email(c.get("email"))
        ),
        "total": len(changes),
    }


# Placeholders admins can use in the decision messages.
PLACEHOLDERS = ("first_name", "store", "link")

MESSAGES_SETTING_KEY = "decision_messages"

MAX_SUBJECT_LENGTH = 200
MAX_BODY_LENGTH = 1900  # Discord DMs cap at 2000 characters.

DEFAULT_MESSAGES = {
    "approved": {
        "subject": "Your Explorer Series application was approved",
        "body": (
            "Great news! You've been approved to host an Explorer Series event in 2027!\n\n"
            "Thanks so much for applying. We're really excited to welcome you into the "
            "community, so today I want to make sure you get into our private channel on "
            "Discord for Navigators.\n\n"
            "Please join using this link: https://discord.gg/hRCTm9eh\n\n"
            "Our council is sharing more information with everyone in the private channel. "
            "See you there!"
        ),
    },
    "rejected": {
        "subject": "Your Explorer Series application",
        "body": (
            "Hi {first_name}, thank you for applying to host an Explorer Series event"
            "{at_store}. The Council reviewed every application carefully and is not able "
            "to accept yours this time.\n\n"
            "View your application: {link}"
        ),
    },
}


def _settings_repo():
    # Imported here so tests can patch the module-level name if they need to.
    from repositories.explorer import ExplorerRepository
    return ExplorerRepository()


def get_messages() -> dict:
    """The approved/rejected messages, falling back to the defaults."""
    saved = {}
    try:
        raw = _settings_repo().get_setting(MESSAGES_SETTING_KEY)
        saved = json.loads(raw) if raw else {}
    except Exception:
        logger.exception("Could not read Explorer decision messages; using defaults")
    messages = {}
    for status, default in DEFAULT_MESSAGES.items():
        mine = saved.get(status) if isinstance(saved.get(status), dict) else {}
        messages[status] = {
            "subject": (mine.get("subject") or "").strip() or default["subject"],
            "body": (mine.get("body") or "").strip() or default["body"],
        }
    return messages


def save_messages(data: dict) -> tuple[dict | None, str | None]:
    """Validate and save admin-edited messages. Returns (messages, error)."""
    cleaned = {}
    for status in DEFAULT_MESSAGES:
        entry = data.get(status) if isinstance(data, dict) else None
        if not isinstance(entry, dict):
            return None, f"Missing the {status} message."
        subject = str(entry.get("subject") or "").strip()
        body = str(entry.get("body") or "").strip()
        if not subject or not body:
            return None, f"The {status} message needs a subject and a message."
        if len(subject) > MAX_SUBJECT_LENGTH:
            return None, f"The {status} subject is too long (max {MAX_SUBJECT_LENGTH})."
        if len(body) > MAX_BODY_LENGTH:
            return None, (
                f"The {status} message is too long for a Discord DM (max {MAX_BODY_LENGTH} characters)."
            )
        cleaned[status] = {"subject": subject, "body": body}
    _settings_repo().set_setting(MESSAGES_SETTING_KEY, json.dumps(cleaned))
    return cleaned, None


def _fill(template: str, application: dict) -> str:
    """Swap {first_name}, {store}, {link} (and {at_store}); leave other braces alone."""
    lgs = application.get("lgs_name") or ""
    values = {
        "first_name": application.get("first_name") or "there",
        "store": lgs or "your store",
        "at_store": f" at {lgs}" if lgs else "",
        "link": application_url(),
    }
    return re.sub(
        r"\{(\w+)\}",
        lambda m: values.get(m.group(1), m.group(0)),
        template,
    )


def build_message(application: dict, messages: dict | None = None) -> dict:
    """The subject and bodies sent for one decision."""
    messages = messages or get_messages()
    status = "approved" if application["status"] == "approved" else "rejected"
    template = messages[status]
    lgs = application.get("lgs_name")
    at_lgs = f" at {lgs}" if lgs else ""

    if status == "approved":
        web_body = (
            f"The Council approved your application to host{at_lgs}. "
            f"Check your Discord DMs or email for next steps."
        )
    else:
        web_body = (
            "The Council has reviewed your application to host an Explorer Series event. "
            "Open your application to see the decision."
        )
    body = _fill(template["body"], application)
    return {
        "subject": _fill(template["subject"], application),
        "dm_body": body,
        "email_body": body,
        "web_body": web_body,
    }


def _valid_email(address: str | None) -> bool:
    return bool(address) and bool(EMAIL_RE.match(address.strip()))


def _send_emails(store: StoreRepository, queued: list[tuple[int, str, str, str]]) -> None:
    """Send the queued decision emails (runs in a background thread)."""
    # Imported here: store_notifications pulls in the SMTP settings at import.
    from services.store_notifications import StoreNotificationService

    service = StoreNotificationService(store)
    for notification_id, to_addr, subject, body in queued:
        service._try_send_email(notification_id, to_addr, subject, body)


def publish_decisions(
    repo: ExplorerApplicationRepository | None = None,
    store: StoreRepository | None = None,
    send_in_background: bool = True,
) -> dict:
    """Publish every unpublished decision and notify each applicant.

    Returns the summary of what was published plus how many DMs and site
    notifications were queued.
    """
    repo = repo or ExplorerApplicationRepository()
    store = store or StoreRepository()

    changes = repo.list_unpublished()
    messages = get_messages() if changes else None
    dms = 0
    emails = 0
    web_notifications = 0
    email_queue: list[tuple[int, str, str, str]] = []

    for application in changes:
        status = application["status"]

        if status not in DECIDED_STATUSES:
            # Taken back to review: hide the old decision again, quietly.
            repo.mark_published(application["id"], None)
            continue

        repo.mark_published(application["id"], status)

        user_id = application.get("discord_user_id")
        if not user_id:
            continue

        message = build_message(application, messages)
        try:
            store.create_web_notification(
                str(user_id), WEB_NOTIFICATION_TYPE, message["subject"], message["web_body"]
            )
            web_notifications += 1
            if _can_dm(user_id):
                store.enqueue_notification(
                    None, "discord_dm", str(user_id), message["subject"], message["dm_body"]
                )
                dms += 1
            email = (application.get("email") or "").strip()
            if _valid_email(email):
                nid = store.enqueue_notification(
                    None, "email", email, message["subject"], message["email_body"]
                )
                email_queue.append((nid, email, message["subject"], message["email_body"]))
                emails += 1
        except Exception:
            # The decision is published either way; a lost notification must
            # not stop everyone after this applicant hearing about theirs.
            logger.exception(
                "Could not queue notifications for Explorer application %s",
                application["id"],
            )

    if email_queue:
        # SMTP is a network round trip per email; don't hold the admin's request.
        if send_in_background:
            threading.Thread(
                target=_send_emails, args=(store, email_queue), daemon=True
            ).start()
        else:
            _send_emails(store, email_queue)

    result = {
        **summarize(changes),
        "dms_queued": dms,
        "emails_queued": emails,
        "web_notifications": web_notifications,
    }
    logger.info("Published Explorer decisions: %s", result)
    return result
