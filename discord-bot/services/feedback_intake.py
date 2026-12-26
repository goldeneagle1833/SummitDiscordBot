"""Send feedback picked up in Discord to the website's Feedback board."""

from __future__ import annotations

import asyncio
import datetime
import logging
import os
import re
import sqlite3
from pathlib import Path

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
# Last resort: the board lives in web-app/feedback.db on this same server (the
# feedback alert cog already reads it), so the bot can save straight to it.
FEEDBACK_DB_PATH = Path(
    os.environ.get(
        "FEEDBACK_DB_PATH",
        Path(__file__).resolve().parent.parent.parent / "web-app" / "feedback.db",
    )
)


def _web_api_key() -> str:
    """config.WEB_APP_API_KEY, else WEB_APP_API_KEY or the first of the web
    app's API_KEYS from .env (the bot and the site share discord-bot/.env)."""
    key = getattr(config, "WEB_APP_API_KEY", "") or os.getenv("WEB_APP_API_KEY", "")
    if not key:
        key = (os.getenv("API_KEYS", "").split(",")[0]).strip()
    return key


# Read at import as before, but main.py imports the cogs before it loads
# discord-bot/.env, so submit() looks again when this is empty.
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
    api_key = WEB_APP_API_KEY or _web_api_key()
    if api_key:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            for base in bases:
                item_id = await _post(session, base, payload, api_key)
                if item_id:
                    return item_id
    else:
        logger.warning("feedback_intake: WEB_APP_API_KEY not set; skipping the site API")
    try:
        item_id = await asyncio.to_thread(_save_to_db, payload)
    except Exception as exc:
        logger.error(f"feedback_intake: direct save to {FEEDBACK_DB_PATH} failed: {exc!r}")
        item_id = None
    if item_id:
        logger.warning(f"feedback_intake: site API didn't save it; saved straight to the board db as #{item_id}")
        return item_id
    logger.error(f"feedback_intake: feedback NOT saved (tried {', '.join(bases)} and the db): {title!r}")
    return None


def _save_to_db(payload: dict) -> int | None:
    """Insert into the web app's feedback table directly (same rules as the
    intake endpoint: repeat source_ref is a no-op). Only writes columns the
    live table actually has, and never creates the db or table itself."""
    if not FEEDBACK_DB_PATH.exists():
        logger.error(f"feedback_intake: no board db at {FEEDBACK_DB_PATH}")
        return None
    conn = sqlite3.connect(str(FEEDBACK_DB_PATH), timeout=10)
    try:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(feedback)")}
        if not {"title", "description", "created_at", "updated_at"} <= cols:
            logger.error("feedback_intake: board db has no usable feedback table")
            return None
        source, source_ref = payload["source"], payload["source_ref"] or None
        if source_ref and {"source", "source_ref"} <= cols:
            row = conn.execute(
                "SELECT id FROM feedback WHERE source = ? AND source_ref = ?",
                (source, source_ref),
            ).fetchone()
            if row:
                return row[0]
        now = datetime.datetime.now().isoformat()
        values = {
            "type": payload["type"] if payload["type"] in ("feature_request", "bug_report", "general") else "general",
            "title": payload["title"][:200],
            "description": payload["description"][:2000],
            "user_id": payload["user_id"][:40] or None,
            "username": (payload["username"] or "")[:100] or None,
            "created_at": now,
            "updated_at": now,
            "source": source,
            "source_ref": source_ref,
            # same as the site: new items wait for the auto PR run
            "auto_status": "pending",
            "auto_updated_at": now,
        }
        values = {k: v for k, v in values.items() if k in cols}
        names = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        cur = conn.execute(f"INSERT INTO feedback ({names}) VALUES ({marks})", tuple(values.values()))
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


async def _post(session: aiohttp.ClientSession, base: str, payload: dict,
                api_key: str) -> int | None:
    url = f"{base}{INTAKE_PATH}"
    try:
        async with session.post(url, json=payload, headers={"X-API-Key": api_key}) as resp:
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
