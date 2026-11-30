"""Tests for streaming Play Sorcery Online games into Summit voice (services/pso_stream.py)."""

import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cogs.dynamic_voice import DynamicVoiceCog, ROOM_NAMES
from services import pso_stream
from services.pso_stream import (
    LIVE_PREFIX,
    LiveChannelMarker,
    live_name,
    remove_unused_rooms,
    start_stream,
    strip_live,
)


def _voice_channel(channel_id, name, members=None, category=None):
    channel = MagicMock(spec=discord.VoiceChannel)
    channel.id = channel_id
    channel.name = name
    channel.members = members or []
    channel.category = category

    async def edit(name=None, reason=None):
        channel.name = name

    channel.edit = AsyncMock(side_effect=edit)
    channel.delete = AsyncMock()
    invite = MagicMock()
    invite.url = f"https://discord.gg/invite{channel_id}"
    channel.create_invite = AsyncMock(return_value=invite)
    return channel


def _guild(channels):
    guild = MagicMock()
    guild.voice_channels = channels
    guild.get_channel = lambda cid: next((c for c in channels if c.id == cid), None)
    return guild


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


def test_live_name_round_trip():
    assert live_name("The Summit") == LIVE_PREFIX + "The Summit"
    assert live_name(live_name("The Summit")) == LIVE_PREFIX + "The Summit"
    assert strip_live(LIVE_PREFIX + "The Summit") == "The Summit"
    assert strip_live("The Summit") == "The Summit"
    assert len(live_name("x" * 100)) == 100


@pytest.mark.asyncio
async def test_marker_adds_live_and_removes_it_after_the_grace_time():
    clock = Clock()
    marker = LiveChannelMarker(now=clock)
    room, other = _voice_channel(1, "The Summit"), _voice_channel(2, "The Dungeon")
    guild = _guild([room, other])

    await marker.sync(guild, {1})
    assert room.name == LIVE_PREFIX + "The Summit"
    assert other.name == "The Dungeon"
    other.edit.assert_not_awaited()

    # Still live: nothing more to rename.
    await marker.sync(guild, {1})
    assert room.edit.await_count == 1

    # The stream stops: the name stays through the grace time, then goes back.
    clock.now += 30
    await marker.sync(guild, set())
    assert room.name == LIVE_PREFIX + "The Summit"
    clock.now += pso_stream.LIVE_OFF_GRACE_SECONDS
    await marker.sync(guild, set())
    assert room.name == "The Summit"


@pytest.mark.asyncio
async def test_marker_stays_inside_discords_rename_limit():
    clock = Clock()
    marker = LiveChannelMarker(now=clock)
    room = _voice_channel(1, "The Summit")
    guild = _guild([room])

    await marker.sync(guild, {1})            # rename 1: LIVE on
    clock.now += pso_stream.LIVE_OFF_GRACE_SECONDS + 1
    await marker.sync(guild, set())          # rename 2: LIVE off
    clock.now += 5
    await marker.sync(guild, {1})            # over the limit: waits
    assert room.name == "The Summit"
    assert room.edit.await_count == 2

    clock.now += pso_stream.RENAME_WINDOW_SECONDS
    await marker.sync(guild, {1})
    assert room.name == LIVE_PREFIX + "The Summit"


@pytest.mark.asyncio
async def test_marker_clears_a_name_left_over_from_before_a_restart():
    marker = LiveChannelMarker(now=Clock())
    room = _voice_channel(1, LIVE_PREFIX + "The Summit")
    await marker.sync(_guild([room]), set())
    assert room.name == "The Summit"


@pytest.mark.asyncio
async def test_a_failed_rename_does_not_stop_the_pass():
    marker = LiveChannelMarker(now=Clock())
    broken, fine = _voice_channel(1, "The Summit"), _voice_channel(2, "The Dungeon")
    broken.edit = AsyncMock(side_effect=discord.HTTPException(MagicMock(status=429), "rate limited"))
    await marker.sync(_guild([broken, fine]), {1, 2})
    assert fine.name == LIVE_PREFIX + "The Dungeon"


