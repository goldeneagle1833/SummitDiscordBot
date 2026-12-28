"""Players named by Four Cores: their linked Four Cores account, or a Summit id.

A player who linked Four Cores from their Summit profile can be named as
``fourcores:<Four Cores user id>``; the link says which Summit account that
is. Any other id goes through resolve_reported_player as before, and a
Discord id must belong to someone Summit knows (signed in to the website,
or on the ranked ladder) so a game is never filed under a stranger.
"""

from __future__ import annotations

import re
import sqlite3

import webapp_config
from services.summit_player_numbers import (
    GOOGLE_PREFIX,
    UnknownPlayer,
    _has_profile,
    is_summit_player_number,
    number_for_google,
    resolve_reported_player,
)

FOUR_CORES_PREFIX = "fourcores:"
_DISCORD_ID_RE = re.compile(r"^\d{17,20}$")


def summit_id_for_login(user_id: str) -> str:
    """The Summit id partners use for a login: Discord id, or the Google login's player number."""
    text = str(user_id or "").strip()
    if text.startswith(GOOGLE_PREFIX):
        number = number_for_google(text, create=True)
        if number is not None:
            return str(number)
    return text


def _on_ladder(user_id: str) -> bool:
    try:
        conn = sqlite3.connect(str(webapp_config.ELO_DB_PATH), timeout=10)
    except sqlite3.Error:
        return False
    try:
        row = conn.execute(
            "SELECT 1 FROM overall_standings WHERE user_id = ? LIMIT 1", (user_id,)
        ).fetchone()
    except sqlite3.Error:
        return False
    finally:
        conn.close()
    return row is not None


def known_discord_id(user_id: str) -> bool:
    """True when Summit knows this Discord id (website login or ranked ladder)."""
    return _has_profile(user_id) or _on_ladder(user_id)


def resolve_four_cores_player(value) -> str:
    """The bot-table id for a player Four Cores names. Raises UnknownPlayer."""
    text = str(value if value is not None else "").strip()
    if text.lower().startswith(FOUR_CORES_PREFIX):
        from repositories.four_cores_links import FourCoresLinkRepository

        fc_user_id = text[len(FOUR_CORES_PREFIX):].strip()
        link = FourCoresLinkRepository().find_by_fc_user(fc_user_id) if fc_user_id else None
        if not link:
            raise UnknownPlayer(
                f"No Summit account is linked to Four Cores user {fc_user_id or '(empty)'}"
            )
        return summit_id_for_login(link["user_id"])
    resolved = resolve_reported_player(text)
    if _DISCORD_ID_RE.match(resolved) and not is_summit_player_number(resolved):
        if not known_discord_id(resolved):
            raise UnknownPlayer(
                f"Discord user {resolved} has never signed in to Sorcerers Summit"
            )
    return resolved


def lookup_partner_player(value) -> str | None:
    """A looked-up player's Summit id, or None when Summit doesn't know them.

    For the partner lookups (ratings, badges): same rules as a report.
    """
    try:
        return resolve_four_cores_player(value)
    except UnknownPlayer:
        return None
