"""Queued seasons start by themselves: !schedule_season / !schedule_limited_season."""

import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from cogs.season_schedule import SeasonScheduleCog, describe, parse_season_args
from repositories import season_schedule_repo
from repositories.elo_repo import get_active_event, set_event_scheduled_end
from services.elo_service import start_new_event


def _cog():
    """The cog without its loop running."""
    cog = SeasonScheduleCog.__new__(SeasonScheduleCog)
    cog.bot = MagicMock()
    cog.bot.user.id = 1
    cog.bot.get_cog.return_value = None
    cog._announce = AsyncMock()
    return cog


def _ctx():
    ctx = MagicMock()
    ctx.author.id = 42
    ctx.author.display_name = "Admin"
    ctx.send = AsyncMock()
    return ctx


def test_parse_reads_mode_system_name_start_and_end():
    assert parse_season_args("avatar glicko2 Season 10 <t:1798779600:F> <t:1802494740:F>") == (
        "avatar", "glicko2", "Season 10", 1798779600, 1802494740,
    )
    # Left out: the defaults (the running season's) are kept
    assert parse_season_args("Season 10 <t:1798779600> <t:1802494740>", "avatar", "glicko2")[:3] == (
        "avatar", "glicko2", "Season 10",
    )


@pytest.mark.asyncio
async def test_schedule_season_copies_the_running_seasons_mode_and_queues_it():
    start_new_event("Season 9", elo_mode="avatar", rating_system="glicko2")
    start, end = int(time.time()) + 3600, int(time.time()) + 7200
    ctx = _ctx()

    with patch("cogs.season_schedule.log_admin_action"):
        await SeasonScheduleCog.schedule_season.callback(_cog(), ctx, text=f"Season 10 <t:{start}:F> <t:{end}:F>")

    [row] = season_schedule_repo.pending()
    assert (row["event_name"], row["elo_mode"], row["rating_system"]) == ("Season 10", "avatar", "glicko2")
    assert (row["start_at"], row["end_at"]) == (start, end)
    assert "Queued" in ctx.send.await_args.args[0]


@pytest.mark.asyncio
async def test_schedule_season_refuses_past_or_missing_times():
    ctx = _ctx()
    past = int(time.time()) - 60
    await SeasonScheduleCog.schedule_season.callback(_cog(), ctx, text=f"Season 10 <t:{past}> <t:{past + 99999}>")
    await SeasonScheduleCog.schedule_season.callback(_cog(), ctx, text=f"Season 10 <t:{past + 9999}>")
    assert season_schedule_repo.pending() == []
    assert all("Nothing was queued" in c.args[0] for c in ctx.send.await_args_list)


@pytest.mark.asyncio
async def test_due_season_starts_with_its_end_time_and_ticket_role():
    start = int(time.time()) - 5
    end = int(time.time()) + 86400
    season_schedule_repo.schedule("constructed", "Season 10", start, end, "avatar", "glicko2")
    cog = _cog()

    with patch("repositories.ticket_roles_repo.activate_on_sale_role", return_value={"role_id": 555}), \
            patch("cogs.season_schedule.log_admin_action"):
        await SeasonScheduleCog.start_due_seasons.coro(cog)

    event = get_active_event()
    assert event["event_name"] == "Season 10"
    assert event["scheduled_end_at"] == end
    assert event["elo_mode"] == "avatar" and event["rating_system"] == "glicko2"
    assert season_schedule_repo.pending() == []
    embed = cog._announce.await_args.args[0]
    assert "Season 10 has started" in embed.title and "<@&555>" in embed.description


@pytest.mark.asyncio
async def test_a_running_season_is_never_cut_short():
    start_new_event("Season 9", elo_mode="avatar", scheduled_end_at=int(time.time()) + 3600)
    season_schedule_repo.schedule("constructed", "Season 10", int(time.time()) - 5, int(time.time()) + 9999)
    cog = _cog()

    await SeasonScheduleCog.start_due_seasons.coro(cog)

    assert get_active_event()["event_name"] == "Season 9"
    [row] = season_schedule_repo.pending()
    assert "still running" in row["note"] and "still running" in describe(row)
    cog._announce.assert_not_awaited()

    # Once Season 9 has ended, the next tick starts Season 10
    set_event_scheduled_end(get_active_event()["event_id"], None)
    from services.elo_service import end_current_event
    end_current_event()
    with patch("repositories.ticket_roles_repo.activate_on_sale_role", return_value=None), \
            patch("cogs.season_schedule.log_admin_action"):
        await SeasonScheduleCog.start_due_seasons.coro(cog)
    assert get_active_event()["event_name"] == "Season 10"


@pytest.mark.asyncio
async def test_queued_limited_season_starts_when_none_is_running():
    from repositories.limited_repo import get_active_limited_event

    season_schedule_repo.schedule("limited", "Limited Season 10", int(time.time()) - 5)
    cog = _cog()

    with patch("cogs.season_schedule.log_admin_action"):
        await SeasonScheduleCog.start_due_seasons.coro(cog)

    assert get_active_limited_event()["event_name"] == "Limited Season 10"
    assert season_schedule_repo.pending() == []
    assert "Limited Season 10 has started" in cog._announce.await_args.args[0].title


@pytest.mark.asyncio
async def test_queued_limited_season_waits_for_the_running_one():
    from repositories.limited_repo import get_active_limited_event, start_limited_event

    start_limited_event("Limited Season 9")
    season_schedule_repo.schedule("limited", "Limited Season 10", int(time.time()) - 5)

    await SeasonScheduleCog.start_due_seasons.coro(_cog())

    assert get_active_limited_event()["event_name"] == "Limited Season 9"
    assert "still running" in season_schedule_repo.pending("limited")[0]["note"]


def test_queuing_again_replaces_and_clear_drops():
    season_schedule_repo.schedule("constructed", "Season 10", int(time.time()) + 100, int(time.time()) + 200)
    season_schedule_repo.schedule("constructed", "Season 10b", int(time.time()) + 100, int(time.time()) + 200)
    assert [r["event_name"] for r in season_schedule_repo.pending()] == ["Season 10b"]
    assert season_schedule_repo.cancel("constructed") == 1
    assert season_schedule_repo.pending() == []
