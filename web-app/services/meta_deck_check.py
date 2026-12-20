"""Spot "meta" decks in the Casual queue.

The meta comes from the Deck Archetypes page (tournament decks only, never
ranked lists), counted over the last ``window_days`` days:

1. The **best Avatars**: the ``top_avatars`` Avatars with the most Top 8
   finishes (ties: tournament wins, then decks played).
2. **Their best decks**: each of those Avatars' best archetypes (Avatar +
   element pair, up to ``archetypes_per_avatar`` with a Top 8 finish), and in
   them the tournament decks that made a Top 8 in the window.

A Casual deck is a meta deck when its Spellbook is at least ``threshold``
alike (Jaccard on card names, the same measure as Deck Rec's similar decks)
to one of those decks. The bot asks when a Casual pairing is made and puts
the answer in the pairing message and in what Play Sorcery Online is told.
"""

from __future__ import annotations

import datetime
import logging
import os
import threading
import time
from collections import defaultdict
from dataclasses import dataclass

from services import deck_archetypes
from services.deck_similarity import build_card_index, score_against_index

logger = logging.getLogger(__name__)

DEFAULT_THRESHOLD = 0.8
DEFAULT_WINDOW_DAYS = 90
DEFAULT_TOP_AVATARS = 10
DEFAULT_ARCHETYPES_PER_AVATAR = 2
# Rebuild the meta list at most this often (Deck Archetypes rebuilds hourly).
INDEX_TTL_SECONDS = 30 * 60
# Tiny lists (a deck that failed to load, a half-built deck) are never "meta".
MIN_CARDS = 10
SOURCE = "tournament"


def _env_number(name, default, cast, low, high):
    try:
        value = cast(os.getenv(name, default))
    except (TypeError, ValueError):
        return default
    return min(max(value, low), high)


def threshold() -> float:
    return _env_number("META_DECK_THRESHOLD", DEFAULT_THRESHOLD, float, 0.5, 1.0)


def window_days() -> int:
    return _env_number("META_DECK_WINDOW_DAYS", DEFAULT_WINDOW_DAYS, int, 1, 3650)


def top_avatars() -> int:
    return _env_number("META_DECK_TOP_AVATARS", DEFAULT_TOP_AVATARS, int, 1, 50)


def archetypes_per_avatar() -> int:
    return _env_number("META_DECK_ARCHETYPES_PER_AVATAR", DEFAULT_ARCHETYPES_PER_AVATAR, int, 1, 10)


@dataclass
class MetaDeck:
    card_names: frozenset
    avatar: str
    archetype: str  # "Archimago · Air / Water"
    deck_name: str
    event: str


class MetaList:
    def __init__(self, decks: list, avatars: list):
        self.decks = decks
        # [{avatar, top8, wins, archetypes: [name, ...]}], best first
        self.avatars = avatars
        self.card_index, self.lengths = build_card_index(decks)


def _filters(today: datetime.date | None = None) -> deck_archetypes.Filters:
    today = today or datetime.date.today()
    start = today - datetime.timedelta(days=window_days())
    return deck_archetypes.Filters(start=start.isoformat(), end=today.isoformat())


