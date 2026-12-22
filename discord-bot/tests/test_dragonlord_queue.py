"""Dragonlord Only queue: both players must bring a Dragonlord deck, no rating change.

Games are saved with match_type "dragonlord", always keep both avatars (so
Match History shows them), never move a season, avatar or lifetime rating,
and pair like Casual (no rematch block, no skill ranges, no new-player gate).
"""

import datetime
import sqlite3
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

from cogs.lfg.cog import LFGCog
from cogs.lfg.helpers import match_type_presentation, queue_display_name
from cogs.lfg.queue import SEASON_RULES_QUEUES, DeckURLModal, JoinQueueButtons
from cogs.lfg.queue_definitions import queue_definition, queue_is_enabled
from cogs.lfg.skill_match import SKILL_QUEUES
from cogs.lfg.state import lfg_queue
from repositories.elo_repo import NON_ELO_MATCH_TYPES, save_pairing
from services import glicko2_season
from services.avatar_mode import (
    check_join_deck,
    keeps_pairing_avatars,
    needs_avatar,
    required_avatar,
)
from services.elo_service import record_match, start_new_event
from utils.match_tables import live_matches

WINNER, LOSER = 111, 222
DECK = "https://curiosa.io/decks/abc123"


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
    definition = queue_definition("dragonlord")
    assert definition["label"] == "Dragonlord Only"
    assert definition["pilot"] == "DragonlordQueue"
    assert definition["deck_mode"] == "required"


def test_queue_is_off_until_the_pilot_is_turned_on():
    with patch("cogs.lfg.queue_definitions.is_pilot_active", return_value=False):
        assert not queue_is_enabled("dragonlord")
    with patch("cogs.lfg.queue_definitions.is_pilot_active", side_effect=lambda name: name == "DragonlordQueue"):
        assert queue_is_enabled("dragonlord")
        assert not queue_is_enabled("unranked")


@pytest.mark.asyncio
async def test_join_button_only_shows_when_the_queue_is_on():
    def view(on):
        with patch("cogs.lfg.queue.queue_is_enabled", side_effect=lambda q: on or q != "dragonlord"):
            return JoinQueueButtons(MagicMock())

    ids = lambda v: {item.custom_id for item in v.children}
    assert "join_lfg_dragonlord" in ids(view(True))
    assert "join_lfg_dragonlord" not in ids(view(False))
    assert "join_lfg_ranked" in ids(view(False))


def test_labels():
    assert match_type_presentation("dragonlord") == ("🐉", "Dragonlord Only")
    assert queue_display_name("dragonlord") == "Dragonlord Only"
    assert queue_display_name("ranked") == "Ranked"
    assert queue_display_name("unranked") == "Competitive Unranked"


# ── Dragonlord decks only ──


def test_avatar_always_required_in_any_season_mode():
    assert required_avatar("dragonlord") == "Dragonlord"
    assert required_avatar("ranked") is None
    with patch("services.avatar_mode.is_avatar_mode", return_value=False):
        assert needs_avatar("dragonlord")
        assert keeps_pairing_avatars("dragonlord")
        assert not needs_avatar("ranked")
        assert not keeps_pairing_avatars("testing")


def _deck(avatar, *collection):
    return {
        "avatar": [{"name": avatar}],
        "sideboard": [{"name": n, "rarity": "Unique", "type": "Minion"} for n in collection],
    }


DRAGONS = {"ignis rex", "talamh dreig"}


@pytest.mark.asyncio
async def test_join_check_accepts_only_dragonlord_decks():
    with patch("services.avatar_mode.read_deck_json", AsyncMock(return_value=_deck("Dragonlord", "Ignis Rex"))), \
         patch("utils.dragonlord.unique_dragon_names", return_value=DRAGONS):
        assert await check_join_deck(DECK, "dragonlord") == ("Dragonlord", None)
    with patch("services.avatar_mode.read_deck_json", AsyncMock(return_value=_deck("Sparkmage"))):
        avatar, error = await check_join_deck(DECK, "dragonlord")
        assert avatar is None
        assert "Dragonlord only" in error and "Sparkmage" in error
    with patch("services.avatar_mode.read_deck_avatar", AsyncMock(return_value="Sparkmage")):
        # Other queues still take any Avatar
        assert await check_join_deck(DECK, "ranked") == ("Sparkmage", None)


@pytest.mark.asyncio
async def test_join_check_needs_exactly_one_champion_dragon():
    with patch("utils.dragonlord.unique_dragon_names", return_value=DRAGONS):
        with patch("services.avatar_mode.read_deck_json", AsyncMock(return_value=_deck("Dragonlord", "Boudicca"))):
            avatar, error = await check_join_deck(DECK, "dragonlord")
            assert avatar is None and "champion" in error
        with patch("services.avatar_mode.read_deck_json",
                   AsyncMock(return_value=_deck("Dragonlord", "Ignis Rex", "Talamh Dreig"))):
            avatar, error = await check_join_deck(DECK, "dragonlord")
            assert avatar is None and "Ignis Rex, Talamh Dreig" in error


