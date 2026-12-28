"""Limited never pairs two players again while both are still on the same runs.

Once either player finishes that run and starts a new one (new deck), they
can be paired again (Bruce, 2026-12-17).
"""

import datetime
import os
import sqlite3
import sys
from unittest.mock import MagicMock, Mock

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.modules.setdefault("config", MagicMock(GUILD_ID=1))

from cogs.lfg.cog import LFGCog
from cogs.lfg.state import lfg_queue
from cogs.lfg.voice import VOICE
from repositories.limited_repo import (
    complete_arena_run,
    create_arena_run,
    create_limited_tables,
    insert_limited_match_record,
    mark_limited_pairing_reported,
    runs_already_paired,
    save_limited_pairing,
)

ME, THEM = 999, 111


@pytest.fixture(autouse=True)
def clean():
    create_limited_tables()
    conn = sqlite3.connect("match_records.db")
    for table in ("limited_arena_runs", "limited_match_records", "limited_active_pairings"):
        conn.execute(f"DELETE FROM {table}")
    conn.commit()
    conn.close()
    lfg_queue.clear()
    yield
    lfg_queue.clear()


@pytest.fixture
def lfg_cog():
    cog = object.__new__(LFGCog)
    cog.bot = Mock()
    cog.lfg_channel_id = 1
    cog.check_last_match_opponent = MagicMock(return_value=False)
    return cog


@pytest.fixture
def ctx():
    ctx = Mock()
    ctx.author = Mock()
    ctx.author.id = ME
    return ctx


def run(user_id, deck="https://draftsorcery.com/?deck=a"):
    return create_arena_run(user_id, f"P{user_id}", deck, "{}", 1500)


def queue(user_id, run_id, voice=VOICE):
    lfg_queue[user_id] = {"queues": {"limited": {
        "timestamp": datetime.datetime.now() - datetime.timedelta(minutes=5),
        "timeframe": 30,
        "deck_url": None,
        "run_id": run_id,
        "voice": voice,
    }}}


def record_game(winner_id, loser_id, winner_run, loser_run):
    insert_limited_match_record(
        winner_id, winner_id, "W", loser_id, "L", True, "", 0, "", "", "",
        "{}", "{}", 16, -16, "", "", winner_run, loser_run,
    )


def test_fresh_runs_pair(lfg_cog, ctx):
    my_run, their_run = run(ME), run(THEM)
    queue(THEM, their_run)
    assert lfg_cog.check_if_someone_is_lfg(ctx, "limited", joiner_run_id=my_run) == THEM


def test_same_runs_after_a_game_do_not_pair(lfg_cog, ctx):
    my_run, their_run = run(ME), run(THEM)
    record_game(THEM, ME, their_run, my_run)
    queue(THEM, their_run)
    assert lfg_cog.check_if_someone_is_lfg(ctx, "limited", joiner_run_id=my_run) is None


def test_joiner_run_is_read_when_not_given(lfg_cog, ctx):
    my_run, their_run = run(ME), run(THEM)
    record_game(ME, THEM, my_run, their_run)
    queue(THEM, their_run)
    assert lfg_cog.check_if_someone_is_lfg(ctx, "limited") is None


def test_a_pairing_still_being_played_blocks(lfg_cog, ctx):
    my_run, their_run = run(ME), run(THEM)
    save_limited_pairing(1, ME, THEM, player1_run_id=my_run, player2_run_id=their_run)
    queue(THEM, their_run)
    assert lfg_cog.check_if_someone_is_lfg(ctx, "limited", joiner_run_id=my_run) is None


def test_reported_pairing_blocks(lfg_cog, ctx):
    my_run, their_run = run(ME), run(THEM)
    save_limited_pairing(1, THEM, ME, player1_run_id=their_run, player2_run_id=my_run)
    mark_limited_pairing_reported(1, THEM, ME)
    queue(THEM, their_run)
    assert lfg_cog.check_if_someone_is_lfg(ctx, "limited", joiner_run_id=my_run) is None


def test_expired_unplayed_pairing_does_not_block():
    my_run, their_run = run(ME), run(THEM)
    save_limited_pairing(1, ME, THEM, player1_run_id=my_run, player2_run_id=their_run)
    conn = sqlite3.connect("match_records.db")
    conn.execute("UPDATE limited_active_pairings SET status = 'expired'")
    conn.commit()
    conn.close()
    assert not runs_already_paired(my_run, their_run)


def test_new_run_for_either_player_allows_a_rematch(lfg_cog, ctx):
    my_run, their_run = run(ME), run(THEM)
    record_game(THEM, ME, their_run, my_run)
    # They finished their run and drafted a new deck
    complete_arena_run(their_run, "completed")
    their_new_run = run(THEM, "https://draftsorcery.com/?deck=b")
    queue(THEM, their_new_run)
    assert lfg_cog.check_if_someone_is_lfg(ctx, "limited", joiner_run_id=my_run) == THEM


def test_other_waiting_player_is_picked_instead(lfg_cog, ctx):
    my_run, their_run, other_run = run(ME), run(THEM), run(222)
    record_game(THEM, ME, their_run, my_run)
    queue(THEM, their_run)
    queue(222, other_run)
    assert lfg_cog.check_if_someone_is_lfg(ctx, "limited", joiner_run_id=my_run) == 222


def test_missing_run_ids_never_block():
    assert not runs_already_paired(None, 5)
    assert not runs_already_paired(5, 0)


def test_other_queues_ignore_limited_runs(lfg_cog, ctx):
    my_run, their_run = run(ME), run(THEM)
    record_game(THEM, ME, their_run, my_run)
    lfg_queue[THEM] = {"queues": {"testing": {
        "timestamp": datetime.datetime.now(), "timeframe": 30, "deck_url": None, "voice": VOICE,
    }}}
    assert lfg_cog.check_if_someone_is_lfg(ctx, "testing", joiner_run_id=my_run) == THEM
