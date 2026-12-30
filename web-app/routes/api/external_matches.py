"""External match reporting API routes."""

import logging
import re
import os
from datetime import datetime, timedelta

from flask import Blueprint, jsonify, request

from repositories.pairings import PairingRepository
from routes.api.matchmaking import relay_to_bot
from services.external_match import ExternalMatchService
from services.summit_player_numbers import UnknownPlayer, resolve_reported_player
from utils.api_auth import FOUR_CORES, PARTNER_NAMES, current_partner, require_reporting_api_key

logger = logging.getLogger(__name__)

external_matches_bp = Blueprint("external_matches", __name__)


@external_matches_bp.route("/report-external-match", methods=["POST"])
@require_reporting_api_key
def report_external_match():
    """Report one game (see _report_external_match), then count any damage to the weekly bounty boss."""
    response = _report_external_match()
    try:
        resp, status = response if isinstance(response, tuple) else (response, response.status_code)
        body = resp.get_json(silent=True) or {}
        if status == 200 and body.get("success") and not body.get("test"):
            _record_bounty_hit(request.get_json(silent=True) or {})
    except Exception as e:  # the bounty must never break a game report
        logger.warning("Bounty hit not recorded: %s", e)
    return response


def _entry_for(data: dict, player_id: str) -> dict:
    for key in ("players", "played_cards", "playedCards"):
        for entry in data.get(key) or []:
            if isinstance(entry, dict) and any(str(entry.get(k) or "").strip() == player_id for k in _PLAYER_ID_KEYS):
                return entry
    return {}


def _record_bounty_hit(data: dict) -> None:
    """Save the exact life the boss Avatar lost, when the partner sent it.

    Per player (in ``players``): ``avatar`` (or ``avatar_name``) and
    ``avatar_damage_taken`` (life their Avatar lost this game), or
    ``life_remaining`` (we take 20 minus it). ``winner_avatar`` /
    ``loser_avatar`` at the top level also name the Avatars. Games without
    these still count from match history (20 for a boss loss).
    """
    from services import guild_boss
    from utils.api_auth import current_partner
    ids = {}
    for side in ("winner", "loser"):
        try:
            ids[side] = resolve_reported_player(data[f"{side}_id"])
        except Exception:
            return
    key = str(data.get("replay_url") or data.get("replayUrl") or data.get("game_id") or data.get("gameId")
              or data.get("pairing_id") or data.get("pairingId") or "").strip()
    for side, other in (("winner", "loser"), ("loser", "winner")):
        entry = _entry_for(data, ids[side])
        avatar = entry.get("avatar") or entry.get("avatar_name") or data.get(f"{side}_avatar")
        damage = entry.get("avatar_damage_taken")
        if damage is None and entry.get("life_remaining") is not None:
            try:
                damage = guild_boss.FULL_LIFE - int(entry["life_remaining"])
            except (TypeError, ValueError):
                damage = None
        if avatar and damage is not None:
            guild_boss.record_hit(ids[side], ids[other], str(avatar), damage, key, current_partner())