def test_champion_without_catalog_sub_types_uses_unique_minions():
    from utils.dragonlord import deck_champion

    assert deck_champion(_deck("Dragonlord", "Ignis Rex"), None) == "Ignis Rex"
    assert deck_champion(_deck("Dragonlord", "Ignis Rex", "Boudicca"), DRAGONS) == "Ignis Rex"
    assert deck_champion(_deck("Dragonlord"), DRAGONS) is None


@pytest.mark.asyncio
async def test_join_check_needs_a_deck_link():
    avatar, error = await check_join_deck(None, "dragonlord")
    assert avatar is None and "Dragonlord" in error


def test_join_form_only_offers_dragonlord_recent_decks():
    recent = [
        {"url": "https://curiosa.io/decks/a", "avatar": "Dragonlord", "deck_name": "Dragons"},
        {"url": "https://curiosa.io/decks/b", "avatar": "Sparkmage", "deck_name": "Sparks"},
        {"url": "https://curiosa.io/decks/c", "avatar": None, "deck_name": "Unknown"},
    ]
    modal = DeckURLModal(MagicMock(), queue_type="dragonlord", recent_decks=recent)
    assert [d["avatar"] for d in modal.recent_decks] == ["Dragonlord"]
    assert modal.deck_url.label.startswith("Dragonlord deck URL")
    assert not modal.deck_url.required  # the recent pick counts as the deck

    modal = DeckURLModal(MagicMock(), queue_type="dragonlord", recent_decks=[])
    assert modal.deck_url.required
    assert "dragonlord" in SEASON_RULES_QUEUES


# ── Pairs like Casual ──


def test_only_pairs_with_the_same_queue():
    assert LFGCog.are_queue_types_compatible("dragonlord", "dragonlord")
    assert not LFGCog.are_queue_types_compatible("dragonlord", "ranked")
    assert LFGCog.resolve_match_type("dragonlord", "dragonlord") == "dragonlord"
    assert "dragonlord" not in SKILL_QUEUES


def test_rematches_are_allowed():
    cog = object.__new__(LFGCog)
    cog.bot = Mock()
    cog.check_last_match_opponent = MagicMock(return_value=True)
    ctx = Mock()
    ctx.author.id = 999
    lfg_queue.clear()
    try:
        lfg_queue[111] = {"queues": {"dragonlord": {
            "timestamp": datetime.datetime.now() - datetime.timedelta(minutes=1), "timeframe": 30,
            "deck_url": DECK,
        }}}
        assert cog.check_if_someone_is_lfg(ctx, "dragonlord") == 111
        # A ranked player is never matched into it
        assert cog.check_if_someone_is_lfg(ctx, "ranked") is None
    finally:
        lfg_queue.clear()


# ── No rating change ──


def test_never_rated():
    assert "dragonlord" in NON_ELO_MATCH_TYPES
    assert "dragonlord" in glicko2_season._NON_RATED_TYPES


@pytest.mark.asyncio
async def test_game_moves_no_rating_and_keeps_avatars_in_player_mode():
    start_new_event("Classic")
    pairing_id = save_pairing(1, WINNER, LOSER, "w-deck", "l-deck", "dragonlord",
                              player1_avatar="Dragonlord", player2_avatar="Dragonlord")
    match_id, w_change, l_change, w_life, l_life, _ = await _record(
        match_type="dragonlord", pairing_id=pairing_id,
    )
    assert (w_change, l_change, w_life, l_life) == (0, 0, 0, 0)
    row = _row(match_id)
    assert row["match_type"] == "dragonlord"
    assert (row["winner_avatar"], row["loser_avatar"]) == ("Dragonlord", "Dragonlord")


@pytest.mark.asyncio
async def test_avatar_mode_season_is_not_touched():
    event = start_new_event("Season 9", elo_mode="avatar", rating_system="glicko2")
    pairing_id = save_pairing(1, WINNER, LOSER, "w-deck", "l-deck", "dragonlord",
                              player1_avatar="Dragonlord", player2_avatar="Dragonlord")
    match_id, *_ = await _record(match_type="dragonlord", pairing_id=pairing_id)
    row = _row(match_id)
    assert row["winner_avatar_elo_change"] is None and row["winner_avatar_elo_after"] is None

    conn = sqlite3.connect("elo.db")
    try:
        assert glicko2_season.load_player(conn, WINNER).rating == glicko2_season.START_RATING
        assert glicko2_season.load_avatar(conn, event["event_id"], WINNER, "Dragonlord").rating == glicko2_season.START_RATING
    finally:
        conn.close()
    match_conn = sqlite3.connect("match_records.db")
    try:
        assert glicko2_season.season_matches(match_conn, event) == []
    finally:
        match_conn.close()


def test_champion_in_the_maybe_board_counts():
    # Bruce 2026-12-22: the dragon can sit in the maybe board instead
    from utils.dragonlord import champion_error, deck_champion

    deck = {"avatar": [{"name": "Dragonlord"}], "sideboard": [],
            "maybeboard": [{"name": "Ignis Rex", "rarity": "Unique", "type": "Minion"}]}
    assert deck_champion(deck, DRAGONS) == "Ignis Rex"
    assert champion_error(deck, DRAGONS) is None
    deck["sideboard"] = [{"name": "Talamh Dreig", "rarity": "Unique", "type": "Minion"}]
    assert champion_error(deck, DRAGONS).startswith("Your deck's collection has more than one Unique Dragon")
