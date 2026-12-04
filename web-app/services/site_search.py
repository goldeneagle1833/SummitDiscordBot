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


def _ranked(items, key_fields, query, limit):
    scored = []
    for item in items:
        s = match_score(query, *key_fields(item))
        if s > 0:
            scored.append((s, item))
    scored.sort(key=lambda x: -x[0])
    return [item for _, item in scored[:limit]]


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
                {**p, "page": f"/player/{p['user_id']}"} for p in find_players(query, limit)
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
            av = [a for a in _ranked(_names.avatars, lambda a: (a,), query, 2)
                  if match_score(query, a) >= 60]
            cd = [c["name"] for c in _ranked(_names.cards, lambda c: (c["name"],), query, 2)
                  if match_score(query, c["name"]) >= 75]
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
            found = ArticleRepository().search_published(q=query, per_page=limit)
            groups["articles"] = [
                {"id": a["id"], "title": a["title"], "summary": a.get("summary") or "",
                 "author": a.get("author_name") or "",
                 "page": f"/articles/{a['id']}-{a['slug']}"}
                for a in found.get("articles", [])
            ]
        except Exception:
            logger.warning("site search: articles failed", exc_info=True)

    return out
