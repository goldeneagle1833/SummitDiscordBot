"""Summit deck builder links in the LFG queue (Bruce 2026-12-22)."""

import json
from unittest.mock import patch

import pytest

from utils import deck_checker as dc

DECK = {
    "id": "AbC123xyz_-9", "name": "Dragons",
    "avatar": [{"name": "Dragonlord", "quantity": 1, "type": "Avatar", "rarity": "Unique"}],
    "spellbook": [{"name": "Firebolts", "quantity": 4, "type": "Magic", "rarity": "Ordinary"}],
    "atlas": [{"name": "Arid Desert", "quantity": 2, "type": "Site", "rarity": "Ordinary"}],
    "sideboard": [{"name": "Ignis Rex", "quantity": 1, "type": "Minion", "rarity": "Unique"}],
    "maybeboard": [],
}


@pytest.mark.parametrize("url,expected", [
    ("https://sorcererssummit.com/decks/AbC123xyz_-9", "AbC123xyz_-9"),
    ("https://www.sorcererssummit.com/decks/AbC123xyz_-9/", "AbC123xyz_-9"),
    ("https://sorcererssummit.com/decks/AbC123xyz_-9?x=1", "AbC123xyz_-9"),
    ("https://sorcererssummit.com/decks/123456", None),
    ("https://sorcererssummit.com/deck-builder/build?deck=uiv_TkBDeGaw", "uiv_TkBDeGaw"),
    ("https://sorcererssummit.com/deck-builder?deck=uiv_TkBDeGaw", "uiv_TkBDeGaw"),
    ("https://sorcererssummit.com/deck-builder/build?deck=36", None),
    ("https://sorcererssummit.com/deck-builder/build", None),  # row numbers never find a deck
    ("https://sorcererssummit.com/player/1", None),
    ("https://evil.example/decks/AbC123xyz_-9", None),
    ("https://sorcerytcg.com/decks/abc", None),
    (None, None),
])
def test_summit_deck_id(url, expected):
    assert dc.get_summit_deck_id(url) == expected


def test_fetch_deck_by_url_reads_summit_decks_from_the_web_app():
    with patch.object(dc, "_summit_get_json", return_value=dict(DECK)) as get, \
         patch.object(dc, "_fetch_deck_from_api") as curiosa:
        deck = dc.fetch_deck_by_url("https://sorcererssummit.com/decks/AbC123xyz_-9")
    get.assert_called_once_with("/api/deck-builder/link-deck/AbC123xyz_-9")
    curiosa.assert_not_called()
    assert deck["avatar"][0]["name"] == "Dragonlord" and deck["sideboard"][0]["name"] == "Ignis Rex"


def test_unreadable_summit_deck_is_none():
    with patch.object(dc, "_summit_get_json", return_value=None):
        assert dc.fetch_deck_by_url("https://sorcererssummit.com/decks/AbC123xyz_-9") is None
    with patch.object(dc, "_summit_get_json", side_effect=OSError("socket")):
        assert dc.fetch_deck_by_url("https://sorcererssummit.com/decks/AbC123xyz_-9") is None


@pytest.mark.asyncio
async def test_dragonlord_join_check_reads_a_summit_deck():
    from services.avatar_mode import check_join_deck

    with patch.object(dc, "_summit_get_json", return_value=dict(DECK)), \
         patch("utils.dragonlord.unique_dragon_names", return_value={"ignis rex"}):
        result = await check_join_deck("https://sorcererssummit.com/decks/AbC123xyz_-9", "dragonlord")
    # (avatar, error): Dragonlord with one Unique Dragon joins
    assert result[1] is None


def test_scrape_saves_summit_deck_json(tmp_path):
    with patch.object(dc, "_summit_get_json", return_value=dict(DECK)):
        raw = dc.scrape_Curosa("https://sorcererssummit.com/decks/AbC123xyz_-9", str(tmp_path / "decks.json"))
    assert json.loads(raw)["name"] == "Dragons"


def test_summit_decks_show_in_recent_decks():
    from repositories.recent_decks_repo import _is_deck_link

    assert _is_deck_link("https://sorcererssummit.com/decks/AbC123xyz_-9")
