"""/giveaway: draw a winner from the people who reacted to a message."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from cogs.utility import UtilityCog

HOST, MOD, BOT = 1, 2, 3
MSG = 1500000000000000099
LINK = f"https://discord.com/channels/7/50/{MSG}"


def _not_found():
    return discord.NotFound(MagicMock(status=404, reason="gone"), "Unknown")


def _reaction(emoji, *ids):
    async def users():
        for i in ids:
            yield SimpleNamespace(id=i, bot=i == BOT)

    return SimpleNamespace(emoji=emoji, users=users)


def _setup(*reactions, gone=(), here=50, admin=True):
    """The giveaway message is in channel 50; the command is run in `here`."""
    message = SimpleNamespace(
        id=MSG, author=SimpleNamespace(id=HOST), reactions=list(reactions), jump_url=LINK
    )

    async def fetch_message(message_id):
        if message_id != MSG:
            raise _not_found()
        return message

    async def fetch_member(user_id):
        if user_id in gone:
            raise _not_found()
        return SimpleNamespace(id=user_id, mention=f"<@{user_id}>")

    source = SimpleNamespace(id=50, fetch_message=fetch_message, send=AsyncMock())
    other = SimpleNamespace(id=60, fetch_message=AsyncMock(side_effect=_not_found()), send=AsyncMock())
    guild = SimpleNamespace(
        id=7, fetch_member=fetch_member, get_channel_or_thread={50: source, 60: other}.get,
        fetch_channel=AsyncMock(side_effect=_not_found()),
    )
    return SimpleNamespace(
        guild=guild, channel=source if here == 50 else other,
        user=SimpleNamespace(
            id=MOD, mention="<@2>", display_name="Mod", roles=[],
            guild_permissions=SimpleNamespace(administrator=admin),
        ),
        response=SimpleNamespace(defer=AsyncMock()), followup=SimpleNamespace(send=AsyncMock()),
    )


async def _winner(interaction, *args):
    await UtilityCog.giveaway_slash.callback(UtilityCog(MagicMock()), interaction, *args)
    call = interaction.channel.send.call_args
    return call.kwargs if call else None


async def _error(interaction, *args):
    assert await _winner(interaction, *args) is None
    return interaction.followup.send.call_args.args[0]


async def test_one_entry_each_without_bots_host_or_runner():
    interaction = _setup(_reaction("🎉", HOST, MOD, BOT, 10, 11), _reaction("🔥", 10))
    seen = set()
    for _ in range(60):
        sent = await _winner(interaction, LINK)
        seen.add(sent["content"])
        assert sent["embed"].fields[0].value == "2"
    assert seen == {"<@10>", "<@11>"}


async def test_message_id_in_same_channel_and_link_from_another():
    assert (await _winner(_setup(_reaction("🎉", 10)), str(MSG)))["content"] == "<@10>"
    assert (await _winner(_setup(_reaction("🎉", 10), here=60), LINK))["content"] == "<@10>"
    assert "use its link" in await _error(_setup(_reaction("🎉", 10), here=60), str(MSG))


async def test_emoji_filter():
    interaction = _setup(_reaction("🎉", 10), _reaction("🔥", 11))
    for _ in range(20):
        assert (await _winner(interaction, LINK, "🔥"))["content"] == "<@11>"


async def test_skips_people_who_left():
    interaction = _setup(_reaction("🎉", 10, 11), gone={10})
    for _ in range(20):
        assert (await _winner(interaction, LINK))["content"] == "<@11>"


async def test_problems_are_told_privately():
    assert "No one to pick from" in await _error(_setup(_reaction("🎉", HOST, BOT)), LINK)
    assert "another server" in await _error(_setup(), LINK.replace("/7/", "/8/"))
    assert "couldn't open" in await _error(_setup(), LINK.replace("/50/", "/51/"))
    assert "message link" in await _error(_setup(), "hello")
    assert "administrator" in await _error(_setup(_reaction("🎉", 10), admin=False), LINK)
