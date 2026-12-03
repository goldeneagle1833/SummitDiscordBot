"""Each player's own queue join logs which voice boxes they ticked (admin Queue Voice Choices tab)."""

import sqlite3
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.modules.setdefault("config", MagicMock(GUILD_ID=1))

from cogs.lfg import queue as queue_mod
from cogs.lfg.state import lfg_queue
from cogs.lfg.voice import NO_VOICE, VOICE
from repositories import queue_voice_log_repo


@pytest.fixture(autouse=True)
def clear_queue():
    lfg_queue.clear()
    yield
    lfg_queue.clear()


def test_rows_round_trip(tmp_path, monkeypatch):
    db = tmp_path / "match_records.db"
    monkeypatch.setattr(queue_voice_log_repo, "DB_NAME", str(db))
    queue_voice_log_repo.record_queue_voice_choice(5, "ranked", "discord", True, True)
    queue_voice_log_repo.record_queue_voice_choice(6, "testing", None, False, True)
    rows = sqlite3.connect(db).execute(
        "SELECT user_id, queue_type, origin, voice, no_voice FROM queue_voice_joins ORDER BY id"
    ).fetchall()
    assert rows == [("5", "ranked", "discord", 1, 1), ("6", "testing", "discord", 0, 1)]


async def _join(queue_type, voice, flexible, **kwargs):
    lfg_cog = MagicMock()
    lfg_cog.check_if_someone_is_lfg.return_value = None
    lfg_cog.update_lfg_status = AsyncMock()
    bot = MagicMock()
    bot.get_cog.return_value = lfg_cog
    interaction = MagicMock()
    interaction.user.id = 111
    interaction.followup.send = AsyncMock()
    interaction.user.send = AsyncMock()
    record = MagicMock()
    with patch.object(queue_mod, "get_pairing_ban", return_value=None), \
            patch.object(queue_mod, "ranked_block_message", return_value=None), \
            patch.object(queue_mod, "needs_avatar", return_value=False), \
            patch.object(queue_mod, "record_queue_voice_choice", record):
        await queue_mod._process_queue_join(
            bot, interaction, queue_type, 30, None, voice=voice, voice_flexible=flexible, **kwargs
        )
    return record


@pytest.mark.asyncio
@pytest.mark.parametrize("voice, flexible, ticked", [
    (VOICE, False, (True, False)),
    (NO_VOICE, False, (False, True)),
    (VOICE, True, (True, True)),
])
async def test_players_own_join_logs_the_ticked_boxes(voice, flexible, ticked):
    record = await _join("ranked", voice, flexible, record_voice_choice=True)
    record.assert_called_once_with(111, "ranked", "discord", *ticked)


@pytest.mark.asyncio
async def test_bot_rejoins_are_not_logged():
    record = await _join("ranked", VOICE, True)
    record.assert_not_called()


@pytest.mark.asyncio
async def test_limited_has_no_voice_choice_to_log():
    record = await _join("limited", VOICE, False, record_voice_choice=True)
    record.assert_not_called()


@pytest.mark.asyncio
async def test_already_in_queue_is_not_logged():
    lfg_queue[111] = {"queues": {"ranked": {}}}
    record = await _join("ranked", VOICE, False, record_voice_choice=True)
    record.assert_not_called()


@pytest.mark.asyncio
async def test_a_logging_failure_never_blocks_the_join():
    lfg_cog = MagicMock()
    lfg_cog.check_if_someone_is_lfg.return_value = None
    lfg_cog.update_lfg_status = AsyncMock()
    bot = MagicMock()
    bot.get_cog.return_value = lfg_cog
    interaction = MagicMock()
    interaction.user.id = 111
    interaction.followup.send = AsyncMock()
    interaction.user.send = AsyncMock()
    with patch.object(queue_mod, "get_pairing_ban", return_value=None), \
            patch.object(queue_mod, "ranked_block_message", return_value=None), \
            patch.object(queue_mod, "needs_avatar", return_value=False), \
            patch.object(queue_mod, "record_queue_voice_choice", side_effect=sqlite3.OperationalError("locked")):
        await queue_mod._process_queue_join(
            bot, interaction, "ranked", 30, None, voice=VOICE, record_voice_choice=True
        )
    lfg_cog.add_to_lfg_queue.assert_called_once()
