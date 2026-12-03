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
    def __init__(self, finder: DeckFinder | None = None, affinity=None):
        self._finder = finder
        self._affinity = affinity
        self._profiles: dict[str, DeckProfile | None] = {}
        self._built_for = None

    def _sources(self):
        finder = self._finder or get_finder()
        affinity = self._affinity or get_affinity()
        finder._ensure_index()
        affinity.ensure()
        return finder, affinity

    def _card_profiles(self, finder, affinity) -> dict[str, DeckProfile | None]:
        # Rebuilt only when the affinity data was rebuilt (every 30 minutes).
        stamp = (id(affinity.players), len(affinity.players))
        if self._built_for != stamp:
            facts = finder._facts_loader()
            self._profiles = {}
            for uid, pl in affinity.players.items():
                try:
                    self._profiles[uid] = card_profile(pl, facts)
                except Exception:
                    logger.debug("player finder: profile failed for %s", uid, exc_info=True)
                    self._profiles[uid] = None
            self._built_for = stamp
        return self._profiles

    def search(self, query: str, limit: int = 10) -> dict:
        query = (query or "").strip()[:300]
        empty = {"query": query, "mode": "none", "players": []}
        if len(query) < 3:
            return empty
        finder, affinity = self._sources()
        spec, mode = finder._spec(query)
        players = affinity.players
        if not players:
            return {**empty, "mode": mode, "understood": spec}
        card_profiles = self._card_profiles(finder, affinity)
        featured = {p.owner_id: p for p in finder._profiles if p.owner_id}
        no_avatar = {**spec, "avatars": []}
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
                if mode != "claude" or not has_filters:
                    score += 0.6 * (sum(1 for w in q_words if w in prof.tokens) / max(len(q_words), 1))
                reasons += [STYLE_LABEL[s] for s in spec["styles"] if s in prof.styles]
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
        return {"query": query, "mode": mode, "understood": spec, "players": results[:limit]}


_player_finder: PlayerFinder | None = None


def get_player_finder() -> PlayerFinder:
    global _player_finder
    if _player_finder is None:
        _player_finder = PlayerFinder()
    return _player_finder
