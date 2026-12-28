"""Shadow bans: the player queues as normal but is never paired.

A shadow banned player can join every queue and looks like they are
searching, but no pairing path ever matches them: every queue (ranked,
casual, rumble, Limited, Omens/points, precon, voice and no-voice), the
voice-hold and skill-match sweeps, direct challenges and ladder challenges.
Uses the real blocked_users and shadow_bans tables, not a mocked check.
"""

import datetime
import sqlite3
import sys
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

sys.modules.setdefault("config", MagicMock(GUILD_ID=1, BOT_ADMIN_ROLE_ID=1001, JUDGE_ROLE_ID=1002))

import cogs.lfg.ladder as ladder_module
from cogs.lfg.challenge import BLOCKED_CHALLENGE_MESSAGE, ChallengeButtons
from cogs.lfg.cog import LFGCog
from cogs.lfg.ladder import LadderChallengeJoinButton, _resolve_ladder_challenge
from cogs.lfg.state import active_ladder_challenges, lfg_queue
from repositories.blocked_users_repo import create_blocked_users_table, has_block_between, is_blocked_pair
from repositories.shadow_bans_repo import create_shadow_bans_table, is_shadow_banned

JOINER = 999
SHADOW = 111
OTHER = 222

ALL_QUEUES = ["ranked", "unranked", "testing", "rumble", "limited", "points", "precon"]


def _clear():
    with sqlite3.connect("match_records.db") as conn:
        conn.execute("DELETE FROM blocked_users")
        conn.execute("DELETE FROM shadow_bans")


@pytest.fixture(autouse=True)
def clean_state():
    lfg_queue.clear()
    active_ladder_challenges.clear()
    create_blocked_users_table()
    create_shadow_bans_table()
    _clear()
    yield
    lfg_queue.clear()
    active_ladder_challenges.clear()
    _clear()


def shadow_ban(user_id):
    with sqlite3.connect("match_records.db") as conn:
        conn.execute(
            "INSERT INTO shadow_bans (user_id, user_name, banned_by_id, reason) VALUES (?, 'x', '1', 'test')",
            (str(user_id),),
        )


def make_member(user_id, name="Player"):
    member = MagicMock()
    member.id = user_id
    member.global_name = name
    member.display_name = name
    member.mention = f"<@{user_id}>"
    member.bot = False
    member.send = AsyncMock()
    return member


def queued(queue_type, minutes_ago, **extra):
    entry = {
        "timestamp": datetime.datetime.now() - datetime.timedelta(minutes=minutes_ago),
        "timeframe": 30,
        "deck_url": None,
        "voice": "no_voice",
    }
    entry.update(extra)
    return {"queues": {queue_type: entry}}


@pytest.fixture
def lfg_cog():
    cog = object.__new__(LFGCog)
    cog.bot = Mock()
    cog.lfg_channel_id = 1
    cog.check_last_match_opponent = MagicMock(return_value=False)
    return cog


def ctx_for(user_id):
    ctx = Mock()
    ctx.author.id = user_id
    return ctx


def match(lfg_cog, user_id, queue_type, voice="no_voice", **kw):
    with patch("services.precon_service.played_last_game_together", return_value=False):
        return lfg_cog.check_if_someone_is_lfg(ctx_for(user_id), queue_type, voice=voice, **kw)


# ── The check itself ────────────────────────────────────────────────


def test_is_blocked_pair_covers_shadow_ban_either_side():
    shadow_ban(SHADOW)
    assert is_shadow_banned(SHADOW)
    assert not is_shadow_banned(OTHER)
    assert is_blocked_pair(SHADOW, OTHER)
    assert is_blocked_pair(OTHER, SHADOW)
    assert not is_blocked_pair(JOINER, OTHER)
    # It is not a player block
    assert not has_block_between(SHADOW, OTHER)


def test_missing_table_means_nobody_is_shadow_banned():
    with sqlite3.connect("match_records.db") as conn:
        conn.execute("DROP TABLE shadow_bans")
    try:
        assert not is_shadow_banned(SHADOW)
        assert not is_blocked_pair(SHADOW, OTHER)
    finally:
        create_shadow_bans_table()


# ── Every queue ─────────────────────────────────────────────────────


@pytest.mark.parametrize("queue_type", ALL_QUEUES)
def test_shadow_banned_player_waiting_is_skipped(lfg_cog, queue_type):
    shadow_ban(SHADOW)
    # The shadow banned player has waited longest, so FIFO would pick them first
    lfg_queue[SHADOW] = queued(queue_type, 10)
    lfg_queue[OTHER] = queued(queue_type, 2)

    assert match(lfg_cog, JOINER, queue_type) == OTHER


@pytest.mark.parametrize("queue_type", ALL_QUEUES)
def test_only_shadow_banned_player_waiting_means_no_match(lfg_cog, queue_type):
    shadow_ban(SHADOW)
    lfg_queue[SHADOW] = queued(queue_type, 5)

    assert match(lfg_cog, JOINER, queue_type) is None


@pytest.mark.parametrize("queue_type", ALL_QUEUES)
def test_shadow_banned_joiner_never_matches(lfg_cog, queue_type):
    shadow_ban(SHADOW)
    lfg_queue[OTHER] = queued(queue_type, 5)

    assert match(lfg_cog, SHADOW, queue_type) is None


