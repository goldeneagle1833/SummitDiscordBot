"""Where an Explorer application's pin goes on the map.

Applications used to be pinned on their town alone, so every store in one
town shared the town's centre pin (FAB Foundry and The Portland Game Store
both sat in downtown Portland, at neither shop). The pin now goes, best first:

1. the store address the applicant typed,
2. the store's own spot from its sorcerytcg.com page (coordinates when the
   page has them, else its street address),
3. the town, as before.

A lookup that finds nothing never clears a pin that is already there.
"""

import logging
import sqlite3
import threading

import webapp_config

logger = logging.getLogger(__name__)

# One-time pass that reads every linked store's sorcerytcg.com address and
# moves existing pins onto the shop.
STORE_PIN_BACKFILL_KEY = "applicant_store_pins_v1"

_ADDRESS_PARTS = (
    ("line1", "address1", "addressLine1", "street", "street1", "streetAddress"),
    ("line2", "address2", "addressLine2", "street2"),
    ("city", "locality", "town"),
    ("state", "region", "province", "administrativeArea"),
    ("postalCode", "postal_code", "zip", "zipCode", "postcode"),
    ("country", "countryCode"),
)


def address_text(value) -> str:
    """A sorcerytcg.com store address as one line, whatever shape it came in."""
    if not value:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        for key in ("formatted", "formattedAddress", "full", "text", "label"):
            if isinstance(value.get(key), str) and value[key].strip():
                return value[key].strip()
        parts = []
        for names in _ADDRESS_PARTS:
            for name in names:
                part = value.get(name)
                if isinstance(part, (str, int)) and str(part).strip():
                    parts.append(str(part).strip())
                    break
        return ", ".join(parts)
    return ""


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number


def store_coordinates(info) -> tuple[float, float] | None:
    """Latitude/longitude from a sorcerytcg.com store payload, if it has them.

    Looks at the store itself and one level down (location, address, geo).
    """
    if not isinstance(info, dict):
        return None
    places = [info] + [info.get(k) for k in ("location", "address", "geo", "coordinates")]
    for place in places:
        if not isinstance(place, dict):
            continue
        lat = next((_number(place[k]) for k in ("latitude", "lat") if k in place), None)
        lng = next((_number(place[k]) for k in ("longitude", "lng", "lon") if k in place), None)
        if lat is None or lng is None:
            continue
        if -90 <= lat <= 90 and -180 <= lng <= 180 and (lat, lng) != (0.0, 0.0):
            return lat, lng
    return None


