"""Tidy Explorer application locations on startup.

Two jobs, both safe to run on every start:

* `normalize_states` turns every US applicant's typed state ("Michigan",
  "mich.", "mi") into its two-letter code, so the state filter and the map's
  per-state counts list each state once. Rows that are already tidy, and
  non-US rows, are left alone, so after the first run it changes nothing.

* `recheck_pins_once` re-geocodes US applications one time, with the stricter
  state-checked lookup, to move pins the old free-text search put in the
  wrong state (Canton, MI landed in Mississippi). A marker in
  explorer_settings makes sure it runs once in total, not once per worker
  or restart. A pin only moves when the new lookup finds the town inside the
  applicant's state; otherwise the old pin stays.
"""

import logging
import sqlite3
import threading

import webapp_config
from services.us_states import is_us_country, normalize_us_state, us_state_code

logger = logging.getLogger(__name__)

# v2: rerun once after US country spellings like "U.S" were recognised.
PIN_RECHECK_KEY = "applicant_pin_recheck_v2"

# About 5 km. Smaller moves are the same town, so leave the pin be.
_MOVE_THRESHOLD_DEG = 0.05


def _connect(db_path=None):
    conn = sqlite3.connect(str(db_path or webapp_config.EXPLORER_DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def normalize_states(db_path=None) -> list[tuple[int, str, str]]:
    """Rewrite US states to two-letter codes. Returns (id, old, new) per change."""
    changes = []
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, state, country FROM explorer_applications WHERE state IS NOT NULL"
        ).fetchall()
        for row in rows:
            new = normalize_us_state(row["state"], row["country"])
            if new != row["state"]:
                changes.append((row["id"], row["state"], new))
        for app_id, _old, new in changes:
            conn.execute("UPDATE explorer_applications SET state = ? WHERE id = ?", (new, app_id))
        conn.commit()
    for app_id, old, new in changes:
        logger.info("Explorer application %s state %r -> %r", app_id, old, new)
    return changes


def _claim_pin_recheck(db_path=None) -> bool:
    """Take the one-time marker. Only the first caller ever gets True."""
    with _connect(db_path) as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO explorer_settings (key, value) VALUES (?, 'started')",
            (PIN_RECHECK_KEY,),
        )
        conn.commit()
        return cur.rowcount == 1


def recheck_pins(db_path=None, geocode=None) -> list[dict]:
    """Re-geocode every US application with a state; move pins that were off.

    Returns one entry per moved pin. `geocode` is injectable for tests.
    """
    if geocode is None:
        from services.geocoding import geocode_location as geocode

    with _connect(db_path) as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM explorer_applications"
        ).fetchall()]

    moved = []
    for row in rows:
        if row.get("store_address") or row.get("lgs_address") or row.get("lgs_latitude") is not None:
            continue  # pinned on the store itself (services/explorer_pins.py)
        if not is_us_country(row["country"]) or not us_state_code(row["state"]):
            continue
        try:
            coords = geocode(row["city"], row["state"], row["country"])
        except Exception:
            logger.exception("Pin recheck failed for application %s", row["id"])
            continue
        if not coords:
            continue
        old_lat, old_lng = row["latitude"], row["longitude"]
        if (
            old_lat is not None and old_lng is not None
            and abs(old_lat - coords[0]) < _MOVE_THRESHOLD_DEG
            and abs(old_lng - coords[1]) < _MOVE_THRESHOLD_DEG
        ):
            continue
        with _connect(db_path) as conn:
            conn.execute(
                """UPDATE explorer_applications
                   SET latitude = ?, longitude = ?, geocoded_at = datetime('now')
                   WHERE id = ?""",
                (coords[0], coords[1], row["id"]),
            )
            conn.commit()
        entry = {"id": row["id"], "place": f"{row['city']}, {row['state']}",
                 "from": (old_lat, old_lng), "to": coords}
        moved.append(entry)
        logger.info("Explorer application %s pin moved: %s", row["id"], entry)
    return moved


def recheck_pins_once(db_path=None) -> bool:
    """Start the one-time pin recheck in the background, if it hasn't run.

    Nominatim allows one lookup a second, so this takes about a minute for
    sixty applications; it runs off the startup path.
    """
    if not _claim_pin_recheck(db_path):
        return False

    def run():
        try:
            moved = recheck_pins(db_path)
            value = f"done, {len(moved)} moved"
        except Exception:
            logger.exception("Explorer applicant pin recheck failed")
            value = "failed"
        with _connect(db_path) as conn:
            conn.execute(
                "UPDATE explorer_settings SET value = ?, updated_at = datetime('now') WHERE key = ?",
                (value, PIN_RECHECK_KEY),
            )
            conn.commit()

    threading.Thread(target=run, daemon=True).start()
    return True
