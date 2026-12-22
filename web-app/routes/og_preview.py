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
    image = image or DEFAULT_IMAGE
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


_GENERIC_OG = re.compile(r'\s*<meta\s+(?:property="og:[^"]*"|name="theme-color")[^>]*>', re.I)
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


@og_preview_bp.route("/top-8")
def og_events_list():
    """OG preview for the events listing page."""
    if not _is_bot():
        return _serve_spa()

    try:
        repo = EventRepository()
        events = repo.get_all_events()
        count = len(events) if events else 0
        description = f"Browse {count} tournament events with top 8 decklists for Sorcery: Contested Realm"
    except Exception:
        description = "Tournament top 8 decklists for Sorcery: Contested Realm"

    return _og_html(
        title="Top 8 Events — Sorcerers Summit",
        description=description,
        url=f"{SITE_URL}/top-8",
    )


@og_preview_bp.route("/top-8/<event_folder>")
def og_event_detail(event_folder: str):
    """OG preview for a specific event page."""
    if not _is_bot():
        return _serve_spa()

    try:
        repo = EventRepository()
        decks = repo.get_event_decks(event_folder)
        description_text = repo.get_event_description(event_folder)
        event_name = format_event_name(event_folder)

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

            image = _resolve_avatar_image_url(winner_avatar)
        else:
            description = description_text or f"Decklists from {event_name}"
            image = None
    except Exception:
        event_name = format_event_name(event_folder)
        description = f"Decklists from {event_name}"
        image = None

    return _og_html(
        title=f"{event_name} — Sorcerers Summit",
        description=description,
        url=f"{SITE_URL}/top-8/{event_folder}",
        image=image,
    )


@og_preview_bp.route("/deck-rec")
def og_deck_rec_list():
    """OG preview for the deck recommendations listing page."""
    if not _is_bot():
        return _serve_spa()

    return _og_html(
        title="Deck Recommendations — Sorcerers Summit",
        description="Browse tournament-proven archetypes and community deck recommendations for Sorcery: Contested Realm",
        url=f"{SITE_URL}/deck-rec",
    )


@og_preview_bp.route("/deck-rec/<deck_id>")
def og_deck_detail(deck_id: str):
    """OG preview for a specific deck recommendation page.

    Browsers get the SPA with the deck's tags in its <head> too, so link
    unfurlers that fetch like a browser (Reddit's composer, iMessage, many
    chat apps) show the deck instead of the site's generic card.
    """
    try:
        seed = _get_deck_summaries().get(deck_id)

        if seed:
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

            image = _resolve_avatar_image_url(seed["avatar_name"])
        else:
            title = "Deck Recommendation"
            description = "Sorcery: Contested Realm deck recommendation"
            image = None
    except Exception:
        title = "Deck Recommendation"
        description = "Sorcery: Contested Realm deck recommendation"
        image = None

    card = dict(
        title=f"{title} — Sorcerers Summit",
        description=description,
        url=f"{SITE_URL}/deck-rec/{deck_id}",
        image=image,
    )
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


@og_preview_bp.route("/player/<player_id>")
def og_player(player_id: str):
    """OG preview for a player profile page."""
    if not _is_bot():
        return _serve_spa()

    try:
        elo_repo = EloRepository()
        player_service = PlayerService()

        elo_data = elo_repo.get_user_elo(player_id)
        standings = elo_repo.get_all_standings()
        player_row = next((p for p in standings if str(p["user_id"]) == str(player_id)), None)

        name = player_row["display_name"] if player_row else "Player"
        elo = player_row["online_elo"] if player_row else 1500
        if provisional.lifetime_is_glicko2():
            # A provisional Glicko-2 lifetime rating is never shown as a number
            games = provisional.standings_games().get(str(player_id), (0, 0))[1]
            if provisional.is_provisional(games):
                elo = provisional.g2.provisional_label(games)

        stats = player_service.get_player_stats(player_id)
        wins = stats["wins"] if stats else 0
        losses = stats["losses"] if stats else 0
        win_rate = stats["win_rate"] if stats else None

        parts = [f"Rating: {elo}", f"{wins}W – {losses}L"]
        if win_rate is not None and (wins + losses) > 0:
            parts.append(f"{win_rate:.1f}% win rate")

        description = " | ".join(parts)
    except Exception:
        name = "Player"
        description = "Sorcery: Contested Realm player profile"

    return _og_html(
        title=f"{name} — Sorcerers Summit",
        description=description,
        url=f"{SITE_URL}/player/{player_id}",
    )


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

    return _og_html(
        title="Rating Leaderboard — Sorcerers Summit",
        description=description,
        url=f"{SITE_URL}/elo",
    )


def _meta_report_og(slug: str | None):
    from repositories.meta_reports import MetaReportRepository
    from services.meta_report import Period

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
    return _og_html(
        title=f"Meta Report: {label} — Sorcerers Summit",
        description=description,
        url=f"{SITE_URL}/meta-report/{report['slug']}",
    )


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
    return html or _og_html(
        title="Meta Report — Sorcerers Summit",
        description="What the Summit is playing and winning with, twice a month.",
        url=f"{SITE_URL}/meta-report",
    )


