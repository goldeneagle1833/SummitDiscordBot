"""Rules for the OBS stream overlay (see routes/api/stream_overlay.py).

The overlay shows one card at a time (from the PSO hover script or picked by
hand on the control page) and an optional bar with the two players of the
match. Only names we know from the card catalog are ever shown, so nothing
typed or sent from outside can put arbitrary text on the stream.
"""

from __future__ import annotations

import hmac
import logging
import re
import time

from repositories.stream_overlay import StreamOverlayRepository

logger = logging.getLogger(__name__)

DEFAULT_SETTINGS = {
    # Seconds a card stays up after the last hover; 0 = until the next card
    "hold_seconds": 8,
    "show_stats": True,
    "show_text": False,
    # "hover": card under the mouse pops up; "click": only a clicked card does
    "trigger": "hover",
}
TRIGGERS = ("hover", "click")
HOLD_MAX = 120
DEFAULT_MATCH = {"game": 1, "best_of": 3, "score": [0, 0]}
NAME_MAX = 80
# Hover writes closer together than this are dropped (mouse sweeping across a row)
HOVER_MIN_GAP = 0.15

_last_hover_write = 0.0


def _repo() -> StreamOverlayRepository:
    return StreamOverlayRepository()


def resolve_card_name(raw) -> str | None:
    """The catalog name for a card name as PSO writes it, or None.

    PSO labels can carry extras after a comma (", tapped", ", legal target"),
    so the part before the first comma is tried too.
    """
    if not isinstance(raw, str):
        return None
    text = re.sub(r"\s+", " ", raw).strip()[:NAME_MAX]
    if len(text) < 2:
        return None
    from repositories.card_catalog import CardCatalogRepository

    catalog = CardCatalogRepository()
    tries = [text]
    if "," in text:
        tries.append(text.split(",", 1)[0].strip())
    for name in tries:
        try:
            card = catalog.get_card(name)
        except Exception:
            logger.exception("Card catalog lookup failed for the stream overlay")
            return None
        if card:
            return card["name"]
    return None


def full_state(state: dict | None) -> dict:
    """State with every field present (old or empty rows fill in defaults)."""
    state = dict(state or {})
    settings = dict(DEFAULT_SETTINGS)
    settings.update({k: v for k, v in (state.get("settings") or {}).items() if k in DEFAULT_SETTINGS})
    players = list(state.get("players") or [])[:2]
    while len(players) < 2:
        players.append(None)
    return {
        "card": state.get("card"),
        "hidden": bool(state.get("hidden", False)),
        "players_hidden": bool(state.get("players_hidden", False)),
        "players": players,
        "period": state.get("period") or "lifetime",
        "period_label": state.get("period_label") or "",
        "title": state.get("title") or "",
        "settings": settings,
        "match": _full_match(state.get("match")),
    }


def _full_match(raw) -> dict:
    match = dict(DEFAULT_MATCH)
    if isinstance(raw, dict):
        match.update({k: raw[k] for k in DEFAULT_MATCH if k in raw})
    return match


def get_admin_view() -> dict:
    row = _repo().get(create=True)
    return {"key": row["key"], "version": row["version"], "state": full_state(row["state"])}


def key_matches(provided) -> bool:
    row = _repo().get()
    if not row or not isinstance(provided, str) or not provided:
        return False
    return hmac.compare_digest(provided, row["key"])


def public_state(since_version=None) -> dict:
    """What the OBS pages poll. Just the version when nothing changed."""
    row = _repo().get(create=True)
    out = {"version": row["version"], "server_time": time.time()}
    if since_version is not None and str(since_version) == str(row["version"]):
        out["unchanged"] = True
        return out
    out["state"] = full_state(row["state"])
    return out


def _clean_player(raw) -> dict | None:
    if not isinstance(raw, dict):
        return None
    pid = str(raw.get("id") or "").strip()[:40]
    if not pid or not re.fullmatch(r"[A-Za-z0-9_]+", pid):
        return None
    name = re.sub(r"\s+", " ", str(raw.get("name") or "")).strip()[:NAME_MAX]
    avatar = re.sub(r"\s+", " ", str(raw.get("avatar") or "")).strip()[:40] or None
    return {"id": pid, "name": name or pid, "avatar": avatar}


