"""Find a card: "aggro Fire cards", "cheap flyers", "Water removal".

Uses the deck finder's reading of the question (Claude's strict spec, saved
for good) and scores every card against the style definitions admins can
edit (services.style_definitions). Popularity in public decks (Top 8, staff
picks, featured decks; never ranked decks) breaks ties.
"""

from __future__ import annotations

import logging
import math
import re
import threading

from services.deck_finder import STOP_WORDS, _words, get_finder
from services.style_definitions import get_definitions

logger = logging.getLogger(__name__)

CARD_KINDS = ("Minion", "Magic", "Artifact", "Aura", "Site")

HINT = ("Try a play style, element or ability, like \"cheap aggro Fire minions\", "
        "\"Water removal\" or \"flyers with haste\".")


def _card_elements(raw: str) -> set[str]:
    return {e.strip() for e in (raw or "").split(",") if e.strip() and e.strip() != "None"}


def _clean_rules(text: str) -> str:
    text = re.sub(r"^\s*UPDATED:\s*", "", text or "")
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in re.split(r"[\r\n]+", text)]
    text = " · ".join(ln for ln in lines if ln)
    return text if len(text) <= 180 else text[:177].rstrip() + "..."


def style_fit(card, d: dict) -> tuple[float, str]:
    """How well one card fits one style definition (0 = not at all) and why."""
    if card.card_type not in d.get("types", ()):
        return 0.0, ""
    cost = card.cost if isinstance(card.cost, int) else None
    if d.get("min_cost") is not None and (cost is None or cost < d["min_cost"]):
        return 0.0, ""
    if d.get("max_cost") is not None and (cost is None or cost > d["max_cost"]):
        return 0.0, ""
    rules = (card.rules or "").casefold()
    text = f"{rules} {(card.sub_types or '').casefold()}"
    word_hits = [w for w in d.get("words", []) if w.casefold() in text]
    kw_hits = [k for k in d.get("keywords", []) if re.search(rf"\b{re.escape(k.casefold())}\b", rules)]
    if d.get("words") and not word_hits and not kw_hits:
        return 0.0, ""
    score = 1.0 + 0.4 * min(len(kw_hits), 2) + 0.2 * min(len(word_hits), 2)
    why = [d.get("label", "")]
    if cost is not None:
        why.append(f"{cost} cost")
    if d.get("prefer_attack"):
        attack = card.attack if isinstance(card.attack, int) else None
        if card.card_type == "Minion" and attack is not None and cost is not None:
            score += max(-0.8, min(0.3 * (attack - cost + 1), 1.2))
            why.append(f"{attack} attack")
        elif card.card_type != "Minion":
            score += 0.4 if "damage" in rules else -0.4
    if d.get("max_cost") is not None and cost is not None:
        score += 0.08 * (d["max_cost"] - cost)  # cheaper fits a cheap style better
    if kw_hits:
        why.append(", ".join(kw_hits))
    return score, " · ".join(w for w in why if w)


