"""Find a player who plays like a description.

"I'm looking for a player who plays aggro Water flyers" or "someone who plays
Pathfinder with Pudge Butcher". Claude reads the question into the same typed
spec the deck finder uses (Avatars, elements, styles, keywords, cards), then
players are scored from what is already public on their profiles:

* Avatars they play, only if their Avatars section is public (hidden Avatars
  never count), and the Avatar of a featured deck they chose.
* A playstyle worked out from their public Card Stats (how often they play
  each card), and from a featured deck they chose.

Ranked deck lists are never read or shown; only these aggregate counts.
"""

from __future__ import annotations

import logging
import re
import threading

import numpy as np
from types import SimpleNamespace

from services.deck_finder import (
    ELEMENTS, DeckFinder, DeckProfile, _words, build_profile, get_finder, safe_player_name,
)
from services.player_affinity import get_affinity

logger = logging.getLogger(__name__)

STYLE_LABEL = {"aggro": "Fast, low curve", "midrange": "Midrange", "control": "Control",
               "big": "Big late game", "swarm": "Lots of minions", "spells": "Spell heavy",
               "burn": "Burn", "removal": "Lots of removal", "draw": "Card draw",
               "artifacts": "Artifacts", "auras": "Auras", "undead": "Undead"}
# How strongly a profile leans into each style, from its features. Players are
# ranked against each other on these, so "a player who plays control" always
# finds the most controlling players even if none pass the deck finder's
# yes/no "control" label.
STYLE_STRENGTH = {
    "aggro": lambda f: f["cheap"] + (3.5 - f["avg_cost"]) / 2,
    "midrange": lambda f: -abs(f["avg_cost"] - 3.2) - abs(f["minion"] - 0.55),
    "control": lambda f: 2 * f["removal"] + (f["avg_cost"] - 3.0) / 2 + (1 - f["minion"]) / 2,
    "big": lambda f: f["big"] + (f["avg_cost"] - 3.0) / 3,
    "swarm": lambda f: f["minion"] + f["cheap"] / 2,
    "spells": lambda f: f["magic"],
    "burn": lambda f: f["burn"],
    "removal": lambda f: f["removal"],
    "draw": lambda f: f["draw"],
    "artifacts": lambda f: f["artifact"],
    "auras": lambda f: f["aura"],
    "undead": lambda f: f["undead"],
}
# Words that only frame the question ("I want to find a player who plays ...").
FILLER = frozenset(
    "a an any best find finding for i im i'm is looking me my of player players please "
    "search searching show someone somebody that the to want wants went who whom plays "
    "playing play people anyone with".split()
)
HINT = ("Describe how they play: an Avatar, elements, cards or a style, like "
        "\"a player who plays control\" or \"someone who plays Pathfinder\". Or type a player's name.")
MIN_PLAY_RATE = 0.1  # a card counts toward a playstyle if played in 10%+ of their games


def card_profile(pl: dict, facts: dict) -> DeckProfile | None:
    """A playstyle profile from how often a player plays each card (public Card Stats)."""
    total = pl.get("card_games") or 0
    if not total or not pl.get("cards"):
        return None
    details, el_weight = [], dict.fromkeys(ELEMENTS, 0.0)
    for name, games in pl["cards"].items():
        rate = games / total
        if rate < MIN_PLAY_RATE:
            continue
        qty = max(1, min(4, round(rate * 4)))
        f = facts.get(name.casefold())
        details.append({"name": name, "qty": qty, "type": f.card_type if f else "", "threshold": 0})
        if f and f.card_type not in ("Avatar",):
            for e in ELEMENTS:
                if re.search(rf"\b{e}\b", f.elements or "", re.I):
                    el_weight[e] += qty
    if not details:
        return None
    el_total = sum(el_weight.values()) or 1
    elements = frozenset(e for e, w in el_weight.items() if w / el_total >= 0.2)
    avatars = pl.get("avatars") or {}
    top_avatar = max(avatars, key=avatars.get) if avatars else (pl.get("featured_avatar") or "")
    deck = SimpleNamespace(
        deck_id=f"player-{pl['user_id']}", deck_name="", avatar_name=top_avatar,
        player_name=pl.get("display_name") or "", event_name="", elements=elements,
        is_admin_rec=False, card_details=details,
        card_quantities_display={d["name"]: d["qty"] for d in details},
        card_names=frozenset(d["name"].casefold() for d in details),
    )
    return build_profile(deck, facts)


