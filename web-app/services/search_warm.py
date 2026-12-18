"""Warm the search caches so no visitor waits for the first build.

Called once in the background when the search pool's worker starts
(gunicorn_search_config.post_worker_init). Each step fails on its own.
"""

import logging
import time

logger = logging.getLogger(__name__)


def warm_search_caches() -> None:
    from services import site_search
    from services.deck_finder import get_finder
    from services.player_affinity import get_affinity
    from services.player_finder import get_player_finder

    steps = [
        ("names", lambda: site_search._names.ensure()),
        ("deck index", lambda: get_finder()._ensure_index()),
        ("player data", lambda: get_affinity().ensure()),
        ("player profiles", lambda: get_player_finder()._card_profiles(get_finder(), get_affinity())),
    ]
    for name, step in steps:
        started = time.monotonic()
        try:
            step()
        except Exception:
            logger.warning("search warm-up: %s failed", name, exc_info=True)
        # Each step's time, so a slow one shows in search-error.log
        logger.info("search warm-up: %s took %.1fs", name, time.monotonic() - started)
