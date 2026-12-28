"""Deck builder usage numbers for the admin Deck Builder Usage page.

Three sources, all counts only (no deck lists, no card names):
  * Visits: the site's own page tracking (analytics.db session_page_views),
    which goes back before this page existed, so visits need no backfill.
    One person counts once a day per page, like View Counts.
  * Saved decks: deck_builder.db saved_decks (created / updated dates, Public
    flag, Avatar), so deck numbers also cover the past. Deleted decks are gone
    from that table; deletions are only counted from when logging started.
  * Actions (imports, Copy to deck builder, Export, Full stats, saves with
    their legality, Public / Private): builder_events, logged from deploy on.
Admins are left out unless include_admins is set, so testing doesn't count.
"""

from collections import defaultdict
from datetime import datetime, timedelta, timezone

import webapp_config
from repositories.builder_usage import BuilderUsageRepository, start_day
from repositories.deck_builder_repo import DeckBuilderRepository

# Events the browser may send (POST /api/deck-builder/track) -> allowed details
CLIENT_EVENTS = {
    "copy_to_builder": {"deck-rec", "top-8", "player", "decks", "deck-snapshot", "deck-stats", "brackets", "other"},
    "export": {"copy", "download"},
    "full_stats": {"builder", "deck_page"},
}

# Events the server logs itself (routes/api/deck_builder.py)
SERVER_EVENTS = {
    "deck_created": {"create_form", "builder", "visualizer", "other"},
    "deck_updated": {"builder", "visualizer", "other"},
    "deck_deleted": set(),
    "made_public": set(),
    "made_private": set(),
    "save_legal": {"legal", "not_legal"},
    "curiosa_import": set(),
    "search_load": set(),
}

ACTION_LABELS = [
    ("deck_created", "New decks saved"),
    ("deck_updated", "Saved changes to a deck"),
    ("save_legal", "Saves by legality"),
    ("copy_to_builder", "Copy to deck builder"),
    ("curiosa_import", "Imported a Curiosa link"),
    ("search_load", "Loaded a deck from search"),
    ("export", "Export"),
    ("full_stats", "Opened Full stats"),
    ("made_public", "Made a deck Public"),
    ("made_private", "Made a deck Private"),
    ("deck_deleted", "Deleted a deck"),
]

DETAIL_LABELS = {
    "create_form": "Create deck form", "builder": "Deck builder", "visualizer": "Deck Visualizer",
    "legal": "Legal", "not_legal": "Not legal yet",
    "copy": "Copied list", "download": "Downloaded .txt",
    "deck_page": "Deck page",
    "deck-rec": "Deck Rec", "top-8": "Top 8 event", "player": "Player profile", "decks": "Saved deck page",
    "deck-snapshot": "Deck snapshot", "deck-stats": "Deck Stats", "brackets": "Bracket", "other": "Other",
}

PAGES = [
    ("build", "Deck builder", "/deck-builder/build"),
    ("visualizer", "Deck Visualizer", "/deck-builder"),
    ("create", "Create deck", "/deck-builder/new"),
    ("saved", "Saved deck pages", "/decks/"),
]


def clean_event(event, detail, allowed: dict) -> tuple[str, str] | None:
    """(event, detail) when both are on the allow list, else None."""
    event = str(event or "")
    if event not in allowed:
        return None
    detail = str(detail or "")
    details = allowed[event]
    if details:
        if detail not in details:
            detail = "other" if "other" in details else ""
            if not detail:
                return None
    else:
        detail = ""
    return event, detail


def _page_key(path: str) -> str | None:
    path = (path or "").split("?")[0].rstrip("/") or "/"
    if path == "/deck-builder":
        return "visualizer"
    if path == "/deck-builder/build":
        return "build"
    if path == "/deck-builder/new":
        return "create"
    if path.startswith("/decks/"):
        return "saved"
    return None


def _days_between(first: str, last: str) -> list[str]:
    d = datetime.strptime(first, "%Y-%m-%d")
    end = datetime.strptime(last, "%Y-%m-%d")
    out = []
    while d <= end:
        out.append(d.strftime("%Y-%m-%d"))
        d += timedelta(days=1)
    return out


