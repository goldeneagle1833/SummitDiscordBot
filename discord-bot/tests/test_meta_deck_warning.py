"""Casual queue meta deck warning (services/meta_deck_warning.py and where it shows)."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import services.meta_deck_warning as mdw
from cogs.lfg import queue as queue_mod
from cogs.lfg.pairing_messages import _build_body
from cogs.lfg.state import lfg_queue, pending_web_matches
from cogs.lfg.voice import NO_VOICE
from services.sorcery_online_matchmaking import _provision_player

MATCH = {
    "similarity": 0.86, "percent": 86, "avatar": "Archimago",
    "archetype": "Archimago · Air / Water", "event": "Cornerstone Milano",
    "deck_name": "Dust Archi",
}
ME, OPP = 111, 222


@pytest.fixture(autouse=True)
def _clear_cache():
    mdw._cache.clear()
    yield
    mdw._cache.clear()


# ---------------------------------------------------------------- check
@pytest.mark.real_meta_deck_check
@pytest.mark.asyncio
async def test_meta_deck_found_and_cached(monkeypatch):
    fetch = AsyncMock(return_value=["Card A", "Card B"])
    ask = AsyncMock(return_value=MATCH)
    monkeypatch.setattr(mdw, "_fetch_spellbook", fetch)
    monkeypatch.setattr(mdw, "_ask_web_app", ask)
    assert await mdw.check_deck_url("https://sorcerytcg.com/decks/x") == MATCH
    assert await mdw.check_deck_url("https://sorcerytcg.com/decks/x") == MATCH
    assert fetch.await_count == 1
    ask.assert_awaited_once_with(["Card A", "Card B"])


@pytest.mark.real_meta_deck_check
@pytest.mark.asyncio
async def test_unreadable_deck_or_web_app_down_means_no_warning(monkeypatch):
    monkeypatch.setattr(mdw, "_fetch_spellbook", AsyncMock(return_value=[]))
    assert await mdw.check_deck_url("https://sorcerytcg.com/decks/empty") is None
    monkeypatch.setattr(mdw, "_fetch_spellbook", AsyncMock(side_effect=RuntimeError("down")))
    assert await mdw.check_deck_url("https://sorcerytcg.com/decks/down") is None
    assert await mdw.check_deck_url(None) is None


@pytest.mark.real_meta_deck_check
@pytest.mark.asyncio
async def test_slow_check_gives_up(monkeypatch):
    async def slow(_url):
        await asyncio.sleep(1)
        return ["Card"]

    monkeypatch.setattr(mdw, "CHECK_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(mdw, "_fetch_spellbook", slow)
    assert await mdw.check_deck_url("https://sorcerytcg.com/decks/slow") is None


@pytest.mark.asyncio
async def test_only_casual_pairings_are_checked(monkeypatch):
    check = AsyncMock(return_value=MATCH)
    monkeypatch.setattr(mdw, "check_deck_url", check)
    assert await mdw.casual_meta_matches("ranked", {ME: "a", OPP: "b"}) == {}
    check.assert_not_awaited()
    check.side_effect = [MATCH, None]
    assert await mdw.casual_meta_matches("testing", {ME: "a", OPP: "b"}) == {ME: MATCH}


def test_spellbook_names_only():
    deck = {"avatar": [{"name": "Archimago"}], "atlas": [{"name": "Site"}],
            "spellbook": [{"name": "Card A"}, {"name": ""}, "junk", {"name": "Card B"}]}
    assert mdw._spellbook_names(deck) == ["Card A", "Card B"]
    assert mdw._spellbook_names(None) == []


# ---------------------------------------------------------------- wording
def test_warning_text_for_each_side():
    matches = {ME: MATCH}
    mine = mdw.warning_text_for(ME, OPP, matches)
    assert "your deck is 86% like a Top 8 Archimago · Air / Water deck" in mine
    assert "Competitive Unranked" in mine
    theirs = mdw.warning_text_for(OPP, ME, matches)
    assert "your opponent's deck is 86% like a top meta deck" in theirs
    assert "Archimago" not in theirs  # never names the opponent's Avatar
    generic = mdw.warning_text_for(ME, OPP, matches, detailed=False)
    assert "Archimago" not in generic and "86% like a top meta deck" in generic
    assert mdw.warning_text_for(ME, OPP, {}) == ""


def test_pso_field():
    field = mdw.pso_meta_deck(ME, OPP, {ME: MATCH})
    assert field["isMeta"] is True and field["percent"] == 86
    assert field["archetype"] == "Archimago · Air / Water"
    assert "**" not in field["messageForPlayer"] and "**" not in field["messageForOpponent"]
    assert "Archimago" not in field["messageForOpponent"]
    assert mdw.pso_meta_deck(OPP, ME, {ME: MATCH}) is None


def test_table_request_carries_meta_deck():
    base = {"discord_user_id": ME, "display_name": "Me", "deck_url": "u"}
    assert "metaDeck" not in _provision_player(base)
    field = mdw.pso_meta_deck(ME, OPP, {ME: MATCH})
    assert _provision_player({**base, "meta_deck": field})["metaDeck"] == field


def test_match_message_shows_warning():
    opponent = MagicMock()
    opponent.mention = "<@222>"
    body = _build_body(
        title="Casual Match Found!", opponent_user=opponent, self_deck_url=None,
        reporter_name="Me", is_reporter=True, meta_text="⚠️ warning line",
    )
    assert "⚠️ warning line" in body
    plain = _build_body(
        title="Casual Match Found!", opponent_user=opponent, self_deck_url=None,
        reporter_name="Me", is_reporter=True,
    )
    assert "⚠️" not in plain


@pytest.mark.asyncio
async def test_pso_status_result_carries_warning():
    players = [
        {"discord_user_id": 10, "origin": "sorcery_online", "opponent_name": "B",
         "meta_warning": "Heads up"},
        {"discord_user_id": 20, "origin": "sorcery_online", "opponent_name": "A"},
    ]
    with patch("cogs.lfg.queue.provision_sorcery_online_match",
               return_value={10: "https://so.test/10", 20: "https://so.test/20"}):
        await queue_mod.provision_match_and_publish_results(1, 2, "testing", players)
    assert pending_web_matches[10]["meta_warning"] == "Heads up"
    assert pending_web_matches[20]["meta_warning"] is None
    pending_web_matches.clear()


# ---------------------------------------------------------------- pairing flow
@pytest.mark.asyncio
async def test_casual_pairing_passes_warning_to_pso_and_discord(mock_bot, mock_interaction, monkeypatch):
    partner = 444000111
    lfg_queue.clear()
    lfg_queue[partner] = {"queues": {"testing": {"deck_url": "https://sorcerytcg.com/decks/p", "voice": NO_VOICE}}}
    lfg_cog = mock_bot.get_cog.return_value
    lfg_cog.check_if_someone_is_lfg.return_value = partner
    lfg_cog.resolve_match_type.return_value = "testing"
    lfg_cog.update_lfg_status = AsyncMock()

    async def only_partner_meta(url):
        return MATCH if url.endswith("/p") else None

    monkeypatch.setattr(mdw, "check_deck_url", only_partner_meta)
    provision = AsyncMock(return_value={})
    send = AsyncMock()
    with patch.object(queue_mod, "ranked_block_message", return_value=None), \
            patch.object(queue_mod, "save_pairing", return_value=91), \
            patch.object(queue_mod, "provision_match_and_publish_results", provision), \
            patch.object(queue_mod, "send_pairing_messages", send), \
            patch.object(queue_mod, "announce_pairing", AsyncMock()), \
            patch.object(queue_mod, "create_match_card_view", return_value=None):
        await queue_mod._process_queue_join(
            mock_bot, mock_interaction, "testing", 30, "https://sorcerytcg.com/decks/me", voice=NO_VOICE,
        )
        for _ in range(3):
            await asyncio.gather(*list(queue_mod._background_tasks))
    lfg_queue.clear()

    players = {p["discord_user_id"]: p for p in provision.await_args.args[3]}
    me = mock_interaction.user.id
    assert players[partner]["meta_deck"]["percent"] == 86
    assert "your deck is 86%" in players[partner]["meta_warning"]
    assert players[me]["meta_deck"] is None
    assert "your opponent's deck is 86%" in players[me]["meta_warning"]
    assert send.await_args.kwargs["meta_matches"] == {partner: MATCH}
