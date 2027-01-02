"""API route blueprints."""

from flask import Blueprint

api_bp = Blueprint("api", __name__)

# Site token for the React front end (see utils/site_gate.py).  Every other
# /api/* route requires an API key or this token.
from utils.site_gate import site_token_view

api_bp.add_url_rule("/site-token", endpoint="site_token", view_func=site_token_view)

# Import and register sub-blueprints
from routes.api.leaderboard import leaderboard_bp
from routes.api.matches import matches_bp
from routes.api.players import players_bp
from routes.api.avatars import avatars_bp
from routes.api.cards import cards_bp
from routes.api.games import games_bp
from routes.api.misc import misc_bp
from routes.api.streamers import streamers_bp
from routes.api.external_matches import external_matches_bp
from routes.api.partner_accounts import partner_accounts_bp
from routes.api.partner_ratings import partner_ratings_bp
from routes.api.partner_blocks import partner_blocks_bp
from routes.api.partner_skill_match import partner_skill_match_bp
from routes.api.partner_kudos import partner_kudos_bp
from routes.api.partner_discord_activity import partner_discord_activity_bp
from routes.api.partner_match_corrections import partner_match_corrections_bp
from routes.api.partner_replay_posts import partner_replay_posts_bp
from routes.api.admin import admin_bp
from routes.api.match_reporting import match_reporting_bp
from routes.api.curios import curios_bp
from routes.api.limited import limited_bp
from routes.api.fun_stats import fun_stats_bp
from routes.api.events import events_bp
from routes.api.analytics import analytics_bp
from routes.api.views import views_bp
from routes.api.year_review import year_review_bp
from routes.api.stream_overlay import stream_overlay_bp
from routes.api.deck_recommendations import deck_rec_bp
from routes.api.deck_archetypes import deck_archetypes_bp
from routes.api.meta_reports import meta_reports_bp
from routes.api.creator import creator_bp
from routes.api.explorer import explorer_bp
from routes.api.explorer_applications import explorer_applications_bp
from routes.api.rumble import rumble_bp
from routes.api.deck_builder import deck_builder_bp
from routes.api.store import store_bp
from routes.api.coaching import coaching_bp
from routes.api.sellers import sellers_bp
from routes.api.coach_applications import coach_applications_bp
from routes.api.guilds import guilds_bp
from routes.api.card_points import card_points_bp
from routes.api.reaction_roles import reaction_roles_bp
from routes.api.matchmaking import matchmaking_bp
from routes.api.website_queue import website_queue_bp
from routes.api.feedback import feedback_bp
from routes.api.monitoring import monitoring_bp
from routes.api.brackets import brackets_bp
from routes.api.ranked_analytics import ranked_analytics_bp
from routes.api.season_badges import season_badges_bp
from routes.api.staples import staples_bp
from routes.api.public_matches import public_matches_bp
from routes.api.mcp_account import mcp_account_bp
from routes.api.paper_finishes import paper_finishes_bp
from routes.api.four_cores import four_cores_bp
from routes.api.articles import articles_bp
from routes.api.nav import nav_bp
from routes.api.site_features import site_features_bp
from routes.api.event_finder import event_finder_bp
from routes.api.precon import precon_bp
from routes.api.standings_hub import standings_hub_bp
from routes.api.site_search import site_search_bp
from routes.api.mod_tools import mod_tools_bp
from routes.api.pilots import pilots_bp
from routes.api.meta_deck import meta_deck_bp

api_bp.register_blueprint(leaderboard_bp)
api_bp.register_blueprint(matches_bp)
api_bp.register_blueprint(players_bp)
api_bp.register_blueprint(avatars_bp)
api_bp.register_blueprint(cards_bp)
api_bp.register_blueprint(games_bp)
api_bp.register_blueprint(misc_bp)
api_bp.register_blueprint(streamers_bp)
api_bp.register_blueprint(external_matches_bp)
api_bp.register_blueprint(partner_accounts_bp)
api_bp.register_blueprint(partner_ratings_bp)
api_bp.register_blueprint(partner_blocks_bp)
api_bp.register_blueprint(partner_skill_match_bp)
api_bp.register_blueprint(partner_kudos_bp)
api_bp.register_blueprint(partner_discord_activity_bp)
api_bp.register_blueprint(partner_match_corrections_bp)
api_bp.register_blueprint(partner_replay_posts_bp)
api_bp.register_blueprint(admin_bp)
api_bp.register_blueprint(mod_tools_bp)
api_bp.register_blueprint(pilots_bp)
api_bp.register_blueprint(match_reporting_bp, url_prefix="/match-report")
api_bp.register_blueprint(curios_bp, url_prefix="/curios")
api_bp.register_blueprint(limited_bp, url_prefix="/limited")
api_bp.register_blueprint(fun_stats_bp)
api_bp.register_blueprint(events_bp)
api_bp.register_blueprint(analytics_bp)
api_bp.register_blueprint(views_bp)
api_bp.register_blueprint(year_review_bp)
api_bp.register_blueprint(stream_overlay_bp)
api_bp.register_blueprint(deck_rec_bp, url_prefix="/deck-rec")
api_bp.register_blueprint(deck_archetypes_bp)
api_bp.register_blueprint(meta_reports_bp)
api_bp.register_blueprint(creator_bp, url_prefix="/creator")
api_bp.register_blueprint(explorer_bp, url_prefix="/explorer")
api_bp.register_blueprint(
    explorer_applications_bp, url_prefix="/explorer/applications"
)
api_bp.register_blueprint(rumble_bp)
api_bp.register_blueprint(deck_builder_bp, url_prefix="/deck-builder")
api_bp.register_blueprint(store_bp)
api_bp.register_blueprint(coaching_bp)
api_bp.register_blueprint(sellers_bp)
api_bp.register_blueprint(coach_applications_bp)
api_bp.register_blueprint(guilds_bp)
api_bp.register_blueprint(card_points_bp, url_prefix="/card-points")
api_bp.register_blueprint(reaction_roles_bp, url_prefix="/reaction-roles")
api_bp.register_blueprint(matchmaking_bp, url_prefix="/matchmaking")
api_bp.register_blueprint(website_queue_bp, url_prefix="/queue")
api_bp.register_blueprint(meta_deck_bp)
api_bp.register_blueprint(feedback_bp, url_prefix="/feedback")
api_bp.register_blueprint(monitoring_bp)
api_bp.register_blueprint(brackets_bp)
api_bp.register_blueprint(ranked_analytics_bp, url_prefix="/ranked-analytics")
api_bp.register_blueprint(season_badges_bp)
api_bp.register_blueprint(staples_bp)
api_bp.register_blueprint(public_matches_bp)
api_bp.register_blueprint(mcp_account_bp)
api_bp.register_blueprint(paper_finishes_bp)
api_bp.register_blueprint(four_cores_bp, url_prefix="/four-cores")
api_bp.register_blueprint(articles_bp, url_prefix="/articles")
api_bp.register_blueprint(nav_bp)
api_bp.register_blueprint(site_features_bp)
api_bp.register_blueprint(event_finder_bp)
api_bp.register_blueprint(precon_bp)
api_bp.register_blueprint(site_search_bp)
api_bp.register_blueprint(standings_hub_bp)
