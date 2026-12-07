"""Queue waits are logged when they end (matched / left / expired) for Admin > Queue Wait Times."""

import datetime
import sqlite3
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.modules.setdefault("config", MagicMock(GUILD_ID=1))

from cogs.lfg import queue as queue_mod
from cogs.lfg import queue_waits
from cogs.lfg.cog import LFGCog
from cogs.lfg.state import lfg_queue
from cogs.lfg.voice import VOICE
from repositories import queue_wait_log_repo


@pytest.fixture(autouse=True)
def clear_queue():
    lfg_queue.clear()
    yield
    lfg_queue.clear()


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "match_records.db"
    monkeypatch.setattr(queue_wait_log_repo, "DB_NAME", str(path))
    return path


def _rows(db):
    return sqlite3.connect(db).execute(
        "SELECT user_id, queue_type, origin, outcome, wait_seconds FROM queue_waits ORDER BY id"
    ).fetchall()


def test_rows_round_trip(db):
    start = datetime.datetime(2026, 12, 7, 20, 0, 0)
    queue_wait_log_repo.record_queue_wait(5, "ranked", "discord", "matched", start, start + datetime.timedelta(seconds=95))
    queue_wait_log_repo.record_queue_wait(6, "testing", None, "left", start, start)
    assert _rows(db) == [("5", "ranked", "discord", "matched", 95.0), ("6", "testing", "discord", "left", 0.0)]


def test_unknown_outcome_is_refused(db):
    with pytest.raises(ValueError):
        queue_wait_log_repo.record_queue_wait(5, "ranked", "discord", "nope", None)


def test_wait_starts_at_first_join():
    t0, t1, t2 = (datetime.datetime(2026, 12, 7, 20, m) for m in (0, 5, 9))
    assert queue_waits.wait_start({"timestamp": t2}) == t2
    assert queue_waits.wait_start({"timestamp": t2, "queued_since": t1}) == t1
    assert queue_waits.wait_start({"timestamp": t2, "queued_since": t1, "wait_since": t0}) == t0


def test_logging_failure_never_raises(monkeypatch):
    monkeypatch.setattr(queue_waits, "record_queue_wait", MagicMock(side_effect=sqlite3.OperationalError("locked")))
    queue_waits.log_queue_wait(1, "ranked", "discord", "matched", None)


def test_leaving_logs_every_queue(db):
    now = datetime.datetime.now()
    queue_waits.log_user_left(7, {"queues": {
        "ranked": {"timestamp": now - datetime.timedelta(seconds=60), "origin": "sorcery_online"},
        "testing": {"timestamp": now - datetime.timedelta(seconds=30)},
    }}, now)
    assert _rows(db) == [
        ("7", "ranked", "sorcery_online", "left", 60.0),
        ("7", "testing", "discord", "left", 30.0),
    ]


def test_expired_entries_are_logged(db):
    cog = LFGCog.__new__(LFGCog)
    now = datetime.datetime.now()
    lfg_queue[9] = {"queues": {
        "ranked": {"timestamp": now - datetime.timedelta(minutes=31), "timeframe": 30},
        "testing": {"timestamp": now - datetime.timedelta(minutes=5), "timeframe": 30},
    }}
    cog.clean_expired_lfg()
    rows = _rows(db)
    assert [r[:4] for r in rows] == [("9", "ranked", "discord", "expired")]
    assert rows[0][4] >= 31 * 60
    assert list(lfg_queue[9]["queues"]) == ["testing"]


def test_add_to_queue_keeps_wait_since():
    cog = LFGCog.__new__(LFGCog)
    ctx = MagicMock()
    ctx.author.id = 4
    first = datetime.datetime(2026, 12, 7, 19, 0)
    cog.add_to_lfg_queue(ctx, 30, "deck", "ranked", wait_since=first)
    assert lfg_queue[4]["queues"]["ranked"]["wait_since"] == first
    cog.add_to_lfg_queue(ctx, 30, "deck", "testing")
    assert "wait_since" not in lfg_queue[4]["queues"]["testing"]


@pytest.mark.asyncio
async def test_a_match_logs_both_players(db):
    now = datetime.datetime.now()
    lfg_queue[222] = {"queues": {"ranked": {
        "timestamp": now - datetime.timedelta(seconds=40),
        "queued_since": now - datetime.timedelta(seconds=120),
        "timeframe": 30, "origin": "sorcery_online", "voice": VOICE,
    }}}
    lfg_cog = MagicMock()
    lfg_cog.check_if_someone_is_lfg.return_value = 222
    lfg_cog.resolve_match_type.return_value = "ranked"
    bot = MagicMock()
    bot.get_cog.return_value = lfg_cog
    bot.fetch_user = AsyncMock(side_effect=Exception("stop after pairing"))
    interaction = MagicMock()
    interaction.user.id = 111
    interaction.guild.get_member.return_value = None
    interaction.followup.send = AsyncMock()
    with patch.object(queue_mod, "get_pairing_ban", return_value=None), \
            patch.object(queue_mod, "ranked_block_message", return_value=None), \
            patch.object(queue_mod, "needs_avatar", return_value=False):
        await queue_mod._process_queue_join(bot, interaction, "ranked", 30, None, voice=VOICE)
    rows = _rows(db)
    assert [r[:4] for r in rows] == [
        ("222", "ranked", "sorcery_online", "matched"),
        ("111", "ranked", "discord", "matched"),
    ]
    assert 119 <= rows[0][4] <= 125  # from their first join, not the bot's re-join
    assert rows[1][4] == 0.0  # found someone waiting the moment they joined


@pytest.mark.asyncio
async def test_bot_rejoin_match_counts_from_the_wait_start(db):
    lfg_queue[222] = {"queues": {"ranked": {
        "timestamp": datetime.datetime.now(), "timeframe": 30, "voice": VOICE,
    }}}
    lfg_cog = MagicMock()
    lfg_cog.check_if_someone_is_lfg.return_value = 222
    lfg_cog.resolve_match_type.return_value = "ranked"
    bot = MagicMock()
    bot.get_cog.return_value = lfg_cog
    bot.fetch_user = AsyncMock(side_effect=Exception("stop after pairing"))
    interaction = MagicMock()
    interaction.user.id = 111
    interaction.guild.get_member.return_value = None
    interaction.followup.send = AsyncMock()
    started = datetime.datetime.now() - datetime.timedelta(minutes=3)
    with patch.object(queue_mod, "get_pairing_ban", return_value=None), \
            patch.object(queue_mod, "ranked_block_message", return_value=None), \
            patch.object(queue_mod, "needs_avatar", return_value=False):
        await queue_mod._process_queue_join(
            bot, interaction, "ranked", 30, None, voice=VOICE,
            queued_since=started + datetime.timedelta(minutes=1), wait_since=started,
        )
    joiner = [r for r in _rows(db) if r[0] == "111"][0]
    assert 179 <= joiner[4] <= 185
