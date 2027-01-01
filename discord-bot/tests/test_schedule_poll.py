"""Tests for the /schedule availability poll."""

import os
import sys
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import discord
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cogs import schedule_poll as sp
from repositories import schedule_polls_repo as repo

ET = ZoneInfo("America/New_York")


@pytest.fixture(autouse=True)
def _tables():
    repo.create_schedule_poll_tables()


def _make_poll(options, organizer_id=1, ping_kind="role", ping_id=500, closes_at=None):
    pid = repo.create_poll(
        guild_id=10, channel_id=20, organizer_id=organizer_id, title="Limited Top 8 Draft",
        ping_kind=ping_kind, ping_id=ping_id, timezone_name="eastern", options=options,
        closes_at=closes_at or options[0] - 7200,
    )
    repo.set_message_id(pid, 999)
    return repo.get_poll(pid)


# ---------------------------------------------------------------- dates

def test_first_pickable_date_skips_five_days_in_organizer_zone():
    # 2026-12-03 02:00 UTC is still Dec 2 in Eastern time.
    now = datetime(2026, 12, 3, 2, 0, tzinfo=timezone.utc)
    assert sp.first_pickable_date(now, ET) == date(2026, 12, 7)
    now = datetime(2026, 12, 3, 15, 0, tzinfo=timezone.utc)
    assert sp.first_pickable_date(now, ET) == date(2026, 12, 8)


def test_weeks_reach_at_least_60_days_and_fit_a_dropdown():
    weeks = sp.week_starts(date(2026, 12, 8))
    assert len(weeks) <= 25
    assert (weeks[-1] + __import__("datetime").timedelta(days=6) - date(2026, 12, 8)).days >= 60
    assert sp.week_days(weeks[1])[0] == date(2026, 12, 15)
    assert len(sp.week_days(weeks[0])) == 7


def test_to_unix_uses_the_organizer_zone_and_dst():
    winter = sp.to_unix(date(2026, 12, 12), 10, ET)
    assert datetime.fromtimestamp(winter, tz=timezone.utc).hour == 15
    summer = sp.to_unix(date(2027, 6, 12), 10, ET)
    assert datetime.fromtimestamp(summer, tz=timezone.utc).hour == 14


def test_option_label_and_summary():
    ts = sp.to_unix(date(2026, 12, 12), 10, ET)
    assert sp.option_label(ts, ET, "ET") == "Sat Dec 12 · 10 AM ET"
    ts2 = sp.to_unix(date(2026, 12, 12), 13, ET)
    ts3 = sp.to_unix(date(2026, 12, 11), 0, ET)
    text = sp.summarize_options([ts2, ts, ts3], ET)
    assert text.splitlines() == ["**Fri, Dec 11** · 12 AM", "**Sat, Dec 12** · 10 AM, 1 PM"]


# ---------------------------------------------------------------- builder

def _builder(now=None):
    now = now or datetime(2026, 12, 3, 15, 0, tzinfo=timezone.utc)
    return sp.ScheduleBuilderView(
        MagicMock(), organizer_id=1, title="Draft", ping=None, tz_key="eastern", close_days=2, now=now
    )


@pytest.mark.asyncio
async def test_builder_adds_days_any_number_of_options_and_undoes():
    view = _builder()
    assert view.day == date(2026, 12, 8)
    view.hours = [15, 16, 17, 18]
    view.add_current()
    view.day = date(2026, 12, 12)
    view.hours = [8, 9, 10]
    view.add_current()
    assert len(view.options) == 7
    assert view.hours == []
    view.history and view.options  # noqa
    view.options = view.history.pop()
    assert len(view.options) == 4


@pytest.mark.asyncio
async def test_builder_caps_at_25_options():
    view = _builder()
    view.hours = list(range(24))
    view.add_current()
    view.day = date(2026, 12, 9)
    view.hours = list(range(24))
    note = view.add_current()
    assert len(view.options) == 25
    assert "25" in note


@pytest.mark.asyncio
async def test_builder_dropdowns_fit_discord_limits():
    view = _builder()
    selects = [c for c in view.children if isinstance(c, discord.ui.Select)]
    assert len(selects) == 3
    assert all(len(s.options) <= 25 for s in selects)
    assert max(c.row for c in view.children) <= 4
    buttons = {c.label: c for c in view.children if isinstance(c, discord.ui.Button)}
    assert buttons["Post poll"].disabled  # nothing added yet


# ---------------------------------------------------------------- tally + embed

def test_tally_and_embed_show_best_names_and_missing():
    base = sp.to_unix(date(2026, 12, 12), 10, ET)
    poll = _make_poll([base, base + 3600, base + 7200])
    repo.save_vote(poll["id"], 101, "Mitch", [0, 1])
    repo.save_vote(poll["id"], 102, "Olli", [1])
    repo.save_vote(poll["id"], 103, "Sam", [], cant_make=True)
    repo.save_vote(poll["id"], 102, "Olli", [1, 2])  # changing your answer replaces it
    votes = repo.get_votes(poll["id"])
    t = sp.tally(poll, votes)
    assert t["counts"] == [1, 2, 1]
    assert t["best"] == [1]
    assert t["answered"] == {101, 102, 103}
    embed = sp.build_poll_embed(poll, votes, not_answered=["Jo"], total=4)
    d = embed.description
    assert f"<t:{base + 3600}:F> · **2** of 4 ★ **Best**" in d
    assert "└ Mitch, Olli" in d
    assert "Can't make any: Sam" in d
    assert "Not answered yet: Jo" in d
    assert "3 of 4 answered" in d


