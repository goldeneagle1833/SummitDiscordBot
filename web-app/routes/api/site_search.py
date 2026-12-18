"""Site-wide search and the 'plays like' deck finder.

nginx sends /api/search* to its own small gunicorn pool (summit-web-search),
capped in memory and CPU so searches can never slow pairing or the main site.
If that pool is down nginx falls back to the main pool, and these routes work
there too.
"""

import logging
import threading
import time
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

from flask import Blueprint, jsonify, request, session

from services.deck_finder import get_finder
from services.search_history import KINDS, get_history
from services.site_search import TYPES, search_site
from utils.auth import require_admin

logger = logging.getLogger(__name__)

site_search_bp = Blueprint("site_search", __name__)

# Each new deck finder question costs one small Claude call (repeats are cached); keep one
# visitor from hammering it. Per worker, which is plenty for a soft limit.
DECK_FINDER_PER_MINUTE = 20
_hits: dict[str, deque] = defaultdict(deque)
_hits_lock = threading.Lock()


def _visitor() -> str:
    return (request.headers.get("CF-Connecting-IP")
            or request.headers.get("X-Real-IP")
            or request.remote_addr or "?")


def _allow(key: str, per_minute: int) -> bool:
    now = time.time()
    with _hits_lock:
        q = _hits[key]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= per_minute:
            return False
        q.append(now)
        if len(_hits) > 5000:  # forget idle visitors
            for k in [k for k, v in _hits.items() if not v or now - v[-1] > 60]:
                _hits.pop(k, None)
        return True


MAX_OFFSET = 96


# The longest a visitor waits for a finder answer. The finders build their
# indexes on first use after a restart; the review found /search/players
# averaging 22 s (worst 271 s) while that happened. Past the limit the visitor
# gets a "still loading" answer and the search carries on in the background,
# so its build is ready for the next try.
SEARCH_TIME_LIMIT = 12
STILL_LOADING_HINT = "Search is still loading after a site update. Try again in a minute."
# Few threads: at most this many finder searches run at once; more wait their turn.
_search_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="finder")


def _results_page(search, q: str, limit: int, key: str, offset: int) -> dict:
    result = search(q, offset + limit + 1)
    items = result.get(key, [])
    result[key] = items[offset:offset + limit]
    result["offset"] = offset
    result["more"] = len(items) > offset + limit
    return result


def _page(search, q: str, limit: int, key: str) -> dict:
    """One page of finder results: "Show more" asks for the next page with
    offset=<shown so far>, so nothing already shown comes back.

    Answers within SEARCH_TIME_LIMIT seconds: a slower search returns mode
    "loading" with no results and a hint (not logged as a search)."""
    offset = max(0, min(request.args.get("offset", 0, type=int) or 0, MAX_OFFSET))
    future = _search_pool.submit(_results_page, search, q, limit, key, offset)
    try:
        return future.result(timeout=SEARCH_TIME_LIMIT)
    except FutureTimeout:
        logger.warning("%s finder took over %ss for %r; answered 'still loading'",
                       key, SEARCH_TIME_LIMIT, q[:80])
        return {"query": q, "mode": "loading", key: [], "offset": offset, "more": False,
                "hint": STILL_LOADING_HINT}


@site_search_bp.route("/search", methods=["GET"])
def site_search():
    """GET /api/search?q=<text>&types=players,cards,...&limit=5"""
    q = request.args.get("q", "")
    types = {t for t in request.args.get("types", "").split(",") if t in TYPES} or None
    limit = max(1, min(request.args.get("limit", 5, type=int) or 5, 20))
    future = _search_pool.submit(search_site, q, types, limit)
    try:
        result = future.result(timeout=SEARCH_TIME_LIMIT)
    except FutureTimeout:
        logger.warning("site search took over %ss for %r; answered 'still loading'",
                       SEARCH_TIME_LIMIT, q[:80])
        return jsonify({"query": q, "groups": {}, "mode": "loading", "hint": STILL_LOADING_HINT})
    # save=1 is sent for finished searches (the /search page), not for each
    # keystroke in the home box.
    if request.args.get("save") == "1":
        get_history().record("site", q, sum(len(g) for g in result["groups"].values()), "site")
    return jsonify(result)


@site_search_bp.route("/search/decks", methods=["GET"])
def deck_finder():
    """GET /api/search/decks?q=<plain words>&limit=10

    Suggests public tournament decks, staff picks and players' featured
    decks that play like the description. Never uses ranked decks.
    """
    q = request.args.get("q", "").strip()
    limit = max(1, min(request.args.get("limit", 10, type=int) or 10, 24))
    if len(q) < 3:
        return jsonify({"query": q, "mode": "none", "decks": []})
    if not _allow(_visitor(), DECK_FINDER_PER_MINUTE):
        return jsonify({"error": "Too many searches, try again in a minute."}), 429
    try:
        result = _page(get_finder().search, q, limit, "decks")
        mode = result.get("mode")
        if result.get("vectors"):
            mode = f"{mode}+vectors"
        if request.args.get("save") != "0" and not result["offset"] and mode != "loading":  # Everything logs one combined entry; "more" pages aren't new searches
            get_history().record("decks", q, len(result.get("decks", [])), mode)
        return jsonify(result)
    except Exception:
        logger.exception("deck finder failed")
        return jsonify({"query": q, "mode": "error", "decks": []}), 500


