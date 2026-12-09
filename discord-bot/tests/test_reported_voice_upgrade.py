"""Play Sorcery Online can report a no-voice pairing as played with voice.

Only no-voice -> voice, only when a player queued willing to voice, and the
match record follows so top-cut voice counts and admin voice stats see it.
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


def test_no_voice_willing_player_keeps_no_voice():
    record_queue_voice_choice(10, "ranked", "pso", False, True)
    record_queue_voice_choice(20, "ranked", "pso", False, True)
    pairing_id = _pairing()
    _match_row(pairing_id)
    assert upgrade_pairing_to_voice(pairing_id) == "no_voice_willing_player"
    assert get_pairing_voice(pairing_id) is False
    assert _match_voice(pairing_id) == 0


def test_no_logged_join_keeps_no_voice():
    pairing_id = _pairing()
    assert upgrade_pairing_to_voice(pairing_id) == "no_voice_willing_player"


def test_old_voice_join_from_earlier_session_does_not_count():
    record_queue_voice_choice(10, "ranked", "pso", True, False)
    conn = sqlite3.connect("match_records.db")
    old = (datetime.datetime.now() - datetime.timedelta(days=1)).isoformat()
    conn.execute("UPDATE queue_voice_joins SET joined_at = ?", (old,))
    conn.commit()
    conn.close()
    pairing_id = _pairing()
    assert upgrade_pairing_to_voice(pairing_id) == "no_voice_willing_player"


def test_latest_join_wins_over_earlier_voice_join():
    record_queue_voice_choice(10, "ranked", "pso", True, False)
    conn = sqlite3.connect("match_records.db")
    earlier = (datetime.datetime.now() - datetime.timedelta(minutes=30)).isoformat()
    conn.execute("UPDATE queue_voice_joins SET joined_at = ?", (earlier,))
    conn.commit()
    conn.close()
    record_queue_voice_choice(10, "ranked", "pso", False, True)
    pairing_id = _pairing()
    assert upgrade_pairing_to_voice(pairing_id) == "no_voice_willing_player"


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
