"""'Plays like' deck finder: plain-words deck suggestions.

Someone types "aggressive fire deck with lots of flyers" and gets public
decks that play that way. Only public event decks (Top 8 page event files),
staff picks and the featured decks players chose to show on their profiles
are ever suggested -- never ranked decks (DeckRecRepository.load_seed_decks()
leaves match-record decks out).

How it works:
  1. Each deck gets a short written playstyle profile built from its card list
     and the card catalog (curve, minion share, keywords such as Airborne,
     removal, card draw, key cards). Built once per index refresh.
  2. With an OpenAI key, each profile is turned into an embedding (a list of
     numbers) once and cached on disk by its text, so only new decks cost
     anything. A search embeds the typed question (about 20 tokens, a tiny
     fraction of a cent) and ranks decks by cosine similarity.
  3. Without a key, or if the embedding call fails, a keyword match over the
     same profiles answers instead, so the finder never goes dark.
  4. Named Avatars, elements and cards in the question boost matching decks.

Memory stays small: ~800 decks x 512 float32s is under 2 MB.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import threading
import time
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import requests

import webapp_config

logger = logging.getLogger(__name__)

EMBED_MODEL = "text-embedding-3-small"
EMBED_DIMS = 512
EMBED_URL = "https://api.openai.com/v1/embeddings"
EMBED_TIMEOUT = 8
INDEX_TTL_SECONDS = 60 * 60  # rebuild hourly (new events, new staff picks)

_WEB_APP_DIR = Path(__file__).resolve().parent.parent
EMBED_CACHE_PATH = _WEB_APP_DIR / "data" / "deck_finder_embeddings.cache.db"
CARDS_JSON_PATH = _WEB_APP_DIR / "curiosa-io-tools" / "All_Cards_Array.json"

ELEMENTS = ("Air", "Earth", "Fire", "Water")

# Keywords worth describing a deck by, with the words people use for them.
KEYWORDS = {
    "Airborne": ("airborne", "flying", "flyers", "fliers", "flier", "flyer", "evasive"),
    "Burrowing": ("burrowing", "burrow", "underground"),
    "Submerge": ("submerge", "underwater"),
    "Voidwalk": ("voidwalk", "void"),
    "Stealth": ("stealth", "sneaky", "hidden"),
    "Lethal": ("lethal", "deathtouch"),
    "Ranged": ("ranged", "range", "archers"),
    "Charge": ("charge", "haste", "rush"),
    "Spellcaster": ("spellcaster", "spellcasters", "casters"),
    "Ward": ("ward", "protected", "protection"),
    "Genesis": ("genesis", "etb", "enters"),
    "Deathrite": ("deathrite", "death", "dies"),
    "Lance": ("lance", "knights", "cavalry"),
}

# Playstyle tags written into profiles and the words that map to each one.
STYLE_WORDS = {
    "aggro": ("aggro", "aggressive", "fast", "rush", "beatdown", "tempo", "pressure",
              "cheap", "low", "curve", "quick", "speed", "face"),
    "midrange": ("midrange", "mid", "balanced", "value", "fair"),
    "control": ("control", "slow", "controlling", "removal", "grindy", "grind",
                "late", "reactive", "answers", "durdle"),
    "big": ("big", "ramp", "huge", "fatties", "large", "expensive", "dragons", "giants",
            "heavy", "top-end"),
    "swarm": ("swarm", "wide", "go-wide", "tokens", "army", "many", "horde", "minions",
              "creatures", "bodies", "units"),
    "spells": ("spells", "spell", "magic", "spellslinger", "burn", "sorcery", "instants",
               "combo", "few"),
    "burn": ("burn", "damage", "direct", "shock", "fireball", "blast", "reach"),
    "removal": ("removal", "kill", "destroy", "answers", "interaction"),
    "draw": ("draw", "card", "cards", "advantage", "card-draw"),
    "artifacts": ("artifacts", "artifact", "relics", "items", "equipment", "gear"),
    "auras": ("auras", "aura", "enchantments"),
    "undead": ("undead", "skeleton", "skeletons", "zombies", "necro", "necromancy"),
    "sites": ("sites", "lands", "land", "atlas", "terrain"),
}

_EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", re.I)


def safe_player_name(name: str) -> str:
    """A deck owner's name fit to show: never an email address."""
    name = (name or "").strip()
    if not name or _EMAIL_RE.search(name) or name.lower() in ("discord", "google"):
        return "Unknown player"
    return name


