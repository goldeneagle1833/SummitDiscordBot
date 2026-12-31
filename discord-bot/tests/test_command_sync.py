"""Global slash command sync keeps the Activity's Entry Point command (error 50240)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
from discord import app_commands

from utils.command_sync import sync_global_commands

ENTRY = {"id": "9", "application_id": "1", "version": "5", "type": 4, "name": "launch",
         "description": "", "handler": 2, "contexts": [0, 1], "integration_types": [0],
         "name_localizations": None}
OLD = {"id": "8", "application_id": "1", "version": "4", "type": 1, "name": "skill-match",
       "description": "x"}


def _bot(existing):
    tree = app_commands.CommandTree(discord.Client(intents=discord.Intents.none()))

    @tree.command(name="schedule-poll", description="Poll")
    async def _poll(interaction: discord.Interaction):
        pass

    http = MagicMock()
    http.get_global_commands = AsyncMock(return_value=existing)
    http.bulk_upsert_global_commands = AsyncMock(side_effect=lambda app_id, payload: payload)
    return SimpleNamespace(http=http, application_id=1, tree=tree)


async def test_entry_point_is_sent_back_with_our_commands():
    bot = _bot([OLD, ENTRY])
    assert await sync_global_commands(bot) == ["schedule-poll", "launch"]
    sent = bot.http.bulk_upsert_global_commands.await_args.kwargs["payload"][-1]
    assert sent == {"id": "9", "type": 4, "name": "launch", "description": "", "handler": 2,
                    "contexts": [0, 1], "integration_types": [0]}


async def test_works_without_an_activity():
    assert await sync_global_commands(_bot([])) == ["schedule-poll"]
