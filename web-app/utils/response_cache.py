"""Share finished JSON responses of busy public endpoints between workers.

The season leaderboards, the home page's season top players and the avatar
honours rebuild the whole season from match_records.db on every call. They
had per-worker caches keyed on the database file's modified time, but the bot
writes that file many times a minute (queue status, pairings, confirmations),
so those caches were almost never hit: each call cost 1-3 s, and the Play
Sorcery Online server polls some of them.

``shared_json_response`` saves a view's JSON for a short time in the shared
stats cache (services/shared_stats_cache.py): one worker builds it, every
worker serves it, and a stale copy is served while one background thread
refreshes it. Only requests whose query args are all known and well formed
are saved; anything else runs the view as before. Error and empty responses
are never saved.
"""
from __future__ import annotations

import functools
import re

from flask import current_app, jsonify, request

from services.shared_stats_cache import SharedStatsCache, StatsBuilding


def shared_json_response(cache: SharedStatsCache, allowed_args: dict[str, str] | None = None):
    """Decorator: serve a saved copy of the view's JSON from ``cache``.

    ``allowed_args`` maps each query arg the view accepts to a regex its value
    must fully match for the request to be cached.
    """
    patterns = {k: re.compile(v) for k, v in (allowed_args or {}).items()}

    def decorate(view):
        @functools.wraps(view)
        def wrapper(*args, **kwargs):
            params = request.args.to_dict()
            if any(k not in patterns or not patterns[k].fullmatch(v) for k, v in params.items()):
                return view(*args, **kwargs)
            app = current_app._get_current_object()
            url = request.full_path
            built = {}

            def build():
                # Runs on a background thread: give the view its own request.
                with app.test_request_context(url):
                    resp = app.make_response(view(*args, **kwargs))
                if resp.status_code != 200:
                    return None
                data = resp.get_json(silent=True)
                built["data"] = data
                return data if data else None

            key = (view.__name__, tuple(sorted(kwargs.items())), tuple(sorted(params.items())))
            try:
                data = cache.get(key, build)
            except StatsBuilding:
                return view(*args, **kwargs)
            if data is None:
                if built.get("data") is not None:
                    return jsonify(built["data"])
                return view(*args, **kwargs)
            return jsonify(data)

        wrapper.cache_target = (view, cache)
        return wrapper

    return decorate
