"""Opt-in Skill matching for the Ranked queue: rating gap that widens with wait time."""

import datetime
import sys
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

sys.modules.setdefault("config", MagicMock(GUILD_ID=1))

from cogs.lfg.cog import LFGCog
from cogs.lfg.skill_match import (
    MAX_GAP,
    START_GAP,
    allowed_gap,
    queue_rating as real_queue_rating,
    release_skill_waits,
    skill_players_ready,
)
from cogs.lfg.state import lfg_queue, matching_web_users
from cogs.lfg.voice import VOICE
from repositories.skill_match_repo import (
    clean_range,
    everyone_queues,
    set_everyone_queue,
    set_skill_match,
    set_skill_match_range,
    skill_match_ids,
    skill_match_range,
    wants_skill_match,
)

RATINGS = {111: 1500, 222: 1800, 333: 1550, 999: 1500}


def entry(seconds_ago, queue_type="ranked", avatar=None, **extra):
    e = {
        "timestamp": datetime.datetime.now() - datetime.timedelta(seconds=seconds_ago),
        "timeframe": 30,
        "deck_url": "https://deck.test/1",
        "origin": "discord",
        "voice": VOICE,
    }
    if avatar:
        e["avatar"] = avatar
    e.update(extra)
    return {"queues": {queue_type: e}}


@pytest.fixture
def lfg_cog():
    cog = object.__new__(LFGCog)
    cog.bot = Mock()
    cog.lfg_channel_id = 1
    cog.check_last_match_opponent = MagicMock(return_value=False)
    cog.clean_expired_lfg = MagicMock()
    return cog


@pytest.fixture
def ctx():
    c = Mock()
    c.author = Mock()
    c.author.id = 999
    return c


@pytest.fixture(autouse=True)
def fake_ratings():
    lfg_queue.clear()
    matching_web_users.clear()
    with patch("cogs.lfg.skill_match.queue_rating", side_effect=lambda uid, avatar=None: RATINGS.get(uid)):
        yield
    lfg_queue.clear()
    matching_web_users.clear()


def test_setting_is_off_by_default_and_round_trips():
    assert wants_skill_match(10) is False
    set_skill_match(10, True, "test")
    set_skill_match(10, True, "test")
    assert wants_skill_match(10) is True
    assert skill_match_ids([10, 20]) == {10}
    set_skill_match(10, False)
    assert wants_skill_match(10) is False


def test_gap_starts_at_120_widens_10_every_10_seconds_and_caps_at_400():
    assert allowed_gap(0) == START_GAP == 120
    assert allowed_gap(9) == 120
    assert allowed_gap(10) == 130
    assert allowed_gap(60) == 180
    assert allowed_gap(180) == 300
    assert allowed_gap(280) == 400
    assert allowed_gap(3600) == MAX_GAP == 400


def test_allowed_gap_follows_a_players_own_range():
    assert allowed_gap(0, 60, 200) == 60
    assert allowed_gap(60, 60, 200) == 120
    assert allowed_gap(3600, 60, 200) == 200
    assert allowed_gap(3600, 150, 150) == 150


def test_range_defaults_round_trip_and_survive_turning_off():
    assert skill_match_range(10) == (120, 400)
    assert set_skill_match_range(10, 80, 250, "test") == (80, 250)
    set_skill_match(10, True)
    set_skill_match(10, False)
    assert skill_match_range(10) == (80, 250)


def test_clean_range_limits():
    assert clean_range(5, 5000) == (50, 800)
    assert clean_range(300, 100) == (300, 300)
    assert clean_range(123, 456) == (120, 460)


def test_own_max_range_blocks_a_far_player_however_long_they_wait(lfg_cog, ctx):
    set_skill_match(222, True)
    set_skill_match_range(222, 100, 250)
    lfg_queue[222] = entry(20 * 60)  # waited ages, but 300 apart > max 250
    assert lfg_cog.check_if_someone_is_lfg(ctx, "ranked") is None


def test_wider_starting_range_pairs_at_once(lfg_cog, ctx):
    set_skill_match(222, True)
    set_skill_match_range(222, 300, 400)
    lfg_queue[222] = entry(0)
    assert lfg_cog.check_if_someone_is_lfg(ctx, "ranked") == 222


def test_both_opted_in_the_narrower_range_wins(lfg_cog, ctx):
    set_skill_match(222, True)
    set_skill_match_range(222, 300, 400)  # 222 would accept 300 at once
    set_skill_match(999, True)
    set_skill_match_range(999, 50, 200)  # the joiner never goes past 200
    lfg_queue[222] = entry(10 * 60)
    assert lfg_cog.check_if_someone_is_lfg(ctx, "ranked") is None


