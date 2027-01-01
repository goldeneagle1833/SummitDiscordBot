"""Admin API routes for player and match management."""

from utils.match_tables import live_matches
import logging
import re
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

from flask import Blueprint, jsonify, request, session

from services.activity_hours import activity_by_hour
from services.elo_gap import elo_gap_by_day
from services.match_volume import match_volume
from services.admin import AdminService
from repositories.audit import AuditRepository
from repositories.avatar_image_settings import AvatarImageSettingsRepository
from repositories.creator_access import CreatorAccessRepository
from repositories.elo import EloRepository
from repositories.external_matches import ExternalMatchRepository
from repositories.matches import MatchRepository
from repositories.user_profiles import UserProfileRepository
from utils.auth import require_admin
from webapp_config import ELO_DB_PATH, MATCH_RECORDS_DB_PATH, BOT_DIR
from services import deck_store

logger = logging.getLogger(__name__)


def _import_bot_database_utils():
    """Import database utilities from discord-bot at runtime to avoid import conflicts."""
    if str(BOT_DIR) not in sys.path:
        sys.path.insert(0, str(BOT_DIR))

    # Import at runtime to avoid conflicts
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "bot_database",
        BOT_DIR / "utils" / "database.py"
    )
    bot_db = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bot_db)
    return bot_db

admin_bp = Blueprint("admin", __name__)


def _get_admin_info():
    """Get the current admin's ID and name from the session."""
    admin_id = session.get("user_id", 0)
    admin_name = session.get("username", "API/localhost")
    return admin_id, admin_name


@admin_bp.route("/admin/deploys", methods=["GET"])
@require_admin
def deploys():
    """Site deploys and the canary rollout in progress (Admin > Deploys)."""
    from services.deploy_status import deploy_status
    return jsonify(deploy_status())


@admin_bp.route("/admin/deploys/force", methods=["POST"])
@require_admin
def force_deploy():
    """Force deploy: put a rolling-out canary live for everyone now, or deploy
    all at once without waiting for a merge (picks up .env changes)."""
    from services.deploy_status import request_force
    data = request.get_json(silent=True) or {}
    admin_id, admin_name = _get_admin_info()
    body, status = request_force(admin_name, bool(data.get("bot", False)))
    if status == 202:
        try:
            AuditRepository().log_action(
                admin_id, admin_name, "web_force_deploy",
                new_state={"mode": body["mode"], "bot": body["bot"]},
                details="Force deploy: " + ("canary put live for everyone" if body["mode"] == "skip_canary"
                                            else "deploy all at once" + (" + bot restart" if body["bot"] else "")),
            )
        except Exception:  # the request is written; a missing audit row must not undo it
            pass
    return jsonify(body), status


@admin_bp.route("/admin/audit-log", methods=["GET"])
@require_admin
def audit_log():
    """Get admin audit log entries (admin only)."""
    limit = request.args.get("limit", 50, type=int)
    offset = request.args.get("offset", 0, type=int)
    limit = min(max(1, limit), 200)
    audit = AuditRepository()
    entries = audit.get_logs(limit=limit, offset=offset)
    total = audit.get_log_count()
    return jsonify({"success": True, "entries": entries, "total": total}), 200


@admin_bp.route("/admin/remove-player/<path:user_id>", methods=["DELETE"])
@require_admin
def remove_player(user_id):
    """Remove a player from standings (admin only). Supports both numeric and google_ IDs."""
    service = AdminService()
    # Capture previous state before removal
    current_elo = service._elo_repo.get_user_elo(user_id)
    paper_elo = service._elo_repo.get_user_paper_elo(str(user_id))
    result = service.remove_player(user_id)
    if result.get("success"):
        admin_id, admin_name = _get_admin_info()
        audit = AuditRepository()
        audit.log_action(
            admin_id, admin_name, "web_remove_player",
            target_id=str(user_id),
            previous_state={"elo": current_elo, "paper_elo": paper_elo},
            new_state={"result": "player removed from standings"},
            details=f"Removed player {user_id} from standings (ELO was {current_elo}, paper was {paper_elo})",
        )
    status = 200 if result.get("success") else 404
    return jsonify(result), status


@admin_bp.route("/admin/remove-match/<path:match_id>", methods=["DELETE"])
@require_admin
def remove_match(match_id):
    """Remove a match record and reverse ELO changes (admin only).

    Handles both bot matches (numeric IDs) and web matches (web_N IDs).
    """
    service = AdminService()

    # Capture match details before removal
    is_web = str(match_id).startswith("web_")
    if is_web:
        match = service._match_repo.get_web_match_full_details(match_id)
    else:
        try:
            match = service._match_repo.get_match_full_details(int(match_id))
        except (ValueError, TypeError):
            match = None

    result = service.remove_match(match_id)
    if result.get("success") and match:
        admin_id, admin_name = _get_admin_info()
        audit = AuditRepository()
        match_type = "web" if is_web else "bot"
        audit.log_action(
            admin_id, admin_name, f"web_remove_{match_type}_match",
            target_id=str(match_id),
            previous_state={
                "winner_id": str(match.get("winner_id")),
                "winner_name": match.get("winner_name"),
                "loser_id": str(match.get("loser_id")),
                "loser_name": match.get("loser_name"),
            },
            new_state={"result": f"{match_type} match deleted, ELO reversed"},
            details=f"Removed {match_type} match {match_id}: {match.get('winner_name')} vs {match.get('loser_name')}",
        )
    status = 200 if result.get("success") else 404
    return jsonify(result), status


@admin_bp.route("/admin/reset-elo/<path:user_id>", methods=["POST"])
@require_admin
def reset_elo(user_id):
    """Reset a player's ELO to a specified value (admin only). Supports both numeric and google_ IDs."""
    data = request.get_json(silent=True)
    new_elo = 1500
    if data:
        if data.get("new_elo") is not None:
            try:
                new_elo = int(data["new_elo"])
            except (ValueError, TypeError):
                return jsonify({"success": False, "error": "new_elo must be a number"}), 400
            if new_elo < 0 or new_elo > 5000:
                return jsonify({"success": False, "error": "Rating must be between 0 and 5000"}), 400

    service = AdminService()
    current_bot_elo = service._elo_repo.get_user_elo(user_id)
    result = service.reset_player_elo(user_id, new_elo)
    if result.get("success"):
        admin_id, admin_name = _get_admin_info()
        audit = AuditRepository()
        audit.log_action(
            admin_id, admin_name, "web_reset_elo",
            target_id=str(user_id),
            previous_state={"elo": current_bot_elo},
            new_state={"elo": new_elo},
            details=f"Reset ELO for player {user_id}: {current_bot_elo} -> {new_elo}",
        )
    status = 200 if result.get("success") else 404
    return jsonify(result), status


@admin_bp.route("/admin/rating-stats/<path:user_id>", methods=["GET"])
@require_admin
def rating_stats(user_id):
    """Every rating entry a player has (season, avatars, lifetime) with rating, RD and volatility."""
    result = AdminService().rating_stats(user_id)
    return jsonify(result), (200 if result.get("success") else 404)


def _optional_number(data, key):
    value = data.get(key)
    if value is None or value == "":
        return None
    return float(value)


@admin_bp.route("/admin/rating-stats/<path:user_id>", methods=["POST"])
@require_admin
def set_rating_stats(user_id):
    """Set one rating entry's rating / RD (variability) / volatility (admin only).

    Body: {"ladder": "season"|"lifetime", "avatar": optional, "rating", "rd", "vol"}
    (leave a number out to keep it). Kept through rebuilds and audit logged.
    """
    from services import glicko2_season

    data = request.get_json(silent=True) or {}
    try:
        rating = _optional_number(data, "rating")
        rd = _optional_number(data, "rd")
        vol = _optional_number(data, "vol")
    except (ValueError, TypeError):
        return jsonify({"success": False, "error": "Rating, RD and volatility must be numbers"}), 400
    if rating is not None and not 0 <= rating <= 5000:
        return jsonify({"success": False, "error": "Rating must be between 0 and 5000"}), 400
    if rd is not None and not glicko2_season.RD_MIN <= rd <= glicko2_season.RD_MAX:
        return jsonify({"success": False, "error":
                        f"RD must be between {glicko2_season.RD_MIN:g} and {glicko2_season.RD_MAX:g}"}), 400
    if vol is not None and not glicko2_season.VOL_MIN <= vol <= glicko2_season.VOL_MAX:
        return jsonify({"success": False, "error":
                        f"Volatility must be between {glicko2_season.VOL_MIN:g} and {glicko2_season.VOL_MAX:g}"}), 400
    ladder = str(data.get("ladder") or "season")
    avatar = data.get("avatar") or None

    result = AdminService().set_rating_stats(user_id, ladder, avatar, rating, rd, vol)
    if result.get("success"):
        admin_id, admin_name = _get_admin_info()
        what = f"{ladder} {avatar or 'player'} rating"
        changed = ", ".join(
            f"{k} {result['before'].get(k)} -> {result['after'].get(k)}"
            for k in ("rating", "rd", "vol")
            if k in result["after"] and result["before"].get(k) != result["after"].get(k)
        ) or "no change"
        AuditRepository().log_action(
            admin_id, admin_name, "web_set_rating_stats",
            target_id=str(user_id),
            previous_state={"ladder": ladder, "avatar": avatar, **result["before"]},
            new_state={"ladder": ladder, "avatar": avatar, **result["after"]},
            details=f"Set {what} for player {user_id}: {changed}",
        )
        result["message"] = f"Saved {what}: {changed}"
    return jsonify(result), (200 if result.get("success") else 400)


@admin_bp.route("/admin/recalculate-ratings", methods=["POST"])
@require_admin
def recalculate_ratings():
    """Replay the Glicko-2 season and lifetime ladders from their matches and admin sets."""
    try:
        result = AdminService().recalculate_ratings()
    except Exception as e:
        logger.exception("Recalculate ratings failed")
        return jsonify({"success": False, "error": f"Recalculation failed: {e}"}), 500
    if result.get("success"):
        admin_id, admin_name = _get_admin_info()
        AuditRepository().log_action(
            admin_id, admin_name, "web_recalculate_ratings",
            new_state={k: v for k, v in result.items() if k not in ("success", "message")},
            details=result["message"],
        )
    return jsonify(result), (200 if result.get("success") else 400)


@admin_bp.route("/admin/season-ticket/<path:user_id>", methods=["GET"])
@require_admin
def season_ticket_status(user_id):
    """Whether the player has this season's ticket role (for the Give season ticket box)."""
    from services.admin_ticket import TicketGiveError, ticket_status
    try:
        return jsonify({"success": True, **ticket_status(user_id)})
    except TicketGiveError as e:
        return jsonify({"success": False, "error": str(e)}), 400


@admin_bp.route("/admin/season-ticket/<path:user_id>", methods=["POST"])
@require_admin
def give_season_ticket(user_id):
    """Give this season's ticket role without the late-ticket 1500 cap (admin only)."""
    from services.admin_ticket import TicketGiveError, give_ticket
    admin_id, admin_name = _get_admin_info()
    try:
        result = give_ticket(user_id, admin_name)
    except TicketGiveError as e:
        return jsonify({"success": False, "error": str(e)}), 400
    if not result.get("already"):
        AuditRepository().log_action(
            admin_id, admin_name, "web_give_ticket_kept_stats",
            target_id=str(user_id),
            new_state={"role": result.get("role_name")},
            details=f"Gave {result.get('role_name')} to player {user_id}; late-ticket reset skipped",
        )
    return jsonify(result)


@admin_bp.route("/admin/decay-pause/<path:user_id>", methods=["GET"])
@require_admin
def decay_pause_status(user_id):
    """The player's rating decay pause (if any) and everyone paused now."""
    from services import decay_pause
    return jsonify({"success": True, **decay_pause.status(user_id)})


