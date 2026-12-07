"""Log how long players wait in the LFG queues (Admin > Queue Wait Times).

Logging never blocks or breaks a join, match or leave: any error is only
written to bot.log.
"""

import datetime
import logging

from repositories.queue_wait_log_repo import record_queue_wait

logger = logging.getLogger("discord_bot")


def wait_start(entry):
    """When the player's wait in this queue began (first join, not the bot's re-joins)."""
    if not entry:
        return None
    return entry.get("wait_since") or entry.get("queued_since") or entry.get("timestamp")


def log_queue_wait(user_id, queue_type, origin, outcome, started, ended=None):
    """Save one finished wait; ``started`` None means it ended the moment it began."""
    try:
        record_queue_wait(user_id, queue_type, origin, outcome, started, ended or datetime.datetime.now())
    except Exception as e:
        logger.warning("Could not log queue wait for %s (%s, %s): %s", user_id, queue_type, outcome, e)


def log_entry_ended(user_id, queue_type, entry, outcome, ended=None):
    """Log the end of one queue entry from ``lfg_queue``."""
    if not entry:
        return
    log_queue_wait(user_id, queue_type, entry.get("origin", "discord"), outcome, wait_start(entry), ended)


def log_user_left(user_id, user_data, ended=None):
    """Log a "left" wait for every queue in a popped ``lfg_queue`` value."""
    if not user_data:
        return
    for queue_type, entry in (user_data.get("queues") or {}).items():
        log_entry_ended(user_id, queue_type, entry, "left", ended)
