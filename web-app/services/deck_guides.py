"""Avatar deck guides: a guided article form plus Summit's own numbers.

A deck guide is a player article (category "Deck Guide") written through
the guide template: deck style, eight sections (each a note plus up to a few
cards) and the Avatars it is strong and weak against.  The template is saved
as JSON on the article (``guide_data``) and also turned into the article body
(Markdown, rendered by the same safe renderer every article uses), so a guide
reads like any other article on /articles and goes through the same review.

The Guide tab on an Avatar page also shows numbers from ranked games:
the cards most often in that Avatar's decks and how those games went.
They are totals over many games, never a deck list, and only cover games
up to the latest data release (1st/15th), like the rest of the Avatar page.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
from datetime import timedelta

import webapp_config
from services import article_content as content
from services.shared_stats_cache import SharedStatsCache
from services import deck_store

logger = logging.getLogger(__name__)

GUIDE_CATEGORY = "Deck Guide"
STYLES = ("Aggro", "Control", "Midrange", "Combo", "Other")

# key, heading, hint, max cards. Order is the order the guide reads in.
SECTIONS = (
    ("summary", "Deck Summary", "The deck's overall purpose, win condition, and strongest phase of the game.", 0),
    ("avatar", "Your Avatar", "The Avatar's ability, role, and synergy with the game plan.", 0),
    ("spells", "Key Spells", "Core spells, their roles, and when to play them.", 8),
    ("sites", "Key Sites", "Threshold needs, site sequencing, and spell synergies.", 8),
    ("early", "Early Game (Turns 1-4)", "Opening hand, site development, early pressure or defense.", 4),
    ("mid", "Mid Game (Turns 5-8)", "Power spikes, resource management, and key combinations.", 4),
    ("late", "Late Game (Turns 9+)", "Finishers, inevitability, and closing out the game.", 4),
    ("collection", "Collection", "Collection choices, when to bring them in, and what to replace.", 6),
)
SECTION_KEYS = tuple(s[0] for s in SECTIONS)
NOTE_MAX = 4000
MATCHUP_PICKS = 4
REQUIRED_SECTIONS = ("summary",)

# Key cards from ranked games
KEY_CARD_DAYS = 90          # look back this far from the latest data release
KEY_CARD_MIN_GAMES = 20     # an Avatar needs this many games before cards show
KEY_CARD_LIMIT = 10
_key_card_cache = SharedStatsCache("avatar-guide-cards", version=1, ttl=6 * 3600)


# ---------------------------------------------------------------------------
# Names we accept

def avatar_names() -> list[str]:
    """Every Avatar card in the catalog."""
    try:
        conn = sqlite3.connect(str(webapp_config.ELO_DB_PATH))
        try:
            rows = conn.execute(
                "SELECT name FROM card_catalog WHERE card_type = 'Avatar' ORDER BY name COLLATE NOCASE"
            ).fetchall()
        finally:
            conn.close()
        return [r[0] for r in rows]
    except sqlite3.Error:
        logger.exception("Could not read Avatar names")
        return []


def resolve_avatar(raw, known: list[str] | None = None) -> str | None:
    """The catalog spelling of an Avatar name, or None if it isn't one.
    With an empty catalog (fresh install) any tidy name is accepted."""
    name = content.clean_text(raw)[:60]
    if not name:
        return None
    known = avatar_names() if known is None else known
    if not known:
        return name if re.fullmatch(r"[A-Za-z][A-Za-z '\-]{1,59}", name) else None
    low = name.lower()
    return next((a for a in known if a.lower() == low), None)


# ---------------------------------------------------------------------------
# Template in, Markdown out

def parse_guide(raw, card_lookup) -> tuple[dict | None, str | None]:
    """Validate the guide JSON the editor sends -> (guide, error).

    ``card_lookup(name)`` returns ``(catalog name, image file)`` or None for a
    card we have no art for.
    """
    if isinstance(raw, str):
        try:
            raw = deck_store.loads(raw or "{}")
        except ValueError:
            return None, "The guide couldn't be read. Reload the page and try again."
    if not isinstance(raw, dict):
        return None, "The guide couldn't be read. Reload the page and try again."

    known = avatar_names()
    avatar = resolve_avatar(raw.get("avatar"), known)
    if not avatar:
        return None, "Pick the Avatar this guide is for."
    style = content.clean_text(raw.get("style"))
    if style not in STYLES:
        style = ""

    sections_in = raw.get("sections") if isinstance(raw.get("sections"), dict) else {}
    sections = {}
    for key, heading, _hint, max_cards in SECTIONS:
        sec = sections_in.get(key) if isinstance(sections_in.get(key), dict) else {}
        note = content.clean_text(sec.get("note"), multiline=True)
        if len(note) > NOTE_MAX:
            return None, f"Keep {heading} to {NOTE_MAX:,} characters."
        cards = []
        seen = set()
        for name in (sec.get("cards") or [])[: max_cards * 2]:
            if len(cards) >= max_cards:
                break
            found = card_lookup(content.clean_text(str(name))[:80]) if name else None
            if not found:
                continue
            if found[0].lower() in seen:
                continue
            seen.add(found[0].lower())
            cards.append({"name": found[0], "image": found[1]})
        sections[key] = {"note": note, "cards": cards}

    for key in REQUIRED_SECTIONS:
        if not sections[key]["note"]:
            return None, "Fill in the Deck Summary."

    def avatar_list(field):
        out = []
        for name in (raw.get(field) or [])[: MATCHUP_PICKS * 2]:
            a = resolve_avatar(name, known)
            if a and a != avatar and a not in out:
                out.append(a)
            if len(out) >= MATCHUP_PICKS:
                break
        return out

    strong, weak = avatar_list("strong"), avatar_list("weak")
    weak = [a for a in weak if a not in strong]
    return {"avatar": avatar, "style": style, "sections": sections,
            "strong": strong, "weak": weak}, None


def guide_markdown(guide: dict) -> str:
    """The article body for a guide: one heading per filled-in section."""
    parts = [f"**Avatar:** [[{guide['avatar']}]]"]
    if guide.get("style"):
        parts[0] += f"  \n**Style:** {guide['style']}"
    for key, heading, _hint, _max in SECTIONS:
        sec = guide["sections"].get(key) or {}
        note, cards = sec.get("note") or "", sec.get("cards") or []
        if not note and not cards:
            continue
        block = [f"## {heading}"]
        if cards:
            block.append("\n".join(f"- [[{c['name']}]]" for c in cards))
        if note:
            block.append(note)
        parts.append("\n\n".join(block))
    if guide.get("strong") or guide.get("weak"):
        block = ["## Matchups"]
        if guide.get("strong"):
            block.append("**Strong against:** " + ", ".join(f"[[{a}]]" for a in guide["strong"]))
        if guide.get("weak"):
            block.append("**Weak against:** " + ", ".join(f"[[{a}]]" for a in guide["weak"]))
        parts.append("\n\n".join(block))
    return "\n\n".join(parts)


def load_guide(raw: str | None) -> dict | None:
    if not raw:
        return None
    try:
        data = deck_store.loads(raw)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def template() -> dict:
    """The section list for the editor and the Guide tab."""
    return {"styles": list(STYLES),
            "sections": [{"key": k, "heading": h, "hint": hint, "max_cards": m}
                         for k, h, hint, m in SECTIONS],
            "matchup_picks": MATCHUP_PICKS, "note_max": NOTE_MAX}


# ---------------------------------------------------------------------------
# Key cards from ranked games (totals only)

def _avatar_of(value) -> str | None:
    """The Avatar name from a deck's "avatar" field: a list of cards (the
    usual shape), a single card object, or a bare name."""
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, dict):
        value = value.get("name")
    return str(value) if isinstance(value, str) and value.strip() else None


def _zone_names(raw: dict, zone: str) -> set[str]:
    out = set()
    cards = raw.get(zone)
    if not isinstance(cards, list):
        return out
    for card in cards:
        if isinstance(card, dict) and card.get("name"):
            out.add(str(card["name"]))
    return out


def _side(raw_json: str | None) -> tuple[str, set[str], set[str]] | None:
    """(avatar, spellbook names, atlas names) for a stored deck."""
    if not raw_json or raw_json in ("", "{}"):
        return None
    try:
        raw = deck_store.loads(raw_json)
    except (TypeError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    avatar = _avatar_of(raw.get("avatar"))
    if not avatar:
        return None
    spells = _zone_names(raw, "spellbook")
    if not spells:
        return None
    return str(avatar), spells, _zone_names(raw, "atlas")


def _period(now=None) -> tuple[str, str]:
    from services.data_release import released_through
    end = released_through(now)
    return (end - timedelta(days=KEY_CARD_DAYS - 1)).isoformat(), end.isoformat()


def build_key_cards(period_from: str, period_through: str, db_path=None) -> dict:
    """{avatar: {"games", "wins", "spells": [...], "sites": [...]}} for every
    Avatar, from ranked + competitive unranked games in the period."""
    from services.meta_report import _shift_day, _utc_day
    from utils.match_tables import DATA_MATCH_FILTER

    path = str(db_path or webapp_config.MATCH_RECORDS_DB_PATH)
    if not os.path.exists(path):
        return {}
    tallies: dict[str, dict] = {}
    seen: set = set()
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        for table, id_col in (("match_records", "match_id"),
                              ("match_records_archive", "original_match_id"),
                              ("season_match_records", "match_id")):
            try:
                cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            except sqlite3.Error:
                continue
            if not {"json_deck_data_winner", "json_deck_data_loser", "timestamp"} <= cols:
                continue
            ranked = f" AND {DATA_MATCH_FILTER}" if "match_type" in cols else ""
            ident = id_col if id_col in cols else "NULL"
            rows = conn.execute(
                f"""SELECT {ident}, json_deck_data_winner, json_deck_data_loser, timestamp
                    FROM {table}
                    WHERE substr(timestamp, 1, 10) BETWEEN ? AND ? {ranked}""",
                (_shift_day(period_from, -1), _shift_day(period_through, 1)),
            )
            for match_id, winner_json, loser_json, stamp in rows:
                day = _utc_day(stamp)
                if day is None or not period_from <= day <= period_through:
                    continue
                if match_id is not None:
                    if match_id in seen:
                        continue
                    seen.add(match_id)
                for raw, won in ((winner_json, True), (loser_json, False)):
                    side = _side(raw)
                    if side is None:
                        continue
                    avatar, spells, sites = side
                    t = tallies.setdefault(avatar, {"games": 0, "wins": 0, "spells": {}, "sites": {}})
                    t["games"] += 1
                    t["wins"] += int(won)
                    for zone, names in (("spells", spells), ("sites", sites)):
                        bucket = t[zone]
                        for n in names:
                            rec = bucket.get(n)
                            if rec is None:
                                rec = bucket[n] = [0, 0]
                            rec[0] += 1
                            rec[1] += int(won)
    finally:
        conn.close()

    from utils.card_images import resolve_card_image
    out = {}
    for avatar, t in tallies.items():
        games = t["games"]
        entry = {"games": games, "wins": t["wins"],
                 "win_rate": round(t["wins"] / games * 100, 1) if games else 0}
        for zone in ("spells", "sites"):
            ranked_cards = sorted(t[zone].items(), key=lambda kv: (-kv[1][0], kv[0]))
            cards = []
            for name, (n, wins) in ranked_cards[:KEY_CARD_LIMIT]:
                cards.append({"name": name, "games": n,
                              "play_rate": round(n / games * 100, 1),
                              "win_rate": round(wins / n * 100, 1) if n else 0,
                              "image": resolve_card_image(name)})
            entry[zone] = cards
        out[avatar] = entry
    return out


def key_cards(avatar: str, now=None) -> dict:
    """Cards most often in this Avatar's ranked decks (totals only)."""
    period_from, period_through = _period(now)
    data = _key_card_cache.get(
        ("all", period_from, period_through),
        lambda: build_key_cards(period_from, period_through),
    ) or {}
    low = avatar.lower()
    entry = next((v for k, v in data.items() if k.lower() == low), None)
    base = {"avatar": avatar, "from": period_from, "through": period_through,
            "min_games": KEY_CARD_MIN_GAMES}
    if not entry or entry["games"] < KEY_CARD_MIN_GAMES:
        return {**base, "games": entry["games"] if entry else 0, "spells": [], "sites": []}
    return {**base, **entry}


def warm_key_cards(now=None) -> None:
    """Load or build the Guide tab card totals in the background (worker start)."""
    period_from, period_through = _period(now)
    _key_card_cache.warm(("all", period_from, period_through),
                         lambda: build_key_cards(period_from, period_through))
