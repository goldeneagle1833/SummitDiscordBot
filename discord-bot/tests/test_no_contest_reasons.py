"""No contest ("game not played") reports carry a reason; the "draw" decoy is refused."""

import datetime as dt
import json
import sqlite3
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from repositories import no_contest_repo
from repositories.elo_repo import save_pairing
from services import no_contest_reasons as reasons
from services.no_contest_reasons import NoContestReasonError, normalize_reason
from services.summit_result_reporting import record_sorcery_online_result


def _rows():
    conn = sqlite3.connect("match_records.db")
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM no_contest_games ORDER BY id")]
    finally:
        conn.close()


# ── checking the reason ───────────────────────────────────────────────


def test_known_reason_is_accepted():
    assert normalize_reason("opponent_no_show") == ("opponent_no_show", None)
    assert normalize_reason("Opponent-No-Show") == ("opponent_no_show", None)


def test_draw_decoy_is_refused_with_keep_playing_message():
    with pytest.raises(NoContestReasonError) as exc:
        normalize_reason("draw")
    assert exc.value.code == "NO_CONTEST_REASON_NOT_VALID"
    assert "finish the game" in exc.value.message


def test_unknown_reason_is_refused():
    with pytest.raises(NoContestReasonError) as exc:
        normalize_reason("my_cat_sat_on_keyboard")
    assert exc.value.code == "NO_CONTEST_REASON_UNKNOWN"


def test_other_needs_a_note_and_note_is_trimmed():
    with pytest.raises(NoContestReasonError) as exc:
        normalize_reason("other", "   ")
    assert exc.value.code == "NO_CONTEST_NOTE_REQUIRED"
    key, note = normalize_reason("other", "  power   went out " + "x" * 300)
    assert key == "other" and note.startswith("power went out") and len(note) == reasons.NOTE_MAX_LENGTH


def test_missing_reason_allowed_until_required():
    assert normalize_reason(None, required=False) == (None, None)
    with pytest.raises(NoContestReasonError) as exc:
        normalize_reason(None, required=True)
    assert exc.value.code == "NO_CONTEST_REASON_REQUIRED"


def test_required_follows_config():
    with patch.object(reasons.config, "NO_CONTEST_REASON_REQUIRED", True, create=True):
        assert reasons.reason_required()
    with patch.object(reasons.config, "NO_CONTEST_REASON_REQUIRED", False, create=True):
        assert not reasons.reason_required()


def test_options_include_decoy_before_other():
    keys = [o["key"] for o in reasons.reason_options()]
    assert keys[-1] == "other" and keys[-2] == "draw"
    assert set(reasons.REASONS) <= set(keys)


# ── saving it ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_reason_is_saved_with_the_no_contest(mock_bot, monkeypatch):
    # Reported right after pairing: skip the 2-minute grace (test_no_contest_grace.py)
    monkeypatch.setattr("services.summit_result_reporting.NO_CONTEST_GRACE_SECONDS", 0)
    pairing_id = save_pairing(1, 10, 20, "deck-a", "deck-b", "ranked")
    with patch("services.summit_result_reporting._execute_match_confirmation", new=AsyncMock()):
        await record_sorcery_online_result(
            mock_bot, guild_id=1, pairing_id=pairing_id, queue_type="ranked",
            outcome="no_contest", reporter_id="10",
            no_contest_reason="other", no_contest_note="internet died",
        )
    row = _rows()[0]
    assert row["reason"] == "other" and row["reason_note"] == "internet died"


def test_old_table_gets_reason_columns():
    conn = sqlite3.connect("match_records.db")
    conn.execute("""CREATE TABLE no_contest_games (
        id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, pairing_id INTEGER NOT NULL,
        queue_type TEXT NOT NULL, player1_id TEXT NOT NULL, player2_id TEXT NOT NULL,
        player1_avatar TEXT, player2_avatar TEXT, reporter_id TEXT, paired_at TEXT,
        reported_at TEXT NOT NULL, source TEXT NOT NULL DEFAULT 'pso', UNIQUE (queue_type, pairing_id))""")
    conn.commit()
    conn.close()
    assert no_contest_repo.record_no_contest(
        {"pairing_id": 5, "player1_id": 1, "player2_id": 2, "created_at": "2026-12-25T10:00:00"},
        "ranked", reporter_id=1, reason="technical",
    )
    assert _rows()[0]["reason"] == "technical"


