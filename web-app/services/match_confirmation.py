"""Service layer for match confirmation business logic."""

import datetime
import logging
import sqlite3
from typing import Optional

from repositories.match_confirmation import MatchConfirmationRepository
from repositories.user_profiles import UserProfileRepository
from services.curiosa import is_deck_url

# Configure logger for match reporting operations
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

INVALID_DECK_URL_MESSAGE = (
    "Invalid deck URL format. Expected: https://sorcerytcg.com/decks/[deck-id] "
    "or https://playsorceryonline.com/?deck=[deck-id]"
)


def _normalize_played_cards(players):
    """Extract played card names from PSO player data.

    Returns a dict mapping discord_id -> list of card names, or None.
    """
    if not players:
        return None
    result = {}
    for p in players:
        discord_id = (
            p.get("discordId") or p.get("discord_id")
            or p.get("playerId") or p.get("player_id")
        )
        cards = p.get("playedCards") or p.get("played_cards") or []
        if discord_id and cards:
            names = []
            for c in cards:
                if isinstance(c, str):
                    names.append(c)
                elif isinstance(c, dict):
                    names.append(c.get("name") or c.get("card_name") or str(c))
            result[str(discord_id)] = names
    return result or None


def _save_played_cards_callback(confirmation: dict, match_id: str):
    """Write a sorcery_online_match_callbacks row for a confirmed PSO match.

    This makes played-card data visible to the winrates endpoint, which
    queries that table.  Only writes a row when the confirmation carries
    ``played_cards`` (i.e. it came from a PSO report with card data).
    """
    played_cards_json = confirmation.get("played_cards")
    if not played_cards_json:
        return

    import sqlite3
    from webapp_config import MATCH_RECORDS_DB_PATH

    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        # Ensure the table exists (it may have been created by the bot, but
        # the web-app can also be the first writer if the bot hasn't run yet).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sorcery_online_match_callbacks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                pairing_id INTEGER NOT NULL,
                queue_type TEXT NOT NULL,
                outcome TEXT NOT NULL,
                reporter_id INTEGER,
                winner_id INTEGER,
                loser_id INTEGER,
                match_id TEXT,
                played_cards TEXT,
                raw_players TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute(
            """INSERT INTO sorcery_online_match_callbacks
               (guild_id, pairing_id, queue_type, outcome,
                reporter_id, winner_id, loser_id, match_id,
                played_cards, raw_players)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                0,  # No guild for standalone PSO Ranked
                confirmation.get("id", 0),  # Use confirmation_id as pairing_id
                "ranked",
                "decided",
                confirmation["submitter_discord_id"],
                confirmation["winner_discord_id"],
                confirmation["loser_discord_id"],
                match_id,
                played_cards_json,
                None,  # No raw_players for web pipeline
            ),
        )
        conn.commit()
        conn.close()
        logger.info(
            "Saved played_cards callback for PSO Ranked match_id=%s confirmation=%s",
            match_id, confirmation.get("id"),
        )
    except sqlite3.Error:
        logger.error(
            "Could not store played_cards callback for match_id=%s",
            match_id, exc_info=True,
        )


def _same_player(a, b) -> bool:
    """True when two ids name the same player (a Google login may appear
    as google_<id> or as its Summit player number)."""
    if str(a) == str(b):
        return True
    from services.summit_player_numbers import same_player
    return same_player(a, b)


# Play Sorcery Online ranked games reported without a Summit queue pairing.
# They are held 24 hours so the loser can dispute, then the Discord bot
# records them like a queued ranked game (match history, season and avatar
# ratings, leaderboard) instead of the Paper ELO track.
PSO_RANKED_SOURCE = "PSO Ranked"
# Four Cores (deck builder partner) ranked games take the same path.
FOUR_CORES_RANKED_SOURCE = "Four Cores Ranked"
# Partner ranked sources -> the platform named in DMs and match comments.
PARTNER_RANKED_SOURCES = {
    PSO_RANKED_SOURCE: "Play Sorcery Online",
    FOUR_CORES_RANKED_SOURCE: "Four Cores",
}


def goes_to_ranked_ladder(confirmation: dict) -> bool:
    """True for a report the bot records on the ranked ladder.

    Every ranked report does: PSO Ranked games and ranked games reported
    with the website's "Report a Game" button, for Discord, Google and email
    logins alike (Paper ELO is gone). Casual games and community-season
    games stay website records with no ladder rating.
    """
    confirmation = confirmation or {}
    if confirmation.get("source") in PARTNER_RANKED_SOURCES:
        return True
    return (
        (confirmation.get("match_type") or "ranked") == "ranked"
        and not confirmation.get("season_id")
    )


def _ladder_id(user_id) -> str:
    """A confirmation's player id as the bot's tables key it."""
    text = str(user_id)
    if text.startswith("google_"):
        from services.summit_player_numbers import number_for_google
        number = number_for_google(text, create=True)
        if number is not None:
            return str(number)
    return text


def record_on_ranked_ladder(confirmation: dict, display_name) -> dict:
    """Hand a held PSO Ranked report to the bot to record.

    Returns {"match_id", "pipeline": "bot", "duplicate"}; raises
    RuntimeError when the bot can't record it (the report stays pending
    and is retried).
    """
    import json
    import os
    from routes.api.matchmaking import relay_to_bot

    platform = PARTNER_RANKED_SOURCES.get(confirmation.get("source"))
    winner_id = _ladder_id(confirmation["winner_discord_id"])
    loser_id = _ladder_id(confirmation["loser_discord_id"])
    submitter_won = _same_player(confirmation["submitter_discord_id"], confirmation["winner_discord_id"])
    went_first = confirmation.get("went_first")
    if went_first == "submitter":
        winner_went_first = submitter_won
    elif went_first == "opponent":
        winner_went_first = not submitter_won
    else:
        winner_went_first = None
    played_cards = None
    if confirmation.get("played_cards"):
        try:
            played_cards = json.loads(confirmation["played_cards"])
        except (TypeError, ValueError):
            played_cards = None
    if played_cards:
        # Cards are keyed by the id the report used; key them as recorded
        played_cards = {_ladder_id(k): v for k, v in played_cards.items()}

    payload = {
        "report_key": int(confirmation["id"]),
        "winner_id": winner_id,
        "loser_id": loser_id,
        "winner_name": display_name(winner_id),
        "loser_name": display_name(loser_id),
        "winner_deck_url": confirmation.get("winner_deck_url"),
        "loser_deck_url": confirmation.get("loser_deck_url"),
        "winner_went_first": winner_went_first,
        "match_comment": confirmation.get("match_comment") or (
            f"Reported by {platform}" if platform else "Reported on the Summit website"
        ),
        "played_cards": played_cards,
        "played_on": platform or "the Summit website",
        # Avatars the platform named (Four Cores); the deck links otherwise
        "winner_avatar": confirmation.get("winner_avatar"),
        "loser_avatar": confirmation.get("loser_avatar"),
    }
    body, status = relay_to_bot(
        "POST",
        "/standalone-results",
        payload,
        unavailable_body={"error": "Summit bot is unavailable; retry later"},
        timeout=float(os.getenv("MATCH_REPORT_BOT_API_TIMEOUT", "30")),
    )
    if status >= 400 or not body.get("match_id"):
        raise RuntimeError(
            f"Bot could not record ranked report {confirmation['id']}: "
            f"{body.get('error') or status}"
        )
    logger.info(
        "Ranked report %s recorded on the ranked ladder as match %s (duplicate=%s)",
        confirmation["id"], body["match_id"], bool(body.get("duplicate")),
    )
    try:
        # So the reporting platform can look up what became of its report
        from repositories.match_confirmation import MatchConfirmationRepository
        MatchConfirmationRepository().set_match_id(confirmation["id"], body["match_id"])
    except Exception:
        logger.exception("Could not save match id for ranked report %s", confirmation["id"])
    return {
        "match_id": body["match_id"],
        "pipeline": "bot",
        "duplicate": bool(body.get("duplicate")),
        "elo_changes": None,
    }


class ReportedGameConflict(Exception):
    """A platform game id already reported with other players or another winner."""

    def __init__(self, confirmation: dict):
        super().__init__(
            "This game_id was already reported with a different result "
            f"(report {confirmation['id']}); ask a Summit admin to correct it"
        )
        self.confirmation = confirmation


def reported_game_answer(existing: dict, winner_id: str, loser_id: str) -> dict:
    """The answer to a resend of a game already reported (same game id).

    The same players and winner: the report already made, marked duplicate.
    Anything else raises ReportedGameConflict.
    """
    if (str(existing["winner_discord_id"]), str(existing["loser_discord_id"])) != (str(winner_id), str(loser_id)):
        raise ReportedGameConflict(existing)
    source = existing.get("source")
    return {
        "success": True,
        "duplicate": True,
        "confirmation_id": existing["id"],
        "status": existing["status"],
        "match_id": existing.get("match_id"),
        "expires_at": existing["expires_at"],
        "pipeline": "pso_ranked" if source == PSO_RANKED_SOURCE else "four_cores_ranked",
        "game_id": existing.get("external_game_id"),
        "message": "This game was already reported",
    }


class MatchConfirmationService:
    """Business logic for match confirmations."""

    def __init__(
        self,
        repository: Optional[MatchConfirmationRepository] = None,
        user_repo: Optional[UserProfileRepository] = None
    ):
        self.repo = repository or MatchConfirmationRepository()
        self.user_repo = user_repo or UserProfileRepository()

    def create_match_report(
        self,
        submitter_id: int,
        opponent_identification: dict,
        match_result: dict,
        decks: dict,
    ) -> dict:
        """
        Create a new match report and confirmation request.

        Args:
            submitter_id: Discord user ID of submitter
            opponent_identification: {"method": "discord_username"|"discord_id"|"lfg_lookup", "value": ...}
            match_result: {"winner": "self"|"opponent", "final_life": {"self": int, "opponent": int}}
            decks: {"self_deck_url": str|None, "opponent_deck_url": str|None}

        Returns:
            dict: {"success": bool, "confirmation_id": int, "expires_at": int, "opponent": dict}

        Raises:
            ValueError: If validation fails
            RuntimeError: If opponent not found or database error
        """
        # Stub implementation - to be completed in T045-T047
        raise NotImplementedError("create_match_report not yet implemented")

    def process_confirmation(
        self, confirmation_id: int, action: str, user_id: int
    ) -> dict:
        """
        Process a match confirmation (confirm or dispute).

        Args:
            confirmation_id: ID of confirmation to process
            action: 'confirm' or 'dispute'
            user_id: Discord user ID of user taking action

        Returns:
            dict: {"success": bool, "message": str, "elo_changes": dict | None}

        Raises:
            ValueError: If confirmation not found or already processed
            RuntimeError: If ELO update fails
        """
        # Stub implementation - to be completed in T072-T075
        raise NotImplementedError("process_confirmation not yet implemented")

    def auto_confirm_expired(self) -> list[dict]:
        """
        Auto-confirm all expired pending confirmations and apply ELO.

        Returns:
            list[dict]: Results for each auto-confirmed match
        """
        expired = self.repo.get_expired_confirmations()
        results = []

        for confirmation in expired:
            confirmation_id = confirmation["id"]
            try:
                # Use the same logic as confirm_match_report but bypass permission check
                result = self._finalize_confirmed_match(confirmation)
                self.repo.update_confirmation_status(
                    confirmation_id=confirmation_id,
                    status="auto_confirmed",
                )
                results.append({
                    "confirmation_id": confirmation_id,
                    "success": True,
                    **result,
                })
                logger.info(f"Auto-confirmed expired match: confirmation_id={confirmation_id}")
            except Exception as e:
                logger.error(f"Failed to auto-confirm {confirmation_id}: {e}", exc_info=True)
                # Mark as auto_confirmed anyway so it doesn't retry forever
                self.repo.update_confirmation_status(
                    confirmation_id=confirmation_id,
                    status="auto_confirmed",
                )
                results.append({
                    "confirmation_id": confirmation_id,
                    "success": False,
                    "error": str(e),
                })

        return results

    def _finalize_confirmed_match(self, confirmation: dict) -> dict:
        """
        Internal helper to create match record and update ELO.
        Reuses the same logic as confirm_match_report but without permission checks.

        Args:
            confirmation: Confirmation record dict

        Returns:
            dict: {"match_id": str, "elo_changes": dict}
        """
        if goes_to_ranked_ladder(confirmation):
            return record_on_ranked_ladder(confirmation, self._get_display_name_for_user)

        import time
        from webapp_config import MATCH_RECORDS_DB_PATH
        from repositories.matches import MatchRepository
        import sqlite3

        reporter_id = str(confirmation["submitter_discord_id"])
        winner_id = str(confirmation["winner_discord_id"])
        loser_id = str(confirmation["loser_discord_id"])

        winner_name = self._get_display_name_for_user(winner_id)
        loser_name = self._get_display_name_for_user(loser_id)

        # Check repeat matchup
        match_repo = MatchRepository()
        winner_last_opponent = match_repo.get_last_opponent(winner_id)
        loser_last_opponent = match_repo.get_last_opponent(loser_id)
        is_repeat_matchup = (
            winner_last_opponent == loser_id or loser_last_opponent == winner_id
        )

        # Get deck URLs
        winner_deck_url = confirmation.get("winner_deck_url") or "No URL provided"
        loser_deck_url = confirmation.get("loser_deck_url") or "No URL provided"

        # Fetch deck data from Curiosa
        json_deck_data_winner = "{}"
        json_deck_data_loser = "{}"

        from services.curiosa import CuriosaService
        curiosa = CuriosaService()

        for url, label in [(winner_deck_url, "winner"), (loser_deck_url, "loser")]:
            if url and url not in ("No URL provided", "Admin reported match"):
                try:
                    data = curiosa.fetch_deck_data(url)
                    if data and data != "{}":
                        if label == "winner":
                            json_deck_data_winner = data
                        else:
                            json_deck_data_loser = data
                except Exception as e:
                    logger.error(f"Failed to fetch {label} deck data: {e}")

        # Generate match_id
        try:
            id_conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
            id_cur = id_conn.cursor()
            id_cur.execute("SELECT match_id FROM match_reports_web")
            max_num = 0
            for (mid,) in id_cur.fetchall():
                if mid and mid.startswith("web_"):
                    suffix = mid.split("_", 1)[1]
                    try:
                        num = int(suffix)
                        if num > max_num:
                            max_num = num
                    except (ValueError, IndexError):
                        pass
            next_num = max_num + 1
            id_conn.close()
        except Exception:
            next_num = 1
        match_id = f"web_{next_num}"

        is_casual = confirmation.get("match_type") == "casual"

        # Only casual and community-season games get here (ranked ones go to
        # the ladder above). Paper ELO is gone, so the website record itself
        # carries no rating change; a season game moves its season rating below.
        winner_new_elo = winner_elo_change = 0
        winner_new_event_elo = winner_event_elo_change = 0
        loser_new_elo = loser_elo_change = 0
        loser_new_event_elo = loser_event_elo_change = 0
        event_active = False

        # Determine went_first
        went_first_raw = confirmation.get("went_first", "Unknown")
        submitter_is_winner = str(reporter_id) == str(winner_id)
        if went_first_raw == "submitter":
            winner_went_first_val = "Yes" if submitter_is_winner else "No"
            loser_went_first_val = "No" if submitter_is_winner else "Yes"
        elif went_first_raw == "opponent":
            winner_went_first_val = "No" if submitter_is_winner else "Yes"
            loser_went_first_val = "Yes" if submitter_is_winner else "No"
        else:
            winner_went_first_val = None
            loser_went_first_val = None

        # Determine source label
        source_label = confirmation.get("source") or "Web"

        # Insert match record
        import datetime
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur = conn.cursor()
        try:
            cur.execute(
                """INSERT INTO match_reports_web
                   (match_id, reporter_id, winner_id, winner_display_name, losser_id, losser_display_name,
                    did_win, timestamp, first_player, match_time, curiosa_url, curiosa_url_winner,
                    curiosa_url_loser, match_comment, json_deck_data, json_deck_data_winner,
                    json_deck_data_loser, winner_elo_change, loser_elo_change, winner_went_first,
                    loser_went_first, source, match_type, season_id,
                    winner_lifetime_elo_after, loser_lifetime_elo_after)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    match_id, reporter_id, winner_id, winner_name,
                    loser_id, loser_name, True,
                    datetime.datetime.now().isoformat(),
                    went_first_raw, 0, winner_deck_url, winner_deck_url,
                    loser_deck_url,
                    confirmation.get("match_comment") or "Auto-confirmed match",
                    "{}",  # json_deck_data: old third copy, no longer written
                    json_deck_data_winner,
                    json_deck_data_loser,
                    winner_event_elo_change if event_active else 0,
                    loser_event_elo_change if event_active else 0,
                    winner_went_first_val, loser_went_first_val,
                    source_label,
                    confirmation.get("match_type", "ranked"),
                    confirmation.get("season_id"),
                    None,  # no lifetime rating on website-only records
                    None,
                ),
            )
            conn.commit()
        except Exception as e:
            conn.rollback()
            raise RuntimeError(f"Failed to create match record: {e}")
        finally:
            conn.close()

        # Update season ELO if applicable
        try:
            stored_season_id = confirmation.get("season_id")
            if stored_season_id:
                from services.seasons import SeasonsService
                season_match_data = {
                    "reporter_id": reporter_id,
                    "winner_id": winner_id,
                    "loser_id": loser_id,
                    "winner_display_name": winner_name,
                    "loser_display_name": loser_name,
                    "did_win": 1,
                    "winner_went_first": winner_went_first_val,
                    "loser_went_first": loser_went_first_val,
                    "match_time": 0,
                    "match_comment": "Auto-confirmed match",
                    "curiosa_url_winner": winner_deck_url,
                    "curiosa_url_loser": loser_deck_url,
                    "json_deck_data_winner": json_deck_data_winner,
                    "json_deck_data_loser": json_deck_data_loser,
                    "source": source_label,
                    "match_type": confirmation.get("match_type", "ranked"),
                }
                SeasonsService().update_season_elos(
                    winner_id, loser_id, match_id,
                    is_repeat_matchup, season_match_data,
                    season_id=stored_season_id,
                )
        except Exception as e:
            logger.error(f"Season ELO update failed (non-blocking): {e}", exc_info=True)

        # Save played_cards callback for PSO matches (non-blocking)
        _save_played_cards_callback(confirmation, match_id)

        return {
            "match_id": match_id,
            "elo_changes": {
                "winner": {"change": winner_elo_change, "event_change": winner_event_elo_change if event_active else 0},
                "loser": {"change": loser_elo_change, "event_change": loser_event_elo_change if event_active else 0},
            },
        }

    def validate_match_report_input(
        self,
        submitter_id: str,
        opponent_id: str,
        result: str,
        went_first: str,
        submitter_deck_url: Optional[str] = None,
        opponent_deck_url: Optional[str] = None,
    ) -> dict:
        """
        Validate all inputs for a match report submission.

        Args:
            submitter_id: Discord user ID of submitter
            opponent_id: Discord user ID of opponent
            result: Match result ('won' or 'lost')
            went_first: Turn order ('submitter' or 'opponent')
            submitter_deck_url: Optional Curiosa.io deck URL for submitter
            opponent_deck_url: Optional Curiosa.io deck URL for opponent

        Returns:
            dict: {"valid": bool, "errors": dict} where errors maps field names to error messages

        Validation Rules:
            - opponent_id must not equal submitter_id (no self-reporting)
            - result must be 'won' or 'lost'
            - went_first must be 'submitter' or 'opponent'
            - deck URLs (if provided) must match Curiosa.io pattern
        """
        errors = {}

        # Validate opponent selection (no self-reporting)
        if not opponent_id:
            errors["opponent_id"] = "Opponent is required"
        elif str(submitter_id) == str(opponent_id):
            errors["opponent_id"] = "Cannot report a match against yourself"

        # Validate result
        if result not in ("won", "lost"):
            errors["result"] = "Result must be 'won' or 'lost'"

        # Validate turn order
        if went_first not in ("submitter", "opponent"):
            errors["went_first"] = "Turn order must be 'submitter' or 'opponent'"

        # Validate deck URLs: a sorcerytcg.com deck or a Play Sorcery Online deck
        # Submitter deck URL is optional, but must be valid if provided
        if submitter_deck_url and not is_deck_url(submitter_deck_url):
            errors["submitter_deck_url"] = INVALID_DECK_URL_MESSAGE

        # Opponent deck URL is optional (provided during confirmation)
        if opponent_deck_url and not is_deck_url(opponent_deck_url):
            errors["opponent_deck_url"] = INVALID_DECK_URL_MESSAGE

        return {"valid": len(errors) == 0, "errors": errors}

    def calculate_winner_loser(
        self, submitter_id: str, opponent_id: str, result: str
    ) -> dict:
        """
        Calculate winner and loser IDs based on match result from submitter's perspective.

        Args:
            submitter_id: Discord user ID of submitter
            opponent_id: Discord user ID of opponent
            result: Match result from submitter's perspective ('won' or 'lost')

        Returns:
            dict: {"winner_id": str, "loser_id": str}

        Example:
            >>> calculate_winner_loser("123", "456", "won")
            {"winner_id": "123", "loser_id": "456"}

            >>> calculate_winner_loser("123", "456", "lost")
            {"winner_id": "456", "loser_id": "123"}
        """
        if result == "won":
            winner_id = str(submitter_id)
            loser_id = str(opponent_id)
        else:  # result == "lost"
            winner_id = str(opponent_id)
            loser_id = str(submitter_id)

        logger.info(
            f"Match result calculated: submitter={submitter_id}, opponent={opponent_id}, "
            f"result={result} → winner={winner_id}, loser={loser_id}"
        )

        return {"winner_id": winner_id, "loser_id": loser_id}

    def search_opponents(
        self, current_user_id: str, query: str, limit: int = 10
    ) -> list[dict]:
        """
        Search for opponents using 2-tier approach: recent opponents → all users.

        Prioritizes users the current user has recently played against,
        then searches all user profiles by display name.

        Args:
            current_user_id: Discord user ID of current user (can have google_ prefix)
            query: Search query string
            limit: Maximum number of results

        Returns:
            list[dict]: List of opponents with format:
                {
                    "user_id": str,
                    "display_name": str,
                    "avatar": str | None,
                    "recent_match_count": int,
                    "last_matched_at": int | None,
                    "is_recent": bool
                }
        """
        # Tier 1: Get recent opponents from match history
        # Keep user_id as-is (with google_ prefix if present)
        recent_opponents = []
        try:
            recent_opponents = self.repo.get_recent_lfg_opponents(
                user_id=str(current_user_id), limit=limit
            )
        except Exception as e:
            # Database error, skip recent opponents lookup
            logger.debug(
                f"Skipping recent opponents lookup for user_id {current_user_id}: {e}"
            )

        # Build map of recent opponent IDs for quick lookup
        recent_map = {
            str(opp["opponent_id"]): {
                "match_count": opp["match_count"],
                "last_matched_at": opp["last_matched_at"]
            }
            for opp in recent_opponents
        }

        # Tier 2: Search all user profiles across all name fields (display_name, given_name, family_name)
        # This searches both Discord and Google users
        try:
            all_profiles = self.user_repo.search_users(query=query, limit=limit * 2)
        except Exception as e:
            # Database error or other issue, return empty results
            logger.error(f"Error searching user profiles for query '{query}': {e}", exc_info=True)
            return []

        # Merge and prioritize results
        results = []
        seen_ids = set()

        # First, add recent opponents that match the query
        for profile in all_profiles:
            user_id = str(profile["user_id"])

            # Skip current user (no self-reporting)
            if user_id == str(current_user_id):
                continue

            # Skip duplicates
            if user_id in seen_ids:
                continue

            seen_ids.add(user_id)

            # Check if this is a recent opponent
            # Match by user_id directly (both are kept as-is with google_ prefix if present)
            if user_id in recent_map:
                recent_info = recent_map[user_id]
                results.append({
                    "user_id": user_id,
                    "display_name": profile["display_name"],
                    "avatar": profile.get("avatar"),
                    "recent_match_count": recent_info["match_count"],
                    "last_matched_at": recent_info["last_matched_at"],
                    "is_recent": True
                })
            else:
                results.append({
                    "user_id": user_id,
                    "display_name": profile["display_name"],
                    "avatar": profile.get("avatar"),
                    "recent_match_count": 0,
                    "last_matched_at": None,
                    "is_recent": False
                })

            # Stop when we have enough results
            if len(results) >= limit:
                break

        # Sort: recent opponents first (by last_matched_at DESC), then alphabetically
        def get_sort_key(x):
            # ISO datetime strings are lexicographically sortable
            # Use empty string for None to sort to the end
            timestamp_str = x["last_matched_at"] or ""
            return (
                not x["is_recent"],  # Recent first (False < True)
                timestamp_str,  # Older first (we'll reverse later)
                x["display_name"].lower()  # Then alphabetically
            )

        results.sort(key=get_sort_key, reverse=True)  # Reverse to get most recent first

        logger.info(
            f"Opponent search completed: user={current_user_id}, query='{query}', "
            f"found={len(results)} (recent={sum(1 for r in results if r['is_recent'])})"
        )

        return results[:limit]

    def _normalize_user_id(self, user_id: str) -> str:
        """
        Normalize user ID to numeric string format.

        Strips 'google_' prefix from Google OAuth users.
        Discord users are already numeric.
        Returns string to avoid overflow with large Google IDs.

        Args:
            user_id: User ID (numeric Discord ID or 'google_12345')

        Returns:
            str: Numeric user ID as string

        Raises:
            ValueError: If user_id cannot be converted to numeric format
        """
        user_id_str = str(user_id)

        # Strip 'google_' prefix if present
        if user_id_str.startswith("google_"):
            user_id_str = user_id_str[7:]  # Remove 'google_' (7 characters)

        # Validate numeric format but don't convert to int to avoid overflow
        try:
            int(user_id_str)  # Validation only
            return user_id_str  # Return as string
        except (ValueError, TypeError, OverflowError):
            raise ValueError(f"Invalid user ID format: {user_id}")

    @staticmethod
    def _merge_comments(reporter_comment: Optional[str], confirmer_comment: str = "") -> str:
        """Merge reporter and confirmer comments into a single string."""
        r = (reporter_comment or "").strip()
        c = (confirmer_comment or "").strip()
        if r and c:
            return f"{r} | Opponent: {c}"
        if r:
            return r
        if c:
            return f"Opponent: {c}"
        return "Web-confirmed match"

    def _get_display_name_for_user(self, user_id: str) -> str:
        """
        Get display name for a user by checking both Discord and Google profiles.

        Args:
            user_id: Original user ID (numeric Discord ID or 'google_12345')

        Returns:
            str: Display name or fallback 'User {numeric_id}'
        """
        user_id_str = str(user_id)

        # Try to get profile directly by user_id (supports both Discord numeric IDs and google_ prefixed IDs)
        try:
            profile = self.user_repo.get_by_user_id(user_id_str)
            if profile:
                return profile["display_name"]
        except Exception as e:
            logger.debug(f"Could not get profile for user_id {user_id_str}: {e}")

        # Fallback: normalize and try both Discord and Google formats
        numeric_id = self._normalize_user_id(user_id_str)

        # Try Discord profile (numeric ID)
        try:
            discord_profile = self.user_repo.get_by_user_id(str(numeric_id))
            if discord_profile:
                return discord_profile["display_name"]
        except Exception:
            pass

        # Try Google profile (google_ prefixed ID)
        google_user_id = f"google_{numeric_id}"
        try:
            google_profile = self.user_repo.get_by_user_id(google_user_id)
            if google_profile:
                return google_profile["display_name"]
        except Exception:
            pass

        # Final fallback: check ELO database (overall_standings)
        # This handles users who have played matches but haven't logged into the web app
        try:
            from webapp_config import ELO_DB_PATH
            import sqlite3

            conn = sqlite3.connect(str(ELO_DB_PATH))
            cur = conn.cursor()
            cur.execute(
                "SELECT user_display_name FROM overall_standings WHERE user_id = ? LIMIT 1",
                (numeric_id,)
            )
            row = cur.fetchone()
            conn.close()

            if row and row[0]:
                logger.info(f"Found display name in ELO database for user {numeric_id}: {row[0]}")
                return row[0]
        except Exception as e:
            logger.debug(f"Could not check ELO database for user {numeric_id}: {e}")

        # Absolute fallback
        return f"User {numeric_id}"

    def create_match_report(
        self,
        submitter_id: str,
        opponent_id: str,
        result: str,
        went_first: str,
        submitter_deck_url: Optional[str] = None,
        opponent_deck_url: Optional[str] = None,
        final_life_submitter: int = 0,
        final_life_opponent: int = 0,
        match_type: str = "ranked",
        season_id: Optional[int] = None,
        match_comment: str = "",
    ) -> dict:
        """
        Create a new match report with validation and duplicate detection.

        Args:
            submitter_id: User ID of submitter (Discord ID or 'google_12345' - keeps prefix)
            opponent_id: User ID of opponent (Discord ID or 'google_12345' - keeps prefix)
            result: Match result ('won' or 'lost')
            went_first: Turn order ('submitter' or 'opponent')
            submitter_deck_url: Optional deck URL for submitter
            opponent_deck_url: Optional deck URL for opponent
            final_life_submitter: Submitter's final life total
            final_life_opponent: Opponent's final life total
            match_type: Match type ('ranked' or 'casual'), defaults to 'ranked'
            match_comment: Optional notes about the match

        Returns:
            dict: {
                "success": True,
                "confirmation_id": int,
                "expires_at": int,
                "opponent": {"user_id": str, "display_name": str},
                "message": str
            }

        Raises:
            ValueError: If validation fails
            RuntimeError: If duplicate pending report or database error
        """
        # Step 0: Keep user IDs as-is (do NOT strip google_ prefix)
        # Convert to string to ensure consistent handling
        submitter_id_str = str(submitter_id)
        opponent_id_str = str(opponent_id)

        # Step 1: Validate all inputs
        validation = self.validate_match_report_input(
            submitter_id=submitter_id_str,
            opponent_id=opponent_id_str,
            result=result,
            went_first=went_first,
            submitter_deck_url=submitter_deck_url,
            opponent_deck_url=opponent_deck_url
        )

        if not validation["valid"]:
            error_details = ", ".join([
                f"{field}: {msg}" for field, msg in validation["errors"].items()
            ])
            raise ValueError(f"Validation failed: {error_details}")

        # Step 2: Check for duplicate pending reports (within 1 hour)
        has_duplicate = self.repo.check_duplicate_pending(
            submitter_id=submitter_id_str,
            opponent_id=opponent_id_str
        )

        if has_duplicate:
            raise RuntimeError(
                "There is already a pending match report between you and this opponent. "
                "Please confirm or wait for the existing report to expire."
            )

        # Step 3: Validate season_id if provided
        if season_id is not None:
            try:
                season_id = int(season_id)
            except (TypeError, ValueError):
                raise ValueError("Invalid season_id format")
            from repositories.seasons import SeasonsRepository
            seasons_repo = SeasonsRepository()
            season = seasons_repo.get_season_by_id(season_id)
            if not season or season["status"] != "active":
                raise ValueError("Season not found or not active")
            from datetime import date
            if season["end_date"] < date.today().isoformat():
                raise ValueError("Season has ended")
            # Verify submitter is a member
            members = seasons_repo.get_season_members(season_id)
            is_member = any(m["user_id"] == submitter_id_str for m in members)
            if not is_member:
                raise ValueError("You are not a member of this season")

        # Step 4: Calculate winner and loser IDs (keep google_ prefix intact)
        winner_loser = self.calculate_winner_loser(
            submitter_id=submitter_id_str,
            opponent_id=opponent_id_str,
            result=result
        )

        # Keep as strings with google_ prefix intact
        winner_id = winner_loser["winner_id"]
        loser_id = winner_loser["loser_id"]

        # Step 4: Map deck URLs to winner/loser
        if result == "won":
            winner_deck_url = submitter_deck_url
            loser_deck_url = opponent_deck_url
            final_life_winner = final_life_submitter
            final_life_loser = final_life_opponent
        else:
            winner_deck_url = opponent_deck_url
            loser_deck_url = submitter_deck_url
            final_life_winner = final_life_opponent
            final_life_loser = final_life_submitter

        # Step 6: Create confirmation in database (IDs kept as-is with google_ prefix)
        import time
        confirmation_id = self.repo.create_confirmation(
            submitter_id=submitter_id_str,
            opponent_id=opponent_id_str,
            winner_id=winner_id,
            loser_id=loser_id,
            final_life_winner=final_life_winner,
            final_life_loser=final_life_loser,
            went_first=went_first,
            winner_deck_url=winner_deck_url,
            loser_deck_url=loser_deck_url,
            match_type=match_type,
            season_id=season_id,
            match_comment=match_comment,
        )

        expires_at = int(time.time()) + (48 * 60 * 60)

        # Step 6: Get opponent display name for response
        opponent_display_name = self._get_display_name_for_user(opponent_id_str)

        logger.info(
            f"Match report created: id={confirmation_id}, submitter={submitter_id_str}, "
            f"opponent={opponent_id_str}, result={result}, went_first={went_first}"
        )

        return {
            "success": True,
            "confirmation_id": confirmation_id,
            "expires_at": expires_at,
            "opponent": {
                "user_id": opponent_id_str,
                "display_name": opponent_display_name
            },
            "message": f"Match report submitted. Awaiting confirmation from {opponent_display_name}."
        }

    def confirm_match_report(
        self, confirmation_id: int, opponent_user_id: str, opponent_deck_url: Optional[str] = None,
        *, confirmer_comment: str = ""
    ) -> dict:
        """
        Confirm a pending match report.

        This method:
        1. Verifies the confirmation exists and is pending
        2. Verifies the user is the opponent on the confirmation
        3. Saves the opponent's deck URL (if provided)
        4. Marks the confirmation as 'confirmed'
        5. Creates a match record in match_reports_web table
        6. Updates ELO ratings for both players

        Args:
            confirmation_id: ID of confirmation to confirm
            opponent_user_id: Discord user ID of user confirming (must be the opponent, can have "google_" prefix)
            opponent_deck_url: Optional Curiosa.io deck URL for opponent's deck

        Returns:
            dict: {
                "success": True,
                "message": str,
                "match_id": str,
                "elo_changes": {
                    "winner": {"old": int, "new": int, "change": int},
                    "loser": {"old": int, "new": int, "change": int}
                }
            }

        Raises:
            ValueError: If confirmation not found or already processed
            PermissionError: If user is not the opponent on the confirmation
        """
        import time

        # Get confirmation
        confirmation = self.repo.get_confirmation_by_id(confirmation_id)

        if not confirmation:
            raise ValueError(f"Confirmation {confirmation_id} not found")

        # Check if confirmation is still pending
        if confirmation["status"] != "pending":
            raise ValueError(
                f"Confirmation {confirmation_id} is already {confirmation['status']}"
            )

        # Check if confirmation has expired
        if confirmation["expires_at"] < int(time.time()):
            raise ValueError(
                f"Confirmation {confirmation_id} has expired"
            )

        # Verify user is the opponent
        # Compare user IDs directly as strings (supports both Discord numeric and google_ prefixed IDs)
        if not _same_player(confirmation["opponent_discord_id"], opponent_user_id):
            raise PermissionError(
                "You are not authorized to confirm this match report"
            )

        # Update opponent's deck URL if provided
        if opponent_deck_url:
            # Validate deck URL format
            if not is_deck_url(opponent_deck_url):
                raise ValueError(INVALID_DECK_URL_MESSAGE)

            # Determine if opponent is winner or loser (direct string comparison - no normalization)
            is_winner = _same_player(confirmation["winner_discord_id"], opponent_user_id)
            deck_field = "winner_deck_url" if is_winner else "loser_deck_url"

            # Update the deck URL in the database
            conn = self.repo._get_connection()
            cursor = conn.cursor()
            cursor.execute(
                f"UPDATE match_confirmations SET {deck_field} = ? WHERE id = ?",
                (opponent_deck_url, confirmation_id)
            )
            conn.commit()
            conn.close()

            # Also update the local confirmation dict so later code picks up the new URL
            confirmation[deck_field] = opponent_deck_url

            logger.info(
                f"Updated opponent deck URL: confirmation_id={confirmation_id}, "
                f"field={deck_field}, url={opponent_deck_url}"
            )

        if goes_to_ranked_ladder(confirmation):
            result = record_on_ranked_ladder(confirmation, self._get_display_name_for_user)
            self.repo.update_confirmation_status(
                confirmation_id=confirmation_id,
                status="confirmed",
                confirmed_at=int(time.time()),
            )
            return {
                "success": True,
                "message": "Match confirmed and recorded on the ranked ladder.",
                **result,
            }

        # Get player IDs and display names FIRST (before any DB operations)
        from webapp_config import MATCH_RECORDS_DB_PATH
        from repositories.matches import MatchRepository
        import sqlite3

        # Keep IDs as TEXT with google_ prefix intact - no normalization
        reporter_id = str(confirmation["submitter_discord_id"])
        winner_id = str(confirmation["winner_discord_id"])
        loser_id = str(confirmation["loser_discord_id"])

        # Get display names for logging
        winner_name = self._get_display_name_for_user(winner_id)
        loser_name = self._get_display_name_for_user(loser_id)

        # Check if this is a repeat matchup (consecutive games between same players)
        match_repo = MatchRepository()
        winner_last_opponent = match_repo.get_last_opponent(winner_id)
        loser_last_opponent = match_repo.get_last_opponent(loser_id)

        is_repeat_matchup = (
            winner_last_opponent == loser_id or loser_last_opponent == winner_id
        )

        if is_repeat_matchup:
            logger.info(
                f"Repeat matchup detected: {winner_name} vs {loser_name}. "
                f"Match will be recorded but ELO will not be updated."
            )

        # Get deck URLs from confirmation
        winner_deck_url = confirmation.get("winner_deck_url") or "No URL provided"
        loser_deck_url = confirmation.get("loser_deck_url") or "No URL provided"

        # Fetch JSON deck data from Curiosa if URLs are provided
        json_deck_data_winner = "{}"
        json_deck_data_loser = "{}"

        from services.curiosa import CuriosaService
        curiosa = CuriosaService()

        if winner_deck_url and winner_deck_url not in ("No URL provided", "Admin reported match"):
            try:
                logger.info(f"Fetching winner deck data from {winner_deck_url}")
                json_deck_data_winner = curiosa.fetch_deck_data(winner_deck_url)
                if json_deck_data_winner and json_deck_data_winner != "{}":
                    logger.info(f"Successfully fetched winner deck data (length: {len(json_deck_data_winner)})")
                else:
                    logger.warning("Winner deck data fetch returned empty or invalid data")
            except Exception as e:
                logger.error(f"Failed to fetch winner deck data: {e}", exc_info=True)

        if loser_deck_url and loser_deck_url not in ("No URL provided", "Admin reported match"):
            try:
                logger.info(f"Fetching loser deck data from {loser_deck_url}")
                json_deck_data_loser = curiosa.fetch_deck_data(loser_deck_url)
                if json_deck_data_loser and json_deck_data_loser != "{}":
                    logger.info(f"Successfully fetched loser deck data (length: {len(json_deck_data_loser)})")
                else:
                    logger.warning("Loser deck data fetch returned empty or invalid data")
            except Exception as e:
                logger.error(f"Failed to fetch loser deck data: {e}", exc_info=True)

        # Generate sequential match_id for web reports (web_1, web_2, ...)
        try:
            id_conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
            id_cur = id_conn.cursor()
            # Find the highest numeric web_N ID (skip old UUID-based IDs)
            id_cur.execute("SELECT match_id FROM match_reports_web")
            max_num = 0
            for (mid,) in id_cur.fetchall():
                if mid and mid.startswith("web_"):
                    suffix = mid.split("_", 1)[1]
                    try:
                        num = int(suffix)
                        if num > max_num:
                            max_num = num
                    except (ValueError, IndexError):
                        pass  # Skip UUID-based IDs like web_1e190f238831
            next_num = max_num + 1
            id_conn.close()
        except Exception:
            next_num = 1
        match_id = f"web_{next_num}"

        # CRITICAL: Perform all operations in correct order to maintain consistency
        # 1. Update ELO ratings (unless repeat matchup)
        # 2. Create match record in match_reports_web table
        # 3. Mark confirmation as confirmed (LAST - only if everything else succeeds)

        # Determine if this is a casual match (no ELO impact)
        is_casual = confirmation.get("match_type") == "casual"

        # Only casual and community-season games get here (ranked ones go to
        # the ladder above). Paper ELO is gone, so the website record itself
        # carries no rating change; a season game moves its season rating below.
        winner_new_elo = 1500  # Default values for display
        winner_elo_change = 0
        winner_new_event_elo = 1500
        winner_event_elo_change = 0
        loser_new_elo = 1500
        loser_elo_change = 0
        loser_new_event_elo = 1500
        loser_event_elo_change = 0
        event_active = False

        # Create match record in match_reports_web table (uses TEXT for all IDs - no overflow)
        logger.info(f"Connecting to match_records database at: {MATCH_RECORDS_DB_PATH}")
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur = conn.cursor()

        # Verify table exists and log column info for debugging
        try:
            cur.execute("PRAGMA table_info(match_reports_web)")
            columns = cur.fetchall()
            column_names = [col[1] for col in columns]
            logger.info(f"match_reports_web table has {len(column_names)} columns: {', '.join(column_names)}")
        except Exception as e:
            logger.warning(f"Could not check match_reports_web table schema: {e}")

        # Determine winner/loser went_first from submitter-relative "went_first" field
        went_first_raw = confirmation.get("went_first", "Unknown")
        submitter_is_winner = str(reporter_id) == str(winner_id)
        if went_first_raw == "submitter":
            # Submitter went first
            winner_went_first_val = "Yes" if submitter_is_winner else "No"
            loser_went_first_val = "No" if submitter_is_winner else "Yes"
        elif went_first_raw == "opponent":
            # Opponent went first
            winner_went_first_val = "No" if submitter_is_winner else "Yes"
            loser_went_first_val = "Yes" if submitter_is_winner else "No"
        else:
            winner_went_first_val = None
            loser_went_first_val = None

        try:
            # Insert into match_reports_web (all IDs as TEXT to support google_ prefix)
            cur.execute(
                """INSERT INTO match_reports_web
                   (match_id, reporter_id, winner_id, winner_display_name, losser_id, losser_display_name,
                    did_win, timestamp, first_player, match_time, curiosa_url, curiosa_url_winner,
                    curiosa_url_loser, match_comment, json_deck_data, json_deck_data_winner,
                    json_deck_data_loser, winner_elo_change, loser_elo_change, winner_went_first,
                    loser_went_first, source, match_type, season_id,
                    winner_lifetime_elo_after, loser_lifetime_elo_after)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    match_id,         # match_id (UUID-based web_xxx)
                    reporter_id,      # reporter_id (TEXT - keeps google_ prefix)
                    winner_id,        # winner_id (TEXT - keeps google_ prefix)
                    winner_name,      # winner_display_name
                    loser_id,         # losser_id (TEXT - keeps google_ prefix)
                    loser_name,       # losser_display_name
                    True,             # did_win (from winner's perspective)
                    datetime.datetime.now().isoformat(),  # timestamp
                    went_first_raw,   # first_player (legacy: "submitter"/"opponent")
                    0,                # match_time (not tracked in confirmations yet)
                    winner_deck_url,  # curiosa_url (backward compatibility)
                    winner_deck_url,  # curiosa_url_winner
                    loser_deck_url,   # curiosa_url_loser
                    self._merge_comments(confirmation.get("match_comment"), confirmer_comment),  # match_comment
                    "{}",  # json_deck_data: old third copy, no longer written
                    json_deck_data_winner,  # json_deck_data_winner
                    json_deck_data_loser,   # json_deck_data_loser
                    winner_event_elo_change if event_active else 0,  # winner_elo_change
                    loser_event_elo_change if event_active else 0,   # loser_elo_change
                    winner_went_first_val,  # winner_went_first
                    loser_went_first_val,   # loser_went_first
                    "Web",            # source (mark as web-based)
                    confirmation.get("match_type", "ranked"),  # match_type
                    confirmation.get("season_id"),  # season_id (NULL for non-season matches)
                    None,  # no lifetime rating on website-only records
                    None,
                ),
            )

            conn.commit()

        except sqlite3.IntegrityError as e:
            conn.rollback()
            logger.error(
                f"Database integrity error creating web match record:\n"
                f"  Error: {e}\n"
                f"  Match ID: {match_id}\n"
                f"  Reporter ID: {reporter_id}\n"
                f"  Winner ID: {winner_id} ({winner_name})\n"
                f"  Loser ID: {loser_id} ({loser_name})\n"
                f"  Confirmation ID: {confirmation_id}",
                exc_info=True
            )
            raise RuntimeError(f"Failed to create web match record: {e}")
        except sqlite3.OperationalError as e:
            conn.rollback()
            logger.error(
                f"Database operational error (missing column or table?):\n"
                f"  Error: {e}\n"
                f"  DB Path: {MATCH_RECORDS_DB_PATH}\n"
                f"  Hint: Run migrations/create_match_reports_web.py to create the table",
                exc_info=True
            )
            raise RuntimeError(f"Database error: {e}. Please ensure match_reports_web table exists.")
        finally:
            conn.close()

        # Mark confirmation as confirmed ONLY AFTER match record is created successfully
        self.repo.update_confirmation_status(
            confirmation_id=confirmation_id,
            status="confirmed",
            confirmed_at=int(time.time())
        )

        logger.info(
            f"Match confirmed: id={confirmation_id}, match_id={match_id}, "
            f"winner={winner_id} (+{winner_event_elo_change}), loser={loser_id} ({loser_event_elo_change}), "
            f"repeat_matchup={is_repeat_matchup}"
        )

        # Update season ELO if a season was selected during submission
        try:
            stored_season_id = confirmation.get("season_id")
            if stored_season_id:
                from services.seasons import SeasonsService
                season_match_data = {
                    "reporter_id": reporter_id,
                    "winner_id": winner_id,
                    "loser_id": loser_id,
                    "winner_display_name": winner_name,
                    "loser_display_name": loser_name,
                    "did_win": 1,
                    "winner_went_first": winner_went_first_val,
                    "loser_went_first": loser_went_first_val,
                    "match_time": 0,
                    "match_comment": "Web-confirmed match",
                    "curiosa_url_winner": winner_deck_url,
                    "curiosa_url_loser": loser_deck_url,
                    "json_deck_data_winner": json_deck_data_winner,
                    "json_deck_data_loser": json_deck_data_loser,
                    "source": "Web",
                    "match_type": confirmation.get("match_type", "ranked"),
                }
                season_results = SeasonsService().update_season_elos(
                    winner_id, loser_id, match_id,
                    is_repeat_matchup, season_match_data,
                    season_id=stored_season_id,
                )
                if season_results:
                    for sr in season_results:
                        logger.info(
                            f"Season ELO updated: {sr['season_title']} - "
                            f"winner {sr['winner_change']:+d}, loser {sr['loser_change']:+d}"
                        )
        except Exception as e:
            logger.error(f"Season ELO update failed (non-blocking): {e}", exc_info=True)

        # Save played_cards callback for PSO matches (non-blocking)
        _save_played_cards_callback(confirmation, match_id)

        # Customize message based on match type and repeat status
        if is_casual:
            message = "Casual match confirmed and recorded! No rating changes."
        elif is_repeat_matchup:
            message = (
                "Match confirmed and recorded! However, this is a repeat game with the same opponent. "
                "Repeat games do not affect your rating - you must play someone else to gain rating."
            )
        else:
            message = "Match confirmed and recorded!"

        return {
            "success": True,
            "message": message,
            "match_id": match_id,
            "is_repeat_matchup": is_repeat_matchup,
            "elo_changes": {
                "winner": {
                    "old_elo": winner_new_elo - winner_elo_change,
                    "new_elo": winner_new_elo,
                    "change": winner_elo_change,
                    "event_change": winner_event_elo_change if event_active else 0,
                },
                "loser": {
                    "old_elo": loser_new_elo - loser_elo_change,
                    "new_elo": loser_new_elo,
                    "change": loser_elo_change,
                    "event_change": loser_event_elo_change if event_active else 0,
                },
            },
        }

    def create_pso_match_report(
        self,
        winner_id: str,
        loser_id: str,
        winner_deck_url: str,
        loser_deck_url: str,
        winner_name: Optional[str] = None,
        loser_name: Optional[str] = None,
        winner_went_first: Optional[str] = None,
        match_time: Optional[int] = None,
        match_comment: str = "",
        players: Optional[list] = None,
        source: str = PSO_RANKED_SOURCE,
        external_game_id: Optional[str] = None,
        winner_avatar: Optional[str] = None,
        loser_avatar: Optional[str] = None,
    ) -> dict:
        """
        Create a pending match confirmation from a PSO Ranked report
        (or a Four Cores Ranked one: pass ``source``).

        Both players are notified and can dispute within 24 hours.
        Auto-confirms after 24 hours if not disputed.

        With ``external_game_id`` (the platform's own game id) each game is
        its own report: two players may have several waiting at once, and a
        resend of the same game id answers with the report already made
        (``"duplicate": True``) instead of filing it again.

        Args:
            winner_id: Discord user ID of winner
            loser_id: Discord user ID of loser
            winner_deck_url: Winner's deck URL
            loser_deck_url: Loser's deck URL
            winner_name: Optional winner display name
            loser_name: Optional loser display name
            winner_went_first: "y" or "n" or None
            match_time: Match duration in minutes
            match_comment: Optional notes

        Returns:
            dict with confirmation_id, expires_at, etc.
        """
        import time

        winner_id_str = str(winner_id).strip()
        loser_id_str = str(loser_id).strip()

        if winner_id_str == loser_id_str:
            raise ValueError("winner_id and loser_id must be different")

        if external_game_id:
            existing = self.repo.find_by_external_game(source, external_game_id)
            if existing:
                return reported_game_answer(existing, winner_id_str, loser_id_str)
        else:
            # No game id: one waiting report per pair of players for an hour
            has_duplicate = self.repo.check_duplicate_pending(winner_id_str, loser_id_str)
            if has_duplicate:
                raise RuntimeError(
                    "There is already a pending match report between these players."
                )

        # Map went_first to submitter-relative format
        # For PSO, winner is the "submitter"
        if winner_went_first == "y":
            went_first = "submitter"
        elif winner_went_first == "n":
            went_first = "opponent"
        else:
            went_first = None  # Not reported: unknown, not "winner went first"

        # Build comment with match time if provided
        comment_parts = []
        if match_comment:
            comment_parts.append(match_comment)
        if match_time:
            comment_parts.append(f"Match time: {match_time}min")
        full_comment = " | ".join(comment_parts) if comment_parts else ""

        # Normalize played cards from PSO player data
        played_cards_json = None
        if players:
            played_cards = _normalize_played_cards(players)
            if played_cards:
                import json
                played_cards_json = json.dumps(played_cards)

        # Create confirmation with 24h expiry and PSO source
        try:
            confirmation_id = self.repo.create_confirmation(
                submitter_id=winner_id_str,
                opponent_id=loser_id_str,
                winner_id=winner_id_str,
                loser_id=loser_id_str,
                final_life_winner=0,
                final_life_loser=0,
                went_first=went_first,
                winner_deck_url=winner_deck_url,
                loser_deck_url=loser_deck_url,
                match_type="ranked",
                match_comment=full_comment,
                source=source,
                expires_hours=24,
                played_cards=played_cards_json,
                external_game_id=external_game_id or None,
                winner_avatar=winner_avatar,
                loser_avatar=loser_avatar,
            )
        except sqlite3.IntegrityError:
            # The same game id sent twice at once: the other request won
            existing = self.repo.find_by_external_game(source, external_game_id) if external_game_id else None
            if not existing:
                raise
            return reported_game_answer(existing, winner_id_str, loser_id_str)

        expires_at = int(time.time()) + (24 * 60 * 60)

        # Resolve display names
        winner_display = winner_name or self._get_display_name_for_user(winner_id_str)
        loser_display = loser_name or self._get_display_name_for_user(loser_id_str)

        logger.info(
            f"{source} match report created: id={confirmation_id}, "
            f"winner={winner_id_str} ({winner_display}), loser={loser_id_str} ({loser_display})"
        )

        return {
            "success": True,
            "confirmation_id": confirmation_id,
            "expires_at": expires_at,
            "pipeline": "pso_ranked" if source == PSO_RANKED_SOURCE else "four_cores_ranked",
            "game_id": external_game_id or None,
            "winner_avatar": winner_avatar,
            "loser_avatar": loser_avatar,
            "winner": {"user_id": winner_id_str, "display_name": winner_display},
            "loser": {"user_id": loser_id_str, "display_name": loser_display},
            "message": (
                f"{source} match pending confirmation. "
                f"{winner_display} beat {loser_display}. "
                f"Auto-confirms in 24 hours if not disputed."
            ),
        }

    def deny_match_report(
        self, confirmation_id: int, opponent_user_id: str, reason: Optional[str] = None
    ) -> dict:
        """
        Deny/dispute a pending match report.

        This method:
        1. Verifies the confirmation exists and is pending
        2. Verifies the user is the opponent on the confirmation
        3. Marks the confirmation as 'disputed'
        4. Records the optional reason for dispute
        5. No match record is created, no ELO changes

        Args:
            confirmation_id: ID of confirmation to deny
            opponent_user_id: Discord user ID of user denying (must be the opponent)
            reason: Optional reason for dispute

        Returns:
            dict: {
                "success": True,
                "message": str
            }

        Raises:
            ValueError: If confirmation not found or already processed
            PermissionError: If user is not the opponent on the confirmation
        """
        import time

        # Get confirmation
        confirmation = self.repo.get_confirmation_by_id(confirmation_id)

        if not confirmation:
            raise ValueError(f"Confirmation {confirmation_id} not found")

        # Check if confirmation is still pending
        if confirmation["status"] != "pending":
            raise ValueError(
                f"Confirmation {confirmation_id} is already {confirmation['status']}"
            )

        # Check if confirmation has expired
        if confirmation["expires_at"] < int(time.time()):
            raise ValueError(
                f"Confirmation {confirmation_id} has expired"
            )

        # Verify user is the opponent
        # Compare user IDs directly as strings (supports both Discord numeric and google_ prefixed IDs)
        if not _same_player(confirmation["opponent_discord_id"], opponent_user_id):
            raise PermissionError(
                "You are not authorized to deny this match report"
            )

        # Mark confirmation as disputed
        self.repo.update_confirmation_status(
            confirmation_id=confirmation_id,
            status="disputed",
            confirmed_at=int(time.time()),
            dispute_reason=reason
        )

        logger.info(
            f"Match denied: id={confirmation_id}, reason={reason}"
        )

        return {
            "success": True,
            "message": "Match report denied. No changes have been made to ratings."
        }
