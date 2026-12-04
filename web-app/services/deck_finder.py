"""'Plays like' deck finder: plain-words deck suggestions.

Someone types "aggressive fire deck with lots of flyers" and gets public
decks that play that way. Only public event decks (Top 8 page event files),
staff picks and the featured decks players chose to show on their profiles
are ever suggested -- never ranked decks (DeckRecRepository.load_seed_decks()
leaves match-record decks out).

How it works:
  1. Each deck gets a playstyle profile built from its card list and the card
     catalog (curve, minion share, keywords such as Airborne, burn, removal,
     card draw, key cards). Built in memory once an hour; no AI involved.
  2. A search sends only the typed question (a few dozen tokens) to Claude,
     using the same Anthropic key as the bot, and gets back a small, strictly
     typed request: Avatars, elements, styles and keywords from fixed lists,
     plus card names. The deck list is never sent, so each search costs a
     tiny, fixed number of tokens, and repeat questions are cached.
  3. Vector search on top: each deck profile is turned into an embedding (a
     list of numbers) once and cached on disk, so only new decks cost
     anything; the question is embedded per search and decks closest in
     meaning score higher. Uses Voyage AI (VOYAGE_API_KEY, Anthropic's
     recommended embeddings partner) or else OpenAI (OPENAI_API_KEY).
  4. Decks are scored on the filters plus vector closeness. Any part that
     is missing or down is skipped; with nothing configured, plain keyword
     matching answers, so the finder never goes dark.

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

# Model that reads the question. Override with DECK_FINDER_MODEL in the .env.
DEFAULT_MODEL = "claude-opus-5-5"
CLAUDE_TIMEOUT = 8.0
EMBED_DIMS = 512
EMBED_TIMEOUT = 8
EMBED_BATCH = 32            # decks per embedding call (keeps under small free-tier token limits)
EMBED_RETRY_SECONDS = 25    # wait after a rate limit before the next batch
EMBED_MAX_WAIT = 3 * 3600   # give up filling after this much rate-limit waiting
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
    "aggro": ("aggro", "agro", "aggresive", "agressive", "aggressive", "fast", "rush", "beatdown", "tempo", "pressure",
              "cheap", "low", "curve", "quick", "speed", "face"),
    "midrange": ("midrange", "mid", "balanced", "value", "fair"),
    "control": ("control", "controll", "slow", "controlling", "removal", "grindy", "grind",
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
    attack: int | None = None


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
                    attack=g.get("attack"),
                )
    except (OSError, ValueError) as e:
        logger.warning("deck finder: bundled card list unavailable: %s", e)
    try:
        conn = sqlite3.connect(str(webapp_config.ELO_DB_PATH))
        try:
            rows = conn.execute(
                "SELECT name, card_type, cost, rules_text, elements, sub_types, attack FROM card_catalog"
            ).fetchall()
        finally:
            conn.close()
        for name, card_type, cost, rules, elements, sub_types, attack in rows:
            if not name:
                continue
            facts[name.casefold()] = CardFacts(
                name=name, card_type=card_type or "", cost=cost, rules=rules or "",
                elements=elements or "", sub_types=sub_types or "", attack=attack,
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
    # Shares of the spellbook (0-1) plus avg_cost, for ranking how strongly a
    # deck or player leans into a style rather than a yes/no label.
    features: dict = field(default_factory=dict)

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
        features={
            "avg_cost": avg_cost if avg_cost is not None else 3.3,
            "cheap": cheap_qty / spell_qty, "big": big_qty / spell_qty,
            "minion": minion_share, "magic": magic_qty / spell_qty,
            "artifact": artifact_qty / spell_qty, "aura": aura_qty / spell_qty,
            "removal": removal / spell_qty, "burn": burn / spell_qty,
            "draw": draw / spell_qty, "undead": undead / spell_qty,
        }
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
# Reading the question with Claude                                             #
# --------------------------------------------------------------------------- #

STYLE_NAMES = tuple(STYLE_WORDS)
KEYWORD_NAMES = tuple(KEYWORDS)

# Strict schema: Claude can only answer with these fields and these values,
# so the reply is small and always safe to use.
QUERY_SCHEMA = {
    "type": "object",
    "properties": {
        "avatars": {"type": "array", "items": {"type": "string"}},
        "elements": {"type": "array", "items": {"type": "string", "enum": list(ELEMENTS)}},
        "avoid_elements": {"type": "array", "items": {"type": "string", "enum": list(ELEMENTS)}},
        "styles": {"type": "array", "items": {"type": "string", "enum": list(STYLE_NAMES)}},
        "keywords": {"type": "array", "items": {"type": "string", "enum": list(KEYWORD_NAMES)}},
        "cards": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["avatars", "elements", "avoid_elements", "styles", "keywords", "cards"],
    "additionalProperties": False,
}

_PROMPT_HEAD = (
    "You turn a description of Sorcery: Contested Realm cards or a deck someone wants, or of "
    "how a player they are looking for plays, into search filters. Fill only what the description asks for and leave the rest "
    "empty. avatars: Avatar names they mention. cards: card names they mention, "
    "spelled as printed. elements: elements they want; avoid_elements: ones they "
    "don't. styles (what each means on this site): "
)
_PROMPT_TAIL = (
    ". keywords: minion abilities "
    "they ask for (flyers = Airborne, haste = Charge, sneaky = Stealth)."
)


def system_prompt() -> str:
    """Claude's instructions, with the style meanings admins can edit."""
    try:
        from services.style_definitions import prompt_lines
        styles = prompt_lines()
    except Exception:
        logger.warning("deck finder: style definitions unavailable", exc_info=True)
        styles = ("aggro = fast, cheap, early pressure; midrange = balanced; control = slow, answers, wins late; "
                  "big = expensive late-game threats; swarm = many minions; spells = mostly magic; "
                  "burn = direct damage; removal = kills minions; draw = card advantage")
    return _PROMPT_HEAD + styles + _PROMPT_TAIL


