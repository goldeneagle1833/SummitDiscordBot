"""Send feedback picked up in Discord to the website's Feedback board."""

from __future__ import annotations

import logging
import os
import re

import aiohttp

import config

logger = logging.getLogger("discord_bot")

WEB_APP_URL = getattr(config, "WEB_APP_URL", "https://sorcererssummit.com").rstrip("/")
# The bot runs on the same server as the site, and every other bot -> site
# write (match auto-confirm, underdog standings) goes straight to the local
# Flask app. Try that first, then the public address, so a Cloudflare or
# public-network hiccup can't stop feedback from saving.
LOCAL_WEB_APP_URL = str(getattr(config, "LOCAL_WEB_APP_URL", "http://127.0.0.1:5000") or "").rstrip("/")
INTAKE_PATH = "/api/feedback/feedback/intake"


def _web_api_key() -> str:
    """config.WEB_APP_API_KEY, else WEB_APP_API_KEY or the first of the web
    app's API_KEYS from .env (the bot and the site share discord-bot/.env)."""
    key = getattr(config, "WEB_APP_API_KEY", "") or os.getenv("WEB_APP_API_KEY", "")
    if not key:
        key = (os.getenv("API_KEYS", "").split(",")[0]).strip()
    return key


WEB_APP_API_KEY = _web_api_key()

_BUG_WORDS = re.compile(r"\b(bug|broken|error|crash|doesn'?t work|not working|wrong|fails?)\b", re.I)
_FEATURE_WORDS = re.compile(r"\b(feature|idea|suggest\w*|request|would be (nice|cool)|please add|add a)\b", re.I)


def guess_type(*texts: str) -> str:
    text = " ".join(t for t in texts if t)
    if _BUG_WORDS.search(text):
        return "bug_report"
    if _FEATURE_WORDS.search(text):
        return "feature_request"
    return "general"


def make_title(text: str, limit: int = 90) -> str:
    first = (text or "").strip().splitlines()[0] if (text or "").strip() else "Discord feedback"
    return first if len(first) <= limit else first[: limit - 1].rstrip() + "…"


async def submit(*, title: str, description: str, feedback_type: str,
                 source_ref: str, username: str, user_id: int | str) -> int | None:
    """POST to /api/feedback/feedback/intake. Returns the board item id, or None."""
    if not WEB_APP_API_KEY:
        logger.warning("feedback_intake: WEB_APP_API_KEY not set; feedback not saved")
        return None
    payload = {
        "title": title[:200],
        "description": description[:2000],
        "type": feedback_type,
        "source": "discord",
        "source_ref": str(source_ref),
        "username": username,
        "user_id": str(user_id),
    }
    bases = [b for b in dict.fromkeys((LOCAL_WEB_APP_URL, WEB_APP_URL)) if b]
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
        for base in bases:
            item_id = await _post(session, base, payload)
            if item_id:
                return item_id
    logger.error(f"feedback_intake: feedback NOT saved (tried {', '.join(bases)}): {title!r}")
    return None


async def _post(session: aiohttp.ClientSession, base: str, payload: dict) -> int | None:
    url = f"{base}{INTAKE_PATH}"
    try:
        async with session.post(url, json=payload, headers={"X-API-Key": WEB_APP_API_KEY}) as resp:
            if resp.status in (200, 201):
                data = await resp.json(content_type=None)
                item_id = data.get("id") if isinstance(data, dict) else None
                if item_id:
                    return item_id
                logger.warning(f"feedback_intake: {url} answered {resp.status} with no id")
                return None
            body = (await resp.text())[:300]
            logger.warning(f"feedback_intake: {url} answered {resp.status}: {body}")
    except Exception as exc:
        logger.warning(f"feedback_intake: could not reach {url}: {exc!r}")
    return None
