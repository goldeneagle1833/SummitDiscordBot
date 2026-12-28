"""Turn a visitor's typed place into map coordinates, with no outside calls.

The Explorer Series Events page filters events "within X miles of" a place the
visitor types. Looking that up must not call a web service per visitor, so this
uses the bundled US ZIP code list (``zipcodes`` package, MIT, data CC BY 4.0):

- a 5-digit ZIP anywhere in the text ("50701", "123 Main St, Waterloo, IA 50701")
- "City, ST" or "City, State" (the middle of that town's ZIP codes)

Anything else returns None and the page asks for a ZIP code instead.
"""

import re
from functools import lru_cache

from services.us_states import us_state_code

_ZIP_RE = re.compile(r"\b(\d{5})(?:-\d{4})?\b")
MAX_QUERY_LENGTH = 200


@lru_cache(maxsize=1024)
def _zip_point(zip_code: str):
    import zipcodes

    try:
        rows = zipcodes.matching(zip_code)
    except Exception:
        return None
    for row in rows:
        try:
            return float(row["lat"]), float(row["long"]), f"{row['city']}, {row['state']} {zip_code}"
        except (KeyError, TypeError, ValueError):
            continue
    return None


@lru_cache(maxsize=1024)
def _city_point(city: str, state_code: str):
    import zipcodes

    try:
        rows = zipcodes.filter_by(city=city, state=state_code)
    except Exception:
        return None
    points = []
    for row in rows:
        try:
            points.append((float(row["lat"]), float(row["long"])))
        except (KeyError, TypeError, ValueError):
            continue
    if not points:
        return None
    lat = sum(p[0] for p in points) / len(points)
    lng = sum(p[1] for p in points) / len(points)
    return lat, lng, f"{rows[0]['city']}, {state_code}"


def locate(query: str | None) -> dict | None:
    """{latitude, longitude, label} for a ZIP code or "City, State", else None."""
    text = (query or "").strip()[:MAX_QUERY_LENGTH]
    if not text:
        return None
    match = _ZIP_RE.search(text)
    if match:
        found = _zip_point(match.group(1))
        if found:
            return {"latitude": found[0], "longitude": found[1], "label": found[2]}
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if len(parts) >= 2:
        # "City, ST" or "123 Main St, City, ST 12345": the state is the last
        # part (minus any ZIP), the town the one before it.
        state_text = _ZIP_RE.sub("", parts[-1]).strip()
        code = us_state_code(state_text)
        if code:
            city = parts[-2].title()
            found = _city_point(city, code)
            if found:
                return {"latitude": found[0], "longitude": found[1], "label": found[2]}
    return None