_WORD_RE = re.compile(r"[a-z0-9][a-z0-9'\-]*")

STOP_WORDS = frozenset(
    "a an and any but deck decks for from have i in into is it its like lot lots "
    "me more of on or play plays playing please show some something that the "
    "them this to want wants with would you your looking need suggest suggestion".split()
)


def _words(text: str) -> list[str]:
    return _WORD_RE.findall((text or "").casefold())


# --------------------------------------------------------------------------- #
# Card facts                                                                   #
# --------------------------------------------------------------------------- #

@dataclass
class CardFacts:
    name: str
    card_type: str = ""
    cost: int | None = None
    rules: str = ""
    elements: str = ""
    sub_types: str = ""


def _load_card_facts() -> dict[str, CardFacts]:
    """Card type, cost and rules text by lowercased name.

    The card catalog (kept in sync with new sets) wins; the bundled
    All_Cards_Array.json fills anything the catalog lacks, e.g. on a dev box
    with an empty catalog.
    """
    facts: dict[str, CardFacts] = {}
    try:
        with open(CARDS_JSON_PATH, "r", encoding="utf-8") as f:
            for raw in json.load(f):
                g = raw.get("guardian") or {}
                name = (raw.get("name") or "").strip()
                if not name:
                    continue
                facts[name.casefold()] = CardFacts(
                    name=name,
                    card_type=g.get("type") or "",
                    cost=g.get("cost"),
                    rules=g.get("rulesText") or "",
                    elements=raw.get("elements") or "",
                    sub_types=raw.get("subTypes") or "",
                )
    except (OSError, ValueError) as e:
        logger.warning("deck finder: bundled card list unavailable: %s", e)
    try:
        conn = sqlite3.connect(str(webapp_config.ELO_DB_PATH))
        try:
            rows = conn.execute(
                "SELECT name, card_type, cost, rules_text, elements, sub_types FROM card_catalog"
            ).fetchall()
        finally:
            conn.close()
        for name, card_type, cost, rules, elements, sub_types in rows:
            if not name:
                continue
            facts[name.casefold()] = CardFacts(
                name=name, card_type=card_type or "", cost=cost, rules=rules or "",
                elements=elements or "", sub_types=sub_types or "",
            )
    except sqlite3.Error:
        pass
    return facts


# --------------------------------------------------------------------------- #
# Deck profiles                                                                #
# --------------------------------------------------------------------------- #

@dataclass
class DeckProfile:
    deck_id: str
    deck_name: str
    avatar: str
    player: str
    event: str
    elements: list[str]
    staff_pick: bool
    avg_cost: float | None
    styles: list[str]
    keywords: dict[str, int]
    key_cards: list[str]
    card_names: frozenset
    text: str
    highlights: list[str] = field(default_factory=list)
    tokens: frozenset = field(default_factory=frozenset)
    owner_id: str | None = None  # set for a player's featured deck

    @property
    def page(self) -> str:
        if self.owner_id:
            return f"/player/{self.owner_id}"
        return f"/deck-rec/{self.deck_id}"


_REMOVAL_RE = re.compile(r"\b(destroy|kill|banish|deals? \d+ damage to (?:target|a|each|an))", re.I)
_BURN_RE = re.compile(r"\bdeals? (\d+|x) damage\b", re.I)
_DRAW_RE = re.compile(r"\bdraw\b", re.I)