def _report_external_match():
    """
    API endpoint for external applications to report match results.
    Requires API key authentication.

    If the two players have a Summit queue pairing (or the payload names one
    via ``pairing_id``), the result is forwarded to the Discord bot and
    recorded exactly like a bot-reported match: it lands in match_records,
    ELO is applied, the pairing is closed, and the match card is retired.
    The response then includes ``pipeline: "bot"`` and the bot's ``match_id``.

    Results that don't belong to a Summit pairing are stored in the
    external_matches table (no ELO) with ``pipeline: "external"``.

    Four Cores calls this with its own key. Its ``source: "Four Cores
    Ranked"`` games take the same 24-hour ranked path as standalone PSO
    Ranked games; it never completes Summit queue or bracket tables (those
    are opened on PSO) and can't correct recorded results.
    """
    try:
        data = request.get_json(silent=True)
        if not data or not isinstance(data, dict):
            return jsonify({"error": "Request body must be JSON", "success": False}), 400
        partner = current_partner()
        four_cores = partner == FOUR_CORES

        # A correction of a result Summit already recorded, sent here instead
        # of /api/partner/correct-match: correct the recorded match (same as
        # !correct_match), never file it as a new external match.
        from routes.api.partner_match_corrections import is_correction_request, queue_partner_correction
        if is_correction_request(data):
            if four_cores:
                return jsonify({
                    "error": "Corrections can't be sent with this key; ask a Summit admin to correct the match",
                    "success": False,
                }), 403
            body, status = queue_partner_correction(data, allow_recent_fallback=True)
            return jsonify(body), status

        # PSO event tables (pairing id "pso-event-...") have no Summit pairing;
        # they are recorded as Limited Elo games. Deck links are optional there.
        event_pairing = _event_pairing_id(data)

        # Validate required fields
        required = ["winner_id", "loser_id", "winner_deck_url", "loser_deck_url", "source"]
        if event_pairing:
            required = ["winner_id", "loser_id", "source"]
        missing = [f for f in required if f not in data]
        if missing:
            return jsonify({
                "error": f"Missing required fields: {', '.join(missing)}",
                "success": False,
            }), 400

        # Players may be named by Discord id, Summit player number (Google
        # logins), google_<id> or verified email; all become bot-table ids.
        try:
            winner_id = resolve_reported_player(data["winner_id"])
            loser_id = resolve_reported_player(data["loser_id"])
        except UnknownPlayer as e:
            return jsonify({"error": str(e), "code": "UNKNOWN_PLAYER", "success": False}), 404
        _resolve_player_entries(data, {
            str(data["winner_id"]).strip(): winner_id,
            str(data["loser_id"]).strip(): loser_id,
        })

        if winner_id == loser_id:
            return jsonify({
                "error": "winner_id and loser_id must be different",
                "success": False,
            }), 400

        winner_deck_url = str(data.get("winner_deck_url") or "").strip()
        loser_deck_url = str(data.get("loser_deck_url") or "").strip()
        source = str(data["source"]).strip()

        if not source:
            return jsonify({"error": "source cannot be empty", "success": False}), 400
        # Each partner files ranked games only under its own platform's name.
        if four_cores and source == PSO_RANKED:
            return jsonify({
                "error": f'Use source "{FOUR_CORES_RANKED}" for ranked games played on Four Cores',
                "success": False,
            }), 403

        # Optional fields
        winner_name = str(data["winner_name"]).strip() if data.get("winner_name") else None
        loser_name = str(data["loser_name"]).strip() if data.get("loser_name") else None
        match_comment = str(data["match_comment"]).strip() if data.get("match_comment") else None

        winner_went_first = None
        if data.get("winner_went_first") is not None:
            if not isinstance(data["winner_went_first"], bool):
                return jsonify({
                    "error": "winner_went_first must be a boolean",
                    "success": False,
                }), 400
            winner_went_first = "y" if data["winner_went_first"] else "n"

        match_time = None
        if data.get("match_time") is not None:
            match_time = int(data["match_time"])
            # Game length in seconds; anything over a day (e.g. a timestamp
            # sent by mistake) is dropped rather than shown as 29928638m.
            if match_time < 0 or match_time > MAX_MATCH_SECONDS:
                match_time = None

        # "test": true checks the whole report and answers what would happen,
        # saving nothing and messaging nobody (Four Cores only).
        test_mode = data.get("test", False)
        if not isinstance(test_mode, bool):
            return jsonify({"error": "test must be a boolean", "success": False}), 400
        if test_mode and not four_cores:
            return jsonify({"error": "test is only available with the Four Cores key", "success": False}), 400

        # Four Cores names its own game id (or its replay link stands in for
        # one) and may name each player's avatar.
        game_id = winner_avatar = loser_avatar = None
        if four_cores:
            game_id, error = _four_cores_game_id(data)
            if error:
                return jsonify({"error": error, "success": False}), 400
            try:
                winner_avatar = _reported_avatar(data, "winner_avatar")
                loser_avatar = _reported_avatar(data, "loser_avatar")
            except ValueError as e:
                return jsonify({"error": str(e), "code": "UNKNOWN_AVATAR", "success": False}), 400

        # Bracket (top cut) games never move ELO and must never reach a
        # ranked pipeline. They are recognised by the pairing id we gave the
        # table, or - when the report carries no pairing id - by the two
        # players having an open bracket table. The players settle the game
        # on the bracket page, which logs it to their history as top cut.
        if four_cores:
            conflict = _four_cores_table_conflict(data, winner_id, loser_id)
            if conflict is not None:
                return conflict
        if event_pairing:
            return _record_event_game(
                event_pairing, data, winner_id, loser_id,
                winner_name, loser_name, winner_deck_url, loser_deck_url,
                winner_went_first, match_time, source,
            )
        bracket_ack = None if four_cores else _acknowledge_bracket_pairing(data, winner_id, loser_id)
        if bracket_ack is not None:
            return bracket_ack

        # Summit-queued games go through the bot pipeline, same as a
        # Discord Report-button match. Resolve this before the standalone
        # PSO Ranked pipeline so an explicitly identified Summit pairing is
        # completed instead of leaving its pairing active.
        pairing = None if four_cores else _resolve_summit_pairing(data, winner_id, loser_id)
        if pairing is not None:
            return _record_via_bot(pairing, data, winner_id, loser_id, source)

        # An explicit pairing is authoritative. Never silently turn a stale,
        # mistyped, or player-mismatched pairing callback into an unrelated
        # external match, since PSO would consider that a successful report.
        if data.get("pairing_id") is not None or data.get("pairingId") is not None:
            return jsonify({
                "error": "Summit pairing was not found or does not match these players",
                "success": False,
            }), 400

        # A report of a game Summit already recorded (same replay link) is a
        # repeat: answer with the recorded match instead of filing it again as
        # an external match. If it names the other player as winner, it is a
        # correction of that match.
        repeat = _already_recorded(data, winner_id, loser_id, allow_correction=not four_cores)
        if repeat is not None:
            return repeat

        # Standalone PSO Ranked games always go through the ranked pipeline as
        # pending confirmations (24h auto-confirm with ELO).
        ranked_source = FOUR_CORES_RANKED if four_cores else PSO_RANKED
        if test_mode:
            return _test_answer(
                source, ranked_source, winner_id, loser_id, winner_name, loser_name,
                game_id, winner_avatar, loser_avatar,
            )
        if source == ranked_source:
            players = data.get("players") or data.get("played_cards") or data.get("playedCards")
            return _record_pso_ranked(
                data, winner_id, loser_id,
                winner_name, loser_name,
                winner_deck_url, loser_deck_url,
                winner_went_first, match_time, match_comment,
                players=players,
                source=ranked_source,
                game_id=game_id,
                winner_avatar=winner_avatar,
                loser_avatar=loser_avatar,
            )

        # No Summit pairing: keep it as a stats-only external match.
        service = ExternalMatchService()
        result = service.report_match(
            winner_id=winner_id,
            loser_id=loser_id,
            winner_deck_url=winner_deck_url,
            loser_deck_url=loser_deck_url,
            source=source,
            winner_name=winner_name,
            loser_name=loser_name,
            winner_went_first=winner_went_first,
            match_time=match_time,
            match_comment=match_comment,
        )

        return jsonify({
            "success": True,
            "message": "External match recorded successfully",
            "pipeline": "external",
            **result,
        })

    except ValueError as e:
        return jsonify({"error": f"Invalid data: {str(e)}", "success": False}), 400
    except Exception as e:
        logger.error(f"Error recording external match: {e}", exc_info=True)
        return jsonify({"error": "Internal server error", "success": False}), 500


