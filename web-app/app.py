"""
Summit Web Application - Refactored with layered architecture.

This is the application factory that ties together:
- Routes (API layer)
- Services (Business logic layer)
- Repositories (Data access layer)
"""

import os
import sys
import logging
from datetime import timedelta
from pathlib import Path
from flask import Flask

# Import web-app config (named webapp_config to avoid conflict with discord-bot's config)
import webapp_config

# Add discord-bot to path for shared utilities (database functions, etc.)
_bot_path = str(Path(__file__).parent.parent / "discord-bot")
if _bot_path not in sys.path:
    sys.path.append(_bot_path)  # append, not insert, to keep web-app priority

from utils.version import APP_VERSION
from utils.auth import get_current_user, is_admin, is_curio_editor
from utils.monitoring import init_monitoring
from utils.site_gate import init_site_gate
from utils.early_release import init_early_release
from routes import register_blueprints
from migrations.enable_wal_mode import enable_wal_mode
from migrations.create_match_reports_web import create_match_reports_web_table
from migrations.add_season_id_to_match_reports_web import migrate as migrate_season_id
from migrations.add_lifetime_elo_after import migrate as migrate_lifetime_elo_after
from migrations.add_avatar_elo_mode import migrate as migrate_avatar_elo_mode
from migrations.add_glicko2_season import migrate as migrate_glicko2_season
from migrations.add_match_records_indexes import migrate as migrate_match_records_indexes
from migrations.add_deck_id_columns import migrate as migrate_deck_id_columns
from migrations.create_analytics_tables import create_analytics_tables
from migrations.create_explorer_tables import create_explorer_tables
from migrations.create_explorer_application_tables import (
    create_explorer_application_tables,
)
from migrations.create_explorer_map_support import create_explorer_map_support
from migrations.create_rumble_tables import create_rumble_tables
from migrations.create_external_matches_table import create_external_matches_table
from migrations.create_deck_builder_tables import create_deck_builder_tables
from migrations.create_card_points_tables import create_card_points_tables
from migrations.create_card_catalog_table import create_card_catalog_table
from migrations.create_bracket_tables import create_bracket_tables
from migrations.refund_bracket_elo import refund_bracket_elo
from migrations.archive_bracket_matches import archive_bracket_matches

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