def update_from_admin(changes: dict) -> dict:
    """Apply the control page's changes. Raises ValueError on bad input."""
    repo = _repo()
    state = full_state(repo.get(create=True)["state"])

    if "card" in changes:
        raw = changes["card"]
        if raw in (None, ""):
            state["card"] = None
        else:
            name = resolve_card_name(raw)
            if not name:
                raise ValueError("Unknown card")
            state["card"] = {"name": name, "at": time.time(), "source": "manual"}
            state["hidden"] = False
    if "hidden" in changes:
        state["hidden"] = bool(changes["hidden"])
    if "players_hidden" in changes:
        state["players_hidden"] = bool(changes["players_hidden"])
    if "players" in changes:
        raw = changes["players"]
        if not isinstance(raw, list) or len(raw) > 2:
            raise ValueError("players must be a list of up to 2")
        players = [_clean_player(p) for p in raw]
        while len(players) < 2:
            players.append(None)
        state["players"] = players
    if "period" in changes:
        period = str(changes["period"] or "lifetime").strip()[:40]
        if not re.fullmatch(r"[A-Za-z0-9_]+", period):
            raise ValueError("Bad period")
        state["period"] = period
    if "period_label" in changes:
        state["period_label"] = re.sub(r"\s+", " ", str(changes["period_label"] or "")).strip()[:NAME_MAX]
    if "title" in changes:
        state["title"] = re.sub(r"\s+", " ", str(changes["title"] or "")).strip()[:NAME_MAX]
    if "match" in changes:
        raw = changes["match"]
        if not isinstance(raw, dict):
            raise ValueError("Bad match")
        match = state["match"]
        try:
            if "best_of" in raw:
                match["best_of"] = int(raw["best_of"])
                if match["best_of"] not in (1, 3, 5, 7):
                    raise ValueError("best_of must be 1, 3, 5 or 7")
            if "game" in raw:
                match["game"] = max(1, min(match["best_of"], int(raw["game"])))
            if "score" in raw:
                score = raw["score"]
                if not isinstance(score, list) or len(score) != 2:
                    raise ValueError("score must be [left, right]")
                cap = match["best_of"] // 2 + 1
                match["score"] = [max(0, min(cap, int(n))) for n in score]
        except (TypeError, ValueError) as e:
            raise ValueError(str(e) if "must" in str(e) else "Bad match numbers")
    if "settings" in changes:
        raw = changes["settings"] or {}
        if not isinstance(raw, dict):
            raise ValueError("Bad settings")
        if "hold_seconds" in raw:
            try:
                hold = int(raw["hold_seconds"])
            except (TypeError, ValueError):
                raise ValueError("hold_seconds must be a number")
            state["settings"]["hold_seconds"] = max(0, min(HOLD_MAX, hold))
        if "trigger" in raw:
            if raw["trigger"] not in TRIGGERS:
                raise ValueError("trigger must be hover or click")
            state["settings"]["trigger"] = raw["trigger"]
        for flag in ("show_stats", "show_text"):
            if flag in raw:
                state["settings"][flag] = bool(raw[flag])

    version = repo.save_state(state)
    return {"version": version, "state": state}


def record_hover(raw_card, via: str = "hover") -> dict:
    """A card the PSO script saw under the mouse (via "hover") or clicked (via "click")."""
    global _last_hover_write
    via = via if via in TRIGGERS else "hover"
    repo = _repo()
    state = full_state(repo.get(create=True)["state"])
    if state["settings"]["trigger"] == "click" and via != "click":
        return {"shown": False, "reason": "click mode"}
    name = resolve_card_name(raw_card)
    if not name:
        return {"shown": False, "reason": "unknown card"}
    now = time.time()
    current = state.get("card") or {}
    if via == "hover" and current.get("name") == name and not state["hidden"]:
        # Same card still under the mouse: keep it up, at most one write a second
        if now - float(current.get("at") or 0) < 1.0:
            return {"shown": True, "card": name}
    elif via == "hover" and now - _last_hover_write < HOVER_MIN_GAP:
        return {"shown": False, "reason": "too fast"}
    state["card"] = {"name": name, "at": now, "source": via}
    state["hidden"] = False
    _last_hover_write = now
    repo.save_state(state)
    return {"shown": True, "card": name}


def rotate_key() -> str:
    return _repo().rotate_key()
