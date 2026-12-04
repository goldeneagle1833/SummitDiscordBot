"""Miscellaneous API routes."""

from utils.match_tables import live_matches
import logging
from flask import Blueprint, jsonify, request, session
from services.youtube import get_latest_videos
from webapp_config import (
    MATCH_RECORDS_DB_PATH,
    ELO_DB_PATH,
    FART_SCORES_DB_PATH,
    COMMUNITY_DB_PATH,
    ADMINS,
)
from utils.auth import is_admin, is_moderator, is_explorer_admin, is_rumble_admin, is_card_points_admin, require_admin, require_auth
from utils.store_auth import is_store_admin

misc_bp = Blueprint("misc", __name__)
logger = logging.getLogger(__name__)


@misc_bp.route("/me")
def me():
    """Return current authenticated user from session, or 401 if not logged in."""
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"error": "Not authenticated"}), 401
    return jsonify({
        "user_id": str(user_id),
        "username": session.get("username"),
        "avatar": session.get("avatar"),
        "auth_provider": session.get("auth_provider"),
        "is_admin": str(user_id) in ADMINS,
        "is_creator": session.get("is_creator", False) or str(user_id) in ADMINS,
        "is_explorer_admin": is_explorer_admin(),
        "is_rumble_admin": is_rumble_admin(),
        "is_card_points_admin": is_card_points_admin(),
        "is_store_admin": is_store_admin(),
        "is_store_staff": _is_store_staff(str(user_id)),
        "is_bracket_organizer": _is_bracket_organizer(),
        "is_article_reviewer": _is_article_reviewer(),
        "is_moderator": is_moderator(),
        "needs_welcome": bool(session.get("welcome_setup")),
    })


@misc_bp.route("/me/welcome-done", methods=["POST"])
@require_auth
def welcome_done():
    """The new player saved or skipped the welcome pop-up: don't show it again."""
    session.pop("welcome_setup", None)
    return jsonify({"success": True})


def _is_article_reviewer() -> bool:
    """Admins, or the Discord IDs in ARTICLE_REVIEWER_IDS."""
    try:
        from routes.api.articles import is_article_reviewer
        return is_article_reviewer()
    except Exception:
        logger.exception("Article reviewer lookup failed")
        return False


def _is_bracket_organizer() -> bool:
    """Admins, or holders of the Discord role that lets them run brackets."""
    try:
        from utils.bracket_organizers import is_bracket_organizer
        return is_bracket_organizer()
    except Exception:
        logger.exception("Bracket organizer lookup failed")
        return False


def _is_store_staff(user_id: str) -> bool:
    """Full store admin, or runs at least one storefront (sees Store Admin)."""
    if is_store_admin():
        return True
    try:
        from repositories.store import StoreRepository
        return bool(StoreRepository().storefront_roles_for_user(user_id))
    except Exception:
        logger.exception("Storefront role lookup failed")
        return False


@misc_bp.route("/logout")
def logout():
    """Clear session and log out user (API alias for /auth/logout)."""
    username = session.get("username", "Unknown")
    session.clear()
    logger.info(f"User {username} logged out via /api/logout")
    return jsonify({"success": True})


@misc_bp.route("/recent-event")
def recent_event():
    """Get the most recently added top-8 event if within 48 hours."""
    from repositories.events import EventRepository
    repo = EventRepository()
    event = repo.get_recent_event(hours=48)
    return jsonify({"event": event})


@misc_bp.route("/status")
def status():
    """Simple API endpoint to check if the server is running."""
    return jsonify({"status": "online", "message": "Summit Web App is running!"})


# Countries Cardmarket serves (EU/EEA, UK, Switzerland and the rest of
# geographic Europe it ships within). Used only to decide whether to show the
# "Buy on Cardmarket" button.
EUROPE_COUNTRIES = frozenset("""
    AD AL AT AX BA BE BG CH CY CZ DE DK EE ES FI FO FR GB GG GI GR HR HU IE IM
    IS IT JE LI LT LU LV MC MD ME MK MT NL NO PL PT RO RS SE SI SK SM UA VA XK
""".split())


@misc_bp.route("/visitor-region")
def visitor_region():
    """Visitor's country from Cloudflare's CF-IPCountry header.

    country is null when the header is missing or unknown (local dev,
    Tor, or IP geolocation turned off); the front end then falls back to
    the browser's time zone.
    """
    country = (request.headers.get("CF-IPCountry") or "").strip().upper()
    if len(country) != 2 or country in ("XX", "T1"):
        return jsonify({"country": None, "europe": None})
    return jsonify({"country": country, "europe": country in EUROPE_COUNTRIES})


@misc_bp.route("/youtube-videos")
def youtube_videos():
    """Get latest videos from community YouTube channels."""
    videos = get_latest_videos()
    return jsonify(videos)


@misc_bp.route("/spotlight")
def spotlight():
    """Get today's community spotlight (player of the day, community link, etc.)."""
    from services.spotlight import get_daily_spotlight
    return jsonify(get_daily_spotlight())


@misc_bp.route("/kudos-spotlight")
def kudos_spotlight():
    """Today's Player of the Day picked from kudos (positive player reports)."""
    from services.spotlight import get_kudos_player_of_the_day
    return jsonify(get_kudos_player_of_the_day())


@misc_bp.route("/event-spotlight")
def event_spotlight():
    """Get a random recent top-8 event for the homepage carousel."""
    from services.spotlight import get_random_recent_event
    return jsonify(get_random_recent_event())