@admin_bp.route("/admin/decay-pause/<path:user_id>", methods=["POST"])
@require_admin
def decay_pause_set(user_id):
    """Pause a player's Season avatar rating decay: {days} or {until: YYYY-MM-DD} or neither (until lifted)."""
    from services import decay_pause
    if not str(user_id).isdigit():
        return jsonify({"success": False, "error": "Only Discord players have a season rating to pause."}), 400
    data = request.get_json(silent=True) or {}
    admin_id, admin_name = _get_admin_info()
    try:
        pause = decay_pause.pause(user_id, admin_name, days=data.get("days"),
                                  until=data.get("until"), reason=data.get("reason"))
    except decay_pause.PauseError as e:
        return jsonify({"success": False, "error": str(e)}), 400
    AuditRepository().log_action(
        admin_id, admin_name, "web_decay_paused", target_id=str(user_id),
        new_state={"ends_at": pause.get("ends_at"), "reason": pause.get("reason")},
        details=f"Rating decay paused {'until ' + pause['ends_at'] if pause.get('ends_at') else 'until lifted'}",
    )
    return jsonify({"success": True, "pause": pause})


@admin_bp.route("/admin/decay-pause/<path:user_id>", methods=["DELETE"])
@require_admin
def decay_pause_lift(user_id):
    """Lift a player's rating decay pause now."""
    from services import decay_pause
    admin_id, admin_name = _get_admin_info()
    lifted = decay_pause.lift(user_id)
    if lifted:
        AuditRepository().log_action(admin_id, admin_name, "web_decay_resumed", target_id=str(user_id),
                                     details="Rating decay pause lifted")
    return jsonify({"success": True, "lifted": lifted})


@admin_bp.route("/admin/rename-player/<path:user_id>", methods=["POST"])
@require_admin
def rename_player(user_id):
    """Rename a player's display name (admin only). Supports both numeric and google_ IDs."""
    data = request.get_json(silent=True)
    if not data or not data.get("new_name"):
        return jsonify({"success": False, "error": "new_name is required"}), 400

    new_name = str(data["new_name"]).strip()
    if not new_name or len(new_name) > 100:
        return jsonify({"success": False, "error": "Invalid name (1-100 characters)"}), 400

    service = AdminService()
    result = service.rename_player(user_id, new_name)
    if result.get("success"):
        admin_id, admin_name = _get_admin_info()
        audit = AuditRepository()
        audit.log_action(
            admin_id, admin_name, "web_rename_player",
            target_id=str(user_id),
            new_state={"new_name": new_name},
            details=f"Renamed player {user_id} to '{new_name}'",
        )
    status = 200 if result.get("success") else 404
    return jsonify(result), status


