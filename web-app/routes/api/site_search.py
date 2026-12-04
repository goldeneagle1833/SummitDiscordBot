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

from flask import Blueprint, jsonify, request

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


@site_search_bp.route("/search", methods=["GET"])
def site_search():
    """GET /api/search?q=<text>&types=players,cards,...&limit=5"""
    q = request.args.get("q", "")
    types = {t for t in request.args.get("types", "").split(",") if t in TYPES} or None
    limit = max(1, min(request.args.get("limit", 5, type=int) or 5, 20))
    result = search_site(q, types, limit)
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
        result = get_finder().search(q, limit)
        mode = result.get("mode")
        if result.get("vectors"):
            mode = f"{mode}+vectors"
        if request.args.get("save") != "0":  # the Everything tab logs one combined entry instead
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
        result = get_player_finder().search(q, limit)
        if request.args.get("save") != "0":
            get_history().record("players", q, len(result.get("players", [])), result.get("mode"))
        return jsonify(result)
    except Exception:
        logger.exception("player finder failed")
        return jsonify({"query": q, "mode": "error", "players": []}), 500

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
