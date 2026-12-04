"""What each play style means, editable by admins (Admin > Search Styles).

Each style has a plain-words description (given to Claude when it reads a
search, and shown to admins) and card rules used by "Find a card": which card
types count, a cost range, and rules-text words or keywords that make a card
fit. Defaults live here; an admin's edits are saved in
web-app/data/search_history.db and win over them.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time

from services.search_history import HISTORY_PATH

PATH = HISTORY_PATH  # tests point this elsewhere

logger = logging.getLogger(__name__)

CARD_TYPES = ("Minion", "Magic", "Artifact", "Aura", "Site")

# style: description, card types, min/max cost, words (any one in rules text or
# subtypes), keywords (count extra), prefer_attack (score attack vs cost)
DEFAULTS: dict[str, dict] = {
    "aggro": {
        "label": "Aggro",
        "description": "Fast and cheap: low-cost minions that hit hard early, haste (Charge) and flyers, "
                       "and cheap damage to close the game before the opponent sets up.",
        "types": ["Minion", "Magic"], "min_cost": None, "max_cost": 3,
        "words": [], "keywords": ["Charge", "Airborne", "Lethal"], "prefer_attack": True,
    },
    "midrange": {
        "label": "Midrange",
        "description": "Balanced: solid value minions in the middle of the curve that trade well.",
        "types": ["Minion"], "min_cost": 3, "max_cost": 5, "words": [], "keywords": [], "prefer_attack": True,
    },
    "control": {
        "label": "Control",
        "description": "Slow and reactive: removal and answers to the opponent's threats, card advantage, "
                       "and a strong late game.",
        "types": ["Magic", "Artifact", "Aura", "Minion"], "min_cost": None, "max_cost": None,
        "words": ["destroy", "banish", "kill target", "damage to target", "draw", "dispel", "return target"],
        "keywords": ["Ward"], "prefer_attack": False,
    },
    "big": {
        "label": "Big late game",
        "description": "Expensive, powerful threats that take over the late game.",
        "types": ["Minion"], "min_cost": 6, "max_cost": None, "words": [], "keywords": [], "prefer_attack": True,
    },
    "swarm": {
        "label": "Go wide",
        "description": "Many cheap minions on the board at once, or cards that summon several.",
        "types": ["Minion", "Magic", "Aura"], "min_cost": None, "max_cost": 2,
        "words": ["summon", "token", "each ally", "allies"], "keywords": [], "prefer_attack": False,
    },
    "spells": {
        "label": "Spell heavy",
        "description": "Mostly magic spells rather than minions.",
        "types": ["Magic"], "min_cost": None, "max_cost": None, "words": [], "keywords": ["Spellcaster"],
        "prefer_attack": False,
    },
    "burn": {
        "label": "Burn",
        "description": "Direct damage spells that hit minions or the opponent.",
        "types": ["Magic", "Aura", "Artifact"], "min_cost": None, "max_cost": None,
        "words": ["deals", "damage"], "keywords": [], "prefer_attack": False,
    },
    "removal": {
        "label": "Removal",
        "description": "Cards that kill, banish or otherwise remove enemy minions.",
        "types": ["Magic", "Artifact", "Aura", "Minion"], "min_cost": None, "max_cost": None,
        "words": ["destroy target", "banish target", "kill target", "damage to target", "destroy all", "banish all"], "keywords": [], "prefer_attack": False,
    },
    "draw": {
        "label": "Card draw",
        "description": "Cards that draw more cards or give card advantage.",
        "types": ["Magic", "Artifact", "Aura", "Minion"], "min_cost": None, "max_cost": None,
        "words": ["draw"], "keywords": [], "prefer_attack": False,
    },
    "artifacts": {
        "label": "Artifacts",
        "description": "Artifacts: relics, weapons and gear.",
        "types": ["Artifact"], "min_cost": None, "max_cost": None, "words": [], "keywords": [], "prefer_attack": False,
    },
    "auras": {
        "label": "Auras",
        "description": "Auras that change the board around them.",
        "types": ["Aura"], "min_cost": None, "max_cost": None, "words": [], "keywords": [], "prefer_attack": False,
    },
    "undead": {
        "label": "Undead",
        "description": "Undead and skeleton cards and the cards that support them.",
        "types": ["Minion", "Magic", "Aura", "Artifact"], "min_cost": None, "max_cost": None,
        "words": ["undead", "skeleton"], "keywords": [], "prefer_attack": False,
    },
}

_cache: dict | None = None
_cache_at = 0.0
_lock = threading.Lock()
TTL = 60


def _conn():
    PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(PATH), timeout=5)
    conn.execute("CREATE TABLE IF NOT EXISTS style_definitions (style TEXT PRIMARY KEY, data TEXT NOT NULL, "
                 "updated_at REAL NOT NULL, updated_by TEXT)")
    return conn


def _clean(style: str, data: dict) -> dict:
    base = dict(DEFAULTS[style])

    def cost(v):
        try:
            return None if v in (None, "") else max(0, min(int(v), 20))
        except (TypeError, ValueError):
            return None

    def words(v, limit=20):
        if isinstance(v, str):
            v = v.split(",")
        return [str(w).strip()[:40] for w in (v or []) if str(w).strip()][:limit]

    if "description" in data:
        base["description"] = str(data.get("description") or "").strip()[:400] or DEFAULTS[style]["description"]
    if "types" in data:
        base["types"] = [t for t in data.get("types") or [] if t in CARD_TYPES] or DEFAULTS[style]["types"]
    if "min_cost" in data:
        base["min_cost"] = cost(data.get("min_cost"))
    if "max_cost" in data:
        base["max_cost"] = cost(data.get("max_cost"))
    if "words" in data:
        base["words"] = words(data.get("words"))
    if "keywords" in data:
        from services.deck_finder import KEYWORDS
        base["keywords"] = [k for k in words(data.get("keywords")) if k in KEYWORDS]
    if "prefer_attack" in data:
        base["prefer_attack"] = bool(data.get("prefer_attack"))
    return base


def get_definitions() -> dict[str, dict]:
    """Every style's definition: defaults with admin edits on top."""
    global _cache, _cache_at
    if _cache is not None and time.time() - _cache_at < TTL:
        return _cache
    with _lock:
        out = {k: dict(v, edited=False) for k, v in DEFAULTS.items()}
        try:
            conn = _conn()
            try:
                for style, raw, at, by in conn.execute(
                        "SELECT style, data, updated_at, updated_by FROM style_definitions"):
                    if style in DEFAULTS:
                        out[style] = dict(_clean(style, json.loads(raw)), edited=True,
                                          updated_at=at, updated_by=by)
            finally:
                conn.close()
        except (sqlite3.Error, ValueError) as e:
            logger.warning("style definitions: read failed: %s", e)
        _cache, _cache_at = out, time.time()
        return out


def save_definition(style: str, data: dict, by: str | None = None) -> dict:
    global _cache
    if style not in DEFAULTS:
        raise KeyError(style)
    clean = _clean(style, data)
    conn = _conn()
    try:
        conn.execute("INSERT OR REPLACE INTO style_definitions (style, data, updated_at, updated_by) VALUES (?, ?, ?, ?)",
                     (style, json.dumps(clean), time.time(), by))
        conn.commit()
    finally:
        conn.close()
    _cache = None
    return get_definitions()[style]


def reset_definition(style: str) -> dict:
    global _cache
    conn = _conn()
    try:
        conn.execute("DELETE FROM style_definitions WHERE style = ?", (style,))
        conn.commit()
    finally:
        conn.close()
    _cache = None
    return get_definitions()[style]


def prompt_lines() -> str:
    """Style meanings for Claude's instructions."""
    return "; ".join(f"{k} = {v['description']}" for k, v in get_definitions().items())