_FALLBACK_MODELS = ("claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1")


def _api_key() -> str:
    return getattr(webapp_config, "ANTHROPIC_API_KEY", "") or ""


def _model() -> str:
    return getattr(webapp_config, "DECK_FINDER_MODEL", "") or DEFAULT_MODEL


_client = None
_client_lock = threading.Lock()


def _get_client():
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:
                import anthropic
                _client = anthropic.Anthropic(
                    api_key=_api_key(), timeout=CLAUDE_TIMEOUT, max_retries=1,
                )
    return _client


def _empty_spec() -> dict:
    return {k: [] for k in QUERY_SCHEMA["required"]}


def parse_query(query: str) -> dict | None:
    """Ask Claude to turn the question into the strict search spec; None on failure."""
    if not _api_key():
        return None
    try:
        import anthropic
    except ImportError:
        logger.warning("deck finder: anthropic package not installed")
        return None
    model = _model()
    kwargs = dict(
        model=model,
        max_tokens=1024,
        system=system_prompt(),
        messages=[{"role": "user", "content": query}],
        output_config={
            "effort": "low",
            "format": {"type": "json_schema", "schema": QUERY_SCHEMA},
        },
    )
    try:
        client = _get_client()
        if model in _FALLBACK_MODELS:
            # Policy declines on harmless questions retry on a fallback model.
            resp = client.beta.messages.create(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs,
            )
        else:
            resp = client.messages.create(**kwargs)
    except anthropic.APIConnectionError as e:
        logger.warning("deck finder: Claude unreachable: %s", e)
        return None
    except anthropic.APIStatusError as e:
        logger.warning("deck finder: Claude returned %s: %s", e.status_code, e.message)
        return None
    if resp.stop_reason != "end_turn":
        logger.info("deck finder: Claude stopped with %s", resp.stop_reason)
        return None
    text = next((b.text for b in resp.content if b.type == "text"), "")
    try:
        data = json.loads(text)
    except ValueError:
        return None
    spec = _empty_spec()
    for k in spec:
        v = data.get(k) if isinstance(data, dict) else None
        if isinstance(v, list):
            spec[k] = [str(x).strip() for x in v if str(x).strip()][:8]
    usage = getattr(resp, "usage", None)
    if usage is not None:
        logger.info("deck finder: %s in=%s out=%s", model,
                    getattr(usage, "input_tokens", "?"), getattr(usage, "output_tokens", "?"))
    return spec


