"""API routes for Sorcery Deck Rec.

Endpoints:
  GET  /api/deck-rec/decks                        — list all archetype seeds
  GET  /api/deck-rec/<deck_id>/recommendations    — archetype aggregation for a seed
  POST /api/deck-rec/<deck_id>/pso-table          — open a Play Sorcery Online table with the deck
"""

import fcntl
import json
import logging
import os
import pickle
import random
import re
import sqlite3
import threading
import time
import urllib.parse
from array import array
from datetime import date
from typing import NamedTuple

from flask import Blueprint, jsonify, request, session

from repositories.deck_rec_repo import DeckRecRepository, DeckRecord, MatchOutcomeIndex, _get_card_details
from services.curiosa import CuriosaService
from utils.card_images import (
    attach_images,
    reset_cache as reset_card_image_cache,
    resolve_card_image,
)
from services.deck_similarity import (
    aggregate_archetype,
    build_card_index,
    build_clusters,
    jaccard,
    similar_members,
)
from services.sorcery_online_table import (
    TableUnavailable,
    claim_slot,
    is_configured,
    provision_deck_table,
    release_slot,
)
from utils.auth import is_admin, require_admin
from utils.view_counting import current_visitor_key
from repositories.item_views import ItemViewsRepository
from utils.formatting import normalize_card_name
from repositories.card_catalog import CardCatalogRepository
from repositories.events import EventRepository
from services import deck_store

logger = logging.getLogger(__name__)

deck_rec_bp = Blueprint("deck_rec", __name__)

# ---------------------------------------------------------------------------
# Card image lookup — shared with every other deck view on the site
# ---------------------------------------------------------------------------


def _attach_images(cards: list[dict]) -> list[dict]:
    """Add 'image' field to each card dict."""
    return attach_images(cards, name_key="card_name")


# ---------------------------------------------------------------------------
# Card metadata lookup — elements, rarity, attack, defence
# ---------------------------------------------------------------------------

_card_metadata: dict[str, dict] | None = None
_card_metadata_time = 0.0
_CARD_METADATA_TTL = 3600  # the bot re-syncs card_catalog daily


def _get_card_metadata() -> dict[str, dict]:
    """Return {normalized_name: {elements, rarity, attack, defence}} from card_catalog DB."""
    global _card_metadata, _card_metadata_time
    if _card_metadata is not None and (time.monotonic() - _card_metadata_time) < _CARD_METADATA_TTL:
        return _card_metadata
    _card_metadata_time = time.monotonic()

    meta: dict[str, dict] = {}
    try:
        catalog = CardCatalogRepository()
        for card in catalog.get_all_cards():
            name = (card.get("name") or "").strip().lower()
            if not name:
                continue
            meta[name] = {
                "elements": card.get("elements", "None"),
                "rarity": card.get("rarity", "Unknown"),
                "attack": card.get("attack"),
                "defence": card.get("defence"),
                "cost": card.get("cost"),
                "thresholds": {
                    el: int(card.get(f"threshold_{el}") or 0)
                    for el in ("air", "earth", "fire", "water")
                },
            }
    except Exception as e:
        logger.warning("Failed to load card metadata: %s", e)
    _card_metadata = meta
    return meta


def _enrich_card(card_dict: dict) -> dict:
    """Add elements, rarity, attack, defence to a card dict from All_Cards_Array."""
    meta = _get_card_metadata()
    key = (card_dict.get("name") or "").strip().lower()
    info = meta.get(key, {})
    card_dict["elements"] = info.get("elements", "None")
    card_dict["rarity"] = info.get("rarity", "Unknown")
    card_dict["attack"] = info.get("attack")
    card_dict["defence"] = info.get("defence")
    # Elemental threshold (e.g. {"fire": 2}) for the icons on each deck list row
    card_dict["thresholds"] = info.get("thresholds") or {}
    if info.get("cost") is not None:
        card_dict["cost"] = info.get("cost")
    return card_dict


# ---------------------------------------------------------------------------
# Deck corpus caches
# ---------------------------------------------------------------------------
#
# Two separate caches, because the two things pages ask for cost wildly
# different amounts:
#
#   seeds  — tournament + admin decks only, read from JSON files and a small
#            table. Under a second. Enough to render a deck page.
#   corpus — the above plus every community deck in the match archive, and the
#            clustering that ranks the listing. Tens of thousands of decks.
#
# Endpoints that only need to look a deck up by id take the cheap one. The
# expensive one is refreshed on a background thread while the previous snapshot
# keeps being served, so no visitor waits behind a rebuild.

_SEED_CACHE_TTL = 300      # 5 minutes
# The full corpus took 55-80 s of CPU per build and was rebuilt every 15
# minutes (Dec 2026 server check). New community decks can wait a few hours;
# admin edits still show at once everywhere (see _corpus_edited_at).
_CORPUS_CACHE_TTL = 6 * 3600  # 6 hours

_seed_cache: tuple[DeckRecRepository, list[DeckRecord]] | None = None
_seed_cache_time = 0.0
_seed_lock = threading.Lock()


class DeckCorpus(NamedTuple):
    """One immutable snapshot of every deck plus the indexes built over it."""

    repo: DeckRecRepository
    seeds: list[DeckRecord]
    community: list[DeckRecord]
    clusters: dict[str, list[DeckRecord]]
    community_index: dict[str, array]
    community_lengths: array
    outcomes: MatchOutcomeIndex


_corpus_cache: DeckCorpus | None = None
_corpus_cache_time = 0.0
_corpus_lock = threading.Lock()
_corpus_refreshing = False