@misc_bp.route("/community")
def community():
    """Get community links: Discord servers, websites, and YouTube channels."""
    from repositories.community import CommunityRepository
    from concurrent.futures import ThreadPoolExecutor
    from services.discord_icons import add_icons
    from services.link_previews import add_previews
    repo = CommunityRepository()
    with ThreadPoolExecutor(max_workers=2) as pool:
        servers = pool.submit(add_icons, repo.get_discord_servers())
        websites = pool.submit(add_previews, repo.get_websites())
        return jsonify({
            "discord_servers": servers.result(),
            "websites": websites.result(),
        })


@misc_bp.route("/link-previews/decks")
def deck_link_previews():
    """Link previews for deck pages (?url=...&url=...), like Discord embeds.

    Only sorcerytcg.com / Play Sorcery Online deck links are fetched, so this can't
    be used to fetch arbitrary pages; at most 12 per call, cached by the service.
    """
    from services.curiosa import is_deck_url
    from services.link_previews import get_previews
    urls = [u for u in request.args.getlist("url") if u and is_deck_url(u)][:12]
    return jsonify({"previews": get_previews(urls) if urls else {}})


@misc_bp.route("/community", methods=["POST"])
@require_admin
def add_community_entry():
    """Add a community entry (Discord server, YouTube channel, or website). Admin only."""
    from repositories.community import CommunityRepository
    repo = CommunityRepository()
    data = request.get_json()
    if not data:
        return jsonify({"error": "Request body required"}), 400

    entry_type = data.get("type")
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Name is required"}), 400

    added_by = str(session.get("user_id", ""))

    if entry_type == "discord":
        invite_url = (data.get("invite_url") or "").strip()
        state = (data.get("state") or "").strip()
        if not invite_url or not state:
            return jsonify({"error": "invite_url and state are required"}), 400
        row_id = repo.add_discord_server(name, invite_url, state, data.get("description", "").strip(), added_by)
    elif entry_type == "youtube":
        channel_id = (data.get("channel_id") or "").strip()
        channel_url = (data.get("channel_url") or "").strip()
        if not channel_id or not channel_url:
            return jsonify({"error": "channel_id and channel_url are required"}), 400
        row_id = repo.add_youtube_channel(name, channel_id, channel_url, added_by)
    elif entry_type == "website":
        url = (data.get("url") or "").strip()
        if not url:
            return jsonify({"error": "url is required"}), 400
        row_id = repo.add_website(name, url, data.get("description", "").strip(), added_by)
    else:
        return jsonify({"error": "type must be 'discord', 'youtube', or 'website'"}), 400

    logger.info(f"Community entry added: type={entry_type}, name={name}, id={row_id}, by={added_by}")
    return jsonify({"success": True, "id": row_id}), 201


@misc_bp.route("/community/<entry_type>/<int:entry_id>", methods=["DELETE"])
@require_admin
def delete_community_entry(entry_type, entry_id):
    """Delete a community entry by type and ID. Admin only."""
    from repositories.community import CommunityRepository
    repo = CommunityRepository()
    if entry_type not in ("discord", "youtube", "website"):
        return jsonify({"error": "type must be 'discord', 'youtube', or 'website'"}), 400
    deleted = repo.delete_entry(entry_type, entry_id)
    if not deleted:
        return jsonify({"error": "Entry not found"}), 404
    deleted_by = str(session.get("user_id", ""))
    logger.info(f"Community entry deleted: type={entry_type}, id={entry_id}, by={deleted_by}")
    return jsonify({"success": True})


@misc_bp.route("/debug/database-status")
def database_status():
    """Debug endpoint to check database file paths and existence (admin only)."""
    if not is_admin():
        return jsonify({"error": "Unauthorized"}), 403

    databases = {
        "match_records": {
            "path": str(MATCH_RECORDS_DB_PATH),
            "exists": MATCH_RECORDS_DB_PATH.exists(),
        },
        "elo": {
            "path": str(ELO_DB_PATH),
            "exists": ELO_DB_PATH.exists(),
        },
        "fart_scores": {
            "path": str(FART_SCORES_DB_PATH),
            "exists": FART_SCORES_DB_PATH.exists(),
        },
        "community": {
            "path": str(COMMUNITY_DB_PATH),
            "exists": COMMUNITY_DB_PATH.exists(),
        },
    }

    # Try to get row counts for existing databases
    for db_name, db_info in databases.items():
        if db_info["exists"]:
            try:
                import sqlite3
                conn = sqlite3.connect(db_info["path"])
                cur = conn.cursor()

                # Get table names
                cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
                tables = [row[0] for row in cur.fetchall()]
                db_info["tables"] = tables

                # Get row counts for main tables
                if db_name == "match_records" and "match_records" in tables:
                    cur.execute(f"SELECT COUNT(*) FROM {live_matches()}")
                    db_info["row_count"] = cur.fetchone()[0]

                conn.close()
            except Exception as e:
                db_info["error"] = str(e)

    return jsonify(databases)


@misc_bp.route("/analytics-config")
def analytics_config():
    """PostHog settings for the React app; empty token = tracking off."""
    import webapp_config

    token = webapp_config.POSTHOG_PROJECT_TOKEN
    return jsonify({"posthog_token": token or None,
                    "posthog_host": webapp_config.POSTHOG_HOST if token else None})
