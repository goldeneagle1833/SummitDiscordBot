"""API routes for the Deck Builder / Visualizer tool.

Endpoints:
  POST /api/deck-builder/fetch  — fetch a deck from Curiosa URL and return enriched card data
  POST /api/deck-builder/from-search — load a deck picked from site search / deck finder
  POST /api/deck-builder/save   — save a deck (auth required)
  PUT  /api/deck-builder/<id>   — update a saved deck (auth required)
  GET  /api/deck-builder/my-decks — list user's saved decks (auth required)
  GET  /api/deck-builder/<id>   — load a saved deck (auth required)
  DELETE /api/deck-builder/<id> — delete a saved deck (auth required)
  POST /api/deck-builder/track  — count a builder action for Admin > Deck Builder Usage
"""

import json
import logging
import re
import time

from flask import Blueprint, jsonify, request, session

from repositories.deck_builder_repo import DeckBuilderRepository
from services.curiosa import CuriosaService
from utils.auth import require_api_key, require_auth
from utils.formatting import normalize_card_name
from repositories.card_catalog import CardCatalogRepository
from utils.card_images import resolve_card_image

logger = logging.getLogger(__name__)

deck_builder_bp = Blueprint("deck_builder", __name__)


# ---------------------------------------------------------------------------
# Usage counts (Admin > Deck Builder Usage). Counts only, never deck lists.
# ---------------------------------------------------------------------------

def _log_usage(event: str, detail: str = "", allowed=None) -> None:
    """Count one builder action for whoever made this request. Never fails the request."""
    try:
        from repositories.builder_usage import BuilderUsageRepository
        from services import builder_usage
        from utils.view_counting import current_visitor_key

        hit = builder_usage.clean_event(event, detail, allowed or builder_usage.SERVER_EVENTS)
        if not hit:
            return
        key = current_visitor_key()
        if not key:
            return
        uid = session.get("user_id")
        BuilderUsageRepository().record(hit[0], key, hit[1], str(uid) if uid is not None else None)
    except Exception:
        logger.debug("deck builder usage log failed for %s", event, exc_info=True)


def _log_save(event: str, data: dict) -> None:
    _log_usage(event, str(data.get("origin") or "other"))
    legal = data.get("legal")
    if isinstance(legal, bool):
        _log_usage("save_legal", "legal" if legal else "not_legal")


@deck_builder_bp.route("/track", methods=["POST"])
def track_usage():
    """Count a builder action the browser saw (Copy to deck builder, Export, Full stats)."""
    from services.builder_usage import CLIENT_EVENTS

    data = request.get_json(silent=True) or {}
    _log_usage(data.get("event"), data.get("detail"), CLIENT_EVENTS)
    return "", 204

# ---------------------------------------------------------------------------
# Card metadata + image lookup (cached at module level)
# ---------------------------------------------------------------------------

_card_metadata: dict[str, dict] | None = None
_all_card_names: list[str] | None = None
_all_cards_enriched: list[dict] | None = None
_cache_time = 0.0
_CACHE_TTL = 3600  # the bot re-syncs card_catalog daily


def _expire_caches() -> None:
    """Drop the card caches once they are older than _CACHE_TTL."""
    global _card_metadata, _all_card_names, _all_cards_enriched, _cache_time
    if time.monotonic() - _cache_time >= _CACHE_TTL:
        _card_metadata = _all_card_names = _all_cards_enriched = None
        _cache_time = time.monotonic()


