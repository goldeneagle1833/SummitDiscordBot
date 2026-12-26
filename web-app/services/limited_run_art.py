"""Pictures for Limited arena runs: the run's Avatar and its background art.

A trophy run card shows its Avatar's art behind it. Spellslinger is the
default Avatar most drafters keep, so its art would repeat on most cards:
for a Spellslinger run the background is the costliest spell in the deck
instead (more copies, then name, break ties).
"""

import json
import logging

from services import deck_store
from utils.card_images import card_image_key, get_card_image_map

logger = logging.getLogger(__name__)

DEFAULT_AVATAR = "spellslinger"
_ELEMENTS = ("Air", "Earth", "Fire", "Water")


def _qty(card: dict) -> int:
    try:
        return int(card.get("quantity") or card.get("qty") or 1)
    except (TypeError, ValueError):
        return 1


def _cost(card: dict) -> float:
    try:
        return float(card.get("cost") or 0)
    except (TypeError, ValueError):
        return 0.0


def _is_site(card: dict) -> bool:
    return "site" in str(card.get("type") or "").lower()


def _avatar(deck: dict) -> str | None:
    avatars = deck.get("avatar") or []
    if isinstance(avatars, dict):
        avatars = [avatars]
    named = [a for a in avatars if isinstance(a, dict) and a.get("name")]
    for a in named:
        if a.get("type") == "Avatar":
            return a["name"]
    return named[0]["name"] if named else None


def _costliest_spell(deck: dict) -> str | None:
    spells = [
        c for c in (deck.get("spellbook") or [])
        if isinstance(c, dict) and c.get("name") and not _is_site(c)
    ]
    if not spells:
        return None
    spells.sort(key=lambda c: (-_cost(c), -_qty(c), c["name"]))
    return spells[0]["name"]


def _elements(deck: dict) -> list[str]:
    found = set()
    for section in ("spellbook", "atlas"):
        for card in deck.get(section) or []:
            if not isinstance(card, dict):
                continue
            for el in str(card.get("elements") or "").split(","):
                el = el.strip()
                if el in _ELEMENTS:
                    found.add(el)
    return [e for e in _ELEMENTS if e in found]


def _image_for(name):
    if not name:
        return None
    try:
        return get_card_image_map().get(card_image_key(name))
    except Exception:  # image folder missing on a dev box
        logger.debug("card image lookup failed", exc_info=True)
        return None


def run_art(deck_json) -> dict:
    """{avatar, avatar_image, art_card, art_image, elements} for one run's deck JSON.

    ``art_card`` is set only when the background is a card rather than the
    Avatar (Spellslinger runs); ``art_image`` is its /card-images/ file.
    ``avatar_image`` is the Avatar's own card picture, the fallback for
    Avatars with no art in /avatar-images (Lavamancer, newer sets).
    Unreadable or missing decks give all-empty values.
    """
    empty = {"avatar": None, "avatar_image": None, "art_card": None, "art_image": None, "elements": []}
    if not deck_json or deck_json in ("{}", ""):
        return empty
    try:
        deck = deck_store.loads(deck_json)
    except (json.JSONDecodeError, TypeError, ValueError):
        return empty
    if not isinstance(deck, dict):
        return empty
    avatar = _avatar(deck)
    art_card = None
    if not avatar or avatar.strip().lower() == DEFAULT_AVATAR:
        art_card = _costliest_spell(deck)
    return {
        "avatar": avatar,
        "avatar_image": _image_for(avatar),
        "art_card": art_card,
        "art_image": _image_for(art_card),
        "elements": _elements(deck),
    }