MAX_MATCH_SECONDS = 24 * 60 * 60

PSO_RANKED = "PSO Ranked"
FOUR_CORES_RANKED = "Four Cores Ranked"

_PLAYER_ID_KEYS = ("player_id", "discord_id", "playerId", "discordId")


def _resolve_player_entries(data: dict, resolved: dict):
    """Point the played-cards entries at the same ids as winner_id/loser_id.

    A report that names a player by email or google_<id> may do the same in
    its ``players`` list; the cards must land under the id the game is
    recorded with, or they never show on the player's stats.
    """
    for key in ("players", "played_cards", "playedCards"):
        entries = data.get(key)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            for id_key in _PLAYER_ID_KEYS:
                raw = entry.get(id_key)
                if raw is not None and str(raw).strip() in resolved:
                    entry[id_key] = resolved[str(raw).strip()]


def _already_recorded(data: dict, winner_id: str, loser_id: str, *, allow_correction: bool = True):
    """The response for a report of a game already in match history, or None."""
    from repositories.mod_record_repo import ModRequestsRepository
    from routes.api.partner_match_corrections import queue_partner_correction
    from utils.match_tables import live_matches

    replay_url = str(data.get("replay_url") or data.get("replayUrl") or "").strip()
    if not replay_url:
        return None
    found = [
        m for m in ModRequestsRepository().find_match(live_matches(), replay_url=replay_url)
        if {m["winner_id"], m["loser_id"]} == {winner_id, loser_id}
    ]
    if not found:
        return None
    match = found[0]
    if match["winner_id"] != winner_id and not allow_correction:
        return jsonify({
            "success": False,
            "match_id": match["id"],
            "error": "This game is already recorded with the other player as winner; "
                     "ask a Summit admin to correct it",
        }), 409
    if match["winner_id"] != winner_id:
        logger.info("Report for recorded match #%s names the other winner; treating it as a correction", match["id"])
        body, status = queue_partner_correction({**data, "match_id": match["id"], "pairing_id": None})
        return jsonify(body), status
    logger.info("Report for already-recorded match #%s ignored (same result)", match["id"])
    return jsonify({
        "success": True,
        "duplicate": True,
        "pipeline": "bot",
        "match_id": match["id"],
        "message": "Match already recorded",
    }), 200