class CardFinder:
    def __init__(self, finder=None, definitions=None):
        self._finder = finder
        self._definitions = definitions or get_definitions
        self._counts_for = None
        self._counts: dict[str, int] = {}
        self._by_avatar: dict[str, dict[str, int]] = {}
        self._lock = threading.Lock()

    @property
    def finder(self):
        return self._finder or get_finder()

    def _deck_counts(self, profiles) -> None:
        """How many public decks run each card, overall and per Avatar."""
        if self._counts_for is profiles:
            return
        with self._lock:
            if self._counts_for is profiles:
                return
            counts: dict[str, int] = {}
            by_avatar: dict[str, dict[str, int]] = {}
            for p in profiles:
                per = by_avatar.setdefault(p.avatar, {})
                for c in p.card_names:
                    counts[c] = counts.get(c, 0) + 1
                    per[c] = per.get(c, 0) + 1
            self._counts, self._by_avatar, self._counts_for = counts, by_avatar, profiles

    def search(self, query: str, limit: int = 12) -> dict:
        query = (query or "").strip()[:300]
        if len(query) < 3:
            return {"query": query, "mode": "none", "cards": []}
        finder = self.finder
        finder._ensure_index()
        facts = getattr(finder, "_facts", None) or {}
        if not facts:
            return {"query": query, "mode": "none", "cards": []}
        profiles = finder._profiles
        self._deck_counts(profiles)
        spec, mode = finder._spec(query)
        defs = self._definitions()
        styles = [s for s in spec.get("styles", []) if s in defs]
        want = set(spec.get("elements", []))
        avoid = set(spec.get("avoid_elements", []))
        keywords = spec.get("keywords", [])
        named = {c.casefold() for c in spec.get("cards", [])}
        avatars = spec.get("avatars", [])
        kinds = {k for k in CARD_KINDS if re.search(rf"\b{k.casefold()}s?\b", query.casefold())}
        if "spell" in query.casefold() or "spells" in query.casefold():
            kinds.add("Magic")
        if "creature" in query.casefold() or "unit" in query.casefold():
            kinds.add("Minion")
        # Words to look for in names and rules when the question names no style or ability.
        loose = [w for w in _words(query) if len(w) > 3 and w not in STOP_WORDS
                 and w not in {"cards", "card", "find", "cheap", "good", "best"}]
        plain = not (styles or keywords or named or avatars or want or kinds)

        top = max(self._counts.values(), default=1)
        results = []
        seen = set()
        for key, card in facts.items():
            if card.card_type == "Avatar" or card.name in seen:
                continue
            if card.card_type == "Site" and "Site" not in kinds and not any(
                    "Site" in defs[s].get("types", ()) for s in styles):
                continue
            elements = _card_elements(card.elements)
            if elements & avoid:
                continue
            score, reasons, fits = 0.0, [], False
            if key in named:
                score += 6.0
                reasons.append("Named in your search")
                fits = True
            for s in styles:
                fit, why = style_fit(card, defs[s])
                if fit:
                    score += fit
                    reasons.append(why)
                    fits = True
                else:
                    score -= 0.6  # asked for a style the card doesn't have
            rules = (card.rules or "").casefold()
            for kw in keywords:
                if re.search(rf"\b{re.escape(kw.casefold())}\b", rules):
                    score += 1.2
                    reasons.append(kw)
                    fits = True
            if kinds:
                if card.card_type in kinds:
                    score += 0.8
                    fits = fits or not (styles or keywords)
                else:
                    continue
            if want:
                if elements and elements <= want:
                    score += 1.2
                    reasons.append(" / ".join(sorted(elements)))
                    fits = fits or not (styles or keywords or named)
                elif elements & want:
                    score += 0.3
                elif not elements:
                    score -= 0.2  # neutral cards fit any deck, but weren't asked for
                else:
                    continue
            if avatars:
                played = sum(self._by_avatar.get(a, {}).get(key, 0) for a in avatars)
                decks = sum(1 for p in profiles if p.avatar in avatars) or 1
                if played:
                    score += 2.0 * played / decks
                    reasons.append(f"In {played} public {' / '.join(avatars)} deck{'s' if played != 1 else ''}")
                    fits = True
            if plain and loose:
                text = f"{card.name.casefold()} {rules} {(card.sub_types or '').casefold()}"
                hits = sum(1 for w in loose if w in text)
                if hits:
                    score += hits / len(loose)
                    fits = True
            if not fits:
                continue
            count = self._counts.get(key, 0)
            # Popular cards first (Bruce: "no one uses Awakened Mummies"): how well
            # a card fits only counts up to a point, then play in public decks decides.
            pop = math.log1p(count) / math.log1p(top) if top else 0.0
            score = min(score, 4.0) * 0.4 + (6.0 if key in named else 0.0) + 4.0 * pop - (0.0 if count else 1.0)
            seen.add(card.name)
            results.append((score, card, count, reasons))

        results.sort(key=lambda r: (-r[0], -r[2], r[1].name))
        try:
            from utils.card_images import card_image_key, get_card_image_map
            images = get_card_image_map()
        except Exception:
            images, card_image_key = {}, None
        out = []
        for score, card, count, reasons in results[:limit]:
            img = images.get(card_image_key(card.name)) if card_image_key else None
            out.append({
                "name": card.name,
                "type": card.card_type,
                "cost": card.cost,
                "attack": card.attack,
                "elements": sorted(_card_elements(card.elements)),
                "rules": _clean_rules(card.rules),
                "sub_types": card.sub_types or "",
                "decks": count,
                "reasons": [r for r in reasons if r][:4],
                "image_url": f"/card-images/{img}" if img else None,
                "page": f"/card/{card.name}",
                "score": round(score, 3),
            })
        result = {"query": query, "mode": mode, "understood": spec, "cards": out}
        if not out:
            result["hint"] = HINT
        return result


_card_finder: CardFinder | None = None
_card_finder_lock = threading.Lock()


def get_card_finder() -> CardFinder:
    global _card_finder
    if _card_finder is None:
        with _card_finder_lock:
            if _card_finder is None:
                _card_finder = CardFinder()
    return _card_finder
