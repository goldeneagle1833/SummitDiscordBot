"""Sorcery TCG accounts players link to their own Summit profile.

sorcerytcg.com (Curiosa) has no sign-in Summit can use, so a player types
the name their Sorcery TCG account goes by (or picks it from an event's
player list). Event results carry that name, so from then on the player's
results at every event on the Top 8 page, and every badges-only event,
count as theirs: the ones already imported and the ones still to come.
Nothing is copied; results are matched when read (services/paper_finishes).

The name is typed, not proven, so every link waits for an admin:
- A request is "pending" until an admin approves or rejects it (Admin >
  Paper Tournament Badges > Linked accounts). Admins get a Discord DM for
  each one, and only approved names match results.
- When the name is already tied to another Summit player (another player
  linked or asked for it, an admin linked it to someone, or their results
  already match someone by name), the request is flagged with a warning
  and the DM says so. Approving it gives the name to the new player; the
  other player's link is turned down.
- A name an admin marked "not this player" for this player cannot be asked
  for. An admin's own calls still come first (a result given to a player),
  and an organiser who posted several decks in one top cut does not get
  them all by linking their name.

Names compare ignoring case, accents, spaces and punctuation (paper_finishes
.name_key), so "Peter The-Great" and "peterthegreat" are the same name. A
player can have up to MAX_NAMES names (approved or waiting), for an account
that was renamed, and unlinking frees the name at once.
"""

import logging
import threading

from repositories.events import EventRepository
from repositories.paper_links import PaperLinkRepository
from services import event_avatar_badges
from services import paper_finishes as pf

logger = logging.getLogger(__name__)

MAX_NAMES = 3
MAX_NAME_LENGTH = 60

# Who an event row counts for on the profile's event list: anything an admin
# or the player decided, plus same-name matches inside the top cut (those
# already earn a badge). A same-name match further down the field is not
# shown until the player links the name.
_EXPLICIT = {"assigned", "linked", "claimed"}

_cache = {}
_cache_lock = threading.Lock()