@admin_bp.route("/admin/reset-all-elo", methods=["POST"])
@require_admin
def reset_all_elo():
    """DANGER: Completely reset ALL ELO ratings and match history (admin only)."""
    admin_id, admin_name = _get_admin_info()

    try:
        # Capture state before reset
        conn_elo = sqlite3.connect(str(ELO_DB_PATH))
        cur_elo = conn_elo.cursor()
        cur_elo.execute("SELECT COUNT(*) FROM overall_standings")
        player_count = cur_elo.fetchone()[0]
        conn_elo.close()

        conn_match = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur_match = conn_match.cursor()
        cur_match.execute(f"SELECT COUNT(*) FROM {live_matches()}")
        match_count = cur_match.fetchone()[0]
        conn_match.close()

        # Perform reset
        conn_elo = sqlite3.connect(str(ELO_DB_PATH))
        cur_elo = conn_elo.cursor()
        cur_elo.execute("DELETE FROM overall_standings")
        cur_elo.execute("DELETE FROM paper_standings")
        cur_elo.execute("DELETE FROM event_standings_archive")
        cur_elo.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='event_avatar_standings'"
        )
        if cur_elo.fetchone():
            cur_elo.execute("DELETE FROM event_avatar_standings")
        cur_elo.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='event_rating_adjustments'"
        )
        if cur_elo.fetchone():
            cur_elo.execute("DELETE FROM event_rating_adjustments")
        cur_elo.execute("DELETE FROM events")
        conn_elo.commit()
        conn_elo.close()

        conn_match = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur_match = conn_match.cursor()
        cur_match.execute(f"DELETE FROM {live_matches()}")
        cur_match.execute("DELETE FROM pairings")
        cur_match.execute("DELETE FROM match_records_archive")
        cur_match.execute("DELETE FROM match_reports_web")
        conn_match.commit()
        conn_match.close()

        # Log action
        audit = AuditRepository()
        audit.log_action(
            admin_id, admin_name, "web_reset_all_elo",
            previous_state={"players": player_count, "matches": match_count},
            new_state={"players": 0, "matches": 0},
            details=f"Full database reset: {player_count} players and {match_count} matches deleted",
        )

        return jsonify({
            "success": True,
            "message": f"All data reset. Deleted {player_count} players and {match_count} matches."
        }), 200

    except Exception as e:
        logger.error(f"Failed to reset database: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@admin_bp.route("/admin/game-activity", methods=["GET"])
@require_admin
def game_activity():
    """Get game statistics for the last X hours (admin only)."""
    hours = request.args.get("hours", 24, type=int)
    if hours < 1 or hours > 8760:  # Max 1 year
        return jsonify({"success": False, "error": "Hours must be between 1 and 8760"}), 400

    try:
        cutoff = datetime.now() - timedelta(hours=hours)
        cutoff_str = cutoff.strftime("%Y-%m-%d %H:%M:%S")

        conn_match = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur_match = conn_match.cursor()

        # Bot matches
        cur_match.execute(
            f"SELECT COUNT(*) FROM {live_matches()} WHERE timestamp >= ?",
            (cutoff_str,)
        )
        bot_matches = cur_match.fetchone()[0]

        # Web matches
        cur_match.execute(
            "SELECT COUNT(*) FROM match_reports_web WHERE timestamp >= ?",
            (cutoff_str,)
        )
        web_matches = cur_match.fetchone()[0]

        # Get unique players (note: column is "losser_id" due to typo in schema)
        cur_match.execute(
            f"""
            SELECT COUNT(DISTINCT player_id) FROM (
                SELECT winner_id AS player_id FROM {live_matches()} WHERE timestamp >= ?
                UNION
                SELECT losser_id AS player_id FROM {live_matches()} WHERE timestamp >= ?
            )
            """,
            (cutoff_str, cutoff_str)
        )
        active_players = cur_match.fetchone()[0]

        # External matches
        try:
            cur_match.execute(
                "SELECT COUNT(*) FROM external_matches WHERE timestamp >= ?",
                (cutoff_str,)
            )
            external_matches = cur_match.fetchone()[0]
        except sqlite3.OperationalError:
            external_matches = 0

        conn_match.close()

        total_matches = bot_matches + web_matches

        return jsonify({
            "success": True,
            "hours": hours,
            "total_matches": total_matches,
            "bot_matches": bot_matches,
            "web_matches": web_matches,
            "external_matches": external_matches,
            "active_players": active_players,
            "start_time": cutoff_str,
            "end_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }), 200

    except Exception as e:
        logger.error(f"Failed to get game activity: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@admin_bp.route("/admin/voice-stats", methods=["GET"])
@require_admin
def voice_stats():
    """Voice vs no-voice Ranked/Casual queue games this season."""
    try:
        return jsonify({"success": True, **MatchRepository().get_voice_match_stats()})
    except Exception as e:
        logger.error(f"Failed to get voice stats: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@admin_bp.route("/admin/dashboard-stats", methods=["GET"])
@require_admin
def dashboard_stats():
    """Get time-series stats for the admin dashboard (unique players, games over time)."""
    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur = conn.cursor()

        # Detect which optional tables exist
        cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        existing_tables = {row[0] for row in cur.fetchall()}
        has_archive = "match_records_archive" in existing_tables
        has_web = "match_reports_web" in existing_tables

        # Build UNION fragments for "all online matches" (current + archive)
        # and "all matches" (online + web). Archive uses same schema as match_records.
        online_tables = [live_matches()]
        if has_archive:
            online_tables.append("match_records_archive")

        def _online_union(select_tpl):
            """Build a UNION ALL across online match tables."""
            return " UNION ALL ".join(select_tpl.format(t=t) for t in online_tables)

        def _all_union(select_tpl, web_select_tpl=None):
            """Build a UNION across all match tables (for distinct counts)."""
            parts = [select_tpl.format(t=t) for t in online_tables]
            if has_web:
                parts.append((web_select_tpl or select_tpl).format(t="match_reports_web"))
            return " UNION ".join(parts)

        # --- Games per week (online = match_records + archive) ---
        cur.execute(f"""
            SELECT week, SUM(games) FROM (
                {_online_union(
                    "SELECT strftime('%Y-%W', timestamp) as week, COUNT(*) as games "
                    "FROM {t} WHERE timestamp IS NOT NULL GROUP BY week"
                )}
            ) GROUP BY week ORDER BY week
        """)
        bot_weekly = {row[0]: row[1] for row in cur.fetchall()}

        # --- Games per week (web) ---
        web_weekly = {}
        if has_web:
            cur.execute("""
                SELECT strftime('%Y-%W', timestamp) as week, COUNT(*) as games
                FROM match_reports_web WHERE timestamp IS NOT NULL
                GROUP BY week ORDER BY week
            """)
            web_weekly = {row[0]: row[1] for row in cur.fetchall()}

        # --- Combined unique players per week ---
        cur.execute(f"""
            SELECT week, COUNT(DISTINCT player_id) as players FROM (
                {_all_union(
                    "SELECT strftime('%Y-%W', timestamp) as week, winner_id as player_id "
                    "FROM {t} WHERE timestamp IS NOT NULL"
                )}
                UNION
                {_all_union(
                    "SELECT strftime('%Y-%W', timestamp) as week, losser_id as player_id "
                    "FROM {t} WHERE timestamp IS NOT NULL"
                )}
            ) GROUP BY week ORDER BY week
        """)
        combined_players_weekly = {row[0]: row[1] for row in cur.fetchall()}

        # --- Summary: total matches ---
        cur.execute(f"""
            SELECT SUM(c) FROM (
                {_online_union("SELECT COUNT(*) as c FROM {t}")}
            )
        """)
        total_bot_matches = cur.fetchone()[0] or 0

        total_web_matches = 0
        if has_web:
            cur.execute("SELECT COUNT(*) FROM match_reports_web")
            total_web_matches = cur.fetchone()[0]

        total_external_matches = 0
        try:
            cur.execute("SELECT COUNT(*) FROM external_matches")
            total_external_matches = cur.fetchone()[0] or 0
        except sqlite3.OperationalError:
            pass

        # --- Summary: total points matches ---
        total_points_matches = 0
        try:
            cur.execute(f"""
                SELECT SUM(c) FROM (
                    {_online_union("SELECT COUNT(*) as c FROM {t} WHERE match_type = 'points'")}
                )
            """)
            total_points_matches = cur.fetchone()[0] or 0
        except sqlite3.OperationalError:
            pass

        # --- Summary: total unique players ---
        cur.execute(f"""
            SELECT COUNT(DISTINCT player_id) FROM (
                {_all_union("SELECT winner_id as player_id FROM {t}")}
                UNION
                {_all_union("SELECT losser_id as player_id FROM {t}")}
            )
        """)
        total_players = cur.fetchone()[0]

        # --- Summary: avg games per week (last 12 weeks) ---
        cur.execute(f"""
            SELECT SUM(c) FROM (
                {_online_union(
                    "SELECT COUNT(*) as c FROM {t} WHERE timestamp >= date('now', '-84 days')"
                )}
            )
        """)
        recent_bot = cur.fetchone()[0] or 0
        recent_web = 0
        if has_web:
            cur.execute("""
                SELECT COUNT(*) FROM match_reports_web
                WHERE timestamp >= date('now', '-84 days')
            """)
            recent_web = cur.fetchone()[0]
        avg_weekly_games = round((recent_bot + recent_web) / 12, 1)

        # --- Peak activity hours (day_of_week x hour heatmap, Eastern time) ---
        # Count per server-local hour slot; the service converts each slot to Eastern.
        cur.execute(f"""
            SELECT slot, SUM(cnt) FROM (
                {_online_union(
                    "SELECT strftime('%Y-%m-%d %H', timestamp) as slot, COUNT(*) as cnt "
                    "FROM {t} WHERE timestamp IS NOT NULL GROUP BY slot"
                )}
                {"UNION ALL "
                 "SELECT strftime('%Y-%m-%d %H', timestamp) as slot, COUNT(*) as cnt "
                 "FROM match_reports_web WHERE timestamp IS NOT NULL GROUP BY slot"
                 if has_web else ""}
            ) GROUP BY slot
        """)
        activity_hours, heatmap = activity_by_hour(cur.fetchall())

        # --- Average ELO gap between the two players (online games, per day) ---
        elo_gaps = elo_gap_by_day(cur, online_tables)

        # --- Games by type: last 24h / 7 days vs the window before ---
        volume = match_volume(cur, existing_tables)

        # --- Top player dominance (W-L records, win rate, streaks) ---
        # Get per-player wins
        cur.execute(f"""
            SELECT player_id, display_name, SUM(wins) as total_wins FROM (
                {_online_union(
                    "SELECT winner_id as player_id, "
                    "winner_display_name as display_name, "
                    "1 as wins FROM {t}"
                )}
            ) GROUP BY player_id ORDER BY total_wins DESC
        """)
        win_rows = {r[0]: {"name": r[1] or str(r[0]), "wins": r[2]} for r in cur.fetchall()}

        # Get per-player losses
        cur.execute(f"""
            SELECT player_id, SUM(losses) as total_losses FROM (
                {_online_union(
                    "SELECT losser_id as player_id, 1 as losses FROM {t}"
                )}
            ) GROUP BY player_id
        """)
        for r in cur.fetchall():
            pid = r[0]
            if pid in win_rows:
                win_rows[pid]["losses"] = r[1]
            else:
                # Players with only losses (0 wins) - get display name
                win_rows[pid] = {"name": str(pid), "wins": 0, "losses": r[1]}

        # Get display names for loss-only players
        cur.execute(f"""
            SELECT player_id, display_name FROM (
                {_online_union(
                    "SELECT losser_id as player_id, "
                    "losser_display_name as display_name FROM {t}"
                )}
            ) GROUP BY player_id
        """)
        for r in cur.fetchall():
            if r[0] in win_rows and win_rows[r[0]]["name"] == str(r[0]):
                win_rows[r[0]]["name"] = r[1] or str(r[0])

        # Calculate W-L stats for all players
        for pid in win_rows:
            p = win_rows[pid]
            p.setdefault("losses", 0)
            p["games"] = p["wins"] + p["losses"]
            p["win_rate"] = round(p["wins"] / p["games"] * 100, 1) if p["games"] > 0 else 0

        # Sort by wins descending for dominance stats
        sorted_by_wins = sorted(win_rows.values(), key=lambda x: x["wins"], reverse=True)
        total_wins_all = sum(p["wins"] for p in sorted_by_wins)

        dominance = {}
        if sorted_by_wins and total_wins_all > 0:
            n = len(sorted_by_wins)
            top_10_pct = max(1, n // 10)
            top_25_pct = max(1, n // 4)
            top_10_wins = sum(p["wins"] for p in sorted_by_wins[:top_10_pct])
            top_25_wins = sum(p["wins"] for p in sorted_by_wins[:top_25_pct])

            # Top 10 by wins (with W-L and win rate)
            top_10_by_wins = [
                {
                    "name": p["name"], "wins": p["wins"],
                    "losses": p["losses"], "games": p["games"],
                    "win_rate": p["win_rate"],
                }
                for p in sorted_by_wins[:10]
            ]

            # Top 10 most active (by total games)
            sorted_by_games = sorted(win_rows.values(), key=lambda x: x["games"], reverse=True)
            most_active = [
                {
                    "name": p["name"], "wins": p["wins"],
                    "losses": p["losses"], "games": p["games"],
                    "win_rate": p["win_rate"],
                }
                for p in sorted_by_games[:10]
            ]

            dominance = {
                "total_players_with_wins": n,
                "top_10_pct_count": top_10_pct,
                "top_10_pct_win_share": round(top_10_wins / total_wins_all * 100, 1),
                "top_25_pct_count": top_25_pct,
                "top_25_pct_win_share": round(top_25_wins / total_wins_all * 100, 1),
                "top_10_players": top_10_by_wins,
                "most_active": most_active,
            }

        # --- Win streaks (current + longest) for top players ---
        # Fetch all matches ordered by time to compute streaks
        cur.execute(f"""
            SELECT winner_id, losser_id, timestamp FROM (
                {_online_union(
                    "SELECT winner_id, losser_id, timestamp FROM {t} "
                    "WHERE timestamp IS NOT NULL"
                )}
            ) ORDER BY timestamp ASC
        """)
        match_history = cur.fetchall()

        # Track current and best streaks per player
        streaks = {}  # pid -> {"current": int, "best": int, "type": "W"/"L"}
        for winner_id, loser_id, _ in match_history:
            # Winner
            if winner_id not in streaks:
                streaks[winner_id] = {"current": 0, "best": 0, "type": ""}
            s = streaks[winner_id]
            if s["type"] == "W":
                s["current"] += 1
            else:
                s["current"] = 1
                s["type"] = "W"
            s["best"] = max(s["best"], s["current"])

            # Loser - streak broken
            if loser_id not in streaks:
                streaks[loser_id] = {"current": 0, "best": 0, "type": ""}
            s = streaks[loser_id]
            if s["type"] == "L":
                s["current"] += 1
            else:
                s["current"] = 1
                s["type"] = "L"

        # Build streak leaderboard (longest win streaks ever)
        streak_list = []
        for pid, s in streaks.items():
            if s["best"] >= 3 and pid in win_rows:
                streak_list.append({
                    "name": win_rows[pid]["name"],
                    "best_streak": s["best"],
                    "current_streak": s["current"] if s["type"] == "W" else 0,
                })
        streak_list.sort(key=lambda x: x["best_streak"], reverse=True)
        if dominance:
            dominance["streaks"] = streak_list[:10]

        # --- Average games per player per week ---
        # Must use UNION ALL (not UNION) to count every match appearance
        all_match_union = _online_union(
            "SELECT strftime('%Y-%W', timestamp) as week, winner_id as player_id "
            "FROM {t} WHERE timestamp IS NOT NULL"
        ) + " UNION ALL " + _online_union(
            "SELECT strftime('%Y-%W', timestamp) as week, losser_id as player_id "
            "FROM {t} WHERE timestamp IS NOT NULL"
        )
        if has_web:
            all_match_union += (
                " UNION ALL "
                "SELECT strftime('%Y-%W', timestamp) as week, winner_id as player_id "
                "FROM match_reports_web WHERE timestamp IS NOT NULL"
                " UNION ALL "
                "SELECT strftime('%Y-%W', timestamp) as week, losser_id as player_id "
                "FROM match_reports_web WHERE timestamp IS NOT NULL"
            )
        cur.execute(f"""
            SELECT week,
                   COUNT(*) as total_games,
                   COUNT(DISTINCT player_id) as unique_players
            FROM ({all_match_union})
            GROUP BY week ORDER BY week
        """)
        avg_games_per_player = []
        for row in cur.fetchall():
            week, total_games, unique_players = row[0], row[1], row[2]
            # total_games counts each match twice (once per player side),
            # so actual matches = total_games / 2
            matches = total_games / 2
            avg_games_per_player.append({
                "week": week,
                "avg": round(matches / unique_players, 2) if unique_players else 0,
            })

        # --- New player acquisition (first-time players per week) ---
        # Find each player's earliest match, then count by week
        first_match_union = _all_union(
            "SELECT winner_id as player_id, MIN(timestamp) as first_ts "
            "FROM {t} WHERE timestamp IS NOT NULL GROUP BY winner_id"
        ) + " UNION " + _all_union(
            "SELECT losser_id as player_id, MIN(timestamp) as first_ts "
            "FROM {t} WHERE timestamp IS NOT NULL GROUP BY losser_id"
        )
        cur.execute(f"""
            SELECT strftime('%Y-%W', first_match) as week, COUNT(*) as new_players
            FROM (
                SELECT player_id, MIN(first_ts) as first_match
                FROM ({first_match_union})
                GROUP BY player_id
            )
            GROUP BY week ORDER BY week
        """)
        new_players_weekly = {row[0]: row[1] for row in cur.fetchall()}

        # --- Total logged-in users (from user_profiles table) ---
        total_logins = 0
        if "user_profiles" in existing_tables:
            cur.execute("SELECT COUNT(DISTINCT user_id) FROM user_profiles")
            total_logins = cur.fetchone()[0] or 0

        conn.close()

        # Merge all weeks for time-series
        all_weeks = sorted(set(
            list(bot_weekly.keys()) + list(web_weekly.keys())
        ))

        # Drop the current (partial) week so it doesn't skew charts
        current_week = datetime.now().strftime("%Y-%W")
        if all_weeks and all_weeks[-1] == current_week:
            all_weeks = all_weeks[:-1]
        if avg_games_per_player and avg_games_per_player[-1]["week"] == current_week:
            avg_games_per_player = avg_games_per_player[:-1]
        new_players_weekly.pop(current_week, None)

        games_over_time = []
        players_over_time = []
        for week in all_weeks:
            bot_g = bot_weekly.get(week, 0)
            web_g = web_weekly.get(week, 0)
            games_over_time.append({
                "week": week,
                "bot": bot_g,
                "web": web_g,
                "total": bot_g + web_g,
            })
            players_over_time.append({
                "week": week,
                "combined": combined_players_weekly.get(week, 0),
            })

        new_players_per_week = [
            {"week": w, "count": new_players_weekly.get(w, 0)}
            for w in all_weeks
        ]

        return jsonify({
            "success": True,
            "games_over_time": games_over_time,
            "players_over_time": players_over_time,
            "new_players_per_week": new_players_per_week,
            "heatmap": heatmap,
            "activity_hours": activity_hours,
            "elo_gaps": elo_gaps,
            "match_volume": volume,
            "dominance": dominance,
            "avg_games_per_player": avg_games_per_player,
            "summary": {
                "total_matches": total_bot_matches + total_web_matches,
                "total_bot_matches": total_bot_matches,
                "total_web_matches": total_web_matches,
                "total_external_matches": total_external_matches,
                "total_points_matches": total_points_matches,
                "total_players": total_players,
                "avg_weekly_games": avg_weekly_games,
                "total_logins": total_logins,
            },
        }), 200

    except Exception as e:
        logger.error(f"Failed to get dashboard stats: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@admin_bp.route("/admin/chart-stats-hourly", methods=["GET"])
@require_admin
def chart_stats_hourly():
    """Get match stats at hourly granularity for short time windows."""
    try:
        hours = request.args.get("hours", 24, type=int)
        hours = min(hours, 168)  # Cap at 7 days

        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur = conn.cursor()

        cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        existing_tables = {row[0] for row in cur.fetchall()}
        has_archive = "match_records_archive" in existing_tables
        has_web = "match_reports_web" in existing_tables

        online_tables = [live_matches()]
        if has_archive:
            online_tables.append("match_records_archive")

        cutoff = (datetime.utcnow() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")

        # --- Games per hour (online) ---
        online_union = " UNION ALL ".join(
            f"SELECT strftime('%Y-%m-%d %H:00', timestamp) as bucket, COUNT(*) as games "
            f"FROM {t} WHERE timestamp >= '{cutoff}' GROUP BY bucket"
            for t in online_tables
        )
        cur.execute(f"SELECT bucket, SUM(games) FROM ({online_union}) GROUP BY bucket ORDER BY bucket")
        bot_hourly = {row[0]: row[1] for row in cur.fetchall()}

        # --- Games per hour (web/paper) ---
        web_hourly = {}
        if has_web:
            cur.execute(
                "SELECT strftime('%Y-%m-%d %H:00', timestamp) as bucket, COUNT(*) as games "
                "FROM match_reports_web WHERE timestamp >= ? GROUP BY bucket ORDER BY bucket",
                (cutoff,),
            )
            web_hourly = {row[0]: row[1] for row in cur.fetchall()}

        # --- Unique players per hour ---
        player_parts = []
        for t in online_tables:
            player_parts.append(
                f"SELECT strftime('%Y-%m-%d %H:00', timestamp) as bucket, winner_id as pid "
                f"FROM {t} WHERE timestamp >= '{cutoff}'"
            )
            player_parts.append(
                f"SELECT strftime('%Y-%m-%d %H:00', timestamp) as bucket, losser_id as pid "
                f"FROM {t} WHERE timestamp >= '{cutoff}'"
            )
        if has_web:
            player_parts.append(
                f"SELECT strftime('%Y-%m-%d %H:00', timestamp) as bucket, winner_id as pid "
                f"FROM match_reports_web WHERE timestamp >= '{cutoff}'"
            )
            player_parts.append(
                f"SELECT strftime('%Y-%m-%d %H:00', timestamp) as bucket, losser_id as pid "
                f"FROM match_reports_web WHERE timestamp >= '{cutoff}'"
            )
        player_union = " UNION ".join(player_parts)
        cur.execute(f"SELECT bucket, COUNT(DISTINCT pid) FROM ({player_union}) GROUP BY bucket ORDER BY bucket")
        players_hourly = {row[0]: row[1] for row in cur.fetchall()}

        conn.close()

        # Build merged time series
        all_buckets = sorted(set(list(bot_hourly.keys()) + list(web_hourly.keys()) + list(players_hourly.keys())))

        games_over_time = []
        players_over_time = []
        for bucket in all_buckets:
            bot_g = bot_hourly.get(bucket, 0)
            web_g = web_hourly.get(bucket, 0)
            games_over_time.append({
                "bucket": bucket,
                "bot": bot_g,
                "web": web_g,
                "total": bot_g + web_g,
            })
            players_over_time.append({
                "bucket": bucket,
                "combined": players_hourly.get(bucket, 0),
            })

        return jsonify({
            "success": True,
            "games_over_time": games_over_time,
            "players_over_time": players_over_time,
        }), 200

    except Exception as e:
        logger.error(f"Failed to get hourly chart stats: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@admin_bp.route("/admin/chart-stats-daily", methods=["GET"])
@require_admin
def chart_stats_daily():
    """Get match stats at daily granularity for multi-week time windows."""
    try:
        days = request.args.get("days", 28, type=int)
        days = min(days, 366)  # Cap at ~1 year

        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur = conn.cursor()

        cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        existing_tables = {row[0] for row in cur.fetchall()}
        has_archive = "match_records_archive" in existing_tables
        has_web = "match_reports_web" in existing_tables

        online_tables = [live_matches()]
        if has_archive:
            online_tables.append("match_records_archive")

        cutoff = (datetime.utcnow() - timedelta(days=days)).strftime("%Y-%m-%d")

        # --- Games per day (online) ---
        online_union = " UNION ALL ".join(
            f"SELECT strftime('%Y-%m-%d', timestamp) as bucket, COUNT(*) as games "
            f"FROM {t} WHERE timestamp >= '{cutoff}' GROUP BY bucket"
            for t in online_tables
        )
        cur.execute(f"SELECT bucket, SUM(games) FROM ({online_union}) GROUP BY bucket ORDER BY bucket")
        bot_daily = {row[0]: row[1] for row in cur.fetchall()}

        # --- Games per day (web/paper) ---
        web_daily = {}
        if has_web:
            cur.execute(
                "SELECT strftime('%Y-%m-%d', timestamp) as bucket, COUNT(*) as games "
                "FROM match_reports_web WHERE timestamp >= ? GROUP BY bucket ORDER BY bucket",
                (cutoff,),
            )
            web_daily = {row[0]: row[1] for row in cur.fetchall()}

        # --- Unique players per day ---
        player_parts = []
        for t in online_tables:
            player_parts.append(
                f"SELECT strftime('%Y-%m-%d', timestamp) as bucket, winner_id as pid "
                f"FROM {t} WHERE timestamp >= '{cutoff}'"
            )
            player_parts.append(
                f"SELECT strftime('%Y-%m-%d', timestamp) as bucket, losser_id as pid "
                f"FROM {t} WHERE timestamp >= '{cutoff}'"
            )
        if has_web:
            player_parts.append(
                f"SELECT strftime('%Y-%m-%d', timestamp) as bucket, winner_id as pid "
                f"FROM match_reports_web WHERE timestamp >= '{cutoff}'"
            )
            player_parts.append(
                f"SELECT strftime('%Y-%m-%d', timestamp) as bucket, losser_id as pid "
                f"FROM match_reports_web WHERE timestamp >= '{cutoff}'"
            )
        player_union = " UNION ".join(player_parts)
        cur.execute(f"SELECT bucket, COUNT(DISTINCT pid) FROM ({player_union}) GROUP BY bucket ORDER BY bucket")
        players_daily = {row[0]: row[1] for row in cur.fetchall()}

        conn.close()

        # Build merged time series
        all_buckets = sorted(set(list(bot_daily.keys()) + list(web_daily.keys()) + list(players_daily.keys())))

        games_over_time = []
        players_over_time = []
        for bucket in all_buckets:
            bot_g = bot_daily.get(bucket, 0)
            web_g = web_daily.get(bucket, 0)
            games_over_time.append({
                "bucket": bucket,
                "bot": bot_g,
                "web": web_g,
                "total": bot_g + web_g,
            })
            players_over_time.append({
                "bucket": bucket,
                "combined": players_daily.get(bucket, 0),
            })

        return jsonify({
            "success": True,
            "games_over_time": games_over_time,
            "players_over_time": players_over_time,
        }), 200

    except Exception as e:
        logger.error(f"Failed to get daily chart stats: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@admin_bp.route("/admin/omens-matches", methods=["GET"])
@require_admin
def omens_matches():
    """Get all Omens (points) matches with card point breakdowns."""
    from routes.api.card_points import OMENS_HIDDEN

    if OMENS_HIDDEN:  # Omens hidden (Bruce, 2026-12-28)
        return jsonify({"success": False, "error": "Not found"}), 404
    import json as _json
    from repositories.card_points import CardPointsRepository

    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 50, type=int)
    page = max(1, page)
    per_page = min(max(10, per_page), 100)

    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        # Count total
        try:
            cur.execute(f"SELECT COUNT(*) FROM {live_matches()} WHERE match_type = 'points'")
            total = cur.fetchone()[0]
        except sqlite3.OperationalError:
            total = 0

        total_pages = max(1, (total + per_page - 1) // per_page)
        page = min(page, total_pages)

        # Detect available columns
        cur.execute(f"PRAGMA table_info({live_matches()})")
        available_cols = {row[1] for row in cur.fetchall()}

        # Build SELECT dynamically based on available columns
        base_cols = ["match_id", "winner_id", "winner_display_name", "losser_id",
                     "losser_display_name", "timestamp", "winner_elo_change",
                     "loser_elo_change", "match_time"]
        optional_cols = ["json_deck_data_winner", "json_deck_data_loser",
                         "curiosa_url_winner", "curiosa_url_loser"]
        select_parts = list(base_cols)
        for col in optional_cols:
            select_parts.append(col if col in available_cols else f"NULL as {col}")

        # Fetch page
        offset = (page - 1) * per_page
        try:
            cur.execute(f"""
                SELECT {', '.join(select_parts)}
                FROM {live_matches()}
                WHERE match_type = 'points'
                ORDER BY timestamp DESC
                LIMIT ? OFFSET ?
            """, (per_page, offset))
            rows = cur.fetchall()
        except sqlite3.OperationalError as e:
            logger.error(f"Failed to fetch omens matches: {e}")
            rows = []

        conn.close()

        # Build card points map
        cp_repo = CardPointsRepository()
        card_points_map = {c["card_name"].lower(): c["point_value"] for c in cp_repo.get_all_card_points()}
        max_budget = cp_repo.get_max_budget()

        def _deck_breakdown(deck_json_str):
            """Calculate Omens point breakdown for a deck."""
            info = {"avatar": None, "elements": [], "total_points": 0, "max_budget": max_budget, "cards": []}
            if not deck_json_str or deck_json_str == "{}":
                return info
            try:
                deck = deck_store.loads(deck_json_str)
                avatar_list = deck.get("avatar", [])
                if avatar_list:
                    info["avatar"] = avatar_list[0].get("name")
                for section in ("spellbook", "atlas", "sideboard"):
                    for card in deck.get(section, []) or []:
                        el = card.get("elements", "")
                        if el:
                            for e in el.split(","):
                                e = e.strip()
                                if e and e not in info["elements"]:
                                    info["elements"].append(e)
                for section in ("avatar", "spellbook", "atlas", "sideboard"):
                    for card in deck.get(section, []) or []:
                        name = card.get("name", "")
                        qty = card.get("quantity", 1)
                        pts = card_points_map.get(name.lower(), 0)
                        if pts > 0:
                            card_total = pts * qty
                            info["total_points"] += card_total
                            info["cards"].append({
                                "name": name,
                                "quantity": qty,
                                "points_each": pts,
                                "points_total": card_total,
                            })
            except (_json.JSONDecodeError, KeyError):
                pass
            info["cards"].sort(key=lambda c: -c["points_total"])
            info["is_valid"] = info["total_points"] <= max_budget
            return info

        matches = []
        for row in rows:
            winner_deck = _deck_breakdown(row["json_deck_data_winner"])
            loser_deck = _deck_breakdown(row["json_deck_data_loser"])
            matches.append({
                "match_id": row["match_id"],
                "winner_id": str(row["winner_id"]),
                "winner_name": row["winner_display_name"],
                "loser_id": str(row["losser_id"]),
                "loser_name": row["losser_display_name"],
                "date": row["timestamp"],
                "winner_elo_change": row["winner_elo_change"],
                "loser_elo_change": row["loser_elo_change"],
                "match_time": row["match_time"],
                "winner_deck": winner_deck,
                "loser_deck": loser_deck,
            })

        return jsonify({
            "success": True,
            "matches": matches,
            "max_budget": max_budget,
            "pagination": {
                "current_page": page,
                "per_page": per_page,
                "total_matches": total,
                "total_pages": total_pages,
                "has_previous": page > 1,
                "has_next": page < total_pages,
            },
        }), 200

    except Exception as e:
        logger.error(f"Failed to get omens matches: {e}", exc_info=True)
        return jsonify({"success": False, "error": str(e)}), 500


@admin_bp.route("/admin/start-event", methods=["POST"])
@require_admin
def start_event_route():
    """Start a new event/season (admin only)."""
    data = request.get_json(silent=True)
    if not data or not data.get("event_name"):
        return jsonify({"success": False, "error": "event_name is required"}), 400

    event_name = str(data["event_name"]).strip()
    if not event_name or len(event_name) > 100:
        return jsonify({"success": False, "error": "Invalid event name (1-100 characters)"}), 400

    # "player": one event ELO per player. "avatar": one per player and avatar.
    # Locked for the life of the event.
    elo_mode = str(data.get("elo_mode") or "player").strip().lower()
    if elo_mode not in ("player", "avatar"):
        return jsonify({"success": False, "error": "elo_mode must be 'player' or 'avatar'"}), 400

    # "elo" (through Season 8) or "glicko2" (Season 9 on). Locked too.
    rating_system = str(data.get("rating_system") or "elo").strip().lower()
    if rating_system not in ("elo", "glicko2"):
        return jsonify({"success": False, "error": "rating_system must be 'elo' or 'glicko2'"}), 400

    try:
        # Import bot database utilities
        bot_db = _import_bot_database_utils()

        # Get previous event info for audit log
        previous_event = bot_db.get_active_event()

        # Start new event
        result = bot_db.start_new_event(event_name, elo_mode=elo_mode, rating_system=rating_system)

        # Log action
        admin_id, admin_name = _get_admin_info()
        audit = AuditRepository()
        audit.log_action(
            admin_id, admin_name, "web_start_event",
            target_name=event_name,
            previous_state={"event": previous_event["event_name"] if previous_event else None},
            new_state={"event": event_name, "event_id": result["event_id"], "elo_mode": elo_mode,
                       "rating_system": rating_system},
            details=f"Started new event '{event_name}' (ID: {result['event_id']}) in {elo_mode} mode, {rating_system}",
        )

        return jsonify({
            "success": True,
            "message": f"Event '{event_name}' started successfully ({elo_mode} mode)",
            "event_id": result["event_id"],
            "elo_mode": elo_mode,
            "rating_system": rating_system,
            "previous_event": result.get("previous_event")
        }), 200

    except Exception as e:
        logger.error(f"Failed to start event: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@admin_bp.route("/admin/end-event", methods=["POST"])
@require_admin
def end_event_route():
    """End the current event without starting a new one (admin only)."""
    try:
        # Import bot database utilities
        bot_db = _import_bot_database_utils()

        # Get active event for audit log
        active_event = bot_db.get_active_event()
        if not active_event:
            return jsonify({"success": False, "error": "No active event to end"}), 400

        # End event
        result = bot_db.end_current_event()

        # Log action
        admin_id, admin_name = _get_admin_info()
        audit = AuditRepository()
        audit.log_action(
            admin_id, admin_name, "web_end_event",
            target_name=active_event["event_name"],
            previous_state={"event": active_event["event_name"], "event_id": active_event["event_id"]},
            new_state={"event": None},
            details=f"Ended event '{active_event['event_name']}' (ID: {active_event['event_id']})",
        )

        return jsonify({
            "success": True,
            "message": f"Event '{active_event['event_name']}' ended successfully",
            "summary": result
        }), 200

    except Exception as e:
        logger.error(f"Failed to end event: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


# ── Avatar Image Display Settings ──────────────────────────────────

@admin_bp.route("/admin/avatar-image-settings", methods=["GET"])
@require_admin
def get_all_avatar_image_settings():
    """Get all avatar image display settings (admin only)."""
    repo = AvatarImageSettingsRepository()
    settings = repo.get_all()
    return jsonify({"success": True, "settings": settings}), 200


@admin_bp.route("/admin/avatar-image-settings/<path:avatar_name>", methods=["PUT"])
@require_admin
def update_avatar_image_settings(avatar_name):
    """Update display settings for an avatar image (admin only)."""
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"success": False, "error": "JSON body required"}), 400

    brightness = data.get("brightness", 1.0)
    position_x = data.get("position_x", 50)
    position_y = data.get("position_y", 25)
    opacity = data.get("opacity", 0.5)

    # Validate ranges
    try:
        brightness = float(brightness)
        position_x = int(position_x)
        position_y = int(position_y)
        opacity = float(opacity)
    except (ValueError, TypeError):
        return jsonify({"success": False, "error": "Invalid numeric values"}), 400

    if not (0.1 <= brightness <= 2.0):
        return jsonify({"success": False, "error": "Brightness must be between 0.1 and 2.0"}), 400
    if not (0 <= position_x <= 100):
        return jsonify({"success": False, "error": "position_x must be between 0 and 100"}), 400
    if not (0 <= position_y <= 100):
        return jsonify({"success": False, "error": "position_y must be between 0 and 100"}), 400
    if not (0.0 <= opacity <= 1.0):
        return jsonify({"success": False, "error": "opacity must be between 0.0 and 1.0"}), 400

    repo = AvatarImageSettingsRepository()
    previous = repo.get(avatar_name)
    repo.upsert(avatar_name, brightness, position_x, position_y, opacity)

    admin_id, admin_name = _get_admin_info()
    audit = AuditRepository()
    audit.log_action(
        admin_id, admin_name, "update_avatar_image_settings",
        target_name=avatar_name,
        previous_state=previous,
        new_state={"brightness": brightness, "position_x": position_x, "position_y": position_y, "opacity": opacity},
        details=f"Updated image settings for avatar '{avatar_name}'",
    )

    return jsonify({"success": True}), 200


@admin_bp.route("/admin/creator-access", methods=["GET"])
@require_admin
def list_creator_access():
    """List all users with manually-granted creator access (admin only)."""
    repo = CreatorAccessRepository()
    return jsonify({"success": True, "users": repo.list_all()}), 200


@admin_bp.route("/admin/creator-access", methods=["POST"])
@require_admin
def add_creator_access():
    """Grant creator access to a user (admin only)."""
    data = request.get_json(silent=True)
    if not data or not data.get("user_id") or not data.get("display_name"):
        return jsonify({"success": False, "error": "user_id and display_name are required"}), 400

    user_id = str(data["user_id"]).strip()
    display_name = str(data["display_name"]).strip()

    repo = CreatorAccessRepository()
    admin_id, admin_name = _get_admin_info()
    repo.add(user_id, display_name, granted_by=admin_name)

    audit = AuditRepository()
    audit.log_action(
        admin_id, admin_name, "grant_creator_access",
        target_id=user_id,
        target_name=display_name,
        details=f"Granted creator access to {display_name} ({user_id})",
    )

    return jsonify({"success": True}), 200


@admin_bp.route("/admin/creator-access/<path:user_id>", methods=["DELETE"])
@require_admin
def remove_creator_access(user_id):
    """Revoke creator access from a user (admin only)."""
    repo = CreatorAccessRepository()
    deleted = repo.remove(user_id)
    if not deleted:
        return jsonify({"success": False, "error": "User not found in creator access list"}), 404

    admin_id, admin_name = _get_admin_info()
    audit = AuditRepository()
    audit.log_action(
        admin_id, admin_name, "revoke_creator_access",
        target_id=user_id,
        details=f"Revoked creator access from user {user_id}",
    )

    return jsonify({"success": True}), 200


@admin_bp.route("/admin/delete-account/<path:user_id>", methods=["DELETE"])
@require_admin
def delete_account(user_id):
    """Permanently delete a player account and all associated data (admin only)."""
    service = AdminService()

    # Capture some state before deletion for audit
    current_elo = service._elo_repo.get_user_elo(user_id)
    paper_elo = service._elo_repo.get_user_paper_elo(str(user_id))
    profile_repo = UserProfileRepository()
    profile = profile_repo.get_by_user_id(str(user_id))
    display_name = profile.get("display_name", str(user_id)) if profile else str(user_id)

    result = service.delete_account(str(user_id))
    if result.get("success"):
        admin_id, admin_name = _get_admin_info()
        audit = AuditRepository()
        audit.log_action(
            admin_id, admin_name, "web_delete_account",
            target_id=str(user_id),
            target_name=display_name,
            previous_state={"elo": current_elo, "paper_elo": paper_elo, "display_name": display_name},
            new_state={"result": "account deleted", "details": result.get("details")},
            details=f"Deleted account {user_id} ({display_name})",
        )
    status = 200 if result.get("success") else 500
    return jsonify(result), status


@admin_bp.route("/admin/transfer-history", methods=["POST"])
@require_admin
def transfer_history():
    """Transfer all history from one user account to another (admin only)."""
    data = request.get_json(silent=True)
    if not data or not data.get("old_user_id") or not data.get("new_user_id"):
        return jsonify({"success": False, "error": "old_user_id and new_user_id are required"}), 400

    old_user_id = str(data["old_user_id"]).strip()
    new_user_id = str(data["new_user_id"]).strip()

    if not old_user_id or not new_user_id:
        return jsonify({"success": False, "error": "Both user IDs must be non-empty"}), 400

    service = AdminService()
    result = service.transfer_history(old_user_id, new_user_id)

    if result.get("success"):
        admin_id, admin_name = _get_admin_info()
        audit = AuditRepository()
        audit.log_action(
            admin_id, admin_name, "web_transfer_history",
            target_id=f"{old_user_id} -> {new_user_id}",
            previous_state={"old_user_id": old_user_id},
            new_state={"new_user_id": new_user_id, "details": result.get("details")},
            details=f"Transferred history from {old_user_id} to {new_user_id}",
        )

    status = 200 if result.get("success") else 400
    return jsonify(result), status


@admin_bp.route("/admin/search-users", methods=["GET"])
@require_admin
def search_users():
    """Search users by display name for admin operations (admin only)."""
    q = request.args.get("q", "").strip()
    if len(q) < 2:
        return jsonify({"success": False, "error": "Query must be at least 2 characters"}), 400

    repo = UserProfileRepository()
    results = repo.search_users(q, limit=10)
    return jsonify({"success": True, "users": results}), 200


@admin_bp.route("/admin/avatar-image-settings/<path:avatar_name>", methods=["DELETE"])
@require_admin
def delete_avatar_image_settings(avatar_name):
    """Reset display settings for an avatar image to defaults (admin only)."""
    repo = AvatarImageSettingsRepository()
    previous = repo.get(avatar_name)
    repo.delete(avatar_name)

    admin_id, admin_name = _get_admin_info()
    audit = AuditRepository()
    audit.log_action(
        admin_id, admin_name, "reset_avatar_image_settings",
        target_name=avatar_name,
        previous_state=previous,
        details=f"Reset image settings for avatar '{avatar_name}' to defaults",
    )

    return jsonify({"success": True}), 200


@admin_bp.route("/admin/matches-with-notes", methods=["GET"])
@require_admin
def matches_with_notes():
    """Get all matches that have a user-provided match comment (admin only)."""
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 50, type=int)
    page = max(1, page)
    per_page = min(max(1, per_page), 100)

    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur = conn.cursor()

        # Detect available tables
        cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        existing_tables = {row[0] for row in cur.fetchall()}
        has_web = "match_reports_web" in existing_tables
        has_archive = "match_records_archive" in existing_tables

        def _clean_comment(comment):
            """Strip internal deck URL metadata from comment."""
            if not comment:
                return None
            if comment in ("Web-confirmed match", ""):
                return None
            parts = comment.split(" | Winner deck:")
            user_comment = parts[0].strip() if len(parts) > 1 else None
            if user_comment and user_comment != comment:
                return user_comment if user_comment else None
            if comment.startswith("Winner deck:"):
                return None
            return comment

        # Build UNION query across all match tables
        # match_records/archive use rowid for IDs; match_reports_web has match_id column
        queries = []
        queries.append(f"""
            SELECT
                rowid as match_id, winner_display_name, losser_display_name,
                winner_id, losser_id, winner_elo_change, loser_elo_change,
                timestamp, match_time, match_comment, 'online' as source
            FROM {live_matches()}
            WHERE match_comment IS NOT NULL AND match_comment != ''
        """)
        if has_archive:
            queries.append("""
                SELECT
                    rowid as match_id, winner_display_name, losser_display_name,
                    winner_id, losser_id, winner_elo_change, loser_elo_change,
                    timestamp, match_time, match_comment, 'archive' as source
                FROM match_records_archive
                WHERE match_comment IS NOT NULL AND match_comment != ''
            """)
        if has_web:
            queries.append("""
                SELECT
                    match_id, winner_display_name, losser_display_name,
                    winner_id, losser_id, winner_elo_change, loser_elo_change,
                    timestamp, match_time, match_comment, 'paper' as source
                FROM match_reports_web
                WHERE match_comment IS NOT NULL AND match_comment != ''
            """)

        union_query = " UNION ALL ".join(queries)
        full_query = f"""
            SELECT * FROM ({union_query})
            ORDER BY timestamp DESC
        """
        cur.execute(full_query)
        all_rows = cur.fetchall()
        conn.close()

        # Filter rows that have a real user comment after cleaning
        matches = []
        for row in all_rows:
            cleaned = _clean_comment(row[9])
            if cleaned:
                matches.append({
                    "match_id": row[0],
                    "winner_name": row[1],
                    "loser_name": row[2],
                    "winner_id": str(row[3]),
                    "loser_id": str(row[4]),
                    "winner_elo_change": row[5] or 0,
                    "loser_elo_change": row[6] or 0,
                    "date": row[7],
                    "match_time": row[8],
                    "match_comment": cleaned,
                    "source": row[10],
                })

        total = len(matches)
        total_pages = (total + per_page - 1) // per_page if total > 0 else 1
        start_idx = (page - 1) * per_page
        paginated = matches[start_idx:start_idx + per_page]

        return jsonify({
            "success": True,
            "matches": paginated,
            "pagination": {
                "current_page": page,
                "per_page": per_page,
                "total_matches": total,
                "total_pages": total_pages,
                "has_previous": page > 1,
                "has_next": page < total_pages,
            },
        }), 200

    except Exception as e:
        logger.error(f"Failed to get matches with notes: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@admin_bp.route("/admin/external-matches", methods=["GET"])
@require_admin
def list_external_matches():
    """List all external matches with pagination (admin only)."""
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 50, type=int)
    page = max(1, page)
    per_page = min(max(1, per_page), 100)

    repo = ExternalMatchRepository()
    matches, total = repo.get_all_matches(page=page, per_page=per_page)
    total_pages = (total + per_page - 1) // per_page if total > 0 else 1

    return jsonify({
        "success": True,
        "matches": matches,
        "pagination": {
            "current_page": page,
            "per_page": per_page,
            "total_matches": total,
            "total_pages": total_pages,
            "has_previous": page > 1,
            "has_next": page < total_pages,
        },
    }), 200


@admin_bp.route("/admin/blocked-users", methods=["GET"])
@require_admin
def all_blocked_users():
    """List every block record with resolved names (admin only)."""
    from repositories.blocked_users_repo import BlockedUsersRepository

    limit = request.args.get("limit", 100, type=int)
    offset = request.args.get("offset", 0, type=int)
    limit = min(max(1, limit), 200)
    offset = max(0, offset)

    repo = BlockedUsersRepository()
    rows, total = repo.get_all_blocks(limit=limit, offset=offset)

    resolve_name = _player_name_resolver()

    entries = [
        {
            "blocker_id": row["user_id"],
            "blocker_name": resolve_name(row["user_id"]),
            "blocked_id": row["blocked_user_id"],
            "blocked_name": resolve_name(row["blocked_user_id"]),
            "reason": row["reason"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]
    _add_moderation(entries, "blocked_id")

    return jsonify({"success": True, "entries": entries, "total": total}), 200


def _player_name_resolver():
    """Return a cached user id -> display name lookup for admin lists."""
    profile_repo = UserProfileRepository()
    elo_repo = EloRepository()
    name_cache: dict[str, str] = {}

    def resolve_name(uid: str, fallback: str | None = None) -> str:
        if uid in name_cache:
            return name_cache[uid]
        profile = profile_repo.get_by_user_id(uid)
        if profile:
            name = profile["display_name"]
        else:
            # Bot-only players have no user_profiles row; use elo standings
            name = elo_repo.get_display_name(uid) or fallback or uid
        name_cache[uid] = name
        return name

    return resolve_name


@admin_bp.route("/admin/player-reports", methods=["GET"])
@require_admin
def all_player_reports():
    """List player reports filed from the bot's Report Player button (admin only)."""
    from repositories.player_reports_repo import PlayerReportsRepository

    limit = request.args.get("limit", 100, type=int)
    offset = request.args.get("offset", 0, type=int)
    limit = min(max(1, limit), 200)
    offset = max(0, offset)

    rows, total = PlayerReportsRepository().get_all_reports(limit=limit, offset=offset)
    resolve_name = _player_name_resolver()

    entries = [
        {
            "id": row["id"],
            "reporter_id": row["reporter_id"],
            "reporter_name": resolve_name(row["reporter_id"], row["reporter_name"]),
            "reported_id": row["reported_id"],
            "reported_name": resolve_name(row["reported_id"], row["reported_name"]),
            "match_type": row["match_type"],
            "reasons": row["reasons"],
            "details": row["details"],
            "source": row.get("source"),
            "created_at": row["created_at"],
        }
        for row in rows
    ]
    _add_moderation(entries, "reported_id")

    return jsonify({"success": True, "entries": entries, "total": total}), 200


@admin_bp.route("/admin/player-kudos", methods=["GET"])
@require_admin
def all_player_kudos():
    """List kudos (positive player reports), newest first (admin only)."""
    from repositories.player_kudos_repo import PlayerKudosRepository

    limit = min(max(1, request.args.get("limit", 100, type=int)), 200)
    offset = max(0, request.args.get("offset", 0, type=int))

    rows, total = PlayerKudosRepository().get_all_kudos(limit=limit, offset=offset)
    resolve_name = _player_name_resolver()
    entries = [
        {
            "id": row["id"],
            "giver_id": row["giver_id"],
            "giver_name": resolve_name(row["giver_id"], row["giver_name"]),
            "receiver_id": row["receiver_id"],
            "receiver_name": resolve_name(row["receiver_id"], row["receiver_name"]),
            "match_id": row["match_id"],
            "match_type": row["match_type"],
            "reasons": row["reasons"],
            "message": row["message"],
            "anonymous": row["anonymous"],
            "hidden": row["hidden"],
            "source": row.get("source"),
            "created_at": row["created_at"],
        }
        for row in rows
    ]
    return jsonify({"success": True, "entries": entries, "total": total}), 200


@admin_bp.route("/admin/player-kudos/<int:kudos_id>/hidden", methods=["POST"])
@require_admin
def set_player_kudos_hidden(kudos_id):
    """Hide a kudos from the homepage (or show it again). Body: {"hidden": bool}."""
    from repositories.player_kudos_repo import PlayerKudosRepository

    data = request.get_json(silent=True) or {}
    hidden = data.get("hidden", True)
    if not isinstance(hidden, bool):
        return jsonify({"success": False, "error": "hidden must be true or false"}), 400
    if not PlayerKudosRepository().set_hidden(kudos_id, hidden):
        return jsonify({"success": False, "error": "Kudos not found"}), 404
    try:
        from services.spotlight import clear_spotlight_cache
        clear_spotlight_cache()
    except Exception:
        pass
    return jsonify({"success": True, "hidden": hidden}), 200


def _add_moderation(entries: list[dict], target_key: str):
    """Tag each row with whether Timeout/Ban apply and the last action taken."""
    from repositories.moderation_repo import ModerationRepository
    from services.discord_moderation import is_discord_id

    repo = ModerationRepository()
    targets = [e[target_key] for e in entries]
    latest = repo.latest_by_target(targets)
    status = repo.status_by_target(targets)
    for entry in entries:
        target = str(entry[target_key])
        entry["can_moderate"] = is_discord_id(target)
        entry["moderation"] = latest.get(target)
        entry["status"] = status.get(target)


@admin_bp.route("/admin/moderation", methods=["POST"])
@require_admin
def moderate_player():
    """Time out, ban or pairing-block a blocked/reported player (admin only).

    Body: action ("timeout" | "ban" | "pairing_block" | "shadow_ban", or the undo actions
    "remove_timeout" | "unban" | "lift_pairing_block" | "lift_shadow_ban"), user_id, minutes
    (timeout), duration ("24h" | "48h" | "72h" | "1w" | "lifetime" | "custom" with
    custom_hours, pairing block),
    reason (required, 3+ characters; the player is DMed it, and for a
    timeout or ban it also goes in the Discord audit log),
    source_kind ("block" | "report"), source_ref, and confirm: true.
    The admin panel only sends confirm after its confirmation dialog.
    Mod Tools uses the same code (services/moderation_actions.py).
    """
    from services.moderation_actions import run_moderation

    data = request.get_json(silent=True) or {}
    admin_id, admin_name = _get_admin_info()
    user_id = str(data.get("user_id") or "").strip()
    body, status = run_moderation(
        data, by_id=admin_id, by_name=admin_name,
        target_name=_player_name_resolver()(user_id) if user_id else "", role="admin",
    )
    return jsonify(body), status


# ---------------------------------------------------------------------------
# User profile management (admin "add user by Discord name" page)
# ---------------------------------------------------------------------------

# Discord snowflakes are currently 17-19 digits; allow a little room either way.
DISCORD_ID_PATTERN = re.compile(r"^\d{15,25}$")

MAX_DISPLAY_NAME_LENGTH = 100


@admin_bp.route("/admin/user-profiles", methods=["GET"])
@require_admin
def list_user_profiles():
    """List website user profiles, optionally filtered by name or ID (admin only)."""
    query = request.args.get("q", "").strip()
    limit = request.args.get("limit", 50, type=int)
    offset = request.args.get("offset", 0, type=int)
    limit = min(max(1, limit), 200)
    offset = max(0, offset)

    repo = UserProfileRepository()
    profiles, total = repo.list_profiles(query or None, limit=limit, offset=offset)
    return jsonify({"success": True, "profiles": profiles, "total": total}), 200


@admin_bp.route("/admin/user-profiles/candidates", methods=["GET"])
@require_admin
def user_profile_candidates():
    """Find known Discord players without a website profile (admin only).

    The web app has no bot token, so a Discord name cannot be resolved to an ID
    through Discord. Instead we search the players the bot has already recorded
    (match history and ELO standings) and surface the ones that still have no
    user_profiles row, so an admin can add them without typing a snowflake.
    """
    query = request.args.get("q", "").strip()
    if len(query) < 2:
        return jsonify({"success": False, "error": "Query must be at least 2 characters"}), 400

    limit = request.args.get("limit", 10, type=int)
    limit = min(max(1, limit), 50)

    profile_repo = UserProfileRepository()
    candidates = {
        c["user_id"]: {
            "user_id": c["user_id"],
            "display_name": c["display_name"],
            "last_seen": c.get("last_seen"),
            "source": "match history",
        }
        for c in profile_repo.find_unprofiled_players(query, limit=limit)
    }

    # ELO standings live in a separate database, so filter those separately.
    elo_matches = EloRepository().search_players_by_name(query, limit=limit)
    elo_ids = [m["user_id"] for m in elo_matches if m["user_id"] not in candidates]
    already_profiled = profile_repo.filter_existing_user_ids(elo_ids)
    for match in elo_matches:
        uid = match["user_id"]
        if uid in candidates or uid in already_profiled:
            continue
        candidates[uid] = {
            "user_id": uid,
            "display_name": match["display_name"],
            "last_seen": None,
            "source": "ELO standings",
        }

    return jsonify({"success": True, "candidates": list(candidates.values())[:limit]}), 200


@admin_bp.route("/admin/user-profiles", methods=["POST"])
@require_admin
def add_user_profile():
    """Create a website profile for a Discord user who has not logged in (admin only)."""
    data = request.get_json(silent=True) or {}

    display_name = str(data.get("display_name") or "").strip()
    user_id = str(data.get("user_id") or "").strip()
    avatar = str(data.get("avatar") or "").strip() or None

    if not display_name:
        return jsonify({"success": False, "error": "display_name is required"}), 400
    if len(display_name) > MAX_DISPLAY_NAME_LENGTH:
        return jsonify({
            "success": False,
            "error": f"display_name must be {MAX_DISPLAY_NAME_LENGTH} characters or fewer",
        }), 400
    if not DISCORD_ID_PATTERN.match(user_id):
        return jsonify({
            "success": False,
            "error": "user_id must be a numeric Discord ID (15-25 digits)",
        }), 400

    repo = UserProfileRepository()
    admin_id, admin_name = _get_admin_info()
    created = repo.create_manual_profile(
        user_id, display_name, provider="discord", avatar=avatar, added_by=admin_name
    )
    if not created:
        existing = repo.get_by_user_id(user_id, provider="discord")
        return jsonify({
            "success": False,
            "error": f"A profile already exists for {user_id}"
                     f" ({existing.get('display_name') if existing else 'unknown'})",
        }), 409

    audit = AuditRepository()
    audit.log_action(
        admin_id, admin_name, "add_user_profile",
        target_id=user_id,
        target_name=display_name,
        new_state={"display_name": display_name, "provider": "discord"},
        details=f"Created website profile for {display_name} ({user_id})",
    )

    profile = repo.get_by_user_id(user_id, provider="discord")
    return jsonify({"success": True, "profile": profile}), 201


@admin_bp.route("/admin/user-profiles/<path:user_id>", methods=["DELETE"])
@require_admin
def delete_user_profile(user_id):
    """Remove a manually added profile that has never been logged into (admin only)."""
    repo = UserProfileRepository()
    existing = repo.get_by_user_id(str(user_id), provider="discord")
    if not existing:
        return jsonify({"success": False, "error": "Profile not found"}), 404

    deleted = repo.delete_manual_profile(str(user_id), provider="discord")
    if not deleted:
        return jsonify({
            "success": False,
            "error": "This profile belongs to a real login and cannot be removed here."
                     " Use Delete Account instead.",
        }), 400

    admin_id, admin_name = _get_admin_info()
    audit = AuditRepository()
    audit.log_action(
        admin_id, admin_name, "remove_user_profile",
        target_id=str(user_id),
        target_name=existing.get("display_name"),
        previous_state={"display_name": existing.get("display_name")},
        details=f"Removed manually added profile for {existing.get('display_name')} ({user_id})",
    )

    return jsonify({"success": True}), 200


@admin_bp.route("/admin/nav-picks", methods=["GET"])
@require_admin
def nav_picks_summary():
    """Saved top bar picks across accounts, for the Most Pinned Pages tile (admin only).

    Returns each saved list of labels without user ids, shuffled, so the page
    can apply the same rename/cleanup rules as the nav bar before counting.
    """
    import random

    saves, total = UserProfileRepository().all_nav_preferences()
    random.shuffle(saves)
    return jsonify({"success": True, "saves": saves, "profiles": total})


@admin_bp.route("/admin/favorite-card-picks", methods=["GET"])
@require_admin
def favorite_card_picks():
    """How many players picked each card as favorite / least favorite (admin only).

    Counts only, never who picked what. Images are looked up fresh in case
    card art changed on the server.
    """
    from services.card_picks import pick_counts, ranked_rows

    counts = pick_counts()

    return jsonify({
        "success": True,
        "favorite": ranked_rows(counts["favorite_card"]),
        "least_favorite": ranked_rows(counts["least_favorite_card"]),
        "favorite_players": sum(counts["favorite_card"].values()),
        "least_favorite_players": sum(counts["least_favorite_card"].values()),
    })


# Queue settings players set in profile Queue Settings or with bot commands.
# Each table only stores players who changed the setting from its default.
_QUEUE_SETTING_TABLES = (
    # key, label, table, default_on
    ("voice_only", "Voice-only player", "voice_only_players", False),
    ("tag_me", "Tag me", "no_tag_players", True),
    ("skill_match", "Skill matching (test)", "skill_match_players", False),
)


@admin_bp.route("/admin/queue-settings", methods=["GET"])
@require_admin
def queue_settings_summary():
    """How many players have each Discord queue setting on or off (admin only).

    Players count = Discord players with a rating row in elo.db. Everyone who
    never changed a setting has its default, so "changed" rows come from the
    setting's table and the rest are counted at the default.
    """
    try:
        econn = sqlite3.connect(str(ELO_DB_PATH))
        try:
            ids = {
                str(r[0]) for r in econn.execute("SELECT user_id FROM overall_standings")
                if str(r[0]).isdigit()
            }
        finally:
            econn.close()
    except sqlite3.OperationalError:
        ids = set()

    resolve_name = _player_name_resolver()
    week_ago = (datetime.now() - timedelta(days=7)).isoformat()
    conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
    settings = []
    try:
        for key, label, table, default_on in _QUEUE_SETTING_TABLES:
            try:
                rows = conn.execute(
                    f"SELECT user_id, set_at, source FROM {table} ORDER BY set_at DESC"
                ).fetchall()
            except sqlite3.OperationalError:
                rows = []  # table not created yet
            changed = [str(r[0]) for r in rows]
            total = len(ids | set(changed))
            on = total - len(changed) if default_on else len(changed)
            settings.append({
                "key": key,
                "label": label,
                "default_on": default_on,
                "on": on,
                "off": total - on,
                "changed_last_7_days": sum(1 for r in rows if (r[1] or "") >= week_ago),
                # The players who changed it from the default (newest first)
                "players": [
                    {"user_id": str(r[0]), "name": resolve_name(str(r[0])), "set_at": r[1], "source": r[2]}
                    for r in rows[:200]
                ],
            })
    finally:
        conn.close()
    from repositories.skill_match_repo import SkillMatchRepository

    everyone = SkillMatchRepository().everyone_queues()
    for queue_type, info in everyone.items():
        info["set_by_name"] = resolve_name(str(info["set_by"])) if info.get("set_by") else None
    return jsonify({
        "success": True, "players": len(ids), "settings": settings,
        "skill_match_everyone": everyone,
        "skill_match_opted_out": SkillMatchRepository().opted_out_count(),
    })


# Queues the admin "Skill matching for everyone" switch covers (bot queue type -> label)
_SKILL_EVERYONE_QUEUES = {"ranked": "Ranked", "unranked": "Unranked", "testing": "Casual"}


@admin_bp.route("/admin/skill-match-everyone", methods=["POST"])
@require_admin
def set_skill_match_everyone():
    """Turn Skill matching on or off for EVERY player in one queue (admin only).

    Body: {"queue": "ranked" | "unranked" | "testing", "on": true/false}.
    While on, every pair in that queue is checked like both players opted in,
    each with their own saved range (or the default 120 up to 400). The bot
    reads it on every pairing check, so it takes effect at once.
    """
    data = request.get_json(silent=True) or {}
    queue_type = data.get("queue")
    if queue_type not in _SKILL_EVERYONE_QUEUES:
        return jsonify({"success": False, "error": "queue must be ranked, unranked or testing"}), 400
    if not isinstance(data.get("on"), bool):
        return jsonify({"success": False, "error": "on must be true or false"}), 400
    from repositories.skill_match_repo import SkillMatchRepository

    repo = SkillMatchRepository()
    was_on = queue_type in repo.everyone_queues()
    admin_id, admin_name = _get_admin_info()
    repo.set_everyone(queue_type, data["on"], str(admin_id))
    label = _SKILL_EVERYONE_QUEUES[queue_type]
    AuditRepository().log_action(
        admin_id, admin_name, "web_skill_match_everyone",
        target_id=queue_type,
        previous_state={"on": was_on}, new_state={"on": data["on"]},
        details=f"Skill matching for everyone in {label} turned {'on' if data['on'] else 'off'}",
    )
    return jsonify({"success": True, "queue": queue_type, "on": data["on"],
                    "skill_match_everyone": repo.everyone_queues()})


# Queue names as players see them, for the Queue Voice Choices tab
_QUEUE_LABELS = {
    "ranked": "Ranked",
    "testing": "Casual",
    "dragonlord": "Dragonlord Only",
    "points": "Omens",
    "rumble": "Rumble",
    "precon": "Precon",
}


@admin_bp.route("/admin/queue-voice-choices", methods=["GET"])
@require_admin
def queue_voice_choices_summary():
    """Voice boxes ticked on each queue join over the last ``days`` (0 = all time; admin only).

    The bot logs one row per join (queue_voice_joins in match_records.db). One
    box ticked counts for that option only; both ticked counts for both.
    """
    days = max(0, request.args.get("days", 30, type=int))
    since = (datetime.now() - timedelta(days=days)).isoformat() if days else ""
    conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
    try:
        rows = conn.execute(
            "SELECT user_id, queue_type, voice, no_voice, joined_at FROM queue_voice_joins "
            "WHERE joined_at >= ?",
            (since,),
        ).fetchall()
        first = conn.execute("SELECT MIN(joined_at) FROM queue_voice_joins").fetchone()[0]
    except sqlite3.OperationalError:
        rows, first = [], None  # nobody has joined since the log was added
    finally:
        conn.close()

    def tally(subset):
        voice = sum(1 for r in subset if r[2])
        no_voice = sum(1 for r in subset if r[3])
        both = sum(1 for r in subset if r[2] and r[3])
        return {
            "joins": len(subset),
            "players": len({r[0] for r in subset}),
            "voice": voice,
            "no_voice": no_voice,
            "voice_only": voice - both,
            "no_voice_only": no_voice - both,
            "both": both,
        }

    by_queue = {}
    for r in rows:
        by_queue.setdefault(r[1], []).append(r)
    queues = [
        {"queue_type": q, "label": _QUEUE_LABELS.get(q, q.capitalize()), **tally(subset)}
        for q, subset in by_queue.items()
    ]
    queues.sort(key=lambda q: -q["joins"])
    return jsonify({
        "success": True,
        "days": days,
        "logging_since": _with_server_zone(first),
        **tally(rows),
        "queues": queues,
    })


@admin_bp.route("/admin/queue-wait-times", methods=["GET"])
@require_admin
def queue_wait_times_summary():
    """How long players wait in each queue before a game (admin only).

    ``days`` (0 = all time, default 30), ``queue`` (one queue type, or all),
    ``tz`` (viewer's minutes east of UTC, for hour of day and days). Read from
    the bot's queue_waits log; counts start from when the bot began logging.
    """
    from services.queue_waits import queue_wait_summary

    days = max(0, request.args.get("days", 30, type=int))
    queue = (request.args.get("queue") or "").strip().lower() or None
    tz = request.args.get("tz", 0, type=int)
    return jsonify({"success": True, **queue_wait_summary(days=days, queue=queue, tz_offset_minutes=tz)})


def _with_server_zone(stamp):
    """Naive server-local ISO timestamp -> ISO with the server's UTC offset."""
    if not stamp:
        return stamp
    try:
        parsed = datetime.fromisoformat(str(stamp))
    except ValueError:
        return stamp
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()  # naive = server local time
    return parsed.isoformat()


@admin_bp.route("/admin/api-usage", methods=["GET"])
@require_admin
def api_usage_summary():
    """Open API calls (Staples, match history, player search) over the last ``days`` (admin only)."""
    from services import api_usage

    days = min(max(1, request.args.get("days", 7, type=int)), api_usage.RETENTION_DAYS)
    return jsonify(api_usage.summary(days))


@admin_bp.route("/admin/mcp-usage", methods=["GET"])
@require_admin
def mcp_usage_summary():
    """AI app (MCP server) tool calls over the last ``days``: per day, per tool, public vs signed in (admin only)."""
    from mcp_server import usage as mcp_usage

    days = min(max(1, request.args.get("days", 7, type=int)), mcp_usage.RETENTION_DAYS)
    return jsonify(mcp_usage.summary(days))


@admin_bp.route("/admin/mcp-usage/players", methods=["GET"])
@require_admin
def mcp_usage_players():
    """Who used the signed-in AI app connector over the last ``days`` (optionally one ``tool``), admin only.

    The usage log keeps only a one-way code per player; names come from matching that code
    against the logins that signed in to an AI app (services/mcp_oauth).
    """
    from mcp_server import usage as mcp_usage
    from routes.api.mcp_account import _display_name
    from services import mcp_oauth
    from services.summit_player_numbers import bot_player_id

    days = min(max(1, request.args.get("days", 7, type=int)), mcp_usage.RETENTION_DAYS)
    tool = (request.args.get("tool") or "").strip()[:64] or None
    rows = mcp_usage.player_calls(days, tool=tool)

    known = {}
    try:
        for user_id, info in mcp_oauth.signed_in_users().items():
            pid = bot_player_id(user_id)
            entry = known.setdefault(mcp_usage.caller_key(player_id=pid),
                                     {"player_id": pid, "apps": [], "last_sign_in": 0})
            entry["apps"] += [a for a in info["apps"] if a not in entry["apps"]]
            entry["last_sign_in"] = max(entry["last_sign_in"], info["last_sign_in"])
    except Exception:
        logger.warning("Could not read AI app sign-ins", exc_info=True)

    names = {}
    players = []
    for row in rows:
        who = known.get(row.pop("caller"))
        pid = who["player_id"] if who else None
        if pid and pid not in names:
            names[pid] = _display_name(pid)
        players.append({
            **row,
            "player_id": pid,
            "name": names.get(pid) if pid else None,
            "profile": f"/player/{pid}" if pid else None,
            "apps": who["apps"] if who else [],
        })
    return jsonify({"days": days, "tool": tool, "players": players})


@admin_bp.route("/admin/data-exports", methods=["GET"])
@require_admin
def data_exports_summary():
    """Who downloaded their "Export my data" zip, when, and how big (admin only).

    Reads the self_data_export / self_data_export_failed audit log rows that
    the player export route writes. ``days`` sets the tile window (default 30).
    """
    import json as _json

    days = min(max(1, request.args.get("days", 30, type=int)), 3650)
    limit = min(max(1, request.args.get("limit", 100, type=int)), 500)
    since = (datetime.now() - timedelta(days=days)).isoformat()

    conn = AuditRepository()._get_connection()  # same database the export logs to
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """SELECT timestamp, admin_id AS user_id, admin_name, action, new_state
               FROM admin_audit_log
               WHERE action IN ('self_data_export', 'self_data_export_failed')
               ORDER BY timestamp DESC""",
        ).fetchall()
    except sqlite3.OperationalError:
        rows = []  # audit table not created yet
    finally:
        conn.close()

    resolve_name = _player_name_resolver()
    entries = []
    for r in rows:
        stats = {}
        if r["new_state"]:
            try:
                stats = _json.loads(r["new_state"]) or {}
            except (ValueError, TypeError):
                stats = {}
        entries.append({
            "user_id": str(r["user_id"]),  # 18-digit ids lose precision as JSON numbers
            "name": resolve_name(str(r["user_id"]), r["admin_name"]),
            "timestamp": r["timestamp"],
            # Audit rows store naive server-local time; send it with the
            # server's offset so every viewer's browser shows its own time.
            "at": _with_server_zone(r["timestamp"]),
            "ok": r["action"] == "self_data_export",
            "bytes": stats.get("bytes"),
            "matches": stats.get("matches"),
            "sections": stats.get("sections") or [],
        })

    recent = [e for e in entries if (e["timestamp"] or "") >= since]
    ok_recent = [e for e in recent if e["ok"]]
    per_player: dict[str, dict] = {}
    for e in ok_recent:
        p = per_player.setdefault(e["user_id"], {"user_id": e["user_id"], "name": e["name"], "downloads": 0, "bytes": 0})
        p["downloads"] += 1
        p["bytes"] += e["bytes"] or 0

    return jsonify({
        "success": True,
        "days": days,
        "summary": {
            "downloads": len(ok_recent),
            "players": len(per_player),
            "bytes": sum(e["bytes"] or 0 for e in ok_recent),
            "failed": len(recent) - len(ok_recent),
            "all_time_downloads": sum(1 for e in entries if e["ok"]),
        },
        "top_players": sorted(per_player.values(), key=lambda p: (-p["downloads"], -p["bytes"]))[:10],
        "entries": entries[:limit],
    }), 200


_VIEW_KIND_LABELS = {"profile": "Profiles", "article": "Articles", "deck_rec": "Deck Rec"}


@admin_bp.route("/admin/view-counts", methods=["GET"])
@require_admin
def view_counts():
    """Most viewed profiles, articles and deck rec pages (admin only).

    ?days=7|30|0 (0 = all time). A view is one visitor opening the page on one
    day. Articles' all-time numbers are the "reads" shown on the article,
    which go back further than the daily counts.
    """
    from repositories.articles import ArticleRepository
    from repositories.item_views import ItemViewsRepository

    try:
        days = int(request.args.get("days", 7))
    except ValueError:
        days = 7
    if days not in (0, 1, 7, 30, 90):
        days = 7
    limit = 25
    views = ItemViewsRepository()
    data = views.summary(days or None)

    # Articles: titles + links for approved ones; all time uses the reads column
    articles = {}
    try:
        conn = ArticleRepository()._conn()
        try:
            for row in conn.execute(
                "SELECT id, slug, title, author_name, view_count FROM articles WHERE status = 'approved'"
            ).fetchall():
                articles[str(row["id"])] = dict(row)
        finally:
            conn.close()
    except Exception as e:
        logger.warning("View counts: could not read articles: %s", e)
    art = data["article"]
    art["items"] = {k: v for k, v in art["items"].items() if k in articles}
    if not days:
        art["items"] = {aid: max(a["view_count"] or 0, art["items"].get(aid, 0))
                        for aid, a in articles.items() if (a["view_count"] or 0) or aid in art["items"]}
    art["views"] = sum(art["items"].values())

    def top_ids(kind):
        items = data[kind]["items"]
        return sorted(items, key=lambda i: (-items[i], i))[:limit]

    # Profiles: current display names
    profile_ids = top_ids("profile")
    names = EloRepository().get_display_names(profile_ids)
    names.update({k: v for k, v in UserProfileRepository().get_custom_display_names(profile_ids).items() if v})

    # Deck rec: seed names, else the name saved with the view
    deck_ids = top_ids("deck_rec")
    deck_names = views.labels("deck_rec", deck_ids)
    try:
        from routes.api.deck_recommendations import _load_seeds
        _repo, seeds = _load_seeds()
        wanted = set(deck_ids)
        for seed in seeds:
            if seed.deck_id in wanted and seed.deck_name:
                deck_names[seed.deck_id] = seed.deck_name
    except Exception as e:
        logger.warning("View counts: could not load deck rec names: %s", e)

    def row(kind, item_id):
        views_n = data[kind]["items"][item_id]
        if kind == "profile":
            return {"kind": kind, "id": item_id, "name": names.get(item_id) or f"Player {item_id}",
                    "url": f"/player/{item_id}", "views": views_n}
        if kind == "article":
            a = articles[item_id]
            return {"kind": kind, "id": item_id, "name": a["title"] or "Untitled",
                    "sub": a["author_name"] or "", "url": f"/articles/{a['slug']}",
                    "views": views_n, "reads": a["view_count"] or 0}
        return {"kind": kind, "id": item_id, "name": deck_names.get(item_id) or f"Deck {item_id}",
                "url": f"/deck-rec/{item_id}", "views": views_n}

    from services.view_targets import GENERIC_KINDS, describe

    described = {kind: describe(kind, top_ids(kind)) for kind in GENERIC_KINDS}

    def generic_row(kind, item_id):
        info = described[kind].get(item_id) or {"name": item_id, "url": "/"}
        return {"kind": kind, "id": item_id, "name": info["name"], "url": info["url"],
                "views": data[kind]["items"][item_id]}

    kinds = []
    overall = []
    for kind in ("profile", "article", "deck_rec", *GENERIC_KINDS):
        if kind in GENERIC_KINDS:
            rows = [generic_row(kind, i) for i in top_ids(kind)]
        else:
            rows = [row(kind, i) for i in top_ids(kind)]
        overall.extend(rows)
        kinds.append({
            "kind": kind,
            "label": _VIEW_KIND_LABELS.get(kind) or GENERIC_KINDS[kind],
            "views": data[kind]["views"],
            "visitors": data[kind]["visitors"],
            "pages": len(data[kind]["items"]),
            "since": data[kind]["since"],
            "rows": rows,
        })
    overall.sort(key=lambda r: (-r["views"], r["name"].lower()))
    return jsonify({"success": True, "days": days, "kinds": kinds, "top": overall[:15]})


@admin_bp.route("/admin/deck-builder-usage", methods=["GET"])
@require_admin
def deck_builder_usage():
    """Deck builder usage: visits, saved decks and builder actions (admin only).

    ?days=1|7|30|90|0 (0 = all time), ?admins=1 to count admins too.
    Counts only; no deck lists.
    """
    from services import builder_usage

    try:
        days = int(request.args.get("days", 7))
    except ValueError:
        days = 7
    if days not in (0, 1, 7, 30, 90):
        days = 7
    include_admins = request.args.get("admins") in ("1", "true")
    return jsonify(builder_usage.summary(days or None, include_admins=include_admins))


@admin_bp.route("/admin/year-review-stats", methods=["GET"])
@require_admin
def year_review_stats_summary():
    """Year in Review use: players who opened it, shares, notice closes, views per day (admin only).

    ?year=2026 (default: the live year, else the newest), ?admins=1 to count admins too.
    Counts only; no names and nothing from anyone's review.
    """
    from services import year_review_stats

    years = year_review_stats.years_with_data()
    try:
        year = int(request.args.get("year") or (years[0] if years else datetime.utcnow().year))
    except ValueError:
        return jsonify({"success": False, "error": "Unknown year"}), 400
    include_admins = request.args.get("admins") in ("1", "true")
    data = year_review_stats.summary(year, include_admins=include_admins)
    data["years"] = sorted({*years, year}, reverse=True)
    return jsonify(data)


@admin_bp.route("/admin/view-counts/backfill", methods=["POST"])
@require_admin
def view_counts_backfill():
    """Fill in views from before counting started, from the site's page tracking (admin only).

    {"write": false} previews what would be added; {"write": true} saves it.
    Running it again adds nothing new.
    """
    from services.view_backfill import backfill

    write = bool((request.get_json(silent=True) or {}).get("write"))
    try:
        result = backfill(write=write)
    except Exception as e:
        logger.exception("View count backfill failed")
        return jsonify({"success": False, "error": str(e)}), 500
    if write:
        try:
            AuditRepository().log_action(
                session.get("user_id"), session.get("username"), "view_counts_backfill",
                details=str({k: v["views"] for k, v in result["kinds"].items()}),
            )
        except Exception:
            pass
    return jsonify({"success": True, **result})
