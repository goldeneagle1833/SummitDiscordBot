"""A Discord role for each guild, kept in step with its members.

Created when the guild is made (named after the guild), given to each
member who joins, taken away when they leave or are removed, renamed when
the guild is renamed, and deleted when the guild is disbanded.

Calls Discord's REST API with the bot token (like services/discord_moderation).
Everything here is best effort: a Discord problem (no token, bot lacks
Manage Roles, player not in the server, the 250-role server limit) is
logged and never stops the guild action itself. A guild whose role could
not be made gets one the next time someone joins or it is edited.

The bot needs Manage Roles, and its own role must sit above the guild roles
(new roles are made at the bottom, so that is normally true).
"""

from __future__ import annotations

import logging
from urllib.parse import quote

import requests

import webapp_config

logger = logging.getLogger(__name__)

DISCORD_API = "https://discord.com/api/v10"
TIMEOUT = 6
ROLE_COLOR = 0x3653A0  # Summit blue


def _is_discord_id(value) -> bool:
    text = str(value or "")
    return text.isdigit() and 15 <= len(text) <= 21


def _headers(reason: str) -> dict | None:
    token = webapp_config.DISCORD_BOT_TOKEN
    if not token:
        return None
    return {"Authorization": f"Bot {token}", "X-Audit-Log-Reason": quote(reason[:400], safe="")}


def _base() -> str:
    return f"{DISCORD_API}/guilds/{webapp_config.DISCORD_GUILD_ID}"


def role_name(guild: dict) -> str:
    return f"{guild['name']} [{guild['tag']}]"[:100]


def create_role(guild: dict) -> str | None:
    """Make the guild's role; returns its id, or None when Discord refused."""
    headers = _headers(f"Summit guild created: {guild['name']}")
    if headers is None:
        return None
    try:
        resp = requests.post(f"{_base()}/roles", headers=headers, timeout=TIMEOUT, json={
            "name": role_name(guild), "color": ROLE_COLOR, "hoist": False, "mentionable": True,
        })
        if resp.status_code in (200, 201):
            return str(resp.json()["id"])
        logger.warning("Guild role for %s not created: Discord %s %s", guild["id"], resp.status_code, resp.text[:200])
    except Exception as e:
        logger.warning("Guild role for %s not created: %s", guild["id"], e)
    return None


def rename_role(role_id: str, guild: dict) -> None:
    headers = _headers(f"Summit guild renamed: {guild['name']}")
    if headers is None or not role_id:
        return
    try:
        resp = requests.patch(f"{_base()}/roles/{role_id}", headers=headers, timeout=TIMEOUT,
                              json={"name": role_name(guild)})
        if resp.status_code not in (200, 201):
            logger.warning("Guild role %s not renamed: Discord %s", role_id, resp.status_code)
    except Exception as e:
        logger.warning("Guild role %s not renamed: %s", role_id, e)


def delete_role(role_id: str, guild_name: str) -> None:
    headers = _headers(f"Summit guild disbanded: {guild_name}")
    if headers is None or not role_id:
        return
    try:
        resp = requests.delete(f"{_base()}/roles/{role_id}", headers=headers, timeout=TIMEOUT)
        if resp.status_code not in (200, 204, 404):
            logger.warning("Guild role %s not deleted: Discord %s", role_id, resp.status_code)
    except Exception as e:
        logger.warning("Guild role %s not deleted: %s", role_id, e)


def give(user_id: str, role_id: str, guild_name: str) -> bool:
    headers = _headers(f"Joined Summit guild {guild_name}")
    if headers is None or not role_id or not _is_discord_id(user_id):
        return False
    try:
        resp = requests.put(f"{_base()}/members/{user_id}/roles/{role_id}", headers=headers, timeout=TIMEOUT)
        if resp.status_code in (200, 204):
            return True
        logger.info("Guild role %s not given to %s: Discord %s", role_id, user_id, resp.status_code)
    except Exception as e:
        logger.warning("Guild role %s not given to %s: %s", role_id, user_id, e)
    return False


def take(user_id: str, role_id: str, guild_name: str) -> None:
    headers = _headers(f"Left Summit guild {guild_name}")
    if headers is None or not role_id or not _is_discord_id(user_id):
        return
    try:
        resp = requests.delete(f"{_base()}/members/{user_id}/roles/{role_id}", headers=headers, timeout=TIMEOUT)
        if resp.status_code not in (200, 204, 404):
            logger.info("Guild role %s not taken from %s: Discord %s", role_id, user_id, resp.status_code)
    except Exception as e:
        logger.warning("Guild role %s not taken from %s: %s", role_id, user_id, e)


def ensure_role(repo, guild: dict, member_ids=()) -> str | None:
    """The guild's role id, making it (and handing it to member_ids) if it has none yet."""
    role_id = guild.get("discord_role_id")
    if role_id:
        return role_id
    role_id = create_role(guild)
    if role_id:
        repo.set_discord_role(guild["id"], role_id)
        for uid in member_ids:
            give(uid, role_id, guild["name"])
    return role_id
