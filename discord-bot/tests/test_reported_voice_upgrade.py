"""Play Sorcery Online can report a no-voice pairing as played with voice.

Only no-voice -> voice, whatever the players ticked when queueing (PSO sends it
when they talked in its voice chat), and the match record follows so top-cut
voice counts and admin voice stats see it.
"""

import datetime
import sqlite3
import sys
from unittest.mock import MagicMock

import pytest

sys.modules.setdefault("config", MagicMock(GUILD_ID=1))

from repositories.elo_repo import get_pairing_voice, save_pairing, upgrade_pairing_to_voice
from repositories.queue_voice_log_repo import record_queue_voice_choice
from services.matchmaking_api import _apply_reported_voice, _reported_as_voice
from utils.match_tables import live_matches


def _pairing(voice=False, match_type="ranked"):
    return save_pairing(1, 10, 20, "deck-a", "deck-b", match_type, voice=voice)


def _match_row(pairing_id, voice=0):
    """A recorded match for the pairing, in the real live match table."""
    conn = sqlite3.connect("match_records.db")
    conn.execute(
        f"INSERT INTO {live_matches()} (winner_id, losser_id, timestamp, match_type, pairing_id, voice) "
        "VALUES (10, 20, ?, 'ranked', ?, ?)",
        (datetime.datetime.now().isoformat(), pairing_id, voice),
    )
    conn.commit()
    voice_col = conn.execute(
        f"SELECT voice FROM {live_matches()} WHERE pairing_id = ?", (pairing_id,)
    ).fetchone()[0]
    conn.close()
    return voice_col


def _match_voice(pairing_id):
    conn = sqlite3.connect("match_records.db")
    row = conn.execute(
        f"SELECT voice FROM {live_matches()} WHERE pairing_id = ?", (pairing_id,)
    ).fetchone()
    conn.close()
    return row[0]


def test_voice_willing_player_lets_report_upgrade_pairing_and_match():
    record_queue_voice_choice(10, "ranked", "pso", True, True)  # either
    record_queue_voice_choice(20, "ranked", "pso", False, True)  # no voice only
    pairing_id = _pairing()
    assert _match_row(pairing_id) == 0

    assert upgrade_pairing_to_voice(pairing_id) == "updated"
    assert get_pairing_voice(pairing_id) is True
    assert _match_voice(pairing_id) == 1
    assert upgrade_pairing_to_voice(pairing_id) == "already_voice"


def test_upgrade_before_recording_carries_into_match_record():
    record_queue_voice_choice(20, "ranked", "discord", True, False)
    pairing_id = _pairing()
    assert upgrade_pairing_to_voice(pairing_id) == "updated"
    # The match is saved later with get_pairing_voice(pairing_id)
    assert get_pairing_voice(pairing_id) is True


def test_neither_player_queued_voice_still_upgrades():
    """PSO reports voice when both talked in its voice chat (pairing 58869 case)."""
    record_queue_voice_choice(10, "ranked", "pso", False, True)
    record_queue_voice_choice(20, "ranked", "pso", False, True)
    pairing_id = _pairing()
    _match_row(pairing_id)
    assert upgrade_pairing_to_voice(pairing_id) == "updated"
    assert get_pairing_voice(pairing_id) is True
    assert _match_voice(pairing_id) == 1


def test_no_logged_join_still_upgrades():
    pairing_id = _pairing()
    assert upgrade_pairing_to_voice(pairing_id) == "updated"


def test_limited_pairing_is_never_upgraded():
    pairing_id = _pairing(match_type="limited")
    assert upgrade_pairing_to_voice(pairing_id) == "limited"
    assert get_pairing_voice(pairing_id) is False


def test_unknown_pairing():
    assert upgrade_pairing_to_voice(999999) == "not_found"
    assert upgrade_pairing_to_voice(None) == "not_found"


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({"voiceType": "voice"}, True),
        ({"voice_type": "VOICE"}, True),
        ({"voice": True}, True),
        ({"voiceType": "no_voice"}, False),
        ({"voice": False}, False),
        ({}, False),
    ],
)
def test_reported_as_voice(payload, expected):
    assert _reported_as_voice(payload) is expected


def test_report_without_voice_field_changes_nothing():
    record_queue_voice_choice(10, "ranked", "pso", True, True)
    pairing_id = _pairing()
    assert _apply_reported_voice({}, str(pairing_id), "ranked") is None
    assert get_pairing_voice(pairing_id) is False


def test_report_with_voice_upgrades_and_no_voice_never_downgrades():
    record_queue_voice_choice(10, "ranked", "pso", True, True)
    pairing_id = _pairing()
    assert _apply_reported_voice({"voiceType": "voice"}, str(pairing_id), "ranked") == "updated"
    assert _apply_reported_voice({"voiceType": "no_voice"}, str(pairing_id), "ranked") is None
    assert get_pairing_voice(pairing_id) is True


def test_no_contest_and_limited_are_ignored():
    record_queue_voice_choice(10, "ranked", "pso", True, True)
    pairing_id = _pairing()
    assert _apply_reported_voice({"voice": True}, str(pairing_id), "ranked", "no_contest") is None
    assert _apply_reported_voice({"voice": True}, str(pairing_id), "limited") is None
    assert get_pairing_voice(pairing_id) is False


@pytest.mark.asyncio
async def test_resent_report_for_recorded_game_applies_voice(mock_bot):
    """A game recorded as no-voice is fixed by PSO sending the same report again."""
    from unittest.mock import AsyncMock, patch

    from services.summit_result_reporting import record_sorcery_online_result

    pairing_id = _pairing()
    _match_row(pairing_id)
    from repositories.elo_repo import mark_pairing_reported
    mark_pairing_reported(1, 10, 20, pairing_id=pairing_id)

    with patch(
        "services.summit_result_reporting._execute_match_confirmation",
        new=AsyncMock(),
    ) as execute:
        result = await record_sorcery_online_result(
            mock_bot, guild_id=1, pairing_id=pairing_id,
            queue_type="ranked", reporter_id=10, winner_id=10, loser_id=20,
        )
    execute.assert_not_awaited()
    assert result["duplicate"] is True
    assert _apply_reported_voice({"voiceType": "voice", "voiceSource": "pso_voice"},
                                 str(pairing_id), "ranked") == "updated"
    assert _match_voice(pairing_id) == 1