def build_meta_list(snapshot: dict, filters: deck_archetypes.Filters) -> MetaList:
    """The best Avatars and the Top 8 decks of their best archetypes."""
    by_avatar: dict[str, list] = defaultdict(list)
    for cluster_ in snapshot["clusters"]:
        views = deck_archetypes._cluster_views(snapshot, cluster_, filters)
        tournament = [v for v in views if v.entries]
        if not tournament:
            continue
        summary = deck_archetypes.summarize(cluster_, tournament)
        if summary["top8"] <= 0:
            continue
        by_avatar[cluster_.avatar].append((summary, tournament))

    def avatar_rank(item):
        avatar, groups = item
        return (
            -sum(s["top8"] for s, _ in groups),
            -sum(s["wins"] for s, _ in groups),
            -sum(s["tournamentDecks"] for s, _ in groups),
            avatar,
        )

    ranked = sorted(by_avatar.items(), key=avatar_rank)[: top_avatars()]
    decks, avatars = [], []
    for avatar, groups in ranked:
        groups.sort(key=lambda g: (-g[0]["top8"], -g[0]["wins"], -g[0]["tournamentDecks"], g[0]["name"]))
        best = groups[: archetypes_per_avatar()]
        avatars.append({
            "avatar": avatar,
            "top8": sum(s["top8"] for s, _ in groups),
            "wins": sum(s["wins"] for s, _ in groups),
            "archetypes": [s["name"] for s, _ in best],
        })
        for summary, views in best:
            for view in views:
                top8_entries = [e for e in view.entries if e.top8 or (e.placement or 99) <= 8]
                if not top8_entries:
                    continue
                names = frozenset(
                    n.strip().lower() for n in view.deck.cards.get("spellbook", {}) if n and n.strip()
                )
                if len(names) < MIN_CARDS:
                    continue
                decks.append(MetaDeck(
                    card_names=names,
                    avatar=avatar,
                    archetype=summary["name"],
                    deck_name=view.deck.name or "",
                    event=top8_entries[0].event,
                ))
    return MetaList(decks, avatars)


_cache_lock = threading.Lock()
_cache: dict = {}


def current_meta_list(today: datetime.date | None = None) -> MetaList | None:
    """The meta list now, or None while Deck Archetypes is still building."""
    snapshot = deck_archetypes.get_snapshot(SOURCE)
    if snapshot is None:
        return None
    filters = _filters(today)
    key = (snapshot["meta"].get("generated"), filters, top_avatars(), archetypes_per_avatar())
    now = time.monotonic()
    with _cache_lock:
        cached = _cache.get("list")
        if cached and cached[0] == key and now - cached[1] < INDEX_TTL_SECONDS:
            return cached[2]
    meta_list = build_meta_list(snapshot, filters)
    with _cache_lock:
        _cache["list"] = (key, now, meta_list)
    logger.info("meta deck check: %d decks from %d Avatars", len(meta_list.decks), len(meta_list.avatars))
    return meta_list


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def normalize_cards(card_names) -> frozenset:
    """Lower-cased, de-duplicated card names (the form Deck Rec compares)."""
    names = set()
    for name in card_names or ():
        if isinstance(name, str) and name.strip():
            names.add(name.strip().lower())
    return frozenset(names)


def check_deck(card_names, meta_list: MetaList | None = None) -> dict:
    """Return {"meta": bool, "threshold", "match": {...} | None}.

    ``match`` is the closest meta deck at or above the threshold: similarity
    (0-1), percent, Avatar, archetype, event and that tournament deck's name.
    The checked deck itself is never stored.
    """
    cutoff = threshold()
    cards = normalize_cards(card_names)
    result = {"meta": False, "threshold": cutoff, "match": None}
    if len(cards) < MIN_CARDS:
        return result
    meta_list = meta_list if meta_list is not None else current_meta_list()
    if meta_list is None or not meta_list.decks:
        return result
    best_position, best_score = -1, 0.0
    for position, score in score_against_index(cards, meta_list.card_index, meta_list.lengths):
        if score > best_score:
            best_position, best_score = position, score
    if best_position < 0 or best_score < cutoff:
        return result
    deck = meta_list.decks[best_position]
    result["meta"] = True
    result["match"] = {
        "similarity": round(best_score, 3),
        "percent": int(best_score * 100),
        "avatar": deck.avatar,
        "archetype": deck.archetype,
        "event": deck.event,
        "deck_name": deck.deck_name,
    }
    return result


def meta_summary() -> dict:
    """The best Avatars and archetypes the check uses right now."""
    meta_list = current_meta_list()
    if meta_list is None:
        return {"status": "building", "avatars": [], "decks": 0}
    return {
        "status": "ready",
        "windowDays": window_days(),
        "threshold": threshold(),
        "avatars": meta_list.avatars,
        "decks": len(meta_list.decks),
    }
