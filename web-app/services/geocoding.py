"""Geocoding for Explorer applications via OpenStreetMap Nominatim.

Nominatim is free and needs no API key, but it asks callers to identify
themselves and to stay under roughly one request per second. We only geocode
once per application (at submission, or on an explicit admin retry) and cache
the result on the row, so normal page loads never touch the service.
"""

import logging
import re
import threading
import time

import requests

from services.us_states import STATE_NAMES, is_us_country, us_state_code

logger = logging.getLogger(__name__)

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"

# Nominatim's usage policy requires a real identifying User-Agent.
USER_AGENT = "SummitSorceryBot/1.0 (Explorer Series application map)"

REQUEST_TIMEOUT_S = 10

# Nominatim allows ~1 request/second. Serialise calls and space them out.
_MIN_INTERVAL_S = 1.1
_rate_lock = threading.Lock()
_last_request_at = 0.0


def _throttle():
    global _last_request_at
    wait = _MIN_INTERVAL_S - (time.monotonic() - _last_request_at)
    if wait > 0:
        time.sleep(wait)
    _last_request_at = time.monotonic()


def build_query(city: str | None, state: str | None, country: str | None) -> str:
    """Join the location parts an applicant gave us into a search string."""
    parts = [p.strip() for p in (city, state, country) if p and p.strip()]
    return ", ".join(parts)


def _search(params: dict, label: str) -> list | None:
    """One throttled Nominatim search. None when the service fails."""
    try:
        with _rate_lock:
            _throttle()
            response = requests.get(
                NOMINATIM_URL,
                params={**params, "format": "json"},
                headers={"User-Agent": USER_AGENT},
                timeout=REQUEST_TIMEOUT_S,
            )
        response.raise_for_status()
        return response.json()
    except Exception as exc:
        logger.warning("Geocoding failed for %r: %s", label, exc)
        return None


def _coords(result: dict, label: str) -> tuple[float, float] | None:
    try:
        return float(result["lat"]), float(result["lon"])
    except (KeyError, TypeError, ValueError) as exc:
        logger.warning("Unexpected geocoding payload for %r: %s", label, exc)
        return None


def _in_state(result: dict, code: str) -> bool:
    """True when a Nominatim result sits in the given US state."""
    address = result.get("address") or {}
    iso = address.get("ISO3166-2-lvl4") or ""
    if iso:
        return iso.upper() == f"US-{code}"
    # Older payloads without the ISO field: compare the state name.
    return (address.get("state") or "").strip().lower() == STATE_NAMES[code].lower()


def _geocode_us(city: str | None, code: str) -> tuple[float, float] | None:
    """Find a US city, only accepting a place inside the named state.

    A free-text search for "Canton, MI" once came back as Canton, Mississippi,
    so the state is spelled out, the search is held to the US, and any result
    from a different state is thrown away.
    """
    state_name = STATE_NAMES[code]
    label = ", ".join(p for p in ((city or "").strip(), code) if p)
    searches = []
    if city and city.strip():
        searches.append({"city": city.strip(), "state": state_name, "country": "United States"})
        searches.append({"q": f"{city.strip()}, {state_name}, United States"})
    else:
        searches.append({"state": state_name, "country": "United States"})

    for params in searches:
        results = _search({**params, "countrycodes": "us", "addressdetails": 1, "limit": 5}, label)
        if results is None:
            return None  # service down: don't hammer it with the fallback
        for result in results:
            if _in_state(result, code):
                return _coords(result, label)
    logger.info("No geocoding result inside %s for %r", code, label)
    return None


def geocode_location(
    city: str | None, state: str | None, country: str | None = None
) -> tuple[float, float] | None:
    """Resolve a city/state/country to (latitude, longitude).

    Returns None when the location is blank, not found, or the service is
    unreachable — geocoding is best-effort and must never block a submission.
    US locations are checked against their state, so a pin never lands in
    the wrong one.
    """
    code = us_state_code(state) if is_us_country(country) else None
    if code:
        return _geocode_us(city, code)

    query = build_query(city, state, country)
    if not query:
        return None

    results = _search({"q": query, "limit": 1}, query)
    if not results:
        if results is not None:
            logger.info("No geocoding result for %r", query)
        return None
    return _coords(results[0], query)


# "Suite 1A", "Ste 205", "Unit 3", "#4" confuse Nominatim, which maps
# buildings, not the shops inside them.
_UNIT_RE = re.compile(
    r"(?:^|,?\s+|,)(?:\b(?:suite|ste|unit|apt|room|rm|floor|fl)\b\.?\s*|#\s*)[\w-]+\s*(?=,|$)",
    re.IGNORECASE,
)


_TRAILING_COUNTRY_RE = re.compile(
    r",\s*(?:us|usa|u\.s\.a?\.?|united states(?: of america)?)\s*$", re.IGNORECASE
)


def clean_street_address(address: str | None) -> str:
    """Tidy a typed street address for lookup: no suite numbers, single spaces."""
    text = _UNIT_RE.sub("", (address or "").strip())
    text = re.sub(r"\s*,\s*,+", ",", text)
    return re.sub(r"\s+", " ", text).strip(" ,")


def geocode_address(
    address: str | None, city: str | None, state: str | None, country: str | None = None
) -> tuple[float, float] | None:
    """Resolve a store's street address to (latitude, longitude).

    Applications only give a town, so every store in one town used to share
    the town's centre pin. This finds the shop itself. US results must sit in
    the applicant's state, like city lookups. Returns None when the address is
    blank or can't be found, so callers fall back to the town.
    """
    street = clean_street_address(address)
    if not street:
        return None

    code = us_state_code(state) if is_us_country(country) else None
    if code:
        state_name = STATE_NAMES[code]
        lowered = street.lower()
        # A full address ("922 N Killingsworth St, Portland, OR 97217") already
        # names the town; a bare street needs it added.
        street = _TRAILING_COUNTRY_RE.sub("", street).strip(" ,")
        lowered = street.lower()
        if city and city.strip() and city.strip().lower() in lowered:
            query = street
        else:
            town = f", {city.strip()}" if city and city.strip() else ""
            query = f"{street}{town}, {state_name}"
        first_part = street.split(",")[0].strip()
        searches = [{"q": query}]
        if city and city.strip() and first_part and first_part != street:
            searches.append({"street": first_part, "city": city.strip(),
                             "state": state_name, "country": "United States"})
        for params in searches:
            results = _search(
                {**params, "countrycodes": "us", "addressdetails": 1, "limit": 5}, query
            )
            if results is None:
                return None
            for result in results:
                if _in_state(result, code):
                    return _coords(result, query)
        logger.info("No address result inside %s for %r", code, query)
        return None

    parts = [street]
    for extra in (city, state, country):
        if extra and extra.strip() and extra.strip().lower() not in street.lower():
            parts.append(extra.strip())
    query = ", ".join(parts)
    results = _search({"q": query, "limit": 1}, query)
    if not results:
        return None
    return _coords(results[0], query)