def _load_seeds() -> tuple[DeckRecRepository, list[DeckRecord]]:
    """Return (repo, seed decks) — tournament and admin decks only.

    Skips the match archive and the clustering entirely, so endpoints that just
    need to find one deck by id do not pay for the whole corpus.
    """
    global _seed_cache, _seed_cache_time
    cached = _seed_cache
    if cached is not None and (time.monotonic() - _seed_cache_time) < _SEED_CACHE_TTL:
        return cached

    with _seed_lock:
        # Another thread may have rebuilt it while we waited for the lock.
        cached = _seed_cache
        if cached is not None and (time.monotonic() - _seed_cache_time) < _SEED_CACHE_TTL:
            return cached
        repo = DeckRecRepository()
        result = (repo, repo.load_seed_decks())
        _seed_cache = result
        _seed_cache_time = time.monotonic()
        return result


def _build_corpus() -> DeckCorpus:
    """Load every deck and build the clustering and lookup indexes."""
    started = time.monotonic()
    repo = DeckRecRepository()
    all_decks, outcomes = repo.load_corpus()
    seeds = [d for d in all_decks if d.is_seed]
    community = [d for d in all_decks if not d.is_seed]
    clusters = build_clusters(seeds, community)
    community_index, community_lengths = build_card_index(community)
    logger.info(
        "Built deck corpus: %d seeds, %d community decks in %.1fs",
        len(seeds),
        len(community),
        time.monotonic() - started,
    )
    return DeckCorpus(repo, seeds, community, clusters, community_index, community_lengths, outcomes)



# ---------------------------------------------------------------------------
# Saved corpus, shared by every worker
# ---------------------------------------------------------------------------
#
# Building the corpus takes 40-120 s of CPU. Every worker used to build its own
# at start (each deploy, each max_requests recycle) and again every 15 minutes,
# and Deck Rec visitors to a fresh worker waited for it: those were the
# 1-2 minute Deck Rec loads and the worker timeouts after deploys. Now one
# worker builds at a time (a lock file), saves the snapshot to the shared cache
# dir, and the others, and every newly started worker, load that file in a few
# seconds instead. Bump _CORPUS_FILE_VERSION when DeckCorpus or DeckRecord
# change shape.

_CORPUS_FILE_VERSION = 1


def _corpus_path():
    from services import shared_stats_cache  # read at call time: tests point it elsewhere

    return shared_stats_cache.CACHE_DIR / f"deck-corpus-v{_CORPUS_FILE_VERSION}.pickle"


def _save_corpus(corpus: DeckCorpus) -> None:
    path = _corpus_path()
    tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "wb") as f:
            # The repo is a stateless reader; a fresh one is made on load.
            pickle.dump(corpus._replace(repo=None), f, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, path)
    except Exception as e:
        logger.warning("Could not save deck corpus: %s", e)
        try:
            tmp.unlink()
        except OSError:
            pass


def _load_saved_corpus(max_age: float | None = None) -> tuple[DeckCorpus, float] | None:
    """(corpus, age in seconds) from the saved file, or None when missing,
    older than max_age or unreadable."""
    path = _corpus_path()
    try:
        age = time.time() - path.stat().st_mtime
        if max_age is not None and age >= max_age:
            return None
        started = time.monotonic()
        with open(path, "rb") as f:
            corpus = pickle.load(f)
        if not isinstance(corpus, DeckCorpus):
            return None
        logger.info("Loaded saved deck corpus (%.0fs old) in %.1fs", age, time.monotonic() - started)
        return corpus._replace(repo=DeckRecRepository()), age
    except FileNotFoundError:
        return None
    except Exception as e:
        logger.warning("Could not load saved deck corpus: %s", e)
        return None


def _discard_saved_corpus() -> None:
    try:
        _corpus_path().unlink()
    except OSError:
        pass


def _edit_stamp_path():
    from services import shared_stats_cache
    return shared_stats_cache.CACHE_DIR / "deck-corpus-edited.stamp"


def _corpus_edited_at() -> float:
    """Wall-clock time of the last admin deck edit on any worker, or 0.

    With a 6-hour TTL other workers (and the other containers) would keep
    showing a deck list from before an edit, so an edit touches this stamp and
    every worker refreshes a snapshot built before it."""
    try:
        return _edit_stamp_path().stat().st_mtime
    except OSError:
        return 0.0


def _snapshot_stale() -> bool:
    age = time.monotonic() - _corpus_cache_time
    if age >= _CORPUS_CACHE_TTL:
        return True
    return _corpus_edited_at() > time.time() - age


def _obtain_corpus() -> tuple[DeckCorpus, float]:
    """A fresh corpus and its age: another worker's saved one when it is
    newer than the TTL, otherwise built here and saved for the others.
    Only one worker builds at a time; the rest wait for its file."""
    path = _corpus_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        saved = _load_saved_corpus(max_age=_CORPUS_CACHE_TTL)
        if saved is not None and saved[1] < time.time() - _corpus_edited_at():
            return saved
        corpus = _build_corpus()
        _save_corpus(corpus)
        return corpus, 0.0