def _record_pso_ranked(
    data: dict,
    winner_id: str,
    loser_id: str,
    winner_name: str | None,
    loser_name: str | None,
    winner_deck_url: str,
    loser_deck_url: str,
    winner_went_first: str | None,
    match_time: int | None,
    match_comment: str | None,
    players: list | None = None,
    source: str = PSO_RANKED,
    game_id: str | None = None,
    winner_avatar: str | None = None,
    loser_avatar: str | None = None,
):
    """Create a pending ranked confirmation for a PSO (or Four Cores) reported match."""
    from services.match_confirmation import MatchConfirmationService, ReportedGameConflict

    # Extract per-player deck URLs from the players array (mirrors bot logic
    # in summit_result_reporting.py lines 366-377).
    if players:
        for p in players:
            pid = str(
                p.get("player_id") or p.get("discord_id")
                or p.get("playerId") or p.get("discordId") or ""
            )
            url = p.get("deck_url") or p.get("deckUrl") or ""
            if pid and url:
                if pid == winner_id:
                    winner_deck_url = winner_deck_url or url
                elif pid == loser_id:
                    loser_deck_url = loser_deck_url or url

    try:
        service = MatchConfirmationService()
        result = service.create_pso_match_report(
            winner_id=winner_id,
            loser_id=loser_id,
            winner_deck_url=winner_deck_url,
            loser_deck_url=loser_deck_url,
            winner_name=winner_name,
            loser_name=loser_name,
            winner_went_first=winner_went_first,
            match_time=match_time,
            match_comment=match_comment or "",
            players=players,
            source=source,
            external_game_id=game_id,
            winner_avatar=winner_avatar,
            loser_avatar=loser_avatar,
        )
        if result.get("duplicate"):
            # Already reported: the players were told the first time
            return jsonify(result)

        platform = PARTNER_NAMES[FOUR_CORES] if source == FOUR_CORES_RANKED else PARTNER_NAMES["pso"]

        # Send web notifications to both players
        _notify_pso_match_players(winner_id, loser_id, result, source=source, platform=platform)

        # Send Discord DM to the loser with confirm/dispute buttons
        _notify_pso_loser_discord(
            loser_id, result,
            winner_deck_url=winner_deck_url,
            loser_deck_url=loser_deck_url,
            source=source,
            platform=platform,
        )

        return jsonify(result)

    except ReportedGameConflict as e:
        return jsonify({
            "success": False,
            "error": str(e),
            "confirmation_id": e.confirmation["id"],
            "pipeline": "four_cores_ranked" if source == FOUR_CORES_RANKED else "pso_ranked",
        }), 409
    except RuntimeError as e:
        return jsonify({"success": False, "error": str(e), "pipeline": "pso_ranked"}), 409
    except ValueError as e:
        return jsonify({"success": False, "error": str(e), "pipeline": "pso_ranked"}), 400


MAX_GAME_ID_LENGTH = 200


def _four_cores_game_id(data: dict) -> tuple[str | None, str | None]:
    """(game id, error): Four Cores' own game id, else its replay link."""
    raw = data.get("game_id", data.get("gameId"))
    if raw is None or raw == "":
        replay = str(data.get("replay_url") or data.get("replayUrl") or "").strip()
        return (replay[:MAX_GAME_ID_LENGTH] or None), None
    if isinstance(raw, bool) or not isinstance(raw, (str, int)):
        return None, "game_id must be a string"
    game_id = str(raw).strip()
    if not game_id:
        return None, None
    if len(game_id) > MAX_GAME_ID_LENGTH:
        return None, f"game_id is too long (at most {MAX_GAME_ID_LENGTH} characters)"
    return game_id, None


def _reported_avatar(data: dict, key: str) -> str | None:
    """The official spelling of an avatar the report names, None when left out.

    Raises ValueError for a name that isn't an avatar, so a typo can never
    start a new ladder entry under a misspelt name.
    """
    raw = data.get(key)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    if not isinstance(raw, str):
        raise ValueError(f"{key} must be a string")
    from services.event_avatar_badges import KNOWN_AVATARS, _avatar_key, avatar_names

    try:
        names = avatar_names()
    except Exception:
        logger.exception("Could not read the avatar list; using the built-in one")
        names = list(KNOWN_AVATARS)
    wanted = _avatar_key(raw)
    for name in names:
        if _avatar_key(name) == wanted:
            return name
    raise ValueError(f"{key}: no avatar named '{raw.strip()}'")