# --------------------------------------------------------------------------- #
# Vector search (embeddings)                                                   #
# --------------------------------------------------------------------------- #

def _embed_provider() -> tuple[str, str, str] | None:
    """(provider, model, key) for embeddings, or None when none is configured."""
    voyage = getattr(webapp_config, "VOYAGE_API_KEY", "") or ""
    if voyage:
        return "voyage", "voyage-4-lite", voyage
    openai = getattr(webapp_config, "OPENAI_API_KEY", "") or ""
    if openai:
        return "openai", "text-embedding-3-small", openai
    return None


# Voyage keys made on voyageai.com use api.voyageai.com; keys made in MongoDB
# Atlas (where Voyage now lives) use ai.mongodb.com. Try both unless
# VOYAGE_API_URL says which; remember the one that accepts the key.
_VOYAGE_URLS = ("https://api.voyageai.com/v1/embeddings", "https://ai.mongodb.com/v1/embeddings")
_voyage_url: str | None = None
# Last embedding call result for status/backoff: "ok", "rate_limited", "auth", "error".
last_embed_status = "ok"


def _post_embeddings(url: str, key: str, body: dict):
    return requests.post(url, headers={"Authorization": f"Bearer {key}"}, json=body, timeout=EMBED_TIMEOUT)


def _embed(texts: list[str], kind: str = "document") -> np.ndarray | None:
    """Unit-length embeddings for texts; None on any failure (caller skips vectors).

    kind is "document" for deck profiles and "query" for a question. Sets
    last_embed_status so callers can back off on rate limits.
    """
    global _voyage_url, last_embed_status
    prov = _embed_provider()
    if not prov or not texts:
        return None
    provider, model, key = prov
    if provider == "voyage":
        override = getattr(webapp_config, "VOYAGE_API_URL", "") or ""
        urls = [override] if override else ([_voyage_url] if _voyage_url else list(_VOYAGE_URLS))
        body = {"model": model, "input": texts, "input_type": kind, "output_dimension": EMBED_DIMS}
    else:
        urls = ["https://api.openai.com/v1/embeddings"]
        body = {"model": model, "input": texts, "dimensions": EMBED_DIMS}
    try:
        resp = None
        for url in urls:
            resp = _post_embeddings(url, key, body)
            if resp.status_code in (401, 403) and url != urls[-1]:
                continue  # key belongs to the other Voyage host
            if provider == "voyage" and resp.status_code == 200:
                _voyage_url = url
            break
        if resp.status_code != 200:
            last_embed_status = ("rate_limited" if resp.status_code == 429
                                 else "auth" if resp.status_code in (401, 403) else "error")
            logger.warning("deck finder: %s embeddings returned %s", provider, resp.status_code)
            return None
        data = sorted(resp.json()["data"], key=lambda d: d.get("index", 0))
        arr = np.asarray([d["embedding"] for d in data], dtype=np.float32)
        if arr.shape != (len(texts), EMBED_DIMS):
            logger.warning("deck finder: unexpected embedding shape %s", arr.shape)
            return None
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        last_embed_status = "ok"
        return arr / norms
    except (requests.RequestException, KeyError, ValueError, TypeError) as e:
        last_embed_status = "error"
        logger.warning("deck finder: embedding call failed: %s", e)
        return None