def _refresh_corpus_async() -> None:
    """Rebuild the corpus on a background thread, if one is not already running."""
    global _corpus_refreshing
    with _corpus_lock:
        if _corpus_refreshing:
            return
        _corpus_refreshing = True

    def run() -> None:
        global _corpus_cache, _corpus_cache_time, _corpus_refreshing
        age = 0.0
        try:
            _corpus_cache, age = _obtain_corpus()
        except Exception:
            logger.exception("Background deck corpus refresh failed; serving the previous snapshot")
        finally:
            # Either way, wait until the snapshot is a full TTL old before
            # trying again rather than rebuilding on every request while the
            # data source is unhappy.
            _corpus_cache_time = time.monotonic() - age
            _corpus_refreshing = False

    threading.Thread(target=run, name="deck-rec-corpus-refresh", daemon=True).start()


def _load_and_cluster() -> DeckCorpus:
    """Return the current deck corpus snapshot.

    A stale snapshot is returned immediately and refreshed in the background.
    Only the very first call (or one right after an invalidation) blocks, and
    concurrent callers share that single build instead of each starting one.
    """
    global _corpus_cache, _corpus_cache_time

    snapshot = _corpus_cache
    if snapshot is not None:
        if _snapshot_stale():
            _refresh_corpus_async()
        return snapshot

    with _corpus_lock:
        if _corpus_cache is not None:
            return _corpus_cache
        # A worker that just started: take the saved snapshot whatever its age
        # (a few seconds) and refresh it in the background if it is stale.
        saved = _load_saved_corpus()
        if saved is not None:
            _corpus_cache, age = saved
            _corpus_cache_time = time.monotonic() - age
        else:
            _corpus_cache, age = _obtain_corpus()
            _corpus_cache_time = time.monotonic() - age
            return _corpus_cache
    if _snapshot_stale():
        _refresh_corpus_async()
    return _corpus_cache


def warm_deck_caches() -> None:
    """Build the corpus ahead of the first request, on a background thread."""
    threading.Thread(target=_load_and_cluster, name="deck-rec-corpus-warmup", daemon=True).start()


def _invalidate_cluster_cache():
    """Clear the deck caches so the next request reloads fresh data."""
    global _corpus_cache, _corpus_cache_time, _seed_cache, _seed_cache_time
    _corpus_cache = None
    _corpus_cache_time = 0.0
    # Admin edits must not come back from another worker's saved copy.
    _discard_saved_corpus()
    # ...and the other workers must drop the snapshot they hold in memory.
    try:
        stamp = _edit_stamp_path()
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.touch()
    except OSError as e:
        logger.warning("Could not mark deck corpus as edited: %s", e)
    _seed_cache = None
    _seed_cache_time = 0.0


# ---------------------------------------------------------------------------
# Live Curiosa lookups
# ---------------------------------------------------------------------------
#
# Staff picks are re-fetched from Curiosa so edits show up without re-adding the
# deck, but a single page view hits both /info and /recommendations. Without a
# cache that is two uncached external calls — each rate-limited, each with a
# 30 second ceiling — for identical data.

_LIVE_DECK_TTL = 300  # 5 minutes
_live_deck_cache: dict[str, tuple[float, dict | None]] = {}
_live_deck_lock = threading.Lock()


def _fetch_live_deck(curiosa_url: str) -> dict | None:
    """Return freshly fetched Curiosa deck data, cached briefly. None on failure."""
    now = time.monotonic()
    with _live_deck_lock:
        entry = _live_deck_cache.get(curiosa_url)
        if entry is not None and (now - entry[0]) < _LIVE_DECK_TTL:
            return entry[1]

    data = None
    try:
        fresh_json = CuriosaService().fetch_deck_data(curiosa_url)
        if fresh_json and fresh_json not in ("{}", ""):
            data = deck_store.loads(fresh_json)
    except Exception as e:
        logger.warning("Could not fetch live Curiosa data for %s: %s", curiosa_url, e)

    with _live_deck_lock:
        # Negative results are cached too, so an unreachable Curiosa costs one
        # slow call per deck per TTL rather than one on every page view.
        _live_deck_cache[curiosa_url] = (time.monotonic(), data)
    return data


def _get_newest_admin_deck(repo):
    """Return the newest admin deck if added within the last 48 hours, else None."""
    from datetime import datetime, timezone, timedelta
    try:
        conn = sqlite3.connect(str(repo._db_path))
        conn.row_factory = sqlite3.Row
        repo._ensure_admin_table(conn)
        cur = conn.execute(
            "SELECT deck_id, added_at FROM admin_recommended_decks ORDER BY added_at DESC LIMIT 1"
        )
        row = cur.fetchone()
        conn.close()
        if not row or not row["added_at"]:
            return None
        added = datetime.fromisoformat(row["added_at"]).replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) - added > timedelta(hours=48):
            return None
        # Find the matching DeckRecord from the loaded admin decks
        admin_decks = repo._load_admin_decks()
        return next((d for d in admin_decks if d.deck_id == row["deck_id"]), None)
    except Exception:
        return None


