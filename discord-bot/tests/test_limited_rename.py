"""Renaming a Limited season, and archives keeping their own season's name."""

import sqlite3
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from cogs.lfg.cog import LFGCog
from repositories.limited_repo import (
    archive_limited_standings,
    create_limited_tables,
    end_limited_event,
    get_active_limited_event,
    get_latest_limited_event,
    rename_limited_event,
    start_limited_event,
    sync_limited_archive_names,
)


def _archive_names():
    conn = sqlite3.connect("elo.db")
    rows = conn.execute(
        "SELECT DISTINCT event_id, event_name FROM limited_event_standings_archive ORDER BY event_id"
    ).fetchall()
    conn.close()
    return rows


def _player(user_id, name, elo):
    create_limited_tables()
    conn = sqlite3.connect("elo.db")
    conn.execute(
        "INSERT INTO limited_elo (user_id, user_display_name, elo, lifetime_elo) VALUES (?, ?, ?, 1500)",
        (user_id, name, elo),
    )
    conn.commit()
    conn.close()


def _ctx():
    ctx = MagicMock()
    ctx.send = AsyncMock()
    ctx.author.id = 1
    ctx.author.display_name = "Bruce"
    return ctx


def test_rename_changes_the_season_and_its_archive_rows():
    old = start_limited_event("Old Season")
    _player(10, "A", 1600)
    archive_limited_standings(old["event_id"], "Old Season", "2026-12-01")
    end_limited_event()

    assert rename_limited_event(old["event_id"], "Fall League") == 1

    assert get_latest_limited_event()["event_name"] == "Fall League"
    assert _archive_names() == [(old["event_id"], "Fall League")]


def test_rename_of_a_missing_season_changes_nothing():
    create_limited_tables()
    assert rename_limited_event(999, "Nope") == 0


def test_sync_gives_mislabelled_archives_their_own_name_back():
    old = start_limited_event("December League")
    _player(10, "A", 1600)
    # The old bug: archived under the NEXT season's name
    archive_limited_standings(old["event_id"], "SorceryCon IV Grand Contest", "2026-12-31")
    end_limited_event()
    start_limited_event("SorceryCon IV Grand Contest")

    assert sync_limited_archive_names() == 1
    assert _archive_names() == [(old["event_id"], "December League")]
    assert sync_limited_archive_names() == 0  # already right


@pytest.mark.asyncio
async def test_rename_command_renames_the_running_season():
    start_limited_event("SorceryCon IV Grand Contest")
    ctx = _ctx()

    with patch("cogs.lfg.cog.log_admin_action") as log:
        await LFGCog.rename_limited_season.callback(MagicMock(), ctx, new_name="  AL + Gothic League  ")

    assert get_active_limited_event()["event_name"] == "AL + Gothic League"
    embed = ctx.send.await_args.kwargs["embed"]
    assert "SorceryCon IV Grand Contest" in embed.description
    assert "AL + Gothic League" in embed.description
    log.assert_called_once()


@pytest.mark.asyncio
async def test_rename_command_needs_a_name():
    start_limited_event("Season")
    ctx = _ctx()

    await LFGCog.rename_limited_season.callback(MagicMock(), ctx, new_name="   ")

    assert "rename_limited_season <new name>" in ctx.send.await_args.args[0]
    assert get_active_limited_event()["event_name"] == "Season"


@pytest.mark.asyncio
async def test_rename_command_with_no_running_season_renames_the_latest():
    start_limited_event("First")
    end_limited_event()
    ctx = _ctx()

    with patch("cogs.lfg.cog.log_admin_action"):
        await LFGCog.rename_limited_season.callback(MagicMock(), ctx, new_name="Renamed")

    assert get_latest_limited_event()["event_name"] == "Renamed"
    embed = ctx.send.await_args.kwargs["embed"]
    assert any("most recent" in f.value for f in embed.fields)


@pytest.mark.asyncio
async def test_starting_a_season_archives_the_old_one_under_its_own_name():
    start_limited_event("December League")
    _player(10, "A", 1600)
    cog = MagicMock()
    cog._draft_limited_bracket = AsyncMock(return_value=None)
    cog._announce_limited_top_cut = AsyncMock()

    with patch("cogs.lfg.cog.log_admin_action"), patch("cogs.lfg.cog.limited_top_cut", return_value=[]):
        await LFGCog.start_limited_season.callback(cog, _ctx(), season_name="January League")

    names = [name for _, name in _archive_names()]
    assert names == ["December League"]
    assert get_active_limited_event()["event_name"] == "January League"
