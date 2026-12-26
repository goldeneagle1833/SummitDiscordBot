"""Dragonlord champion: the one Unique Dragon in a Dragonlord deck's collection.

The Dragonlord Avatar picks a Unique Dragon from the collection (sideboard)
as its champion. The Dragonlord Only queue and its ladder rate each player
per champion, so every deck must name exactly one.

A card is a Unique Dragon when the card catalog (elo.db card_catalog, synced
from the Sorcery API) says rarity Unique and its sub types include Dragon.
When the catalog is missing or has no sub types yet, any Unique minion in
the collection counts, so a fresh install still works.
"""

import json
import logging
import sqlite3
from services import deck_store

logger = logging.getLogger("discord_bot")

DRAGONLORD = "Dragonlord"
# How every champion refusal starts (the website / PSO join turns these into a 400)
CHAMPION_ERROR_PREFIXES = ("Dragonlord needs a champion", "Your deck's collection has more than one Unique Dragon")
# Bruce 2026-12-22: the champion can also sit in the maybe board
_COLLECTION_SECTIONS = ("sideboard", "collection", "maybeboard")


def _deck_dict(deck):
    if isinstance(deck, str):
        try:
            deck = deck_store.loads(deck) if deck else {}
        except (TypeError, ValueError):
            return {}
    return deck if isinstance(deck, dict) else {}


def unique_dragon_names(db_path: str = "elo.db") -> set[str] | None:
    """Lower-cased names of every Unique Dragon, or None when the catalog can't say."""
    try:
        conn = sqlite3.connect(db_path)
        try:
            rows = conn.execute(
                "SELECT name, rarity, sub_types FROM card_catalog"
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    if not rows or not any((sub or "").strip() for _, _, sub in rows):
        return None
    return {
        name.lower()
        for name, rarity, sub in rows
        if (rarity or "").lower() == "unique" and "dragon" in (sub or "").lower()
    }


def champion_candidates(deck, dragons: set[str] | None = None) -> list[str]:
    """Unique Dragons in the deck's collection (sorted, no repeats)."""
    deck = _deck_dict(deck)
    if dragons is None:
        dragons = unique_dragon_names()
    found = set()
    for section in _COLLECTION_SECTIONS:
        for card in deck.get(section) or []:
            if not isinstance(card, dict):
                continue
            name = (card.get("name") or "").strip()
            if not name:
                continue
            if dragons is not None:
                if name.lower() in dragons:
                    found.add(name)
            elif (card.get("rarity") or "").lower() == "unique" and (card.get("type") or "").lower() == "minion":
                found.add(name)
    return sorted(found)


def deck_champion(deck, dragons: set[str] | None = None) -> str | None:
    """The deck's champion, or None when it has no Unique Dragon or more than one."""
    found = champion_candidates(deck, dragons)
    return found[0] if len(found) == 1 else None


def champion_error(deck, dragons: set[str] | None = None) -> str | None:
    """Why this deck can't join the Dragonlord Only queue (None: it can)."""
    found = champion_candidates(deck, dragons)
    if not found:
        return (
            "Dragonlord needs a champion: put one Unique Dragon in your deck's collection "
            "(sideboard) or maybe board and join again. The Dragonlord ladder rates you per champion."
        )
    if len(found) > 1:
        return (
            f"Your deck's collection has more than one Unique Dragon ({', '.join(found)}). "
            "Keep only your champion in the collection and maybe board so the Dragonlord ladder knows which dragon you're playing."
        )
    return None
