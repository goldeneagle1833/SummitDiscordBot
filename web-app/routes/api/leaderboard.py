"""Leaderboard API routes."""

import logging
import sqlite3
from collections import Counter
from flask import Blueprint, jsonify, request

from services import provisional
from services.leaderboard import LeaderboardService
from services.ticket_leaderboard import TicketLeaderboardService
from utils.api_auth import require_integration_api_key
from webapp_config import SEASON_FILTERS, MATCH_RECORDS_DB_PATH
from services.summit_player_numbers import bot_player_id
from services.shared_stats_cache import SharedStatsCache
from utils.response_cache import shared_json_response

logger = logging.getLogger(__name__)

leaderboard_bp = Blueprint("leaderboard", __name__)

# The season ladders rebuild the whole season from match_records.db (1-3 s),
# and the home page plus Play Sorcery Online's server ask for them constantly.
# One saved copy per query, shared by every worker; a new game shows within
# about a minute.
_season_cache = SharedStatsCache("season-leaderboards", version=1, ttl=60, max_keys=64)


@leaderboard_bp.route("/leaderboard")
def get_leaderboard():
    """Get lifetime ELO leaderboard with win/loss records."""
    try:
        service = LeaderboardService()
        leaderboard_data = service.get_leaderboard()
        return jsonify(leaderboard_data)
    except Exception as e:
        logger.error(f"Error fetching leaderboard: {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500


def _flag_ticket_holders(event_data: dict) -> None:
    """Mark each row with `is_ticket_holder` for the home page's Filtered view.

    Ticket holders are the players with this season's ticket role (or Patreon),
    the same roster the Discord leaderboard and the top cut seed from.
    `ticket_roster` is False when no roster could be read, so the page shows
    everyone instead of an empty list.
    """
    from repositories.brackets import BracketRepository
    from services.ticket_holders import ensure_roster_fresh, ticket_holder_ids

    try:
        repo = BracketRepository()
        ensure_roster_fresh(repo)
        holders = ticket_holder_ids(repo)
    except Exception as e:
        logger.warning(f"Ticket roster unavailable for event leaderboard: {e!r}")
        holders = set()
    event_data["ticket_roster"] = bool(holders)
    for row in event_data.get("leaderboard") or []:
        row["is_ticket_holder"] = str(row.get("id")) in holders


@leaderboard_bp.route("/leaderboard/event")
@shared_json_response(_season_cache)
def get_event_leaderboard():
    """Get current event ELO leaderboard."""
    try:
        service = LeaderboardService()
        event_data = service.get_event_leaderboard()
        _flag_ticket_holders(event_data)
        return jsonify(event_data)
    except Exception as e:
        logger.error(f"Error fetching event leaderboard: {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500


@leaderboard_bp.route("/leaderboard/avatars")
@shared_json_response(_season_cache, {
    "avatar": r"[\w' .,-]{1,60}",
    "limit": r"\d{1,4}",
    "rank_by": r"elo|avatar_score",
    "min_games": r"\d{1,4}",
    "scope": r"season|lifetime",
})
def get_avatar_leaderboards():
    """The current season's ladder split per avatar (Avatar-mode seasons).

    Public, like /leaderboard/event. Query params:
        avatar: only this avatar (case-insensitive)
        limit: cap each avatar's list
        rank_by: "elo" (default: the season rating ladder, same order and
            rank as the website/Discord leaderboard and what PSO shows as each
            avatar's top player) or "avatar_score" (win-rate based score)
        min_games: entries with fewer games rank after the rest (default 0
            for elo, so the order matches the leaderboard exactly; 10 for
            avatar_score). On Glicko-2 seasons provisional entries (under 8
            games) always go last with no rank, like the leaderboard.
        scope: "season" (default) or "lifetime": the lifetime avatar ELO
            ladders (Glicko-2, first Glicko-2 season on), same shape
    """
    limit = request.args.get("limit", type=int)
    if limit is not None and limit < 1:
        return jsonify({"success": False, "error": "limit must be a positive integer"}), 400
    rank_by = (request.args.get("rank_by") or "elo").strip().lower()
    if rank_by not in ("avatar_score", "elo"):
        return jsonify({"success": False, "error": "rank_by must be avatar_score or elo"}), 400
    min_games = request.args.get("min_games", 10 if rank_by == "avatar_score" else 0, type=int)
    if min_games < 0:
        return jsonify({"success": False, "error": "min_games must be 0 or more"}), 400
    scope = (request.args.get("scope") or "season").strip().lower()
    if scope not in ("season", "lifetime"):
        return jsonify({"success": False, "error": "scope must be season or lifetime"}), 400
    try:
        data = LeaderboardService().get_avatar_leaderboards(
            avatar=request.args.get("avatar"), limit=limit, rank_by=rank_by, min_games=min_games,
            scope=scope,
        )
        return jsonify({"success": True, **data})
    except Exception as e:
        logger.error(f"Error fetching avatar leaderboards: {e}", exc_info=True)
        return jsonify({"success": False, "error": "Could not build leaderboard"}), 500


@leaderboard_bp.route("/leaderboard/combined")
@shared_json_response(_season_cache)
def get_combined_leaderboard():
    """Get both lifetime and event leaderboards."""
    try:
        service = LeaderboardService()
        combined_data = service.get_combined_leaderboard()
        return jsonify(combined_data)
    except Exception as e:
        logger.error(f"Error fetching combined leaderboard: {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500


@leaderboard_bp.route("/leaderboard/ticket-holders")
@require_integration_api_key
def get_ticket_holder_leaderboard():
    """The Discord leaderboard channel as JSON: ticket holders ranked.

    Partner endpoint (Play Sorcery Online). Query params:
        limit: cap the ticket-holder list (default: everyone ranked)
    """
    limit = request.args.get("limit", type=int)
    if limit is not None and limit < 1:
        return jsonify({"success": False, "error": "limit must be a positive integer"}), 400
    try:
        data = TicketLeaderboardService().get_leaderboard(limit=limit)
        return jsonify({"success": True, **data})
    except Exception as e:
        logger.error(f"Error fetching ticket-holder leaderboard: {e}", exc_info=True)
        return jsonify({"success": False, "error": "Could not build leaderboard"}), 500


@leaderboard_bp.route("/leaderboard/dragonlord")
def get_dragonlord_leaderboard():
    """Dragonlord ladder: one rating per player per champion dragon (all time).

    ``queue_open`` says whether the Dragonlord Only queue pilot is on, so the
    home page can hide the tab until the queue opens or games exist.
    """
    from services import dragonlord_ladder
    from services.pilots import is_pilot_active

    queue_open = is_pilot_active("DragonlordQueue")
    try:
        data = dict(dragonlord_ladder.leaderboard())
    except Exception as e:
        # Still answer with queue_open, so the home page shows the tab (and
        # its empty state) instead of hiding it because of a 500
        logger.error(f"Error building Dragonlord leaderboard: {e!r}", exc_info=True)
        data = {
            "standings": [],
            "champions": [],
            "stats": {"games": 0, "players": 0, "entries": 0, "champions": 0},
            "min_ranked_games": dragonlord_ladder.MIN_RANKED_GAMES,
            "unavailable": True,
        }
    data["queue_open"] = queue_open
    return jsonify(data)


@leaderboard_bp.route("/leaderboard/limited")
def get_limited_leaderboard():
    """Get limited format ELO leaderboard with stats and trophy runs.

    Query params:
        view: "lifetime" (default) or "season"
    """
    from utils.auth import is_admin
    from services.pilots import is_pilot_active_for_viewer

    if not is_admin() and not is_pilot_active_for_viewer("limited_leaderboard"):
        return jsonify({"error": "Limited leaderboard is not currently available."}), 403
    return _limited_leaderboard_data()


# The home page asks for this on every visit and building it reads every
# Limited run (1-2 s on the server), so one saved copy per view is shared by
# every worker. The pilot gate above stays outside the saved copy.
@shared_json_response(_season_cache, {"view": r"lifetime|season"})
def _limited_leaderboard_data():
    try:
        from repositories.limited_repo import get_trophy_runs, get_limited_leaderboard_stats

        view = request.args.get("view", "lifetime")
        if view not in ("lifetime", "season"):
            view = "lifetime"

        service = LeaderboardService()
        leaderboard_data = service.get_limited_leaderboard(view=view)
        trophy_runs = get_trophy_runs(limit=20)
        stats = get_limited_leaderboard_stats()
        return jsonify({
            "leaderboard": leaderboard_data,
            "trophy_runs": trophy_runs,
            "stats": stats,
            "view": view,
        })
    except Exception as e:
        logger.error(f"Error fetching limited leaderboard: {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500


@leaderboard_bp.route("/leaderboard/limited/archived")
def get_archived_limited_events():
    """Get list of archived limited events."""
    try:
        from repositories.limited_repo import get_archived_limited_events as _get_events
        events = _get_events()
        return jsonify({"events": events})
    except Exception as e:
        logger.error(f"Error fetching archived limited events: {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500


@leaderboard_bp.route("/leaderboard/limited/archived/<int:event_id>")
def get_archived_limited_leaderboard(event_id):
    """Get archived limited leaderboard for a specific event."""
    try:
        from repositories.limited_repo import (
            get_archived_limited_standings,
            get_archived_limited_events as _get_events,
        )
        standings = get_archived_limited_standings(event_id)
        event_info = None
        for e in _get_events():
            if e["event_id"] == event_id:
                event_info = e
                break
        return jsonify({
            "event_info": event_info,
            "leaderboard": standings,
        })
    except Exception as e:
        logger.error(f"Error fetching archived limited leaderboard: {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500


@leaderboard_bp.route("/elo-distribution")
def get_elo_distribution():
    """Get ELO distribution across bands (public, based on lifetime ELO)."""
    try:
        service = LeaderboardService()
        distribution = service.get_elo_distribution()
        return jsonify(distribution)
    except Exception as e:
        logger.error(f"Error fetching ELO distribution: {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500


@leaderboard_bp.route("/leaderboard/sources")
def get_leaderboard_sources():
    """Get all available match sources (Discord, external platforms, etc.)."""
    try:
        from repositories.matches import MatchRepository

        repo = MatchRepository()
        sources = repo.get_distinct_sources()
        return jsonify(sources)
    except Exception as e:
        logger.error(f"Error fetching leaderboard sources: {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500


@leaderboard_bp.route("/leaderboard/source/<source>")
def get_source_leaderboard(source):
    """Get ELO leaderboard for a specific external source."""
    try:
        service = LeaderboardService()
        leaderboard_data = service.get_source_leaderboard(source)
        return jsonify(leaderboard_data)
    except Exception as e:
        logger.error(f"Error fetching source leaderboard: {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500


@leaderboard_bp.route("/events")
def get_events():
    """Get all events for ELO filtering."""
    try:
        from repositories.elo import EloRepository

        from repositories.matches import MatchRepository

        repo = EloRepository()
        events = repo.get_all_events()
        active_event = repo.get_active_event()

        # Ended events carry a summary of their archive for the event picker
        summaries = repo.get_archive_summaries()
        match_counts = MatchRepository().get_archive_match_counts()
        for event in events:
            summary = summaries.get(event["event_id"])
            event["players"] = summary["players"] if summary else None
            event["champion"] = summary["champion"] if summary else None
            event["champion_id"] = summary["champion_id"] if summary else None
            event["matches"] = match_counts.get(event["event_id"])

        # Append season date-range filters at the end
        for sf in SEASON_FILTERS:
            events.append({
                "event_id": sf["id"],
                "event_name": sf["name"],
                "start_date": sf["start_date"],
                "end_date": sf["end_date"],
                "is_active": False,
            })

        return jsonify(
            {
                "events": events,
                "active_event": active_event,
            }
        )
    except Exception as e:
        logger.error(f"Error fetching events: {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500


@leaderboard_bp.route("/player/<player_id>/event/<int:event_id>")
def get_player_event_stats(player_id, event_id):
    """Get a player's stats for a specific past event."""
    try:
        from repositories.elo import EloRepository

        # Normalize player_id (strip 'google_' prefix for Google OAuth users)
        player_id_str = str(player_id)
        if player_id_str.startswith("google_"):
            player_id = bot_player_id(player_id_str)  # bot-table id (Summit player number for a Google login that has played)

        repo = EloRepository()
        # Keep as string to avoid overflow with large Google IDs
        stats = repo.get_player_event_elo(player_id, event_id)
        if stats:
            ladder = provisional.archived_ladder(event_id, repo._db_path)
            if ladder is not None:
                # Glicko-2 season: rank among settled players; provisional shows no ELO
                row = next((r for r in ladder if str(r["user_id"]) == str(player_id)), None)
                if row:
                    stats.update(elo=row["event_elo"], rank=row["rank"],
                                 provisional=row["provisional"],
                                 provisional_games=row["provisional_games"])
            return jsonify(stats)
        return jsonify({"error": "No data found for this player in this event"}), 404
    except Exception as e:
        logger.error(f"Error fetching player event stats: {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500


@leaderboard_bp.route("/leaderboard/archived/<int:event_id>")
def get_archived_event_leaderboard(event_id):
    """Get full leaderboard for a specific archived event."""
    try:
        from repositories.elo import EloRepository
        from repositories.matches import MatchRepository

        repo = EloRepository()
        ladder = provisional.archived_ladder(event_id, repo._db_path)
        leaderboard = ladder if ladder is not None else repo.get_archived_event_leaderboard(event_id)

        # Season records come from the match archive (older events may have none)
        records = MatchRepository().get_event_archive_records(event_id)
        for row in leaderboard:
            record = records.get(str(row["user_id"]))
            if record:
                row["wins"] = record["wins"]
                row["losses"] = record["losses"]

        event_info = None
        for event in repo.get_all_events():
            if event["event_id"] == event_id:
                event_info = dict(event, value_label="Event Rating")
                break

        return jsonify({
            "event_info": event_info,
            "leaderboard": leaderboard,
            "total_matches": sum(r["wins"] for r in records.values()),
        })
    except Exception as e:
        logger.error(f"Error fetching archived event leaderboard: {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500


@leaderboard_bp.route("/leaderboard/archived/season/<season_id>")
def get_season_leaderboard(season_id):
    """Get leaderboard for a season date-range filter (computed from match records)."""
    season_key = f"season_{season_id}" if not season_id.startswith("season_") else season_id
    season = None
    for sf in SEASON_FILTERS:
        if sf["id"] == season_key:
            season = sf
            break
    if not season:
        return jsonify({"error": "Season not found"}), 404

    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur = conn.cursor()
        player_stats = Counter()
        player_losses = Counter()
        player_names = {}

        # Query match_records within date range
        for table in ("match_records", "match_records_archive", "season_match_records"):
            try:
                cur.execute(f"""
                    SELECT winner_id, winner_display_name, losser_id, losser_display_name
                    FROM {table}
                    WHERE (source = 'Discord' OR source IS NULL)
                      AND timestamp >= ? AND timestamp <= ?
                """, (season["start_date"], season["end_date"]))
                for row in cur.fetchall():
                    winner_id, winner_name, loser_id, loser_name = row
                    if winner_id:
                        player_stats[str(winner_id)] += 1
                        player_names[str(winner_id)] = winner_name or str(winner_id)
                    if loser_id:
                        player_stats[str(loser_id)] += 0
                        player_losses[str(loser_id)] += 1
                        player_names[str(loser_id)] = loser_name or str(loser_id)
            except sqlite3.OperationalError:
                pass

        # Build leaderboard sorted by wins. These seasons predate standings
        # archiving, so the win count stands in for the event rating.
        leaderboard = []
        for rank, (pid, wins) in enumerate(player_stats.most_common(), start=1):
            leaderboard.append({
                "user_id": pid,
                "display_name": player_names.get(pid, pid),
                "event_elo": wins,
                "rank": rank,
                "wins": wins,
                "losses": player_losses.get(pid, 0),
            })

        conn.close()

        event_info = {
            "event_id": season["id"],
            "event_name": season["name"],
            "start_date": season["start_date"],
            "end_date": season["end_date"],
            "is_active": False,
            "value_label": "Wins",
        }

        return jsonify({
            "event_info": event_info,
            "leaderboard": leaderboard,
            "total_matches": sum(player_stats.values()),
        })
    except Exception as e:
        logger.error(f"Error fetching season leaderboard: {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500
