"""Play Sorcery Online gets its reply as soon as the game is saved.

The Discord work after a save (match cards, leaderboard refresh, DMs, prize
drops) took 3-7 s and PSO waited for all of it. It now runs in the
background, one game at a time, in the order the games were saved.
"""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from cogs.lfg import persistent_confirm
from cogs.lfg.persistent_confirm import run_followups_in_background, wait_for_followups
from repositories.elo_repo import get_pairing_by_id, mark_pairing_reported, save_pairing
from services.summit_result_reporting import record_sorcery_online_result


@pytest.mark.asyncio
async def test_follow_ups_run_one_at_a_time_in_order():
    order = []

    def job(name, delay):
        async def run():
            order.append(f"{name} start")
            await asyncio.sleep(delay)
            order.append(f"{name} end")
        return run

    run_followups_in_background(job("first", 0.02), "first")
    run_followups_in_background(job("second", 0), "second")
    await wait_for_followups()
    assert order == ["first start", "first end", "second start", "second end"]


@pytest.mark.asyncio
async def test_a_failed_follow_up_is_logged_and_the_next_still_runs():
    ran = []

    async def boom():
        raise RuntimeError("Discord is down")

    async def after():
        ran.append(True)

    with patch.object(persistent_confirm.logger, "error") as log_error:
        run_followups_in_background(boom, "match #1")
        run_followups_in_background(after, "match #2")
        await wait_for_followups()
    assert ran == [True]
    assert "match #1" in log_error.call_args.args


@pytest.mark.asyncio
async def test_pso_reply_does_not_wait_for_player_dms(mock_bot):
    pairing_id = save_pairing(1, 10, 20, "deck-a", "deck-b", "ranked")
    dms_may_finish = asyncio.Event()
    dms_done = []

    async def slow_dms(*_args, **_kwargs):
        await dms_may_finish.wait()
        dms_done.append(True)

    async def record(_interaction, _confirmation_id, data, **kwargs):
        assert kwargs.get("background_followups") is True
        mark_pairing_reported(1, 10, 20, pairing_id=pairing_id)
        return 77

    with patch(
        "services.summit_result_reporting._execute_match_confirmation",
        new=AsyncMock(side_effect=record),
    ), patch(
        "services.summit_result_reporting._notify_sorcery_online_match_recorded",
        new=AsyncMock(side_effect=slow_dms),
    ), patch(
        "services.summit_result_reporting.load_match_card_for_pairing", return_value={},
    ), patch(
        "services.summit_result_reporting._display_name",
        new=AsyncMock(side_effect=lambda _bot, uid: f"P{uid}"),
    ):
        result = await asyncio.wait_for(
            record_sorcery_online_result(
                mock_bot, guild_id=1, pairing_id=pairing_id, queue_type="ranked",
                reporter_id=10, winner_id=10, loser_id=20,
            ),
            timeout=2,
        )
        # Replied with the saved game while the DMs are still going
        assert result == {"recorded": True, "duplicate": False, "match_id": 77}
        assert dms_done == []
        assert get_pairing_by_id(1, pairing_id)["status"] != "active"

        dms_may_finish.set()
        await wait_for_followups()
    assert dms_done == [True]


@pytest.mark.asyncio
async def test_saved_game_replies_before_the_leaderboard_refresh(mock_bot):
    """The real save path: the pairing is closed and the reply sent while the
    leaderboard refresh is still waiting."""
    from unittest.mock import MagicMock

    from cogs.lfg.persistent_confirm import (
        create_match_card_view,
        ensure_match_cards_table,
        ensure_pending_confirmations_table,
    )

    refresh_may_finish = asyncio.Event()
    refreshed = []

    async def slow_refresh():
        await refresh_may_finish.wait()
        refreshed.append(True)

    user = MagicMock()
    user.send = AsyncMock()
    mock_bot.fetch_user = AsyncMock(return_value=user)
    mock_bot.get_cog.return_value.update_leaderboard = AsyncMock(side_effect=slow_refresh)
    ensure_match_cards_table()
    ensure_pending_confirmations_table()
    pairing_id = save_pairing(1, 10, 20, "", "", "testing")
    create_match_card_view(
        bot=mock_bot, pairing_id=pairing_id, player1_id=10, player1_global="Alice",
        player2_id=20, player2_global="Bob", guild_id=1, match_type="testing",
    )
    with patch("cogs.lfg.pairing_messages.announce_match_id", AsyncMock()), \
            patch("cogs.lfg.persistent_confirm.edit_match_card_messages", AsyncMock()):
        result = await asyncio.wait_for(
            record_sorcery_online_result(
                mock_bot, guild_id=1, pairing_id=pairing_id, queue_type="testing",
                reporter_id=10, winner_id=10, loser_id=20,
            ),
            timeout=5,
        )
        assert result["recorded"] is True and result["match_id"]
        assert get_pairing_by_id(1, pairing_id)["status"] == "reported"
        assert refreshed == []
        user.send.assert_not_awaited()  # DMs wait behind the refresh

        refresh_may_finish.set()
        await wait_for_followups()
    assert refreshed == [True]
    assert any(
        f"Match ID: #{result['match_id']}" in call.args[0] for call in user.send.await_args_list
    )