def test_players_without_the_setting_pair_as_before(lfg_cog, ctx):
    lfg_queue[222] = entry(0)  # 300 points away, nobody opted in
    assert lfg_cog.check_if_someone_is_lfg(ctx, "ranked") == 222


def test_waiting_player_with_setting_on_skips_a_far_joiner(lfg_cog, ctx):
    set_skill_match(222, True)
    lfg_queue[222] = entry(10)  # 300 apart, gap allowed 130
    assert lfg_cog.check_if_someone_is_lfg(ctx, "ranked") is None


def test_joiner_with_setting_on_is_held_to_it_too(lfg_cog, ctx):
    set_skill_match(999, True)
    lfg_queue[222] = entry(10)
    assert lfg_cog.check_if_someone_is_lfg(ctx, "ranked") is None


def test_close_player_is_picked_over_an_older_far_one(lfg_cog, ctx):
    set_skill_match(999, True)
    lfg_queue[222] = entry(60)   # older but 300 apart
    lfg_queue[333] = entry(5)    # 50 apart
    assert lfg_cog.check_if_someone_is_lfg(ctx, "ranked") == 333


def test_gap_widens_with_the_longer_wait(lfg_cog, ctx):
    set_skill_match(222, True)
    lfg_queue[222] = entry(4 * 60)  # waited 4 min: gap allowed 360 >= 300
    assert lfg_cog.check_if_someone_is_lfg(ctx, "ranked") == 222


def test_queued_since_keeps_the_original_join_time(lfg_cog, ctx):
    set_skill_match(222, True)
    first_join = datetime.datetime.now() - datetime.timedelta(minutes=5)
    lfg_queue[222] = entry(1, queued_since=first_join)
    assert lfg_cog.check_if_someone_is_lfg(ctx, "ranked") == 222


def test_casual_queue_uses_the_setting_too(lfg_cog, ctx):
    set_skill_match(222, True)
    lfg_queue[222] = entry(10, queue_type="testing")  # 300 apart
    assert lfg_cog.check_if_someone_is_lfg(ctx, "testing") is None
    lfg_queue[333] = entry(5, queue_type="testing")  # 50 apart, no setting
    assert lfg_cog.check_if_someone_is_lfg(ctx, "testing") == 333


def test_other_queues_ignore_the_setting(lfg_cog, ctx):
    set_skill_match(222, True)
    for queue_type in ("limited", "rumble", "points"):
        lfg_queue.clear()
        lfg_queue[222] = entry(0, queue_type=queue_type)
        assert lfg_cog.check_if_someone_is_lfg(ctx, queue_type) == 222


def test_unreadable_rating_never_blocks_a_game(lfg_cog, ctx):
    set_skill_match(222, True)
    lfg_queue[222] = entry(0)
    with patch("cogs.lfg.skill_match.queue_rating", return_value=None):
        assert lfg_cog.check_if_someone_is_lfg(ctx, "ranked") == 222


def test_queue_avatar_is_used_for_the_rating(lfg_cog, ctx):
    set_skill_match(222, True)
    lfg_queue[222] = entry(0, avatar="Sparkmage")
    seen = []

    def rating(uid, avatar=None):
        seen.append((uid, avatar))
        return 1500

    with patch("cogs.lfg.skill_match.queue_rating", side_effect=rating):
        assert lfg_cog.check_if_someone_is_lfg(ctx, "ranked", joiner_avatar="Flamecaller") == 222
    assert set(seen) == {(999, "Flamecaller"), (222, "Sparkmage")}


