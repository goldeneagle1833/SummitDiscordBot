"""Admins pick the winner of a no contest game from the website's Mod Tools.

The bot records it through the normal match pipeline (rated, counted) and
writes the match id back on the pick.
"""

import sqlite3
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from repositories import no_contest_repo
from repositories.elo_repo import save_pairing
from services.summit_result_reporting import record_no_contest_winner, record_sorcery_online_result
from utils.match_tables import live_matches
from cogs.lfg.persistent_confirm import wait_for_followups


@pytest.fixture(autouse=True)
def _past_no_contest_grace(monkeypatch):
    # These tests report "game not played" right after pairing; the 3-minute
    # grace has its own tests (test_no_contest_grace.py).
    monkeypatch.setattr("services.summit_result_reporting.NO_CONTEST_GRACE_SECONDS", 0)


async def _no_contest_game(bot, queue_type="ranked"):
    from cogs.lfg.persistent_confirm import ensure_match_cards_table, ensure_pending_confirmations_table
    ensure_pending_confirmations_table()  # created at bot start-up in production
    ensure_match_cards_table()
    pairing_id = save_pairing(
        1, 10, 20, "deck-a", "deck-b", queue_type,
        player1_avatar="Sparkmage", player2_avatar="Witch",
    )
    await record_sorcery_online_result(
        bot, guild_id=1, pairing_id=pairing_id, queue_type=queue_type,
        outcome="no_contest", reporter_id="10",
    )
    conn = sqlite3.connect("match_records.db")
    try:
        return conn.execute("SELECT id FROM no_contest_games WHERE pairing_id = ?", (pairing_id,)).fetchone()[0]
    finally:
        conn.close()


def _queue_pick(no_contest_id, winner, loser, by="Bruce"):
    conn = sqlite3.connect("match_records.db")
    try:
        no_contest_repo.ensure_awards_table(conn)
        conn.execute(
            "INSERT INTO no_contest_awards (no_contest_id, winner_id, loser_id, requested_by_id, requested_by_name)"
            " VALUES (?, ?, ?, '1', ?)",
            (no_contest_id, str(winner), str(loser), by),
        )
        conn.commit()
    finally:
        conn.close()


@pytest.mark.asyncio
async def test_pending_pick_records_a_real_rated_match(mock_bot):
    nc_id = await _no_contest_game(mock_bot)
    _queue_pick(nc_id, 20, 10)
    pending = no_contest_repo.get_pending_awards()
    assert len(pending) == 1 and pending[0]["queue_type"] == "ranked"

    names = {10: "Dodger", 20: "Strong Player"}
    with patch(
        "services.summit_result_reporting._notify_sorcery_online_match_recorded", new=AsyncMock(),
    ) as notify, patch(
        "services.summit_result_reporting._display_name",
        new=AsyncMock(side_effect=lambda _bot, uid: names[uid]),
    ):
        result = await record_no_contest_winner(mock_bot, pending[0])
        await wait_for_followups()  # the players' DMs follow the reply

    match_id = result["match_id"]
    assert match_id
    conn = sqlite3.connect("match_records.db")
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            f"SELECT winner_id, losser_id, match_type, pairing_id, match_comment FROM {live_matches()} WHERE rowid = ?",
            (match_id,),
        ).fetchone()
    finally:
        conn.close()
    assert (str(row["winner_id"]), str(row["losser_id"])) == ("20", "10")
    assert row["match_type"] == "ranked"
    assert "winner picked by Bruce" in row["match_comment"]
    notify.assert_awaited_once()
    assert "picked the winner" in notify.await_args.kwargs["note"]


@pytest.mark.asyncio
async def test_second_pick_for_the_same_game_is_refused(mock_bot):
    nc_id = await _no_contest_game(mock_bot)
    _queue_pick(nc_id, 20, 10)
    award = no_contest_repo.get_pending_awards()[0]
    no_contest_repo.finish_award(award["id"], "done", "ok", match_id=55)
    _queue_pick(nc_id, 10, 20)
    with pytest.raises(ValueError, match="already picked"):
        await record_no_contest_winner(mock_bot, no_contest_repo.get_pending_awards()[0])


@pytest.mark.asyncio
async def test_winner_must_be_one_of_the_players(mock_bot):
    nc_id = await _no_contest_game(mock_bot)
    _queue_pick(nc_id, 30, 10)
    with pytest.raises(ValueError, match="not the two players"):
        await record_no_contest_winner(mock_bot, no_contest_repo.get_pending_awards()[0])


@pytest.mark.asyncio
async def test_alert_loop_finishes_picks_and_posts_to_mod_channel(mock_bot):
    from cogs.moderation_alerts import ModerationAlertsCog

    nc_id = await _no_contest_game(mock_bot)
    _queue_pick(nc_id, 20, 10)
    cog = ModerationAlertsCog.__new__(ModerationAlertsCog)
    cog.bot = mock_bot
    with patch(
        "services.summit_result_reporting.record_no_contest_winner",
        new=AsyncMock(return_value={"match_id": 9, "winner_name": "B", "loser_name": "A"}),
    ), patch("cogs.moderation_alerts._post_to_mod_channel", new=AsyncMock()) as post, \
            patch("cogs.moderation_alerts.log_admin_action") as log:
        assert await cog.run_no_contest_awards() == 1
    assert no_contest_repo.get_pending_awards() == []
    assert no_contest_repo.award_already_done(nc_id) == 9
    assert "picked a winner" in post.await_args.args[1]
    log.assert_called_once()


@pytest.mark.asyncio
async def test_alert_loop_marks_failures_so_they_can_be_retried(mock_bot):
    from cogs.moderation_alerts import ModerationAlertsCog

    nc_id = await _no_contest_game(mock_bot)
    _queue_pick(nc_id, 20, 10)
    cog = ModerationAlertsCog.__new__(ModerationAlertsCog)
    cog.bot = mock_bot
    with patch(
        "services.summit_result_reporting.record_no_contest_winner",
        new=AsyncMock(side_effect=RuntimeError("boom")),
    ), patch("cogs.moderation_alerts._post_to_mod_channel", new=AsyncMock()):
        await cog.run_no_contest_awards()
    conn = sqlite3.connect("match_records.db")
    try:
        assert conn.execute("SELECT status FROM no_contest_awards").fetchone()[0] == "error"
    finally:
        conn.close()
    assert no_contest_repo.award_already_done(nc_id) is None
