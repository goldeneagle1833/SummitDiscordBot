"""Pages whose views we count by kind: how to check an id is real and how
to name/link it on the admin View Counts page.

Profiles, articles and Deck Rec pages have their own endpoints; the kinds
here all go through POST /api/views/<kind> (routes/api/views.py).
"""

import logging
import urllib.parse

logger = logging.getLogger(__name__)

# kind -> label on the admin page
GENERIC_KINDS = {
    "top8_event": "Top 8 Events",
    "card": "Cards",
    "avatar": "Avatars",
    "meta_report": "Meta Reports",
    "year_review": "Year in Review",
}


def _card(name: str, avatar: bool) -> str | None:
    from repositories.card_catalog import CardCatalogRepository

    card = CardCatalogRepository().get_card(name)
    if not card:
        return None
    is_avatar = "avatar" in str(card.get("card_type") or "").lower()
    if avatar and not is_avatar:
        return None
    return card["name"]


def resolve(kind: str, raw_id) -> str | None:
    """The id to count under, or None when it isn't a real page of this kind."""
    raw = " ".join(str(raw_id or "").split())
    if not raw or len(raw) > 120:
        return None
    try:
        if kind == "card":
            return _card(raw, avatar=False)
        if kind == "avatar":
            return _card(raw, avatar=True)
        if kind == "top8_event":
            from repositories.events import EventRepository

            path = EventRepository()._validate_event_folder(raw)
            return raw if path is not None and path.is_dir() else None
        if kind == "year_review":
            # Counted per year (every player's own review page for that year)
            from datetime import datetime, timezone

            return raw if raw.isdigit() and 2024 <= int(raw) <= datetime.now(timezone.utc).year else None
        if kind == "meta_report":
            from repositories.meta_reports import MetaReportRepository

            report = MetaReportRepository().get(raw)
            return raw if report and report.get("status") == "published" else None
    except Exception as e:
        logger.warning("Could not check %s view target %r: %s", kind, raw, e)
    return None


def describe(kind: str, ids) -> dict:
    """{id: {"name", "url"}} for the admin page."""
    ids = list(ids)
    out = {}
    if kind in ("card", "avatar"):
        prefix = "/card/" if kind == "card" else "/avatar/"
        return {i: {"name": i, "url": prefix + urllib.parse.quote(i)} for i in ids}
    if kind == "top8_event":
        names = {}
        try:
            from repositories.events import EventRepository

            names = {e["folder"]: e.get("name") for e in EventRepository().get_all_events()}
        except Exception as e:
            logger.warning("View counts: could not read events: %s", e)
        return {i: {"name": names.get(i) or i, "url": f"/top-8/{urllib.parse.quote(i)}"} for i in ids}
    if kind == "meta_report":
        try:
            from repositories.meta_reports import MetaReportRepository

            repo = MetaReportRepository()
            for i in ids:
                r = repo.get(i)
                name = f"Meta Report {r['from']} to {r['through']}" if r and r.get("from") else f"Meta Report {i}"
                out[i] = {"name": name, "url": f"/meta-report/{urllib.parse.quote(i)}"}
        except Exception as e:
            logger.warning("View counts: could not read meta reports: %s", e)
        return {i: out.get(i) or {"name": f"Meta Report {i}", "url": f"/meta-report/{i}"} for i in ids}
    if kind == "year_review":
        return {i: {"name": f"{i} Year in Review", "url": f"/year-in-review?year={i}"} for i in ids}
    return {i: {"name": i, "url": "/"} for i in ids}
