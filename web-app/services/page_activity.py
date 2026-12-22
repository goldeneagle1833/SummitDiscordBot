"""Cleaning and rules for page activity tracking (time on page + clicks).

What is never tracked: admin/mod pages, checkout, orders, account and
setup pages (EXCLUDED_PREFIXES, also skipped in the browser), bots, and
anything typed into a field. Clicks keep a position and a short label.
"""

import random
import re

from repositories.page_activity import DEVICES, PageActivityRepository

EXCLUDED_PREFIXES = (
    "/admin", "/mod-tools", "/store/checkout", "/store/orders", "/store/success",
    "/store/cancelled", "/coaching/partner-setup", "/me", "/find", "/auth",
    "/mcp", "/year-in-review", "/explorer-series/admin",
)
MAX_CLICKS_PER_SEND = 100
MAX_SECONDS = 3 * 60 * 60
_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
# Only these query values are part of the page name (store tabs)
_PAGE = re.compile(r"^/[^\s?#]{0,150}(\?storefront=[A-Za-z0-9_-]{1,40})?$")


def is_excluded(page: str) -> bool:
    path = page.split("?", 1)[0]
    return any(path == p or path.startswith(p + "/") for p in EXCLUDED_PREFIXES)


def _int(value, low, high):
    try:
        return max(low, min(high, int(float(value))))
    except (TypeError, ValueError):
        return None


def clean_page(raw) -> str | None:
    page = str(raw or "").strip()
    if not _PAGE.match(page) or is_excluded(page):
        return None
    if "?" in page:
        return page
    return page.rstrip("/") or "/"


def clean(data: dict) -> tuple[dict, list[dict]] | None:
    """The visit and clicks to save, or None when there's nothing valid to save."""
    visit_id = str(data.get("visit_id") or "")
    page = clean_page(data.get("page"))
    device = data.get("device") if data.get("device") in DEVICES else None
    if not _ID.match(visit_id) or not page or not device:
        return None
    seconds = _int(data.get("seconds"), 0, MAX_SECONDS)
    scroll = _int(data.get("scroll_pct"), 0, 100)
    sid = str(data.get("sid") or "")[:64] or None
    next_page = clean_page(data.get("next_page")) if data.get("next_page") else None
    visit = {
        "visit_id": visit_id, "session_id": sid, "page": page, "device": device,
        "seconds": seconds or 0, "scroll_pct": scroll or 0,
        "next_page": next_page,
        "left_site": bool(data.get("left_site")) and not data.get("next_page"),
    }
    clicks = []
    for c in (data.get("clicks") or [])[:MAX_CLICKS_PER_SEND]:
        if not isinstance(c, dict):
            continue
        vw = _int(c.get("vw"), 200, 10_000)
        x = _int(c.get("x"), -5_000, 5_000)
        y = _int(c.get("y"), 0, 100_000)
        doc_h = _int(c.get("h"), 1, 100_000)
        if vw is None or x is None or y is None or doc_h is None or abs(x) > vw / 2:
            continue
        label = " ".join(str(c.get("label") or "").split())[:80] or "(not a link or button)"
        clicks.append({"x": x, "vw": vw, "y": y, "doc_h": doc_h, "label": label})
    return visit, clicks


def record(data: dict) -> bool:
    cleaned = clean(data)
    if not cleaned:
        return False
    repo = PageActivityRepository()
    repo.record(*cleaned)
    if random.random() < 0.002:  # now and then, drop rows past the keep window
        repo.prune()
    return True
