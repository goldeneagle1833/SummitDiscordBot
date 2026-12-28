"""One player must never end up in two queue games at once (Paladin_of_Io, 2026-12-18).

A join that was already on its way when the player got paired (a doubled Play
Sorcery Online join request, or a bot sweep re-joining a player who meanwhile
joined and got paired on their own) used to put them back in the queue, so the
next joiner paired them into a second game.
"""

import asyncio
import datetime
import time
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

from cogs.lfg import queue as queue_mod
from cogs.lfg.state import (
    REPAIR_COOLDOWN_SECONDS,
    forget_paired,
    last_paired_at,
    lfg_queue,
    mark_paired,
    matching_web_users,
    paired_since,
    rejoining_users,
    seconds_until_can_pair_again,
)
from cogs.lfg.voice import NO_VOICE

CURIOSA = "https://sorcerytcg.com/decks/"
WILL = 444000111


@pytest.fixture(autouse=True)
def _clean_state():
    lfg_queue.clear()
    matching_web_users.clear()
    last_paired_at.clear()
    rejoining_users.clear()
    yield
    lfg_queue.clear()
    matching_web_users.clear()
    last_paired_at.clear()
    rejoining_users.clear()


def _cog(mock_bot, partner=None):
    lfg_cog = mock_bot.get_cog.return_value
    lfg_cog.check_if_someone_is_lfg.return_value = partner
    lfg_cog.resolve_match_type.return_value = "testing"
    lfg_cog.update_lfg_status = AsyncMock()

    def add(ctx, timeframe, deck_url=None, queue_type="ranked", **_kw):
        lfg_queue.setdefault(ctx.author.id, {"queues": {}})["queues"][queue_type] = {
            "timestamp": datetime.datetime.now(), "timeframe": timeframe, "deck_url": deck_url,
        }

    lfg_cog.add_to_lfg_queue.side_effect = add
    return lfg_cog


def _patches():
    return (
        patch.object(queue_mod, "ranked_block_message", return_value=None),
        patch.object(queue_mod, "save_pairing", return_value=91),
        patch.object(queue_mod, "provision_match_and_publish_results", AsyncMock(return_value={})),
        patch.object(queue_mod, "send_pairing_messages", AsyncMock()),
        patch.object(queue_mod, "announce_pairing", AsyncMock()),
        patch.object(queue_mod, "create_match_card_view", return_value=None),
    )


async def _join(mock_bot, interaction, **kw):
    p = _patches()
    with p[0], p[1], p[2], p[3], p[4], p[5]:
        await queue_mod._process_queue_join(
            mock_bot, interaction, "testing", 30, f"{CURIOSA}me", voice=NO_VOICE, **kw,
        )
        for _ in range(3):
            await asyncio.gather(*list(queue_mod._background_tasks))


def test_paired_since_compares_with_the_join_time():
    before = time.monotonic()
    mark_paired(1, 2)
    after = time.monotonic() + 1
    assert paired_since(1, before) and paired_since(2, before)
    assert not paired_since(1, after)
    assert not paired_since(3, before)


@pytest.mark.asyncio
async def test_a_pairing_records_both_players(mock_bot, mock_interaction):
    lfg_queue[WILL] = {"queues": {"testing": {"deck_url": f"{CURIOSA}w", "voice": NO_VOICE}}}
    _cog(mock_bot, partner=WILL)
    started = time.monotonic()
    await _join(mock_bot, mock_interaction)
    assert paired_since(mock_interaction.user.id, started)
    assert paired_since(WILL, started)


@pytest.mark.asyncio
async def test_join_sent_before_the_player_was_paired_does_not_queue_them_again(mock_bot, mock_interaction):
    # The player's join is on its way (asked for at ``requested``)...
    requested = time.monotonic()
    # ...and before it runs they get paired with Will another way
    mark_paired(mock_interaction.user.id, WILL)
    lfg_cog = _cog(mock_bot, partner=None)
    await _join(mock_bot, mock_interaction, requested_at=requested)
    assert mock_interaction.user.id not in lfg_queue
    lfg_cog.add_to_lfg_queue.assert_not_called()
    lfg_cog.check_if_someone_is_lfg.assert_not_called()
    assert "just paired" in mock_interaction.followup.send.await_args.args[0]