@deck_rec_bp.route("/staff-pick")
def staff_pick():
    """Return a staff-pick deck for the homepage carousel.

    Shows the newest admin deck for 48 hours after it's added, then
    rotates daily through a random pick until a new deck is added.
    """
    try:
        repo = DeckRecRepository()
        admin_decks = repo._load_admin_decks()
        if not admin_decks:
            return jsonify({"success": False})

        # Check for a recently added deck (within 48 hours)
        deck = _get_newest_admin_deck(repo)
        is_new = deck is not None

        if deck is None:
            # Rotate daily through a random pick
            rng = random.Random(str(date.today()) + "staff-pick")
            deck = rng.choice(admin_decks)

        # Resolve avatar image — strip non-alphanumeric for fuzzy match
        avatar_image = None
        if deck.avatar_name:
            norm = normalize_card_name(deck.avatar_name).replace("_", "")
            from webapp_config import AVATAR_IMAGES_DIR
            if AVATAR_IMAGES_DIR.exists():
                for fname in os.listdir(AVATAR_IMAGES_DIR):
                    if not fname.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                        continue
                    fname_norm = normalize_card_name(fname.rsplit('.', 1)[0]).replace("_", "")
                    if norm in fname_norm or fname_norm.startswith(norm):
                        avatar_image = f"/avatar-images/{fname}"
                        break

        return jsonify({
            "success": True,
            "staff_pick": {
                "deck_id": deck.deck_id,
                "deck_name": deck.deck_name,
                "avatar_name": deck.avatar_name,
                "primer": deck.primer or "",
                "stars": deck.stars,
                "curiosa_url": deck.curiosa_url,
                "is_new": is_new,
                "avatar_image": avatar_image,
            },
        })
    except Exception as e:
        logger.exception("Error in staff_pick: %s", e)
        return jsonify({"success": False}), 500


@deck_rec_bp.route("/decks")
def get_decks():
    """Return all top-8 archetype seed decks with cluster size preview."""
    try:
        corpus = _load_and_cluster()
        seeds, clusters = corpus.seeds, corpus.clusters

        # Filter out hidden decks (admins can opt-in to see them)
        hidden_ids = corpus.repo.get_hidden_deck_ids()
        events = EventRepository()
        event_dates = events.get_event_dates()
        event_ranks = events.get_event_ranks()
        show_hidden = request.args.get("show_hidden") == "1" and is_admin()
        # Read fresh each time (one small query) so a reorder shows without a cache reset
        admin_rank = {deck_id: i for i, deck_id in enumerate(corpus.repo.get_admin_deck_order())}

        deck_list = []
        for seed in seeds:
            is_hidden = seed.deck_id in hidden_ids
            if is_hidden and not show_hidden:
                continue
            cluster_members = clusters.get(seed.deck_id, [])
            entry = {
                "deck_id": seed.deck_id,
                "deck_name": seed.deck_name,
                "avatar_name": seed.avatar_name,
                "player_name": seed.player_name,
                "event_name": seed.event_name,
                "card_count": seed.card_count,
                "curiosa_url": seed.curiosa_url,
                "cluster_size": len(cluster_members),
                "elements": sorted(seed.elements),
                "event_year": seed.event_year,
                "event_date": event_dates.get(seed.event_name),
                # Position on the Top 8 page (0 = newest); Deck Rec's "Newest First" follows it
                "event_rank": event_ranks.get(seed.event_name),
                "is_admin_rec": seed.is_admin_rec,
                # Staff Pick position (0 = first); None for tournament decks
                "admin_rank": admin_rank.get(seed.deck_id) if seed.is_admin_rec else None,
                "primer": seed.primer or "",
                "stars": seed.stars,
            }
            if show_hidden:
                entry["is_hidden"] = is_hidden
            deck_list.append(entry)

        # Sort: most community engagement first, then alphabetical
        deck_list.sort(key=lambda d: (-d["cluster_size"], d["deck_name"].lower()))

        return jsonify({"decks": deck_list, "total": len(deck_list), "hidden_count": len(hidden_ids)})

    except Exception as e:
        logger.exception("Error in get_decks: %s", e)
        return jsonify({"error": "Failed to load deck data"}), 500


@deck_rec_bp.route("/<deck_id>/info")
def get_deck_info(deck_id: str):
    """Return seed info + deck contents without expensive clustering.

    Falls back to fetching directly from Curiosa if the deck isn't a seed
    (e.g. event decks linked from the top-8 page).
    """
    try:
        _repo, seeds = _load_seeds()
        seed = next((d for d in seeds if d.deck_id == deck_id), None)

        # Fallback: fetch from Curiosa for non-seed decks (event page links)
        if seed is None:
            return _fetch_curiosa_deck_info(deck_id)

        # For admin/staff decks, fetch live from Curiosa
        detail_source = seed.card_details
        sideboard_source = seed.sideboard_details
        if (seed.is_admin_rec or not detail_source) and seed.curiosa_url:
            fresh_data = _fetch_live_deck(seed.curiosa_url)
            if fresh_data:
                live_details = _get_card_details(
                    fresh_data.get("spellbook", []),
                    fresh_data.get("atlas", []),
                )
                if live_details:
                    detail_source = live_details
                live_sideboard = _get_card_details(fresh_data.get("sideboard", []))
                if live_sideboard:
                    sideboard_source = live_sideboard

        seed_cards = [{"name": c["name"], "qty": c["qty"]} for c in detail_source]
        seed_spellbook = [
            _enrich_card({
                "name": c["name"],
                "qty": c["qty"],
                "type": c["type"],
                "threshold": c["threshold"],
                "image": resolve_card_image(c["name"]),
            })
            for c in detail_source
        ]
        seed_sideboard = [
            _enrich_card({
                "name": c["name"],
                "qty": c["qty"],
                "type": c["type"],
                "threshold": c["threshold"],
                "image": resolve_card_image(c["name"]),
            })
            for c in sideboard_source
        ]

        return jsonify({
            "seed": {
                "deck_id": seed.deck_id,
                "deck_name": seed.deck_name,
                "avatar_name": seed.avatar_name,
                "player_name": seed.player_name,
                "event_name": seed.event_name,
                "card_count": seed.card_count,
                "curiosa_url": seed.curiosa_url,
                "event_url": _event_url_for(seed.curiosa_url, seed.event_name),
                "event_deck_url": _event_deck_url(seed.curiosa_url, seed.event_name, seed.deck_id),
                "primer": seed.primer or "",
            },
            "seed_cards": seed_cards,
            "seed_spellbook": seed_spellbook,
            "seed_sideboard": seed_sideboard,
            "event_decks": _event_top_decks(seed.event_name),
        })
    except Exception as e:
        logger.exception("Error in get_deck_info for %s: %s", deck_id, e)
        return jsonify({"error": "Failed to load deck info"}), 500