def _test_answer(source, ranked_source, winner_id, loser_id, winner_name, loser_name,
                 game_id, winner_avatar, loser_avatar):
    """What a Four Cores report would do, with nothing saved and nobody messaged."""
    from repositories.match_confirmation import MatchConfirmationRepository
    from services.match_confirmation import (
        MatchConfirmationService, ReportedGameConflict, reported_game_answer,
    )

    service = MatchConfirmationService()
    if source == ranked_source:
        repo = MatchConfirmationRepository()
        if game_id:
            existing = repo.find_by_external_game(source, game_id)
            if existing:
                try:
                    return jsonify({**reported_game_answer(existing, winner_id, loser_id), "test": True})
                except ReportedGameConflict as e:
                    return jsonify({
                        "success": False, "test": True, "error": str(e),
                        "confirmation_id": existing["id"], "pipeline": "four_cores_ranked",
                    }), 409
        elif repo.check_duplicate_pending(winner_id, loser_id):
            return jsonify({
                "success": False, "test": True, "pipeline": "four_cores_ranked",
                "error": "There is already a pending match report between these players.",
            }), 409
        pipeline = "four_cores_ranked"
        message = "Test only: this ranked report is valid. Nothing was saved and nobody was messaged."
    else:
        pipeline = "external"
        message = "Test only: this unrated game is valid. Nothing was saved."
    return jsonify({
        "success": True,
        "test": True,
        "saved": False,
        "pipeline": pipeline,
        "game_id": game_id,
        "winner": {
            "user_id": winner_id,
            "display_name": winner_name or service._get_display_name_for_user(winner_id),
            "avatar": winner_avatar,
        },
        "loser": {
            "user_id": loser_id,
            "display_name": loser_name or service._get_display_name_for_user(loser_id),
            "avatar": loser_avatar,
        },
        "message": message,
    })


# ── what became of a report ─────────────────────────────────────────────

_PARTNER_RANKED_SOURCE = {FOUR_CORES: FOUR_CORES_RANKED, "pso": PSO_RANKED}


def _report_status(confirmation: dict) -> dict:
    match_id = confirmation.get("match_id")
    return {
        "confirmation_id": confirmation["id"],
        "game_id": confirmation.get("external_game_id"),
        "status": confirmation["status"],
        "recorded": bool(match_id),
        "match_id": int(match_id) if str(match_id or "").isdigit() else match_id,
        "winner_id": confirmation["winner_discord_id"],
        "loser_id": confirmation["loser_discord_id"],
        "winner_avatar": confirmation.get("winner_avatar"),
        "loser_avatar": confirmation.get("loser_avatar"),
        "reported_at": confirmation["created_at"],
        "expires_at": confirmation["expires_at"],
        "decided_at": confirmation.get("confirmed_at"),
    }


def _own_report(confirmation: dict | None) -> dict | None:
    """The report if the calling partner sent it (each sees only its own)."""
    source = _PARTNER_RANKED_SOURCE.get(current_partner())
    if confirmation and source and confirmation.get("source") == source:
        return confirmation
    return None


@external_matches_bp.route("/partner/match-report/<int:confirmation_id>", methods=["GET"])
@require_reporting_api_key
def partner_match_report_status(confirmation_id):
    """GET /api/partner/match-report/<confirmation_id>

    What became of a ranked report: pending, confirmed, auto_confirmed or
    disputed, and the Summit match id once it is on the ladder. A partner
    only sees the reports it sent.
    """
    from repositories.match_confirmation import MatchConfirmationRepository

    confirmation = _own_report(MatchConfirmationRepository().get_confirmation_by_id(confirmation_id))
    if confirmation is None:
        return jsonify({"success": False, "error": "Report not found"}), 404
    return jsonify({"success": True, **_report_status(confirmation)})


@external_matches_bp.route("/partner/match-report", methods=["GET"])
@require_reporting_api_key
def partner_match_report_by_game():
    """GET /api/partner/match-report?game_id=<your game id>

    The same answer looked up by the platform's own game id (or the replay
    link it sent when it had no game id).
    """
    from repositories.match_confirmation import MatchConfirmationRepository

    game_id = str(request.args.get("game_id") or "").strip()
    if not game_id:
        return jsonify({"success": False, "error": "game_id is required"}), 400
    source = _PARTNER_RANKED_SOURCE.get(current_partner())
    confirmation = MatchConfirmationRepository().find_by_external_game(source, game_id) if source else None
    if confirmation is None:
        return jsonify({"success": False, "error": "Report not found"}), 404
    return jsonify({"success": True, **_report_status(confirmation)})


