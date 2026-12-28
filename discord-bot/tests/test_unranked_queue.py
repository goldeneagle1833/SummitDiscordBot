"""Competitive Unranked queue: Ranked rules and pairing, no rating change.

Games are saved with match_type "unranked", keep both avatars in an
Avatar-mode season (the Meta Report and Avatar pages count them), and never
move a season, avatar or lifetime rating.
"""

import datetime
import sqlite3
from unittest.mock import MagicMock, Mock, patch

import pytest

from cogs.lfg.cog import LFGCog
from cogs.lfg.helpers import match_type_presentation
from cogs.lfg.queue import SEASON_RULES_QUEUES, JoinQueueButtons
from cogs.lfg.queue_definitions import queue_definition, queue_is_enabled
from cogs.lfg.replay_forum import QUEUE_TAGS
from cogs.lfg.skill_match import SKILL_QUEUES
from cogs.lfg.state import lfg_queue
from repositories.elo_repo import NON_ELO_MATCH_TYPES, save_pairing
from repositories.turn_order_repo import going_first_counts
from services import glicko2_season
from services.avatar_mode import AVATAR_QUEUE_TYPES
from services.elo_service import record_match, start_new_event
from utils.match_tables import live_matches

WINNER, LOSER = 111, 222


async def _record(**kwargs):
    defaults = dict(
        reporter_id=WINNER, winner_id=WINNER, winner_global="Winner",
        loser_id=LOSER, loser_global="Loser", first_player="y", match_time=20,
        match_comment="", winner_deck_url=None, loser_deck_url=None,
        winner_went_first="y", loser_went_first="n",
    )
    defaults.update(kwargs)
    return await record_match(**defaults)


def _row(match_id):
    conn = sqlite3.connect("match_records.db")
    conn.row_factory = sqlite3.Row
    try:
        return dict(conn.execute(f"SELECT * FROM {live_matches()} WHERE match_id = ?", (match_id,)).fetchone())
    finally:
        conn.close()


# ── Queue definition and switch ──


def test_queue_is_defined_behind_its_own_pilot():
    definition = queue_definition("unranked")
    assert definition["label"] == "Competitive Unranked"
    assert definition["pilot"] == "UnrankedQueue"
    assert definition["deck_mode"] == "required"


def test_queue_is_off_until_the_pilot_is_turned_on():
    with patch("cogs.lfg.queue_definitions.is_pilot_active", return_value=False):
        assert not queue_is_enabled("unranked")
    with patch("cogs.lfg.queue_definitions.is_pilot_active", side_effect=lambda name: name == "UnrankedQueue"):
        assert queue_is_enabled("unranked")


@pytest.mark.asyncio
async def test_join_button_only_shows_when_the_queue_is_on():
    def view(on):
        with patch("cogs.lfg.queue.queue_is_enabled", side_effect=lambda q: on or q != "unranked"):
            return JoinQueueButtons(MagicMock())

    ids = lambda v: {item.custom_id for item in v.children}
    assert "join_lfg_unranked" in ids(view(True))
    assert "join_lfg_unranked" not in ids(view(False))
    assert "join_lfg_ranked" in ids(view(False))


# ── Same rules as Ranked ──


def test_ranked_rules_apply():
    assert "unranked" in SEASON_RULES_QUEUES  # season card rules note on the join form
    assert "unranked" in AVATAR_QUEUE_TYPES  # deck with an avatar required in Avatar mode
    assert "unranked" in SKILL_QUEUES  # skill matching for players who turned it on
    assert LFGCog.resolve_match_type("unranked", "unranked") == "unranked"


def test_rematch_rule_applies_like_ranked():
    cog = object.__new__(LFGCog)
    cog.bot = Mock()
    cog.check_last_match_opponent = MagicMock(return_value=True)
    ctx = Mock()
    ctx.author.id = 999
    lfg_queue.clear()
    try:
        lfg_queue[111] = {"queues": {"unranked": {
            "timestamp": datetime.datetime.now() - datetime.timedelta(minutes=1), "timeframe": 30,
            "deck_url": None,
        }}}
        assert cog.check_if_someone_is_lfg(ctx, "unranked") is None
        cog.check_last_match_opponent.return_value = False
        assert cog.check_if_someone_is_lfg(ctx, "unranked") == 111
    finally:
        lfg_queue.clear()


def test_labels():
    assert match_type_presentation("unranked") == ("🎯", "Competitive Unranked")
    assert QUEUE_TAGS["unranked"] == "Unranked"


# ── No rating change, but the data is kept ──


def test_never_rated():
    assert "unranked" in NON_ELO_MATCH_TYPES
    assert "unranked" in glicko2_season._NON_RATED_TYPES


@pytest.mark.asyncio
async def test_game_moves_no_rating_and_keeps_avatars_in_avatar_mode():
    event = start_new_event("Season 9", elo_mode="avatar", rating_system="glicko2")
    pairing_id = save_pairing(1, WINNER, LOSER, "w-deck", "l-deck", "unranked",
                              player1_avatar="Imposter", player2_avatar="Persecutor")

    match_id, w_change, l_change, w_life, l_life, _ = await _record(
        match_type="unranked", pairing_id=pairing_id,
    )

    assert (w_change, l_change, w_life, l_life) == (0, 0, 0, 0)
    row = _row(match_id)
    assert row["match_type"] == "unranked"
    assert (row["winner_avatar"], row["loser_avatar"]) == ("Imposter", "Persecutor")
    assert row["winner_avatar_elo_change"] is None and row["winner_avatar_elo_after"] is None
    assert row["event_id"] == event["event_id"]

    conn = sqlite3.connect("elo.db")
    try:
        # No season player or avatar entry was created or moved
        assert glicko2_season.load_player(conn, WINNER).rating == glicko2_season.START_RATING
        assert glicko2_season.load_avatar(conn, event["event_id"], WINNER, "Imposter").rating == glicko2_season.START_RATING
        assert conn.execute(
            "SELECT COUNT(*) FROM overall_standings WHERE user_id IN (?, ?) AND online_elo != 1500",
            (WINNER, LOSER),
        ).fetchone()[0] == 0
    finally:
        conn.close()

    # A season rebuild never replays it
    match_conn = sqlite3.connect("match_records.db")
    try:
        assert glicko2_season.season_matches(match_conn, event) == []
    finally:
        match_conn.close()


@pytest.mark.asyncio
async def test_player_mode_season_drops_avatars_like_any_unrated_game():
    start_new_event("Classic")
    match_id, *_ = await _record(match_type="unranked", winner_avatar="Imposter", loser_avatar="Witch")
    row = _row(match_id)
    assert row["match_type"] == "unranked"
    assert row["winner_avatar"] is None and row["winner_elo_change"] == 0


@pytest.mark.asyncio
async def test_turn_order_is_balanced_separately_from_ranked():
    start_new_event("Classic")
    await _record(match_type="unranked")
    assert going_first_counts([WINNER], "unranked")[WINNER][1] == 1
    assert going_first_counts([WINNER], "ranked").get(WINNER, (0, 0))[1] == 0