def _event_url_for(curiosa_url: str, event_folder: str) -> str:
    """The sorcerytcg.com event page for a saved event deck with no deck page.

    Decks built from an event's frozen list have no sorcerytcg.com deck link,
    so the deck page points at the public event instead. Only event decks
    (public Top 8 imports) ever have an event folder, never ranked decks.
    """
    if curiosa_url or not event_folder:
        return ""
    try:
        return EventRepository().get_event_url(event_folder)
    except Exception:
        return ""


def _event_deck_url(curiosa_url: str, event_folder: str, deck_id: str) -> str:
    """The player's deck on the sorcerytcg.com event page, for decks built
    from an event's frozen list.

    Those decks are keyed by the player's registration id, which is the id
    the event page takes as ?player=.
    """
    event_url = _event_url_for(curiosa_url, event_folder)
    if not event_url or not deck_id:
        return ""
    base = event_url.split("?", 1)[0].split("#", 1)[0].rstrip("/")
    return f"{base}?{urllib.parse.urlencode({'player': deck_id})}"


def _event_top_decks(event_folder: str) -> list[dict]:
    """The event's public Top 8 in finishing order, so a deck page can link on
    to the next deck. Empty for decks that don't come from an event."""
    if not event_folder:
        return []
    try:
        decks = EventRepository().get_event_decks(event_folder)
    except Exception:
        logger.warning("Could not list decks for event %s", event_folder, exc_info=True)
        return []
    return [
        {"deck_id": d["deck_id"], "avatar_name": d["avatar"], "player_name": d["player"], "place": place}
        for place, d in enumerate((decks or {}).get("top8_decks", []), start=1)
        if d["deck_id"]
    ]


def _fetch_curiosa_deck_info(deck_id: str):
    """Deck info for non-seed decks (e.g. top cut decks linked from an event).

    A deck saved in an event file is served from that saved copy; only a deck
    we don't have is fetched from Curiosa.
    """
    curiosa_url = f"https://sorcerytcg.com/decks/{deck_id}"
    event_name = ""
    try:
        saved = DeckRecRepository().find_event_deck(deck_id)
        if saved:
            fresh_data, event_name = saved
            curiosa_url = DeckRecRepository().deck_url(fresh_data)
        else:
            fresh_data = _fetch_live_deck(curiosa_url)
        if not fresh_data:
            return jsonify({"error": f"Deck '{deck_id}' not found on Curiosa"}), 404

        deck_name = fresh_data.get("name", "Unnamed Deck")
        username = fresh_data.get("username", "Unknown")
        avatar_list = fresh_data.get("avatar", [])
        avatar_name = avatar_list[0].get("name", "Unknown") if avatar_list else "Unknown"

        detail_source = _get_card_details(
            fresh_data.get("spellbook", []),
            fresh_data.get("atlas", []),
        )
        sideboard_source = _get_card_details(fresh_data.get("sideboard", []))

        seed_cards = [{"name": c["name"], "qty": c["qty"]} for c in detail_source]
        seed_spellbook = [
            _enrich_card({
                "name": c["name"],
                "qty": c["qty"],
                "type": c["type"],
                "threshold": c["threshold"],
                "image": resolve_card_image(c["name"]),
            })
            for c in detail_source
        ]
        seed_sideboard = [
            _enrich_card({
                "name": c["name"],
                "qty": c["qty"],
                "type": c["type"],
                "threshold": c["threshold"],
                "image": resolve_card_image(c["name"]),
            })
            for c in sideboard_source
        ]

        return jsonify({
            "seed": {
                "deck_id": deck_id,
                "deck_name": deck_name,
                "avatar_name": avatar_name,
                "player_name": username,
                "event_name": event_name,
                "card_count": sum(c["qty"] for c in detail_source),
                "curiosa_url": curiosa_url,
                "event_url": _event_url_for(curiosa_url, event_name),
                "event_deck_url": _event_deck_url(curiosa_url, event_name, deck_id),
                "primer": "",
            },
            "seed_cards": seed_cards,
            "seed_spellbook": seed_spellbook,
            "seed_sideboard": seed_sideboard,
            "event_decks": _event_top_decks(event_name),
        })
    except Exception as e:
        logger.warning("Could not fetch Curiosa deck %s: %s", deck_id, e)
        return jsonify({"error": f"Deck '{deck_id}' not found"}), 404


