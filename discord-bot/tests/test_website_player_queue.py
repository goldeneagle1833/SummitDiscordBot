"""Website-only players (email / Google login, no Discord) in the Summit queue via PSO."""

import asyncio
import sqlite3
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiohttp.test_utils import TestClient, TestServer

from cogs.lfg import queue as queue_mod
from cogs.lfg.pairing_messages import (
    PairingPlayer,
    announce_pairing,
    pick_reporter,
    send_pairing_messages,
)
from cogs.lfg.state import lfg_queue, matching_web_users
from cogs.lfg.voice import NO_VOICE, VOICE
from services import matchmaking_api
from services.matchmaking_api import _status, _summit_member, start_matchmaking_api
from services.sorcery_online_matchmaking import _provision_player
from utils.website_player import (
    FALLBACK_NAME,
    WebsitePlayer,
    is_website_player,
    queue_member,
    website_player,
    website_player_name,
)

EMAIL_NO = 1000123456789012
GOOGLE_NO = 1000999999999999
UNKNOWN_NO = 1000555555555555
DISCORD_ID = 123456789012345678
CURIOSA = "https://sorcerytcg.com/decks/"


@pytest.fixture
def numbers_db(tmp_path):
    path = tmp_path / "numbers.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE summit_player_numbers (number INTEGER PRIMARY KEY, "
        "google_user_id TEXT NOT NULL UNIQUE, created_at INTEGER NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE user_profiles (user_id TEXT, provider TEXT, display_name TEXT, "
        "custom_display_name TEXT)"
    )
    conn.executemany(
        "INSERT INTO summit_player_numbers VALUES (?, ?, 0)",
        [(EMAIL_NO, "email:pat@example.com"), (GOOGLE_NO, "google_42")],
    )
    conn.executemany(
        "INSERT INTO user_profiles VALUES (?, ?, ?, ?)",
        [(str(EMAIL_NO), "email", "pat", "Pat the Wizard"), ("google_42", "google", "Gee", None)],
    )
    conn.commit()
    conn.close()
    return path


# ── Who counts as a website player, and their name ──


def test_names_come_from_the_website_profile(numbers_db):
    assert website_player_name(EMAIL_NO, db_path=numbers_db) == "Pat the Wizard"
    assert website_player_name(GOOGLE_NO, db_path=numbers_db) == "Gee"


def test_only_handed_out_numbers_count(numbers_db):
    assert website_player_name(UNKNOWN_NO, db_path=numbers_db) is None
    assert website_player_name(DISCORD_ID, db_path=numbers_db) is None
    assert website_player(UNKNOWN_NO, db_path=numbers_db) is None


def test_number_without_a_profile_uses_the_name_pso_sent(numbers_db):
    conn = sqlite3.connect(numbers_db)
    conn.execute("INSERT INTO summit_player_numbers VALUES (?, 'email:new@example.com', 0)", (UNKNOWN_NO,))
    conn.commit()
    conn.close()
    assert website_player_name(UNKNOWN_NO, db_path=numbers_db) == FALLBACK_NAME
    assert website_player(UNKNOWN_NO, name="Newbie", db_path=numbers_db).name == "Newbie"
    # The website's own name wins over PSO's
    assert website_player(EMAIL_NO, name="Other", db_path=numbers_db).name == "Pat the Wizard"


@pytest.mark.asyncio
async def test_stand_in_never_pings_or_dms():
    player = WebsitePlayer(EMAIL_NO, "Pat")
    assert player.mention == "**Pat**"
    assert "<@" not in player.mention
    assert await player.send("hello") is None
    assert player.global_name == player.display_name == "Pat"
    assert is_website_player(player)
    assert not is_website_player(MagicMock(spec=["id"]))


@pytest.mark.asyncio
async def test_queue_member_skips_discord_lookups_for_website_players():
    guild = MagicMock()
    guild.fetch_member = AsyncMock()
    with patch("utils.website_player.website_player", return_value=WebsitePlayer(EMAIL_NO, "Pat")):
        member = await queue_member(MagicMock(), guild, EMAIL_NO)
    assert member.id == EMAIL_NO
    guild.get_member.assert_not_called()
    guild.fetch_member.assert_not_called()


# ── The PSO queue API ──


def _ready_bot():
    bot = MagicMock()
    bot.is_ready.return_value = True
    guild = MagicMock()
    guild.fetch_member = AsyncMock()
    bot.get_guild.return_value = guild
    bot.get_cog.return_value = None
    return bot, guild


@pytest.mark.asyncio
async def test_website_player_is_let_in_without_discord_membership():
    bot, guild = _ready_bot()
    with patch.object(matchmaking_api, "website_player", return_value=WebsitePlayer(EMAIL_NO, "Pat")):
        _, member = await _summit_member(bot, EMAIL_NO)
    assert member.id == EMAIL_NO and is_website_player(member)
    guild.fetch_member.assert_not_called()


