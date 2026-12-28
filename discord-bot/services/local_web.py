"""Reach the web app from the bot on the same server.

Gunicorn listens on a unix socket (web-app/gunicorn_config.py:
``unix:/tmp/summit-web.sock``), not on 127.0.0.1:5000, so the old hard-coded
``http://127.0.0.1:5000`` calls (match auto-confirm, PSO confirm/dispute
buttons, underdog standings) failed with "Cannot connect to host".

``local_web_session()`` talks to the socket when it exists and falls back to
the public site address otherwise (local dev, or the socket moved).
"""

from __future__ import annotations

import os

import aiohttp

try:
    import config
except ImportError:  # tests / tools without the gitignored config.py
    config = None

WEB_APP_SOCKET = os.getenv(
    "WEB_APP_SOCKET", str(getattr(config, "WEB_APP_SOCKET", "/tmp/summit-web.sock") or "")
)
PUBLIC_WEB_APP_URL = str(getattr(config, "WEB_APP_URL", "https://sorcererssummit.com") or "").rstrip("/")
SOCKET_BASE_URL = "http://localhost"


def local_web_session(**kwargs) -> tuple[aiohttp.ClientSession, str]:
    """Return ``(session, base_url)``; use as ``async with session:``."""
    if WEB_APP_SOCKET and os.path.exists(WEB_APP_SOCKET):
        return (
            aiohttp.ClientSession(connector=aiohttp.UnixConnector(path=WEB_APP_SOCKET), **kwargs),
            SOCKET_BASE_URL,
        )
    return aiohttp.ClientSession(**kwargs), PUBLIC_WEB_APP_URL


def web_api_key() -> str:
    """The key the bot sends to the web app's ``@require_api_key`` routes.

    config.WEB_APP_API_KEY, else the WEB_APP_API_KEY environment variable, else
    the first of the web app's API_KEYS (the bot and the site share
    discord-bot/.env). Without a key those routes answer 401.
    """
    key = (getattr(config, "WEB_APP_API_KEY", "") or "") if config else ""
    key = key or os.getenv("WEB_APP_API_KEY", "")
    if not key:
        key = os.getenv("API_KEYS", "").split(",")[0].strip()
    return key
