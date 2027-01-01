"""Register the bot's global slash commands with Discord.

Turning on Activities (2026-11-30) gave the app an Entry Point command, which
Discord owns and discord.py doesn't know about. CommandTree.sync() leaves it
out of its bulk update, and Discord then refuses the whole update (error 50240,
"You cannot remove this app's Entry Point command in a bulk update operation"),
so no command added after that day could show up. This sync sends the Entry
Point command back unchanged alongside ours.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("discord_bot")

ENTRY_POINT = 4  # application command type PRIMARY_ENTRY_POINT
# Fields Discord returns but doesn't take in an update
_READ_ONLY = {"application_id", "version", "guild_id"}


async def sync_global_commands(bot) -> list[str]:
    """Replace the global commands with the bot's own; returns the registered names."""
    http, app_id = bot.http, bot.application_id
    existing = await http.get_global_commands(app_id)
    entry_points = [
        {k: v for k, v in cmd.items() if k not in _READ_ONLY and v is not None}
        for cmd in existing
        if cmd.get("type") == ENTRY_POINT
    ]
    payload = [cmd.to_dict(bot.tree) for cmd in bot.tree.get_commands()] + entry_points
    registered = await http.bulk_upsert_global_commands(app_id, payload=payload)
    return [cmd["name"] for cmd in registered]
