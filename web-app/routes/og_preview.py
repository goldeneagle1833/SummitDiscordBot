"""Open Graph preview routes for Discord/social media link embeds.

Discord and other social platforms don't execute JavaScript, so they can't
read meta tags set by the React SPA. Nginx routes /top-8 and /deck-rec
paths to Flask. Flask checks the user agent: bot crawlers get minimal HTML
with dynamic OG meta tags, regular users get the React SPA index.html.
"""

from utils.match_tables import live_matches
import logging
import re
import os
import time
from urllib.parse import quote

from flask import Blueprint, request, send_from_directory

from repositories.events import EventRepository
from repositories.deck_rec_repo import DeckRecRepository
from repositories.elo import EloRepository
from services import provisional
from repositories.card_catalog import CardCatalogRepository
from services.player import PlayerService
from utils.formatting import format_event_name, normalize_card_name
from webapp_config import AVATAR_IMAGES_DIR, MATCH_RECORDS_DB_PATH

logger = logging.getLogger(__name__)

og_preview_bp = Blueprint("og_preview", __name__)

SITE_URL = "https://sorcererssummit.com"
SITE_NAME = "Sorcerers Summit"
DEFAULT_IMAGE = f"{SITE_URL}/static/images/favicon-512.png"
# Wide Summit banner used whenever a page has no picture of its own
DEFAULT_BANNER = f"{SITE_URL}/img/og/page/page/home.png"
BANNER_SIZE = {"width": 1200, "height": 630}
THEME_COLOR = "#1a1a2e"

# Path to the React SPA build output
_SPA_DIR = os.path.join(os.path.dirname(__file__), "..", "frontend", "dist")

BOT_USER_AGENTS = re.compile(
    r"Discordbot|facebookexternalhit|Twitterbot|LinkedInBot|Slackbot|WhatsApp|TelegramBot|"
    r"redditbot|Embedly|Iframely|Cardyb|Bluesky|Mastodon|Pinterestbot|SkypeUriPreview|vkShare|Snapchat",
    re.IGNORECASE,
)


def _is_bot() -> bool:
    """Check if the request is from a known bot crawler."""
    ua = request.headers.get("User-Agent", "")
    return bool(BOT_USER_AGENTS.search(ua))


def _serve_spa():
    """Serve the React SPA index.html for regular (non-bot) users."""
    return send_from_directory(os.path.abspath(_SPA_DIR), "index.html")


# ---------------------------------------------------------------------------
# Deck-rec seed summaries — cached, and only the fields the OG tags need
# ---------------------------------------------------------------------------

_DECK_SUMMARY_TTL = 300  # 5 minutes
_deck_summaries: dict[str, dict] | None = None
_deck_summaries_time = 0.0


def _get_deck_summaries() -> dict[str, dict]:
    """Return {deck_id: {deck_name, avatar_name, player_name, event_name, primer}}.

    Building OG tags needs a deck's name and avatar, nothing more. Loading the
    full corpus — every community deck with its card lists — to read five
    strings cost hundreds of MB on every crawler hit, so only the seed decks
    are read and only these fields are retained.
    """
    global _deck_summaries, _deck_summaries_time
    now = time.monotonic()
    if _deck_summaries is not None and (now - _deck_summaries_time) < _DECK_SUMMARY_TTL:
        return _deck_summaries

    try:
        summaries = {
            deck.deck_id: {
                "deck_name": deck.deck_name,
                "avatar_name": deck.avatar_name,
                "player_name": deck.player_name,
                "event_name": deck.event_name,
                "primer": deck.primer,
                "cards": _slim_cards(deck.card_details),
            }
            for deck in DeckRecRepository().load_seed_decks()
            if deck.deck_id
        }
    except Exception:
        logger.exception("Failed to load deck summaries for OG preview")
        return _deck_summaries or {}

    _deck_summaries = summaries
    _deck_summaries_time = now
    return summaries


def _slim_cards(details) -> tuple:
    """(name, copies, type) per card: all a deck banner needs."""
    out = []
    for c in details or []:
        if isinstance(c, dict) and c.get("name"):
            try:
                qty = int(c.get("qty") or c.get("quantity") or 1)
            except (TypeError, ValueError):
                qty = 1
            out.append((c["name"], qty, str(c.get("type") or "")))
    return tuple(out)


# Decks that aren't seeds (a full event list, or one only on sorcerytcg.com),
# looked up once and kept for an hour so repeat visits cost nothing.
_OTHER_DECKS: dict[str, tuple[float, dict | None]] = {}
_OTHER_DECK_TTL = 3600


def _other_deck_summary(deck_id: str, allow_fetch: bool) -> dict | None:
    """Summary for a Deck Rec deck that isn't a seed: a deck saved in an event
    file, else (link-preview bots only) the copy the deck page itself loads
    from sorcerytcg.com, cached like the page's own fetch."""
    if not deck_id or not re.match(r"^[A-Za-z0-9_-]{2,64}$", deck_id):
        return None
    now = time.monotonic()
    hit = _OTHER_DECKS.get(deck_id)
    if hit and now - hit[0] < _OTHER_DECK_TTL and (hit[1] is not None or not allow_fetch):
        return hit[1]
    from repositories.deck_rec_repo import _get_card_details
    raw, event = None, ""
    try:
        saved = DeckRecRepository().find_event_deck(deck_id)
        if saved:
            raw, event = saved
        elif allow_fetch:
            from routes.api.deck_recommendations import _fetch_live_deck
            raw = _fetch_live_deck(f"https://sorcerytcg.com/decks/{deck_id}")
    except Exception:
        logger.exception("Deck rec preview lookup failed for %s", deck_id)
        raw = None
    summary = None
    if isinstance(raw, dict) and (raw.get("spellbook") or raw.get("avatar")):
        avatars = raw.get("avatar") or [{}]
        summary = {
            "deck_name": raw.get("name") or "Unnamed Deck",
            "avatar_name": (avatars[0] or {}).get("name") or "",
            "player_name": raw.get("username") or "",
            "event_name": event,
            "primer": "",
            "cards": _slim_cards(_get_card_details(raw.get("spellbook") or [], raw.get("atlas") or [])),
        }
    if len(_OTHER_DECKS) > 2000:
        _OTHER_DECKS.clear()
    _OTHER_DECKS[deck_id] = (now, summary)
    return summary


def _deck_rec_summary(deck_id: str, allow_fetch: bool = False) -> dict | None:
    return _get_deck_summaries().get(deck_id) or _other_deck_summary(deck_id, allow_fetch)


def _deck_rec_banner_deck(deck_id: str, seed: dict) -> dict:
    """The deck in the shape services/deck_share_card draws."""
    kicker = "Top 8 deck" if seed.get("event_name") else "Deck recommendation"
    return {
        "id": f"rec-{deck_id}",
        "name": seed.get("deck_name") or "Deck",
        "avatar": {"name": seed.get("avatar_name") or ""},
        "mainboard": [{"name": n, "quantity": q, "type": t} for n, q, t in seed.get("cards") or ()],
        "sideboard": [],
        "kicker": kicker,
    }


