"""Admin decay pauses on the website (profile Admin Controls).

An admin stops a player's Season avatar rating decay, for all their avatars,
for N days, until a date, or until lifted. The rule lives in
services/glicko2_season.py (pause_decay / lift_decay_pause, shared with the
bot's !pause_decay); the bot's 10-minute decay job reads the same elo.db table,
so a pause set here takes effect on its next run.
"""

import datetime
import sqlite3

from services import glicko2_season as g2
from webapp_config import ELO_DB_PATH

MAX_DAYS = 365


class PauseError(Exception):
    """Bad input; the message is shown to the admin."""


def _conn(db_path=None):
    return sqlite3.connect(str(db_path or ELO_DB_PATH))


def pause_windows(db_path=None) -> dict:
    """{str(user_id): [(starts_at, ends_at)]}; {} when the table is missing or unreadable."""
    try:
        conn = _conn(db_path)
        try:
            return g2.load_decay_pauses(conn)
        finally:
            conn.close()
    except sqlite3.Error:
        return {}


def pause_end(days=None, until=None, now: datetime.datetime | None = None) -> str | None:
    """When the pause ends: ``days`` from now, the end of the ``until`` date, or None (until lifted)."""
    now = now or datetime.datetime.now()
    if days not in (None, ""):
        try:
            days = int(days)
        except (TypeError, ValueError):
            raise PauseError("Days has to be a whole number.")
        if not 1 <= days <= MAX_DAYS:
            raise PauseError(f"Days has to be between 1 and {MAX_DAYS}.")
        return (now + datetime.timedelta(days=days)).isoformat()
    if until:
        try:
            day = datetime.date.fromisoformat(str(until)[:10])
        except ValueError:
            raise PauseError("The end date has to look like 2026-12-10.")
        end = datetime.datetime.combine(day, datetime.time(23, 59, 59))
        if end <= now:
            raise PauseError("That date has already passed.")
        return end.isoformat()
    return None


def status(user_id, db_path=None) -> dict:
    """{"pause": the running pause or None, "paused": [every running pause]}."""
    conn = _conn(db_path)
    try:
        running = g2.list_decay_pauses(conn)
        names = {}
        try:
            names = {
                str(uid): name for uid, name in conn.execute(
                    "SELECT user_id, user_display_name FROM overall_standings"
                ).fetchall()
            }
        except sqlite3.Error:
            pass
        for p in running:
            p["user_id"] = str(p["user_id"])
            p["name"] = names.get(p["user_id"]) or p["user_id"]
        mine = g2.active_decay_pause(conn, user_id)
        if mine:
            mine["user_id"] = str(mine["user_id"])
        return {"pause": mine, "paused": running}
    finally:
        conn.close()


def pause(user_id, by: str, days=None, until=None, reason=None, db_path=None) -> dict:
    end = pause_end(days, until)
    reason = (str(reason).strip()[:200] or None) if reason else None
    conn = _conn(db_path)
    try:
        try:
            p = g2.pause_decay(conn, user_id, end, reason, by)
        except ValueError as e:
            raise PauseError(str(e))
        conn.commit()
        p["user_id"] = str(p["user_id"])
        return p
    finally:
        conn.close()


def lift(user_id, db_path=None) -> bool:
    conn = _conn(db_path)
    try:
        lifted = g2.lift_decay_pause(conn, user_id)
        conn.commit()
        return lifted
    finally:
        conn.close()