def test_two_shadow_banned_players_never_pair_each_other(lfg_cog):
    shadow_ban(SHADOW)
    shadow_ban(JOINER)
    lfg_queue[SHADOW] = queued("testing", 5)

    assert match(lfg_cog, JOINER, "testing") is None


@pytest.mark.parametrize("voice", ["voice", "no_voice"])
def test_shadow_ban_applies_with_either_voice_choice(lfg_cog, voice):
    shadow_ban(SHADOW)
    lfg_queue[SHADOW] = queued("testing", 10, voice=voice)
    lfg_queue[OTHER] = queued("testing", 2, voice=voice)

    assert match(lfg_cog, JOINER, "testing", voice=voice) == OTHER
    lfg_queue.pop(OTHER)
    lfg_queue[JOINER] = queued("testing", 2, voice=voice)
    assert match(lfg_cog, SHADOW, "testing", voice=voice) is None


def test_voice_hold_sweep_never_pairs_shadow_banned(lfg_cog):
    from cogs.lfg.voice_hold import _HoldContext

    shadow_ban(SHADOW)
    lfg_queue[OTHER] = queued("testing", 10, voice="no_voice")

    assert lfg_cog.check_if_someone_is_lfg(
        _HoldContext(SHADOW), "testing", voice="voice", voice_flexible=True, voice_hold=False
    ) is None


def test_lifting_the_shadow_ban_pairs_again(lfg_cog):
    shadow_ban(SHADOW)
    lfg_queue[SHADOW] = queued("testing", 10)
    assert match(lfg_cog, JOINER, "testing") is None
    with sqlite3.connect("match_records.db") as conn:
        conn.execute("DELETE FROM shadow_bans")
    assert match(lfg_cog, JOINER, "testing") == SHADOW


# ── Direct challenges ───────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("challenger,opponent", [(SHADOW, OTHER), (OTHER, SHADOW)])
async def test_challenge_command_refused_like_a_block(challenger, opponent):
    shadow_ban(SHADOW)
    cog = object.__new__(LFGCog)
    cog.bot = Mock()
    ctx = MagicMock()
    ctx.author = make_member(challenger)
    ctx.send = AsyncMock()
    target = make_member(opponent)

    await cog.challenge.callback(cog, ctx, target)

    text = ctx.send.await_args.args[0]
    assert "can't challenge that player" in text
    assert "shadow" not in text.lower() and "ban" not in text.lower()
    target.send.assert_not_awaited()


@pytest.mark.asyncio
async def test_shadow_banned_player_cannot_accept_a_challenge():
    shadow_ban(SHADOW)
    view = ChallengeButtons(challenger_id=OTHER, challenger_global="Challenger")
    interaction = MagicMock()
    interaction.user = make_member(SHADOW)
    interaction.response.send_message = AsyncMock()
    interaction.response.send_modal = AsyncMock()

    await view.accept_button.callback(interaction)

    interaction.response.send_modal.assert_not_awaited()
    interaction.response.send_message.assert_awaited_once_with(BLOCKED_CHALLENGE_MESSAGE, ephemeral=True)


# ── Ladder challenges ───────────────────────────────────────────────


@pytest.mark.asyncio
async def test_shadow_banned_player_joins_ladder_challenge_as_normal():
    shadow_ban(SHADOW)
    active_ladder_challenges[OTHER] = {"joiners": [], "challenger_global": "Challenger", "message": None}
    view = LadderChallengeJoinButton(bot=Mock(), challenger_id=OTHER)
    interaction = MagicMock()
    interaction.user = make_member(SHADOW)
    interaction.response.send_message = AsyncMock()

    await view.join_button.callback(interaction)

    assert [j["user_id"] for j in active_ladder_challenges[OTHER]["joiners"]] == [SHADOW]
    assert "entered the ladder challenge" in interaction.response.send_message.await_args.args[0]


def _ladder(challenger, joiner_ids):
    active_ladder_challenges[challenger] = {
        "joiners": [{"user_id": j, "global_name": str(j)} for j in joiner_ids],
        "challenger_global": "Challenger",
        "challenge_id": None,
        "channel": None,
        "message": None,
    }


@pytest.mark.asyncio
async def test_ladder_resolve_never_picks_shadow_banned_joiner():
    shadow_ban(SHADOW)
    _ladder(JOINER, [SHADOW, OTHER])
    picked = []

    def fake_choice(joiners):
        picked.extend(j["user_id"] for j in joiners)
        raise RuntimeError("stop after the pick")

    with patch.object(ladder_module.random, "choice", side_effect=fake_choice):
        with pytest.raises(RuntimeError):
            await _resolve_ladder_challenge(Mock(), JOINER)

    assert picked == [OTHER]


@pytest.mark.asyncio
async def test_shadow_banned_challenger_ladder_ends_with_no_opponent():
    shadow_ban(SHADOW)
    _ladder(SHADOW, [OTHER, JOINER])

    with patch.object(ladder_module.random, "choice", side_effect=AssertionError("must not pick")), \
         patch.object(ladder_module, "delete_ladder_challenge", create=True):
        await _resolve_ladder_challenge(Mock(), SHADOW)
