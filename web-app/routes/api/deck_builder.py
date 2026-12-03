"""API routes for the Deck Builder / Visualizer tool.

Endpoints:
  POST /api/deck-builder/fetch  — fetch a deck from Curiosa URL and return enriched card data
  POST /api/deck-builder/save   — save a deck (auth required)
  PUT  /api/deck-builder/<id>   — update a saved deck (auth required)
  GET  /api/deck-builder/my-decks — list user's saved decks (auth required)
  GET  /api/deck-builder/<id>   — load a saved deck (auth required)
  DELETE /api/deck-builder/<id> — delete a saved deck (auth required)

deck_builder pilot (``!pilot_on deck_builder``; site admins always have it):
  GET  /api/deck-builder/pilot          — is the new builder on for this visitor
  POST /api/deck-builder/<id>/share     — turn a saved deck's share link on/off
  GET  /api/deck-builder/shared/<token> — open a shared deck (no login)
  POST /api/deck-builder/suggestions    — cards similar Top 8 decks play
  POST /api/deck-builder/<id>/profile   — show/hide a saved deck on the owner's profile
  GET  /api/deck-builder/player/<id>/decks — a profile's Decks tab
"""

import json
import logging
import time

from flask import Blueprint, jsonify, request, session

from repositories.deck_builder_repo import DeckBuilderRepository
from services.curiosa import CuriosaService
from utils.auth import is_admin, require_auth
from services.pilots import is_pilot_active
from utils.formatting import normalize_card_name
from repositories.card_catalog import CardCatalogRepository
from utils.card_images import resolve_card_image

logger = logging.getLogger(__name__)

deck_builder_bp = Blueprint("deck_builder", __name__)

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
    resp = jsonify(_all_cards_enriched)
    # Same for everyone and only changes when the card list syncs: let the
    # browser keep it for an hour so the Deck Builder opens instantly
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp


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

        return jsonify(result)

    except Exception as e:
        logger.error(f"Error fetching deck: {e}")
        return jsonify({"error": "Failed to fetch deck data"}), 500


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
    if not mainboard:
        return jsonify({"error": "Mainboard cannot be empty"}), 400

    deck_id = _repo.save_deck(
        user_id=user_id,
        name=name,
        mainboard=mainboard,
        sideboard=data.get("sideboard", []),
        card_tags=data.get("card_tags", {}),
        avatar=data.get("avatar"),
        source_url=data.get("source_url"),
    )
    return jsonify({"id": deck_id, "message": "Deck saved"}), 201


@deck_builder_bp.route("/<int:deck_id>", methods=["PUT"])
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
    )
    if not updated:
        return jsonify({"error": "Deck not found"}), 404
    return jsonify({"message": "Deck updated"})


@deck_builder_bp.route("/my-decks", methods=["GET"])
@require_auth
def list_my_decks():
    """List all saved decks for the logged-in user."""
    user_id = str(session["user_id"])
    search = request.args.get("q", "").strip() or None
    decks = _repo.list_decks(user_id, search=search)
    return jsonify(decks)


@deck_builder_bp.route("/<int:deck_id>", methods=["GET"])
@require_auth
def get_saved_deck(deck_id):
    """Load a saved deck by id (only if owned by user)."""
    user_id = str(session["user_id"])
    deck = _repo.get_deck(deck_id, user_id)
    if not deck:
        return jsonify({"error": "Deck not found"}), 404
    return jsonify(deck)


@deck_builder_bp.route("/<int:deck_id>", methods=["DELETE"])
@require_auth
def delete_saved_deck(deck_id):
    """Delete a saved deck."""
    user_id = str(session["user_id"])
    deleted = _repo.delete_deck(deck_id, user_id)
    if not deleted:
        return jsonify({"error": "Deck not found"}), 404
    return jsonify({"message": "Deck deleted"})


# ---------------------------------------------------------------------------
# deck_builder pilot: new builder, share links
# ---------------------------------------------------------------------------

