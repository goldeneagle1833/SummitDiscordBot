"""No queue join while the player's Play Sorcery Online game is still open.

fefo, Unranked, 2026-12-24: paired with StealthCat at 10:23:16 UTC, PSO showed
him idle, and PSO sent one new join for him at 10:24:28 (72 s later). Sky's
join paired with him at 10:29:29, so he was in two games at once. The
2-minute rule covers 72 s; this covers a re-join at any point in the game.
"""

import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from cogs.lfg import queue as queue_mod
from cogs.lfg.state import (
    OPEN_TABLE_MAX_SECONDS,
    close_open_table,
    lfg_queue,
    note_open_table,
    open_table_for,
    open_tables,
)
from cogs.lfg.voice import NO_VOICE

GUILD = 111111111
FEFO = 501
STEALTHCAT = 502
PAIRING = 63217


@pytest.fixture(autouse=True)
def _clean():
    lfg_queue.clear()
    yield
    lfg_queue.clear()


def _cog(mock_bot):
    lfg_cog = mock_bot.get_cog.return_value
    lfg_cog.check_if_someone_is_lfg.return_value = None
    return lfg_cog


async def _join(mock_bot, interaction, pairing_status):
    pairing = {"status": pairing_status} if pairing_status else None
    with patch.object(queue_mod, "ranked_block_message", return_value=None), \
            patch("repositories.elo_repo.get_pairing_by_id", return_value=pairing):
        await queue_mod._process_queue_join(
            mock_bot, interaction, "unranked", 30, None, origin="sorcery_online", voice=NO_VOICE,
        )


def test_open_table_is_remembered_for_both_players_until_reported():
    note_open_table(GUILD, PAIRING, "unranked", [FEFO, STEALTHCAT])
    assert open_table_for(FEFO)["pairing_id"] == PAIRING
    assert open_table_for(STEALTHCAT)["pairing_id"] == PAIRING
    close_open_table(str(PAIRING))  # PSO sends the id as text in the URL
    assert open_table_for(FEFO) is None and open_table_for(STEALTHCAT) is None


def test_an_abandoned_table_stops_blocking_after_an_hour():
    note_open_table(GUILD, PAIRING, "unranked", [FEFO])
    open_tables[FEFO]["opened_at"] = time.monotonic() - OPEN_TABLE_MAX_SECONDS - 1
    assert open_table_for(FEFO) is None
    assert FEFO not in open_tables


@pytest.mark.asyncio
async def test_join_while_the_game_is_open_is_refused(mock_bot, mock_interaction):
    note_open_table(GUILD, PAIRING, "unranked", [mock_interaction.user.id])
    lfg_cog = _cog(mock_bot)
    await _join(mock_bot, mock_interaction, "active")
    lfg_cog.add_to_lfg_queue.assert_not_called()
    lfg_cog.check_if_someone_is_lfg.assert_not_called()
    assert mock_interaction.followup.send.await_args.args[0] == queue_mod.OPEN_TABLE_MESSAGE


@pytest.mark.asyncio
async def test_join_after_the_game_was_reported_another_way_goes_ahead(mock_bot, mock_interaction):
    note_open_table(GUILD, PAIRING, "unranked", [mock_interaction.user.id])
    lfg_cog = _cog(mock_bot)
    await _join(mock_bot, mock_interaction, "reported")
    lfg_cog.add_to_lfg_queue.assert_called_once()
    assert open_table_for(mock_interaction.user.id) is None


@pytest.mark.asyncio
async def test_join_with_no_open_table_is_unchanged(mock_bot, mock_interaction):
    lfg_cog = _cog(mock_bot)
    await _join(mock_bot, mock_interaction, None)
    lfg_cog.add_to_lfg_queue.assert_called_once()


@pytest.mark.asyncio
async def test_a_provisioned_table_blocks_both_players():
    players = [
        {"discord_user_id": FEFO, "origin": "sorcery_online", "opponent_name": "StealthCat"},
        {"discord_user_id": STEALTHCAT, "origin": "sorcery_online", "opponent_name": "fefo"},
    ]
    links = {FEFO: "https://pso.test/t/1", STEALTHCAT: "https://pso.test/t/2"}
    with patch.object(queue_mod, "provision_sorcery_online_match", AsyncMock(return_value=links)):
        await queue_mod.provision_match_and_publish_results(GUILD, PAIRING, "unranked", players)
    assert open_table_for(FEFO)["pairing_id"] == PAIRING
    assert open_table_for(STEALTHCAT)["pairing_id"] == PAIRING


@pytest.mark.asyncio
async def test_no_table_no_block():
    players = [{"discord_user_id": FEFO, "origin": "discord", "opponent_name": "Sky"}]
    with patch.object(queue_mod, "provision_sorcery_online_match", AsyncMock(return_value=None)):
        await queue_mod.provision_match_and_publish_results(GUILD, PAIRING, "unranked", players)
    assert open_table_for(FEFO) is None


@pytest.mark.asyncio
async def test_pso_result_report_closes_the_table_whatever_the_outcome():
    """Sky vs fefo closed with outcome "unknown": both can queue again."""
    from services.matchmaking_api import start_matchmaking_api

    runner = MagicMock(setup=AsyncMock(), cleanup=AsyncMock())
    with patch("services.matchmaking_api.web.AppRunner", return_value=runner) as app_runner, \
            patch("services.matchmaking_api.web.TCPSite", return_value=MagicMock(start=AsyncMock())):
        await start_matchmaking_api(MagicMock())
    app = app_runner.call_args[0][0]
    handler = next(
        r.handler for r in app.router.routes()
        if r.resource.canonical == "/matches/{guild_id}/{pairing_id}/results" and r.method == "POST"
    )
    note_open_table(GUILD, 63218, "unranked", [FEFO, 503])
    request = MagicMock()
    request.json = AsyncMock(return_value={"queue_type": "unranked", "outcome": "unknown"})
    request.match_info = {"guild_id": str(GUILD), "pairing_id": "63218"}
    with patch("services.matchmaking_api.record_sorcery_online_result", AsyncMock(return_value={"ok": True})):
        await handler(request)
    assert open_table_for(FEFO) is None and open_table_for(503) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("pairing_status,expected", [("active", True), ("completed", False)])
async def test_status_says_when_a_game_is_still_open(pairing_status, expected):
    """The website hides Join while the player's PSO table is open (status game_open)."""
    from services.matchmaking_api import _status

    open_tables.clear()
    note_open_table(GUILD, PAIRING, "unranked", [FEFO, STEALTHCAT])
    bot = MagicMock()
    bot.get_cog.return_value = None
    with patch("services.matchmaking_api._summit_member", return_value=(None, object())), \
            patch("services.matchmaking_api.enabled_queue_definitions", return_value=[]), \
            patch("repositories.elo_repo.get_pairing_by_id", return_value={"status": pairing_status}):
        status = await _status(bot, FEFO)
    assert status["game_open"] is expected
    open_tables.clear()


@pytest.mark.asyncio
async def test_status_game_open_is_false_without_a_table():
    from services.matchmaking_api import _status

    open_tables.clear()
    bot = MagicMock()
    bot.get_cog.return_value = None
    with patch("services.matchmaking_api._summit_member", return_value=(None, object())), \
            patch("services.matchmaking_api.enabled_queue_definitions", return_value=[]):
        status = await _status(bot, FEFO)
    assert status["game_open"] is False