def _paired_seconds_ago(seconds, *user_ids):
    for user_id in user_ids:
        last_paired_at[user_id] = time.monotonic() - seconds


@pytest.mark.asyncio
async def test_a_new_join_after_the_game_still_queues(mock_bot, mock_interaction):
    _paired_seconds_ago(REPAIR_COOLDOWN_SECONDS + 1, mock_interaction.user.id, WILL)
    lfg_cog = _cog(mock_bot, partner=None)
    await _join(mock_bot, mock_interaction)  # asked for now, after the pairing
    lfg_cog.add_to_lfg_queue.assert_called_once()
    assert "testing" in lfg_queue[mock_interaction.user.id]["queues"]


@pytest.mark.asyncio
async def test_doubled_join_request_pairs_the_player_only_once(mock_bot, mock_interaction):
    """Two joins for one player in flight together: the first pairs them, the second is dropped."""
    lfg_queue[WILL] = {"queues": {"testing": {"deck_url": f"{CURIOSA}w", "voice": NO_VOICE}}}
    lfg_cog = _cog(mock_bot, partner=WILL)
    first_requested = second_requested = time.monotonic()
    await _join(mock_bot, mock_interaction, requested_at=first_requested)
    # Will is gone; nobody else is waiting
    lfg_cog.check_if_someone_is_lfg.return_value = None
    await _join(mock_bot, mock_interaction, requested_at=second_requested)
    assert mock_interaction.user.id not in lfg_queue  # not waiting for a second opponent
    lfg_cog.add_to_lfg_queue.assert_not_called()


@pytest.mark.asyncio
async def test_skill_sweep_rejoin_carries_the_time_it_took_the_player_out():
    from cogs.lfg import skill_match

    entry = {
        "timestamp": datetime.datetime.now(), "timeframe": 30, "deck_url": None,
        "origin": "sorcery_online", "voice": NO_VOICE,
    }
    lfg_cog = MagicMock()
    bot = MagicMock()
    bot.get_cog.return_value = lfg_cog
    seen = {}

    async def fake_join(*args, **kwargs):
        seen["requested_at"] = kwargs.get("requested_at")
        seen["rejoining"] = dict(rejoining_users)

    before = time.monotonic()
    with patch.object(skill_match, "skill_players_ready", return_value=[(111, "ranked", entry)]), \
            patch("cogs.lfg.queue._process_queue_join", fake_join), \
            patch("utils.website_player.queue_member", AsyncMock(return_value=Mock(id=111))), \
            patch("services.matchmaking_api.WebsiteInteraction", MagicMock()):
        await skill_match.release_skill_waits(bot)
    assert seen["requested_at"] is not None and seen["requested_at"] >= before
    # Shown as still queued on Play Sorcery Online while the re-join runs, then cleared
    assert seen["rejoining"] == {111: "ranked"}
    assert rejoining_users == {}


@pytest.mark.asyncio
async def test_voice_hold_rejoin_carries_the_time_it_took_the_player_out():
    from cogs.lfg import voice_hold

    entry = {"timestamp": datetime.datetime.now(), "timeframe": 30, "deck_url": None, "voice": "voice"}
    bot = MagicMock()
    seen = {}

    async def fake_join(*args, **kwargs):
        seen["requested_at"] = kwargs.get("requested_at")

    before = time.monotonic()
    with patch.object(voice_hold, "held_players_ready", return_value=[(111, "ranked", entry)]), \
            patch("cogs.lfg.queue._process_queue_join", fake_join), \
            patch("utils.website_player.queue_member", AsyncMock(return_value=Mock(id=111))):
        await voice_hold.release_voice_holds(bot)
    assert seen["requested_at"] >= before
    assert rejoining_users == {}


