"""Shared bits for counting page views (profiles, articles, deck rec pages).

A view counts once per visitor per item per UTC day. Visitors are a
logged-in player's id or, for logged-out visitors, a salted hash of IP +
browser (see repositories.profile_views.visitor_key). Bots never count.
"""

import re

from flask import request, session

from repositories.profile_views import visitor_key
from services.summit_player_numbers import bot_player_id

BOT_AGENT = re.compile(r"bot|crawl|spider|slurp|preview|headless|lighthouse", re.I)


def is_bot_request() -> bool:
    return bool(BOT_AGENT.search(request.headers.get("User-Agent") or ""))


def client_ip() -> str | None:
    return (
        request.headers.get("CF-Connecting-IP")
        or request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        or request.remote_addr
    )


def viewer_id() -> str | None:
    """The logged-in player's bot-table id, or None when logged out."""
    return bot_player_id(session.get("user_id") or "") or None


def current_visitor_key() -> str | None:
    """Anonymous key for whoever made this request, or None for bots / unknown."""
    if is_bot_request():
        return None
    return visitor_key(viewer_id(), client_ip(), request.headers.get("User-Agent") or "")