class LinkError(ValueError):
    """A link that cannot be made, with a reason the player can read."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


# -- every player at every event ------------------------------------------

def _top8_field() -> list[dict]:
    repo = EventRepository()
    rows = []
    for event in repo.get_all_events():
        try:
            field, _ = event_avatar_badges._field(repo, event["folder"])
        except Exception as e:  # one bad event must not hide the rest
            logger.warning("Could not read the field of %s: %s", event.get("folder"), e)
            continue
        cut = sum(1 for r in field if r["top_cut"])
        for r in field:
            rows.append({
                "folder": event["folder"],
                "event": event["name"],
                "event_date": event.get("event_date"),
                "event_date_display": event.get("event_date_display"),
                "place": r["place"],
                "top_cut": r["top_cut"],
                "label": pf.finish_label(r["place"]) if r["top_cut"] else None,
                "cut_size": cut,
                "players": len(field),
                "deck_id": r["deck_id"],
                "avatar": r["avatar"],
                "names": r["names"],
                "shared_uploader": r["shared_uploader"],
                "wins": r["wins"],
                "losses": r["losses"],
                "draws": r["draws"],
                "badge_only": False,
                "event_url": None,
            })
    return rows


def _badge_only_field() -> list[dict]:
    rows = []
    for event in PaperLinkRepository().get_badge_only_events():
        folder = pf.badge_only_folder(event["event_id"])
        standings = sorted(event.get("standings") or [], key=lambda p: p.get("standing") or 9999)
        cut = int(event.get("top_cut") or 0)
        for place, p in enumerate(standings, start=1):
            in_cut = place <= cut
            rows.append({
                "folder": folder,
                "event": event["name"],
                "event_date": event.get("event_date"),
                "event_date_display": pf.format_date_display(event.get("event_date")),
                "place": place,
                "top_cut": in_cut,
                "label": pf.finish_label(place) if in_cut else None,
                "cut_size": min(cut, len(standings)),
                "players": len(standings),
                "deck_id": p.get("registration_id") or f"place-{place}",
                "avatar": "",
                "names": [n for n in (p.get("display_name"), p.get("username")) if n and n != "Unknown"],
                "shared_uploader": False,
                "wins": p.get("wins"),
                "losses": p.get("losses"),
                "draws": p.get("draws"),
                "badge_only": True,
                "event_url": event["event_url"],
            })
    return rows


def all_field_rows() -> list[dict]:
    """Every player row of every event, cached on the event files."""
    repo = EventRepository()
    key = (pf._events_signature(repo), PaperLinkRepository().badge_only_signature())
    with _cache_lock:
        if _cache.get("key") == key:
            return _cache["rows"]
    rows = _top8_field() + _badge_only_field()
    with _cache_lock:
        _cache.clear()
        _cache.update(key=key, rows=rows)
    return rows


def reset_cache():
    with _cache_lock:
        _cache.clear()


def _forget_players():
    """Drop who-played-what after a link changes (the event rows stay)."""
    with _cache_lock:
        _cache.pop("players_key", None)
        _cache.pop("players", None)


def _matcher():
    """A function row -> _resolve result, with every decision loaded once."""
    players = pf._summit_players()
    index = pf._name_index(players)
    linked, rejected, assignments, _ = pf._decisions()
    claimed = pf._claims()
    return lambda row: pf._resolve(row, index, linked, rejected, assignments, claimed)


def _counts(row: dict, status: str) -> bool:
    return status in _EXPLICIT or (status == "auto" and row["top_cut"])


def _public(row: dict) -> dict:
    keys = ("folder", "event", "event_date", "event_date_display", "place", "top_cut", "label",
            "cut_size", "players", "avatar", "wins", "losses", "draws", "badge_only", "event_url")
    return {k: row[k] for k in keys}


# -- what the player sees ---------------------------------------------------

def preview(name: str) -> list[dict]:
    """Events where someone played under this name, newest first."""
    key = pf.name_key(name)
    if not key:
        return []
    found = {}
    for row in all_field_rows():
        if key in (pf.name_key(n) for n in row["names"]):
            current = found.get(row["folder"])
            if current is None or row["place"] < current["place"]:
                found[row["folder"]] = row
    rows = [_public(r) for r in found.values()]
    rows.sort(key=lambda r: r["event_date"] or "", reverse=True)
    return rows


def _events_by_player() -> dict:
    """{user_id: [event row, ...]} for every player, cached on the events and the databases."""
    rows = all_field_rows()
    key = (id(rows), pf._db_signature())
    with _cache_lock:
        if _cache.get("players_key") == key:
            return _cache["players"]
    resolve = _matcher()
    best = {}
    for row in rows:
        match = resolve(row)
        user_id = match.get("user_id")
        if not user_id or not _counts(row, match["status"]):
            continue
        mine = best.setdefault(user_id, {})
        current = mine.get(row["folder"])
        if current is None or row["place"] < current["place"]:
            mine[row["folder"]] = row
    out = {}
    for user_id, events in best.items():
        public = [_public(r) for r in events.values()]
        public.sort(key=lambda r: r["event_date"] or "", reverse=True)
        out[user_id] = public
    with _cache_lock:
        _cache.update(players_key=key, players=out)
    return out


def player_events(user_id) -> list[dict]:
    """The events a player played that count as theirs, one row each, newest first."""
    return _events_by_player().get(pf.bare_id(user_id), [])


def my_links(user_id) -> list[dict]:
    """This player's names: approved, waiting for an admin, or turned down."""
    user_id = pf.bare_id(user_id)
    out = []
    for row in PaperLinkRepository().get_account_links():
        if pf.bare_id(row["user_id"]) != user_id:
            continue
        out.append({
            "name_key": row["name_key"],
            "sorcery_name": row["sorcery_name"],
            "status": row["status"],
            "note": row["note"],
            "set_at": row["set_at"],
            "events": len(preview(row["sorcery_name"])),
        })
    return out