def _archetype_for(corpus: "DeckCorpus", seed: DeckRecord) -> dict:
    """Community builds like seed: card tiers, win rate and similar Top 8 decks."""
    # Use inclusive matching so admin picks and tournament seeds are treated
    # identically — show all community decks above the threshold, not just
    # those whose single best-match seed happens to be this one.
    scored_members = similar_members(
        seed, corpus.community, corpus.community_index, corpus.community_lengths
    )
    members = [deck for deck, _score in scored_members]
    tiers = aggregate_archetype(members)
    avg_sim = (
        round(sum(score for _deck, score in scored_members) / len(scored_members), 4)
        if scored_members
        else 0.0
    )
    win_data = corpus.repo.compute_cluster_win_rate(seed, corpus.outcomes)

    # Find similar tournament seed decks (>= 60% Jaccard similarity)
    SIMILAR_SEED_THRESHOLD = 0.6
    similar_seeds = []
    for other in corpus.seeds:
        if other.deck_id == seed.deck_id:
            continue
        score = jaccard(seed.card_names, other.card_names)
        if score >= SIMILAR_SEED_THRESHOLD:
            similar_seeds.append({
                "deck_id": other.deck_id,
                "deck_name": other.deck_name,
                "avatar_name": other.avatar_name,
                "player_name": other.player_name,
                "event_name": other.event_name,
                "similarity": round(score, 3),
            })
    similar_seeds.sort(key=lambda x: x["similarity"], reverse=True)

    return {
        "cluster_size": len(members),
        "avg_similarity": avg_sim,
        "wins": win_data["wins"],
        "losses": win_data["losses"],
        "win_rate": win_data["win_rate"],
        "core_cards": _attach_images(tiers["core"]),
        "common_cards": _attach_images(tiers["common"]),
        "tech_cards": _attach_images(tiers["tech"]),
        "fringe_cards": _attach_images(tiers["fringe"]),
        "similar_seeds": similar_seeds,
    }


def _with_catalog_fields(cards: list) -> list:
    """Fill each card's type and cost from our card catalog.

    Four Cores sends only names and counts; the deck page groups by type and
    draws the mana curve from cost, the way Top 8 decks carry them.
    """
    from routes.api.deck_builder import _get_card_metadata as builder_metadata

    meta = builder_metadata()
    out = []
    for card in cards or []:
        if not isinstance(card, dict) or not card.get("name"):
            continue
        info = meta.get(normalize_card_name(card["name"]).replace("_", ""), {})
        filled = dict(card)
        if not filled.get("type"):
            filled["type"] = info.get("type") or ""
        if filled.get("cost") is None and filled.get("threshold") is None:
            filled["cost"] = info.get("cost") or 0
        out.append(filled)
    return out


def deck_page_for_cards(deck_id: str, deck_name: str, avatar_name: str, player_name: str,
                        spellbook: list, atlas: list, sideboard: list, with_archetype: bool) -> dict:
    """The Deck Rec page's data for a deck we hold as a plain card list (not a Top 8 seed).

    Used for players' own Four Cores decks shown on their profile. Each list
    is [{name, qty}]; the archetype (community card tiers, similar Top 8 decks)
    is worked out from the cards the same way as for a seed deck.
    """
    spellbook, atlas, sideboard = (_with_catalog_fields(cards) for cards in (spellbook, atlas, sideboard))
    detail_source = _get_card_details(spellbook, atlas)
    sideboard_source = _get_card_details(sideboard)

    def rich(cards):
        return [
            _enrich_card({
                "name": c["name"], "qty": c["qty"], "type": c["type"],
                "threshold": c["threshold"], "image": resolve_card_image(c["name"]),
            })
            for c in cards
        ]

    out = {
        "seed": {
            "deck_id": deck_id,
            "deck_name": deck_name,
            "avatar_name": avatar_name or "Unknown",
            "player_name": player_name or "",
            "event_name": "",
            "card_count": sum(c["qty"] for c in detail_source),
            "curiosa_url": "",
            "event_url": "",
            "event_deck_url": "",
            "primer": "",
        },
        "seed_cards": [{"name": c["name"], "qty": c["qty"]} for c in detail_source],
        "seed_spellbook": rich(detail_source),
        "seed_sideboard": rich(sideboard_source),
    }
    if with_archetype:
        card_names = frozenset(
            str(c.get("name")).strip().lower() for c in spellbook if isinstance(c, dict) and c.get("name"))
        seed = DeckRecord(
            deck_id=f"fourcores:{deck_id}", deck_name=deck_name, avatar_name=avatar_name or "Unknown",
            player_name=player_name or "", event_name="", is_seed=False, card_names=card_names,
            card_count=len(card_names), curiosa_url="",
        )
        out.update(_archetype_for(_load_and_cluster(), seed))
    return out


_DECK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


@deck_rec_bp.route("/<deck_id>/view", methods=["POST"])
def record_deck_view(deck_id: str):
    """Count a visit to a deck rec page (once per visitor per day, bots skipped).

    Returns {"views": all-time views} so the page can show its count. The page
    sends the deck name it shows; it is kept only for decks that are not seeds
    (event decks), so the admin View Counts page can name them.
    """
    if not _DECK_ID_RE.match(deck_id or ""):
        return jsonify({"views": 0})
    repo = ItemViewsRepository()
    key = current_visitor_key()
    if key:
        label = None
        try:
            _repo, seeds = _load_seeds()
            is_seed = any(d.deck_id == deck_id for d in seeds)
        except Exception:
            is_seed = False
        if not is_seed:
            data = request.get_json(silent=True) or {}
            label = " ".join(str(data.get("name") or "").split())[:120] or None
        repo.record("deck_rec", deck_id, key, label=label)
    return jsonify({"views": repo.total("deck_rec", deck_id)})