class TestEveryone:
    """Admin switch: Skill matching on for every player in a queue."""

    def test_far_players_are_held_apart_with_nobody_opted_in(self, lfg_cog, ctx):
        set_everyone_queue("ranked", True)
        lfg_queue[222] = entry(10)  # 300 apart, default gap 130
        assert lfg_cog.check_if_someone_is_lfg(ctx, "ranked") is None
        lfg_queue[333] = entry(5)  # 50 apart
        assert lfg_cog.check_if_someone_is_lfg(ctx, "ranked") == 333

    def test_players_own_ranges_still_count(self, lfg_cog, ctx):
        set_everyone_queue("ranked", True)
        set_skill_match_range(222, 300, 400)  # 222 accepts 300; joiner has the default
        lfg_queue[222] = entry(4 * 60)  # waited 4 min: default range is 360 now
        assert lfg_cog.check_if_someone_is_lfg(ctx, "ranked") == 222

    def test_only_the_switched_queue(self, lfg_cog, ctx):
        set_everyone_queue("ranked", True)
        lfg_queue[222] = entry(10, queue_type="testing")
        assert lfg_cog.check_if_someone_is_lfg(ctx, "testing") == 222
        set_everyone_queue("ranked", False)
        assert everyone_queues() == set()

    def test_players_who_turned_it_off_are_left_out(self, lfg_cog, ctx):
        set_everyone_queue("ranked", True)
        set_skill_match(999, False)  # the joiner turned it off themselves
        set_skill_match(222, False)
        lfg_queue[222] = entry(10)  # 300 apart, neither uses Skill matching
        assert lfg_cog.check_if_someone_is_lfg(ctx, "ranked") == 222

    def test_one_side_turned_off_the_other_still_held_to_range(self, lfg_cog, ctx):
        set_everyone_queue("ranked", True)
        set_skill_match(999, False)  # joiner out, but 222 never chose: still in
        lfg_queue[222] = entry(10)
        assert lfg_cog.check_if_someone_is_lfg(ctx, "ranked") is None

    def test_turning_it_back_on_clears_the_opt_out(self):
        from repositories.skill_match_repo import opted_out

        set_skill_match(999, False)
        assert opted_out(999)
        set_skill_match(999, True)
        assert not opted_out(999)

    def test_sweep_skips_players_who_turned_it_off(self, lfg_cog):
        set_everyone_queue("unranked", True)
        set_skill_match(111, False)
        set_skill_match(222, False)
        lfg_queue[111] = entry(5 * 60, queue_type="unranked")
        lfg_queue[222] = entry(30, queue_type="unranked")
        assert skill_players_ready(lfg_cog) == []

    def test_sweep_pairs_everyone_once_the_gap_widens(self, lfg_cog):
        set_everyone_queue("unranked", True)
        lfg_queue[111] = entry(5 * 60, queue_type="unranked")
        lfg_queue[222] = entry(30, queue_type="unranked")
        assert [(uid, q) for uid, q, _ in skill_players_ready(lfg_cog)] == [(111, "unranked")]


class TestSweep:
    def test_pairs_waiting_players_once_the_gap_has_widened(self, lfg_cog):
        set_skill_match(111, True)
        lfg_queue[111] = entry(5 * 60)  # 300 apart from 222, allowed 400 now
        lfg_queue[222] = entry(30)
        ready = skill_players_ready(lfg_cog)
        assert [(uid, q) for uid, q, _ in ready] == [(111, "ranked")]
        assert 111 not in lfg_queue and 222 in lfg_queue

    def test_leaves_players_alone_while_still_too_far_apart(self, lfg_cog):
        set_skill_match(111, True)
        lfg_queue[111] = entry(30)
        lfg_queue[222] = entry(20)
        assert skill_players_ready(lfg_cog) == []
        assert 111 in lfg_queue

    @pytest.mark.asyncio
    async def test_rejoin_keeps_first_join_time(self, lfg_cog):
        set_skill_match(111, True)
        lfg_queue[111] = entry(5 * 60)
        first = lfg_queue[111]["queues"]["ranked"]["timestamp"]
        lfg_queue[222] = entry(30)
        bot = MagicMock()
        bot.get_cog.return_value = lfg_cog
        guild = MagicMock()
        guild.get_member.return_value = Mock(id=111)
        bot.get_guild.return_value = guild
        with patch("cogs.lfg.queue._process_queue_join", AsyncMock()) as join:
            await release_skill_waits(bot)
        assert join.await_args.args[2] == "ranked"
        assert join.await_args.kwargs["queued_since"] == first

    def test_sweep_covers_casual(self, lfg_cog):
        set_skill_match(111, True)
        lfg_queue[111] = entry(5 * 60, queue_type="testing")
        lfg_queue[222] = entry(30, queue_type="testing")
        assert [(uid, q) for uid, q, _ in skill_players_ready(lfg_cog)] == [(111, "testing")]


@pytest.mark.asyncio
async def test_queue_rating_reads_the_lifetime_rating():
    from services.elo_service import record_match, start_new_event

    start_new_event("Season 9", elo_mode="avatar", rating_system="glicko2")
    await record_match(
        reporter_id=111, winner_id=111, winner_global="A", loser_id=222, loser_global="B",
        first_player="y", match_time=20, match_comment="", winner_deck_url=None,
        loser_deck_url=None, winner_went_first="y", loser_went_first="n",
        winner_avatar="Seer", loser_avatar="Witch",
    )
    assert real_queue_rating(111, "Seer") > 1500
    assert real_queue_rating(222, "Witch") < 1500
    # Lifetime rating: the same whichever Avatar the player queues with
    assert real_queue_rating(111, "Druid") == real_queue_rating(111, "Seer")
    assert real_queue_rating(333, "Druid") == 1500  # no games yet
