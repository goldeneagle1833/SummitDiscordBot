"""Rainbow Foil Winners: every rainbow foil prize given at the big paper events.

Shown on the Top 8 page under its "Rainbow Foil Winners" tab. The list itself
is static (data/rainbow_foil_winners.json, typed in from Bruce's spreadsheet):
which avatars won a foil at each event and who won it, where known.

What is worked out on read is the Summit profile behind each name, in this order:
1. A "user_id" written next to the name in the JSON file (set by hand).
2. A rainbow foil badge an admin already awarded for that event and avatar
   (event_avatar_badges, see services/event_avatar_badges.py), when the
   badge holder's names fit the winner's name, or when the event has just
   one winner and one badge on that avatar.
3. The same name matching as the paper finish badges (services/paper_finishes.py):
   admin links, approved Sorcery TCG names, then one exact name match
   (names under 4 letters never match on their own).

Nothing here calls an outside service; it reads the JSON file and our own
databases, and keeps the answer for a few minutes.
"""

import json
import logging
import re
import sqlite3
import threading
import time

import webapp_config
from repositories.events import EventRepository
from services import paper_finishes as pf

logger = logging.getLogger(__name__)

DATA_PATH = webapp_config.BASE_DIR / "data" / "rainbow_foil_winners.json"
CACHE_SECONDS = 600

_cache = {"at": 0.0, "data": None}
_cache_lock = threading.Lock()

# "Andreas S", "Jarrod S": a first name and an initial, too loose to match on.
_REAL_NAME = re.compile(r"^[A-Za-z]+ [A-Za-z]\.?$")


def reset_cache() -> None:
    with _cache_lock:
        _cache["at"] = 0.0
        _cache["data"] = None


def _load() -> dict:
    with open(DATA_PATH, encoding="utf-8") as f:
        return json.load(f)


def name_parts(name: str) -> list[str]:
    """Names to try for one spreadsheet name.

    'Bev (Tyler L)' -> ['Bev (Tyler L)', 'Bev']; the bracketed real name is
    only tried when it looks like a handle ('Will(minorexplosion)19' ->
    'minorexplosion'), not a first name and initial.
    """
    name = (name or "").strip()
    if not name:
        return []
    parts = [name]
    m = re.match(r"^(.*?)\s*\((.*?)\)", name)
    if m:
        handle, inner = m.group(1).strip(), m.group(2).strip()
        if handle:
            parts.append(handle)
        if inner and " " not in inner and not _REAL_NAME.match(inner) and (
                any(c.isdigit() for c in inner) or inner == inner.lower()):
            parts.append(inner)
    return parts


def _matches(groups: list[list[str]], *texts) -> bool:
    keys = [pf.name_key(t) for t in texts if t]
    for words in groups or []:
        need = [pf.name_key(w) for w in words if pf.name_key(w)]
        if need and any(all(w in key for w in need) for key in keys):
            return True
    return False


def _stored_badges() -> list[dict]:
    try:
        conn = sqlite3.connect(str(webapp_config.MATCH_RECORDS_DB_PATH))
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute("SELECT * FROM event_avatar_badges").fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return []
    return [dict(r) for r in rows]


def _top8_events() -> list[dict]:
    try:
        return EventRepository().get_all_events() or []
    except Exception as e:
        logger.warning("Rainbow foils: could not list Top 8 events: %s", e)
        return []