def _get_card_metadata() -> dict[str, dict]:
    """Return {normalized_name: full metadata} from card_catalog DB."""
    global _card_metadata
    if _card_metadata is not None:
        return _card_metadata

    mapping: dict[str, dict] = {}
    try:
        catalog = CardCatalogRepository()
        all_cards = catalog.get_all_cards_full_json()
        for card in all_cards:
            name = card.get("name", "")
            if not name:
                continue
            key = normalize_card_name(name).replace("_", "")
            guardian = card.get("guardian", {}) or {}
            sets_data = card.get("sets", []) or []

            # Get artist and flavor text from first variant
            artist = ""
            flavor_text = ""
            set_name = ""
            type_text = ""
            if sets_data:
                set_name = sets_data[0].get("name", "")
                variants = sets_data[0].get("variants", [])
                if variants:
                    artist = variants[0].get("artist", "")
                    flavor_text = variants[0].get("flavorText", "")
                    type_text = variants[0].get("typeText", "")

            # Collect all set names
            all_sets = [s.get("name", "") for s in sets_data if s.get("name")]

            thresholds = guardian.get("thresholds", {}) or {}

            mapping[key] = {
                "type": guardian.get("type", ""),
                "rarity": guardian.get("rarity", ""),
                "cost": guardian.get("cost"),
                "attack": guardian.get("attack"),
                "defence": guardian.get("defence"),
                "life": guardian.get("life"),
                "rules_text": guardian.get("rulesText", ""),
                "elements": card.get("elements", "None"),
                "sub_types": card.get("subTypes", ""),
                "thresholds": thresholds,
                "air_threshold": thresholds.get("air", 0),
                "earth_threshold": thresholds.get("earth", 0),
                "fire_threshold": thresholds.get("fire", 0),
                "water_threshold": thresholds.get("water", 0),
                "artist": artist,
                "flavor_text": flavor_text,
                "set": set_name,
                "all_sets": all_sets,
                "type_text": type_text,
            }
    except Exception as e:
        logger.error(f"Failed to load card metadata: {e}")

    _card_metadata = mapping
    return mapping


def _resolve_card_image(card_name: str) -> str | None:
    """Return image filename for a card name, or None."""
    return resolve_card_image(card_name)


def _enrich_card(card: dict) -> dict:
    """Enrich a raw Curiosa card with metadata and image."""
    name = card.get("name", "")
    meta_key = normalize_card_name(name).replace("_", "")
    metadata = _get_card_metadata().get(meta_key, {})

    enriched = {
        "name": name,
        "quantity": card.get("quantity", card.get("qty", 1)),
        "type": metadata.get("type", card.get("type", "")),
        "rarity": metadata.get("rarity", card.get("rarity", "")),
        "cost": metadata.get("cost", card.get("cost", card.get("threshold", 0))),
        "attack": metadata.get("attack"),
        "defence": metadata.get("defence"),
        "life": metadata.get("life"),
        "elements": metadata.get("elements", card.get("elements", "None")),
        "sub_types": metadata.get("sub_types", ""),
        "rules_text": metadata.get("rules_text", ""),
        "artist": metadata.get("artist", ""),
        "flavor_text": metadata.get("flavor_text", ""),
        "set": metadata.get("set", ""),
        "all_sets": metadata.get("all_sets", []),
        "type_text": metadata.get("type_text", ""),
        "thresholds": metadata.get("thresholds", {}),
        "air_threshold": metadata.get("air_threshold", 0),
        "earth_threshold": metadata.get("earth_threshold", 0),
        "fire_threshold": metadata.get("fire_threshold", 0),
        "water_threshold": metadata.get("water_threshold", 0),
        "image": _resolve_card_image(name),
    }
    return enriched


def _enrich_cards(cards: list[dict]) -> list[dict]:
    """Enrich a list of raw Curiosa cards."""
    return [_enrich_card(c) for c in cards]


def _get_all_card_names() -> list[str]:
    """Return sorted list of all card names from card_catalog DB."""
    global _all_card_names
    if _all_card_names is not None:
        return _all_card_names
    try:
        catalog = CardCatalogRepository()
        _all_card_names = catalog.get_all_card_names()
    except Exception as e:
        logger.error(f"Failed to load card names: {e}")
        _all_card_names = []
    return _all_card_names


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------



@deck_builder_bp.route("/all-cards", methods=["GET"])
def all_cards():
    """Return all available cards with enriched metadata. Cached after first call."""
    global _all_cards_enriched
    _expire_caches()
    if _all_cards_enriched is None:
        names = _get_all_card_names()
        _all_cards_enriched = [_enrich_card({"name": n, "quantity": 1}) for n in names]
    return jsonify(_all_cards_enriched)


@deck_builder_bp.route("/fetch", methods=["POST"])
def fetch_deck():
    """Fetch a deck from Curiosa by URL and return enriched card data."""
    data = request.get_json(silent=True) or {}
    deck_url = (data.get("url") or "").strip()

    if not deck_url:
        return jsonify({"error": "Missing deck URL"}), 400

    # Basic validation
    if "curiosa.io" not in deck_url.lower() and "sorcerytcg.com" not in deck_url.lower() and not deck_url.startswith("http"):
        return jsonify({"error": "Invalid deck URL"}), 400

    _expire_caches()
    try:
        service = CuriosaService()
        raw = service.fetch_deck_data(deck_url)
        deck_data = json.loads(raw)

        if not deck_data:
            return jsonify({"error": "Could not fetch deck. Check the URL and try again."}), 404

        # Enrich each section
        avatar = deck_data.get("avatar", [])
        spellbook = deck_data.get("spellbook", [])
        atlas = deck_data.get("atlas", [])
        sideboard = deck_data.get("sideboard", [])

        result = {
            "id": deck_data.get("id", ""),
            "name": deck_data.get("name", "Untitled Deck"),
            "avatar": _enrich_cards(avatar),
            "spellbook": _enrich_cards(spellbook),
            "atlas": _enrich_cards(atlas),
            "sideboard": _enrich_cards(sideboard),
        }

        _log_usage("curiosa_import")
        return jsonify(result)

    except Exception as e:
        logger.error(f"Error fetching deck: {e}")
        return jsonify({"error": "Failed to fetch deck data"}), 500


def _deck_result(raw: dict, source_url: str = "") -> dict:
    """A raw Curiosa-shaped deck (avatar/spellbook/atlas/sideboard) in /fetch's shape."""
    return {
        "id": str(raw.get("id", "")),
        "name": raw.get("name") or "Untitled Deck",
        "avatar": _enrich_cards(raw.get("avatar") or []),
        "spellbook": _enrich_cards(raw.get("spellbook") or []),
        "atlas": _enrich_cards(raw.get("atlas") or []),
        "sideboard": _enrich_cards(raw.get("sideboard") or []),
        "source_url": source_url,
    }


def _featured_deck_raw(bare_user_id: str) -> dict | None:
    """A player's manually featured deck (public on their profile)."""
    from repositories.user_profiles import UserProfileRepository
    repo = UserProfileRepository()
    conn = repo._get_connection()
    try:
        row = conn.execute(
            "SELECT featured_deck_json FROM user_profiles"
            " WHERE user_id IN (?, ?) AND featured_deck_json IS NOT NULL"
            " AND COALESCE(featured_deck_source, 'manual') = 'manual'"
            " ORDER BY CASE WHEN user_id LIKE 'google_%' THEN 1 ELSE 0 END LIMIT 1",
            (bare_user_id, f"google_{bare_user_id}"),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    try:
        raw = json.loads(row[0] or "{}")
    except (json.JSONDecodeError, TypeError):
        return None
    return raw if isinstance(raw, dict) else None


_SEARCH_DECK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


@deck_builder_bp.route("/from-search", methods=["POST"])
def deck_from_search():
    """Load a deck the site search or "plays like" deck finder returned.

    Only the decks those searches can show: public event decks, staff picks and
    players' featured decks. Never ranked match decks.
    """
    data = request.get_json(silent=True) or {}
    deck_id = str(data.get("deck_id") or "").strip()
    if not _SEARCH_DECK_ID_RE.match(deck_id):
        return jsonify({"error": "Missing deck"}), 400
    _expire_caches()
    try:
        if deck_id.startswith("featured-"):
            raw = _featured_deck_raw(deck_id.removeprefix("featured-"))
            if not raw:
                return jsonify({"error": "Deck not found"}), 404
            _log_usage("search_load")
            return jsonify(_deck_result(raw))

        from repositories.deck_rec_repo import DeckRecRepository
        repo = DeckRecRepository()
        # A deck saved in an event file is served from that copy (no network).
        saved = repo.find_event_deck(deck_id)
        if saved:
            raw, _folder = saved
            _log_usage("search_load")
            return jsonify(_deck_result(raw, repo.deck_url(raw)))

        # Staff picks: fetch the current list from its deck link.
        from routes.api.deck_recommendations import _load_seeds
        _r, seeds = _load_seeds()
        seed = next((d for d in seeds if d.deck_id == deck_id), None)
        if seed is None or not seed.curiosa_url:
            return jsonify({"error": "Deck not found"}), 404
        raw = json.loads(CuriosaService().fetch_deck_data(seed.curiosa_url) or "null")
        if not raw:
            return jsonify({"error": "Could not fetch deck"}), 404
        raw.setdefault("name", seed.deck_name)
        _log_usage("search_load")
        return jsonify(_deck_result(raw, seed.curiosa_url))
    except Exception:
        logger.exception("deck builder: from-search failed for %s", deck_id)
        return jsonify({"error": "Failed to load deck"}), 500


# ---------------------------------------------------------------------------
# Saved decks (auth required)
# ---------------------------------------------------------------------------

_repo = DeckBuilderRepository()


@deck_builder_bp.route("/save", methods=["POST"])
@require_auth
def save_deck():
    """Save a new deck for the logged-in user."""
    user_id = str(session["user_id"])
    data = request.get_json(silent=True) or {}

    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Deck name is required"}), 400

    mainboard = data.get("mainboard", [])
    # A new deck from Create deck has a name and an Avatar but no cards yet
    if not mainboard and not data.get("avatar"):
        return jsonify({"error": "Mainboard cannot be empty"}), 400

    deck_id = _repo.save_deck(
        user_id=user_id,
        name=name,
        mainboard=mainboard,
        sideboard=data.get("sideboard", []),
        card_tags=data.get("card_tags", {}),
        avatar=data.get("avatar"),
        source_url=data.get("source_url"),
        is_public=_public_flag(data),
    )
    _log_save("deck_created", data)
    return jsonify({"id": deck_id, "message": "Deck saved"}), 201


def _public_flag(data: dict):
    """is_public from a request body: True / False, or None when not sent."""
    if "is_public" not in data:
        return None
    return bool(data.get("is_public"))


@deck_builder_bp.route("/<deck_id>", methods=["PUT"])
@require_auth
def update_deck(deck_id):
    """Update an existing saved deck."""
    user_id = str(session["user_id"])
    data = request.get_json(silent=True) or {}

    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Deck name is required"}), 400

    updated = _repo.update_deck(
        deck_id=deck_id,
        user_id=user_id,
        name=name,
        mainboard=data.get("mainboard", []),
        sideboard=data.get("sideboard", []),
        card_tags=data.get("card_tags", {}),
        avatar=data.get("avatar"),
        is_public=_public_flag(data),
    )
    if not updated:
        return jsonify({"error": "Deck not found"}), 404
    _log_save("deck_updated", data)
    return jsonify({"message": "Deck updated"})


@deck_builder_bp.route("/<deck_id>/visibility", methods=["PUT"])
@require_auth
def set_deck_visibility(deck_id):
    """Quick Public / Private switch (profile My decks)."""
    data = request.get_json(silent=True) or {}
    if "is_public" not in data:
        return jsonify({"error": "is_public is required"}), 400
    is_public = bool(data.get("is_public"))
    if not _repo.set_public(deck_id, str(session["user_id"]), is_public):
        return jsonify({"error": "Deck not found"}), 404
    _log_usage("made_public" if is_public else "made_private")
    return jsonify({"id": deck_id, "is_public": is_public})


@deck_builder_bp.route("/my-decks", methods=["GET"])
@require_auth
def list_my_decks():
    """List all saved decks for the logged-in user."""
    user_id = str(session["user_id"])
    search = request.args.get("q", "").strip() or None
    decks = _repo.list_decks(user_id, search=search)
    return jsonify(decks)


@deck_builder_bp.route("/<deck_id>", methods=["GET"])
@require_auth
def get_saved_deck(deck_id):
    """Load a saved deck by id (only if owned by user)."""
    user_id = str(session["user_id"])
    deck = _repo.get_deck(deck_id, user_id)
    if not deck:
        return jsonify({"error": "Deck not found"}), 404
    return jsonify(deck)


@deck_builder_bp.route("/<deck_id>", methods=["DELETE"])
@require_auth
def delete_saved_deck(deck_id):
    """Delete a saved deck."""
    user_id = str(session["user_id"])
    deleted = _repo.delete_deck(deck_id, user_id)
    if not deleted:
        return jsonify({"error": "Deck not found"}), 404
    _log_usage("deck_deleted")
    return jsonify({"message": "Deck deleted"})


# ---------------------------------------------------------------------------
# Public decks (profile Decks tab): no login needed, only decks set to Public
# ---------------------------------------------------------------------------

def _viewer_owns(owner_id) -> bool:
    from services.summit_player_numbers import same_player
    viewer = session.get("user_id")
    return viewer is not None and same_player(viewer, owner_id)


@deck_builder_bp.route("/player/<player_id>/public", methods=["GET"])
def player_public_decks(player_id):
    """A player's public deck builder decks (summaries, no card lists)."""
    from services.summit_player_numbers import account_ids
    return jsonify({"decks": _repo.list_public_decks(account_ids(player_id))})


@deck_builder_bp.route("/public-deck/<deck_id>", methods=["GET"])
def public_deck(deck_id):
    """One saved deck: anyone when it is Public, otherwise only its owner."""
    viewer = session.get("user_id")
    deck = _repo.get_any_deck(deck_id, str(viewer) if viewer is not None else None)
    if not deck:
        return jsonify({"error": "Deck not found"}), 404
    owner = deck.pop("user_id", None)
    is_owner = _viewer_owns(owner)
    if not deck.get("is_public") and not is_owner:
        return jsonify({"error": "Deck not found"}), 404
    deck["is_owner"] = is_owner
    from services.summit_player_numbers import bot_player_id
    deck["owner_id"] = bot_player_id(owner)
    deck.pop("card_tags", None)
    return jsonify(deck)


def _is_site(card: dict) -> bool:
    return "site" in str(card.get("type") or "").lower()


def _queue_card(card: dict) -> dict:
    """A saved card in the shape the bot's deck checks read (name, quantity, type, rarity)."""
    full = _enrich_card(card)
    return {k: full.get(k) for k in ("name", "quantity", "type", "rarity", "cost", "elements", "sub_types")}


@deck_builder_bp.route("/link-deck/<deck_id>", methods=["GET"])
@require_api_key
def link_deck(deck_id):
    """A saved Summit deck by its link id, for the Discord bot's queues.

    Same shape as a sorcerytcg.com deck after the bot converts it (avatar,
    spellbook, atlas, sideboard, maybeboard lists), so the queue's avatar,
    points and Dragonlord champion checks read it unchanged. Only the random
    link id finds a deck (never the row number), so having the link is what
    lets a deck join, public or private, like any other deck site's link.
    """
    key = str(deck_id or "").strip()
    if not key or key.isdigit():
        return jsonify({"error": "Deck not found"}), 404
    deck = _repo.get_any_deck(key)
    if not deck:
        return jsonify({"error": "Deck not found"}), 404
    avatar = deck.get("avatar")
    avatar_cards = [_queue_card(avatar if isinstance(avatar, dict) else {"name": avatar})] if avatar else []
    main = [c for c in deck.get("mainboard") or [] if isinstance(c, dict)]
    main = [_queue_card(c) for c in main]
    sideboard = [_queue_card(c) for c in deck.get("sideboard") or [] if isinstance(c, dict)]
    champion = str(avatar.get("champion") or "").strip() if isinstance(avatar, dict) else ""
    from services.summit_player_numbers import bot_player_id

    return jsonify({
        "id": deck.get("id"),
        "name": deck.get("name") or "",
        "owner_id": bot_player_id(deck.get("user_id")),
        "is_public": bool(deck.get("is_public")),
        "avatar": avatar_cards,
        "spellbook": [c for c in main if not _is_site(c)],
        "atlas": [c for c in main if _is_site(c)],
        "sideboard": sideboard,
        # The builder's "Dragonlord's Dragon" pick is set aside, not in the
        # deck, so it rides along here for the Dragonlord champion check
        "maybeboard": [_queue_card({"name": champion, "quantity": 1})]
        if champion and champion.lower() not in {c["name"].lower() for c in sideboard if c.get("name")} else [],
    })
