"""Casual queue meta deck warning.

When a Casual pairing is made, each deck's Spellbook is checked on the web
app (``POST /api/internal/meta-deck-check``) against the meta from the Deck
Archetypes page: the 10 Avatars with the most Top 8 finishes in the last 90
days and the Top 8 decks of their best archetypes. A deck at least 80% alike
(Jaccard on card names, like Deck Rec's similar decks) is a "meta" deck. The
pairing message and what Play Sorcery Online is told about the match then
carry a warning.

Everything fails open: if a deck can't be read or the web app doesn't answer
in time, the match goes ahead with no warning.
"""

from __future__ import annotations

import asyncio
import logging
import time

import aiohttp

logger = logging.getLogger("discord_bot")

CASUAL_MATCH_TYPE = "testing"
# Waits for one deck: the pairing is held this long at most.
CHECK_TIMEOUT_SECONDS = 6
CACHE_SECONDS = 30 * 60
_cache: dict[str, tuple[float, dict | None]] = {}


def _spellbook_names(deck: dict | None) -> list[str]:
    if not isinstance(deck, dict):
        return []
    return [
        card["name"]
        for card in deck.get("spellbook") or []
        if isinstance(card, dict) and card.get("name")
    ]


async def _fetch_spellbook(deck_url: str) -> list[str]:
    from utils.deck_checker import fetch_deck_by_url

    deck = await asyncio.to_thread(fetch_deck_by_url, deck_url)
    return _spellbook_names(deck)


async def _ask_web_app(cards: list[str]) -> dict | None:
    from services.local_web import local_web_session, web_api_key

    session, base_url = local_web_session(timeout=aiohttp.ClientTimeout(total=4))
    async with session:
        async with session.post(
            f"{base_url}/api/internal/meta-deck-check",
            json={"cards": cards},
            headers={"X-API-Key": web_api_key()},
        ) as response:
            if response.status != 200:
                logger.warning("Meta deck check answered %s", response.status)
                return None
            body = await response.json()
    return body.get("match") if body.get("meta") else None


async def _check(deck_url: str) -> dict | None:
    cards = await _fetch_spellbook(deck_url)
    if not cards:
        return None
    return await _ask_web_app(cards)


async def check_deck_url(deck_url: str | None) -> dict | None:
    """The closest recent Top 8 deck when this deck is a meta deck, else None."""
    if not deck_url:
        return None
    cached = _cache.get(deck_url)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1]
    try:
        match = await asyncio.wait_for(_check(deck_url), timeout=CHECK_TIMEOUT_SECONDS)
    except Exception as exc:  # timeout, deck site down, web app down
        # The deck link is never logged: PSO share links work like a password.
        logger.info("Meta deck check skipped: %r", exc)
        return None
    _cache[deck_url] = (time.monotonic(), match)
    return match


async def casual_meta_matches(match_type, deck_urls: dict) -> dict:
    """{user_id: match} for the meta decks in a Casual pairing (empty otherwise)."""
    if match_type != CASUAL_MATCH_TYPE or not deck_urls:
        return {}
    user_ids = list(deck_urls)
    results = await asyncio.gather(*(check_deck_url(deck_urls[uid]) for uid in user_ids))
    return {uid: match for uid, match in zip(user_ids, results) if match}


# ---------------------------------------------------------------- #
# Wording                                                          #
# ---------------------------------------------------------------- #


def own_deck_warning(match: dict, detailed: bool = True) -> str:
    like = match.get("archetype") if detailed else None
    what = f"a Top 8 {like} deck" if like else "a top meta deck"
    return (
        f"⚠️ **Meta deck:** your deck is {match['percent']}% like {what}. "
        "Casual is for relaxed games. Competitive Unranked is the place for meta decks."
    )


def opponent_deck_warning(match: dict) -> str:
    # The opponent's Avatar is not named: they haven't seen the deck yet.
    return (
        f"⚠️ **Heads up:** your opponent's deck is {match['percent']}% like a top meta deck."
    )


def warning_text_for(user_id, opponent_id, matches: dict, detailed: bool = True) -> str:
    """Warning lines for one player's match message ("" when neither deck is meta)."""
    lines = []
    if matches.get(user_id):
        lines.append(own_deck_warning(matches[user_id], detailed=detailed))
    if matches.get(opponent_id):
        lines.append(opponent_deck_warning(matches[opponent_id]))
    return "\n".join(lines)


def pso_meta_deck(user_id, opponent_id, matches: dict) -> dict | None:
    """The ``metaDeck`` field for one player in the Play Sorcery Online table request."""
    match = matches.get(user_id)
    if not match:
        return None
    return {
        "isMeta": True,
        "similarity": match.get("similarity"),
        "percent": match.get("percent"),
        "avatar": match.get("avatar"),
        "archetype": match.get("archetype"),
        "event": match.get("event"),
        # Shown to this player / to their opponent
        "messageForPlayer": own_deck_warning(match).replace("**", ""),
        "messageForOpponent": opponent_deck_warning(match).replace("**", ""),
    }
