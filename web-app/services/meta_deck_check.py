"""Spot "meta" decks in the Casual queue.

A deck counts as meta when its Spellbook is at least ``threshold`` alike
(Jaccard on card names, the same measure as Deck Rec's similar decks) to a
public Top 8 deck from a Constructed event in the last ``window_days`` days.

Only public Top 8 decks are compared against, so nothing here ever touches
ranked deck lists. The bot sends a deck's card names when a Casual pairing is
made and puts the answer in the pairing message and in what Play Sorcery
Online is told about the match.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import threading
import time
from pathlib import Path

from repositories.deck_rec_repo import DeckRecRepository, DeckRecord
from repositories.events import EventRepository, resolve_event_format
from services.deck_similarity import build_card_index, score_against_index
from webapp_config import TOP_8_DIR

logger = logging.getLogger(__name__)

DEFAULT_THRESHOLD = 0.8
DEFAULT_WINDOW_DAYS = 90
# Rebuild the Top 8 index at most this often (new events are imported by hand).
INDEX_TTL_SECONDS = 30 * 60
# Tiny lists (a deck that failed to load, a half-built deck) are never "meta".
MIN_CARDS = 10


def threshold() -> float:
    try:
        value = float(os.getenv("META_DECK_THRESHOLD", DEFAULT_THRESHOLD))
    except ValueError:
        return DEFAULT_THRESHOLD
    return min(max(value, 0.5), 1.0)


def window_days() -> int:
    try:
        value = int(os.getenv("META_DECK_WINDOW_DAYS", DEFAULT_WINDOW_DAYS))
    except ValueError:
        return DEFAULT_WINDOW_DAYS
    return max(value, 1)


def _parse_date(value) -> datetime.date | None:
    try:
        return datetime.date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _top8_file(folder: Path) -> Path | None:
    """The event's Top 8 deck file; the only file when an event has just one."""
    files = [f for f in folder.glob("*.json") if not f.name.startswith("_")]
    for f in files:
        name = f.name.lower()
        if "top8" in name or "top 8" in name:
            return f
    return files[0] if len(files) == 1 else None


def load_recent_top8_decks(
    top8_dir: Path | None = None,
    today: datetime.date | None = None,
    days: int | None = None,
) -> list[DeckRecord]:
    """Top 8 decks from Constructed events dated within the last ``days`` days."""
    top8_dir = Path(top8_dir or TOP_8_DIR)
    if not top8_dir.exists():
        return []
    today = today or datetime.date.today()
    cutoff = today - datetime.timedelta(days=days or window_days())
    events = EventRepository(top8_dir)
    dates = events.get_event_dates()
    overrides = events._load_metadata_overrides()
    parser = DeckRecRepository(top8_dir=top8_dir)

    decks: list[DeckRecord] = []
    seen: set[str] = set()
    for folder_name, iso_date in dates.items():
        if folder_name.startswith("_"):
            continue
        event_date = _parse_date(iso_date)
        if event_date is None or not (cutoff <= event_date <= today):
            continue
        meta = overrides.get(folder_name, {}) if isinstance(overrides.get(folder_name), dict) else {}
        if resolve_event_format(meta, folder_name, meta.get("name", "")) != "Constructed":
            continue
        path = _top8_file(top8_dir / folder_name)
        if path is None:
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as exc:
            logger.warning("meta deck check: could not read %s: %s", path, exc)
            continue
        if not isinstance(data, list):
            continue
        event_name = meta.get("name") or folder_name
        for raw in data:
            if not isinstance(raw, dict):
                continue
            deck = parser._parse_tournament_deck(raw, event_name)
            if deck is None or deck.deck_id in seen or len(deck.card_names) < MIN_CARDS:
                continue
            seen.add(deck.deck_id)
            deck.event_year = event_date.year
            decks.append(deck)
    return decks


class _Index:
    def __init__(self, decks: list[DeckRecord]):
        self.decks = decks
        self.card_index, self.lengths = build_card_index(decks)


_cache_lock = threading.Lock()
_cache: dict[str, tuple[float, _Index]] = {}


def _index(top8_dir: Path | None = None) -> _Index:
    key = str(top8_dir or TOP_8_DIR)
    now = time.monotonic()
    with _cache_lock:
        cached = _cache.get(key)
        if cached and now - cached[0] < INDEX_TTL_SECONDS:
            return cached[1]
    index = _Index(load_recent_top8_decks(top8_dir))
    with _cache_lock:
        _cache[key] = (now, index)
    logger.info("meta deck check: indexed %d recent Top 8 decks", len(index.decks))
    return index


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


def check_deck(card_names, top8_dir: Path | None = None) -> dict:
    """Return {"meta": bool, "threshold", "match": {...} | None}.

    ``match`` is the closest recent Top 8 deck at or above the threshold:
    similarity (0-1), avatar, event and the Top 8 deck's name. Top 8 decks are
    public, so naming them is fine; the checked deck itself is never stored.
    """
    cutoff = threshold()
    cards = normalize_cards(card_names)
    result = {"meta": False, "threshold": cutoff, "match": None}
    if len(cards) < MIN_CARDS:
        return result
    index = _index(top8_dir)
    best_position, best_score = -1, 0.0
    for position, score in score_against_index(cards, index.card_index, index.lengths):
        if score > best_score:
            best_position, best_score = position, score
    if best_position < 0 or best_score < cutoff:
        return result
    deck = index.decks[best_position]
    result["meta"] = True
    result["match"] = {
        "similarity": round(best_score, 3),
        "percent": int(best_score * 100),
        "avatar": deck.avatar_name,
        "event": deck.event_name,
        "deck_name": deck.deck_name,
    }
    return result
