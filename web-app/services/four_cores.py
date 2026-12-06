"""Four Cores (fourcores.gg) account link and deck loading.

A player links once from their profile: Summit sends them to Four Cores'
approve screen, Four Cores sends them back to /auth/fourcores/callback with a
one-time code, and the server swaps that code for a per-player token
(POST /api/partner/token with Summit's API key + client secret).

With the token Summit reads that player's decks (GET /api/me/decks?include=cards).
The list is saved in our database with its ETag and refreshed at most once a
minute, and only when the player themselves opens their Four Cores decks, so
no page depends on Four Cores per visitor and a Four Cores outage just means
the saved copy is shown. A 401 from Four Cores means the player unlinked
there, so the link is dropped.

Everything here is off until FOUR_CORES_CLIENT_SECRET and
FOUR_CORES_PARTNER_KEY are set in the server's environment.
"""

from __future__ import annotations

import datetime
import json
import logging
from urllib.parse import urlencode

import requests

import webapp_config
from repositories.four_cores_links import FourCoresLinkRepository

logger = logging.getLogger(__name__)

TIMEOUT_S = 10
REFRESH_AFTER_S = 60  # Four Cores asks partners to poll no more than once a minute

# Four Cores zone -> the deck section names the Deck Visualizer uses
_ZONES = {"avatar": "avatar", "spellbook": "spellbook", "atlas": "atlas", "collection": "sideboard"}


class FourCoresError(Exception):
    """Something the player can read, with an HTTP status for the route."""

    def __init__(self, message: str, status: int = 502, code: str = "four_cores_error"):
        super().__init__(message)
        self.status = status
        self.code = code


class NotLinked(FourCoresError):
    def __init__(self, message: str = "Your Four Cores account is not linked"):
        super().__init__(message, status=404, code="not_linked")


def enabled() -> bool:
    return bool(webapp_config.FOUR_CORES_CLIENT_SECRET and webapp_config.FOUR_CORES_PARTNER_KEY)


def _repo() -> FourCoresLinkRepository:
    return FourCoresLinkRepository()