def conflicts(name_key: str, user_id) -> list[dict]:
    """Other Summit players this name is already tied to, and how.

    how: "linked" (approved for them), "requested" (they asked too),
    "admin" (an admin linked the name to them), "results" (event results
    under this name already match them by name).
    """
    user_id = pf.bare_id(user_id)
    found = {}

    def add(other, how):
        other = pf.bare_id(other)
        if other and other != user_id:
            found.setdefault(other, set()).add(how)

    for row in PaperLinkRepository().get_account_links():
        if row["name_key"] == name_key and row["status"] != "rejected":
            add(row["user_id"], "linked" if row["status"] == "approved" else "requested")
    for link in PaperLinkRepository().get_name_links():
        if link["name_key"] == name_key and link["status"] == "linked":
            add(link["user_id"], "admin")
    resolve = _matcher()
    for row in all_field_rows():
        if name_key in (pf.name_key(n) for n in row["names"]):
            match = resolve(row)
            if match.get("user_id") and match["status"] in pf.EARNS_BADGE:
                add(match["user_id"], "results")
    players = pf._summit_players()
    order = ("linked", "admin", "results", "requested")
    return [
        {"user_id": other,
         "name": (players.get(other) or {}).get("name") or f"Player {other}",
         "how": sorted(hows, key=order.index)}
        for other, hows in found.items()
    ]


HOW_TEXT = {
    "linked": "already has this name linked",
    "admin": "was linked to this name by an admin",
    "results": "already gets these results by name",
    "requested": "has also asked for this name",
}


def warning_text(found: list[dict]) -> str:
    return "; ".join(f"{c['name']} {' and '.join(HOW_TEXT[h] for h in c['how'])}" for c in found)


def claim(user_id, name: str, set_by: str | None = None, player_name: str | None = None) -> dict:
    """Ask to link a Sorcery TCG name to this player. Raises LinkError when it can't."""
    user_id = pf.bare_id(user_id)
    name = " ".join(str(name or "").split())
    key = pf.name_key(name)
    if not key:
        raise LinkError("empty", "Type the name your Sorcery TCG account goes by.")
    if len(name) > MAX_NAME_LENGTH:
        raise LinkError("too_long", "That name is too long.")

    repo = PaperLinkRepository()
    existing = repo.get_account_link(key, user_id)
    if existing and existing["status"] in ("approved", "pending"):
        return {"name_key": key, "sorcery_name": existing["sorcery_name"], "status": existing["status"],
                "conflict": False, "events": preview(existing["sorcery_name"])}
    for link in repo.get_name_links():
        if link["name_key"] == key and link["status"] != "linked" and pf.bare_id(link["user_id"]) == user_id:
            raise LinkError(
                "rejected",
                f'An admin marked "{name}" as not you. Send us feedback if that is a mistake.',
            )
    active = [l for l in my_links(user_id) if l["status"] != "rejected"]
    if not existing and len(active) >= MAX_NAMES:
        raise LinkError("too_many", f"You can link up to {MAX_NAMES} names. Unlink one first.")

    found = conflicts(key, user_id)
    repo.request_account_link(key, user_id, name, set_by=set_by)
    _notify_admins(name, player_name or set_by or f"Player {user_id}", user_id, found)
    return {"name_key": key, "sorcery_name": name, "status": "pending",
            "conflict": bool(found), "events": preview(name)}


def unlink(user_id, name_key: str) -> bool:
    """A player removes one of their names (or withdraws the request)."""
    removed = PaperLinkRepository().remove_account_link(name_key, pf.bare_id(user_id))
    if removed:
        pf.reset_cache()
        _forget_players()
    return removed


def approve(name_key: str, user_id, reviewed_by: str | None = None) -> dict | None:
    repo = PaperLinkRepository()
    row = repo.get_account_link(name_key, pf.bare_id(user_id))
    if not row or not repo.approve_account_link(name_key, row["user_id"], reviewed_by=reviewed_by):
        return None
    pf.reset_cache()
    _forget_players()
    row = repo.get_account_link(name_key, row["user_id"])
    _notify_player(row)
    return row


def reject(name_key: str, user_id, note: str | None = None, reviewed_by: str | None = None) -> dict | None:
    """Turn the request down, or take an approved name back."""
    repo = PaperLinkRepository()
    row = repo.get_account_link(name_key, pf.bare_id(user_id))
    if not row or not repo.reject_account_link(name_key, row["user_id"], note=note, reviewed_by=reviewed_by):
        return None
    pf.reset_cache()
    _forget_players()
    row = repo.get_account_link(name_key, row["user_id"])
    _notify_player(row)
    return row