@site_search_bp.route("/search/players", methods=["GET"])
def player_finder():
    """GET /api/search/players?q=<plain words>&limit=10

    "A player who plays aggro Water" or "someone who plays Pathfinder":
    players scored from public profile data only (public Avatars section,
    public Card Stats, featured deck). Never ranked deck lists.
    """
    q = request.args.get("q", "").strip()
    limit = max(1, min(request.args.get("limit", 10, type=int) or 10, 24))
    if len(q) < 3:
        return jsonify({"query": q, "mode": "none", "players": []})
    if not _allow(_visitor(), DECK_FINDER_PER_MINUTE):
        return jsonify({"error": "Too many searches, try again in a minute."}), 429
    try:
        from services.player_finder import get_player_finder
        result = _page(get_player_finder().search, q, limit, "players")
        if request.args.get("save") != "0" and not result["offset"] and result.get("mode") != "loading":
            get_history().record("players", q, len(result.get("players", [])), result.get("mode"))
        return jsonify(result)
    except Exception:
        logger.exception("player finder failed")
        return jsonify({"query": q, "mode": "error", "players": []}), 500

@site_search_bp.route("/search/cards", methods=["GET"])
def card_finder():
    """GET /api/search/cards?q=<plain words>&limit=12

    "Aggro Fire cards", "cheap flyers": single cards scored against the
    style definitions in Admin > Search Styles. Popularity counts public
    decks only (Top 8, staff picks, featured decks).
    """
    q = request.args.get("q", "").strip()
    limit = max(1, min(request.args.get("limit", 12, type=int) or 12, 30))
    if len(q) < 3:
        return jsonify({"query": q, "mode": "none", "cards": []})
    if not _allow(_visitor(), DECK_FINDER_PER_MINUTE):
        return jsonify({"error": "Too many searches, try again in a minute."}), 429
    try:
        from services.card_finder import get_card_finder
        result = _page(get_card_finder().search, q, limit, "cards")
        if request.args.get("save") != "0" and not result["offset"] and result.get("mode") != "loading":
            get_history().record("cards", q, len(result.get("cards", [])), result.get("mode"))
        return jsonify(result)
    except Exception:
        logger.exception("card finder failed")
        return jsonify({"query": q, "mode": "error", "cards": []}), 500


@site_search_bp.route("/search/log", methods=["GET"])
def search_log():
    """GET /api/search/log?q=<text>&results=<n>

    The Everything tab's one saved entry, counting name matches plus the deck
    and player finder results it showed. Words only, no visitor details.
    """
    q = request.args.get("q", "").strip()
    results = max(0, min(request.args.get("results", 0, type=int) or 0, 1000))
    if len(q) >= 2 and _allow(f"log:{_visitor()}", 30):
        get_history().record("site", q, results, "everything")
    return jsonify({"ok": True})


@site_search_bp.route("/admin/searches", methods=["GET"])
@require_admin
def search_history_summary():
    """GET /api/admin/searches?days=30&kind=site|decks&limit=50

    Saved searches: most searched, searches that found nothing, newest.
    """
    days = max(1, min(request.args.get("days", 30, type=int) or 30, 365))
    kind = request.args.get("kind")
    limit = max(1, min(request.args.get("limit", 50, type=int) or 50, 200))
    return jsonify(get_history().summary(days, kind if kind in KINDS else None, limit))


@site_search_bp.route("/admin/search-styles", methods=["GET"])
@require_admin
def search_styles():
    """GET /api/admin/search-styles: what each play style means to search."""
    from services.deck_finder import KEYWORDS
    from services.style_definitions import CARD_TYPES, get_definitions
    return jsonify({"styles": get_definitions(), "card_types": list(CARD_TYPES), "keywords": sorted(KEYWORDS)})


def _audit_style(action: str, style: str, before: dict, after: dict) -> None:
    try:
        from repositories.audit import AuditRepository
        AuditRepository().log_action(
            session.get("user_id", 0), session.get("username", "API/localhost"), action,
            target_id=style, target_name=after.get("label"),
            previous_state={k: v for k, v in before.items() if k not in ("updated_at", "updated_by")},
            new_state={k: v for k, v in after.items() if k not in ("updated_at", "updated_by")},
            details=f"Search style {style}: {'reset to default' if action.endswith('reset') else 'edited'}",
        )
    except Exception:
        logger.warning("search styles: audit log failed", exc_info=True)


@site_search_bp.route("/admin/search-styles/<style>", methods=["PUT"])
@require_admin
def save_search_style(style):
    """PUT /api/admin/search-styles/<style> {description, types, min_cost, max_cost, words, keywords, prefer_attack}"""
    from services.style_definitions import DEFAULTS, get_definitions, save_definition
    if style not in DEFAULTS:
        return jsonify({"error": "Unknown style"}), 404
    data = request.get_json(silent=True) or {}
    before = get_definitions()[style]
    after = save_definition(style, data, session.get("username"))
    _audit_style("web_search_style_edit", style, before, after)
    if before.get("description") != after.get("description"):
        get_finder().forget_readings(style)  # new meaning: read questions again
    return jsonify({"style": style, "definition": after})


@site_search_bp.route("/admin/search-styles/<style>", methods=["DELETE"])
@require_admin
def reset_search_style(style):
    """DELETE /api/admin/search-styles/<style>: back to the default meaning."""
    from services.style_definitions import DEFAULTS, get_definitions, reset_definition
    if style not in DEFAULTS:
        return jsonify({"error": "Unknown style"}), 404
    before = get_definitions()[style]
    after = reset_definition(style)
    _audit_style("web_search_style_reset", style, before, after)
    if before.get("description") != after.get("description"):
        get_finder().forget_readings(style)
    return jsonify({"style": style, "definition": after})
