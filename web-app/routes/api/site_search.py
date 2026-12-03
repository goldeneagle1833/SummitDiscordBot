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
from services.site_search import TYPES, search_site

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
    return jsonify(search_site(q, types, limit))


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
        return jsonify(get_finder().search(q, limit))
    except Exception:
        logger.exception("deck finder failed")
        return jsonify({"query": q, "mode": "error", "decks": []}), 500
