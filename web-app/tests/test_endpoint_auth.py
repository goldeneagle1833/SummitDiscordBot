"""Test that all API endpoints have explicit auth decisions.

When adding a new endpoint, you must either:
1. Add an auth decorator (@require_auth, @require_api_key, @require_admin)
2. Add the endpoint to KNOWN_PUBLIC_ENDPOINTS below (conscious opt-in)

This prevents accidentally exposing endpoints without authentication.

NOTE: "public" here means "no *per-user* auth".  Nothing under /api/ is
reachable from outside the site: utils/site_gate.py rejects every /api/*
request that carries neither a valid API key nor the same-site token issued
to the React front end (see tests/test_site_gate.py).  The only exceptions
are listed in utils.site_gate.EXEMPT_ENDPOINTS.
"""

import pytest

# Endpoints intentionally public (read-only data, auth flows, status, etc.)
# To make a new endpoint public, add it here with a comment explaining why.
KNOWN_PUBLIC_ENDPOINTS = {
    # -- Site gate --
    "api.site_token",  # issues the front-end token; same-site checked inside

    # -- Player articles: only approved articles (and their PDFs) are public;
    #    drafts are checked against the author/reviewer inside --
    "api.articles.list_articles",
    "api.articles.article_facets",
    "api.articles.get_article",
    "api.articles.get_article_pdf",
    "api.articles.get_discussion",  # comments on published articles only
    "api.articles.guide_template",  # deck guide form sections + Avatar names
    "api.articles.avatar_guides",  # published deck guides for an Avatar

    # -- Status / health --
    "api.misc.status",
    "api.misc.recent_event",
    "api.misc.visitor_region",  # country code from Cloudflare header only
    "api.misc.database_status",
    "api.monitoring.health",  # uptime checks; returns pass/fail only, no details

    # -- Auth flows (must be public) --
    "api.misc.me",
    "api.misc.logout",
    "auth.login",
    "auth.discord_login",
    "auth.discord_callback",
    "auth.logout",
    "auth.google_login",
    "auth.email_login_start",  # email-code login (#274): public, rate limited
    "auth.email_login_verify",
    "auth.google_callback",
    "auth.four_cores_start",  # link Four Cores: checks the session login inside (redirects to /login)
    "auth.four_cores_callback",  # Four Cores redirect back: state + session login checked inside
    "api.four_cores.profile_decks",  # profile Decks tab: visitors get only decks the owner chose to show
    "api.four_cores.profile_deck_info",  # one shown profile deck for its deck page (same privacy as the Decks tab)
    "api.four_cores.profile_deck_recommendations",  # community builds like a shown profile deck

    # -- Staples card API (open to everybody; aggregate card stats, throttled) --
    "api.staples.get_staples",

    # -- Public match history API (open; avatar + elements only, throttled) --
    "api.public_matches.get_player_matches",
    "api.public_matches.search_public_players",

    # -- Leaderboards (public read-only) --
    "api.leaderboard.get_leaderboard",
    "api.leaderboard.get_event_leaderboard",
    "api.leaderboard.get_dragonlord_leaderboard",
    "api.leaderboard.get_avatar_leaderboards",
    "api.leaderboard.get_combined_leaderboard",
    "api.leaderboard.get_elo_distribution",
    "api.leaderboard.get_leaderboard_sources",
    "api.leaderboard.get_source_leaderboard",
    "api.leaderboard.get_events",
    "api.leaderboard.get_player_event_stats",
    "api.leaderboard.get_archived_event_leaderboard",
    "api.leaderboard.get_season_leaderboard",
    "api.leaderboard.get_limited_leaderboard",
    "api.precon.get_precon_standings",
    "api.precon.get_precon_player",  # a player's precon ladder results (public, like the ladder)  # precon ladder standings (public, like the other ladders)
    "api.leaderboard.get_archived_limited_events",
    "api.leaderboard.get_archived_limited_leaderboard",

    # -- Popular Cards (public; running season admin-only inside) --
    "api.creator.get_creator_filters",
    "api.creator.get_creator_popular_cards",
    "api.creator.get_card_history",

    # -- Pilots (public on/off of front-end feature flags, no secrets) --
    "api.pilots.public_pilots",

    # -- Card points (public, pilot-gated) --
    "api.card_points.get_card_points_public",
    "api.card_points.get_card_points_history",
    "api.card_points.check_deck",

    # -- Match history (public read-only) --
    "api.matches.available_dates",
    "api.matches.match_history",
    "api.matches.match_history_recap",

    # -- Player profiles (public read-only) --
    "api.players.player_api",
    "api.players.search_players",
    "api.site_search.site_search",  # site-wide search (public data only)
    "api.site_search.deck_finder",  # plays-like deck finder (public event decks + staff picks)
    "api.site_search.player_finder",  # find a player from public profile data
    "api.site_search.card_finder",  # find single cards by style (public card data)
    "api.site_search.search_log",  # Everything tab saved-search entry (words only)
    "api.players.deck_snapshot",
    "api.players.get_deck_stats",
    "api.players.set_display_name",
    "api.players.get_profile_visibility",
    "api.players.set_profile_visibility",
    "api.players.set_hidden_avatars",  # owner/admin, checked in the handler
    "api.players.set_hidden_badges",  # owner/admin, checked in the handler
    "api.players.set_shown_badges",  # owner/admin, checked in the handler
    "api.players.get_profile_badge_prefs",  # which public badges players chose to show
    "api.players.get_profile_looks",  # public profile pictures + theme elements for leaderboards
    "api.players.get_featured_deck",  # a deck the player chose to make public
    "api.players.set_featured_deck",  # owner/admin, checked in the handler
    "api.players.clear_featured_deck",  # owner/admin, checked in the handler
    "api.players.get_showcase",  # bio / favorite card / rival the player chose to show
    "api.players.set_showcase",  # owner/admin, checked in the handler
    "api.players.record_profile_view",  # counts a visit; returns nothing
    "api.players.get_profile_views",  # view count shown on every profile
    "api.players.get_no_contests",  # public like Match History; reporter shown to owner/mods only
    "api.players.get_rival_options",  # owner/admin, checked in the handler
    "api.misc.deck_link_previews",  # deck-site links only
    "api.players.reset_own_profile",
    "api.players.undo_profile_reset",
    "api.players.delete_own_account",
    "api.players.get_nav_prefs",
    "api.nav.get_new_content",
    "api.nav.mark_seen",
    "api.site_features.features_bar",
    "api.site_features.list_features",
    "api.site_features.mark_features_seen",
    # Find a player at an event: a person's page by private link, and the
    # opt-in list of people at an event (spots hidden outside event hours)
    "api.event_finder.list_maps",
    "api.event_finder.map_people",
    "api.event_finder.person",
    "api.players.set_nav_prefs",
    "api.players.player_avatar_stats",
    "api.players.player_card_stats",  # owner/admin, or public when the player opts in
    "api.players.get_blocked_users",
    "api.players.block_user",
    "api.players.unblock_user",
    "api.players.get_queue_settings",  # owner/admin, checked in the handler
    "api.players.set_queue_settings",
    "api.players.skill_match_wait_estimate",  # owner/admin, checked in the handler

    # -- Card / avatar stats (public read-only) --
    "api.cards.get_cards",
    "api.cards.get_live_popular_cards",
    "api.cards.get_element_filters",
    "api.cards.get_elements",
    "api.cards.get_avatar_meta",
    "api.cards.get_element_timeline",
    "api.cards.get_card_stats",
    "api.cards.get_card_popularity",
    "api.cards.get_all_cards_popularity",
    "api.cards.get_deck_composition",
    "api.cards.get_played_winrate_filters",
    "api.cards.get_played_winrate_season_stats",
    "api.cards.get_played_winrates",
    "api.avatars.get_avatar_image_files",
    "api.avatars.get_avatar_filters",
    "api.avatars.get_all_avatars",
    "api.avatars.get_avatar_top_players",
    "api.avatars.get_season_avatar_badges",  # top player per avatar only, no win rates
    "api.avatars.get_avatar",
    "api.avatars.get_avatar_popularity",
    "api.avatars.get_all_avatars_popularity",
    "api.avatars.get_avatar_deck_composition",
    "api.avatars.get_avatar_elo_matrix",
    "api.avatars.get_avatars_elo_breakdown",
    "api.avatars.get_avatars_parity",
    "api.avatars.get_elo_breakdown_matches",
    "api.avatars.get_play_draw_stats",
    "api.avatars.get_season_stats",
    "api.avatars.get_avatar_matchups",
    "api.avatars.get_avatar_guide_cards",  # aggregate card play rates, no lists
    "api.avatars.list_all_avatars",
    "api.avatars.get_elo_bracket_matrix",

    # -- Brackets (public read-only; reporting/confirming require auth) --
    "api.brackets.list_brackets",
    "api.standings_hub.get_standings_hub",  # own place shown only to that player
    "api.brackets.get_bracket",
    "api.brackets.get_bracket_marks",
    "api.brackets.get_player_postseason",
    "api.brackets.get_bracket_decks",  # visibility is applied per deck inside
    "api.brackets.get_bracket_deck",
    "api.brackets.get_underdog_leaderboard",  # home Underdog board; names/records already public
    "api.season_badges.get_avatar_honours",
    "api.paper_finishes.get_paper_finishes",  # Top 8 results matched to profiles; public lists
    "api.paper_finishes.get_event_profiles",  # same, for one event's Top 8 page
    "api.paper_finishes.get_event_avatar_badges",  # awarded event avatar badges; public profile tags
    "api.paper_finishes.get_rainbow_foils",  # Top 8 page Rainbow Foil Winners tab; public paper prize list
    "api.paper_finishes.get_event_link_status",  # event page: public player names + viewer's own link
    "api.paper_finishes.get_player_paper_events",  # public event results on a profile

    # -- Events / tournaments (public read-only) --
    "api.events.list_top8_events",
    "api.events.top8_deck_index",
    "api.events.top8_card_search",
    "api.events.get_event_detail",
    "api.events.get_event_match_history",
    "api.events.compare_events",

    # -- Curios (auth checked internally per-method) --
    "api.curios.list_entries",
    "api.curios.list_sets",
    "api.curios.create_entry",
    "api.curios.update_entry",
    "api.curios.delete_entry",
    "api.curios.create_set",

    # -- Deck recommendations (public read-only) --
    "api.deck_rec.get_decks",
    "api.deck_rec.get_deck_info",
    "api.views.record_view",  # counts a visit; returns the view count
    "api.deck_rec.record_deck_view",  # counts a visit; returns the view count
    "api.deck_rec.get_recommendations",
    "api.deck_rec.staff_pick",
    # Public: opens a Play Sorcery Online table with a public deck preloaded.
    # Throttled per client in services/sorcery_online_table.py.
    "api.deck_rec.create_pso_table",

    # -- Deck archetypes (public read-only) --
    "api.deck_archetypes.list_archetypes",
    "api.deck_archetypes.get_archetype",
    "api.deck_archetypes.ranked_archetype_trends",  # Public aggregated ranked statistics

    # -- Meta Report (public read-only, plus email sign-up) --
    # Sign-up is throttled per client and only emails a confirmation link;
    # confirm and unsubscribe need the subscriber's secret token.
    "api.meta_reports.list_reports",
    "api.meta_reports.get_report",
    "api.meta_reports.get_map_history",  # saved report totals only
    "api.meta_reports.get_limited",  # Limited totals only, released data only
    "api.meta_reports.get_data_release",  # release dates only
    "api.meta_reports.subscribe",
    "api.meta_reports.confirm_email",
    "api.meta_reports.unsubscribe_email",

    # -- Ranked analytics (public read-only proxy to Play Sorcery Online) --
    # The shared partner key stays server-side; only the four read routes are
    # forwarded and each client is throttled in services/ranked_analytics.py.
    "api.ranked_analytics.cards",
    "api.ranked_analytics.query_options",
    "api.ranked_analytics.card_replays",
    "api.ranked_analytics.cohort",
    "api.ranked_analytics.catalog",
    "api.ranked_analytics.seasons",

    # -- Fun stats (public read-only) --
    "api.fun_stats.get_fun_stats_filters",
    "api.fun_stats.get_fun_stats",
    "api.fun_stats.get_fun_stats_card_picks",

    # -- Community / misc (public read-only) --
    "api.misc.community",
    "api.misc.youtube_videos",
    "api.misc.spotlight",
    "api.misc.event_spotlight",
    "api.misc.kudos_spotlight",

    # -- Streamers (public read-only) --
    "api.streamers.list_streamers",
    "api.streamers.streamer_banner",

    # -- Analytics (public tracking endpoints) --
    "api.analytics.page_view",
    # Time on page + clicks from the React app (bots/admin pages dropped in services/page_activity.py)
    "api.analytics.page_visit",
    "api.analytics.banner_click",
    "api.analytics.heartbeat",
    "api.analytics.active_banners",

    # -- Match reporting (auth checked internally) --
    "api.match_reporting.submit_match_report",
    "api.match_reporting.confirm_match_report",
    "api.match_reporting.deny_match_report",
    "api.match_reporting.get_pending_confirmations",
    "api.match_reporting.search_opponents",
    "api.match_reporting.edit_match_comment",
    "api.match_reporting.edit_match_time",
    "api.match_reporting.auto_confirm_match",

    # -- Limited (API key checked internally / public read-only) --
    "api.limited.post_report_match",
    "api.limited.post_user_run",
    "api.limited.post_end_run",
    "api.limited.get_user_status",
    "api.limited.get_run_matchups_endpoint",
    "api.limited.get_match_history",

    # -- Static file serving --
    "static",
    "avatar_images",
    "card_images",
    "resized_image",  # web-sized copies of the same public images

    # -- Explorer Standings (public read-only) --
    "api.explorer.get_seasons",
    "api.explorer.get_season_events",
    "api.explorer.get_leaderboard",
    "api.explorer.get_settings",
    "api.explorer.events_map",
    "api.explorer_applications.upcoming_events",
    "api.explorer_applications.locate_place",
    "api.explorer.get_season_stats",
    "api.explorer_applications.applications_open",
    "api.explorer.get_site_content",

    # -- Rumble (public read-only) --
    "api.rumble.get_rumble",

    # -- Deck Builder (public tool) --
    "api.deck_builder.all_cards",
    "api.deck_builder.player_public_decks",  # only decks the owner set to Public
    "api.deck_builder.public_deck",  # Public decks, or the owner's own
    "api.deck_builder.fetch_deck",
    "api.deck_builder.deck_from_search",
    "api.deck_builder.track_usage",  # counts a builder action (allow-listed names, no deck data)

    # -- Store (public catalog + Stripe webhook verified by signature) --
    "api.store.list_products",
    "api.coaching.coaching_listing",  # booking modal: options + approved coaches
    "api.coaching.coach_card",  # profile "Coaching available" marker (public coach info)
    "api.coaching.partner_setup",  # PSO setup link; checks its own secret key

    # -- Guilds: public guild list/page, invite preview and profile chips;
    #    only approved pictures/videos are in them. Editing needs login. --
    "api.guilds.list_guilds",
    "api.guilds.guild_detail",
    "api.guilds.invite_preview",
    "api.guilds.player_guilds",
    "api.guilds.guild_tags",  # guild tag beside each player's name (leaderboards)  # running and finished guild wars (scores only)
    "api.store.get_private_product",
    "api.store.list_storefronts",
    "api.store.stripe_webhook",
    "api.store.storefront_stripe_webhook",

    # -- OG previews (bot crawlers only, public read-only) --
    "og_preview.og_events_list",
    "og_preview.og_event_detail",
    "og_preview.og_deck_rec_list",
    "og_preview.og_deck_detail",
    "og_preview.og_player",
    "og_preview.og_elo",
    "og_preview.og_avatars_list",
    "og_preview.og_avatar_detail",
    "og_preview.og_card_detail",
    "og_preview.og_meta_report",
    "og_preview.og_articles_list",
    "og_preview.og_article_detail",
    "og_preview.articles_subpage",
    "og_preview.article_share_image",  # public share banner for published articles
    "og_preview.spa_subpage",
    "og_preview.og_saved_deck",  # Public deck builder decks only
    "og_preview.og_deck_builder_build",
    "og_preview.og_deck_builder",
    "og_preview.deck_builder_subpage",
    "og_preview.deck_share_image",  # share banner, Public decks only
    "og_preview.page_share_image",  # share banners drawn from each page's own public data
    "og_preview.og_any_page",
    "og_preview.og_store",
    "og_preview.deck_rec_share_image",  # Deck Rec / Top 8 deck banner (public event decks)  # store page / shared item links (public listings only)
    "og_preview.og_store_private",  # private listing link previews that item
    "og_preview.og_guild",  # guild page link preview (name, emblem, banner, season record)
    "og_preview.og_guild_invite",  # guild invite link preview ("Join <guild>")
    "og_preview.og_store_subpage",  # link-preview bots on every other page (nginx sends only bots)

    # -- Sign-in for AI apps (OAuth 2.1; each endpoint checks its own client/code/token) --
    "mcp_wellknown.authorization_server_metadata",
    "mcp_oauth.register",
    "mcp_oauth.authorize",
    "mcp_oauth.token",
    "mcp_oauth.revoke",

    # -- Feedback (public submission) --
    "api.feedback.submit_feedback",
    # Post-season survey: link is shared in the announcement, no login needed
    "api.feedback.get_season_feedback_form",
    "api.feedback.submit_season_feedback",
}


