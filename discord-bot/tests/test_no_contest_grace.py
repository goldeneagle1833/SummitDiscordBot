"""Game not played" (no_contest) can't be reported in the first 2 minutes after pairing (first drafted as 3).

Bagar'N, 2026-12-25: if he stepped away for a glass of water when his game
was found, his opponent waited ~30 s, reported "game not played" on Play
Sorcery Online and re-queued, in up to 30% of his games some days. Now an
early report is refused (the pairing stays open) and the player who sent it
can't re-queue until the 2 minutes are up.
"""

import datetime
import sqlite3
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiohttp.test_utils import TestClient, TestServer

from cogs.lfg import queue as queue_mod
from cogs.lfg.state import (
    hold_open_table,
    lfg_queue,
    open_table_for,
    open_tables,
    seconds_left_on_hold,
)
from cogs.lfg.voice import NO_VOICE
from repositories.elo_repo import get_pairing_by_id, save_pairing
from services import matchmaking_api
from services.matchmaking_api import start_matchmaking_api
from services.summit_result_reporting import (
    NO_CONTEST_GRACE_SECONDS,
    NoContestTooEarly,
    no_contest_seconds_left,
    record_sorcery_online_result,
)

GUILD = 1
EARLY_LEAVER = 10
LATE_JOINER = 20


@pytest.fixture(autouse=True)
def _clean():
    lfg_queue.clear()
    open_tables.clear()
    yield
    lfg_queue.clear()
    open_tables.clear()


def _paired_seconds_ago(pairing_id, seconds):
    created = (datetime.datetime.now() - datetime.timedelta(seconds=seconds)).isoformat()
    conn = sqlite3.connect("match_records.db")
    conn.execute("UPDATE active_pairings SET created_at = ? WHERE pairing_id = ?", (created, pairing_id))
    conn.commit()
    conn.close()


def _no_contest_logged(pairing_id):
    conn = sqlite3.connect("match_records.db")
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "no_contest_games" not in tables:
            return False
        return conn.execute(
            "SELECT COUNT(*) FROM no_contest_games WHERE pairing_id = ?", (pairing_id,)
        ).fetchone()[0] > 0
    finally:
        conn.close()


def test_grace_is_two_minutes():
    assert NO_CONTEST_GRACE_SECONDS == 120


def test_seconds_left_counts_down_from_pairing_time():
    now = datetime.datetime(2026, 12, 25, 9, 0, 0)
    paired = {"created_at": (now - datetime.timedelta(seconds=30)).isoformat()}
    assert no_contest_seconds_left(paired, now) == 90
    paired = {"created_at": (now - datetime.timedelta(seconds=120)).isoformat()}
    assert no_contest_seconds_left(paired, now) == 0
    paired = {"created_at": (now - datetime.timedelta(minutes=20)).isoformat()}
    assert no_contest_seconds_left(paired, now) == 0


def test_unreadable_pairing_time_never_blocks():
    assert no_contest_seconds_left({"created_at": None}) == 0
    assert no_contest_seconds_left({"created_at": "not a date"}) == 0
    assert no_contest_seconds_left({}) == 0


@pytest.mark.asyncio
async def test_no_contest_30_seconds_in_is_refused_and_pairing_stays_open(mock_bot):
    pairing_id = save_pairing(GUILD, EARLY_LEAVER, LATE_JOINER, "a", "b", "ranked")
    _paired_seconds_ago(pairing_id, 30)

    with pytest.raises(NoContestTooEarly) as refused:
        await record_sorcery_online_result(
            mock_bot, guild_id=GUILD, pairing_id=pairing_id, queue_type="ranked",
            outcome="no_contest", reporter_id=str(EARLY_LEAVER),
        )

    assert 85 <= refused.value.seconds_left <= 90
    assert get_pairing_by_id(GUILD, pairing_id)["status"] == "active"
    assert not _no_contest_logged(pairing_id)


@pytest.mark.asyncio
async def test_no_contest_after_two_minutes_is_accepted(mock_bot):
    pairing_id = save_pairing(GUILD, EARLY_LEAVER, LATE_JOINER, "a", "b", "unranked")
    _paired_seconds_ago(pairing_id, 121)

    result = await record_sorcery_online_result(
        mock_bot, guild_id=GUILD, pairing_id=pairing_id, queue_type="unranked",
        outcome="no_contest", reporter_id=str(EARLY_LEAVER),
    )

    assert result["outcome"] == "no_contest"
    assert get_pairing_by_id(GUILD, pairing_id)["status"] == "reported"
    assert _no_contest_logged(pairing_id)


@pytest.mark.asyncio
async def test_duplicate_no_contest_on_reported_pairing_is_not_refused(mock_bot):
    pairing_id = save_pairing(GUILD, EARLY_LEAVER, LATE_JOINER, "a", "b", "ranked")
    _paired_seconds_ago(pairing_id, 200)
    await record_sorcery_online_result(
        mock_bot, guild_id=GUILD, pairing_id=pairing_id, queue_type="ranked", outcome="no_contest",
    )
    _paired_seconds_ago(pairing_id, 10)  # even if the clock looked early, a retry is fine
    result = await record_sorcery_online_result(
        mock_bot, guild_id=GUILD, pairing_id=pairing_id, queue_type="ranked", outcome="no_contest",
    )
    assert result["outcome"] == "no_contest"