# Nginx sends every path under these prefixes to Flask (see
# nginx/summit-web-cloudflare.conf), but only some of them have an OG route.
# Deeper SPA pages such as /avatars/top-players or /elo/limited would 404 on a
# hard load or shared link, so serve them the SPA. Single-segment paths like
# /player/<id> still go to their own OG routes, which outrank a <path:> rule.
@og_preview_bp.route("/avatars/<path:_subpath>")
@og_preview_bp.route("/elo/<path:_subpath>")
@og_preview_bp.route("/player/<path:_subpath>")
@og_preview_bp.route("/top-8/<path:_subpath>")
@og_preview_bp.route("/deck-rec/<path:_subpath>")
@og_preview_bp.route("/meta-report/<path:_subpath>")
def spa_subpage(_subpath: str):
    """Serve the React SPA for nested pages that have no OG preview."""
    return _serve_spa()


@og_preview_bp.route("/avatars")
def og_avatars_list():
    """OG preview for the avatars listing page."""
    if not _is_bot():
        return _serve_spa()

    return _og_html(
        title="Avatar Stats — Sorcerers Summit",
        description="Win rates, match counts, and top players for every avatar in Sorcery: Contested Realm",
        url=f"{SITE_URL}/avatars",
    )


@og_preview_bp.route("/avatar/<path:avatar_name>")
def og_avatar_detail(avatar_name: str):
    """OG preview for a specific avatar's stats page."""
    if not _is_bot():
        return _serve_spa()

    stats = _get_avatar_stats(avatar_name)
    image = _resolve_avatar_image_url(avatar_name)

    if stats:
        description = (
            f"{stats['total']} matches | {stats['win_rate']}% win rate "
            f"({stats['wins']}W – {stats['losses']}L)"
        )
    else:
        description = f"Match stats and win rate for {avatar_name} in Sorcery: Contested Realm"

    return _og_html(
        title=f"{avatar_name} — Sorcerers Summit",
        description=description,
        url=f"{SITE_URL}/avatar/{avatar_name}",
        image=image,
    )


@og_preview_bp.route("/card/<path:card_name>")
def og_card_detail(card_name: str):
    """OG preview for a specific card's stats page."""
    if not _is_bot():
        return _serve_spa()

    try:
        catalog = CardCatalogRepository()
        card = catalog.get_card(card_name)
        if card:
            parts = []
            if card.get("card_type"):
                parts.append(card["card_type"])
            if card.get("elements"):
                parts.append(card["elements"])
            if card.get("rarity"):
                parts.append(card["rarity"])
            description = " · ".join(parts) if parts else "Card stats for Sorcery: Contested Realm"
            title = card["name"]
        else:
            title = card_name
            description = "Card stats for Sorcery: Contested Realm"
    except Exception:
        title = card_name
        description = "Card stats for Sorcery: Contested Realm"

    return _og_html(
        title=f"{title} — Sorcerers Summit",
        description=description,
        url=f"{SITE_URL}/card/{card_name}",
    )


# ---------------------------------------------------------------------------
# Player articles: shared links show the article's title, author and summary
# ---------------------------------------------------------------------------

@og_preview_bp.route("/articles")
def og_articles_list():
    """OG preview for the Player Articles blog."""
    card = dict(
        title="Player Articles — Sorcerers Summit",
        description="Strategy, deck guides and tournament stories written by the Summit community.",
        url=f"{SITE_URL}/articles",
    )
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


_DECK_BUILDER_CARD = dict(
    title="Deck Builder — Sorcerers Summit",
    description="Build, save and share Sorcery: Contested Realm decks.",
    url=f"{SITE_URL}/deck-builder",
)


def _deck_page(deck_id: str | None, fallback: dict | None):
    found = _public_saved_deck(deck_id)
    card = _saved_deck_card(*found) if found else fallback
    if not _is_bot():
        return _serve_spa_with_card(**card) if card else _serve_spa()
    return _og_html(**(card or _DECK_BUILDER_CARD))


@og_preview_bp.route("/decks/<deck_id>")
def og_saved_deck(deck_id: str):
    """A saved deck builder deck (Public ones get a card with a deck banner)."""
    return _deck_page(deck_id, None)


@og_preview_bp.route("/deck-builder/build")
def og_deck_builder_build():
    """Builder links with ?deck=<id> preview like /decks/<id> when the deck is Public."""
    return _deck_page(request.args.get("deck"), _DECK_BUILDER_CARD)


@og_preview_bp.route("/deck-builder")
def og_deck_builder():
    if not _is_bot():
        return _serve_spa_with_card(**_DECK_BUILDER_CARD)
    return _og_html(**_DECK_BUILDER_CARD)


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
