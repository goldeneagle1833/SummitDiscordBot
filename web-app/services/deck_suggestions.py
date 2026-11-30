"""Deck Builder suggestions (deck_builder pilot).

"Cards that decks like yours play": every public Top 8 event deck list (the
Top 8 page's own folders, never ranked decks) is weighted by how much it
looks like the deck being built (same Avatar, shared cards), and each card
the builder does not run yet gets the weighted share of those decks that
play it. Ranked data shows up only as each card's overall win rate from the
saved PSO card snapshot (services/card_snapshots), an aggregate over many
games. Nothing here calls PSO, and no deck list or player is returned.
"""

from __future__ import annotations

import logging

from repositories.events import EventRepository
from services import card_snapshots

logger = logging.getLogger(__name__)

DEFAULT_LIMIT = 24
MAX_LIMIT = 60
SAME_AVATAR_WEIGHT = 3.0
OTHER_AVATAR_WEIGHT = 1.0
# Decks that share nothing with yours still count a little, so a new deck
# (only an Avatar) gets that Avatar's usual cards
BASE_OVERLAP = 0.15
# Win rates need this many in-deck games before they are shown
MIN_WIN_RATE_GAMES = 50


def _norm(name: str) -> str:
    return (name or "").strip().lower()


def _top8_decks() -> list[dict]:
    """Every public event deck: {"avatar", "cards": set}, from the cached index."""
    decks = []
    try:
        index = EventRepository()._get_deck_index()
    except Exception as exc:  # a broken event folder must not break the builder
        logger.error("Could not read Top 8 decks for suggestions: %s", exc)
        return decks
    for event_decks in index.values():
        for deck in event_decks:
            cards = deck.get("cards") or set()
            if cards:
                decks.append({"avatar": deck.get("avatar") or "", "cards": cards})
    return decks


def _win_rates() -> dict[str, dict]:
    """{card name lower: {"win_rate", "games"}} from the saved recent snapshot."""
    try:
        body = card_snapshots.saved("recent")
    except Exception as exc:
        logger.error("Could not read saved card stats for suggestions: %s", exc)
        return {}
    out = {}
    for card in (body or {}).get("cards") or []:
        name = card.get("cardName") or card.get("cardKey")
        in_deck = card.get("inDeck") or {}
        games = in_deck.get("playerGames")
        rate = in_deck.get("winRate")
        if not name or not isinstance(games, (int, float)) or not isinstance(rate, (int, float)):
            continue
        if games >= MIN_WIN_RATE_GAMES:
            out[_norm(name)] = {"win_rate": round(float(rate) * 100, 1), "games": int(games)}
    return out


def suggest(avatar: str | None, cards: list[str], *, limit: int = DEFAULT_LIMIT,
            decks: list[dict] | None = None, win_rates: dict | None = None) -> dict:
    """Cards to consider adding, best first.

    ``share`` is the weighted share (0-100) of similar Top 8 decks that play
    the card; ``decks`` how many of those decks play it at all.
    """
    limit = max(1, min(int(limit or DEFAULT_LIMIT), MAX_LIMIT))
    mine = {_norm(c) for c in cards or [] if c}
    avatar_key = _norm(avatar or "")
    decks = _top8_decks() if decks is None else decks
    win_rates = _win_rates() if win_rates is None else win_rates

    total_weight = 0.0
    weights: dict[str, float] = {}
    counts: dict[str, int] = {}
    names: dict[str, str] = {}
    same_avatar = 0
    for deck in decks:
        deck_cards = {_norm(c): c for c in deck["cards"]}
        if avatar_key:
            same = _norm(deck["avatar"]) == avatar_key
            same_avatar += same
            w = SAME_AVATAR_WEIGHT if same else OTHER_AVATAR_WEIGHT
        else:
            w = OTHER_AVATAR_WEIGHT
        if mine:
            overlap = len(mine & deck_cards.keys()) / len(mine)
            w *= BASE_OVERLAP + overlap
        total_weight += w
        for key, name in deck_cards.items():
            if key in mine:
                continue
            weights[key] = weights.get(key, 0.0) + w
            counts[key] = counts.get(key, 0) + 1
            names.setdefault(key, name)

    ranked = sorted(weights, key=lambda k: (-weights[k], names[k].lower()))[:limit]
    suggestions = []
    for key in ranked:
        row = {
            "name": names[key],
            "share": round(weights[key] / total_weight * 100, 1) if total_weight else 0.0,
            "decks": counts[key],
        }
        if key in win_rates:
            row["win_rate"] = win_rates[key]["win_rate"]
            row["win_rate_games"] = win_rates[key]["games"]
        suggestions.append(row)
    return {
        "decks_considered": len(decks),
        "same_avatar_decks": same_avatar if avatar_key else None,
        "suggestions": suggestions,
    }