@deck_rec_bp.route("/<deck_id>/recommendations")
def get_recommendations(deck_id: str):
    """Return aggregated archetype recommendation for a top-8 seed deck."""
    try:
        corpus = _load_and_cluster()
        seeds = corpus.seeds

        # Find the seed
        seed = next((s for s in seeds if s.deck_id == deck_id), None)
        if seed is None:
            # Non-seed deck (e.g. event page link) — no recommendations available
            return jsonify({"tiers": [], "avg_similarity": 0, "similar_seeds": [], "cluster_size": 0})

        archetype = _archetype_for(corpus, seed)

        # For admin/staff decks (or any seed missing card details), fetch live from Curiosa
        detail_source = seed.card_details
        if (seed.is_admin_rec or not detail_source) and seed.curiosa_url:
            fresh_data = _fetch_live_deck(seed.curiosa_url)
            if fresh_data:
                live_details = _get_card_details(
                    fresh_data.get("spellbook", []),
                    fresh_data.get("atlas", []),
                )
                if live_details:
                    detail_source = live_details

        # seed_cards: flat list for TCGPlayer buy link (spellbook + atlas)
        seed_cards = [
            {"name": c["name"], "qty": c["qty"]}
            for c in detail_source
        ]

        # seed_spellbook: rich list for deck contents display
        seed_spellbook = [
            _enrich_card({
                "name": c["name"],
                "qty": c["qty"],
                "type": c["type"],
                "threshold": c["threshold"],
                "image": resolve_card_image(c["name"]),
            })
            for c in detail_source
        ]

        return jsonify(
            {
                "seed": {
                    "deck_id": seed.deck_id,
                    "deck_name": seed.deck_name,
                    "avatar_name": seed.avatar_name,
                    "player_name": seed.player_name,
                    "event_name": seed.event_name,
                    "card_count": seed.card_count,
                    "curiosa_url": seed.curiosa_url,
                    "primer": seed.primer or "",
                },
                "seed_cards": seed_cards,
                "seed_spellbook": seed_spellbook,
                **archetype,
            }
        )

    except Exception as e:
        logger.exception("Error in get_recommendations for %s: %s", deck_id, e)
        return jsonify({"error": "Failed to compute recommendations"}), 500


# ---------------------------------------------------------------------------
# "Try this Deck" — open a Play Sorcery Online table with the deck preloaded
# ---------------------------------------------------------------------------

_DECK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")


def _client_key() -> str:
    """Identify the caller for throttling — session first, then client IP."""
    user_id = session.get("user_id")
    if user_id:
        return f"user:{user_id}"
    ip = (
        request.headers.get("CF-Connecting-IP")
        or request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        or request.remote_addr
        or "unknown"
    )
    return f"ip:{ip}"


def _resolve_deck_url(deck_id: str) -> tuple[str | None, str]:
    """Return (curiosa_url, deck_name) for a deck-rec deck, or (None, "") if unusable.

    Seeds carry their own Curiosa URL. Decks linked from the event pages aren't
    seeds, so they get the canonical Curiosa URL for their id — the same
    fallback `get_deck_info` uses.
    """
    repo, seeds = _load_seeds()
    seed = next((d for d in seeds if d.deck_id == deck_id), None)

    if seed is not None:
        if seed.deck_id in repo.get_hidden_deck_ids() and not is_admin():
            return None, ""
        if not seed.curiosa_url and not getattr(seed, "is_admin_rec", False):
            # Frozen event list: no deck page Play Sorcery Online could load
            return None, ""
        return seed.curiosa_url or f"https://sorcerytcg.com/decks/{deck_id}", seed.deck_name or ""
    saved = repo.find_event_deck(deck_id)
    if saved:
        url = repo.deck_url(saved[0])
        return (url or None), (saved[0].get("name") or "")
    return f"https://sorcerytcg.com/decks/{deck_id}", ""


@deck_rec_bp.route("/<deck_id>/pso-table", methods=["POST"])
def create_pso_table(deck_id: str):
    """Provision a Play Sorcery Online table with this deck already loaded.

    Same provisioning the LFG queue uses when it pairs two players, except the
    second seat is left open — the visitor gets the deck, and `invite_url` is
    the link an opponent can join on.
    """
    if not _DECK_ID_RE.match(deck_id or ""):
        return jsonify({"error": "Invalid deck id"}), 400
    if not is_configured():
        return jsonify({"error": "Play Sorcery Online is not connected right now."}), 503

    try:
        deck_url, deck_name = _resolve_deck_url(deck_id)
    except Exception as e:
        logger.exception("Error resolving deck %s for Play Sorcery Online: %s", deck_id, e)
        return jsonify({"error": "Failed to load that deck"}), 500
    if not deck_url:
        return jsonify({"error": "Deck not found"}), 404

    client_key = _client_key()
    wait_seconds = claim_slot(client_key)
    if wait_seconds:
        return jsonify({
            "error": "Give it a few seconds before opening another table.",
            "retry_after": wait_seconds,
        }), 429

    # Only Discord sessions carry an id Play Sorcery Online recognises; Google
    # logins (prefixed "google_") and anonymous visitors get a generated seat id.
    user_id = str(session.get("user_id") or "")
    display_name = session.get("username") or "Summit Player"
    try:
        table = provision_deck_table(
            deck_url,
            display_name=display_name,
            player_id=user_id if user_id.isdigit() else None,
        )
    except TableUnavailable as e:
        release_slot(client_key)
        return jsonify({"error": str(e)}), 502
    except Exception as e:
        release_slot(client_key)
        logger.exception("Unexpected Play Sorcery Online failure for %s: %s", deck_id, e)
        return jsonify({"error": "Could not open a Play Sorcery Online table."}), 502

    logger.info("Opened Play Sorcery Online table for deck %s (%s)", deck_id, deck_name)
    return jsonify({
        "game_url": table.game_url,
        "invite_url": table.invite_url,
        "deck_name": deck_name,
    })