def _headers(token: str | None = None) -> dict:
    headers = {"X-API-Key": webapp_config.FOUR_CORES_PARTNER_KEY, "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def link_url(state: str) -> str:
    return webapp_config.FOUR_CORES_LINK_URL + "?" + urlencode({
        "state": state,
        "redirect_uri": webapp_config.FOUR_CORES_REDIRECT_URI,
    })


def redeem_code(user_id: str, code: str) -> dict:
    """Swap the one-time code for the player's token and save the link."""
    if not enabled():
        raise FourCoresError("Four Cores linking is not switched on yet", status=503, code="disabled")
    try:
        resp = requests.post(
            f"{webapp_config.FOUR_CORES_API_BASE}/partner/token",
            headers={**_headers(), "Content-Type": "application/json"},
            json={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": webapp_config.FOUR_CORES_CLIENT_ID,
                "client_secret": webapp_config.FOUR_CORES_CLIENT_SECRET,
                "redirect_uri": webapp_config.FOUR_CORES_REDIRECT_URI,
            },
            timeout=TIMEOUT_S,
        )
    except requests.RequestException as e:
        logger.warning("Four Cores token request failed: %s", e)
        raise FourCoresError("Could not reach Four Cores. Try again in a minute.")
    if resp.status_code != 200:
        # Never log the body: an error can echo the code back
        logger.warning("Four Cores token request returned %s", resp.status_code)
        raise FourCoresError("Four Cores did not accept the link. Try linking again.")
    try:
        data = resp.json() if resp.content else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    token = data.get("access_token") or ""
    if not token:
        raise FourCoresError("Four Cores did not send a token. Try linking again.")
    fc_user = data.get("user") if isinstance(data.get("user"), dict) else {}
    _repo().save_link(user_id, token, str(fc_user.get("id") or "") or None, fc_user.get("username"))
    return {"username": fc_user.get("username")}


def status(user_id: str | None) -> dict:
    out = {"enabled": enabled(), "linked": False}
    if not user_id:
        return out
    row = _repo().get(user_id)
    if row:
        out.update(linked=True, username=row.get("fc_username"), linked_at=row.get("linked_at"))
    return out


def unlink(user_id: str) -> bool:
    """Drop the link here and revoke the token at Four Cores (best effort)."""
    repo = _repo()
    row = repo.get(user_id)
    if not row:
        return False
    if enabled():
        try:
            requests.delete(f"{webapp_config.FOUR_CORES_API_BASE}/partner/token",
                            headers=_headers(row["token"]), timeout=TIMEOUT_S)
        except requests.RequestException as e:
            logger.info("Four Cores token revoke failed (link removed here anyway): %s", e)
    return repo.delete(user_id)


def _fresh(fetched_at: str | None) -> bool:
    if not fetched_at:
        return False
    try:
        then = datetime.datetime.fromisoformat(fetched_at)
    except ValueError:
        return False
    return (datetime.datetime.now(datetime.timezone.utc) - then).total_seconds() < REFRESH_AFTER_S


def _saved(row: dict) -> list:
    try:
        decks = json.loads(row.get("decks_json") or "[]")
    except (TypeError, ValueError):
        return []
    return decks if isinstance(decks, list) else []


def _decks(user_id: str) -> list:
    """The player's whole decks, refreshed from Four Cores when the copy is a minute old."""
    repo = _repo()
    row = repo.get(user_id)
    if not row:
        raise NotLinked()
    if not enabled() or _fresh(row.get("decks_fetched_at")):
        return _saved(row)
    headers = _headers(row["token"])
    if row.get("decks_etag") and row.get("decks_json"):
        headers["If-None-Match"] = row["decks_etag"]
    try:
        resp = requests.get(f"{webapp_config.FOUR_CORES_API_BASE}/me/decks",
                            params={"include": "cards"}, headers=headers, timeout=TIMEOUT_S)
    except requests.RequestException as e:
        logger.info("Four Cores decks fetch failed, using saved copy: %s", e)
        return _saved(row)
    if resp.status_code == 304:
        repo.save_decks(user_id, None, None)
        return _saved(row)
    if resp.status_code == 401:
        repo.delete(user_id)
        raise NotLinked("Your Four Cores link was removed on Four Cores. Link it again to load your decks.")
    if resp.status_code != 200:
        logger.info("Four Cores decks returned %s, using saved copy", resp.status_code)
        return _saved(row)
    try:
        body = resp.json()
    except ValueError:
        logger.info("Four Cores decks sent something that is not JSON, using saved copy")
        return _saved(row)
    if isinstance(body, dict):
        body = body.get("decks") or body.get("items") or []
    decks = body if isinstance(body, list) else []
    decks = [d for d in decks if isinstance(d, dict)]
    repo.save_decks(user_id, decks, resp.headers.get("ETag"))
    return decks


def _fc_url(value) -> str | None:
    """Only links to Four Cores' own pages are passed on (never javascript: etc.)."""
    return value if isinstance(value, str) and value.startswith("https://fourcores.gg/") else None


def _count(value) -> int:
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return 1


def deck_summaries(user_id: str) -> list[dict]:
    out = []
    for d in _decks(user_id):
        avatar = d.get("avatar") if isinstance(d.get("avatar"), dict) else next(
            (c for c in d.get("cards") or [] if (c or {}).get("zone") == "avatar"), None)
        out.append({
            "id": str(d.get("id") or ""),
            "name": d.get("name") or "Untitled deck",
            "avatar": (avatar or {}).get("name"),
            "format": d.get("format"),
            "is_private": bool(d.get("isPrivate")),
            "last_modified": d.get("lastModified"),
            "url": _fc_url(d.get("url")),
        })
    return [d for d in out if d["id"]]


def deck_raw(user_id: str, deck_id: str) -> dict | None:
    """One of the player's decks in the Curiosa shape the Deck Visualizer loads."""
    deck = next((d for d in _decks(user_id) if str(d.get("id")) == str(deck_id)), None)
    if not deck:
        return None
    url = _fc_url(deck.get("url")) or ""
    raw = {"id": str(deck.get("id")), "name": deck.get("name") or "Untitled deck", "url": url,
           "avatar": [], "spellbook": [], "atlas": [], "sideboard": []}
    for card in deck.get("cards") or []:
        section = _ZONES.get((card or {}).get("zone") or "")
        name = (card or {}).get("name")
        if not section or not name:
            continue  # maybeboard and unnamed rows stay on Four Cores
        raw[section].append({"name": name, "quantity": _count(card.get("count"))})
    return raw


# ---------------------------------------------------------------------------
# Profile Decks tab
# ---------------------------------------------------------------------------

_SECTION_ORDER = ("avatar", "spellbook", "atlas", "sideboard")


def _profile_deck(d: dict, shown: bool) -> dict:
    raw = {"avatar": [], "spellbook": [], "atlas": [], "sideboard": []}
    for card in d.get("cards") or []:
        section = _ZONES.get((card or {}).get("zone") or "")
        name = (card or {}).get("name")
        if section and name:
            raw[section].append({"name": name, "qty": _count(card.get("count"))})
    avatar = raw["avatar"][0]["name"] if raw["avatar"] else (
        (d.get("avatar") or {}).get("name") if isinstance(d.get("avatar"), dict) else None)
    elements = [e for e in (d.get("elements") or []) if isinstance(e, str)]
    return {
        "id": str(d.get("id") or ""),
        "name": d.get("name") or "Untitled deck",
        "avatar": avatar,
        "format": d.get("format"),
        "is_private": bool(d.get("isPrivate")),
        "elements": elements,
        "last_modified": d.get("lastModified"),
        "url": _fc_url(d.get("url")),
        "shown": shown,
        "spellbook": raw["spellbook"],
        "atlas": raw["atlas"],
        "collection": raw["sideboard"],
    }


def profile_decks(profile_id: str, viewer_id: str | None) -> dict:
    """Decks for a profile's Decks tab.

    The owner gets every deck (refreshed from Four Cores at most once a
    minute) with its Show on profile switch. Anyone else gets only the decks
    the owner chose to show that are still public on Four Cores, read from
    our saved copy only, so a visitor never makes Summit call Four Cores.
    """
    from services.paper_finishes import bare_id

    repo = _repo()
    row = repo.find_for_profile(bare_id(profile_id))
    is_owner = bool(viewer_id) and bare_id(viewer_id) == bare_id(profile_id)
    if not row:
        return {"is_owner": is_owner, "linked": False, "enabled": enabled(), "decks": []}
    owner_id = row["user_id"]
    shown = repo.shown_ids(owner_id)
    if is_owner:
        try:
            decks = _decks(owner_id)
        except NotLinked:
            return {"is_owner": True, "linked": False, "enabled": enabled(), "decks": []}
        out = [_profile_deck(d, str(d.get("id")) in shown) for d in decks]
    else:
        out = [_profile_deck(d, True) for d in _saved(row)
               if str(d.get("id")) in shown and not d.get("isPrivate")]
    return {
        "is_owner": is_owner,
        "linked": True,
        "enabled": enabled(),
        "username": row.get("fc_username"),
        "decks": [d for d in out if d["id"]],
    }


def set_shown(user_id: str, deck_id: str, shown: bool) -> dict:
    """Owner turns Show on profile on or off. Private Four Cores decks can't be shown."""
    deck = next((d for d in _decks(user_id) if str(d.get("id")) == str(deck_id)), None)
    if not deck:
        raise FourCoresError("Deck not found", status=404, code="not_found")
    if shown and deck.get("isPrivate"):
        raise FourCoresError("This deck is private on Four Cores. Make it public there to show it here.",
                             status=400, code="private_deck")
    _repo().set_shown(user_id, str(deck_id), shown)
    return {"id": str(deck_id), "shown": bool(shown)}