def _has_auth_marker(view_func):
    """Check if a view function was decorated with an auth decorator."""
    return getattr(view_func, "_auth_required", False)


class TestEndpointAuthCoverage:
    def test_all_endpoints_have_auth_or_are_allowlisted(self, app):
        """Every endpoint must have an auth decorator or be in KNOWN_PUBLIC_ENDPOINTS."""
        unprotected = []

        for rule in app.url_map.iter_rules():
            endpoint = rule.endpoint
            view_func = app.view_functions.get(endpoint)
            if view_func is None:
                continue

            if _has_auth_marker(view_func):
                continue

            if endpoint in KNOWN_PUBLIC_ENDPOINTS:
                continue

            unprotected.append(f"{endpoint} ({rule.rule})")

        assert unprotected == [], (
            "Found endpoints without auth decorators that are NOT in "
            "KNOWN_PUBLIC_ENDPOINTS.\n"
            "Either add an auth decorator (@require_auth, @require_api_key, "
            "@require_admin) or explicitly add the endpoint to "
            "KNOWN_PUBLIC_ENDPOINTS in test_endpoint_auth.py:\n"
            + "\n".join(f"  - {ep}" for ep in sorted(unprotected))
        )

    def test_allowlist_has_no_stale_entries(self, app):
        """KNOWN_PUBLIC_ENDPOINTS should not contain endpoints that no longer exist."""
        registered = {rule.endpoint for rule in app.url_map.iter_rules()}
        stale = KNOWN_PUBLIC_ENDPOINTS - registered

        assert stale == set(), (
            "KNOWN_PUBLIC_ENDPOINTS contains endpoints that no longer exist "
            "in the app. Remove them:\n"
            + "\n".join(f"  - {ep}" for ep in sorted(stale))
        )

    def test_allowlist_has_no_protected_entries(self, app):
        """Endpoints with auth decorators should not be in the allowlist."""
        redundant = []
        for endpoint in sorted(KNOWN_PUBLIC_ENDPOINTS):
            view_func = app.view_functions.get(endpoint)
            if view_func and _has_auth_marker(view_func):
                redundant.append(endpoint)

        assert redundant == [], (
            "These endpoints have auth decorators but are also in "
            "KNOWN_PUBLIC_ENDPOINTS. Remove them from the allowlist:\n"
            + "\n".join(f"  - {ep}" for ep in redundant)
        )
