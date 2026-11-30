"""Marks Summit voice channels LIVE while a Play Sorcery Online game is streamed there.

See services/pso_stream.py. Every 30 seconds the bot asks PSO which Summit
voice channels have a stream (one small request) and renames only when a
channel's state changed.
"""

import logging

import aiohttp
from discord.ext import commands, tasks

import config
from services.pso_stream import LiveChannelMarker, fetch_live_channel_ids, remove_unused_rooms

logger = logging.getLogger("discord_bot")

POLL_SECONDS = 30


class PsoStreamCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.marker = LiveChannelMarker()
        # Voice rooms the bot opened for a "Stream to Summit" request: {channel_id: created_at}
        self.created_rooms: dict[int, float] = {}
        self._session: aiohttp.ClientSession | None = None
        self.sync_live_channels.start()

    def cog_unload(self):
        self.sync_live_channels.cancel()
        if self._session and not self._session.closed:
            self.bot.loop.create_task(self._session.close())

    @tasks.loop(seconds=POLL_SECONDS)
    async def sync_live_channels(self):
        try:
            guild = self.bot.get_guild(config.GUILD_ID)
            if guild is None:
                return
            if self._session is None or self._session.closed:
                self._session = aiohttp.ClientSession()
            live_ids = await fetch_live_channel_ids(guild.id, self._session)
            if live_ids is not None:
                await self.marker.sync(guild, live_ids)
            await remove_unused_rooms(guild, self.created_rooms)
        except Exception:  # noqa: BLE001 - never let one bad pass stop the loop
            logger.exception("PSO stream sync failed")

    @sync_live_channels.before_loop
    async def before_sync(self):
        await self.bot.wait_until_ready()