class PlayerFinder:
    def __init__(self, finder: DeckFinder | None = None, affinity=None, name_lookup=None):
        self._finder = finder
        self._affinity = affinity
        self._name_lookup = name_lookup
        self._profiles: dict[str, DeckProfile | None] = {}
        self._built_for = None
        self._rebuild_lock = threading.Lock()

    def _sources(self):
        finder = self._finder or get_finder()
        affinity = self._affinity or get_affinity()
        finder._ensure_index()
        affinity.ensure()
        return finder, affinity

    def _card_profiles(self, finder, affinity) -> dict[str, DeckProfile | None]:
        # Rebuilt only when the affinity data was rebuilt (every 30 minutes).
        # The first build runs here; later ones run in the background and
        # searches keep the previous profiles meanwhile.
        players = affinity.players
        stamp = (id(players), len(players))
        if self._built_for == stamp:
            return self._profiles
        if self._built_for is not None:
            if self._rebuild_lock.acquire(blocking=False):
                def run():
                    try:
                        self._rebuild(finder, players, stamp)
                    except Exception:
                        logger.warning("player finder: profile rebuild failed", exc_info=True)
                    finally:
                        self._rebuild_lock.release()
                threading.Thread(target=run, name="player-finder-profiles", daemon=True).start()
            return self._profiles
        with self._rebuild_lock:
            if self._built_for is None:
                self._rebuild(finder, players, stamp)
        return self._profiles

    def _rebuild(self, finder, players: dict, stamp) -> None:
        facts = finder._facts_loader()
        profiles = {}
        for uid, pl in players.items():
            try:
                profiles[uid] = card_profile(pl, facts)
            except Exception:
                logger.debug("player finder: profile failed for %s", uid, exc_info=True)
                profiles[uid] = None
        # Swap both together so a search never pairs new profiles with an old stamp.
        self._profiles, self._built_for = profiles, stamp

    def search(self, query: str, limit: int = 10) -> dict:
        query = (query or "").strip()[:300]
        empty = {"query": query, "mode": "none", "players": []}
        if len(query) < 3:
            return empty
        finder, affinity = self._sources()
        spec, mode = finder._spec(query)
        named = self._name_matches(query)
        players = affinity.players
        if not players:
            return {**empty, "mode": mode, "understood": spec, "players": named[:limit],
                    "hint": None if named else HINT}
        card_profiles = self._card_profiles(finder, affinity)
        featured = {p.owner_id: p for p in finder._profiles if p.owner_id}
        # Styles are ranked separately (see STYLE_STRENGTH), not as yes/no labels.
        no_avatar = {**spec, "avatars": [], "styles": []}
        style_z = self._style_z(spec["styles"], {uid: card_profiles.get(uid) or featured.get(uid) for uid in players})
        q_words = [w for w in _words(query) if len(w) > 2]
        wanted_avatars = set(spec["avatars"])
        wanted_cards = {c.casefold(): c for c in spec["cards"]}
        has_filters = any(spec[k] for k in ("avatars", "elements", "avoid_elements", "styles", "keywords", "cards"))

        results = []
        for uid, pl in players.items():
            reasons: list[str] = []
            score = 0.0
            # Avatars
            if wanted_avatars:
                hit = False
                for a in sorted(wanted_avatars):
                    games = (pl["avatars"] or {}).get(a, 0)
                    if games:
                        score += 1.5 * min(1.0, games / 10) + 0.5
                        reasons.append(f"{games} games as {a}")
                        hit = True
                    elif pl.get("featured_avatar") == a:
                        score += 1.0
                        reasons.append(f"Featured deck: {a}")
                        hit = True
                if not hit:
                    score -= 1.5
            # Playstyle: Card Stats first, featured deck as backup
            prof = card_profiles.get(uid) or featured.get(uid)
            if prof is not None:
                score += DeckFinder._spec_score(prof, no_avatar)
                for st in spec["styles"]:
                    z = style_z.get(st, {}).get(uid)
                    if z is not None:
                        score += 0.7 * max(-1.0, min(z, 3.0))
                        if z >= 1.0 or st in prof.styles:
                            reasons.append(STYLE_LABEL.get(st, st.title()))
                if mode != "claude" or not has_filters:
                    score += 0.6 * (sum(1 for w in q_words if w in prof.tokens) / max(len(q_words), 1))
                reasons += [e for e in spec["elements"] if e in prof.elements]
                reasons += [f"{k}" for k in spec["keywords"] if prof.keywords.get(k)]
            # Cards they play often (public Card Stats) or in their featured deck
            for key, name in wanted_cards.items():
                games = next((g for c, g in (pl["cards"] or {}).items() if c.casefold() == key), 0)
                if games:
                    score += 0.5 * min(1.0, games / 10)
                    reasons.append(f"Played {name} in {games} games")
                elif prof is not None and key in prof.card_names:
                    reasons.append(f"Plays {name}")
            if score <= 0.4 or not reasons:
                continue
            top = sorted((pl["avatars"] or {}).items(), key=lambda kv: -kv[1])[:3]
            results.append({
                "user_id": uid,
                "display_name": safe_player_name(pl.get("display_name") or f"Player {uid}"),
                "page": f"/player/{uid}",
                "reasons": list(dict.fromkeys(reasons))[:4],
                "avatars": [a for a, _ in top] or ([pl["featured_avatar"]] if pl.get("featured_avatar") else []),
                "elements": list(prof.elements) if prof else [],
                "styles": [STYLE_LABEL[s] for s in (prof.styles if prof else [])][:3],
                "score": round(score, 3),
            })
        results.sort(key=lambda r: -r["score"])
        # Players whose name matches the words go first ("tunkio", "dado").
        named_ids = {n["user_id"] for n in named}
        ranked = named + [r for r in results if r["user_id"] not in named_ids]
        return {"query": query, "mode": mode, "understood": spec, "players": ranked[:limit],
                "hint": None if ranked else HINT}

    @staticmethod
    def _style_z(styles, profiles: dict) -> dict:
        """{style: {uid: z-score}} of how strongly each player leans into the style."""
        out = {}
        for st in styles:
            fn = STYLE_STRENGTH.get(st)
            if not fn:
                continue
            vals = {uid: fn(p.features) for uid, p in profiles.items() if p is not None and p.features}
            if len(vals) < 2:
                continue
            arr = np.array(list(vals.values()), dtype=np.float64)
            mean, std = float(arr.mean()), float(arr.std()) or 1.0
            out[st] = {uid: (v - mean) / std for uid, v in vals.items()}
        return out

    def _name_matches(self, query: str) -> list[dict]:
        """Players whose name matches the question minus filler words."""
        words = [w for w in _words(query) if w not in FILLER]
        if not words or len(words) > 3:
            return []
        text = " ".join(words)
        if len(text) < 3:
            return []
        try:
            lookup = self._name_lookup
            if lookup is None:
                from routes.api.players import find_players as lookup
            found = lookup(text, 5)
        except Exception:
            logger.debug("player finder: name lookup failed", exc_info=True)
            return []
        from services.site_search import match_score
        out = []
        for p in found:
            name = p.get("display_name") or ""
            if match_score(text, name) < 60:
                continue
            out.append({
                "user_id": str(p["user_id"]),
                "display_name": safe_player_name(name),
                "page": f"/player/{p['user_id']}",
                "reasons": ["Name matches"],
                "avatars": [], "elements": [], "styles": [],
                "score": 100.0,
            })
        return out


_player_finder: PlayerFinder | None = None


def get_player_finder() -> PlayerFinder:
    global _player_finder
    if _player_finder is None:
        _player_finder = PlayerFinder()
    return _player_finder