def summary(days: int | None = 7, include_admins: bool = False, today: str | None = None,
            admins=None) -> dict:
    today = today or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    start = start_day(days, today)
    admin_ids = {str(a) for a in (webapp_config.ADMINS if admins is None else admins)}

    def skip(uid) -> bool:
        return not include_admins and uid is not None and str(uid) in admin_ids

    repo = BuilderUsageRepository()

    # --- Visits (page tracking) ---
    builder_pages = ("build", "visualizer", "create")
    page_seen = defaultdict(set)       # page -> {(day, visitor)}
    page_people = defaultdict(set)     # page -> {visitor}
    day_seen = defaultdict(set)        # day -> {visitor}
    all_people, logged_in = set(), set()
    for path, day, sid, uid in repo.page_visits(start):
        key = _page_key(path)
        if not key or not day or skip(uid):
            continue
        visitor = f"u:{uid}" if uid else f"s:{sid}"
        page_seen[key].add((day, visitor))
        page_people[key].add(visitor)
        if key in builder_pages:
            day_seen[day].add(visitor)
            all_people.add(visitor)
            if uid:
                logged_in.add(visitor)
    day_visits = defaultdict(int)
    for key in builder_pages:
        for day, _visitor in page_seen[key]:
            day_visits[day] += 1
    pages = [{
        "key": key, "label": label, "path": path,
        "visits": len(page_seen[key]), "people": len(page_people[key]),
    } for key, label, path in PAGES]

    # --- Saved decks ---
    decks = [d for d in DeckBuilderRepository().usage_rows() if not skip(d.get("user_id"))]
    in_window = (lambda day: bool(day) and (start is None or day >= start))
    created = [d for d in decks if in_window(d.get("created"))]
    edited = [d for d in decks if in_window(d.get("updated")) and d.get("updated") != d.get("created")]
    avatars = defaultdict(int)
    for d in created:
        if d.get("avatar"):
            avatars[d["avatar"]] += 1
    created_by_day = defaultdict(int)
    for d in created:
        created_by_day[d["created"]] += 1

    # --- Actions (builder_events) ---
    totals = defaultdict(int)
    people = defaultdict(set)
    details = defaultdict(lambda: defaultdict(int))
    for _day, event, detail, visitor, uid, n in repo.rows(start):
        if skip(uid):
            continue
        totals[event] += n
        people[event].add(visitor)
        if detail:
            details[event][detail] += n
    actions = [{
        "key": key, "label": label, "count": totals.get(key, 0), "people": len(people.get(key, ())),
        "details": sorted(({"key": k, "label": DETAIL_LABELS.get(k, k), "count": v}
                           for k, v in details.get(key, {}).items()), key=lambda r: -r["count"]),
    } for key, label in ACTION_LABELS]

    # --- Daily rows (visits to builder pages + new decks) ---
    days_with_data = set(day_seen) | set(created_by_day)
    daily = []
    if days_with_data:
        first = start or min(days_with_data)
        for day in _days_between(first, today):
            daily.append({
                "day": day,
                "people": len(day_seen.get(day, ())),
                "visits": day_visits.get(day, 0),
                "decks": created_by_day.get(day, 0),
            })

    return {
        "days": days or 0,
        "include_admins": include_admins,
        "actions_since": repo.first_day(),
        "visits": {
            "people": len(all_people),
            "logged_in": len(logged_in),
            "builder_visits": sum(p["visits"] for p in pages if p["key"] in builder_pages),
            "pages": pages,
        },
        "decks": {
            "saved_total": len(decks),
            "public_total": sum(1 for d in decks if d["is_public"]),
            "builders_total": len({d["user_id"] for d in decks}),
            "created": len(created),
            "builders": len({d["user_id"] for d in created}),
            "edited": len(edited),
            "empty": sum(1 for d in created if not d["cards"]),
            "avatars": [{"name": k, "count": v} for k, v in sorted(avatars.items(), key=lambda x: (-x[1], x[0]))[:10]],
        },
        "actions": actions,
        "daily": daily,
    }