PILOT_NAME = "deck_builder"


def _pilot_on() -> bool:
    """Admins always get the new builder so they can try it before launch."""
    return is_admin() or is_pilot_active(PILOT_NAME)


@deck_builder_bp.route("/pilot", methods=["GET"])
def builder_pilot():
    """Whether this visitor gets the new Deck Builder (else the old Visualizer)."""
    return jsonify({"enabled": _pilot_on()})


@deck_builder_bp.route("/<int:deck_id>/share", methods=["POST"])
@require_auth
def share_deck(deck_id):
    """Turn a saved deck's share link on ({"enabled": true}) or off."""
    if not _pilot_on():
        return jsonify({"error": "Not available"}), 404
    user_id = str(session["user_id"])
    data = request.get_json(silent=True) or {}
    result = _repo.set_share_token(deck_id, user_id, bool(data.get("enabled", True)))
    if result is False:
        return jsonify({"error": "Deck not found"}), 404
    return jsonify({"share_token": result})


@deck_builder_bp.route("/shared/<token>", methods=["GET"])
def get_shared_deck(token):
    """Open a deck someone shared. Only decks whose owner turned sharing on."""
    if not _pilot_on():
        return jsonify({"error": "Not available"}), 404
    deck = _repo.get_shared_deck(token[:64])
    if not deck:
        return jsonify({"error": "This share link is not valid any more."}), 404
    return jsonify(deck)


@deck_builder_bp.route("/suggestions", methods=["POST"])
def deck_suggestions():
    """Cards that similar public Top 8 decks play, for the deck being built.

    Body: {"avatar": "Sparkmage", "cards": ["Blaze", ...], "limit": 24}
    """
    if not _pilot_on():
        return jsonify({"error": "Not available"}), 404
    from services import deck_suggestions as suggestions_service

    data = request.get_json(silent=True) or {}
    avatar = data.get("avatar")
    avatar = avatar.strip()[:80] if isinstance(avatar, str) else None
    cards = [c[:120] for c in (data.get("cards") or []) if isinstance(c, str)][:200]
    limit = data.get("limit", suggestions_service.DEFAULT_LIMIT)
    if not isinstance(limit, int):
        limit = suggestions_service.DEFAULT_LIMIT
    result = suggestions_service.suggest(avatar, cards, limit=limit)
    for row in result["suggestions"]:
        row["image"] = _resolve_card_image(row["name"])
    return jsonify(result)



def _bare_id(value) -> str:
    return str(value or "").removeprefix("google_")


@deck_builder_bp.route("/<int:deck_id>/profile", methods=["POST"])
@require_auth
def show_deck_on_profile(deck_id):
    """Show ({"enabled": true}) or hide a saved deck on the owner's profile."""
    if not _pilot_on():
        return jsonify({"error": "Not available"}), 404
    data = request.get_json(silent=True) or {}
    result = _repo.set_show_on_profile(deck_id, str(session["user_id"]), bool(data.get("enabled", True)))
    if result is False:
        return jsonify({"error": "Deck not found"}), 404
    return jsonify(result)


@deck_builder_bp.route("/player/<player_id>/decks", methods=["GET"])
def player_builder_decks(player_id):
    """A player's Deck Builder decks for their profile's Decks tab.

    The owner sees every deck they saved; visitors only the ones the owner
    chose to show on their profile. These are decks people build here by
    hand, never ranked match decks.
    """
    if not _pilot_on():
        return jsonify({"error": "Not available"}), 404
    bare = _bare_id(player_id)[:64]
    if not bare:
        return jsonify({"decks": [], "is_owner": False})
    is_owner = bool(session.get("user_id")) and _bare_id(session.get("user_id")) == bare
    decks = _repo.list_profile_decks([bare, f"google_{bare}"], include_hidden=is_owner)
    return jsonify({"decks": decks, "is_owner": is_owner})