def build_profile(deck, facts: dict[str, CardFacts]) -> DeckProfile | None:
    """A written playstyle profile for one DeckRecord."""
    spell_qty = minion_qty = magic_qty = artifact_qty = aura_qty = 0
    cost_total = cost_n = 0
    big_qty = cheap_qty = 0
    removal = burn = draw = undead = 0
    kw: Counter = Counter()
    weighted: list[tuple[int, str]] = []

    for card in deck.card_details or []:
        name = (card.get("name") or "").strip()
        if not name:
            continue
        qty = int(card.get("qty") or 1)
        f = facts.get(name.casefold())
        ctype = ((f.card_type if f else "") or card.get("type") or "").strip()
        if ctype in ("Site", "Avatar"):
            continue
        spell_qty += qty
        cost = f.cost if f and f.cost is not None else None
        if cost is None:
            try:
                cost = int(card.get("threshold") or 0) or None
            except (TypeError, ValueError):
                cost = None
        if cost is not None:
            cost_total += cost * qty
            cost_n += qty
            if cost >= 6:
                big_qty += qty
            if cost <= 2:
                cheap_qty += qty
        if ctype == "Minion":
            minion_qty += qty
        elif ctype == "Magic":
            magic_qty += qty
        elif ctype == "Artifact":
            artifact_qty += qty
        elif ctype == "Aura":
            aura_qty += qty
        rules = f.rules if f else ""
        for word in KEYWORDS:
            if re.search(rf"\b{word}\b", rules):
                kw[word] += qty
        if ctype != "Minion" and _REMOVAL_RE.search(rules):
            removal += qty
        if ctype == "Magic" and _BURN_RE.search(rules):
            burn += qty
        if _DRAW_RE.search(rules):
            draw += qty
        if f and re.search(r"\b(undead|skeleton)\b", f"{f.sub_types} {rules}", re.I):
            undead += qty
        weighted.append((qty * 10 + (cost or 0), name))

    if spell_qty == 0:
        return None

    avg_cost = round(cost_total / cost_n, 2) if cost_n else None
    minion_share = minion_qty / spell_qty
    styles: list[str] = []
    if avg_cost is not None and avg_cost <= 2.9 and cheap_qty >= spell_qty * 0.35:
        styles.append("aggro")
    elif avg_cost is not None and avg_cost >= 3.7:
        styles.append("control" if removal >= 6 or minion_share < 0.5 else "big")
    else:
        styles.append("midrange")
    if big_qty >= 8 and "big" not in styles:
        styles.append("big")
    if minion_share >= 0.62:
        styles.append("swarm")
    if magic_qty >= spell_qty * 0.38:
        styles.append("spells")
    if burn >= 6:
        styles.append("burn")
    if removal >= 8 and "control" not in styles:
        styles.append("removal")
    if draw >= 6:
        styles.append("draw")
    if artifact_qty >= 8:
        styles.append("artifacts")
    if aura_qty >= 5:
        styles.append("auras")
    if undead >= 8:
        styles.append("undead")

    keywords = {k: v for k, v in kw.most_common() if v >= 4}
    key_cards = [n for _, n in sorted(weighted, reverse=True)[:8]]
    elements = sorted(deck.elements or [])

    style_words = {
        "aggro": "aggressive, fast, low curve, cheap threats that pressure early",
        "midrange": "midrange, balanced curve, solid value threats",
        "control": "control, slow, removal heavy, wins the long game",
        "big": "big threats, ramps into expensive late game minions",
        "swarm": "goes wide with many minions",
        "spells": "spell heavy with lots of magic",
        "burn": "burn, direct damage spells",
        "removal": "plenty of removal and interaction",
        "draw": "card draw and card advantage",
        "artifacts": "artifact focused",
        "auras": "uses auras",
        "undead": "undead and skeleton synergies",
    }
    kw_bits = []
    for k, v in keywords.items():
        alias = KEYWORDS[k][1] if len(KEYWORDS[k]) > 1 else ""
        kw_bits.append(f"{k} ({alias}) x{v}" if alias else f"{k} x{v}")
    text = (
        f"{deck.avatar_name} deck. Elements: {', '.join(elements) or 'none'}. "
        f"Playstyle: {'; '.join(style_words[s] for s in styles)}. "
        f"Average spell cost {avg_cost if avg_cost is not None else 'unknown'}. "
        f"{minion_qty} minions, {magic_qty} magic, {artifact_qty} artifacts, {aura_qty} auras. "
        + (f"Keywords: {', '.join(kw_bits)}. " if kw_bits else "")
        + f"Key cards: {', '.join(key_cards)}."
    )

    highlights = []
    label = {"aggro": "Fast, low curve", "midrange": "Midrange", "control": "Control",
             "big": "Big late game", "swarm": "Lots of minions", "spells": "Spell heavy",
             "burn": "Burn", "removal": "Lots of removal", "draw": "Card draw",
             "artifacts": "Artifacts", "auras": "Auras", "undead": "Undead"}
    highlights += [label[s] for s in styles[:3]]
    highlights += [f"{v} {k}" for k, v in keywords.items() if k != "Genesis"][:2]

    tokens = set(_words(text))
    for s in styles:
        tokens.update(STYLE_WORDS.get(s, ()))
    for k in keywords:
        tokens.update(KEYWORDS[k])
    tokens.update(e.casefold() for e in elements)

    return DeckProfile(
        deck_id=deck.deck_id,
        deck_name=deck.deck_name,
        avatar=deck.avatar_name,
        player=safe_player_name(deck.player_name),
        event=deck.event_name,
        elements=elements,
        staff_pick=bool(getattr(deck, "is_admin_rec", False)),
        avg_cost=avg_cost,
        styles=styles,
        keywords=keywords,
        key_cards=key_cards,
        card_names=frozenset(n.casefold() for n in deck.card_quantities_display or {}) or deck.card_names,
        text=text,
        highlights=highlights,
        tokens=frozenset(tokens),
        owner_id=getattr(deck, "owner_id", None),
    )