def _resolve_avatar_image_url(avatar_name: str) -> str | None:
    """Find the avatar image file and return its public URL."""
    if not avatar_name or not AVATAR_IMAGES_DIR.exists():
        return None
    norm = normalize_card_name(avatar_name).replace("_", "")
    for fname in os.listdir(AVATAR_IMAGES_DIR):
        if not fname.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
            continue
        fname_norm = normalize_card_name(fname.rsplit('.', 1)[0]).replace("_", "")
        if norm in fname_norm or fname_norm.startswith(norm):
            return f"{SITE_URL}/avatar-images/{fname}"
    return None


def _esc(s) -> str:
    return (str(s) if s is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _og_tags(title: str, description: str, url: str, image: str | None = None,
             large_image: dict | None = None, og_type: str = "website") -> str:
    """The <meta> tags for a link card. large_image={'width','height','alt'}
    marks a wide banner image: Reddit, X, Discord and others then show it
    full width (twitter:card summary_large_image) at the right size."""
    if not image:
        # No picture of its own: the wide Summit banner, never the square logo
        # (apps crop that to a small icon)
        image = DEFAULT_BANNER
        large_image = large_image or {**BANNER_SIZE, "alt": title}
    esc = _esc
    tags = [
        f'<meta property="og:title" content="{esc(title)}" />',
        f'<meta property="og:description" content="{esc(description)}" />',
        f'<meta property="og:image" content="{esc(image)}" />',
    ]
    if large_image:
        tags += [
            f'<meta property="og:image:width" content="{large_image["width"]}" />',
            f'<meta property="og:image:height" content="{large_image["height"]}" />',
            '<meta property="og:image:type" content="image/png" />',
            f'<meta property="og:image:alt" content="{esc(large_image.get("alt") or title)}" />',
            '<meta name="twitter:card" content="summary_large_image" />',
            f'<meta name="twitter:title" content="{esc(title)}" />',
            f'<meta name="twitter:description" content="{esc(description)}" />',
            f'<meta name="twitter:image" content="{esc(image)}" />',
            f'<meta name="description" content="{esc(description)}" />',
            f'<link rel="canonical" href="{esc(url)}" />',
        ]
    tags += [
        f'<meta property="og:url" content="{esc(url)}" />',
        f'<meta property="og:type" content="{esc(og_type)}" />',
        f'<meta property="og:site_name" content="{esc(SITE_NAME)}" />',
        f'<meta name="theme-color" content="{THEME_COLOR}" />',
    ]
    return "\n  ".join(tags)


def _og_html(title: str, description: str, url: str, image: str | None = None,
             large_image: dict | None = None, og_type: str = "website") -> str:
    """Render minimal HTML with Open Graph meta tags."""
    esc = _esc
    return f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="UTF-8" />
  {_og_tags(title, description, url, image, large_image, og_type)}
  <meta http-equiv="refresh" content="0;url={esc(url)}" />
  <title>{esc(title)}</title>
</head>
<body></body>
</html>"""


_GENERIC_OG = re.compile(
    r'\s*<meta\s+(?:property="og:[^"]*"|name="(?:theme-color|twitter:[^"]*|description)")[^>]*>', re.I)
_TITLE_TAG = re.compile(r"<title>.*?</title>", re.I | re.S)


def _serve_spa_with_card(title: str, description: str, url: str, image: str | None = None,
                         large_image: dict | None = None, og_type: str = "website"):
    """The React SPA, but with this page's link-card tags in its <head>.

    Some link unfurlers (Reddit's post composer, iMessage, many apps) fetch
    with an ordinary browser user agent, so they never get the bot-only page
    above and used to see the site's generic logo card. Putting the page's
    own tags into the SPA's HTML means every fetcher sees the right card,
    while people still get the normal app.
    """
    from flask import make_response
    try:
        with open(os.path.join(os.path.abspath(_SPA_DIR), "index.html"), encoding="utf-8") as f:
            html = f.read()
    except OSError:
        return _serve_spa()
    html = _GENERIC_OG.sub("", html)
    tags = _og_tags(title, description, url, image, large_image, og_type)
    title_tag = f"<title>{_esc(title)}</title>"
    if _TITLE_TAG.search(html):
        html = _TITLE_TAG.sub(lambda _m: title_tag, html, count=1)
    else:
        tags = f"{title_tag}\n  {tags}"
    if "</head>" in html:
        html = html.replace("</head>", f"  {tags}\n  </head>", 1)
    else:
        html = re.sub(r"(<html[^>]*>)", lambda m: f"{m.group(1)}<head>{tags}</head>", html, count=1, flags=re.I)
    resp = make_response(html)
    resp.headers["Content-Type"] = "text/html; charset=utf-8"
    return resp


def _with_banner(card: dict, kind: str, ident: str, b: dict) -> dict:
    """Point the card's og:image at a wide banner drawn from the page's data
    (see page_share_image below)."""
    from services import page_share_card as psc
    card["image"] = f"{SITE_URL}/img/og/page/{kind}/{quote(str(ident), safe='')}.png?v={psc.banner_key(b)}"
    card["large_image"] = {**BANNER_SIZE, "alt": b["title"]}
    card["_banner"] = b
    return card


def _public_card(card: dict) -> dict:
    """The card without its private _banner key, ready for _og_tags."""
    return {k: v for k, v in card.items() if not k.startswith("_")}


def _events_list_card(_ident: str = "") -> dict:
    from services.page_share_card import banner
    count = None
    try:
        events = EventRepository().get_all_events()
        count = len(events) if events else 0
        description = f"Browse {count} tournament events with top 8 decklists for Sorcery: Contested Realm"
    except Exception:
        description = "Tournament top 8 decklists for Sorcery: Contested Realm"
    card = dict(title="Top 8 Events — Sorcerers Summit", description=description, url=f"{SITE_URL}/top-8")
    tiles = [(f"{count:,}", "events")] if count else []
    return _with_banner(card, "page", "top-8", banner(
        "Top 8", "Top 8 Events", "Tournament decklists from paper and online events", tiles=tiles))


@og_preview_bp.route("/top-8")
def og_events_list():
    """OG preview for the events listing page."""
    if not _is_bot():
        return _serve_spa()
    return _og_html(**_public_card(_events_list_card()))


def _event_card(event_folder: str) -> dict | None:
    """Card for one Top 8 event; None when there's no such event."""
    from services.page_share_card import banner
    repo = EventRepository()
    decks = repo.get_event_decks(event_folder)
    if decks is None:
        return None
    description_text = repo.get_event_description(event_folder)
    event_name = format_event_name(event_folder)
    winner = winner_avatar = ""
    if decks and decks.get("top8_decks"):
        top8 = decks["top8_decks"]
        deck_count = len(top8) + len(decks.get("all_decks") or [])
        winner = top8[0].get("player", "") if top8 else ""
        winner_avatar = top8[0].get("avatar", "") if top8 else ""
        if description_text:
            description = description_text
        elif winner:
            description = f"{deck_count} decklists | Won by {winner}"
        else:
            description = f"{deck_count} decklists from {event_name}"
        sub = f"Won by {winner} on {winner_avatar}" if winner and winner_avatar else (
            f"Won by {winner}" if winner else "Tournament decklists")
        tiles = [(str(deck_count), "decklists")]
        if winner:
            tiles.append((winner, "champion"))
    else:
        description = description_text or f"Decklists from {event_name}"
        sub = "Tournament decklists"
        tiles = []
    card = dict(title=f"{event_name} — Sorcerers Summit", description=description,
                url=f"{SITE_URL}/top-8/{event_folder}")
    return _with_banner(card, "event", event_folder,
                        banner("Top 8 event", event_name, sub, winner_avatar, tiles=tiles))


@og_preview_bp.route("/top-8/<event_folder>")
def og_event_detail(event_folder: str):
    """OG preview for a specific event page."""
    if not _is_bot():
        return _serve_spa()
    try:
        card = _event_card(event_folder)
    except Exception:
        logger.exception("Event OG preview failed for %s", event_folder)
        card = None
    if card is None:
        event_name = format_event_name(event_folder)
        card = dict(title=f"{event_name} — Sorcerers Summit", description=f"Decklists from {event_name}",
                    url=f"{SITE_URL}/top-8/{event_folder}")
    return _og_html(**_public_card(card))


def _deck_rec_list_card(_ident: str = "") -> dict:
    from services.page_share_card import banner
    card = dict(
        title="Deck Recommendations — Sorcerers Summit",
        description="Browse tournament-proven archetypes and community deck recommendations for Sorcery: Contested Realm",
        url=f"{SITE_URL}/deck-rec",
    )
    return _with_banner(card, "page", "deck-rec", banner("Deck Rec", "Deck Recommendations",
                                                         "Tournament-proven decks for every Avatar"))


@og_preview_bp.route("/deck-rec")
def og_deck_rec_list():
    """OG preview for the deck recommendations listing page."""
    if not _is_bot():
        return _serve_spa()
    return _og_html(**_public_card(_deck_rec_list_card()))


def _deck_rec_card(deck_id: str) -> dict | None:
    """Card for one Deck Rec deck; None when there's no such deck."""
    from services import deck_share_card as dsc
    from services.page_share_card import banner
    seed = _deck_rec_summary(deck_id, allow_fetch=_is_bot())
    if not seed:
        return None
    title = seed["deck_name"] or "Deck Recommendation"
    parts = []
    if seed["avatar_name"]:
        parts.append(seed["avatar_name"])
    if seed["player_name"]:
        parts.append(f"by {seed['player_name']}")
    if seed["event_name"]:
        parts.append(f"from {seed['event_name']}")
    if seed["primer"]:
        description = seed["primer"]
    elif parts:
        description = " | ".join(parts)
    else:
        description = "Sorcery: Contested Realm deck recommendation"
    card = dict(title=f"{title} — Sorcerers Summit", description=description,
                url=f"{SITE_URL}/deck-rec/{deck_id}")
    tiles = [(seed["avatar_name"], "avatar")] if seed["avatar_name"] else []
    if seed["player_name"]:
        tiles.append((seed["player_name"], "piloted by"))
    sub = f"from {format_event_name(seed['event_name'])}" if seed["event_name"] else "Tournament-proven deck"
    if seed.get("cards"):
        # The full deck banner: Avatar card + key cards fanned + element chips
        deck = _deck_rec_banner_deck(deck_id, seed)
        owner = seed["player_name"] or ""
        try:
            shares = dsc.element_shares(deck)
        except Exception:
            shares = []
        if shares:
            card["description"] = f"{description} | " + ", ".join(
                f"{dsc.EL_NAME[el]} {pct}%" for el, pct in shares)
        card["image"] = f"{SITE_URL}/img/og/deck-rec/{quote(deck_id, safe='')}.png?v={dsc.card_key(deck, owner)}"
        card["large_image"] = {"width": dsc.WIDTH, "height": dsc.HEIGHT, "alt": title}
        card["_banner"] = banner("Deck recommendation", title, sub, seed["avatar_name"], tiles=tiles)
        return card
    return _with_banner(card, "deck-rec", deck_id,
                        banner("Deck recommendation", title, sub, seed["avatar_name"], tiles=tiles))


@og_preview_bp.route("/img/og/deck-rec/<deck_id>.png")
def deck_rec_share_image(deck_id: str):
    """1200x630 deck banner for a Deck Rec / Top 8 deck (og:image)."""
    from flask import abort, make_response
    from services import deck_share_card as dsc
    seed = _deck_rec_summary(deck_id, allow_fetch=True)
    if not seed or not seed.get("cards"):
        abort(404)
    try:
        data = dsc.get_png(_deck_rec_banner_deck(deck_id, seed), seed.get("player_name") or "")
    except Exception:
        logger.exception("Deck rec share image failed for %s", deck_id)
        abort(404)
    resp = make_response(data)
    resp.headers["Content-Type"] = "image/png"
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@og_preview_bp.route("/deck-rec/<deck_id>")
def og_deck_detail(deck_id: str):
    """OG preview for a specific deck recommendation page.

    Browsers get the SPA with the deck's tags in its <head> too, so link
    unfurlers that fetch like a browser (Reddit's composer, iMessage, many
    chat apps) show the deck instead of the site's generic card.
    """
    try:
        card = _deck_rec_card(deck_id)
    except Exception:
        logger.exception("Deck rec OG preview failed for %s", deck_id)
        card = None
    if card is None:
        card = dict(title="Deck Recommendation — Sorcerers Summit",
                    description="Sorcery: Contested Realm deck recommendation",
                    url=f"{SITE_URL}/deck-rec/{deck_id}")
    card = _public_card(card)
    if not _is_bot():
        return _serve_spa_with_card(**card)
    return _og_html(**card)


def _get_avatar_stats(avatar_name: str) -> dict | None:
    """Query all-time win/loss stats for an avatar across all match sources.

    Mirrors the ?event=all&source=all logic used by the avatar API:
    - match_records (current event, Discord matches)
    - match_records_archive (past events)
    - match_records non-Discord sources
    - external_matches table
    """
    import sqlite3, json as _json

    if not MATCH_RECORDS_DB_PATH.exists():
        return None

    norm = avatar_name.lower().strip()
    wins = losses = 0

    _DECK_NOT_EMPTY = (
        "((json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{}')"
        " OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{}'))"
    )

    def _tally(rows):
        nonlocal wins, losses
        for row in rows:
            for col, is_win in ((row[0], True), (row[1], False)):
                if not col or col in ("", "{}"):
                    continue
                try:
                    d = _json.loads(col)
                    avatar_list = d.get("avatar", [])
                    if avatar_list and avatar_list[0].get("name", "").lower().strip() == norm:
                        if is_win:
                            wins += 1
                        else:
                            losses += 1
                except Exception:
                    pass

    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur = conn.cursor()

        # Current event Discord matches
        try:
            cur.execute(
                f"SELECT json_deck_data_winner, json_deck_data_loser FROM {live_matches()} "
                f"WHERE {_DECK_NOT_EMPTY} AND (source = 'Discord' OR source IS NULL)"
            )
            _tally(cur.fetchall())
        except sqlite3.OperationalError:
            pass

        # Archived past-event matches
        try:
            cur.execute(
                f"SELECT json_deck_data_winner, json_deck_data_loser FROM match_records_archive "
                f"WHERE {_DECK_NOT_EMPTY}"
            )
            _tally(cur.fetchall())
        except sqlite3.OperationalError:
            pass

        # External / non-Discord matches stored in match_records
        try:
            cur.execute(
                f"SELECT json_deck_data_winner, json_deck_data_loser FROM {live_matches()} "
                f"WHERE {_DECK_NOT_EMPTY} AND source != 'Discord' AND source IS NOT NULL"
            )
            _tally(cur.fetchall())
        except sqlite3.OperationalError:
            pass

        # Dedicated external_matches table
        try:
            cur.execute(
                f"SELECT json_deck_data_winner, json_deck_data_loser FROM external_matches "
                f"WHERE {_DECK_NOT_EMPTY}"
            )
            _tally(cur.fetchall())
        except sqlite3.OperationalError:
            pass

        conn.close()
    except Exception:
        return None

    total = wins + losses
    if total == 0:
        return None
    return {"wins": wins, "losses": losses, "total": total, "win_rate": round(wins / total * 100, 1)}


def _player_card(player_id: str, require_known: bool = False) -> dict | None:
    """Card for a player profile (name, rating, record)."""
    from services.page_share_card import banner
    try:
        elo_repo = EloRepository()
        standings = elo_repo.get_all_standings()
        player_row = next((p for p in standings if str(p["user_id"]) == str(player_id)), None)
        if player_row is None and require_known:
            return None

        name = player_row["display_name"] if player_row else "Player"
        elo = player_row["online_elo"] if player_row else 1500
        if provisional.lifetime_is_glicko2():
            # A provisional Glicko-2 lifetime rating is never shown as a number
            games = provisional.standings_games().get(str(player_id), (0, 0))[1]
            if provisional.is_provisional(games):
                elo = provisional.g2.provisional_label(games)

        stats = PlayerService().get_player_stats(player_id)
        wins = stats["wins"] if stats else 0
        losses = stats["losses"] if stats else 0
        win_rate = stats["win_rate"] if stats else None

        parts = [f"Rating: {elo}", f"{wins}W – {losses}L"]
        tiles = [(str(elo), "rating"), (f"{wins}-{losses}", "record")]
        if win_rate is not None and (wins + losses) > 0:
            parts.append(f"{win_rate:.1f}% win rate")
            tiles.append((f"{win_rate:.1f}%", "win rate"))

        description = " | ".join(parts)
    except Exception:
        if require_known:
            raise
        name = "Player"
        description = "Sorcery: Contested Realm player profile"
        tiles = []

    card = dict(title=f"{name} — Sorcerers Summit", description=description,
                url=f"{SITE_URL}/player/{player_id}")
    if name == "Player":
        return card
    return _with_banner(card, "player", player_id, banner(
        "Player profile", name, "Sorcery: Contested Realm on the Summit", tiles=tiles))


@og_preview_bp.route("/player/<player_id>")
def og_player(player_id: str):
    """OG preview for a player profile page."""
    if not _is_bot():
        return _serve_spa()
    return _og_html(**_public_card(_player_card(player_id)))


@og_preview_bp.route("/elo")
def og_elo():
    """OG preview for the ELO leaderboard page."""
    if not _is_bot():
        return _serve_spa()

    try:
        elo_repo = EloRepository()
        standings = elo_repo.get_all_standings()
        if provisional.lifetime_is_glicko2():
            # Only settled Glicko-2 players count as ranked (and can be #1)
            games = provisional.standings_games()
            standings = [
                p for p in standings
                if not provisional.is_provisional(games.get(str(p["user_id"]), (0, 0))[1])
            ]
        count = len(standings) if standings else 0
        if standings:
            top = standings[0]
            top_name = top.get("display_name", "")
            top_elo = top.get("online_elo", 0)
            description = f"{count} ranked players | #1: {top_name} ({top_elo} Rating)"
        else:
            description = f"{count} ranked players on the Sorcery: Contested Realm leaderboard"
    except Exception:
        description = "Rating leaderboard for Sorcery: Contested Realm — see top ranked players"

    card = dict(title="Rating Leaderboard — Sorcerers Summit", description=description, url=f"{SITE_URL}/elo")
    return _og_html(**_public_card(_with_banner(card, "page", "elo", _static_banner("/elo"))))


def _meta_report_card(slug: str | None) -> dict | None:
    from repositories.meta_reports import MetaReportRepository
    from services.meta_report import Period
    from services.page_share_card import banner

    repo = MetaReportRepository()
    if slug is None:
        latest = repo.list_reports(published_only=True)
        slug = latest[0]["slug"] if latest else None
    report = repo.get(slug) if slug else None
    if not report or report["status"] != "published":
        return None
    story = report.get("story") or []
    label = Period.from_slug(report["slug"]).label()
    description = " ".join(s.get("headline", "") for s in story[:2]) or \
        "What the Summit is playing and winning with."
    headline = (story[0].get("headline") if story else "") or "What the Summit is playing and winning with"
    try:
        from services.meta_report import deck_to_beat
        beat = deck_to_beat(report) or ""
    except Exception:
        beat = ""
    card = dict(title=f"Meta Report: {label} — Sorcerers Summit", description=description,
                url=f"{SITE_URL}/meta-report/{report['slug']}")
    return _with_banner(card, "meta-report", report["slug"], banner(
        "Meta Report", label, headline, beat, tiles=[(beat, "deck to beat")] if beat else []))


def _meta_report_og(slug: str | None):
    card = _meta_report_card(slug)
    return _og_html(**_public_card(card)) if card else None


@og_preview_bp.route("/meta-report")
@og_preview_bp.route("/meta-report/<slug>")
def og_meta_report(slug: str | None = None):
    """OG preview for a Meta Report, so shared links show its headline takeaways."""
    if not _is_bot() or (slug is not None and not re.match(r"^\d{4}-\d{2}-[ab]$", slug)):
        return _serve_spa()
    try:
        html = _meta_report_og(slug)
    except Exception:
        logger.exception("Meta report OG preview failed")
        html = None
    if html:
        return html
    card = dict(title="Meta Report — Sorcerers Summit",
                description="What the Summit is playing and winning with, twice a month.",
                url=f"{SITE_URL}/meta-report")
    return _og_html(**_public_card(_with_banner(card, "page", "meta-report", _static_banner("meta-report"))))


# Nginx sends every path under these prefixes to Flask (see
# nginx/summit-web-cloudflare.conf), but only some of them have an OG route.
# Deeper SPA pages such as /avatars/top-players or /elo/limited would 404 on a
# hard load or shared link, so serve them the SPA (bots get that page's card).
# Single-segment paths like /player/<id> still go to their own OG routes,
# which outrank a <path:> rule.
@og_preview_bp.route("/avatars/<path:_subpath>")
@og_preview_bp.route("/elo/<path:_subpath>")
@og_preview_bp.route("/player/<path:_subpath>")
@og_preview_bp.route("/top-8/<path:_subpath>")
@og_preview_bp.route("/deck-rec/<path:_subpath>")
@og_preview_bp.route("/meta-report/<path:_subpath>")
def spa_subpage(_subpath: str):
    """Serve the React SPA for nested pages that have no OG preview."""
    # Everyone gets the app; its <head> carries the page's link card for
    # link previews (bots and browser-like unfurlers alike)
    return _serve_spa_with_card(**_public_card(_static_page_card(request.path)))


@og_preview_bp.route("/avatars")
def og_avatars_list():
    """OG preview for the avatars listing page."""
    if not _is_bot():
        return _serve_spa()
    return _og_html(**_public_card(_static_page_card("/avatars")))


def _avatar_card(avatar_name: str, with_stats: bool = True) -> dict | None:
    """Card for an Avatar page; None when no Avatar has that name."""
    from services.page_share_card import banner
    try:
        known = CardCatalogRepository().get_card(avatar_name)
    except Exception:
        known = None
    if not known or "avatar" not in str(known.get("card_type") or known.get("type") or "").lower():
        return None
    name = known["name"]
    stats = _get_avatar_stats(avatar_name) if with_stats else None
    if stats:
        description = (
            f"{stats['total']} matches | {stats['win_rate']}% win rate "
            f"({stats['wins']}W – {stats['losses']}L)"
        )
    else:
        description = f"Match stats and win rate for {name} in Sorcery: Contested Realm"
    card = dict(title=f"{name} — Sorcerers Summit", description=description,
                url=f"{SITE_URL}/avatar/{avatar_name}")
    tiles = []
    if stats:
        tiles = [(f"{stats['win_rate']}%", "win rate"), (f"{stats['total']:,}", "games"),
                 (f"{stats['wins']}-{stats['losses']}", "record")]
    return _with_banner(card, "avatar", name, banner(
        "Avatar", name, "Win rates, matchups, decks and top players", name, tiles=tiles))


@og_preview_bp.route("/avatar/<path:avatar_name>")
def og_avatar_detail(avatar_name: str):
    """OG preview for a specific avatar's stats page."""
    if not _is_bot():
        return _serve_spa()

    card = _avatar_card(avatar_name)
    if card is None:
        stats = _get_avatar_stats(avatar_name)
        if stats:
            description = (
                f"{stats['total']} matches | {stats['win_rate']}% win rate "
                f"({stats['wins']}W – {stats['losses']}L)"
            )
        else:
            description = f"Match stats and win rate for {avatar_name} in Sorcery: Contested Realm"
        card = dict(title=f"{avatar_name} — Sorcerers Summit", description=description,
                    url=f"{SITE_URL}/avatar/{avatar_name}", image=_resolve_avatar_image_url(avatar_name))
    return _og_html(**_public_card(card))


def _card_page_card(card_name: str) -> dict | None:
    """Card for a card page; None when there's no such card."""
    from services.page_share_card import banner
    card = CardCatalogRepository().get_card(card_name)
    if not card:
        return None
    parts = [card[k] for k in ("card_type", "elements", "rarity") if card.get(k)]
    description = " · ".join(parts) if parts else "Card stats for Sorcery: Contested Realm"
    out = dict(title=f"{card['name']} — Sorcerers Summit", description=description,
               url=f"{SITE_URL}/card/{card_name}")
    tiles = []
    if card.get("cost") not in (None, ""):
        tiles.append((str(card["cost"]).removesuffix(".0"), "cost"))
    if card.get("card_type"):
        tiles.append((card["card_type"], "type"))
    if card.get("rarity"):
        tiles.append((card["rarity"], "rarity"))
    elements = re.findall(r"[A-Za-z]+", str(card.get("elements") or ""))
    sub = " · ".join(p for p in [card.get("sub_types") or "", "win rates, decks and play stats"] if p)
    return _with_banner(out, "card", card["name"], banner(
        "Card stats", card["name"], sub, card["name"], tiles=tiles, elements=elements))


@og_preview_bp.route("/card/<path:card_name>")
def og_card_detail(card_name: str):
    """OG preview for a specific card's stats page."""
    if not _is_bot():
        return _serve_spa()
    try:
        card = _card_page_card(card_name)
    except Exception:
        logger.exception("Card OG preview failed for %s", card_name)
        card = None
    if card is None:
        card = dict(title=f"{card_name} — Sorcerers Summit",
                    description="Card stats for Sorcery: Contested Realm",
                    url=f"{SITE_URL}/card/{card_name}")
    return _og_html(**_public_card(card))


# ---------------------------------------------------------------------------
# Player articles: shared links show the article's title, author and summary
# ---------------------------------------------------------------------------

@og_preview_bp.route("/articles")
def og_articles_list():
    """OG preview for the Player Articles blog."""
    card = _public_card(_static_page_card("/articles"))
    if not _is_bot():
        return _serve_spa_with_card(**card)
    return _og_html(**card)


def _published_article(article_id: int) -> dict | None:
    try:
        from repositories.articles import ArticleRepository
        article = ArticleRepository().get(article_id)
    except Exception:
        logger.exception("Article OG preview failed")
        return None
    return article if article and article.get("status") == "approved" else None


def _article_card(article: dict) -> dict:
    """Link-card fields for one published article."""
    from services.article_share_card import card_key, WIDTH, HEIGHT
    image = f"{SITE_URL}/img/og/article/{article['id']}.png?v={card_key(article)}"
    large = {"width": WIDTH, "height": HEIGHT, "alt": article["title"]}
    detail = f"{article['reading_minutes']} min read"
    if article.get("external_url"):
        detail = f"on {article.get('external_site') or 'another site'}"
        if article.get("external_image"):
            # Linked article: keep that page's own preview image
            image, large = article["external_image"], None
    return dict(
        # Just the article's title: Reddit fills the post title from it
        title=article["title"],
        description=f"by {article['author_name']} · {article['category']} · {detail}. {article['summary']}",
        url=f"{SITE_URL}/articles/{article['id']}-{article['slug']}",
        image=image,
        large_image=large,
        og_type="article",
    )


@og_preview_bp.route("/articles/<slug>")
def og_article_detail(slug: str):
    """OG preview for one published article (drafts get the generic card)."""
    m = re.match(r"^(\d+)", slug)
    article = _published_article(int(m.group(1))) if m else None
    if not _is_bot():
        return _serve_spa_with_card(**_article_card(article)) if article else _serve_spa()
    if not article:
        return og_articles_list()
    return _og_html(**_article_card(article))


@og_preview_bp.route("/img/og/article/<int:article_id>.png")
def article_share_image(article_id: int):
    """1200x630 share banner for a published article (og:image)."""
    from flask import abort, make_response
    article = _published_article(article_id)
    if not article:
        abort(404)
    from services.article_share_card import get_png
    try:
        data = get_png(article)
    except Exception:
        logger.exception("Article share image failed for %s", article_id)
        abort(404)
    resp = make_response(data)
    resp.headers["Content-Type"] = "image/png"
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@og_preview_bp.route("/articles/<path:_subpath>")
def articles_subpage(_subpath: str):
    """/articles/mine, /articles/new, /articles/<id>/edit: always the SPA."""
    return _serve_spa()


# ---------------------------------------------------------------------------
# Deck builder decks: /decks/<id> and /deck-builder/build?deck=<id>
# ---------------------------------------------------------------------------

def _public_saved_deck(deck_id: str | None):
    """(deck, owner name) for a Public deck builder deck, else None.

    Private decks never get a card of their own, so a pasted link can't show
    anything the owner hasn't made public.
    """
    if not deck_id:
        return None
    try:
        from repositories.deck_builder_repo import DeckBuilderRepository
        deck = DeckBuilderRepository().get_any_deck(deck_id)
    except Exception:
        logger.exception("Deck OG preview failed for %s", deck_id)
        return None
    if not deck or not deck.get("is_public"):
        return None
    owner_name = ""
    try:
        from repositories.user_profiles import UserProfileRepository
        profile = UserProfileRepository().get_by_user_id(str(deck.get("user_id")))
        owner_name = (profile or {}).get("display_name") or ""
    except Exception:
        logger.exception("Deck OG owner lookup failed for %s", deck_id)
    return deck, owner_name


def _saved_deck_card(deck: dict, owner_name: str) -> dict:
    from services import deck_share_card as dsc
    avatar = dsc.avatar_name(deck)
    who = " · ".join(p for p in [avatar, f"by {owner_name}" if owner_name else ""] if p)
    description = " | ".join(p for p in [who, dsc.count_line(deck).replace("  ·  ", ", "), dsc.element_line(deck)] if p)
    return dict(
        title=deck.get("name") or "Deck",
        description=f"{description}. Sorcery: Contested Realm deck on Sorcerers Summit.",
        url=f"{SITE_URL}/decks/{deck['id']}",
        image=f"{SITE_URL}/img/og/deck/{deck['id']}.png?v={dsc.card_key(deck, owner_name)}",
        large_image={"width": dsc.WIDTH, "height": dsc.HEIGHT, "alt": deck.get("name") or "Deck"},
    )


def _deck_builder_card() -> dict:
    return _public_card(_static_page_card("/deck-builder"))


def _private_deck_card(deck_id: str | None) -> dict:
    """A deck that isn't Public (or doesn't exist): a plain deck banner that
    shows nothing about the deck itself."""
    try:
        detail = _private_deck_banner_card(deck_id) if deck_id else None
    except Exception:
        logger.exception("Private deck preview failed for %s", deck_id)
        detail = None
    if detail:
        return _public_card(detail)
    card = _public_card(_static_page_card("/decks"))
    if deck_id:
        card["url"] = f"{SITE_URL}/decks/{deck_id}"
    return card


def _deck_page(deck_id: str | None, fallback: dict | None):
    found = _public_saved_deck(deck_id)
    card = _saved_deck_card(*found) if found else fallback
    if not _is_bot():
        return _serve_spa_with_card(**card) if card else _serve_spa()
    return _og_html(**(card or _deck_builder_card()))


@og_preview_bp.route("/decks/<deck_id>")
def og_saved_deck(deck_id: str):
    """A saved deck builder deck (Public ones get a card with a deck banner)."""
    return _deck_page(deck_id, _private_deck_card(deck_id))


@og_preview_bp.route("/deck-builder/build")
def og_deck_builder_build():
    """Builder links with ?deck=<id> preview like /decks/<id> when the deck is Public."""
    deck_id = request.args.get("deck")
    return _deck_page(deck_id, _private_deck_card(deck_id) if deck_id else _deck_builder_card())


@og_preview_bp.route("/deck-builder")
def og_deck_builder():
    card = _deck_builder_card()
    if not _is_bot():
        return _serve_spa_with_card(**card)
    return _og_html(**card)


@og_preview_bp.route("/deck-builder/<path:_subpath>")
def deck_builder_subpage(_subpath: str):
    """/deck-builder/new etc.: always the SPA."""
    return _serve_spa()


@og_preview_bp.route("/img/og/deck/<deck_id>.png")
def deck_share_image(deck_id: str):
    """1200x630 share banner for a Public deck builder deck (og:image)."""
    from flask import abort, make_response
    found = _public_saved_deck(deck_id)
    if not found:
        abort(404)
    from services.deck_share_card import get_png
    try:
        data = get_png(*found)
    except Exception:
        logger.exception("Deck share image failed for %s", deck_id)
        abort(404)
    resp = make_response(data)
    resp.headers["Content-Type"] = "image/png"
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


# ---------------------------------------------------------------------------
# Every other page: a wide banner with the page's name
# ---------------------------------------------------------------------------

# path -> (kicker, page title, line under the title / link description).
# Looked up by full path first, then by its first segment; anything else
# gets the home page's card. Keys double as the banner's image name.
_STATIC_PAGES: dict[str, tuple[str, str, str]] = {
    "/": ("Sorcery: Contested Realm", "Sorcerers Summit",
          "Ranked matchmaking, leaderboards, Meta Reports, Top 8 decks and more"),
    "/groups": ("Community", "Community Groups", "Local playgroups and teams of Sorcery players on the Summit"),
    "/elo": ("Leaderboard", "Rating Leaderboard", "The top ranked Sorcery players on the Summit"),
    "/elo/limited": ("Leaderboard", "Limited Leaderboard", "The best Limited players on the Summit"),
    "/elo/global": ("Leaderboard", "Lifetime Leaderboard", "Every ranked game, every season"),
    "/season": ("Leaderboard", "Past Seasons", "Final standings from every Summit season"),
    "/precon": ("Precon ladder", "Lavamancer vs Frostmage", "The precon ladder on the Summit"),
    "/lmfm": ("Precon ladder", "Lavamancer vs Frostmage", "The precon ladder on the Summit"),
    "/player": ("Player profile", "Player Profile", "Ratings, decks and match history"),
    "/deck-stats": ("Player stats", "Deck Stats", "A player's decks and matchups"),
    "/match-history": ("Ranked", "Match History", "The latest ranked games on the Summit"),
    "/standings": ("Season", "Season Standings", "Who's in the running for the top cut"),
    "/brackets": ("Season", "Brackets", "Top cut brackets, live and past"),
    "/top-8": ("Top 8", "Top 8 Events", "Tournament decklists from paper and online events"),
    "/stats": ("Top 8", "Event Stats", "Avatars and cards from tournament Top 8s"),
    "/deck-rec": ("Deck Rec", "Deck Recommendations", "Tournament-proven decks for every Avatar"),
    "/deck-archetypes": ("Decks", "Deck Archetypes", "Every archetype in the Summit meta"),
    "/meta-report": ("Meta Report", "Meta Report", "What the Summit is playing and winning with"),
    "/avatars": ("Avatars", "Avatar Stats", "Win rates, matchups and top players for every Avatar"),
    "/avatars/top-players": ("Avatars", "Top Avatar Players", "The best player on every Avatar"),
    "/cards": ("Cards", "Card Stats", "Win rates and play rates for every card"),
    "/card-stats": ("Cards", "Card Stats", "Win rates and play rates for every card"),
    "/popular-cards": ("Cards", "Popular Cards", "The most played cards on the Summit"),
    "/elements": ("Elements", "Elements", "How each element is doing in the meta"),
    "/fun-stats": ("Fun Stats", "Fun Stats", "Streaks, records and odd facts from Summit games"),
    "/year-in-review": ("Year in review", "Year in Review", "A year of Sorcery on the Summit"),
    "/articles": ("Player articles", "Player Articles",
                  "Strategy, deck guides and tournament stories written by the Summit community."),
    "/community": ("Community", "Community", "Streams, videos and links from Summit players"),
    "/life-counter": ("Tools", "Life Counter", "Track life and report paper games"),
    "/deck-builder": ("Deck builder", "Deck Builder", "Build, save and share Sorcery: Contested Realm decks."),
    "/decks": ("Summit deck", "Sorcery Deck", "A deck on Sorcerers Summit"),
    "/token-creator": ("Tools", "Token Creator", "Make your own Sorcery tokens"),
    "/store": ("Summit Store", "Summit Store", "Token packs, coaching and more from Sorcerers Summit"),
    "/coaching": ("Coaching", "Sorcery Coaching", "Book a session with a Summit coach"),
    "/sell": ("Summit Store", "Sell on the Summit", "Sell your tokens in the Summit Store"),
    "/explorer": ("Explorer Series", "Explorer Series", "Community Sorcery events near you"),
    "/explorer-series": ("Explorer Series", "Explorer Series", "Community Sorcery events near you"),
    "/find": ("Events", "Find the Summit", "Find us at the event"),
    "/rumble": ("Rumble", "Rumble", "Sorcery on the Summit"),
    "/search": ("Search", "Search", "Players, cards, decks and pages"),
    "/about": ("About", "About Sorcerers Summit", "The ranked community for Sorcery: Contested Realm"),
    "/contact": ("Contact", "Contact Us", "Get in touch with Sorcerers Summit"),
    "/help": ("Help", "Help", "How the Summit works"),
    "/deck-help": ("Help", "Deck Help", "How to link and check your deck"),
    "/summit-format": ("Format", "The Summit Format", "The rules we play by"),
    "/new-features": ("What's new", "New Features", "The latest changes to Sorcerers Summit"),
    "/feedback": ("Feedback", "Feedback Board", "Ideas and bug reports from Summit players"),
    "/privacy": ("Legal", "Privacy Policy", "How Sorcerers Summit handles your data"),
    "/terms": ("Legal", "Terms of Use", "The rules for using Sorcerers Summit"),
    "/data-terms": ("Legal", "Data Terms", "How Summit data may be used"),
    "/creator": ("Creators", "Creator Hub", "For Sorcery content creators"),
    "/login": ("Sign in", "Sign in to Sorcerers Summit", "Ranked matchmaking for Sorcery: Contested Realm"),
}

def _static_key(path: str) -> str:
    path = "/" + (path or "").strip("/")
    if path in _STATIC_PAGES:
        return path
    first = "/" + path.strip("/").split("/", 1)[0]
    return first if first in _STATIC_PAGES else "/"


def _static_banner(key: str) -> dict:
    from services.page_share_card import banner
    kicker, title, sub = _STATIC_PAGES[_static_key(key)]
    return banner(kicker, title, sub)


def _static_page_card(path: str) -> dict:
    """Card for any page without data of its own: its name on a Summit banner."""
    key = _static_key(path)
    kicker, title, sub = _STATIC_PAGES[key]
    card = dict(
        title="Sorcerers Summit" if key == "/" else f"{title} — Sorcerers Summit",
        description=sub if key != "/" else
        "Leaderboards, events, deck recommendations and more for Sorcery: Contested Realm",
        url=f"{SITE_URL}{path if path.startswith('/') else '/' + path}",
    )
    name = "home" if key == "/" else key.strip("/").replace("/", "~")
    return _with_banner(card, "page", name, _static_banner(key))


def og_any_page(_sub: str = ""):
    """The other site pages (see _STATIC_PAGES).

    nginx sends only link-preview bots here (normal visitors get the React
    app straight from disk), so they see the page's name on a wide Summit
    banner instead of the square logo. A browser that lands here anyway still
    gets the app.
    """
    card = _public_card(_static_page_card(request.path))
    if not _is_bot():
        return _serve_spa_with_card(**card)
    return _og_html(**card)


# Pages that have their own preview routes above
_OWN_ROUTES = {"/store", "/player", "/top-8", "/deck-rec", "/meta-report", "/avatars", "/articles", "/deck-builder", "/decks", "/elo"}
for _key in _STATIC_PAGES:
    if _key in _OWN_ROUTES or _key.count("/") > 1:
        continue  # nested keys (/elo/limited...) are served by spa_subpage
    og_preview_bp.add_url_rule(_key, "og_any_page", og_any_page)
    if _key != "/":
        og_preview_bp.add_url_rule(f"{_key}/<path:_sub>", "og_any_page", og_any_page)


# ---------------------------------------------------------------------------
# Store: /store?item=<id> and private listing links /store/p/<token>
# ---------------------------------------------------------------------------

def _money(cents, currency: str = "USD") -> str:
    try:
        amount = int(cents or 0) / 100
    except (TypeError, ValueError):
        return ""
    sign = "$" if (currency or "USD").upper() in ("USD", "CAD", "AUD") else ""
    text = f"{sign}{amount:,.2f}"
    return text if sign else f"{text} {currency.upper()}"


def _product_card(product: dict | None, url: str, kind: str, ident: str) -> dict | None:
    """Card for one store listing: its photo, price and a line of what it is."""
    from repositories.store import StoreRepository
    from services.page_share_card import banner
    if not product or not product.get("is_active"):
        return None
    repo = StoreRepository()
    try:
        front = repo.get_storefront(product.get("storefront_id")) if product.get("storefront_id") else None
    except Exception:
        front = None
    if front is not None and not front.get("is_active", 1):
        return None
    name = product.get("name") or "Store item"
    price = _money(product.get("price_cents"), product.get("currency") or "USD")
    kind_of = (product.get("product_type") or "physical")
    tiles = [(price, "from" if kind_of == "coaching" else "price")] if price else []
    stock = product.get("stock_quantity")
    if stock == 0:
        tiles.append(("Sold out", "stock"))
    elif stock is not None and stock <= 5:
        tiles.append((str(stock), "left"))
    seller = (front or {}).get("name") if (front or {}).get("seller_mode") else ""
    store_name = (front or {}).get("name") if front and not front.get("seller_mode") else "Summit Store"
    if kind_of == "coaching":
        sub = "Coaching · chat with your coach in a private Discord channel"
    elif kind_of == "discord_role":
        sub = "Discord role · added to your account after payment"
    else:
        sub = f"Sold and shipped by {seller}" if seller else "Ships within the continental US"
    desc_bits = [b for b in [price, (product.get("description") or "").strip()] if b]
    images = product.get("images") or []
    card = dict(
        title=f"{name} — Sorcerers Summit",
        description=" · ".join(desc_bits)[:300] or f"{name} in the {store_name}",
        url=url,
    )
    return _with_banner(card, kind, ident, banner(
        store_name or "Summit Store", name, sub, photo=images[0] if images else None, tiles=tiles))


def _store_item_card(product_id: str) -> dict | None:
    from repositories.store import StoreRepository
    if not str(product_id).isdigit():
        return None
    product = StoreRepository().get_product(int(product_id))
    if not product or product.get("is_private"):
        return None  # private listings only preview through their own link
    return _product_card(product, f"{SITE_URL}/store?item={product['id']}", "store", str(product["id"]))


def _store_private_card(token: str) -> dict | None:
    from repositories.store import StoreRepository
    product = StoreRepository().get_private_product(token)
    return _product_card(product, f"{SITE_URL}/store/p/{token}", "store-p", token)


@og_preview_bp.route("/store")
def og_store():
    """The store; ?item=<id> links show that item (photo + price)."""
    card = None
    item = request.args.get("item")
    if item:
        try:
            card = _store_item_card(item)
        except Exception:
            logger.exception("Store item preview failed for %s", item)
    if card is None and request.args.get("storefront") == "coaching":
        card = _static_page_card("/coaching")
    card = _public_card(card or _static_page_card("/store"))
    if not _is_bot():
        return _serve_spa_with_card(**card)
    return _og_html(**card)


@og_preview_bp.route("/store/p/<token>")
def og_store_private(token: str):
    """A private listing's own link: it previews that item."""
    try:
        card = _store_private_card(token)
    except Exception:
        logger.exception("Private listing preview failed")
        card = None
    card = _public_card(card or _static_page_card("/store"))
    if not _is_bot():
        return _serve_spa_with_card(**card)
    return _og_html(**card)


@og_preview_bp.route("/store/<path:_sub>")
def og_store_subpage(_sub: str):
    return og_any_page(_sub)


# ---------------------------------------------------------------------------
# Private deck builder decks: Avatar + element mix only (no name, no cards)
# ---------------------------------------------------------------------------

PRIVATE_DECK_DETAIL = True  # False = a plain "Sorcery Deck" banner


def _private_deck_banner_card(deck_id: str) -> dict | None:
    if not PRIVATE_DECK_DETAIL or not deck_id or deck_id.isdigit():
        return None
    from repositories.deck_builder_repo import DeckBuilderRepository
    from services import deck_share_card as dsc
    from services.page_share_card import banner
    deck = DeckBuilderRepository().get_any_deck(deck_id)
    if not deck or deck.get("is_public"):
        return None  # Public decks have their own deck banner
    avatar = dsc.avatar_name(deck)
    if not avatar:
        return None
    shares = dsc.element_shares(deck)
    card = dict(
        title=f"{avatar} deck — Sorcerers Summit",
        description=" · ".join([avatar] + [f"{dsc.EL_NAME[el]} {pct}%" for el, pct in shares])
        + ". A Sorcery: Contested Realm deck on Sorcerers Summit.",
        url=f"{SITE_URL}/decks/{deck_id}",
    )
    return _with_banner(card, "deck", deck_id, banner(
        "Summit deck", f"{avatar} deck", "Sorcery: Contested Realm", avatar, elements=shares))


def _static_image_card(name: str) -> dict | None:
    key = "/" if name == "home" else "/" + name.replace("~", "/")
    return _static_page_card(key) if key in _STATIC_PAGES else None


def _guild_card(guild_id: str, invite_code: str | None = None) -> dict | None:
    """A guild page (or one of its invite links): name, tag, emblem, banner, members, season record."""
    from repositories.guilds import GuildRepository
    from services import guild_stats
    from services.page_share_card import banner
    from utils import guild_media
    if not str(guild_id).isdigit():
        return None
    repo = GuildRepository()
    guild = repo.get(int(guild_id))
    if not guild:
        return None
    members = repo.members(guild["id"])
    ids = [m["user_id"] for m in members]
    try:
        season = guild_stats.totals(guild_stats.season_records(ids), ids)
    except Exception:
        season = {"wins": 0, "losses": 0, "games": 0, "win_rate": None}
    media = repo.approved_media([guild["id"]]).get(guild["id"], {})
    emblem = guild_media.public_url(media.get("emblem"))
    banner_url = guild_media.public_url(media.get("banner"))
    count = len(members)
    tiles = [(str(count), "member" if count == 1 else "members")]
    if season["games"]:
        tiles.append((f"{season['wins']}-{season['losses']}", "season"))
        tiles.append((f"{season['win_rate']:.0f}%", "win rate"))
    leader = next((m.get("display_name") for m in members if m.get("role") == "leader"), None)
    name = f"{guild['name']} [{guild['tag']}]"
    about = (guild.get("description") or "").strip()
    if invite_code:
        kicker, title = "Group invite", f"Join {guild['name']}"
        sub = f"You're invited to join [{guild['tag']}] on Sorcerers Summit"
        url = f"{SITE_URL}/groups/join/{invite_code}"
        desc = f"Join {name} on Sorcerers Summit. {about}".strip()
        kind, ident = "group-invite", invite_code
    else:
        kicker, title = "Community group", name
        sub = about[:90] or (f"Led by {leader}" if leader else "A community group on Sorcerers Summit")
        url = f"{SITE_URL}/groups/{guild['id']}"
        desc = about or f"{name}, a group of Sorcery players on Sorcerers Summit"
        kind, ident = "group", str(guild["id"])
    card = dict(title=f"{title} — Sorcerers Summit", description=desc[:300], url=url)
    return _with_banner(card, kind, ident, banner(
        kicker, title, sub, photo=emblem or banner_url, backdrop=banner_url, tiles=tiles))


def _guild_invite_card(code: str) -> dict | None:
    from repositories.guilds import GuildRepository
    invite = GuildRepository().get_invite(code)
    if not invite or GuildRepository.invite_problem(invite):
        return None  # dead links preview as the plain Guilds page
    return _guild_card(str(invite["guild_id"]), invite_code=code)


def _guild_page(card_fn, ident: str):
    try:
        card = card_fn(ident)
    except Exception:
        logger.exception("Guild preview failed for %s", ident)
        card = None
    card = _public_card(card or _static_page_card("/groups"))
    if not _is_bot():
        return _serve_spa_with_card(**card)
    return _og_html(**card)


@og_preview_bp.route("/groups/<guild_id>")
@og_preview_bp.route("/guilds/<guild_id>")
def og_guild(guild_id: str):
    """A guild's page: its name, emblem, banner and season record."""
    return _guild_page(_guild_card, guild_id)


@og_preview_bp.route("/groups/join/<code>")
@og_preview_bp.route("/guilds/join/<code>")
def og_guild_invite(code: str):
    """An invite link: "Join <guild>" with its emblem."""
    return _guild_page(_guild_invite_card, code)


# kind -> builds the page's card (with its banner) from the page's own data,
# or None when there's no such page. The image route draws only these.
_BANNER_KINDS = {
    "page": _static_image_card,
    "event": _event_card,
    "deck-rec": _deck_rec_card,
    "player": lambda ident: _player_card(ident, require_known=True),
    "meta-report": lambda slug: _meta_report_card(slug) if re.match(r"^\d{4}-\d{2}-[ab]$", slug) else None,
    "avatar": _avatar_card,
    "card": _card_page_card,
    "store": _store_item_card,
    "store-p": _store_private_card,
    "deck": _private_deck_banner_card,
    "group": _guild_card,
    "group-invite": _guild_invite_card,
}


@og_preview_bp.route("/img/og/page/<kind>/<path:ident>.png")
def page_share_image(kind: str, ident: str):
    """1200x630 share banner for a page (og:image)."""
    from flask import abort, make_response
    from services.page_share_card import get_png
    from services.page_share_card import cached_png
    build = _BANNER_KINDS.get(kind)
    if build is None:
        abort(404)
    # Drawn before (the ?v= is the banner's key): no need to look anything up
    data = cached_png(request.args.get("v", ""))
    if data is not None and build is not None:
        resp = make_response(data)
        resp.headers["Content-Type"] = "image/png"
        resp.headers["Cache-Control"] = "public, max-age=86400"
        return resp
    try:
        card = build(ident)
    except Exception:
        logger.exception("Page share card lookup failed for %s/%s", kind, ident)
        card = None
    if not card or not card.get("_banner"):
        abort(404)
    try:
        data = get_png(card["_banner"])
    except Exception:
        logger.exception("Page share image failed for %s/%s", kind, ident)
        abort(404)
    resp = make_response(data)
    resp.headers["Content-Type"] = "image/png"
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp
