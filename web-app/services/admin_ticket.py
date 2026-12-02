"""Give a player this season's ticket role from the website, keeping their stats.

Any ticket role being added fires the bot's late-ticket listener
(discord-bot/cogs/ticket_reset.py), which caps season ratings above 1500
after the grace week. This first writes a "Kept stats" row to the same
ticket_resets table the listener checks, then adds the role through
Discord's REST API, so the listener sees the player as already handled and
changes nothing. No rating adjustment is written, so a season recalculation
has nothing to replay for them. Mirrors the bot's !give_ticket command.
"""

import datetime
import logging
import sqlite3

import requests

import webapp_config
from repositories.elo import EloRepository
from services.ticket_roles import active_ticket_role
from utils.player_ids import is_summit_player_number

logger = logging.getLogger(__name__)

DISCORD_API = "https://discord.com/api/v10"
REQUEST_TIMEOUT = 15
KEPT_PREFIX = "Kept stats"  # same as discord-bot/services/ticket_reset.py


class TicketGiveError(Exception):
    """Something that stops the ticket being given; the message is shown to the admin."""


def _ensure_table(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS ticket_resets (
               event_id INTEGER NOT NULL,
               user_id INTEGER NOT NULL,
               reset_at TEXT NOT NULL,
               details TEXT,
               PRIMARY KEY (event_id, user_id)
           )"""
    )


def _details(db_path, event_id, user_id) -> str | None:
    conn = sqlite3.connect(db_path)
    try:
        _ensure_table(conn)
        row = conn.execute(
            "SELECT details FROM ticket_resets WHERE event_id = ? AND CAST(user_id AS TEXT) = ?",
            (event_id, str(user_id)),
        ).fetchone()
        return (row[0] or "") if row else None
    finally:
        conn.close()


def mark_keeps_stats(db_path, event_id, user_id, by: str) -> bool:
    """Exempt the player from this season's late-ticket cap. False if they already have a row."""
    conn = sqlite3.connect(db_path)
    try:
        _ensure_table(conn)
        cur = conn.execute(
            "INSERT OR IGNORE INTO ticket_resets (event_id, user_id, reset_at, details) VALUES (?, ?, ?, ?)",
            (event_id, int(user_id), datetime.datetime.now().isoformat(),
             f"{KEPT_PREFIX}: ticket given by {by} (website)"),
        )
        conn.commit()
        return cur.rowcount == 1
    finally:
        conn.close()


def _headers(reason: str | None = None) -> dict:
    h = {"Authorization": f"Bot {webapp_config.DISCORD_BOT_TOKEN}"}
    if reason:
        h["X-Audit-Log-Reason"] = reason[:500]
    return h


def _member_roles(user_id) -> set[str] | None:
    """The player's Discord role ids, or None when they aren't in the server."""
    url = f"{DISCORD_API}/guilds/{webapp_config.DISCORD_GUILD_ID}/members/{user_id}"
    try:
        resp = requests.get(url, headers=_headers(), timeout=REQUEST_TIMEOUT)
    except Exception as e:
        raise TicketGiveError(f"Could not reach Discord: {e}") from e
    if resp.status_code == 404:
        return None
    if resp.status_code != 200:
        raise TicketGiveError(f"Discord returned {resp.status_code} looking up the player")
    return {str(r) for r in (resp.json().get("roles") or [])}


def _add_role(user_id, role_id, reason: str) -> None:
    url = f"{DISCORD_API}/guilds/{webapp_config.DISCORD_GUILD_ID}/members/{user_id}/roles/{role_id}"
    try:
        resp = requests.put(url, headers=_headers(reason), timeout=REQUEST_TIMEOUT)
    except Exception as e:
        raise TicketGiveError(f"Could not reach Discord: {e}") from e
    if resp.status_code == 403:
        raise TicketGiveError(
            "Discord wouldn't let the bot give this role. It needs Manage Roles and its own "
            "role above the ticket role in Server Settings > Roles."
        )
    if resp.status_code not in (200, 204):
        raise TicketGiveError(f"Discord returned {resp.status_code} adding the role")


def _check_basics(user_id):
    uid = str(user_id)
    if uid.startswith("google_") or is_summit_player_number(uid) or not uid.isdigit():
        raise TicketGiveError("This player has no Discord account linked, so there's no role to give.")
    if not webapp_config.DISCORD_BOT_TOKEN:
        raise TicketGiveError("The website has no Discord bot token set up.")
    role = active_ticket_role()
    if not role:
        raise TicketGiveError("No ticket role is set for this season. Run !ticket_role now @Role in Discord first.")
    return uid, role


def ticket_status(user_id, *, elo_repo: EloRepository | None = None) -> dict:
    """What the Give season ticket box shows before you confirm."""
    uid, role = _check_basics(user_id)
    roles = _member_roles(uid)
    elo_repo = elo_repo or EloRepository()
    event = elo_repo.get_active_event()
    db_path = getattr(elo_repo, "_db_path", None) or webapp_config.ELO_DB_PATH
    details = _details(db_path, event["event_id"], uid) if event else None
    return {
        "role_id": str(role["role_id"]),
        "role_name": role["name"],
        "in_server": roles is not None,
        "has_ticket": bool(roles and str(role["role_id"]) in roles),
        "capped_earlier": bool(details is not None and not details.startswith(KEPT_PREFIX)),
        "earlier_details": details if details and not details.startswith(KEPT_PREFIX) else None,
    }


def give_ticket(user_id, admin_name: str, *, elo_repo: EloRepository | None = None) -> dict:
    """Mark the player as keeping their stats, then add this season's ticket role."""
    uid, role = _check_basics(user_id)
    roles = _member_roles(uid)
    if roles is None:
        raise TicketGiveError("This player isn't in the Summit Discord server.")
    role_id = str(role["role_id"])
    if role_id in roles:
        return {"success": True, "already": True, "role_name": role["name"],
                "message": f"Already has {role['name']}. Nothing changed."}

    elo_repo = elo_repo or EloRepository()
    event = elo_repo.get_active_event()
    note = ""
    if event:
        db_path = getattr(elo_repo, "_db_path", None) or webapp_config.ELO_DB_PATH
        if not mark_keeps_stats(db_path, event["event_id"], uid, admin_name):
            earlier = _details(db_path, event["event_id"], uid) or ""
            if not earlier.startswith(KEPT_PREFIX):
                note = (f" They were already capped earlier this season ({earlier}); "
                        "that earlier change stays.")
    _add_role(uid, role_id, f"Ticket given by {admin_name} on the website (stats kept)")
    return {
        "success": True,
        "already": False,
        "role_name": role["name"],
        "message": f"Gave {role['name']}. Rating, RD and record weren't touched.{note}",
    }