def load_featured_decks() -> list:
    """Featured decks players chose for their profile (public there).

    Only decks the player picked themselves ("manual"); the old automatic
    pick is never used. Each links to the player's profile, where the deck is
    shown.
    """
    from repositories.deck_rec_repo import DeckRecRepository
    from repositories.user_profiles import UserProfileRepository
    repo = UserProfileRepository()
    out = []
    try:
        conn = repo._get_connection()
        try:
            rows = conn.execute(
                "SELECT user_id, COALESCE(NULLIF(custom_display_name, ''), display_name),"
                " featured_deck_url, featured_deck_json, featured_deck_source"
                " FROM user_profiles WHERE featured_deck_url IS NOT NULL AND featured_deck_json IS NOT NULL"
                " ORDER BY CASE WHEN user_id LIKE 'google_%' THEN 1 ELSE 0 END"
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return out
    parser = DeckRecRepository()
    seen = set()
    for uid, name, url, raw_json, source in rows:
        if (source or "manual") != "manual":
            continue
        bare = str(uid).removeprefix("google_")
        if bare in seen:
            continue
        seen.add(bare)
        try:
            raw = json.loads(raw_json or "{}")
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(raw, dict):
            continue
        raw = {**raw, "id": f"featured-{bare}", "username": name or "Player"}
        deck = parser._parse_tournament_deck(raw, "Featured deck")
        if deck is None:
            continue
        deck.is_seed = False
        deck.curiosa_url = ""
        deck.owner_id = str(uid)
        out.append(deck)
    return out


# --------------------------------------------------------------------------- #
# Embeddings                                                                   #
# --------------------------------------------------------------------------- #

def _api_key() -> str:
    return getattr(webapp_config, "OPENAI_API_KEY", "") or ""


def _embed(texts: list[str]) -> np.ndarray | None:
    """Embed texts with OpenAI; None on any failure (caller falls back)."""
    key = _api_key()
    if not key or not texts:
        return None
    try:
        resp = requests.post(
            EMBED_URL,
            headers={"Authorization": f"Bearer {key}"},
            json={"model": EMBED_MODEL, "input": texts, "dimensions": EMBED_DIMS},
            timeout=EMBED_TIMEOUT,
        )
        if resp.status_code != 200:
            logger.warning("deck finder: embedding call returned %s", resp.status_code)
            return None
        data = sorted(resp.json()["data"], key=lambda d: d["index"])
        arr = np.asarray([d["embedding"] for d in data], dtype=np.float32)
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return arr / norms
    except (requests.RequestException, KeyError, ValueError) as e:
        logger.warning("deck finder: embedding call failed: %s", e)
        return None


class _EmbeddingCache:
    """Profile embeddings on disk, keyed by a hash of the profile text."""

    def __init__(self, path: Path = EMBED_CACHE_PATH):
        self._path = path

    def _conn(self):
        self._path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._path), timeout=10)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS embeddings (key TEXT PRIMARY KEY, model TEXT, vec BLOB)"
        )
        return conn

    @staticmethod
    def key(text: str) -> str:
        return hashlib.sha1(f"{EMBED_MODEL}:{EMBED_DIMS}:{text}".encode()).hexdigest()

    def get_many(self, keys: list[str]) -> dict[str, np.ndarray]:
        out: dict[str, np.ndarray] = {}
        try:
            conn = self._conn()
            try:
                for i in range(0, len(keys), 500):
                    chunk = keys[i:i + 500]
                    marks = ",".join("?" * len(chunk))
                    for k, vec in conn.execute(
                        f"SELECT key, vec FROM embeddings WHERE key IN ({marks})", chunk
                    ):
                        out[k] = np.frombuffer(vec, dtype=np.float32)
            finally:
                conn.close()
        except sqlite3.Error as e:
            logger.warning("deck finder: embedding cache read failed: %s", e)
        return out

    def put_many(self, items: dict[str, np.ndarray]) -> None:
        if not items:
            return
        try:
            conn = self._conn()
            try:
                conn.executemany(
                    "INSERT OR REPLACE INTO embeddings (key, model, vec) VALUES (?, ?, ?)",
                    [(k, EMBED_MODEL, v.astype(np.float32).tobytes()) for k, v in items.items()],
                )
                conn.commit()
            finally:
                conn.close()
        except sqlite3.Error as e:
            logger.warning("deck finder: embedding cache write failed: %s", e)