def test_hold_ends_when_the_grace_does():
    hold_open_table(GUILD, 5, "ranked", [EARLY_LEAVER], 150, now=1000.0)
    assert open_table_for(EARLY_LEAVER, now=1100.0) is not None
    assert seconds_left_on_hold(EARLY_LEAVER, now=1100.0) == 50
    assert open_table_for(EARLY_LEAVER, now=1150.0) is None
    assert seconds_left_on_hold(EARLY_LEAVER, now=1150.0) == 0


def test_hold_message_shows_time_left():
    msg = queue_mod.no_contest_hold_message(150)
    assert "2 minutes" in msg and "2:30" in msg


@pytest.mark.asyncio
async def test_early_leaver_cannot_requeue_during_hold(mock_bot, mock_interaction):
    hold_open_table(GUILD, 5, "ranked", [mock_interaction.user.id], 120)
    lfg_cog = mock_bot.get_cog.return_value
    lfg_cog.check_if_someone_is_lfg.return_value = None
    with patch.object(queue_mod, "ranked_block_message", return_value=None), \
            patch("repositories.elo_repo.get_pairing_by_id", return_value={"status": "active"}):
        await queue_mod._process_queue_join(
            mock_bot, mock_interaction, "unranked", 30, None,
            origin="sorcery_online", voice=NO_VOICE,
        )
    assert mock_interaction.user.id not in lfg_queue
    sent = mock_interaction.followup.send.call_args.args[0]
    assert "game not" in sent and "Try again in" in sent


async def _client(bot):
    captured = {}

    def fake_runner(app):
        captured["app"] = app
        runner = MagicMock()
        runner.setup = AsyncMock()
        return runner

    site = MagicMock()
    site.start = AsyncMock()
    with patch.object(matchmaking_api.web, "AppRunner", side_effect=fake_runner), \
         patch.object(matchmaking_api.web, "TCPSite", return_value=site):
        await start_matchmaking_api(bot)
    client = TestClient(TestServer(captured["app"]))
    await client.start_server()
    return client


@pytest.mark.asyncio
@pytest.mark.parametrize("reporter, held, free", [
    (EARLY_LEAVER, [EARLY_LEAVER], [LATE_JOINER]),
    (None, [EARLY_LEAVER, LATE_JOINER], []),  # PSO didn't say who: hold both
])
async def test_endpoint_refuses_early_no_contest_with_409(mock_bot, reporter, held, free):
    pairing_id = save_pairing(GUILD, EARLY_LEAVER, LATE_JOINER, "a", "b", "ranked")
    _paired_seconds_ago(pairing_id, 30)
    body = {"queue_type": "ranked", "outcome": "no_contest"}
    if reporter:
        body["reporter_id"] = str(reporter)

    client = await _client(mock_bot)
    try:
        response = await client.post(f"/matches/{GUILD}/{pairing_id}/results", json=body)
        data = await response.json()
    finally:
        await client.close()

    assert response.status == 409
    assert data["code"] == "NO_CONTEST_TOO_EARLY"
    assert 85 <= data["retry_after_seconds"] <= 90
    assert data["grace_seconds"] == 120
    assert response.headers["Retry-After"] == str(data["retry_after_seconds"])
    assert get_pairing_by_id(GUILD, pairing_id)["status"] == "active"
    for user_id in held:
        assert 85 <= seconds_left_on_hold(user_id) <= 90
    for user_id in free:
        assert open_table_for(user_id) is None


async def _early_report(bot, player1, player2, reporter):
    pairing_id = save_pairing(GUILD, player1, player2, "a", "b", "ranked")
    _paired_seconds_ago(pairing_id, 30)
    body = {"queue_type": "ranked", "outcome": "no_contest"}
    if reporter:
        body["reporter_id"] = str(reporter)
    client = await _client(bot)
    try:
        response = await client.post(f"/matches/{GUILD}/{pairing_id}/results", json=body)
        return response.status, await response.json()
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_early_error_links_the_discord_opponent(mock_bot):
    status, data = await _early_report(mock_bot, EARLY_LEAVER, LATE_JOINER, EARLY_LEAVER)
    assert status == 409
    assert data["error"].startswith("Give your opponent a chance to join")
    assert data["opponent_id"] == str(LATE_JOINER)
    assert data["opponent_discord_url"] == f"https://discord.com/users/{LATE_JOINER}"
    assert data["opponent_discord_url"] in data["error"]


@pytest.mark.asyncio
async def test_no_discord_link_for_a_website_only_opponent(mock_bot):
    website_player = 1000123456789012  # Summit player number (email/Google login)
    status, data = await _early_report(mock_bot, EARLY_LEAVER, website_player, EARLY_LEAVER)
    assert status == 409
    assert data["opponent_id"] == str(website_player)
    assert data["opponent_discord_url"] is None
    assert "discord.com" not in data["error"]


@pytest.mark.asyncio
async def test_no_link_when_pso_does_not_say_who_reported(mock_bot):
    status, data = await _early_report(mock_bot, EARLY_LEAVER, LATE_JOINER, None)
    assert status == 409
    assert data["opponent_id"] is None and data["opponent_discord_url"] is None
    assert data["error"].startswith("Give your opponent a chance to join")