class _EmbeddingCache:
    """Deck profile embeddings on disk, keyed by provider, model and profile text."""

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
    def key(model: str, text: str) -> str:
        return hashlib.sha1(f"{model}:{EMBED_DIMS}:{text}".encode()).hexdigest()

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

    def put_many(self, model: str, items: dict[str, np.ndarray]) -> None:
        if not items:
            return
        try:
            conn = self._conn()
            try:
                conn.executemany(
                    "INSERT OR REPLACE INTO embeddings (key, model, vec) VALUES (?, ?, ?)",
                    [(k, model, v.astype(np.float32).tobytes()) for k, v in items.items()],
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
    def __init__(self, loader=None, facts_loader=None, parser=None, cache=None, history=None):
        self._loader = loader
        self._facts_loader = facts_loader or _load_card_facts
        self._parser = parser or parse_query
        self._cache = cache or _EmbeddingCache()
        # Saved Claude readings (services.search_history); None = memory only.
        self._history = history
        self._matrix: np.ndarray | None = None  # rows align with _profiles
        self._fill_thread: threading.Thread | None = None
        self._pending_fill = None
        self.vector_status = "off"
        self._vec_cache: OrderedDict[str, np.ndarray] = OrderedDict()
        self._lock = threading.Lock()
        self._built_at = 0.0
        self._profiles: list[DeckProfile] = []
        self._avatars: dict[str, str] = {}
        self._card_names: dict[str, str] = {}
        self._facts: dict = {}
        self._spec_cache: OrderedDict[str, dict] = OrderedDict()
        self._event_names: dict[str, str] = {}
        self._spec_lock = threading.Lock()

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
        """Build the index on first use; after that refresh it in the background
        so no visitor waits for a rebuild (they get the previous index meanwhile)."""
        if self._profiles and time.time() - self._built_at < INDEX_TTL_SECONDS:
            return
        if self._profiles:
            if self._lock.acquire(blocking=False):
                def run():
                    try:
                        self._build()
                    except Exception:
                        logger.warning("deck finder: background rebuild failed", exc_info=True)
                        self._built_at = time.time()  # try again next TTL, keep old index
                    finally:
                        self._lock.release()
                threading.Thread(target=run, name="deck-finder-refresh", daemon=True).start()
            return
        with self._lock:
            if self._profiles:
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
        matrix = self._embed_profiles(profiles)
        # Swap both together so a search never sees profiles and vectors that don't match.
        self._profiles, self._matrix = profiles, matrix
        pending, self._pending_fill = self._pending_fill, None
        if pending is not None and pending[0] is profiles:
            self._start_fill(*pending)
        # Every Avatar in the card list, so a question can name one no deck uses yet
        # (the player finder needs them too).
        self._avatars = {f.name.casefold(): f.name for f in facts.values() if f.card_type == "Avatar"}
        self._avatars.update({p.avatar.casefold(): p.avatar for p in profiles if p.avatar})
        self._facts = facts
        self._card_names = {
            f.name.casefold(): f.name for f in facts.values()
            if f.card_type != "Avatar" and len(f.name) >= 4
        }
        try:
            from repositories.events import EventRepository
            self._event_names = {e["folder"]: e.get("name") or e["folder"]
                                 for e in EventRepository().get_all_events()}
        except Exception:
            logger.debug("deck finder: event names unavailable", exc_info=True)
        self._built_at = time.time()
        logger.info("deck finder: %d decks indexed (%s) in %.1fs", len(profiles),
                    "with vectors" if self._matrix is not None else "no vectors", time.time() - started)

    def _embed_profiles(self, profiles: list[DeckProfile]) -> np.ndarray | None:
        """Deck vectors from the disk cache only (no network, so a build is quick).

        Any decks not embedded yet are filled in by a background thread that
        paces itself under the provider's rate limits; vectors switch on once
        every deck has one.
        """
        prov = _embed_provider()
        if not prov or not profiles:
            self.vector_status = "off (no embedding key)" if not prov else "off"
            return None
        model = f"{prov[0]}:{prov[1]}"
        keys = [self._cache.key(model, p.text) for p in profiles]
        have = self._cache.get_many(keys)
        missing = [i for i, k in enumerate(keys) if not (k in have and have[k].shape == (EMBED_DIMS,))]
        if not missing:
            self.vector_status = "on"
            return np.vstack([have[k] for k in keys]).astype(np.float32)
        self.vector_status = f"building ({len(profiles) - len(missing)}/{len(profiles)} decks)"
        self._pending_fill = (profiles, model, keys)  # started by _build once the index is swapped in
        return None

    def _start_fill(self, profiles, model, keys) -> None:
        if self._fill_thread is not None and self._fill_thread.is_alive():
            return
        t = threading.Thread(target=self._fill_vectors, args=(profiles, model, keys),
                             name="deck-finder-vectors", daemon=True)
        self._fill_thread = t
        t.start()

    def _fill_vectors(self, profiles, model, keys) -> None:
        """Embed decks that have no cached vector, in small batches, waiting out rate limits."""
        waited = 0.0
        while True:
            have = self._cache.get_many(keys)
            missing = [i for i, k in enumerate(keys) if not (k in have and have[k].shape == (EMBED_DIMS,))]
            if not missing:
                break
            batch = missing[:EMBED_BATCH]
            vecs = _embed([profiles[j].text for j in batch], "document")
            if vecs is None:
                if last_embed_status == "rate_limited" and waited < EMBED_MAX_WAIT:
                    self.vector_status = f"building ({len(keys) - len(missing)}/{len(keys)} decks, rate limited)"
                    time.sleep(EMBED_RETRY_SECONDS)
                    waited += EMBED_RETRY_SECONDS
                    continue
                self.vector_status = f"off (embedding {last_embed_status}; {len(keys) - len(missing)}/{len(keys)} decks done)"
                logger.warning("deck finder: vector fill stopped (%s), %d decks left", last_embed_status, len(missing))
                return
            self._cache.put_many(model, {keys[j]: v for j, v in zip(batch, vecs)})
            self.vector_status = f"building ({len(keys) - len(missing) + len(batch)}/{len(keys)} decks)"
        have = self._cache.get_many(keys)
        matrix = np.vstack([have[k] for k in keys]).astype(np.float32)
        if self._profiles is profiles:  # index not rebuilt meanwhile
            self._matrix = matrix
            self.vector_status = "on"
            logger.info("deck finder: vectors on for %d decks", len(keys))

    def _query_vector(self, query: str) -> np.ndarray | None:
        key = query.casefold().strip()
        with self._spec_lock:
            if key in self._vec_cache:
                self._vec_cache.move_to_end(key)
                return self._vec_cache[key]
        prov = _embed_provider()
        disk_key = self._cache.key(f"{prov[0]}:{prov[1]}", f"query:{key}") if prov else None
        if disk_key:
            saved = self._cache.get_many([disk_key]).get(disk_key)
            if saved is not None and saved.shape == (EMBED_DIMS,):
                vecs = [saved]
            else:
                vecs = _embed([query], "query")
                if vecs is None:
                    return None
                self._cache.put_many(f"{prov[0]}:{prov[1]}", {disk_key: vecs[0]})
        else:
            vecs = _embed([query], "query")
            if vecs is None:
                return None
        with self._spec_lock:
            self._vec_cache[key] = vecs[0]
            while len(self._vec_cache) > 500:
                self._vec_cache.popitem(last=False)
        return vecs[0]

    # -- query understanding ------------------------------------------------ #

    def _mentions(self, query: str) -> dict:
        """Avatars, elements and cards named outright in the text (no AI)."""
        q = query.casefold()
        words = set(_words(q))
        spec = _empty_spec()
        spec["avatars"] = [self._avatars[a] for a in self._avatars if re.search(rf"\b{re.escape(a)}\b", q)]
        spec["elements"] = [e for e in ELEMENTS if e.casefold() in words]
        spec["cards"] = [self._card_names[c] for c in self._card_names if len(c) >= 5 and c in q]
        return spec

    def forget_readings(self, style: str | None = None) -> None:
        """A style's meaning changed: read questions using it again next time."""
        with self._spec_lock:
            for k in [k for k, v in self._spec_cache.items() if style is None or style in v.get("styles", [])]:
                self._spec_cache.pop(k, None)
        if self._history:
            self._history.forget_specs(style)

    def _spec(self, query: str) -> tuple[dict, str]:
        """The search spec and how it was made ("claude" or "keywords")."""
        key = query.casefold().strip()
        with self._spec_lock:
            if key in self._spec_cache:
                self._spec_cache.move_to_end(key)
                return self._spec_cache[key], "claude"
        saved = self._history.get_spec(query) if self._history else None
        spec = saved if isinstance(saved, dict) else self._parser(query)
        if spec is None:
            return self._mentions(query), "keywords"
        if saved is None and self._history:
            # Claude's own reading, saved for good so a repeat never costs a call.
            self._history.put_spec(query, spec, _model())
        spec = {k: list(v) if isinstance(v, list) else v for k, v in spec.items()}
        for k, v in _empty_spec().items():
            spec.setdefault(k, v)
        # Keep only names we know, so a made-up Avatar or card can't skew results.
        spec["avatars"] = [self._avatars[a.casefold()] for a in spec.get("avatars", []) if a.casefold() in self._avatars]
        spec["cards"] = [self._card_names[c.casefold()] for c in spec.get("cards", []) if c.casefold() in self._card_names]
        # Anything named outright still counts even if the model missed it.
        named = self._mentions(query)
        for k in ("avatars", "cards", "elements"):
            for v in named[k]:
                if v not in spec[k]:
                    spec[k].append(v)
        with self._spec_lock:
            self._spec_cache[key] = spec
            while len(self._spec_cache) > 500:
                self._spec_cache.popitem(last=False)
        return spec, "claude"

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

    @staticmethod
    def _spec_score(p: DeckProfile, spec: dict) -> float:
        s = 0.0
        if spec["avatars"]:
            s += 1.5 if p.avatar in spec["avatars"] else -1.5
        have = set(p.elements)
        if spec["elements"]:
            want = set(spec["elements"])
            s += 0.6 * len(want & have) - 0.4 * len(have - want) - 0.3 * len(want - have)
        s -= 1.0 * len(set(spec["avoid_elements"]) & have)
        for st in spec["styles"]:
            if st in p.styles:
                s += 1.0
        for kw in spec["keywords"]:
            s += min(p.keywords.get(kw, 0) / 8.0, 1.0)
        cards = {c.casefold() for c in spec["cards"]}
        s += 0.8 * len(cards & p.card_names)
        return s

    # -- public ------------------------------------------------------------- #

    def search(self, query: str, limit: int = 10) -> dict:
        query = (query or "").strip()[:300]
        if len(query) < 3:
            return {"query": query, "mode": "none", "decks": []}
        self._ensure_index()
        profiles = self._profiles
        if not profiles:
            return {"query": query, "mode": "none", "decks": []}

        spec, mode = self._spec(query)
        scores = self._keyword_scores(query, profiles) * (0.3 if mode == "claude" else 1.0)
        vectors = False
        matrix = self._matrix
        if matrix is not None and len(matrix) == len(profiles):
            qv = self._query_vector(query)
            if qv is not None:
                # Cosine closeness in meaning; scaled so it weighs about as
                # much as two matching filters.
                scores = scores + 2.5 * (matrix @ qv)
                vectors = True
        for i, p in enumerate(profiles):
            scores[i] += self._spec_score(p, spec) + (0.05 if p.staff_pick else 0.0)

        order = np.argsort(-scores, kind="stable")
        results = []
        seen = set()
        wanted_cards = {c.casefold() for c in spec["cards"]}
        for idx in order:
            p = profiles[int(idx)]
            if scores[idx] <= 0:
                break
            # One list per player + Avatar + event keeps the page varied.
            sig = (p.player.casefold(), p.avatar.casefold(), p.event)
            if sig in seen:
                continue
            seen.add(sig)
            matched_cards = sorted(self._card_names.get(c, c) for c in wanted_cards & p.card_names)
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
        return {"query": query, "mode": mode, "vectors": vectors, "vector_status": self.vector_status,
                "understood": spec, "decks": results}


_finder: DeckFinder | None = None
_finder_lock = threading.Lock()


def get_finder() -> DeckFinder:
    global _finder
    if _finder is None:
        with _finder_lock:
            if _finder is None:
                from services.search_history import get_history
                _finder = DeckFinder(history=get_history())
    return _finder