def _notify_pso_match_players(winner_id: str, loser_id: str, result: dict, *,
                              source: str = PSO_RANKED, platform: str = "Play Sorcery Online"):
    """Send web notifications to both players about the PSO match report."""
    try:
        from repositories.store import StoreRepository
        store_repo = StoreRepository()

        winner_name = result["winner"]["display_name"]
        loser_name = result["loser"]["display_name"]
        confirmation_id = result["confirmation_id"]
        # A Google login reads its notifications under its google_<id>
        from services.summit_player_numbers import google_for_number
        winner_account = google_for_number(winner_id) or winner_id
        loser_account = google_for_number(loser_id) or loser_id

        store_repo.create_web_notification(
            user_id=winner_account,
            ntype="pso_match_pending",
            title=f"{source} Match Reported",
            body=(
                f"A ranked win against {loser_name} was reported by {platform}. "
                f"It will auto-confirm in 24h. Dispute on your profile if incorrect."
            ),
        )

        store_repo.create_web_notification(
            user_id=loser_account,
            ntype="pso_match_pending",
            title=f"{source} Match Reported",
            body=(
                f"A ranked loss against {winner_name} was reported by {platform}. "
                f"It will auto-confirm in 24h. Dispute on your profile if incorrect."
            ),
        )

        logger.info(
            f"Sent PSO match notifications: confirmation={confirmation_id}, "
            f"winner={winner_id}, loser={loser_id}"
        )
    except Exception as e:
        logger.error(f"Failed to send PSO match notifications: {e}", exc_info=True)


def _notify_pso_loser_discord(loser_id: str, result: dict, *, winner_deck_url: str, loser_deck_url: str,
                              source: str = PSO_RANKED, platform: str = "Play Sorcery Online"):
    """Call the bot's loopback API to send a Discord DM to the loser with confirm/dispute buttons."""
    try:
        body, status = relay_to_bot(
            "POST",
            "/pso-match-notify",
            {
                "loser_discord_id": loser_id,
                "winner_name": result["winner"]["display_name"],
                "loser_name": result["loser"]["display_name"],
                "confirmation_id": result["confirmation_id"],
                # Four Cores DMs carry no deck links (ranked decks stay private);
                # PSO's DM is unchanged.
                "winner_deck_url": "" if source == FOUR_CORES_RANKED else winner_deck_url,
                "loser_deck_url": "" if source == FOUR_CORES_RANKED else loser_deck_url,
                "expires_at": result.get("expires_at"),
                "source": source,
                "platform": platform,
                "winner_avatar": result.get("winner_avatar"),
                "loser_avatar": result.get("loser_avatar"),
            },
            unavailable_body={"sent": False, "reason": "bot_unavailable"},
        )
        if body.get("sent"):
            logger.info(f"Discord DM sent to loser {loser_id} for confirmation {result['confirmation_id']}")
        else:
            logger.warning(f"Discord DM not sent to loser {loser_id}: {body.get('reason', 'unknown')}")
    except Exception as e:
        logger.error(f"Failed to send Discord DM to loser {loser_id}: {e}", exc_info=True)


EVENT_PAIRING_PREFIX = "pso-event-"


def _event_pairing_id(data: dict) -> str | None:
    """The PSO event pairing id ("pso-event-...") this report names, or None."""
    for key in ("pairing_id", "pairingId"):
        value = data.get(key)
        if isinstance(value, str) and value.strip().startswith(EVENT_PAIRING_PREFIX):
            return value.strip()
    return None


def _record_event_game(
    pairing_id: str,
    data: dict,
    winner_id: str,
    loser_id: str,
    winner_name: str | None,
    loser_name: str | None,
    winner_deck_url: str,
    loser_deck_url: str,
    winner_went_first: str | None,
    match_time: int | None,
    source: str,
):
    """Record a PSO event table result as a Limited Elo game.

    PSO creates event tables itself, so Summit has no pairing for them. The
    bot records each one like !admin_limited_elo_report: Limited Elo moves,
    no league run is touched. A repeat of the same pairing id is answered
    as already recorded.
    """
    if len(pairing_id) > 200:
        return jsonify({"error": "pairing_id is too long", "success": False}), 400
    replay_url = str(data.get("replay_url") or data.get("replayUrl") or "").strip()
    payload = {
        "pairing_id": pairing_id,
        "winner_id": winner_id,
        "loser_id": loser_id,
        "winner_name": winner_name,
        "loser_name": loser_name,
        "winner_deck_url": winner_deck_url,
        "loser_deck_url": loser_deck_url,
        "match_time": match_time or 0,
        "replay_url": replay_url or None,
    }
    if winner_went_first is not None:
        payload["winner_went_first"] = winner_went_first == "y"

    body, status = relay_to_bot(
        "POST",
        "/event-results",
        payload,
        unavailable_body={
            "success": False,
            "error": "Summit bot is unavailable; retry later",
            "pipeline": "event",
        },
        timeout=float(os.getenv("MATCH_REPORT_BOT_API_TIMEOUT", "30")),
    )
    if status >= 400:
        logger.warning("Bot rejected PSO event result %s (status %s): %s", pairing_id, status, body)
        if "error" not in body:
            body = {"error": "Summit bot rejected the result", **body}
        return jsonify({"success": False, "pipeline": "event", "pairing_id": pairing_id, **body}), status

    duplicate = bool(body.get("duplicate"))
    if duplicate and (
        str(body.get("winner_id")) != winner_id or str(body.get("loser_id")) != loser_id
    ):
        return jsonify({
            "success": False,
            "duplicate": True,
            "pipeline": "event",
            "pairing_id": pairing_id,
            "match_id": body.get("match_id"),
            "error": "This event game is already recorded with a different result; "
                     "ask a Summit admin to correct it",
        }), 409

    logger.info(
        "PSO event result %s: recorded=%s duplicate=%s match_id=%s",
        pairing_id, body.get("recorded"), duplicate, body.get("match_id"),
    )
    return jsonify({
        "success": True,
        "message": (
            "Match already recorded for this pairing"
            if duplicate else "Event match recorded as a Limited game"
        ),
        "pipeline": "event",
        "queue_type": "limited",
        "pairing_id": pairing_id,
        "winner_id": winner_id,
        "loser_id": loser_id,
        "source": source,
        "recorded": bool(body.get("recorded")),
        "duplicate": duplicate,
        "match_id": body.get("match_id"),
    })


