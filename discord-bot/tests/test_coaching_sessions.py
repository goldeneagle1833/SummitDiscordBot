"""Coaching sessions: the bot opens a private channel and DMs coach and buyer."""

import json
import sqlite3
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

sys.modules.setdefault("config", MagicMock(GUILD_ID=1))

from cogs import coaching_sessions  # noqa: E402
from cogs.store_notifications import StoreNotificationsCog  # noqa: E402

COACH = "222222222222222222"
BUYER = "111111111111111111"


@pytest.fixture()
def store_db(tmp_path):
    path = tmp_path / "store.db"
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE orders (id INTEGER PRIMARY KEY, order_number TEXT, status TEXT);
        CREATE TABLE coaches (id INTEGER PRIMARY KEY, user_id TEXT, display_name TEXT);
        CREATE TABLE coaching_sessions (
            id INTEGER PRIMARY KEY, order_id INTEGER, coach_id INTEGER,
            buyer_user_id TEXT, buyer_username TEXT, options TEXT, buyer_note TEXT,
            amount_cents INTEGER, coach_cents INTEGER, status TEXT, channel_id TEXT,
            done_at TEXT, done_by TEXT, updated_at TEXT, answers TEXT,
            delivery_url TEXT, rating INTEGER, rated_at TEXT);
        INSERT INTO orders VALUES (1, 'SUM-1', 'delivered');
        INSERT INTO coaches VALUES (5, '222222222222222222', 'Coach Ana');
    """)
    conn.execute(
        "INSERT INTO coaching_sessions (id, order_id, coach_id, buyer_user_id, "
        "buyer_username, options, buyer_note, amount_cents, coach_cents, status) "
        "VALUES (9, 1, 5, ?, 'Buyer Bob', ?, 'Help with my deck', 3500, 2800, 'paid')",
        (BUYER, json.dumps([{"id": 1, "name": "Deck review", "price_cents": 1500}])),
    )
    conn.commit()
    conn.close()
    with patch("cogs.store_notifications.STORE_DB_PATH", path):
        yield path


def _bot(coach_member=True, buyer_member=True):
    guild = MagicMock()
    members = {}
    if coach_member:
        members[int(COACH)] = MagicMock(name="coach")
    if buyer_member:
        members[int(BUYER)] = MagicMock(name="buyer")
    guild.get_member.side_effect = lambda uid: members.get(uid)
    guild.fetch_member = AsyncMock(
        side_effect=discord.NotFound(MagicMock(status=404), "Unknown Member"))
    guild.categories = [MagicMock()]
    guild.categories[0].name = "Coaching Sessions"
    channel = MagicMock(id=777, mention="#coaching-buyer-bob-9")
    channel.send = AsyncMock()
    guild.create_text_channel = AsyncMock(return_value=channel)
    bot = MagicMock()
    bot.get_guild.return_value = guild
    user = MagicMock()
    user.send = AsyncMock()
    bot.get_user.return_value = user
    return bot, guild, channel, user


def _row():
    return {"id": 3, "channel": "coaching_session", "recipient": COACH,
            "subject": "New coaching session: order SUM-1", "attempts": 0,
            "body": json.dumps({"session_id": 9})}


@pytest.mark.asyncio
async def test_opens_private_channel_and_dms(store_db):
    bot, guild, channel, user = _bot()
    await coaching_sessions.deliver_session(bot, _row(), AsyncMock())
    kwargs = guild.create_text_channel.await_args.kwargs
    assert guild.create_text_channel.await_args.args[0] == "coaching-buyer-bob-9"
    assert len(kwargs["overwrites"]) == 4  # everyone hidden, bot, coach, buyer
    channel.send.assert_awaited_once()
    assert user.send.await_count == 2  # coach + buyer
    assert coaching_sessions.load_session(9)["channel_id"] == "777"


@pytest.mark.asyncio
async def test_retry_does_not_make_second_channel(store_db):
    bot, guild, _, _ = _bot()
    await coaching_sessions.deliver_session(bot, _row(), AsyncMock())
    await coaching_sessions.deliver_session(bot, _row(), AsyncMock())
    assert guild.create_text_channel.await_count == 1


@pytest.mark.asyncio
async def test_coach_not_in_server_is_final(store_db):
    bot, _, _, _ = _bot(coach_member=False)
    with pytest.raises(coaching_sessions.CoachingProblem):
        await coaching_sessions.deliver_session(bot, _row(), AsyncMock())


@pytest.mark.asyncio
async def test_buyer_not_in_server_alerts_admins(store_db):
    bot, guild, _, _ = _bot(buyer_member=False)
    send_admin = AsyncMock()
    await coaching_sessions.deliver_session(bot, _row(), send_admin)
    assert len(guild.create_text_channel.await_args.kwargs["overwrites"]) == 3
    send_admin.assert_awaited_once()


def test_mark_done_once(store_db):
    assert coaching_sessions.mark_done(9, int(COACH)) is True
    assert coaching_sessions.mark_done(9, int(COACH)) is False
    assert coaching_sessions.load_session(9)["status"] == "done"


@pytest.mark.asyncio
async def test_cog_marks_problem_final_and_alerts(store_db):
    cog = StoreNotificationsCog.__new__(StoreNotificationsCog)
    cog.bot, _, _, _ = _bot(coach_member=False)
    cog._mark = MagicMock()
    cog._send_admin = AsyncMock()
    await cog._deliver_coaching(_row())
    assert cog._mark.call_args.kwargs["final"] is True
    cog._send_admin.assert_awaited_once()


@pytest.mark.asyncio
async def test_done_button_only_for_coach(store_db):
    button = coaching_sessions.CoachingDoneButton(9)
    interaction = MagicMock()
    interaction.user.id = int(BUYER)
    interaction.user.guild_permissions.manage_guild = False
    interaction.response.send_message = AsyncMock()
    interaction.client, _, _, buyer_dm = _bot()
    await button.callback(interaction)
    assert "Only the coach" in interaction.response.send_message.await_args.args[0]
    interaction.user.id = int(COACH)
    await button.callback(interaction)
    assert coaching_sessions.load_session(9)["status"] == "done"
    # The buyer is DMed the rating buttons
    view = buyer_dm.send.await_args.kwargs["view"]
    assert [c.custom_id for c in view.children][0] == "coaching-rate:9:1"


@pytest.mark.asyncio
async def test_answers_show_in_session_embed(store_db):
    conn = sqlite3.connect(store_db)
    conn.execute("UPDATE coaching_sessions SET answers = ? WHERE id = 9", (json.dumps(
        [{"option": "Deck review", "question": "Deck link?", "answer": "curiosa.io/x"}]),))
    conn.commit(); conn.close()
    embed = coaching_sessions.session_embed(coaching_sessions.load_session(9), "t")
    assert any(f.name == "Deck link? (Deck review)" and f.value == "curiosa.io/x"
               for f in embed.fields)


@pytest.mark.asyncio
async def test_done_notice_dms_link_and_rating_saves(store_db):
    conn = sqlite3.connect(store_db)
    conn.execute("UPDATE coaching_sessions SET status = 'done', channel_id = '777', "
                 "delivery_url = 'https://docs.example/notes' WHERE id = 9")
    conn.commit(); conn.close()
    bot, _, channel, user = _bot()
    bot.get_channel.return_value = channel
    await coaching_sessions.deliver_done(bot, {"body": json.dumps({"session_id": 9})})
    assert "https://docs.example/notes" in user.send.await_args.args[0]
    channel.send.assert_awaited_once()
    # Only the buyer can rate
    rate = coaching_sessions.CoachingRateButton(9, 4)
    interaction = MagicMock()
    interaction.response.send_message = AsyncMock()
    interaction.user.id = int(COACH)
    await rate.callback(interaction)
    assert coaching_sessions.load_session(9)["rating"] is None
    interaction.user.id = int(BUYER)
    await rate.callback(interaction)
    assert coaching_sessions.load_session(9)["rating"] == 4