@pytest.mark.asyncio
async def test_unknown_summit_number_is_not_a_member():
    bot, _ = _ready_bot()
    with patch.object(matchmaking_api, "website_player", return_value=None):
        status = await _status(bot, UNKNOWN_NO)
    assert status["membership"] == "not_member"


@pytest.mark.asyncio
async def test_status_for_website_player_offers_no_voice_only():
    definitions = [{"type": "ranked", "label": "Ranked", "emoji": "x", "deck_mode": "required"}]
    with patch.object(matchmaking_api, "_summit_member",
                      AsyncMock(return_value=(None, WebsitePlayer(EMAIL_NO, "Pat")))), \
         patch.object(matchmaking_api, "enabled_queue_definitions", return_value=definitions):
        status = await _status(MagicMock(get_cog=MagicMock(return_value=None)), EMAIL_NO)
    assert status["membership"] == "member"
    assert status["account"] == "website"
    (ranked,) = status["queues"]
    assert ranked["voice_choices"] == [NO_VOICE]
    assert ranked["default_voice"] == NO_VOICE
    assert ranked["voice_flexible_supported"] is False


@pytest.mark.asyncio
async def test_status_for_discord_member_is_unchanged():
    definitions = [{"type": "ranked", "label": "Ranked", "emoji": "x", "deck_mode": "required"}]
    with patch.object(matchmaking_api, "_summit_member", AsyncMock(return_value=(None, object()))), \
         patch.object(matchmaking_api, "enabled_queue_definitions", return_value=definitions):
        status = await _status(MagicMock(get_cog=MagicMock(return_value=None)), DISCORD_ID)
    assert status["account"] == "discord"
    (ranked,) = status["queues"]
    assert ranked["voice_choices"] == [VOICE, NO_VOICE]
    assert ranked["default_voice"] == VOICE
    assert ranked["voice_flexible_supported"] is True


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
async def test_website_player_joins_casual_through_pso_as_no_voice():
    bot, _ = _ready_bot()
    stand_in = WebsitePlayer(EMAIL_NO, "Pat")
    join = AsyncMock()
    client = await _client(bot)
    try:
        with patch.object(matchmaking_api, "website_player", return_value=stand_in), \
             patch.object(matchmaking_api, "get_pairing_ban", return_value=None), \
             patch.object(matchmaking_api, "queue_definition", return_value={"deck_mode": "optional"}), \
             patch.object(matchmaking_api, "queue_is_enabled", return_value=True), \
             patch.object(matchmaking_api, "remember_voice_answers") as remember, \
             patch.object(matchmaking_api, "_process_queue_join", join), \
             patch.object(matchmaking_api, "_status", AsyncMock(return_value={"membership": "member"})):
            response = await client.post(
                f"/users/{EMAIL_NO}/queues",
                json={"queue_type": "testing", "voice": "voice", "voice_flexible": True},
            )
            assert response.status == 200
    finally:
        await client.close()
    interaction = join.await_args.args[1]
    assert interaction.user is stand_in
    assert join.await_args.kwargs["voice"] == NO_VOICE
    assert join.await_args.kwargs["voice_flexible"] is False
    assert join.await_args.kwargs["origin"] == "sorcery_online"
    remember.assert_not_called()


@pytest.mark.asyncio
async def test_unknown_number_still_cannot_join():
    bot, _ = _ready_bot()
    client = await _client(bot)
    try:
        with patch.object(matchmaking_api, "website_player", return_value=None):
            response = await client.post(f"/users/{UNKNOWN_NO}/queues", json={"queue_type": "testing"})
        assert response.status == 403
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_banned_website_player_cannot_join():
    bot, _ = _ready_bot()
    client = await _client(bot)
    try:
        with patch.object(matchmaking_api, "website_player", return_value=WebsitePlayer(EMAIL_NO, "Pat")), \
             patch.object(matchmaking_api, "get_pairing_ban", return_value={"until": None}), \
             patch.object(matchmaking_api, "pairing_ban_message", return_value="You are blocked"):
            response = await client.post(f"/users/{EMAIL_NO}/queues", json={"queue_type": "testing"})
        assert response.status == 403
        assert "blocked" in await response.text()
    finally:
        await client.close()


# ── Pairing ──


def test_website_player_never_gets_the_report_buttons_against_discord():
    players = [(EMAIL_NO, "Pat"), (DISCORD_ID, "Dee")]
    for _ in range(30):
        reporter, other = pick_reporter(players)
        assert reporter[0] == DISCORD_ID and other[0] == EMAIL_NO


def test_reporter_is_still_a_coin_flip_otherwise():
    seen = {pick_reporter([(1, "a"), (2, "b")])[0][0] for _ in range(200)}
    assert seen == {1, 2}
    seen = {pick_reporter([(EMAIL_NO, "a"), (GOOGLE_NO, "b")])[0][0] for _ in range(200)}
    assert seen == {EMAIL_NO, GOOGLE_NO}


