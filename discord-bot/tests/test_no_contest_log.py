"""PSO no contest reports are logged as no contest games (never rated)."""

import sqlite3
from unittest.mock import AsyncMock, patch

import pytest

from repositories import no_contest_repo
from repositories.elo_repo import get_pairing_by_id, save_pairing
from repositories.limited_repo import save_limited_pairing
from services.summit_result_reporting import record_sorcery_online_result


@pytest.fixture(autouse=True)
def _past_no_contest_grace(monkeypatch):
    # These tests report "game not played" right after pairing; the 3-minute
    # grace has its own tests (test_no_contest_grace.py).
    monkeypatch.setattr("services.summit_result_reporting.NO_CONTEST_GRACE_SECONDS", 0)


def _rows():
    conn = sqlite3.connect("match_records.db")
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM no_contest_games ORDER BY id")]
    finally:
        conn.close()


async def _no_contest(bot, pairing_id, queue_type="ranked", reporter_id=None):
    with patch(
        "services.summit_result_reporting._execute_match_confirmation", new=AsyncMock(),
    ) as execute:
        result = await record_sorcery_online_result(
            bot, guild_id=1, pairing_id=pairing_id, queue_type=queue_type,
            outcome="no_contest", reporter_id=reporter_id,
        )
    execute.assert_not_awaited()
    return result


@pytest.mark.asyncio
@pytest.mark.parametrize("queue_type", ["ranked", "testing", "unranked"])
async def test_no_contest_is_logged_with_players_avatars_and_reporter(mock_bot, queue_type):
    pairing_id = save_pairing(
        1, 10, 20, "deck-a", "deck-b", queue_type,
        player1_avatar="Sparkmage", player2_avatar="Witch",
    )

    result = await _no_contest(mock_bot, pairing_id, queue_type, reporter_id="20")

    assert result["recorded"] is False and result["outcome"] == "no_contest"
    rows = _rows()
    assert len(rows) == 1
    row = rows[0]
    assert row["pairing_id"] == pairing_id
    assert row["queue_type"] == queue_type
    assert (row["player1_id"], row["player2_id"]) == ("10", "20")
    assert (row["player1_avatar"], row["player2_avatar"]) == ("Sparkmage", "Witch")
    assert row["reporter_id"] == "20"
    assert row["paired_at"] and row["reported_at"]
    assert get_pairing_by_id(1, pairing_id)["status"] == "reported"


@pytest.mark.asyncio
async def test_no_contest_never_writes_a_match_row(mock_bot):
    pairing_id = save_pairing(1, 10, 20, "deck-a", "deck-b", "ranked")
    await _no_contest(mock_bot, pairing_id)

    conn = sqlite3.connect("match_records.db")
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table in ("match_records", "season_match_records"):
            if table in tables:
                assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    finally:
        conn.close()


@pytest.mark.asyncio
async def test_retry_and_unknown_reporter_are_safe(mock_bot):
    pairing_id = save_pairing(1, 10, 20, "deck-a", "deck-b", "ranked")

    await _no_contest(mock_bot, pairing_id, reporter_id="999")  # not in the game
    await _no_contest(mock_bot, pairing_id, reporter_id="10")  # PSO retry

    rows = _rows()
    assert len(rows) == 1
    assert rows[0]["reporter_id"] is None


@pytest.mark.asyncio
async def test_limited_no_contest_is_logged(mock_bot):
    pairing_id = save_limited_pairing(1, 10, 20, "deck-a", "deck-b", 101, 202)
    await _no_contest(mock_bot, pairing_id, "limited", reporter_id=10)

    rows = _rows()
    assert len(rows) == 1
    assert rows[0]["queue_type"] == "limited"
    assert rows[0]["reporter_id"] == "10"


@pytest.mark.asyncio
async def test_unknown_outcome_is_not_logged(mock_bot):
    pairing_id = save_pairing(1, 10, 20, "deck-a", "deck-b", "ranked")
    with patch(
        "services.summit_result_reporting._execute_match_confirmation", new=AsyncMock(),
    ):
        await record_sorcery_online_result(
            mock_bot, guild_id=1, pairing_id=pairing_id, queue_type="ranked", outcome="unknown",
        )
    conn = sqlite3.connect("match_records.db")
    try:
        no_contest_repo.ensure_table(conn)
        assert conn.execute("SELECT COUNT(*) FROM no_contest_games").fetchone()[0] == 0
    finally:
        conn.close()


@pytest.mark.asyncio
async def test_logging_failure_never_fails_the_report(mock_bot):
    pairing_id = save_pairing(1, 10, 20, "deck-a", "deck-b", "ranked")
    with patch(
        "services.summit_result_reporting.record_no_contest", side_effect=sqlite3.OperationalError("locked"),
    ):
        result = await _no_contest(mock_bot, pairing_id)
    assert result["outcome"] == "no_contest"
    assert get_pairing_by_id(1, pairing_id)["status"] == "reported"


def test_earlier_callback_rows_are_copied_once():
    """No contests PSO reported before this log are copied from the callback audit table."""
    p_ranked = save_pairing(1, 10, 20, "deck-a", "deck-b", "ranked",
                            player1_avatar="Sparkmage", player2_avatar="Witch")
    p_limited = save_limited_pairing(1, 30, 40, "deck-c", "deck-d", 1, 2)
    from services.summit_result_reporting import _save_callback

    _save_callback(1, p_ranked, "ranked", "no_contest", 20, None, None, None, None, None)
    _save_callback(1, p_ranked, "ranked", "no_contest", 20, None, None, None, None, None)  # retry
    _save_callback(1, p_limited, "limited", "no_contest", None, None, None, None, None, None)
    _save_callback(1, p_ranked, "ranked", "unknown", None, None, None, None, None, None)

    conn = sqlite3.connect("match_records.db")
    try:
        no_contest_repo.ensure_table(conn)
        conn.commit()
        no_contest_repo.ensure_table(conn)  # second start copies nothing more
        conn.commit()
    finally:
        conn.close()

    rows = _rows()
    assert [(r["queue_type"], r["pairing_id"]) for r in rows] == [
        ("ranked", p_ranked), ("limited", p_limited),
    ]
    assert rows[0]["reporter_id"] == "20"
    assert rows[0]["player1_avatar"] == "Sparkmage"
    assert rows[1]["reporter_id"] is None
