"""Streaming Play Sorcery Online games into Summit voice channels.

A PSO game is streamed through the Summit bot's Discord Activity: the Activity
shows the game to everyone in the voice channel. Discord does not tell a bot
that an Activity is running, so Play Sorcery Online (which serves the Activity
page) lists the Summit channels with a stream, and this module puts
"🔴 LIVE" at the start of those channel names and takes it off afterwards.

Two ways to start a stream:
- open the Activity from the voice channel's Activities button, or
- press "Stream to Summit" in the PSO game: ``start_stream`` picks the voice
  channel, makes a one-click invite that opens the Activity there and posts it
  in the channel of the Avatar being played.
"""

import logging
import os
import random
import time

import aiohttp
import discord

import config

logger = logging.getLogger("discord_bot")

LIVE_PREFIX = "🔴 LIVE · "
# Discord allows two renames of a channel every ten minutes.
RENAME_LIMIT = 2
RENAME_WINDOW_SECONDS = 600
# A stream between two games, or a viewer reloading, should not flip the name.
LIVE_OFF_GRACE_SECONDS = 120
# A room opened for a stream nobody joined is removed after this long.
UNUSED_ROOM_SECONDS = 600
INVITE_MAX_AGE_SECONDS = 3600
PSO_LIVE_URL_DEFAULT = "https://playsorceryonline.com/api/internal/discord-activity/live"
PSO_REQUEST_TIMEOUT_SECONDS = 8
MAX_NAME_LENGTH = 100


def is_live_name(name: str) -> bool:
    return str(name or "").startswith(LIVE_PREFIX)


def strip_live(name: str) -> str:
    """The channel's own name, without the LIVE marker."""
    name = str(name or "")
    return name[len(LIVE_PREFIX):] if name.startswith(LIVE_PREFIX) else name


def live_name(name: str) -> str:
    return (LIVE_PREFIX + strip_live(name))[:MAX_NAME_LENGTH]


def live_streams_url() -> str:
    return os.getenv("PSO_LIVE_STREAMS_URL", PSO_LIVE_URL_DEFAULT).strip()


async def fetch_live_channel_ids(guild_id, session=None):
    """Summit voice channel ids with a PSO stream running, as PSO reports them.

    Returns None when PSO could not be asked, so a failed request never takes
    a LIVE marker off.
    """
    from services.sorcery_online_matchmaking import summit_matchmaking_api_key

    api_key = summit_matchmaking_api_key()
    url = live_streams_url()
    if not api_key or not url:
        return None
    own_session = session is None
    session = session or aiohttp.ClientSession()
    try:
        async with session.get(
            url,
            params={"guild": str(guild_id)},
            headers={"X-API-Key": api_key},
            timeout=aiohttp.ClientTimeout(total=PSO_REQUEST_TIMEOUT_SECONDS),
        ) as response:
            if response.status != 200:
                logger.warning("PSO live streams request returned %s", response.status)
                return None
            data = await response.json()
    except Exception as exc:  # noqa: BLE001 - try again on the next pass
        logger.warning("PSO live streams request failed: %s", exc)
        return None
    finally:
        if own_session:
            await session.close()
    ids = set()
    for entry in (data or {}).get("channels") or []:
        try:
            ids.add(int(entry.get("channel_id")))
        except (AttributeError, TypeError, ValueError):
            continue
    return ids


class LiveChannelMarker:
    """Keeps "🔴 LIVE" on the voice channels that have a stream, within Discord's rename limit."""

    def __init__(self, now=time.time):
        self._now = now
        self._renames: dict[int, list[float]] = {}
        self._last_live: dict[int, float] = {}

    def _can_rename(self, channel_id: int) -> bool:
        cutoff = self._now() - RENAME_WINDOW_SECONDS
        recent = [stamp for stamp in self._renames.get(channel_id, []) if stamp > cutoff]
        if recent:
            self._renames[channel_id] = recent
        else:
            self._renames.pop(channel_id, None)
        return len(recent) < RENAME_LIMIT

    async def _rename(self, channel, name: str) -> bool:
        if not self._can_rename(channel.id):
            return False
        # Counted before the call: a refused rename still uses up Discord's allowance.
        self._renames.setdefault(channel.id, []).append(self._now())
        try:
            await channel.edit(name=name, reason="Play Sorcery Online stream")
            return True
        except discord.HTTPException as exc:
            logger.warning("Could not rename voice channel %s: %s", channel.id, exc)
            return False

    async def sync(self, guild, live_ids) -> None:
        """Mark the channels in ``live_ids`` and unmark the ones whose stream ended."""
        now = self._now()
        for channel_id in live_ids:
            self._last_live[channel_id] = now
        for channel in list(getattr(guild, "voice_channels", [])):
            live = channel.id in live_ids
            marked = is_live_name(channel.name)
            if live and not marked:
                await self._rename(channel, live_name(channel.name))
            elif marked and not live:
                # Also clears a marker left over from before a restart.
                if now - self._last_live.get(channel.id, 0) >= LIVE_OFF_GRACE_SECONDS:
                    if await self._rename(channel, strip_live(channel.name)):
                        self._last_live.pop(channel.id, None)