def create_app() -> Flask:
    """Application factory."""
    app = Flask(__name__)
    app.secret_key = webapp_config.SECRET_KEY

    # Session cookie persistence (30 days) - prevents logout on mobile/browser close
    app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=30)
    app.config['SESSION_COOKIE_SECURE'] = True      # HTTPS only (Cloudflare)
    app.config['SESSION_COOKIE_HTTPONLY'] = True     # No JS access
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'   # CSRF protection

    # Force template reloading (disable caching)
    app.config['TEMPLATES_AUTO_RELOAD'] = True
    app.jinja_env.auto_reload = True
    app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0

    # WAL first so readers stop colliding with bot writes
    try:
        enable_wal_mode()
    except Exception as e:
        logger.error(f"Failed to enable WAL mode: {e}")

    # Ensure required tables exist and run migrations
    try:
        create_match_reports_web_table()
        migrate_season_id()
        migrate_lifetime_elo_after()
    except Exception as e:
        logger.error(f"Failed to ensure match_reports_web table: {e}")

    try:
        migrate_avatar_elo_mode()
    except Exception as e:
        logger.error(f"Failed to ensure avatar ELO mode schema: {e}")

    try:
        migrate_glicko2_season()
    except Exception as e:
        logger.error(f"Failed to ensure Glicko-2 season schema: {e}")

    try:
        migrate_deck_id_columns()
    except Exception as e:
        logger.error(f"Failed to add deck id columns / decks.db: {e}")

    try:
        migrate_match_records_indexes()
    except Exception as e:
        logger.error(f"Failed to ensure match_records indexes: {e}")

    try:
        create_analytics_tables()
    except Exception as e:
        logger.error(f"Failed to ensure analytics tables: {e}")

    try:
        create_explorer_tables()
    except Exception as e:
        logger.error(f"Failed to ensure explorer tables: {e}")

    try:
        create_explorer_application_tables()
    except Exception as e:
        logger.error(f"Failed to ensure explorer application tables: {e}")

    try:
        from services.explorer_dates import backfill_missing_dates
        filled = backfill_missing_dates()
        if filled:
            logger.info(f"Parsed preferred dates for {filled} Explorer application(s)")
    except Exception as e:
        logger.error(f"Failed to backfill Explorer application dates: {e}")

    try:
        create_explorer_map_support()
    except Exception as e:
        logger.error(f"Failed to ensure explorer map support: {e}")

    try:
        # Applicants type states every which way; store US ones as two-letter
        # codes, and re-place pins once with the state-checked lookup.
        from services.explorer_location_cleanup import normalize_states, recheck_pins_once
        changed = normalize_states()
        if changed:
            logger.info(f"Tidied the state on {len(changed)} Explorer application(s)")
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            recheck_pins_once()
            # Once: move pins from the town centre onto each store's address.
            from services.explorer_pins import backfill_store_pins_once, repair_bad_pins_once
            # Once: pins at 0, 0 (or a US store outside the US) moved from the ZIP list.
            repair_bad_pins_once()
            backfill_store_pins_once()
    except Exception as e:
        logger.error(f"Failed to tidy Explorer application locations: {e}")

    if not os.environ.get("PYTEST_CURRENT_TEST"):
        try:
            # Web-sized avatar copies a new release would otherwise make on
            # its first visitors' requests
            from utils.resized_images import start_warming
            start_warming()
        except Exception as e:
            logger.error(f"Failed to start warming avatar copies: {e}")

    try:
        create_rumble_tables()
    except Exception as e:
        logger.error(f"Failed to ensure rumble tables: {e}")

    try:
        create_external_matches_table()
    except Exception as e:
        logger.error(f"Failed to ensure external_matches table: {e}")

    try:
        create_deck_builder_tables()
    except Exception as e:
        logger.error(f"Failed to ensure deck_builder tables: {e}")

    try:
        create_card_points_tables()
    except Exception as e:
        logger.error(f"Failed to ensure card_points tables: {e}")

    try:
        create_card_catalog_table()
    except Exception as e:
        logger.error(f"Failed to ensure card_catalog table: {e}")

    try:
        create_bracket_tables()
    except Exception as e:
        logger.error(f"Failed to ensure bracket tables: {e}")

    try:
        refund_bracket_elo()
    except Exception as e:
        logger.error(f"Failed to refund bracket ELO: {e}")

    try:
        archive_bracket_matches()
    except Exception as e:
        logger.error(f"Failed to archive bracket matches: {e}")

    # Request timing, outbound API timing and resource sampling
    init_monitoring(app)

    # Keep one idle connection open so the last-close WAL checkpoint (an
    # exclusive lock that can last minutes on the big shared dbs) never runs.
    from utils.db_keepalive import hold_open
    hold_open(webapp_config.MATCH_RECORDS_DB_PATH, webapp_config.ELO_DB_PATH)

    # Deck stubs on game rows are filled in from decks.db (services/deck_store.py)
    from services import deck_store
    deck_store.configure(lambda: deck_store.decks_db_path(webapp_config.MATCH_RECORDS_DB_PATH))

    # API gate: /api/* needs an API key or a same-site token (utils/site_gate.py)
    init_site_gate(app)

    # Admins get a canary release from its first step (cookie read by nginx)
    init_early_release(app)

    # Register all blueprints
    register_blueprints(app)

    # Register static file routes
    register_static_routes(app)

    # Register context processor
    @app.context_processor
    def inject_globals():
        """Make current user and app version available to all templates."""
        from services.pilots import is_pilot_active_for_viewer

        admin = is_admin()
        return {
            "current_user": get_current_user(),
            "app_version": APP_VERSION,
            "is_admin": admin,
            "is_curio_editor": is_curio_editor(),
            "show_limited_leaderboard": admin or is_pilot_active_for_viewer("limited_leaderboard"),
        }

    logger.info(f"Application initialized, version: {APP_VERSION}")
    return app


def register_static_routes(app: Flask) -> None:
    """Register routes for serving static files."""
    from flask import send_from_directory

    @app.route("/avatar-images/<path:filename>")
    def avatar_images(filename):
        return send_from_directory(webapp_config.AVATAR_IMAGES_DIR, filename)

    @app.route("/img/<int:width>/<source>/<path:filename>")
    def resized_image(width, source, filename):
        """Web-sized WEBP copy of avatar art or an uploaded image."""
        from utils.resized_images import serve_resized
        return serve_resized(width, source, filename)

    @app.route("/card-images/<path:filename>")
    def card_images(filename):
        response = send_from_directory(webapp_config.CARD_IMAGES_DIR, filename)
        response.cache_control.max_age = 86400 * 30  # 30 days
        response.cache_control.public = True
        return response


# Create the app instance
app = create_app()

if __name__ == "__main__":
    import os
    # SECURITY: Only enable debug mode explicitly via environment variable
    # Never expose debug mode on all interfaces in production
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    host = "127.0.0.1" if not debug_mode else os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", 5000))
    app.run(debug=debug_mode, host=host, port=port)