BRACKET_PAIRING = re.compile(r"bracket-(\d+)-m(\d+)")
_PAIRING_KEYS = ("pairing_id", "pairingId", "match_id", "matchId", "table_id", "tableId")
# How long after a bracket game is settled a late table report still belongs to it.
BRACKET_REPORT_WINDOW = timedelta(hours=48)


def _acknowledge_bracket_pairing(data: dict, winner_id: str, loser_id: str):
    """Answer a report for a bracket table, or None when it is not one.

    The winner is filed on the bracket as a report the players confirm,
    and nothing is rated. Returning 200 keeps the integration healthy
    instead of leaving PSO retrying.
    """
    from repositories.brackets import BracketRepository

    pairing_id = ""
    found = None
    for key in _PAIRING_KEYS:
        value = str(data.get(key) or "")
        found = BRACKET_PAIRING.search(value)
        if found:
            pairing_id = value
            break
    explicit_pairing = any(data.get(k) is not None for k in ("pairing_id", "pairingId"))

    try:
        repo = BracketRepository()
        if found:
            bracket_id, match_no = int(found.group(1)), int(found.group(2))
            bracket = repo.get_bracket(bracket_id=bracket_id)
            bracket_match = repo.get_match(bracket_id, match_no) if bracket else None
            if not bracket_match:
                return None
        elif explicit_pairing:
            # A Summit queue pairing; that pipeline decides.
            return None
        else:
            since = (datetime.now() - BRACKET_REPORT_WINDOW).isoformat()
            bracket_match = repo.find_table_match(winner_id, loser_id, since)
            if not bracket_match:
                return None
            bracket = repo.get_bracket(bracket_id=bracket_match["bracket_id"])
            match_no = bracket_match["match_no"]
            pairing_id = f"bracket-{bracket_match['bracket_id']}-m{match_no}"
    except Exception as e:
        logger.error("Could not look up bracket pairing %s: %s", pairing_id or "(by players)", e)
        return None

    players = {
        str(bracket_match["p1_user_id"] or ""),
        str(bracket_match["p2_user_id"] or ""),
    }
    if players != {winner_id, loser_id}:
        logger.warning(
            "Bracket report for %s names players %s/%s who are not in that match",
            pairing_id, winner_id, loser_id,
        )
        return jsonify({
            "error": "Bracket match was not found or does not match these players",
            "success": False,
        }), 400

    # The table's result goes on the bracket as a report the players confirm
    # or dispute there. It never touches ELO.
    from services.brackets import BracketService

    try:
        state = BracketService(repo=repo).record_table_result(
            bracket["bracket_id"], match_no, winner_id
        )
    except Exception as e:
        logger.error("Could not file bracket table result for %s: %s", pairing_id, e)
        state = bracket_match["state"]

    logger.info("Bracket table report for %s: match is %s", pairing_id, state)
    return jsonify({
        "success": True,
        "pipeline": "bracket",
        "bracket_slug": bracket["slug"],
        "match_no": match_no,
        "state": state,
        "message": "Recorded on the bracket; players confirm the result there.",
    })