@pytest.mark.asyncio
async def test_pairing_messages_skip_the_website_player():
    discord_user = MagicMock(id=DISCORD_ID, mention=f"<@{DISCORD_ID}>")
    discord_user.send = AsyncMock()
    web_user = WebsitePlayer(EMAIL_NO, "Pat")
    web_user.send = AsyncMock()
    view = MagicMock()
    view.pairing_id = 5
    bot = MagicMock()
    with patch("cogs.lfg.pairing_messages.report_player_button"), \
         patch("cogs.lfg.pairing_messages.kudos_button"):
        delivery = await send_pairing_messages(
            bot,
            reporter=PairingPlayer(DISCORD_ID, "Dee", discord_user),
            other=PairingPlayer(EMAIL_NO, "Pat", web_user),
            match_card_view=view,
            match_type="testing",
        )
    discord_user.send.assert_awaited_once()
    assert "**Pat**" in discord_user.send.await_args.args[0]
    web_user.send.assert_not_called()
    bot.get_channel.assert_not_called()  # no DM-disabled channel fallback for them
    assert delivery.fell_back_for(EMAIL_NO) is False


@pytest.mark.asyncio
async def test_announcement_names_the_website_player_without_a_ping():
    channel = MagicMock()
    channel.send = AsyncMock(return_value=None)
    discord_user = MagicMock(id=DISCORD_ID, mention=f"<@{DISCORD_ID}>")
    with patch("cogs.lfg.pairing_messages.pairing_mentions", return_value=None):
        await announce_pairing(
            channel, player_a=WebsitePlayer(EMAIL_NO, "Pat"), player_b=discord_user, match_type="testing",
        )
    text = channel.send.await_args.args[0]
    assert "**Pat**" in text
    assert f"<@{EMAIL_NO}>" not in text


@pytest.mark.asyncio
async def test_discord_joiner_pairs_with_a_waiting_website_player(mock_bot, mock_interaction):
    lfg_queue[EMAIL_NO] = {"queues": {"testing": {
        "deck_url": f"{CURIOSA}web", "voice": NO_VOICE, "origin": "sorcery_online",
    }}}
    lfg_cog = mock_bot.get_cog.return_value
    lfg_cog.check_if_someone_is_lfg.return_value = EMAIL_NO
    lfg_cog.resolve_match_type.return_value = "testing"
    lfg_cog.update_lfg_status = AsyncMock()
    provision = AsyncMock(return_value={})
    send_messages = AsyncMock()
    announce = AsyncMock()
    try:
        with patch.object(queue_mod, "website_player", return_value=WebsitePlayer(EMAIL_NO, "Pat")), \
                patch.object(queue_mod, "ranked_block_message", return_value=None), \
                patch.object(queue_mod, "save_pairing", return_value=88), \
                patch.object(queue_mod, "provision_match_and_publish_results", provision), \
                patch.object(queue_mod, "send_pairing_messages", send_messages), \
                patch.object(queue_mod, "announce_pairing", announce), \
                patch.object(queue_mod, "create_match_card_view", return_value=None):
            await queue_mod._process_queue_join(
                mock_bot, mock_interaction, "testing", 30, f"{CURIOSA}me", voice=NO_VOICE,
            )
            for _ in range(3):
                await asyncio.gather(*list(queue_mod._background_tasks))
    finally:
        lfg_queue.clear()
        matching_web_users.clear()

    mock_bot.fetch_user.assert_not_called()
    players = provision.await_args.args[3]
    assert players[1]["discord_user_id"] == EMAIL_NO
    assert players[1]["display_name"] == "Pat"
    assert players[1]["origin"] == "sorcery_online"
    # The Discord player holds the report buttons
    assert send_messages.await_args.kwargs["reporter"].user_id == mock_interaction.user.id
    assert send_messages.await_args.kwargs["other"].user_id == EMAIL_NO
    assert announce.await_args.kwargs["player_b"].mention == "**Pat**"


# ── The PSO table request ──


def test_table_request_marks_website_players():
    entry = _provision_player({"discord_user_id": EMAIL_NO, "display_name": "Pat", "deck_url": None})
    assert entry["discordUserId"] == str(EMAIL_NO)
    assert entry["summitUserId"] == str(EMAIL_NO)
    assert entry["hasDiscord"] is False


def test_table_request_for_discord_players_is_unchanged():
    entry = _provision_player({"discord_user_id": DISCORD_ID, "display_name": "Dee", "deck_url": "x"})
    assert entry == {"discordUserId": str(DISCORD_ID), "displayName": "Dee", "deckUrl": "x"}


# ── No-voice offers ──


@pytest.mark.asyncio
async def test_no_voice_offer_skips_website_players():
    from cogs.lfg import voice_offer

    bot = MagicMock()
    bot.get_user.return_value = None
    bot.fetch_user = AsyncMock()
    with patch.object(voice_offer, "voice_only_ids", return_value=set()), \
         patch.object(voice_offer, "waiting_voice_players", return_value=[EMAIL_NO]):
        await voice_offer.offer_no_voice_game(bot, "testing", DISCORD_ID)
    bot.fetch_user.assert_not_called()
