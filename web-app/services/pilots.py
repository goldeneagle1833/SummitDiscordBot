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
    "deck_builder_layout": {
        "label": "New deck builder",
        "description": "Copy to deck builder button on every deck view and the new builder page "
                       "(/deck-builder/build: − count + on cards, Add cards tab). Admins always see it.",
        "where": "website",
    },
    "token_creator": {
        "label": "Summit Token Creator",
        "description": "Token creator page (/token-creator): upload art, pick a format and colours, "
                       "download a community token PNG. Placeholder frames for now. Admins always see it.",
        "where": "website",
    },
    "lifetime_avatar_ratings": {
        "label": "Lifetime Avatar ratings",
        "description": "Lifetime Avatar ratings shown everywhere: profile Avatars tab for visitors, Season | Lifetime "
                       "switch on profile Avatar chips, home leaderboard Lifetime tab, Top Lifetime Pilots on Avatar "
                       "pages and the lifetime change in the match \"Why\" popup. Admins always see it.",
        "where": "website",
    },
    "limited_leaderboard": {
        "label": "Limited leaderboard",
        "description": "Shows the Limited leaderboard to everyone (admins always see it).",
        "where": "website",
    },
    "community_groups": {
        "label": "Community Groups",
        "description": "Community Groups: /groups pages, the menu link, [TAG] beside names, group banners on leaderboard "
                       "rows and profiles, and the group API (PSO / Four Cores act only for players added here). "
                       "Admins always see it. Moderators can always review guild images.",
        "where": "website",
    },
    "RankedQueue": {"label": "Ranked queue", "description": "Discord LFG Ranked queue is open.", "where": "bot"},
    "CasualQueue": {"label": "Casual queue", "description": "Discord LFG Casual queue is open.", "where": "bot"},
    "UnrankedQueue": {
        "label": "Competitive Unranked queue",
        "description": "Discord LFG (and Play Sorcery Online) Competitive Unranked queue is open: "
                       "Ranked rules, no rating change. Games still count for the Meta Report and Avatar pages.",
        "where": "bot",
    },
    "DragonlordQueue": {
        "label": "Dragonlord Only queue",
        "description": "Discord LFG (and Play Sorcery Online) Dragonlord Only queue is open: both decks "
                       "must use the Dragonlord Avatar with one Unique Dragon champion. Games feed the "
                       "Dragonlord ladder (home page tab), not season ratings, and stay out of the Meta Report.",
        "where": "bot",
    },
    "RumbleQueue": {"label": "Rumble queue", "description": "Discord LFG Rumble queue is open.", "where": "bot"},
    "GrewWolves": {"label": "Limited queue", "description": "Discord LFG Limited queue is open.", "where": "bot"},
}

# Pilots any visitor's browser may ask about (front-end switches)
PUBLIC_PILOTS: tuple[str, ...] = (
    "deck_builder_layout", "token_creator", "community_groups", "lifetime_avatar_ratings",
)

# Pilots whose feature is now live for everyone and whose switch is gone.
# A leftover row in the pilots table is not listed on Admin > Pilots.
# PointsQueue: Omens hidden for good (Bruce, 2026-12-28); the bot keeps it off too.
RETIRED_PILOTS = ("deck_page_layout", "deck_stats_layout", "PointsQueue")

NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{1,63}$")


def _player_key(user_id) -> str:
    """One id per player (a Google login and its Summit number match)."""
    from services.summit_player_numbers import bot_player_id

    return bot_player_id(user_id)


# Pilots renamed since they were saved: old name -> new name (moved over once per process)
RENAMED_PILOTS = {"guilds": "community_groups"}
_renamed_done = False


def _move_renamed() -> None:
    global _renamed_done
    if _renamed_done:
        return
    _renamed_done = True
    for old, new in RENAMED_PILOTS.items():
        try:
            pilots_repo.rename_pilot(old, new)
        except Exception:
            logger.warning("pilot rename %s -> %s failed", old, new, exc_info=True)


def is_pilot_active(name: str, user_id=None) -> bool:
    """Whether a pilot is on: on for everyone, or (given user_id) for a player
    added to it on Admin > Pilots. False if the pilot doesn't exist."""
    _move_renamed()
    try:
        if pilots_repo.get_enabled(name):
            return True
        if user_id is not None and str(user_id).strip():
            return pilots_repo.has_user(name, _player_key(user_id))
        return False
    except Exception:
        logger.warning("pilot lookup failed for %s", name, exc_info=True)
        return False


def is_pilot_active_for_viewer(name: str) -> bool:
    """is_pilot_active for whoever is signed in on this request."""
    from flask import has_request_context, session

    user_id = session.get("user_id") if has_request_context() else None
    return is_pilot_active(name, user_id)


def public_pilots(user_id=None) -> dict:
    """On/off for the pilots the React app switches on, for this viewer."""
    return {name: is_pilot_active(name, user_id) for name in PUBLIC_PILOTS}


def admin_list() -> list[dict]:
    """Known pilots plus any others saved in the table, with their state."""
    _move_renamed()
    saved = {p["name"]: p["enabled"] for p in pilots_repo.list_pilots()}
    users: dict[str, list] = {}
    for u in pilots_repo.list_users():
        users.setdefault(u["pilot"], []).append(
            {"user_id": u["user_id"], "display_name": u["display_name"], "added_at": u["added_at"]}
        )
    out = []
    for name in list(KNOWN_PILOTS) + sorted(n for n in saved if n not in KNOWN_PILOTS and n not in RETIRED_PILOTS):
        meta = KNOWN_PILOTS.get(name, {})
        out.append({
            "name": name,
            "enabled": saved.get(name, False),
            "saved": name in saved,
            "label": meta.get("label", name),
            "description": meta.get("description", ""),
            "where": meta.get("where", "unknown"),
            "users": users.get(name, []),
        })
    return out


def set_pilot(name: str, enabled: bool) -> None:
    pilots_repo.set_enabled(name, enabled)


def add_user(name: str, user_id, display_name: str | None, added_by=None) -> None:
    pilots_repo.add_user(name, _player_key(user_id), display_name, str(added_by) if added_by else None)


def remove_user(name: str, user_id) -> bool:
    return pilots_repo.remove_user(name, str(user_id))