def admin_rows(results: list[dict], who) -> list[dict]:
    """Every request for the admin page: waiting ones first with their warnings, newest first."""
    out = []
    for row in PaperLinkRepository().get_account_links():
        entry = {**row, "player": who(pf.bare_id(row["user_id"]))}
        entry["results"] = sum(
            1 for r in results
            if r["status"] == "claimed" and r["name_key"] == row["name_key"]
            and r.get("player") and r["player"]["user_id"] == pf.bare_id(row["user_id"])
        )
        entry["events"] = len(preview(row["sorcery_name"]))
        entry["conflicts"] = conflicts(row["name_key"], row["user_id"]) if row["status"] == "pending" else []
        out.append(entry)
    out.reverse()
    out.sort(key=lambda r: r["status"] != "pending")
    return out


# -- Discord DMs (same queue as the Top 8 submissions) ------------------------

REVIEW_PATH = "/admin/paper-badges?tab=accounts"


def _notify_admins(name: str, player_name: str, user_id: str, found: list[dict]):
    from services import event_submission_notifications as dm
    recipients = dm.reviewer_ids()
    if not recipients:
        return
    if found:
        subject = "Warning: Sorcery TCG name already tied to a profile"
        lines = [
            f"**{player_name}** asked to link the Sorcery TCG name **{name}** to their Summit profile.",
            "",
            f"⚠️ {warning_text(found)}.",
            "Approving gives the name to the new player and turns the other link down.",
        ]
    else:
        subject = "Sorcery TCG account link waiting for approval"
        lines = [f"**{player_name}** asked to link the Sorcery TCG name **{name}** to their Summit profile."]
    events = preview(name)
    lines += ["", f"Events under this name: {len(events)}"]
    lines += [f"- {e['event']} ({e['label'] or '#' + str(e['place'])})" for e in events[:5]]
    for rid in recipients:
        dm._queue(rid, subject, "\n".join(lines), REVIEW_PATH, "reviewer")


def _notify_player(row: dict | None):
    if not row or not str(row["user_id"]).isdigit():
        return  # only Discord logins can be DMed
    from services import event_submission_notifications as dm
    if row["status"] == "approved":
        body = (f'Your Sorcery TCG name "{row["sorcery_name"]}" was approved. '
                "Your results under that name now show on your Summit profile.")
    else:
        body = f'Your Sorcery TCG name "{row["sorcery_name"]}" was not linked to your Summit profile.'
        if row.get("note"):
            body += "\n\nNote from the Summit:\n> " + row["note"].replace("\n", "\n> ")
    dm._queue(str(row["user_id"]), "Your Sorcery TCG account link", body, "/me/link-sorcery", "author")


# -- event pages --------------------------------------------------------------

def event_link_status(folder: str, user_id=None) -> dict:
    """For one event page: can a player link themselves here, and are they already in it?

    names: the field's names, best finish first, with whether each is
    already linked to someone (never who) and whether it is the viewer's.
    """
    rows = [r for r in all_field_rows() if r["folder"] == folder]
    if not rows:
        return {"available": False, "names": [], "you": None}
    user_id = pf.bare_id(user_id) if user_id else None
    resolve = _matcher()
    claimed = pf._claims()
    waiting = {r["name_key"] for r in PaperLinkRepository().get_account_links(status="pending")
               if user_id and pf.bare_id(r["user_id"]) == user_id}
    names, you = [], None
    for row in rows:
        if not row["names"]:
            continue
        match = resolve(row)
        mine = bool(user_id) and match.get("user_id") == user_id and _counts(row, match["status"])
        if mine and (you is None or row["place"] < you["place"]):
            you = _public(row)
        keys = [pf.name_key(n) for n in row["names"]]
        # A name is taken when it is linked to a player, by the player or an admin
        taken = any(k in claimed for k in keys) or match["status"] in ("linked", "assigned")
        names.append({
            "place": row["place"],
            "label": row["label"],
            "display_name": row["names"][0],
            # The account name to link: the username when the event gave one
            "name": row["names"][-1],
            "avatar": row["avatar"],
            "taken": taken and not mine,
            "yours": mine,
            "waiting": any(k in waiting for k in keys),
        })
    return {"available": True, "names": names, "you": you}