# --------------------------------------------------------------------------- #
# Index                                                                        #
# --------------------------------------------------------------------------- #

class DeckFinder:
    def __init__(self, loader=None, facts_loader=None, cache: _EmbeddingCache | None = None):
        self._loader = loader
        self._facts_loader = facts_loader or _load_card_facts
        self._cache = cache or _EmbeddingCache()
        self._lock = threading.Lock()
        self._built_at = 0.0
        self._profiles: list[DeckProfile] = []
        self._matrix: np.ndarray | None = None  # rows align with _profiles
        self._avatars: dict[str, str] = {}
        self._card_names: dict[str, str] = {}
        self._query_cache: OrderedDict[str, np.ndarray] = OrderedDict()
        self._event_names: dict[str, str] = {}
        self._query_lock = threading.Lock()

    def event_name(self, folder: str) -> str:
        """Display name for an event folder (folder name if unknown)."""
        return self._event_names.get(folder, folder)

    def _load_decks(self):
        if self._loader:
            return self._loader()
        from repositories.deck_rec_repo import DeckRecRepository
        # Tournament event decks + staff picks only; never ranked match decks.
        decks = DeckRecRepository().load_seed_decks()
        return decks + load_featured_decks()

    def _ensure_index(self) -> None:
        if self._profiles and time.time() - self._built_at < INDEX_TTL_SECONDS:
            return
        with self._lock:
            if self._profiles and time.time() - self._built_at < INDEX_TTL_SECONDS:
                return
            self._build()

    def _build(self) -> None:
        started = time.time()
        facts = self._facts_loader()
        profiles = []
        for deck in self._load_decks():
            try:
                p = build_profile(deck, facts)
            except Exception:  # one odd deck must not sink the index
                logger.debug("deck finder: skipped deck %s", getattr(deck, "deck_id", "?"), exc_info=True)
                continue
            if p:
                profiles.append(p)

        matrix = None
        if _api_key() and profiles:
            keys = [self._cache.key(p.text) for p in profiles]
            have = self._cache.get_many(keys)
            missing = [i for i, k in enumerate(keys) if k not in have]
            fresh: dict[str, np.ndarray] = {}
            for i in range(0, len(missing), 100):
                batch = missing[i:i + 100]
                vecs = _embed([profiles[j].text for j in batch])
                if vecs is None:
                    break
                for j, v in zip(batch, vecs):
                    fresh[keys[j]] = v
            self._cache.put_many(fresh)
            have.update(fresh)
            if all(k in have for k in keys):
                matrix = np.vstack([have[k] for k in keys]).astype(np.float32)
            elif have:
                # Keep only decks with vectors in the vector path; the rest
                # still answer through keywords on the next rebuild.
                logger.warning("deck finder: %d decks without embeddings", len(keys) - len(have))

        self._profiles = profiles
        self._matrix = matrix
        self._avatars = {p.avatar.casefold(): p.avatar for p in profiles if p.avatar}
        names: dict[str, str] = {}
        for f in facts.values():
            if f.card_type not in ("Avatar",) and len(f.name) >= 4:
                names[f.name.casefold()] = f.name
        self._card_names = names
        try:
            from repositories.events import EventRepository
            self._event_names = {e["folder"]: e.get("name") or e["folder"]
                                 for e in EventRepository().get_all_events()}
        except Exception:
            logger.debug("deck finder: event names unavailable", exc_info=True)
        self._built_at = time.time()
        logger.info("deck finder: %d decks indexed (%s) in %.1fs", len(profiles),
                    "vectors" if matrix is not None else "keywords", time.time() - started)

    # -- query understanding ------------------------------------------------ #

    def _mentions(self, query: str) -> tuple[set[str], set[str], set[str]]:
        q = query.casefold()
        words = set(_words(q))
        avatars = {a for a in self._avatars if re.search(rf"\b{re.escape(a)}\b", q)}
        elements = {e for e in ELEMENTS if e.casefold() in words}
        cards = {c for c in self._card_names if len(c) >= 5 and c in q}
        return avatars, elements, cards

    def _query_vector(self, query: str) -> np.ndarray | None:
        key = query.casefold().strip()
        with self._query_lock:
            if key in self._query_cache:
                self._query_cache.move_to_end(key)
                return self._query_cache[key]
        vecs = _embed([f"A Sorcery: Contested Realm deck that plays like: {query}"])
        if vecs is None:
            return None
        with self._query_lock:
            self._query_cache[key] = vecs[0]
            while len(self._query_cache) > 300:
                self._query_cache.popitem(last=False)
        return vecs[0]

    @staticmethod
    def _keyword_scores(query: str, profiles: list[DeckProfile]) -> np.ndarray:
        q_words = [w for w in _words(query) if len(w) > 2 and w not in STOP_WORDS]
        if not q_words:
            return np.zeros(len(profiles), dtype=np.float32)
        scores = np.zeros(len(profiles), dtype=np.float32)
        for i, p in enumerate(profiles):
            hit = sum(1 for w in q_words if w in p.tokens)
            scores[i] = hit / len(q_words)
        return scores

    # -- public ------------------------------------------------------------- #

    def search(self, query: str, limit: int = 10) -> dict:
        query = (query or "").strip()[:300]
        if len(query) < 3:
            return {"query": query, "mode": "none", "decks": []}
        self._ensure_index()
        profiles = self._profiles
        if not profiles:
            return {"query": query, "mode": "none", "decks": []}

        mode = "keywords"
        scores = None
        if self._matrix is not None:
            qv = self._query_vector(query)
            if qv is not None:
                scores = self._matrix @ qv
                mode = "vector"
        if scores is None:
            scores = self._keyword_scores(query, profiles)
        scores = scores.astype(np.float32).copy()

        avatars, elements, cards = self._mentions(query)
        for i, p in enumerate(profiles):
            bonus = 0.0
            if avatars:
                bonus += 0.25 if p.avatar.casefold() in avatars else -0.25
            if elements:
                have = set(p.elements)
                bonus += 0.06 * len(elements & have) - 0.04 * len(have - elements)
            if cards:
                bonus += 0.08 * len(cards & p.card_names)
            if p.staff_pick:
                bonus += 0.01
            scores[i] += bonus

        order = np.argsort(-scores)
        results = []
        seen = set()
        for idx in order:
            p = profiles[int(idx)]
            if mode == "keywords" and scores[idx] <= 0:
                break
            # One list per player + Avatar + event keeps the page varied.
            sig = (p.player.casefold(), p.avatar.casefold(), p.event)
            if sig in seen:
                continue
            seen.add(sig)
            matched_cards = sorted(self._card_names[c] for c in cards & p.card_names)
            results.append({
                "deck_id": p.deck_id,
                "deck_name": p.deck_name,
                "avatar": p.avatar,
                "elements": p.elements,
                "player": p.player,
                "event": self.event_name(p.event),
                "staff_pick": p.staff_pick,
                "featured": bool(p.owner_id),
                "owner_id": p.owner_id,
                "avg_cost": p.avg_cost,
                "highlights": p.highlights,
                "matched_cards": matched_cards,
                "key_cards": p.key_cards[:4],
                "score": round(float(scores[idx]), 4),
                "page": p.page,
            })
            if len(results) >= limit:
                break
        return {"query": query, "mode": mode, "decks": results}


_finder: DeckFinder | None = None
_finder_lock = threading.Lock()


def get_finder() -> DeckFinder:
    global _finder
    if _finder is None:
        with _finder_lock:
            if _finder is None:
                _finder = DeckFinder()
    return _finder
