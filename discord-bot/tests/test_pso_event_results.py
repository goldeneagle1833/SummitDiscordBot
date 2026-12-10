"""PSO event tables (pairing id "pso-event-...") record Limited Elo games,
like !admin_limited_elo_report: no league run moves, repeats are duplicates."""

import json
import os
import sqlite3
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

sys.modules.setdefault("config", MagicMock(GUILD_ID=1))

from repositories.limited_repo import (
    create_arena_run,
    create_limited_tables,
    get_arena_run,
    get_limited_elo,
    get_limited_lifetime_elo,
)
from services.matchmaking_api import start_matchmaking_api
from services.pso_event_results import (
    get_event_result,
    is_event_pairing,
    record_event_result,
)

W, L = 1001, 2002


@pytest.fixture(autouse=True)
def tables():
    create_limited_tables()
    yield


def _bot():
    bot = MagicMock()
    bot.get_cog.return_value = None
    bot.fetch_user = AsyncMock(side_effect=Exception("no user"))
    return bot


def _limited_rows():
    conn = sqlite3.connect("match_records.db")
    try:
        return conn.execute(
            "SELECT match_id, winner_id, loser_id, winner_run_id, loser_run_id, "
            "winner_went_first, loser_went_first, curiosa_url_winner, match_comment "
            "FROM limited_match_records WHERE winner_id IN (?, ?)", (W, L),
        ).fetchall()
    finally:
        conn.close()


def test_prefix_check():
    assert is_event_pairing("pso-event-1")
    assert not is_event_pairing("123")
    assert not is_event_pairing(123)
    assert not is_event_pairing(None)


async def test_records_limited_elo_game_without_touching_runs():
    run_w = create_arena_run(W, "Winner", "https://draft/w")
    run_l = create_arena_run(L, "Loser", "https://draft/l")
    before_w, before_l = get_limited_elo(W), get_limited_elo(L)
    life_w = get_limited_lifetime_elo(W)

    result = await record_event_result(
        _bot(), pairing_id="pso-event-x-1", winner_id=str(W), loser_id=str(L),
        winner_name="Winner", loser_name="Loser",
        winner_deck_url="https://draft/w", winner_went_first=True, match_time=900,
    )

    assert result["recorded"] is True and result["duplicate"] is False
    assert get_limited_elo(W) > before_w
    assert get_limited_elo(L) < before_l
    assert get_limited_lifetime_elo(W) > life_w
    rows = _limited_rows()
    assert len(rows) == 1
    match_id, wid, lid, wrun, lrun, wfirst, lfirst, wurl, comment = rows[0]
    assert match_id == result["match_id"]
    assert (wid, lid) == (W, L)
    assert wrun is None and lrun is None
    assert (wfirst, lfirst) == ("y", "n")
    assert wurl == "https://draft/w"
    assert "pso-event-x-1" in comment
    # League runs untouched
    for run_id in (run_w, run_l):
        run = get_arena_run(run_id)
        assert (run["wins"], run["losses"], run["status"]) == (0, 0, "active")


async def test_repeat_pairing_is_duplicate_and_records_once():
    first = await record_event_result(_bot(), pairing_id="pso-event-x-2", winner_id=W, loser_id=L)
    elo_after = get_limited_elo(W)
    again = await record_event_result(_bot(), pairing_id="pso-event-x-2", winner_id=W, loser_id=L)

    assert again["duplicate"] is True and again["recorded"] is False
    assert again["match_id"] == first["match_id"]
    assert again["winner_id"] == str(W)
    assert get_limited_elo(W) == elo_after
    assert len(_limited_rows()) == 1


async def test_failed_recording_releases_the_pairing():
    with patch("services.pso_event_results.limited_elo_only_report", side_effect=RuntimeError("db")):
        with pytest.raises(RuntimeError):
            await record_event_result(_bot(), pairing_id="pso-event-x-3", winner_id=W, loser_id=L)
    assert get_event_result("pso-event-x-3") is None
    result = await record_event_result(_bot(), pairing_id="pso-event-x-3", winner_id=W, loser_id=L)
    assert result["recorded"] is True


async def test_rejects_bad_input():
    with pytest.raises(ValueError):
        await record_event_result(_bot(), pairing_id="123", winner_id=W, loser_id=L)
    with pytest.raises(ValueError):
        await record_event_result(_bot(), pairing_id="pso-event-y", winner_id=W, loser_id=W)


async def _handler(path, method):
    runner = MagicMock(setup=AsyncMock(), cleanup=AsyncMock())
    site = MagicMock(start=AsyncMock())
    with (
        patch("services.matchmaking_api.web.AppRunner", return_value=runner) as app_runner,
        patch("services.matchmaking_api.web.TCPSite", return_value=site),
    ):
        await start_matchmaking_api(_bot())
    app = app_runner.call_args[0][0]
    for route in app.router.routes():
        if route.resource.canonical == path and route.method == method:
            return route.handler
    raise AssertionError(path)


def _request(payload):
    request = MagicMock()
    request.json = AsyncMock(return_value=payload)
    return request


async def test_loopback_endpoint_records_and_validates():
    handler = await _handler("/event-results", "POST")
    resp = await handler(_request({"pairing_id": "pso-event-z", "winner_id": str(W), "loser_id": str(L)}))
    assert resp.status == 200
    assert json.loads(resp.text)["recorded"] is True

    bad = await handler(_request({"pairing_id": "pso-event-z2", "winner_id": W, "loser_id": L,
                                  "winner_went_first": "yes"}))
    assert bad.status == 400
    missing = await handler(_request({"pairing_id": "pso-event-z3", "winner_id": W}))
    assert missing.status == 400