# fefo, Unranked, 2026-12-24: paired with StealthCat, then a fresh join for fefo
# arrived moments later, queued him, and Sky's join paired with him too.


def test_wait_left_counts_down_from_the_pairing():
    assert seconds_until_can_pair_again(1) == 0
    mark_paired(1)
    assert 0 < seconds_until_can_pair_again(1) <= REPAIR_COOLDOWN_SECONDS
    _paired_seconds_ago(REPAIR_COOLDOWN_SECONDS - 30, 1)
    assert 25 <= seconds_until_can_pair_again(1) <= 30
    _paired_seconds_ago(REPAIR_COOLDOWN_SECONDS + 1, 1)
    assert seconds_until_can_pair_again(1) == 0
    forget_paired(1)
    assert 1 not in last_paired_at


@pytest.mark.asyncio
async def test_fresh_join_moments_after_a_pairing_is_not_queued(mock_bot, mock_interaction):
    _paired_seconds_ago(5, mock_interaction.user.id, WILL)
    lfg_cog = _cog(mock_bot, partner=None)
    await _join(mock_bot, mock_interaction)  # asked for after the pairing
    assert mock_interaction.user.id not in lfg_queue  # nobody can pair with him now
    lfg_cog.add_to_lfg_queue.assert_not_called()
    lfg_cog.check_if_someone_is_lfg.assert_not_called()
    message = mock_interaction.followup.send.await_args.args[0]
    assert "just paired" in message and "seconds" in message


@pytest.mark.asyncio
async def test_fresh_join_moments_after_a_pairing_does_not_pair_a_second_game(mock_bot, mock_interaction):
    """The joiner side: someone is waiting, but the joiner was paired seconds ago."""
    lfg_queue[WILL] = {"queues": {"testing": {"deck_url": f"{CURIOSA}w", "voice": NO_VOICE}}}
    _paired_seconds_ago(10, mock_interaction.user.id)
    lfg_cog = _cog(mock_bot, partner=WILL)
    await _join(mock_bot, mock_interaction)
    assert WILL in lfg_queue  # Will keeps waiting for someone free
    lfg_cog.check_if_someone_is_lfg.assert_not_called()


@pytest.mark.asyncio
async def test_pairing_then_a_second_join_is_refused_end_to_end(mock_bot, mock_interaction):
    lfg_queue[WILL] = {"queues": {"testing": {"deck_url": f"{CURIOSA}w", "voice": NO_VOICE}}}
    lfg_cog = _cog(mock_bot, partner=WILL)
    await _join(mock_bot, mock_interaction)  # paired with Will
    lfg_cog.check_if_someone_is_lfg.return_value = None
    lfg_cog.check_if_someone_is_lfg.reset_mock()
    await _join(mock_bot, mock_interaction)  # a new join a moment later
    assert mock_interaction.user.id not in lfg_queue
    lfg_cog.add_to_lfg_queue.assert_not_called()


@pytest.mark.asyncio
async def test_a_failed_pairing_lets_both_players_join_again_at_once(mock_bot, mock_interaction):
    lfg_queue[WILL] = {"queues": {"testing": {"deck_url": f"{CURIOSA}w", "voice": NO_VOICE}}}
    _cog(mock_bot, partner=WILL)
    with patch.object(queue_mod, "save_pairing", side_effect=RuntimeError("db locked")):
        p = _patches()
        with p[0], p[2], p[3], p[4], p[5]:
            await queue_mod._process_queue_join(
                mock_bot, mock_interaction, "testing", 30, f"{CURIOSA}me", voice=NO_VOICE,
            )
    assert seconds_until_can_pair_again(mock_interaction.user.id) == 0
    assert seconds_until_can_pair_again(WILL) == 0
