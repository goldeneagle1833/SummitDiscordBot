"""Pilot (feature flag) checks and the admin list for the web app.

Pilots live in the shared pilots table in elo.db. The Discord bot reads the
same table and can also flip them with !pilot_on / !pilot_off; the website's
Admin > Pilots page flips them too.
"""

import logging
import re

from repositories import pilots as pilots_repo

logger = logging.getLogger(__name__)

# Pilots the code knows about, so they show on the admin page even before
# anyone has switched them. "where" says what reads it.
KNOWN_PILOTS = {
    "deck_page_layout": {
        "label": "New deck page layout",
        "description": "Deck Rec and profile deck pages use the new layout (art banner, List tab, "
                       "stats beside the avatar). Off = the old deck page.",
        "where": "website",
    },
    "deck_stats_layout": {
        "label": "New player deck stats layout",
        "description": "A player's own deck stats page (opened from their profile) uses the new layout "
                       "(avatar art banner, square stat tiles, art matchup tiles, Matchups/Deck/Matches tabs). "
                       "Off = the old deck stats page.",
        "where": "website",
    },
    "limited_leaderboard": {
        "label": "Limited leaderboard",
        "description": "Shows the Limited leaderboard to everyone (admins always see it).",
        "where": "website",
    },
    "RankedQueue": {"label": "Ranked queue", "description": "Discord LFG Ranked queue is open.", "where": "bot"},
    "CasualQueue": {"label": "Casual queue", "description": "Discord LFG Casual queue is open.", "where": "bot"},
    "PointsQueue": {"label": "Rumble (Omens) queue", "description": "Discord LFG points queue is open.", "where": "bot"},
    "RumbleQueue": {"label": "Rumble queue", "description": "Discord LFG Rumble queue is open.", "where": "bot"},
    "GrewWolves": {"label": "Limited queue", "description": "Discord LFG Limited queue is open.", "where": "bot"},
}

# Pilots any visitor's browser may ask about (front-end switches)
PUBLIC_PILOTS = ("deck_page_layout", "deck_stats_layout")

NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{1,63}$")


def is_pilot_active(name: str) -> bool:
    """Check if a pilot is active. Returns False if pilot doesn't exist."""
    try:
        return pilots_repo.get_enabled(name)
    except Exception:
        logger.warning("pilot lookup failed for %s", name, exc_info=True)
        return False


def public_pilots() -> dict:
    """On/off for the pilots the React app switches on."""
    return {name: is_pilot_active(name) for name in PUBLIC_PILOTS}


def admin_list() -> list[dict]:
    """Known pilots plus any others saved in the table, with their state."""
    saved = {p["name"]: p["enabled"] for p in pilots_repo.list_pilots()}
    out = []
    for name in list(KNOWN_PILOTS) + sorted(n for n in saved if n not in KNOWN_PILOTS):
        meta = KNOWN_PILOTS.get(name, {})
        out.append({
            "name": name,
            "enabled": saved.get(name, False),
            "saved": name in saved,
            "label": meta.get("label", name),
            "description": meta.get("description", ""),
            "where": meta.get("where", "unknown"),
        })
    return out


def set_pilot(name: str, enabled: bool) -> None:
    pilots_repo.set_enabled(name, enabled)