def test_poll_view_has_dropdown_for_every_option_and_hides_after_pick():
    base = sp.to_unix(date(2026, 12, 12), 10, ET)
    poll = _make_poll([base + i * 3600 for i in range(25)])
    view = sp.poll_view(poll)
    select = [c for c in view.children if isinstance(c, discord.ui.Select)][0]
    assert len(select.options) == 25 and select.max_values == 25
    assert select.custom_id == f"schpoll:{poll['id']}:vote"
    repo.mark_closed(poll["id"])
    closed = sp.poll_view(repo.get_poll(poll["id"]))
    assert [c.label for c in closed.children] == ["Pick a time"]
    repo.mark_picked(poll["id"], 3)
    assert sp.poll_view(repo.get_poll(poll["id"])) is None


# ---------------------------------------------------------------- repo jobs

def test_close_and_reminder_jobs_find_the_right_polls():
    now = int(datetime.now(timezone.utc).timestamp())
    poll = _make_poll([now + 2 * 86400], closes_at=now - 5)
    assert [p["id"] for p in repo.get_polls_to_close(now)] == [poll["id"]]
    repo.mark_closed(poll["id"])
    assert repo.get_polls_to_close(now) == []
    repo.mark_picked(poll["id"], 0, now_ts=now)
    assert repo.get_reminders_due(now) == []
    assert [p["id"] for p in repo.get_reminders_due(now + 2 * 86400 - 3000)] == [poll["id"]]
    repo.mark_reminder_sent(poll["id"])
    assert repo.get_reminders_due(now + 2 * 86400) == []


def test_picking_a_time_inside_the_hour_skips_the_reminder():
    now = int(datetime.now(timezone.utc).timestamp())
    poll = _make_poll([now + 600])
    repo.mark_picked(poll["id"], 0, now_ts=now)
    assert repo.get_poll(poll["id"])["reminder_sent"] == 1


# ---------------------------------------------------------------- permissions + presses

def _member(uid=5, roles=(), admin=False):
    perms = SimpleNamespace(administrator=admin)
    return SimpleNamespace(id=uid, roles=list(roles), guild_permissions=perms, display_name=f"user{uid}")


def test_is_organizer_admin_or_bracket_organizer_role():
    assert sp.is_organizer(_member(admin=True))
    assert sp.is_organizer(_member(roles=[SimpleNamespace(id=77, name="Bracket Organizer")]))
    assert not sp.is_organizer(_member(roles=[SimpleNamespace(id=78, name="Player")]))


def _interaction(user, values=None):
    inter = MagicMock()
    inter.user = user
    inter.data = {"values": values or []}
    inter.response = MagicMock()
    inter.response.send_message = AsyncMock()
    inter.response.is_done = MagicMock(return_value=False)
    inter.message = MagicMock()
    inter.message.edit = AsyncMock()
    inter.guild = None
    return inter


@pytest.mark.asyncio
async def test_vote_saves_and_updates_the_poll_message():
    base = sp.to_unix(date(2026, 12, 12), 10, ET)
    poll = _make_poll([base, base + 3600])
    cog = sp.SchedulePollCog(MagicMock())
    cog.bot.get_guild.return_value = None
    inter = _interaction(_member(uid=42), values=["1"])
    await cog.handle_press(inter, poll["id"], "vote")
    votes = repo.get_votes(poll["id"])
    assert votes[0]["user_id"] == 42 and votes[0]["choices"] == [1]
    assert inter.response.send_message.await_args.kwargs["ephemeral"] is True
    inter.message.edit.assert_awaited()


@pytest.mark.asyncio
async def test_only_the_organizer_can_pick_or_remind():
    base = sp.to_unix(date(2026, 12, 12), 10, ET)
    poll = _make_poll([base], organizer_id=1)
    cog = sp.SchedulePollCog(MagicMock())
    inter = _interaction(_member(uid=42))
    await cog.handle_press(inter, poll["id"], "pick")
    assert "Only the person who started" in inter.response.send_message.await_args.args[0]


@pytest.mark.asyncio
async def test_closed_poll_refuses_votes():
    base = sp.to_unix(date(2026, 12, 12), 10, ET)
    poll = _make_poll([base])
    repo.mark_closed(poll["id"])
    cog = sp.SchedulePollCog(MagicMock())
    inter = _interaction(_member(uid=42), values=["0"])
    await cog.handle_press(inter, poll["id"], "vote")
    assert "isn't taking answers" in inter.response.send_message.await_args.args[0]
    assert repo.get_votes(poll["id"]) == []


def test_schedule_poll_alias_has_the_same_options():
    cog_cls = sp.SchedulePollCog
    names = {c.name: c for c in cog_cls.__cog_app_commands__}
    assert "schedule" in names and "schedule-poll" in names
    opts = lambda c: [p.display_name for p in c.parameters]
    assert opts(names["schedule"]) == opts(names["schedule-poll"])
