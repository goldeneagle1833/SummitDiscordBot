"""Message a group of Explorer Series applicants at once (timelines, reminders).

Each person gets the message once, however many applications they sent: a
Discord DM (Discord logins), a site notification (any account) and an email
to the address on their newest application. Groups go by what applicants
have been told, so an unpublished decision never leaks through a message.
"""

import json
import logging
import threading

from repositories.explorer_applications import DECIDED_STATUSES, ExplorerApplicationRepository
from repositories.store import StoreRepository
from services.explorer_publish import (
    MAX_BODY_LENGTH,
    MAX_SUBJECT_LENGTH,
    _can_dm,
    _fill,
    _send_emails,
    _settings_repo,
    _valid_email,
)

logger = logging.getLogger(__name__)

WEB_NOTIFICATION_TYPE = "explorer_message"

LOG_SETTING_KEY = "broadcast_log"
LOG_KEEP = 25

AUDIENCES = {
    "all": "Everyone who applied",
    "approved": "Approved Navigators",
    "needs_event_link": "Approved Navigators without an event link",
    "awaiting": "Waiting on a decision",
    "rejected": "Not accepted",
}


def _published(application: dict) -> str | None:
    status = application.get("published_status")
    return status if status in DECIDED_STATUSES else None


def _in_audience(application: dict, audience: str) -> bool:
    told = _published(application)
    if audience == "all":
        return True
    if audience == "approved":
        return told == "approved"
    if audience == "needs_event_link":
        return told == "approved" and application.get("status") == "approved" and not application.get("event_url")
    if audience == "awaiting":
        return told is None
    if audience == "rejected":
        return told == "rejected"
    return False


def recipients(audience: str, repo: ExplorerApplicationRepository | None = None) -> list[dict]:
    """One row per person in the group: their newest matching application.

    People are matched by account, else by email. Admin-added candidates who
    never applied are left out.
    """
    repo = repo or ExplorerApplicationRepository()
    people: dict[str, dict] = {}
    for application in repo.list_applications():  # newest first
        if application.get("source") == "admin_added" and not application.get("discord_user_id"):
            continue
        if not _in_audience(application, audience):
            continue
        email = (application.get("email") or "").strip().lower()
        key = str(application.get("discord_user_id") or "") or email
        if not key or key in people:
            continue
        people[key] = application
    return list(people.values())


def summarize(people: list[dict]) -> dict:
    return {
        "people": len(people),
        "dms": sum(1 for p in people if _can_dm(p.get("discord_user_id"))),
        "emails": sum(1 for p in people if _valid_email(p.get("email"))),
        "site": sum(1 for p in people if p.get("discord_user_id")),
    }


def validate(subject: str, body: str) -> str | None:
    if not subject or not body:
        return "Add a subject and a message."
    if len(subject) > MAX_SUBJECT_LENGTH:
        return f"The subject is too long (max {MAX_SUBJECT_LENGTH})."
    if len(body) > MAX_BODY_LENGTH:
        return f"The message is too long for a Discord DM (max {MAX_BODY_LENGTH} characters)."
    return None


def send(
    audience: str,
    subject: str,
    body: str,
    sent_by: str,
    repo: ExplorerApplicationRepository | None = None,
    store: StoreRepository | None = None,
    send_in_background: bool = True,
) -> dict:
    """Queue the message for everyone in the group. Returns what was queued."""
    store = store or StoreRepository()
    people = recipients(audience, repo)
    dms = emails = site = 0
    email_queue: list[tuple[int, str, str, str]] = []

    for person in people:
        filled_subject = _fill(subject, person)
        filled_body = _fill(body, person)
        user_id = person.get("discord_user_id")
        try:
            if user_id:
                store.create_web_notification(str(user_id), WEB_NOTIFICATION_TYPE, filled_subject, filled_body[:500])
                site += 1
            if _can_dm(user_id):
                store.enqueue_notification(None, "discord_dm", str(user_id), filled_subject, filled_body)
                dms += 1
            email = (person.get("email") or "").strip()
            if _valid_email(email):
                nid = store.enqueue_notification(None, "email", email, filled_subject, filled_body)
                email_queue.append((nid, email, filled_subject, filled_body))
                emails += 1
        except Exception:
            logger.exception("Could not queue Explorer message for application %s", person.get("id"))

    if email_queue:
        if send_in_background:
            threading.Thread(target=_send_emails, args=(store, email_queue), daemon=True).start()
        else:
            _send_emails(store, email_queue)

    result = {"people": len(people), "dms": dms, "emails": emails, "site": site}
    _log(audience, subject, body, sent_by, result)
    logger.info("Explorer message to %s by %s: %s", audience, sent_by, result)
    return result


def _log(audience: str, subject: str, body: str, sent_by: str, result: dict) -> None:
    import datetime
    try:
        repo = _settings_repo()
        raw = repo.get_setting(LOG_SETTING_KEY)
        entries = json.loads(raw) if raw else []
        entries.insert(0, {
            "sent_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "sent_by": sent_by,
            "audience": audience,
            "subject": subject,
            "body": body,
            **result,
        })
        repo.set_setting(LOG_SETTING_KEY, json.dumps(entries[:LOG_KEEP]))
    except Exception:
        logger.exception("Could not save the Explorer message log")


def sent_log() -> list[dict]:
    try:
        raw = _settings_repo().get_setting(LOG_SETTING_KEY)
        return json.loads(raw) if raw else []
    except Exception:
        logger.exception("Could not read the Explorer message log")
        return []