@patch("cogs.dynamic_voice.config")
def test_dynamic_voice_still_knows_a_live_room(mock_config):
    mock_config.DYNAMIC_VOICE_HUB_ID = 999
    bot = MagicMock(spec=discord.ext.commands.Bot)
    category = MagicMock()
    hub = _voice_channel(999, "Create a Room", category=category)
    bot.get_channel = lambda cid: hub if cid == 999 else None
    cog = DynamicVoiceCog(bot)
    assert cog._is_dynamic(_voice_channel(5, LIVE_PREFIX + ROOM_NAMES[0], category=category))
    assert cog._is_dynamic(_voice_channel(6, ROOM_NAMES[0], category=category))
    assert not cog._is_dynamic(_voice_channel(7, LIVE_PREFIX + "Staff Room", category=category))


def _bot(avatar_channel=None):
    bot = MagicMock()
    bot.application_id = 4242
    bot.get_channel = lambda cid: avatar_channel if avatar_channel and cid == avatar_channel.id else None
    return bot


def _member(channel=None):
    member = MagicMock(spec=discord.Member)
    member.display_name = "Ada"
    member.display_avatar = None
    member.voice = MagicMock(channel=channel) if channel else None
    return member


@pytest.mark.asyncio
@patch("services.pso_stream.config")
async def test_stream_uses_the_players_voice_channel_and_posts_in_the_avatar_channel(mock_config):
    avatar_channel = MagicMock()
    avatar_channel.id = 77
    avatar_channel.send = AsyncMock()
    mock_config.AVATAR_CHANNEL_MAP = {"Sorcerer": 77}
    room = _voice_channel(1, LIVE_PREFIX + "The Summit")

    result = await start_stream(
        _bot(avatar_channel), _guild([room]), _member(room),
        {"avatar_name": "sorcerer", "opponent_name": "Bo"},
    )

    assert result == {
        "invite_url": "https://discord.gg/invite1",
        "channel_id": "1",
        "channel_name": "The Summit",
        "announced": True,
    }
    invite = room.create_invite.await_args.kwargs
    assert invite["target_type"] == discord.InviteTarget.embedded_application
    assert invite["target_application_id"] == 4242
    sent = avatar_channel.send.await_args.kwargs
    assert "Ada is live" in sent["embed"].title
    assert "Bo" in sent["embed"].description
    assert sent["view"].children[0].url == "https://discord.gg/invite1"


@pytest.mark.asyncio
@patch("services.pso_stream.config")
async def test_stream_opens_a_room_when_the_player_is_not_in_voice(mock_config):
    mock_config.AVATAR_CHANNEL_MAP = {}
    mock_config.DYNAMIC_VOICE_HUB_ID = 999
    category = MagicMock()
    hub = _voice_channel(999, "Create a Room", category=category)
    busy = _voice_channel(2, "The Dungeon", members=[MagicMock()], category=category)
    category.voice_channels = [hub, busy]
    guild = _guild([hub, busy])
    new_room = _voice_channel(3, "The Summit", category=category)
    guild.create_voice_channel = AsyncMock(return_value=new_room)
    created = {}

    result = await start_stream(_bot(), guild, _member(), {"avatar_name": "Sorcerer"}, created)

    assert result["channel_id"] == "3"
    assert result["announced"] is False
    assert 3 in created
    assert guild.create_voice_channel.await_args.kwargs["category"] is category


@pytest.mark.asyncio
@patch("services.pso_stream.config")
async def test_stream_without_any_voice_channel_is_refused(mock_config):
    mock_config.AVATAR_CHANNEL_MAP = {}
    mock_config.DYNAMIC_VOICE_HUB_ID = 0
    with pytest.raises(LookupError):
        await start_stream(_bot(), _guild([]), _member(), {})


@pytest.mark.asyncio
async def test_unused_stream_rooms_are_removed():
    empty, used = _voice_channel(1, "The Summit"), _voice_channel(2, "The Dungeon", members=[MagicMock()])
    created = {1: 100.0, 2: 100.0, 3: 100.0}
    guild = _guild([empty, used])

    await remove_unused_rooms(guild, created, now=100.0 + 60)
    assert created == {1: 100.0}
    empty.delete.assert_not_awaited()

    await remove_unused_rooms(guild, created, now=100.0 + pso_stream.UNUSED_ROOM_SECONDS)
    assert created == {}
    empty.delete.assert_awaited_once()
    used.delete.assert_not_awaited()
