"""One search box for the whole site.

GET /api/search?q= returns matches grouped by type: players, cards, Avatars,
Top 8 events, decks (public event decks and staff picks only) and published
articles. Everything is small enough to search in memory: names are cached
and refreshed every few minutes, articles are read straight from SQLite.

Player matching is the same code the old player-only search used
(routes.api.players.find_players), so name search behaves exactly as before.
"""

from __future__ import annotations

import logging
import re
import threading
import time

logger = logging.getLogger(__name__)

NAMES_TTL_SECONDS = 10 * 60
GROUP_LIMIT = 5
TYPES = ("players", "played_by", "cards", "avatars", "events", "decks", "articles")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").casefold()).strip()


def match_score(query: str, *fields: str) -> float:
    """How well query matches the best of fields (0 = no match).

    Exact name > name starts with it > a word starts with it > appears
    anywhere > every query word appears somewhere.
    """
    q = _norm(query)
    if not q:
        return 0.0
    best = 0.0
    q_words = q.split()
    for i, raw in enumerate(fields):
        f = _norm(raw)
        if not f:
            continue
        weight = 1.0 if i == 0 else 0.6  # first field is the name
        if f == q:
            s = 100
        elif f.startswith(q):
            s = 80
        elif re.search(rf"\b{re.escape(q)}", f):
            s = 60
        elif q in f:
            s = 40
        elif len(q_words) > 1 and all(w in f for w in q_words):
            s = 30
        else:
            continue
        best = max(best, s * weight - min(len(f), 60) * 0.05)
    return best


class _NameCache:
    """Card, Avatar and event names, refreshed every NAMES_TTL_SECONDS."""

    def __init__(self):
        self._lock = threading.Lock()
        self._at = 0.0
        self.cards: list[dict] = []
        self.avatars: list[str] = []
        self.events: list[dict] = []

    def ensure(self):
        if self._at and time.time() - self._at < NAMES_TTL_SECONDS:
            return
        if self._at:  # refresh in the background, keep serving the old names
            if self._lock.acquire(blocking=False):
                def run():
                    try:
                        self._refresh()
                    except Exception:
                        logger.warning("site search: name refresh failed", exc_info=True)
                        self._at = time.time()
                    finally:
                        self._lock.release()
                threading.Thread(target=run, name="site-search-names", daemon=True).start()
            return
        with self._lock:
            if self._at:
                return
            self._refresh()

    def _refresh(self):
        from services.deck_finder import _load_card_facts
        facts = _load_card_facts()
        self.cards = sorted(
            ({"name": f.name, "type": f.card_type, "elements": f.elements}
             for f in facts.values() if f.card_type != "Avatar"),
            key=lambda c: c["name"].casefold(),
        )
        try:
            from services.event_avatar_badges import avatar_names
            self.avatars = list(avatar_names())
        except Exception:
            logger.warning("site search: avatar list unavailable", exc_info=True)
            self.avatars = sorted(f.name for f in facts.values() if f.card_type == "Avatar")
        try:
            from repositories.events import EventRepository
            self.events = [
                {"folder": e["folder"], "name": e.get("name") or e["folder"],
                 "date": e.get("event_date_display") or e.get("event_date"),
                 "tag": e.get("tag"), "players": e.get("attendance") or e.get("player_count")}
                for e in EventRepository().get_all_events()
            ]
        except Exception:
            logger.warning("site search: event list unavailable", exc_info=True)
            self.events = []
        self._at = time.time()


_names = _NameCache()


# Words that only frame a question ("I want to find agro cards", "I went to
# search for Pathfinder players"); dropped before matching names.
FILLER = frozenset(
    "a an and any are best can card cards deck decks event events find for from get "
    "good i i'm im in is like list looking me my of on or play player players playing "
    "plays please search searching see show some someone that the to top want wanted "
    "wants went what where which who with you".split()
)


def core_words(query: str) -> str:
    """The query without framing words; the whole query if nothing is left."""
    words = [w for w in re.findall(r"[a-z0-9'\-]+", _norm(query)) if w not in FILLER]
    return " ".join(words) or _norm(query)


def _contained(items, name_fn, query):
    """Items whose name appears as whole words inside a longer query."""
    q = f" {' '.join(re.findall(r'[a-z0-9]+', _norm(query)))} "
    out = []
    for item in items:
        name = " ".join(re.findall(r"[a-z0-9]+", _norm(name_fn(item))))
        if len(name) >= 4 and f" {name} " in q and name != q.strip():
            out.append(item)
    out.sort(key=lambda it: -len(name_fn(it)))  # longest (most specific) first
    return out