# ── the PSO report endpoint ───────────────────────────────────────────


async def _handler():
    from services.matchmaking_api import start_matchmaking_api

    runner = MagicMock(setup=AsyncMock(), cleanup=AsyncMock())
    with patch("services.matchmaking_api.web.AppRunner", return_value=runner) as app_runner, \
            patch("services.matchmaking_api.web.TCPSite", return_value=MagicMock(start=AsyncMock())):
        await start_matchmaking_api(MagicMock())
    app = app_runner.call_args[0][0]
    return next(
        r.handler for r in app.router.routes()
        if r.resource.canonical == "/matches/{guild_id}/{pairing_id}/results" and r.method == "POST"
    )


def _request(payload):
    request = MagicMock()
    request.json = AsyncMock(return_value=payload)
    request.match_info = {"guild_id": "1", "pairing_id": "77"}
    return request


@pytest.mark.asyncio
async def test_draw_decoy_is_refused_and_table_stays_open():
    handler = await _handler()
    record = AsyncMock(return_value={"ok": True})
    with patch("services.matchmaking_api.record_sorcery_online_result", record), \
            patch("services.matchmaking_api.close_open_table") as close:
        resp = await handler(_request({"queue_type": "ranked", "outcome": "no_contest",
                                       "reporter_id": "10", "no_contest_reason": "draw"}))
    assert resp.status == 400
    body = json.loads(resp.body)
    assert body["code"] == "NO_CONTEST_REASON_NOT_VALID"
    assert any(o["key"] == "opponent_no_show" for o in body["reasons"])
    record.assert_not_awaited()
    close.assert_not_called()


@pytest.mark.asyncio
async def test_missing_reason_refused_only_when_required():
    handler = await _handler()
    record = AsyncMock(return_value={"ok": True})
    payload = {"queue_type": "ranked", "outcome": "no_contest", "reporter_id": "10"}
    with patch("services.matchmaking_api.record_sorcery_online_result", record), \
            patch("services.matchmaking_api.close_open_table"):
        with patch.object(reasons.config, "NO_CONTEST_REASON_REQUIRED", True, create=True):
            resp = await handler(_request(payload))
            assert resp.status == 400 and json.loads(resp.body)["code"] == "NO_CONTEST_REASON_REQUIRED"
        with patch.object(reasons.config, "NO_CONTEST_REASON_REQUIRED", False, create=True):
            resp = await handler(_request(payload))
            assert resp.status == 200
    assert record.await_args.kwargs["no_contest_reason"] is None


@pytest.mark.asyncio
async def test_reason_is_passed_through_camel_case():
    handler = await _handler()
    record = AsyncMock(return_value={"ok": True})
    with patch("services.matchmaking_api.record_sorcery_online_result", record), \
            patch("services.matchmaking_api.close_open_table"):
        resp = await handler(_request({"queueType": "ranked", "outcome": "no_contest",
                                       "noContestReason": "opponent_no_show"}))
    assert resp.status == 200
    assert record.await_args.kwargs["no_contest_reason"] == "opponent_no_show"


@pytest.mark.asyncio
async def test_decided_results_ignore_reason_fields():
    handler = await _handler()
    record = AsyncMock(return_value={"ok": True})
    with patch("services.matchmaking_api.record_sorcery_online_result", record), \
            patch("services.matchmaking_api.close_open_table"):
        resp = await handler(_request({"queue_type": "ranked", "outcome": "decided",
                                       "winner_id": "10", "loser_id": "20", "reason": "draw"}))
    assert resp.status == 200
    assert "no_contest_reason" not in record.await_args.kwargs