@deck_rec_bp.route("/admin/add-deck", methods=["POST"])
@require_admin
def admin_add_deck():
    """Add an admin-recommended deck by Curiosa URL. Admin only."""
    try:
        data = request.get_json(force=True, silent=True) or {}
        curiosa_url = (data.get("curiosa_url") or "").strip()
        if not curiosa_url:
            return jsonify({"error": "curiosa_url is required"}), 400

        primer = (data.get("primer") or "").strip()
        raw_stars = data.get("stars")
        stars = int(raw_stars) if raw_stars in (1, 2, 3, "1", "2", "3") else None

        svc = CuriosaService()
        deck_id = svc.get_deck_id_from_url(curiosa_url)
        if not deck_id:
            return jsonify({"error": "Could not extract deck ID from URL"}), 400

        json_deck_data = svc.fetch_deck_data(curiosa_url)
        deck_data = deck_store.loads(json_deck_data) if json_deck_data not in ("{}", "") else {}

        deck_name = deck_data.get("name", "") or ""
        avatar_name = (deck_data.get("avatar") or [{}])[0].get("name", "") or ""
        added_by = session.get("username") or str(session.get("user_id", "admin"))

        repo = DeckRecRepository()
        repo.save_admin_deck(
            deck_id=deck_id,
            curiosa_url=curiosa_url,
            deck_name=deck_name,
            avatar_name=avatar_name,
            json_deck_data=json_deck_data,
            added_by=added_by,
            primer=primer,
            stars=stars,
        )

        # Invalidate caches so new deck renders correctly
        reset_card_image_cache()
        _invalidate_cluster_cache()

        return jsonify({
            "ok": True,
            "deck_id": deck_id,
            "deck_name": deck_name,
            "avatar_name": avatar_name,
        })

    except Exception as e:
        logger.exception("Error in admin_add_deck: %s", e)
        return jsonify({"error": "Failed to add deck"}), 500


@deck_rec_bp.route("/admin/update-deck/<deck_id>", methods=["PATCH"])
@require_admin
def admin_update_deck(deck_id: str):
    """Update primer and stars for an existing admin deck. Admin only."""
    try:
        data = request.get_json(force=True, silent=True) or {}
        primer = (data.get("primer") or "").strip()
        raw_stars = data.get("stars")
        stars = int(raw_stars) if raw_stars in (1, 2, 3, "1", "2", "3") else None

        repo = DeckRecRepository()
        updated = repo.update_admin_deck_meta(deck_id, primer, stars)
        if not updated:
            return jsonify({"error": "Deck not found"}), 404
        _invalidate_cluster_cache()
        return jsonify({"ok": True})
    except Exception as e:
        logger.exception("Error in admin_update_deck for %s: %s", deck_id, e)
        return jsonify({"error": "Failed to update deck"}), 500


@deck_rec_bp.route("/admin/remove-deck/<deck_id>", methods=["DELETE"])
@require_admin
def admin_remove_deck(deck_id: str):
    """Remove an admin-recommended deck. Admin only."""
    try:
        repo = DeckRecRepository()
        deleted = repo.delete_admin_deck(deck_id)
        if not deleted:
            return jsonify({"error": "Deck not found"}), 404
        _invalidate_cluster_cache()
        return jsonify({"ok": True})
    except Exception as e:
        logger.exception("Error in admin_remove_deck for %s: %s", deck_id, e)
        return jsonify({"error": "Failed to remove deck"}), 500


@deck_rec_bp.route("/admin/reorder", methods=["POST"])
@require_admin
def admin_reorder_decks():
    """Save the Staff Pick order, or {"reset": true} to go back to newest first. Admin only."""
    try:
        data = request.get_json(force=True, silent=True) or {}
        repo = DeckRecRepository()
        if data.get("reset"):
            repo.clear_admin_deck_order()
            return jsonify({"ok": True})
        deck_ids = data.get("deck_ids")
        if not isinstance(deck_ids, list) or not all(isinstance(d, str) for d in deck_ids):
            return jsonify({"error": "deck_ids must be a list"}), 400
        if not repo.set_admin_deck_order(deck_ids):
            # Someone added or removed a deck meanwhile; the page reloads the list
            return jsonify({"error": "The staff pick list changed. Reload and try again."}), 409
        return jsonify({"ok": True})
    except Exception as e:
        logger.exception("Error in admin_reorder_decks: %s", e)
        return jsonify({"error": "Failed to save the order"}), 500


@deck_rec_bp.route("/admin/hide-deck/<deck_id>", methods=["POST"])
@require_admin
def admin_hide_deck(deck_id: str):
    """Hide a deck from the public listing. Admin only."""
    try:
        hidden_by = session.get("username") or str(session.get("user_id", "admin"))
        repo = DeckRecRepository()
        repo.hide_deck(deck_id, hidden_by)
        return jsonify({"ok": True})
    except Exception as e:
        logger.exception("Error in admin_hide_deck for %s: %s", deck_id, e)
        return jsonify({"error": "Failed to hide deck"}), 500


@deck_rec_bp.route("/admin/unhide-deck/<deck_id>", methods=["POST"])
@require_admin
def admin_unhide_deck(deck_id: str):
    """Unhide a previously hidden deck. Admin only."""
    try:
        repo = DeckRecRepository()
        repo.unhide_deck(deck_id)
        return jsonify({"ok": True})
    except Exception as e:
        logger.exception("Error in admin_unhide_deck for %s: %s", deck_id, e)
        return jsonify({"error": "Failed to unhide deck"}), 500
