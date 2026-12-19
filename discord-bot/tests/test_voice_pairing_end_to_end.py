"""End to end: when both players would play voice, the saved match is a voice game.

Drives the real queue join (_process_queue_join) and the real partner search
(LFGCog.check_if_someone_is_lfg) with one player already waiting, and checks
the voice flag the pairing is saved with. The other voice tests check the
pieces on their own; this one checks they are wired together.
"""

import datetime
import sys
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

sys.modules.setdefault("config", MagicMock(GUILD_ID=1))

from cogs.lfg import queue as queue_mod
from cogs.lfg.cog import LFGCog
from cogs.lfg.state import lfg_queue, matching_web_users, pending_web_matches
from cogs.lfg.voice import NO_VOICE, VOICE

WAITING_ID = 111
JOINER_ID = 222


@pytest.fixture(autouse=True)
def clear_queue():
    lfg_queue.clear()
    pending_web_matches.clear()
    matching_web_users.clear()
    yield
    lfg_queue.clear()
    pending_web_matches.clear()
    matching_web_users.clear()


def _cog():
    cog = object.__new__(LFGCog)
    cog.bot = Mock()
    cog.lfg_channel_id = 1
    cog.check_last_match_opponent = MagicMock(return_value=False)
    cog.clean_expired_lfg = MagicMock()
    cog.update_lfg_status = AsyncMock()
    return cog


def _wait(queue_type, voice, flexible):
    entry = {
        "timestamp": datetime.datetime.now() - datetime.timedelta(seconds=5),
        "timeframe": 30,
        "deck_url": "https://deck.test/waiting",
        "origin": "discord",
        "voice": voice,
    }
    if flexible:
        entry["voice_flexible"] = True
    lfg_queue[WAITING_ID] = {"queues": {queue_type: entry}}


async def _join(queue_type, voice, flexible):
    """Join as JOINER_ID and return the voice flag the pairing was saved with (None if no pair)."""
    cog = _cog()
    bot = MagicMock()
    bot.get_cog.return_value = cog
    interaction = MagicMock()
    interaction.user.id = JOINER_ID
    interaction.guild.id = 1
    interaction.followup.send = AsyncMock()
    interaction.user.send = AsyncMock()
    save_pairing = MagicMock(return_value=42)

    def drop_background(coro, *_args, **_kwargs):
        coro.close()

    with patch.object(queue_mod, "get_pairing_ban", return_value=None), \
            patch.object(queue_mod, "ranked_block_message", return_value=None), \
            patch.object(queue_mod, "needs_avatar", return_value=False), \
            patch.object(queue_mod, "is_avatar_mode", return_value=False), \
            patch.object(queue_mod, "save_pairing", save_pairing), \
            patch.object(queue_mod, "run_in_background", side_effect=drop_background), \
            patch("cogs.lfg.cog.is_blocked_pair", return_value=False), \
            patch("cogs.lfg.cog.is_pairing_banned", return_value=False), \
            patch("cogs.lfg.skill_match.build_gate", return_value=None):
        await queue_mod._process_queue_join(
            bot, interaction, queue_type, 30, "https://deck.test/joiner",
            voice=voice, voice_flexible=flexible,
        )
    if not save_pairing.called:
        return None
    return save_pairing.call_args.kwargs["voice"]


# (first choice, also OK with the other) for: ticked Voice only / ticked both / ticked No voice only
VOICE_ONLY = (VOICE, False)
BOTH = (VOICE, True)
NO_VOICE_ONLY = (NO_VOICE, False)
NO_VOICE_FIRST_VOICE_OK = (NO_VOICE, True)  # only Play Sorcery Online can send this


@pytest.mark.asyncio
@pytest.mark.parametrize("queue_type", ["ranked", "testing", "points", "rumble"])
@pytest.mark.parametrize("waiting", [VOICE_ONLY, BOTH, NO_VOICE_FIRST_VOICE_OK])
@pytest.mark.parametrize("joiner", [VOICE_ONLY, BOTH, NO_VOICE_FIRST_VOICE_OK])
async def test_both_willing_to_play_voice_is_a_voice_game(queue_type, waiting, joiner):
    _wait(queue_type, *waiting)
    assert await _join(queue_type, *joiner) is True


@pytest.mark.asyncio
@pytest.mark.parametrize("waiting, joiner", [
    (NO_VOICE_ONLY, BOTH),
    (BOTH, NO_VOICE_ONLY),
    (NO_VOICE_ONLY, NO_VOICE_ONLY),
])
async def test_someone_who_only_plays_without_voice_makes_a_no_voice_game(waiting, joiner):
    _wait("ranked", *waiting)
    assert await _join("ranked", *joiner) is False


@pytest.mark.asyncio
@pytest.mark.parametrize("waiting, joiner", [(VOICE_ONLY, NO_VOICE_ONLY), (NO_VOICE_ONLY, VOICE_ONLY)])
async def test_voice_only_and_no_voice_only_never_pair(waiting, joiner):
    _wait("ranked", *waiting)
    assert await _join("ranked", *joiner) is None