def _avatar_channel_id(avatar_name):
    wanted = str(avatar_name or "").strip().lower()
    if not wanted:
        return None
    for name, channel_id in getattr(config, "AVATAR_CHANNEL_MAP", {}).items():
        if name.lower() == wanted:
            return channel_id
    return None


def _open_room(guild):
    """An empty voice room in the dynamic-voice category, if one is free."""
    hub = guild.get_channel(getattr(config, "DYNAMIC_VOICE_HUB_ID", 0))
    category = getattr(hub, "category", None)
    if not hub or not category:
        return None, None, None
    for channel in category.voice_channels:
        if channel.id != hub.id and len(channel.members) == 0:
            return hub, category, channel
    return hub, category, None


async def stream_voice_channel(guild, member, created_rooms=None):
    """The voice channel the stream goes to: the player's own, else an empty room."""
    voice = getattr(member, "voice", None)
    if voice and voice.channel:
        return voice.channel
    hub, category, empty = _open_room(guild)
    if empty:
        return empty
    if not hub:
        return None
    from cogs.dynamic_voice import ROOM_NAMES

    channel = await guild.create_voice_channel(
        name=random.choice(ROOM_NAMES),
        category=category,
        reason="Play Sorcery Online stream",
    )
    if created_rooms is not None:
        created_rooms[channel.id] = time.time()
    return channel


async def remove_unused_rooms(guild, created_rooms, now=None) -> None:
    """Delete rooms opened for a stream that nobody ever joined."""
    now = time.time() if now is None else now
    for channel_id, created_at in list(created_rooms.items()):
        channel = guild.get_channel(channel_id)
        if channel is None or len(channel.members) > 0:
            # Gone, or in use: the dynamic voice cog removes it once it empties.
            created_rooms.pop(channel_id, None)
            continue
        if now - created_at >= UNUSED_ROOM_SECONDS:
            created_rooms.pop(channel_id, None)
            try:
                await channel.delete(reason="Stream room was never used")
            except discord.HTTPException as exc:
                logger.warning("Could not delete unused stream room %s: %s", channel_id, exc)


def _clean(value, limit=80) -> str:
    return discord.utils.escape_mentions(discord.utils.escape_markdown(str(value or "").strip()))[:limit]


async def start_stream(bot, guild, member, payload, created_rooms=None):
    """Handle PSO's "Stream to Summit" button.

    Returns the dict sent back to PSO: ``invite_url`` opens the Activity in
    ``channel_name``; ``announced`` says whether the Avatar channel got the post.
    Raises LookupError when there is no voice channel to stream to.
    """
    application_id = bot.application_id or getattr(bot.user, "id", None)
    channel = await stream_voice_channel(guild, member, created_rooms)
    if channel is None:
        raise LookupError("No Summit voice channel is available for the stream")
    invite = await channel.create_invite(
        max_age=INVITE_MAX_AGE_SECONDS,
        target_type=discord.InviteTarget.embedded_application,
        target_application_id=application_id,
        reason="Play Sorcery Online stream",
    )
    room = strip_live(channel.name)
    announced = False
    avatar_name = str(payload.get("avatar_name") or "").strip()
    avatar_channel_id = _avatar_channel_id(avatar_name)
    avatar_channel = bot.get_channel(avatar_channel_id) if avatar_channel_id else None
    if avatar_channel is not None:
        streamer = _clean(getattr(member, "display_name", None) or payload.get("display_name") or "A player")
        opponent = _clean(payload.get("opponent_name"))
        embed = discord.Embed(
            title=f"🔴 {streamer} is live with {avatar_name}",
            description=(
                f"Streaming their Play Sorcery Online game{f' against **{opponent}**' if opponent else ''} "
                f"in 🔊 **{_clean(room)}**. Join the voice channel to watch along."
            ),
            color=discord.Color.red(),
        )
        avatar = getattr(member, "display_avatar", None)
        if avatar:
            embed.set_thumbnail(url=avatar.url)
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label=f"Join {room} and watch"[:80], url=invite.url))
        try:
            await avatar_channel.send(embed=embed, view=view)
            announced = True
        except discord.HTTPException as exc:
            logger.warning("Could not announce the PSO stream in channel %s: %s", avatar_channel_id, exc)
    return {
        "invite_url": invite.url,
        "channel_id": str(channel.id),
        "channel_name": room,
        "announced": announced,
    }
