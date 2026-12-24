"""!giveaway_react: draw a winner from the people who reacted to a message."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from cogs.utility import UtilityCog

HOST, MOD, BOT = 1, 2, 3


def _reaction(emoji, *ids):
    async def users():
        for i in ids:
            yield SimpleNamespace(id=i, bot=i == BOT)

    return SimpleNamespace(emoji=emoji, users=users)


def _setup(*reactions, gone=()):
    async def fetch_member(user_id):
        if user_id in gone:
            raise discord.NotFound(MagicMock(status=404, reason="gone"), "Unknown Member")
        return SimpleNamespace(id=user_id, mention=f"<@{user_id}>")

    guild = SimpleNamespace(fetch_member=fetch_member)
    message = SimpleNamespace(
        id=99, guild=guild, author=SimpleNamespace(id=HOST), reactions=list(reactions),
        jump_url="https://discord.com/channels/1/2/99",
    )
    ctx = SimpleNamespace(
        guild=guild, send=AsyncMock(), message=SimpleNamespace(reference=None),
        author=SimpleNamespace(id=MOD, mention="<@2>", display_name="Mod"),
        channel=SimpleNamespace(fetch_message=AsyncMock(return_value=message)),
    )
    return ctx, message


async def _run(ctx, *args):
    await UtilityCog.giveaway_react.callback(UtilityCog(MagicMock()), ctx, *args)
    return ctx.send.call_args


@pytest.mark.asyncio
async def test_one_entry_each_without_bots_host_or_runner():
    ctx, message = _setup(_reaction("🎉", HOST, MOD, BOT, 10, 11), _reaction("🔥", 10))
    seen = set()
    for _ in range(60):
        call = await _run(ctx, message)
        seen.add(call.kwargs["content"])
        assert call.kwargs["embed"].fields[0].value == "2 people"
    assert seen == {"<@10>", "<@11>"}


@pytest.mark.asyncio
async def test_emoji_filter():
    ctx, message = _setup(_reaction("🎉", 10), _reaction("🔥", 11))
    for _ in range(20):
        assert (await _run(ctx, message, "🔥")).kwargs["content"] == "<@11>"


@pytest.mark.asyncio
async def test_skips_people_who_left():
    ctx, message = _setup(_reaction("🎉", 10, 11), gone={10})
    for _ in range(20):
        assert (await _run(ctx, message)).kwargs["content"] == "<@11>"


@pytest.mark.asyncio
async def test_reply_and_no_entries_and_usage():
    ctx, _ = _setup(_reaction("🎉", 10))
    assert "Usage" in (await _run(ctx)).args[0]
    ctx.message.reference = SimpleNamespace(message_id=99)
    assert (await _run(ctx)).kwargs["content"] == "<@10>"
    ctx, message = _setup(_reaction("🎉", HOST, BOT))
    assert "No one to pick from" in (await _run(ctx, message)).args[0]