def _ranked(items, key_fields, query, limit):
    """Best name matches for query; for a sentence, also names inside it and
    matches on its core words."""
    def score_all(q):
        scored = []
        for item in items:
            s = match_score(q, *key_fields(item))
            if s > 0:
                scored.append((s, item))
        scored.sort(key=lambda x: -x[0])
        return [item for _, item in scored]

    found = score_all(query)
    core = core_words(query)
    if len(_norm(query).split()) > 1:
        inside = _contained(items, lambda it: key_fields(it)[0], query)
        extra = score_all(core) if core != _norm(query) and len(core) >= 3 else []
        seen, merged = set(), []
        for item in inside + found + extra:
            k = id(item)
            if k not in seen:
                seen.add(k)
                merged.append(item)
        found = merged
    return found[:limit]


def _core_players(find_players, query, limit):
    """Name search on the core words of a sentence ("players named tunkio")."""
    core = core_words(query)
    if core == _norm(query) or len(core) < 3 or len(core.split()) > 2:
        return []
    return find_players(core, limit)


def search_site(query: str, types: set[str] | None = None, limit: int = GROUP_LIMIT) -> dict:
    """Matches for query grouped by type. Each group fails on its own."""
    query = (query or "").strip()[:100]
    wanted = set(types or TYPES) & set(TYPES)
    out: dict = {"query": query, "groups": {}}
    if len(query) < 2:
        return out
    groups = out["groups"]

    if "players" in wanted:
        try:
            from routes.api.players import find_players
            groups["players"] = [
                {**p, "page": f"/player/{p['user_id']}"}
                for p in (find_players(query, limit) or _core_players(find_players, query, limit))
            ]
        except Exception:
            logger.warning("site search: players failed", exc_info=True)

    if wanted & {"cards", "avatars", "events", "played_by"}:
        try:
            _names.ensure()
        except Exception:
            logger.warning("site search: name cache failed", exc_info=True)

    if "avatars" in wanted:
        groups["avatars"] = [
            {"name": a, "page": f"/avatar/{a}"}
            for a in _ranked(_names.avatars, lambda a: (a,), query, limit)
        ]

    if "cards" in wanted:
        groups["cards"] = [
            {**c, "page": f"/card/{c['name']}"}
            for c in _ranked(_names.cards, lambda c: (c["name"],), query, limit)
        ]

    if "played_by" in wanted:
        # "Who plays Pathfinder / Pudge Butcher a lot?" Only when the query
        # names an Avatar or card closely, and only public profile data.
        try:
            core = core_words(query)
            av = [a for a in _ranked(_names.avatars, lambda a: (a,), query, 2)
                  if max(match_score(query, a), match_score(core, a)) >= 60]
            av += [a for a in _contained(_names.avatars, lambda a: a, query) if a not in av]
            cd = [c["name"] for c in _ranked(_names.cards, lambda c: (c["name"],), query, 2)
                  if max(match_score(query, c["name"]), match_score(core, c["name"])) >= 75]
            cd += [c["name"] for c in _contained(_names.cards, lambda c: c["name"], query) if c["name"] not in cd]
            if av or cd:
                from services.player_affinity import get_affinity
                groups["played_by"] = [
                    {**e, "page": f"/player/{e['user_id']}"}
                    for e in get_affinity().players_for(av, cd, limit)
                ]
        except Exception:
            logger.warning("site search: played_by failed", exc_info=True)

    if "events" in wanted:
        groups["events"] = [
            {**e, "page": f"/top-8/{e['folder']}"}
            for e in _ranked(_names.events, lambda e: (e["name"], e["folder"]), query, limit)
        ]

    if "decks" in wanted:
        try:
            from services.deck_finder import get_finder
            finder = get_finder()
            finder._ensure_index()
            hits = _ranked(
                finder._profiles,
                lambda p: (p.deck_name, f"{p.player} {p.avatar}", p.event),
                query, limit,
            )
            groups["decks"] = [
                {"deck_id": p.deck_id, "deck_name": p.deck_name, "avatar": p.avatar,
                 "player": p.player, "event": finder.event_name(p.event),
                 "elements": p.elements, "staff_pick": p.staff_pick,
                 "featured": bool(p.owner_id), "owner_id": p.owner_id,
                 "page": p.page}
                for p in hits
            ]
        except Exception:
            logger.warning("site search: decks failed", exc_info=True)

    if "articles" in wanted:
        try:
            from repositories.articles import ArticleRepository
            repo = ArticleRepository()
            found = repo.search_published(q=query, per_page=limit)
            core = core_words(query)
            if not found.get("articles") and core != _norm(query) and len(core) >= 3:
                found = repo.search_published(q=core, per_page=limit)
            groups["articles"] = [
                {"id": a["id"], "title": a["title"], "summary": a.get("summary") or "",
                 "author": a.get("author_name") or "",
                 "page": f"/articles/{a['id']}-{a['slug']}"}
                for a in found.get("articles", [])
            ]
        except Exception:
            logger.warning("site search: articles failed", exc_info=True)

    return out