def _connect(db_path=None):
    conn = sqlite3.connect(str(db_path or webapp_config.EXPLORER_DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def save_store_location(application_id, address, coords, db_path=None) -> None:
    """Keep what sorcerytcg.com says about where the store is."""
    lat, lng = coords if coords else (None, None)
    with _connect(db_path) as conn:
        conn.execute(
            """UPDATE explorer_applications
               SET lgs_address = ?, lgs_latitude = ?, lgs_longitude = ?
               WHERE id = ?""",
            (address or None, lat, lng, application_id),
        )
        conn.commit()


def best_pin(row: dict, geocode_address=None, geocode_city=None):
    """Work out (coords, source) for one application row.

    source is "store_address", "sorcerytcg", "sorcerytcg_address" or "town".
    coords is None when nothing could be found.
    """
    if geocode_address is None or geocode_city is None:
        from services import geocoding
        geocode_address = geocode_address or geocoding.geocode_address
        geocode_city = geocode_city or geocoding.geocode_location

    city, state, country = row.get("city"), row.get("state"), row.get("country")

    typed = (row.get("store_address") or "").strip()
    if typed:
        coords = geocode_address(typed, city, state, country)
        if coords:
            return coords, "store_address"

    lat, lng = row.get("lgs_latitude"), row.get("lgs_longitude")
    if lat is not None and lng is not None:
        return (lat, lng), "sorcerytcg"

    listed = (row.get("lgs_address") or "").strip()
    if listed:
        coords = geocode_address(listed, city, state, country)
        if coords:
            return coords, "sorcerytcg_address"

    if city or state:
        coords = geocode_city(city, state, country)
        if coords:
            return coords, "town"
    return None, None


def place_pin(application_id, db_path=None, geocode_address=None, geocode_city=None):
    """Re-place one application's pin. Returns (coords, source); never raises."""
    try:
        with _connect(db_path) as conn:
            row = conn.execute(
                "SELECT * FROM explorer_applications WHERE id = ?", (application_id,)
            ).fetchone()
        if not row:
            return None, None
        coords, source = best_pin(dict(row), geocode_address, geocode_city)
        if coords:
            with _connect(db_path) as conn:
                conn.execute(
                    """UPDATE explorer_applications
                       SET latitude = ?, longitude = ?, geocoded_at = datetime('now')
                       WHERE id = ?""",
                    (coords[0], coords[1], application_id),
                )
                conn.commit()
        return coords, source
    except Exception:
        logger.exception("Placing the pin failed for Explorer application %s", application_id)
        return None, None


def place_pin_in_background(application_id) -> None:
    """Nominatim is rate limited and can be slow; keep it off the request path."""
    threading.Thread(target=place_pin, args=(application_id,), daemon=True).start()


def _claim_backfill(db_path=None) -> bool:
    with _connect(db_path) as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO explorer_settings (key, value) VALUES (?, 'started')",
            (STORE_PIN_BACKFILL_KEY,),
        )
        conn.commit()
        return cur.rowcount == 1


def backfill_store_pins(db_path=None, fetch_store=None, geocode_address=None,
                        geocode_city=None) -> list[dict]:
    """Read each linked store's location once and move its pin onto the shop.

    `fetch_store(url)` returns the sorcerytcg.com store payload; injectable
    for tests. Returns one entry per pin that moved.
    """
    if fetch_store is None:
        from services.explorer import ExplorerService
        fetch_store = ExplorerService().fetch_store_info_for_url

    with _connect(db_path) as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM explorer_applications ORDER BY id"
        ).fetchall()]

    moved = []
    for row in rows:
        url = (row.get("lgs_url") or "").strip()
        if url.lower().startswith("http") and not row.get("lgs_address"):
            try:
                info = fetch_store(url)
            except Exception as exc:
                logger.info("Store lookup failed for application %s: %s", row["id"], exc)
                info = None
            if info:
                address = address_text(info.get("address"))
                coords = store_coordinates(info)
                save_store_location(row["id"], address, coords, db_path)
                row.update(lgs_address=address or None,
                           lgs_latitude=coords[0] if coords else None,
                           lgs_longitude=coords[1] if coords else None)

        if not (row.get("store_address") or row.get("lgs_address")
                or row.get("lgs_latitude") is not None):
            continue  # nothing better than the town to go on
        before = (row.get("latitude"), row.get("longitude"))
        coords, source = place_pin(row["id"], db_path, geocode_address, geocode_city)
        if coords and source != "town" and tuple(coords) != before:
            moved.append({"id": row["id"], "store": row.get("lgs_name"),
                          "from": before, "to": coords, "source": source})
            logger.info("Explorer application %s pin moved to the store: %s", row["id"], moved[-1])
    return moved


def backfill_store_pins_once(db_path=None) -> bool:
    """Start the one-time store pin pass in the background, if it hasn't run."""
    if not _claim_backfill(db_path):
        return False

    def run():
        try:
            moved = backfill_store_pins(db_path)
            value = f"done, {len(moved)} moved"
        except Exception:
            logger.exception("Explorer store pin backfill failed")
            value = "failed"
        with _connect(db_path) as conn:
            conn.execute(
                "UPDATE explorer_settings SET value = ?, updated_at = datetime('now') WHERE key = ?",
                (value, STORE_PIN_BACKFILL_KEY),
            )
            conn.commit()

    threading.Thread(target=run, daemon=True).start()
    return True