def _four_cores_table_conflict(data: dict, winner_id: str, loser_id: str):
    """Refuse a Four Cores report that could be a Summit queue or bracket game.

    Summit tables (queue and top cut) are played on PSO and settled there or
    on the bracket page. A Four Cores report between two players with one
    open would rate a bracket game or count a queued game twice.
    """
    if any(data.get(key) not in (None, "") for key in _PAIRING_KEYS):
        return jsonify({
            "error": "Four Cores reports can't name a Summit pairing, table or match id",
            "success": False,
        }), 400
    from repositories.brackets import BracketRepository

    try:
        since = (datetime.now() - BRACKET_REPORT_WINDOW).isoformat()
        in_bracket = BracketRepository().find_table_match(winner_id, loser_id, since)
        in_queue = PairingRepository().find_active_pairing(winner_id, loser_id)
    except Exception as e:
        logger.error("Could not check Summit tables for a Four Cores report: %s", e)
        return jsonify({"error": "Could not check Summit tables; retry later", "success": False}), 503
    if in_bracket or in_queue:
        return jsonify({
            "error": "These players have an open Summit queue or bracket game; "
                     "that game is reported on Play Sorcery Online or the bracket page",
            "success": False,
        }), 409
    return None


def _resolve_summit_pairing(data: dict, winner_id: str, loser_id: str) -> dict | None:
    """Find the Summit pairing this result belongs to, if any.

    An explicit ``pairing_id`` in the payload wins; otherwise the most recent
    active pairing between the two players is used. Returns None when the
    game wasn't queued through Summit.
    """
    repo = PairingRepository()
    pairing_id = data.get("pairing_id") or data.get("pairingId")
    queue_type = data.get("queue_type") or data.get("queueType")
    if pairing_id:
        pairing = repo.get_pairing_by_id(pairing_id, queue_type)
        if pairing is None:
            return None
        participants = {str(pairing["player1_id"]), str(pairing["player2_id"])}
        if participants != {winner_id, loser_id}:
            logger.warning(
                "External report for pairing %s names players %s/%s who are not in it",
                pairing_id, winner_id, loser_id,
            )
            return None
        return pairing
    return repo.find_active_pairing(winner_id, loser_id)


def _record_via_bot(pairing: dict, data: dict, winner_id: str, loser_id: str, source: str):
    """Forward a Summit-paired result to the bot's results endpoint."""
    reporter_id = str(data.get("reporter_id") or data.get("reporterId") or winner_id).strip()
    payload = {
        "queue_type": pairing["match_type"],
        "outcome": "decided",
        "reporter_id": reporter_id,
        "winner_id": winner_id,
        "loser_id": loser_id,
        "source": source,
    }
    if data.get("winner_went_first") is not None:
        payload["winner_went_first"] = bool(data["winner_went_first"])
    players = data.get("players") or data.get("played_cards") or data.get("playedCards")
    if players:
        payload["players"] = players
    replay_url = data.get("replay_url") or data.get("replayUrl")
    if replay_url:
        payload["replay_url"] = str(replay_url).strip()
    # Played with voice after all (the bot only ever upgrades no-voice -> voice)
    for key in ("voiceType", "voice_type", "voice"):
        if data.get(key) is not None and data.get(key) != "":
            payload[key] = data[key]
            break
    for key in ("voiceSource", "voice_source"):
        if data.get(key):
            payload[key] = data[key]
            break

    body, status = relay_to_bot(
        "POST",
        f"/matches/{pairing['guild_id']}/{pairing['pairing_id']}/results",
        payload,
        unavailable_body={
            "success": False,
            "error": "Summit bot is unavailable; retry later",
            "pipeline": "bot",
        },
        # Match recording includes ELO and other durable bot-side work. Keep
        # this below Play Sorcery Online's 35s timeout so its retry worker receives
        # a definite match-history receipt or error.
        timeout=float(os.getenv("MATCH_REPORT_BOT_API_TIMEOUT", "30")),
    )
    if status >= 400:
        logger.warning(
            "Bot rejected external result for pairing %s (status %s): %s",
            pairing["pairing_id"], status, body,
        )
        if "error" not in body:
            body = {"error": "Summit bot rejected the result", **body}
        return jsonify({"success": False, "pipeline": "bot", **body}), status

    recorded = bool(body.get("recorded"))
    duplicate = bool(body.get("duplicate"))
    logger.info(
        "External result for pairing %s routed through bot: recorded=%s duplicate=%s match_id=%s",
        pairing["pairing_id"], recorded, duplicate, body.get("match_id"),
    )
    return jsonify({
        "success": True,
        "message": (
            "Match already recorded for this pairing"
            if duplicate else "Match recorded through Summit bot"
        ),
        "pipeline": "bot",
        "pairing_id": pairing["pairing_id"],
        "queue_type": pairing["match_type"],
        "winner_id": winner_id,
        "loser_id": loser_id,
        "source": source,
        **body,
    })