def _build() -> dict:
    data = _load()
    players = pf._summit_players()
    index = pf._name_index(players)
    linked, rejected, _assignments, _settings = pf._decisions()
    claimed = pf._claims()
    stored = _stored_badges()
    top8 = _top8_events()

    def user_keys(user_id):
        entry = players.get(pf.bare_id(user_id)) or {}
        return {pf.name_key(n) for n in entry.get("names", ()) if pf.name_key(n)}

    def by_name(name):
        parts = name_parts(name)
        result = {"folder": "", "deck_id": None, "names": parts, "shared_uploader": False}
        found = pf._resolve(result, index, linked, rejected, {}, claimed)
        if found.get("status") in pf.EARNS_BADGE and found.get("user_id"):
            return found["user_id"], found["status"]
        return None, None

    def profile(user_id, how):
        user_id = pf.bare_id(user_id)
        return {
            "user_id": user_id,
            "profile_name": (players.get(user_id) or {}).get("name"),
            "matched_by": how,
        }

    events_out = []
    total = 0
    on_sheet = set()  # stored badges that belong to an event on the sheet
    for ev in data.get("events", []):
        groups = ev.get("match") or []
        badges = []
        for i, b in enumerate(stored):
            if b.get("user_id") and _matches(groups, b.get("event_name"), b.get("folder"), b.get("event_folder")):
                badges.append(b)
                on_sheet.add(i)
        used = set()

        folder, event_date = None, None
        for t in top8:
            if _matches(groups, t.get("folder"), t.get("name")):
                folder, event_date = t.get("folder"), t.get("event_date")
                break

        def from_badges(name, avatar=None):
            keys = {pf.name_key(p) for p in name_parts(name)} - {""}
            for i, b in enumerate(badges):
                if i in used or (avatar and b["avatar"] != avatar):
                    continue
                if keys & user_keys(b["user_id"]):
                    used.add(i)
                    return b["user_id"]
            return None

        winners = []
        for w in ev.get("winners", []):
            avatar, name = w.get("avatar"), w.get("player")
            row = {"avatar": avatar, "player": name, "user_id": None, "profile_name": None, "matched_by": None}
            if name:
                if w.get("user_id"):
                    row.update(profile(w["user_id"], "set"))
                else:
                    uid = from_badges(name, avatar)
                    if not uid:
                        same_avatar = [x for x in ev.get("winners", []) if x.get("avatar") == avatar and x.get("player")]
                        open_badges = [i for i, b in enumerate(badges) if i not in used and b["avatar"] == avatar]
                        if len(same_avatar) == 1 and len(open_badges) == 1:
                            used.add(open_badges[0])
                            uid = badges[open_badges[0]]["user_id"]
                    if uid:
                        row.update(profile(uid, "foil_badge"))
                    else:
                        uid, how = by_name(name)
                        if uid:
                            row.update(profile(uid, how))
            winners.append(row)

        extras = []
        for p in ev.get("extra_players", []):
            item = p if isinstance(p, dict) else {"player": p}
            name = item.get("player")
            row = {"player": name, "user_id": None, "profile_name": None, "matched_by": None}
            if item.get("user_id"):
                row.update(profile(item["user_id"], "set"))
            else:
                uid = from_badges(name)
                if uid:
                    row.update(profile(uid, "foil_badge"))
                else:
                    uid, how = by_name(name)
                    if uid:
                        row.update(profile(uid, how))
            extras.append(row)

        total += len(winners)
        events_out.append({
            "key": ev.get("key"),
            "name": ev.get("name"),
            "year": ev.get("year"),
            "folder": folder,
            "event_date": event_date,
            "source": "sheet",
            "foils": len(winners),
            "winners": winners,
            "extra_players": extras,
        })

    # Foil badges awarded on the site for events that are not on the sheet
    # (newer events, foils given by hand): shown as their own events.
    top8_folders = {t.get("folder") for t in top8}
    extra_events = {}
    for i, b in enumerate(stored):
        if i in on_sheet or not b.get("user_id"):
            continue
        name = b.get("event_name") or b.get("folder")
        key = pf.name_key(name)
        ev = extra_events.get(key)
        if ev is None:
            manual = str(b.get("folder") or "").startswith("manual-foil-")
            folder = b.get("event_folder") if manual else b.get("folder")
            ev = extra_events[key] = {
                "key": f"badges-{key}",
                "name": name,
                "year": int(b["event_date"][:4]) if (b.get("event_date") or "")[:4].isdigit() else None,
                "folder": folder if folder in top8_folders else None,
                "event_date": b.get("event_date"),
                "source": "badges",
                "winners": [],
                "extra_players": [],
            }
        ev["winners"].append({"avatar": b.get("avatar"), **profile(b["user_id"], "foil_badge"),
                              "player": (players.get(pf.bare_id(b["user_id"])) or {}).get("name") or "Summit player"})
    for ev in extra_events.values():
        ev["winners"].sort(key=lambda w: (w["avatar"] or "", w["player"] or ""))
        ev["foils"] = len(ev["winners"])
        total += ev["foils"]
        events_out.append(ev)

    # Oldest first (the page shows newest first)
    # (by year, then date; sheet events with no date keep the sheet's order)
    events_out.sort(key=lambda e: (str(e.get("year") or (e.get("event_date") or "")[:4]), e.get("event_date") or ""))
    return {"events": events_out, "total_foils": total}


def get_winners() -> dict:
    """{"events": [...], "total_foils": n}, cached for a few minutes."""
    now = time.monotonic()
    with _cache_lock:
        if _cache["data"] is not None and now - _cache["at"] < CACHE_SECONDS:
            return _cache["data"]
    data = _build()
    with _cache_lock:
        _cache["data"] = data
        _cache["at"] = now
    return data
