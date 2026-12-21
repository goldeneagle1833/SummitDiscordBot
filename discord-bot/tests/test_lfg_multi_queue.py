"""Waiting in several queues at once, each with its own deck (Bruce, 2026-12-21).

The first match takes the player out of every queue, and a join for another
queue that was already on its way is dropped.
"""

import asyncio
import datetime
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from cogs.lfg import queue as queue_mod
from cogs.lfg.state import last_paired_at, lfg_queue, matching_web_users, paired_since
from cogs.lfg.voice import NO_VOICE

CURIOSA = "https://sorcerytcg.com/decks/"
WILL = 444000111
ME = 987654321


@pytest.fixture(autouse=True)
def _clean_state():
    lfg_queue.clear()
    matching_web_users.clear()
    last_paired_at.clear()
    yield
    lfg_queue.clear()
    matching_web_users.clear()
    last_paired_at.clear()


@pytest.fixture(autouse=True)
def _no_wait_log():
    # Wait-time logging writes to a database; record the calls instead
    with patch("cogs.lfg.queue_waits.record_queue_wait") as record:
        yield record


def _entry(deck, minutes_ago=0):
    return {
        "timestamp": datetime.datetime.now() - datetime.timedelta(minutes=minutes_ago),
        "timeframe": 60,
        "deck_url": deck,
        "voice": NO_VOICE,
    }


def _cog(mock_bot, partner=None):
    lfg_cog = mock_bot.get_cog.return_value
    lfg_cog.check_if_someone_is_lfg.return_value = partner
    lfg_cog.resolve_match_type.side_effect = lambda a, b: a
    lfg_cog.update_lfg_status = AsyncMock()

    def add(ctx, timeframe, deck_url=None, queue_type="ranked", **_kw):
        lfg_queue.setdefault(ctx.author.id, {"queues": {}})["queues"][queue_type] = {
            "timestamp": datetime.datetime.now(), "timeframe": timeframe, "deck_url": deck_url,
        }

    lfg_cog.add_to_lfg_queue.side_effect = add
    return lfg_cog


async def _join(mock_bot, interaction, queue_type, deck, **kw):
    with patch.object(queue_mod, "ranked_block_message", return_value=None), \
         patch.object(queue_mod, "needs_avatar", return_value=False), \
         patch.object(queue_mod, "save_pairing", return_value=91), \
         patch.object(queue_mod, "provision_match_and_publish_results", AsyncMock(return_value={})), \
         patch.object(queue_mod, "send_pairing_messages", AsyncMock()), \
         patch.object(queue_mod, "announce_pairing", AsyncMock()), \
         patch.object(queue_mod, "create_match_card_view", return_value=None):
        await queue_mod._process_queue_join(
            mock_bot, interaction, queue_type, 60, f"{CURIOSA}{deck}", voice=NO_VOICE, **kw,
        )
        for _ in range(3):
            await asyncio.gather(*list(queue_mod._background_tasks))


# --- joining several queues -------------------------------------------------


@pytest.mark.asyncio
async def test_player_waits_in_two_queues_with_different_decks(mock_bot, mock_interaction):
    _cog(mock_bot, partner=None)
    await _join(mock_bot, mock_interaction, "ranked", "ranked-deck")
    await _join(mock_bot, mock_interaction, "testing", "casual-deck")
    queues = lfg_queue[mock_interaction.user.id]["queues"]
    assert set(queues) == {"ranked", "testing"}
    assert queues["ranked"]["deck_url"].endswith("ranked-deck")
    assert queues["testing"]["deck_url"].endswith("casual-deck")


@pytest.mark.asyncio
async def test_same_queue_twice_is_refused(mock_bot, mock_interaction):
    lfg_cog = _cog(mock_bot, partner=None)
    await _join(mock_bot, mock_interaction, "ranked", "a")
    await _join(mock_bot, mock_interaction, "ranked", "b")
    assert lfg_cog.add_to_lfg_queue.call_count == 1
    assert lfg_queue[mock_interaction.user.id]["queues"]["ranked"]["deck_url"].endswith("a")
    assert "already in" in mock_interaction.followup.send.await_args.args[0]


@pytest.mark.asyncio
async def test_first_match_takes_both_players_out_of_every_queue(mock_bot, mock_interaction):
    # Will waits in Casual and Limited; I wait in Ranked
    lfg_queue[WILL] = {"queues": {"testing": _entry(f"{CURIOSA}w1"), "rumble": _entry(f"{CURIOSA}w2")}}
    lfg_cog = _cog(mock_bot, partner=None)
    await _join(mock_bot, mock_interaction, "ranked", "ranked-deck")
    # I also join Casual and Will is waiting there: we pair in Casual
    lfg_cog.check_if_someone_is_lfg.return_value = WILL
    started = time.monotonic() - 1
    await _join(mock_bot, mock_interaction, "testing", "casual-deck")
    assert mock_interaction.user.id not in lfg_queue  # out of Ranked too
    assert WILL not in lfg_queue  # out of Rumble too
    assert paired_since(mock_interaction.user.id, started) and paired_since(WILL, started)


@pytest.mark.asyncio
async def test_late_join_for_another_queue_after_the_match_is_dropped(mock_bot, mock_interaction):
    """A join for queue B sent before the player was paired in queue A must not queue them again."""
    requested = time.monotonic()
    lfg_queue[WILL] = {"queues": {"testing": _entry(f"{CURIOSA}w")}}
    lfg_cog = _cog(mock_bot, partner=WILL)
    await _join(mock_bot, mock_interaction, "testing", "casual-deck")
    lfg_cog.check_if_someone_is_lfg.return_value = None
    lfg_cog.add_to_lfg_queue.reset_mock()
    await _join(mock_bot, mock_interaction, "ranked", "ranked-deck", requested_at=requested)
    assert mock_interaction.user.id not in lfg_queue
    lfg_cog.add_to_lfg_queue.assert_not_called()
