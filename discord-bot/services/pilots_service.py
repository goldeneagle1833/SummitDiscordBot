"""Business logic for pilots (feature flags) with in-memory cache."""

import logging
import time

from repositories.pilots_repo import get_all_pilots, get_pilot, set_pilot

logger = logging.getLogger("discord_bot")

# In-memory cache: {name: bool}. Re-read from the database every
# CACHE_SECONDS, because the website's Admin > Pilots page writes the same
# table: without the re-read the bot kept the switches it saw at start-up.
CACHE_SECONDS = 30
_cache: dict[str, bool] = {}
_cache_loaded = False
_cache_loaded_at = 0.0


def _load_cache():
    """Load all pilots from DB into memory cache."""
    global _cache, _cache_loaded, _cache_loaded_at
    pilots = get_all_pilots()
    _cache = {p["name"]: p["enabled"] for p in pilots}
    _cache_loaded = True
    _cache_loaded_at = time.monotonic()


def is_pilot_active(name: str) -> bool:
    """Check if a pilot is active. Returns False if pilot doesn't exist."""
    if not _cache_loaded or time.monotonic() - _cache_loaded_at >= CACHE_SECONDS:
        try:
            _load_cache()
        except Exception:
            # Keep the last known switches if the database is briefly locked
            logger.warning("Could not re-read pilots; using cached values", exc_info=True)
            if not _cache_loaded:
                return False
    return _cache.get(name, False)


def enable_pilot(name: str):
    """Enable a pilot and update cache."""
    set_pilot(name, True)
    _cache[name] = True
    logger.info("Pilot '%s' enabled", name)


def disable_pilot(name: str):
    """Disable a pilot and update cache."""
    set_pilot(name, False)
    _cache[name] = False
    logger.info("Pilot '%s' disabled", name)


def list_pilots() -> list[dict]:
    """Return all pilots from DB (refreshes cache)."""
    _load_cache()
    return get_all_pilots()
