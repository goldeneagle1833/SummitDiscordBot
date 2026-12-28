"""Read the bot's queue wait log (queue_waits in match_records.db).

The bot writes one row each time a player's wait in an LFG queue ends:
matched, left or expired (discord-bot/repositories/queue_wait_log_repo.py).
"""

import sqlite3

import webapp_config


def fetch_waits(since=""):
    """Rows ended on or after ``since`` (naive server-local ISO; "" = all), plus the first log time.

    Returns ``(rows, first)`` where each row is
    ``(user_id, queue_type, outcome, wait_seconds, ended_at)``. Empty before
    the bot has logged anything.
    """
    conn = sqlite3.connect(str(webapp_config.MATCH_RECORDS_DB_PATH))
    try:
        rows = conn.execute(
            "SELECT user_id, queue_type, outcome, wait_seconds, ended_at FROM queue_waits "
            "WHERE ended_at >= ?",
            (since,),
        ).fetchall()
        first = conn.execute("SELECT MIN(ended_at) FROM queue_waits").fetchone()[0]
    except sqlite3.OperationalError:
        return [], None  # table not made yet: nobody has finished a wait since the bot update
    finally:
        conn.close()
    return rows, first
