"""Player API routes."""

from utils.match_tables import SEASON_MATCH_TABLE, current_season_clause, current_season_id, live_matches
import json
import logging
import sqlite3
import threading
from datetime import datetime, timezone

from flask import Blueprint, Response, jsonify, session, request

import re

from webapp_config import MATCH_RECORDS_DB_PATH, ELO_DB_PATH, VALID_API_KEYS, SEASON_FILTERS, VOICE_TRACKING_STARTED
from services.pilots import is_pilot_active_for_viewer
from services.match import MatchService
from services.replays import own_backfilled_replays, viewable_replays
from repositories.external_matches import ExternalMatchRepository
from repositories.user_profiles import UserProfileRepository
from repositories.profile_views import ProfileViewsRepository
from utils.view_counting import current_visitor_key, viewer_id
from repositories.blocked_users_repo import BlockedUsersRepository
from repositories.voice_only_repo import VoiceOnlyRepository
from repositories.tag_me_repo import TagMeRepository
from repositories.skill_match_repo import SkillMatchRepository
from utils.auth import is_admin, is_moderator, require_auth
from utils.profile_pictures import (
    MAX_UPLOAD_BYTES as MAX_PICTURE_UPLOAD_BYTES,
    PictureError,
    delete_file as delete_picture_file,
    parse as parse_picture,
    process_card as process_card_picture,
    process_upload as process_upload_picture,
    save as save_picture_file,
)
from utils.card_images import attach_images, resolve_card_image
from utils.card_thresholds import add_card_thresholds
from utils.profile_pictures import picture_url
from services.curiosa import deck_url_source, is_deck_url, normalize_deck_url
from services.avatar_elo import (
    get_player_avatar_changes,
    get_player_avatar_elo,
    get_player_lifetime_avatar_elo,
)
from services import provisional
from services import recent_elements as recent_elements_service
from services.elo_gap import current_ratings, pre_match_select, ratings_then
from services.summit_player_numbers import account_id, bot_player_id
from services import deck_store

logger = logging.getLogger(__name__)

players_bp = Blueprint("players", __name__)

# ---------------------------------------------------------------------------
# Card image lookup (module-level cache)
# ---------------------------------------------------------------------------

def _resolve_card_image(card_name: str) -> str | None:
    return resolve_card_image(card_name)


# ---------------------------------------------------------------------------
# Tournament seed cache for similar-deck lookups
# ---------------------------------------------------------------------------

_seed_decks: list | None = None


def _get_seed_decks() -> list:
    """Return cached list of tournament/admin seed DeckRecord objects."""
    global _seed_decks
    if _seed_decks is not None:
        return _seed_decks
    try:
        from repositories.deck_rec_repo import DeckRecRepository
        _seed_decks = DeckRecRepository().load_seed_decks()
    except Exception as e:
        logger.warning("Could not load seed decks for similarity: %s", e)
        _seed_decks = []
    return _seed_decks


def _find_similar_seeds(deck: dict, top_n: int = 5) -> list[dict]:
    """Return the top_n most similar tournament seed decks for a given player deck.

    Uses Jaccard similarity on card name sets across spellbook + atlas sections.
    """
    from services.deck_similarity import jaccard

    # Build card name set from the player's deck
    player_cards: set[str] = set()
    for section in ("spellbook", "atlas"):
        for card in deck.get(section, []) or []:
            if card and card.get("name"):
                player_cards.add(card["name"].strip().lower())

    if not player_cards:
        return []

    player_set = frozenset(player_cards)

    scored = []
    for seed in _get_seed_decks():
        score = jaccard(player_set, seed.card_names)
        if score > 0:
            scored.append((score, seed))

    scored.sort(key=lambda x: x[0], reverse=True)

    result = []
    for score, seed in scored[:top_n]:
        # Resolve avatar image
        avatar_img = None
        if seed.avatar_name:
            avatar_img = _resolve_card_image(seed.avatar_name)

        result.append({
            "deck_id": seed.deck_id,
            "deck_name": seed.deck_name,
            "avatar_name": seed.avatar_name,
            "player_name": seed.player_name,
            "event_name": seed.event_name,
            "curiosa_url": seed.curiosa_url,
            "similarity": round(score, 3),
            "avatar_image": avatar_img,
        })

    return result


def _extract_deck_info(deck_json):
    """Extract avatar name and element list from a deck JSON string."""
    avatar_name = None
    elements = []
    if not deck_json or deck_json in ("{}", ""):
        return avatar_name, elements
    try:
        deck_data = deck_store.loads(deck_json)
        avatar_list = deck_data.get("avatar", [])
        if avatar_list:
            for av in avatar_list:
                if av and av.get("type") == "Avatar" and av.get("name"):
                    avatar_name = av.get("name")
                    break
            if not avatar_name and avatar_list[0] and avatar_list[0].get("name"):
                avatar_name = avatar_list[0].get("name")
        elements_set = set()
        for section in ["spellbook", "sideboard"]:
            for card in deck_data.get(section, []) or []:
                card_elements = card.get("elements", "")
                if card_elements and card_elements != "None":
                    for el in card_elements.split(","):
                        el = el.strip()
                        if el in ("Earth", "Fire", "Water", "Air"):
                            elements_set.add(el)
        elements = sorted(elements_set)
    except (json.JSONDecodeError, KeyError, IndexError, TypeError, AttributeError):
        pass
    return avatar_name, elements


def _side_deck_jsons(row):
    """(player deck JSON, opponent deck JSON) for a profile match row.

    Uses the per-player columns (13 winner, 14 loser). Older games only saved
    json_deck_data (index 2), the winner's deck, so that fills in the
    winner's side when its own column is empty (as the avatar page always did).
    """
    did_win = bool(row[0])
    winner_json = row[13] if len(row) > 13 else None
    loser_json = row[14] if len(row) > 14 else None
    if (not winner_json or winner_json == "{}") and not (loser_json and loser_json != "{}"):
        winner_json = row[2] if len(row) > 2 else None
    return (winner_json, loser_json) if did_win else (loser_json, winner_json)


def _own_match_note(comment, reporter_id, player_id):
    """Extract the current player's own comment, stripping metadata and opponent's notes."""
    if not comment:
        return None
    if comment in ("Web-confirmed match", ""):
        return None
    # Strip deck URL metadata: "User comment | Winner deck: ... | Loser deck: ..."
    parts = comment.split(" | Winner deck:")
    comment = parts[0].strip() if len(parts) > 1 else comment
    if comment.startswith("Winner deck:"):
        return None
    # Merged format from _merge_comments: "reporter comment | Opponent: confirmer comment"
    # Split and return only the current player's portion
    player_is_reporter = str(reporter_id) == str(player_id)
    if " | Opponent: " in comment:
        reporter_part, confirmer_part = comment.split(" | Opponent: ", 1)
        return reporter_part.strip() if player_is_reporter else confirmer_part.strip()
    if comment.startswith("Opponent: "):
        # Only the confirmer commented
        return comment[len("Opponent: "):].strip() if not player_is_reporter else None
    # Only the reporter commented (or bot match with single comment)
    return comment if player_is_reporter else None


LIFETIME_CHANGE_COLUMNS = ("winner_lifetime_elo_change", "loser_lifetime_elo_change")


def _lifetime_change_select(columns):
    """SELECT fragment for the per-match lifetime ELO deltas (NULL when the table predates them)."""
    if all(col in columns for col in LIFETIME_CHANGE_COLUMNS):
        return "winner_lifetime_elo_change, loser_lifetime_elo_change"
    return "NULL as winner_lifetime_elo_change, NULL as loser_lifetime_elo_change"


def _row_lifetime_delta(row, did_win):
    """Lifetime ELO delta for one match row, from the player's side.

    Bot rows carry the lifetime delta at index 25/26. Rows without it (older
    matches, web reports, solo reports) moved lifetime ELO by the event delta,
    which is also how the profile ELO chart reconstructs history.
    """
    lifetime = None
    if len(row) > 26:
        lifetime = row[25] if did_win else row[26]
    if lifetime is None:
        lifetime = row[7] if did_win else row[8]
    return lifetime or 0


# Bot rows from the live table carry each side's Glicko-2 game counts after
# the match from this index on (see provisional.GAMES_COLUMNS)
GAMES_INDEX = 27
_GAMES_KINDS = {"event": 0, "avatar": 2, "lifetime": 4}


def _row_games(row, did_win, kind="event"):
    """The player's side's game count after this match on a ladder, or None (Elo/older rows)."""
    index = GAMES_INDEX + _GAMES_KINDS[kind] + (0 if did_win else 1)
    return row[index] if len(row) > index else None


def _avatar_side_change(avatar_changes, row, did_win, change, hidden):
    """(change, hidden) for one side, using the avatar entry's change in Avatar-mode games.

    ``avatar_changes`` comes from get_player_avatar_changes. Other games keep
    the ``change``/``hidden`` they came with.
    """
    found = avatar_changes.get((str(row["timestamp"]), str(row["winner_id"]), str(row["losser_id"])))
    if found is None:
        return change, hidden
    return (found[0], found[2]) if did_win else (found[1], found[3])


def _row_change_hidden(row, did_win, kind="event") -> bool:
    """True when this match's change on that ladder was made while provisional."""
    return provisional.change_hidden(_row_games(row, did_win, kind))


def _row_lifetime_delta_hidden(row, did_win) -> bool:
    """The lifetime delta _row_lifetime_delta would use is a provisional one."""
    if _row_change_hidden(row, did_win, "lifetime"):
        return True
    has_lifetime = len(row) > 26 and (row[25] if did_win else row[26]) is not None
    return not has_lifetime and _row_change_hidden(row, did_win, "event")


# After the games columns, bot rows carry each side's rating before the game,
# whether the game stored pre-game standings (elo_gap.pre_match_select) and the
# lifetime ladder that rated it ('glicko2' from Season 9 on)
PRE_INDEX = GAMES_INDEX + len(provisional.GAMES_COLUMNS)
LIFETIME_SYSTEM_INDEX = PRE_INDEX + 3


def _history_select(columns):
    """SELECT fragment for the columns from PRE_INDEX on (NULLs where the table lacks them)."""
    system = "lifetime_system" if "lifetime_system" in columns else "NULL AS lifetime_system"
    return f"{pre_match_select(columns)}, {system}"


def _row_era(row):
    """'glicko2' for a game rated on the Glicko-2 lifetime ladder, else 'legacy' (Elo lifetime)."""
    glicko = len(row) > LIFETIME_SYSTEM_INDEX and row[LIFETIME_SYSTEM_INDEX] == "glicko2"
    return "glicko2" if glicko else "legacy"


def _active_event_window():
    """(start_date, end_date) of the active event, or (None, None) when none is running."""
    try:
        conn = sqlite3.connect(str(ELO_DB_PATH))
        row = conn.execute(
            "SELECT start_date, end_date FROM events WHERE is_active = 1 LIMIT 1"
        ).fetchone()
        conn.close()
    except sqlite3.OperationalError:
        return None, None
    if not row or not row[0]:
        return None, None
    return str(row[0]), (str(row[1]) if row[1] else None)


def _attach_replays(entries: list[dict], player_id: str) -> None:
    """Add each match_records match's Play Sorcery Online replay link where the viewer may see it."""
    ids = sorted({e["match_id"] for e in entries})
    if not ids:
        return
    conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
    try:
        placeholders = ",".join("?" * len(ids))
        found = conn.execute(
            f"SELECT rowid, replay_url FROM {live_matches()} WHERE rowid IN ({placeholders})"
            " AND replay_url IS NOT NULL AND replay_url != ''",
            ids,
        ).fetchall()
    except sqlite3.OperationalError:
        found = []  # No replay column yet
    finally:
        conn.close()
    replays = dict(found)
    with_replays = [e for e in entries if replays.get(e["match_id"])]
    allowed = viewable_replays([(player_id, e["opponent_id"]) for e in with_replays])
    for entry, ok in zip(with_replays, allowed):
        if ok:
            entry["replay_url"] = replays[entry["match_id"]]
    # Older games only have the viewer's own replay, from the PSO backfill
    missing = [e for e in entries if not e.get("replay_url")]
    own = own_backfilled_replays(e["match_id"] for e in missing)
    for entry in missing:
        if own.get(entry["match_id"]):
            entry["replay_url"] = own[entry["match_id"]]


@players_bp.route("/deck-snapshot/<int:match_id>/<player_id>")
def deck_snapshot(match_id, player_id):
    """Get deck snapshot for a specific player in a match."""
    # Normalize player_id (strip 'google_' prefix for Google OAuth users)
    player_id_str = str(player_id)
    if player_id_str.startswith("google_"):
        player_id = bot_player_id(player_id_str)  # bot-table id (Summit player number for a Google login that has played)

    # Normalize logged_in_user_id for comparison
    logged_in_user_id = session.get("user_id")
    if logged_in_user_id is not None:
        logged_in_id_str = str(logged_in_user_id)
        if logged_in_id_str.startswith("google_"):
            logged_in_id_str = bot_player_id(logged_in_id_str)  # bot-table id (Summit player number for a Google login that has played)
        is_owner = str(logged_in_id_str) == str(player_id)
    else:
        is_owner = False

    # API key grants access (for server-to-server calls)
    api_key = request.headers.get("X-API-Key")
    if api_key and api_key in VALID_API_KEYS:
        is_owner = True

    # Admins have full access
    if is_admin():
        is_owner = True

    if not is_owner:
        # Check if the player has made deck snapshots public
        profile_repo = UserProfileRepository()
        visibility = profile_repo.get_profile_visibility(str(player_id))
        if not visibility.get("deck_snapshots", False):
            return jsonify({"error": "Unauthorized"}), 403

    try:
        if request.args.get("mode") == "limited":
            result = _limited_deck_snapshot(match_id, player_id)
        else:
            service = MatchService()
            result = service.get_deck_snapshot(match_id, player_id)

        if result is None:
            return jsonify({"error": "Match not found"}), 404

        if "error" in result:
            if "not found" in result["error"].lower():
                return jsonify(result), 404
            return jsonify(result), 400

        # Inject image filenames into card data
        deck = result.get("deck", {})
        for section in ("spellbook", "atlas", "sideboard", "avatar"):
            for card in deck.get(section, []) or []:
                if card and card.get("name"):
                    card["image"] = _resolve_card_image(card["name"])
        add_card_thresholds(deck)

        # Find similar tournament decks
        result["similar_decks"] = _find_similar_seeds(deck)

        return jsonify(result)
    except Exception as e:
        logger.error(f"Error fetching deck snapshot: {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500


@players_bp.route("/players/<player_id>/deck-stats")
def get_deck_stats(player_id):
    """Get detailed stats for a specific deck URL for a player."""
    deck_url = request.args.get("url", "").strip()
    if not deck_url:
        return jsonify({"error": "url parameter required"}), 400

    # Normalize player_id
    player_id_str = str(player_id)
    if player_id_str.startswith("google_"):
        player_id = bot_player_id(player_id_str)

    # Auth: owner or admin only
    logged_in_user_id = session.get("user_id")
    is_owner = False
    if logged_in_user_id is not None:
        logged_in_id_str = str(logged_in_user_id)
        if logged_in_id_str.startswith("google_"):
            logged_in_id_str = bot_player_id(logged_in_id_str)
        is_owner = logged_in_id_str == str(player_id)
    api_key = request.headers.get("X-API-Key")
    if api_key and api_key in VALID_API_KEYS:
        is_owner = True
    if is_admin():
        is_owner = True
    if not is_owner:
        return jsonify({"error": "Unauthorized"}), 403

    # Normalise the target URL the same way the player page does
    deck_url = normalize_deck_url(deck_url)

    conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # Pull every match for this player from both active and archive tables
    all_rows = []
    for table, id_col in [("match_records", "rowid"), ("match_records_archive", "rowid + 1000000000"), ("season_match_records", "rowid")]:
        games_select = provisional.table_games_select(conn, table)
        try:
            cur.execute(
                f"""
                SELECT
                    CASE WHEN winner_id = ? THEN 1 ELSE 0 END as did_win,
                    winner_display_name,
                    losser_display_name,
                    winner_id,
                    losser_id,
                    timestamp,
                    winner_elo_change,
                    loser_elo_change,
                    match_time,
                    {id_col} as match_id,
                    COALESCE(curiosa_url_winner, curiosa_url) as winner_deck_url,
                    curiosa_url_loser as loser_deck_url,
                    json_deck_data_winner as winner_json,
                    json_deck_data_loser as loser_json,
                    winner_went_first,
                    loser_went_first,
                    {games_select}
                FROM {table}
                WHERE winner_id = ? OR losser_id = ?
                ORDER BY timestamp DESC
                """,
                (player_id, player_id, player_id),
            )
            all_rows.extend(cur.fetchall())
        except sqlite3.OperationalError:
            try:
                cur.execute(
                    f"""
                    SELECT
                        CASE WHEN winner_id = ? THEN 1 ELSE 0 END as did_win,
                        winner_display_name,
                        losser_display_name,
                        winner_id,
                        losser_id,
                        timestamp,
                        winner_elo_change,
                        loser_elo_change,
                        match_time,
                        {id_col} as match_id,
                        COALESCE(curiosa_url_winner, curiosa_url) as winner_deck_url,
                        NULL as loser_deck_url,
                        json_deck_data as winner_json,
                        NULL as loser_json,
                        NULL as winner_went_first,
                        NULL as loser_went_first
                    FROM {table}
                    WHERE winner_id = ? OR losser_id = ?
                    ORDER BY timestamp DESC
                    """,
                    (player_id, player_id, player_id),
                )
                all_rows.extend(cur.fetchall())
            except sqlite3.OperationalError:
                pass
    conn.close()

    # Avatar-mode events rate the avatar entry, so its change is the one to show
    avatar_changes = get_player_avatar_changes(player_id, MATCH_RECORDS_DB_PATH)

    wins = 0
    losses = 0
    deck_name = "Unnamed Deck"
    avatar = "Unknown"
    vs_avatars = {}   # opponent_avatar -> {wins, losses}
    on_play = {"wins": 0, "losses": 0}
    on_draw = {"wins": 0, "losses": 0}
    match_history = []
    stored_deck_json = None

    for row in all_rows:
        did_win = row["did_win"]
        player_url = row["winner_deck_url"] if did_win else row["loser_deck_url"]
        if not player_url:
            continue
        # Normalise URL
        player_url = normalize_deck_url(player_url)
        if player_url != deck_url:
            continue

        player_json = row["winner_json"] if did_win else row["loser_json"]
        opp_json = row["loser_json"] if did_win else row["winner_json"]
        opp_name = row["losser_display_name"] if did_win else row["winner_display_name"]
        opp_id = str(row["losser_id"]) if did_win else str(row["winner_id"])
        # Glicko-2: null (with elo_change_hidden) while the player was provisional
        elo_change, change_hidden = provisional.side_change(dict(row), did_win)
        # Avatar-mode games show the avatar entry's change, as the profile does
        elo_change, change_hidden = _avatar_side_change(
            avatar_changes, row, did_win, elo_change, change_hidden)

        # Extract own deck info (use first match that has it)
        if avatar == "Unknown" and player_json and player_json not in ("{}", ""):
            av, _ = _extract_deck_info(player_json)
            if av:
                avatar = av
            try:
                d = deck_store.loads(player_json)
                if d.get("name"):
                    deck_name = d["name"]
            except (json.JSONDecodeError, TypeError):
                pass

        # Store deck JSON for card display
        if stored_deck_json is None and player_json and player_json not in ("{}", ""):
            stored_deck_json = player_json

        opp_avatar, _ = _extract_deck_info(opp_json)
        opp_avatar = opp_avatar or "Unknown"

        if opp_avatar not in vs_avatars:
            vs_avatars[opp_avatar] = {"wins": 0, "losses": 0}
        if did_win:
            wins += 1
            vs_avatars[opp_avatar]["wins"] += 1
        else:
            losses += 1
            vs_avatars[opp_avatar]["losses"] += 1

        # On play / on draw
        went_first_val = row["winner_went_first"] if did_win else row["loser_went_first"]
        if went_first_val is not None:
            on_play_flag = "y" in str(went_first_val).lower()
            bucket = on_play if on_play_flag else on_draw
            if did_win:
                bucket["wins"] += 1
            else:
                bucket["losses"] += 1

        match_history.append({
            "match_id": row["match_id"],
            "date": row["timestamp"],
            "result": "Win" if did_win else "Loss",
            "opponent": opp_name,
            "opponent_id": opp_id,
            "opponent_avatar": opp_avatar,
            "elo_change": elo_change,
            **({"elo_change_hidden": True} if change_hidden else {}),
            "match_time": row["match_time"],
        })

    total = wins + losses
    win_rate = round(wins / total * 100, 1) if total > 0 else 0

    matchups = []
    for opp_av, rec in sorted(vs_avatars.items(), key=lambda x: x[1]["wins"] + x[1]["losses"], reverse=True):
        t = rec["wins"] + rec["losses"]
        matchups.append({
            "opponent_avatar": opp_av,
            "wins": rec["wins"],
            "losses": rec["losses"],
            "total": t,
            "win_rate": round(rec["wins"] / t * 100, 1) if t > 0 else 0,
        })

    def _play_stats(bucket):
        t = bucket["wins"] + bucket["losses"]
        return {"wins": bucket["wins"], "losses": bucket["losses"], "total": t,
                "win_rate": round(bucket["wins"] / t * 100, 1) if t > 0 else 0}

    # Build deck card data with resolved images
    deck_data_response = {}
    if stored_deck_json:
        try:
            deck_data = deck_store.loads(stored_deck_json)
            for section in ("spellbook", "atlas", "sideboard", "avatar"):
                for card in deck_data.get(section, []) or []:
                    if card and card.get("name"):
                        card["image"] = _resolve_card_image(card["name"])
            add_card_thresholds(deck_data)
            deck_data_response = deck_data
        except Exception:
            pass

    return jsonify({
        "deck_name": deck_name,
        "avatar": avatar,
        "url": deck_url,
        "wins": wins,
        "losses": losses,
        "total": total,
        "win_rate": win_rate,
        "matchups": matchups,
        "on_play": _play_stats(on_play),
        "on_draw": _play_stats(on_draw),
        "matches": match_history,
        "deck": deck_data_response,
    })


def _any_display_name(player_id):
    """The player's name from their newest bot match in any period, or None."""
    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
    except sqlite3.OperationalError:
        return None
    try:
        for table in ["match_records", "match_records_archive", "season_match_records"]:
            try:
                row = conn.execute(
                    f"""
                    SELECT CASE WHEN winner_id = ? THEN winner_display_name ELSE losser_display_name END
                    FROM {table}
                    WHERE winner_id = ? OR losser_id = ?
                    ORDER BY timestamp DESC LIMIT 1
                    """,
                    (player_id, player_id, player_id),
                ).fetchone()
            except sqlite3.OperationalError:
                continue
            if row and row[0]:
                return row[0]
    finally:
        conn.close()
    return None


@players_bp.route("/player/<player_id>/avatar/<avatar_name>")
def player_avatar_stats(player_id, avatar_name):
    """Get detailed stats for a specific avatar used by a player."""
    # Normalize player_id
    player_id_str = str(player_id)
    if player_id_str.startswith("google_"):
        player_id = bot_player_id(player_id_str)

    event_filter = request.args.get("event") or "lifetime"

    # Period picker, same choices as the profile: lifetime, the current event
    # (live table), a past event (archive rows with that event_id) or a
    # season_* date range. event_start/end date the external matches.
    tables = [live_matches(), "match_records_archive"]
    archive_event_id = None
    season_range = None
    event_start_date = None
    event_end_date = None
    if event_filter == "current":
        tables = [live_matches()]
        event_start_date, event_end_date = _active_event_window()
    elif event_filter.startswith("season_"):
        season = next((sf for sf in SEASON_FILTERS if sf["id"] == event_filter), None)
        if not season:
            return jsonify({"error": "Unknown period"}), 400
        season_range = (season["start_date"], season["end_date"])
        event_start_date, event_end_date = season_range
    elif event_filter != "lifetime":
        try:
            archive_event_id = int(event_filter)
        except ValueError:
            return jsonify({"error": "Unknown period"}), 400
        # Seasons 1-8 were archived; Season 9 on stays in season_match_records.
        tables = ["match_records_archive", SEASON_MATCH_TABLE]
        try:
            elo_conn = sqlite3.connect(str(ELO_DB_PATH))
            ev_row = elo_conn.execute(
                "SELECT start_date, end_date FROM events WHERE event_id = ?",
                (archive_event_id,),
            ).fetchone()
            elo_conn.close()
            if ev_row:
                event_start_date, event_end_date = ev_row[0], ev_row[1]
        except sqlite3.OperationalError:
            pass

    conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    all_rows = []
    for table in tables:
        date_filter = ""
        params = [player_id, player_id, player_id]
        if archive_event_id is not None:
            date_filter = " AND event_id = ?"
            params.append(archive_event_id)
        elif season_range:
            date_filter = " AND timestamp >= ? AND timestamp <= ?"
            params.extend(season_range)
        elif event_filter == "current":
            # Every season from 9 on shares the live table: name this one.
            date_filter = current_season_clause(conn, table)
        games_select = provisional.table_games_select(conn, table)
        try:
            cur.execute(
                f"""
                SELECT
                    CASE WHEN winner_id = ? THEN 1 ELSE 0 END as did_win,
                    first_player,
                    winner_display_name,
                    losser_display_name,
                    winner_id,
                    losser_id,
                    timestamp,
                    winner_elo_change,
                    loser_elo_change,
                    match_time,
                    rowid as match_id,
                    json_deck_data_winner,
                    json_deck_data_loser,
                    json_deck_data,
                    winner_went_first,
                    loser_went_first,
                    match_type,
                    {games_select}
                FROM {table}
                WHERE (winner_id = ? OR losser_id = ?){date_filter}
                ORDER BY timestamp DESC
                """,
                params,
            )
            all_rows.extend(cur.fetchall())
        except sqlite3.OperationalError:
            try:
                cur.execute(
                    f"""
                    SELECT
                        CASE WHEN winner_id = ? THEN 1 ELSE 0 END as did_win,
                        first_player,
                        winner_display_name,
                        losser_display_name,
                        winner_id,
                        losser_id,
                        timestamp,
                        winner_elo_change,
                        loser_elo_change,
                        match_time,
                        rowid as match_id,
                        NULL as json_deck_data_winner,
                        NULL as json_deck_data_loser,
                        json_deck_data,
                        NULL as winner_went_first,
                        NULL as loser_went_first,
                        NULL as match_type
                    FROM {table}
                    WHERE (winner_id = ? OR losser_id = ?){date_filter}
                    ORDER BY timestamp DESC
                    """,
                    params,
                )
                all_rows.extend(cur.fetchall())
            except sqlite3.OperationalError:
                pass
    conn.close()

    # Also fetch external matches
    external_repo = ExternalMatchRepository()
    external_matches_raw = external_repo.get_player_matches(str(player_id))
    if event_filter != "lifetime":
        def _norm_ts(value):
            return str(value or "")[:19].replace("T", " ")

        def _external_in_period(em):
            ts = _norm_ts(em.get("timestamp"))
            if not ts or not (event_start_date or event_end_date):
                return False  # a period we can't date
            if event_start_date and ts < _norm_ts(event_start_date):
                return False
            if event_end_date and ts > _norm_ts(event_end_date):
                return False
            return True

        external_matches_raw = [em for em in external_matches_raw if _external_in_period(em)]

    # Avatar-mode events rate the avatar entry, so its change is the one to show
    avatar_changes = get_player_avatar_changes(player_id, MATCH_RECORDS_DB_PATH)

    wins = 0
    losses = 0
    on_play = {"wins": 0, "losses": 0}
    on_draw = {"wins": 0, "losses": 0}
    vs_avatars = {}
    match_history = []

    def _get_main_avatar(deck_json):
        """Extract main avatar name from deck JSON string."""
        if not deck_json or deck_json in ("{}", ""):
            return None
        try:
            deck_data = json.loads(deck_json)  # the avatar is on the stub too
            avatar_list = deck_data.get("avatar", [])
            if not avatar_list:
                return None
            for av in avatar_list:
                if av and av.get("type") == "Avatar" and av.get("name"):
                    return av.get("name")
            if avatar_list[0] and avatar_list[0].get("name"):
                return avatar_list[0].get("name")
        except (json.JSONDecodeError, KeyError, IndexError, TypeError):
            pass
        return None

    target_avatar = avatar_name.replace("-", " ")

    for row in all_rows:
        did_win = row["did_win"]
        winner_json = row["json_deck_data_winner"]
        loser_json = row["json_deck_data_loser"]
        legacy_json = row["json_deck_data"]

        # For new schema: use the per-player deck columns
        # For legacy schema: json_deck_data is the WINNER's deck
        player_json = winner_json if did_win else loser_json
        if not player_json or player_json == "{}":
            # Legacy fallback: json_deck_data = winner's deck
            # Only valid for the winner (player who won)
            if did_win:
                player_json = legacy_json

        player_avatar = _get_main_avatar(player_json)
        if not player_avatar or player_avatar.lower() != target_avatar.lower():
            continue

        # Opponent deck: new columns first, then legacy fallback
        opp_json = loser_json if did_win else winner_json
        if not opp_json or opp_json == "{}":
            # Legacy fallback: json_deck_data = winner's deck = opponent's deck when player lost
            if not did_win:
                opp_json = legacy_json
        opp_avatar = _get_main_avatar(opp_json) or "Unknown"
        opp_name = row["losser_display_name"] if did_win else row["winner_display_name"]
        opp_id = str(row["losser_id"]) if did_win else str(row["winner_id"])
        # Glicko-2: null (with elo_change_hidden) while the player was provisional
        elo_change, change_hidden = provisional.side_change(dict(row), did_win)
        # Avatar-mode games show the avatar entry's change, as the profile does
        elo_change, change_hidden = _avatar_side_change(
            avatar_changes, row, did_win, elo_change, change_hidden)

        if did_win:
            wins += 1
        else:
            losses += 1

        if opp_avatar not in vs_avatars:
            vs_avatars[opp_avatar] = {"wins": 0, "losses": 0}
        if did_win:
            vs_avatars[opp_avatar]["wins"] += 1
        else:
            vs_avatars[opp_avatar]["losses"] += 1

        # Play/draw stats - use new columns first, fallback to first_player
        player_on_play = None
        went_first_val = row["winner_went_first"] if did_win else row["loser_went_first"]
        if went_first_val is not None:
            player_on_play = "y" in str(went_first_val).lower()
        else:
            # Fallback to old first_player column (for historical data)
            first_player = row["first_player"]
            if first_player:
                fp_lower = str(first_player).lower()
                if "y" in fp_lower:
                    player_on_play = bool(did_win)
                else:
                    player_on_play = not bool(did_win)

        if player_on_play is True:
            bucket = on_play
            if did_win:
                bucket["wins"] += 1
            else:
                bucket["losses"] += 1
        elif player_on_play is False:
            bucket = on_draw
            if did_win:
                bucket["wins"] += 1
            else:
                bucket["losses"] += 1

        match_type = row["match_type"] if row["match_type"] else "ranked"
        match_history.append({
            "match_id": row["match_id"],
            "date": row["timestamp"],
            "result": "Win" if did_win else "Loss",
            "opponent": opp_name,
            "opponent_id": opp_id,
            "opponent_avatar": opp_avatar,
            "elo_change": elo_change,
            **({"elo_change_hidden": True} if change_hidden else {}),
            "match_time": row["match_time"],
            "match_type": match_type,
            "first_player": "Play" if player_on_play else "Draw" if player_on_play is False else None,
        })

    # Include external matches
    for em in external_matches_raw:
        did_win = str(em["winner_id"]) == str(player_id)
        deck_json = em.get("json_deck_data_winner") if did_win else em.get("json_deck_data_loser")
        player_avatar = _get_main_avatar(deck_json)
        if not player_avatar or player_avatar.lower() != target_avatar.lower():
            continue

        opp_json = em.get("json_deck_data_loser") if did_win else em.get("json_deck_data_winner")
        opp_avatar = _get_main_avatar(opp_json) or "Unknown"
        opp_name = em.get("loser_name", "Unknown") if did_win else em.get("winner_name", "Unknown")

        if did_win:
            wins += 1
        else:
            losses += 1

        if opp_avatar not in vs_avatars:
            vs_avatars[opp_avatar] = {"wins": 0, "losses": 0}
        if did_win:
            vs_avatars[opp_avatar]["wins"] += 1
        else:
            vs_avatars[opp_avatar]["losses"] += 1

        match_history.append({
            "date": em.get("timestamp", ""),
            "result": "Win" if did_win else "Loss",
            "opponent": opp_name,
            "opponent_avatar": opp_avatar,
            "match_type": "external",
        })

    total = wins + losses
    win_rate = round(wins / total * 100, 1) if total > 0 else 0

    matchups = []
    for opp_av, rec in sorted(vs_avatars.items(), key=lambda x: x[1]["wins"] + x[1]["losses"], reverse=True):
        t = rec["wins"] + rec["losses"]
        matchups.append({
            "opponent_avatar": opp_av,
            "wins": rec["wins"],
            "losses": rec["losses"],
            "total": t,
            "win_rate": round(rec["wins"] / t * 100, 1) if t > 0 else 0,
        })

    def _play_draw_stats(bucket):
        t = bucket["wins"] + bucket["losses"]
        return {"wins": bucket["wins"], "losses": bucket["losses"], "total": t,
                "win_rate": round(bucket["wins"] / t * 100, 1) if t > 0 else 0}

    # Resolve the canonical avatar name from the first match (preserves casing)
    display_avatar_name = target_avatar
    if match_history:
        # We already matched, so use the properly cased name from the data
        for row in all_rows:
            did_win = row["did_win"]
            pj = row["json_deck_data_winner"] if did_win else row["json_deck_data_loser"]
            if not pj or pj == "{}":
                pj = row["json_deck_data"]
            av = _get_main_avatar(pj)
            if av and av.lower() == target_avatar.lower():
                display_avatar_name = av
                break

    # Get player name
    player_name = "Unknown"
    if all_rows:
        first = all_rows[0]
        player_name = first["winner_display_name"] if first["did_win"] else first["losser_display_name"]
    elif event_filter != "lifetime":
        # No games in this period: take the name from any of their games
        player_name = _any_display_name(player_id) or player_name

    return jsonify({
        "player_id": player_id,
        "player_name": player_name,
        "avatar": display_avatar_name,
        "wins": wins,
        "losses": losses,
        "total": total,
        "win_rate": win_rate,
        "matchups": matchups,
        "on_play": _play_draw_stats(on_play),
        "on_draw": _play_draw_stats(on_draw),
        "matches": match_history,
        "event_filter": event_filter,
        # This avatar's lifetime avatar ELO entry (shown to everyone here), or
        # null before the player has one (always null before Glicko-2 seasons)
        "lifetime_avatar_elo": _lifetime_avatar_entry(player_id, display_avatar_name),
    })


def _lifetime_avatar_entry(player_id, avatar):
    try:
        entries = get_player_lifetime_avatar_elo(player_id, ELO_DB_PATH, avatar=avatar)
    except Exception:
        logger.exception("Could not load lifetime avatar ELO for %s", player_id)
        return None
    return entries[0] if entries else None


# Columns read for each Limited match (live and archive tables share them)
LIMITED_DETAIL_COLUMNS = (
    "winner_id, winner_display_name, loser_id, loser_display_name, "
    "timestamp, winner_elo_change, loser_elo_change, match_time, "
    "first_player, winner_went_first, loser_went_first, "
    "curiosa_url_winner, curiosa_url_loser, match_comment, reporter_id, "
    "json_deck_data_winner, json_deck_data_loser, winner_run_id, loser_run_id"
)


def _has_deck_json(deck_json):
    return bool(deck_json) and deck_json not in ("{}", "")


def _limited_run_decks(cur, matches):
    """Deck JSON saved on each live arena run, by run id.

    Limited matches usually carry no deck JSON of their own, but the run the
    player entered with does, and a run plays one deck throughout. Archived
    runs keep no deck JSON, and their ids can repeat, so only live runs count.
    """
    run_ids = {rid for m in matches if not m[-1] for rid in (m[18], m[19]) if rid}
    if not run_ids:
        return {}
    marks = ",".join("?" * len(run_ids))
    try:
        cur.execute(
            f"SELECT run_id, json_deck_data FROM limited_arena_runs WHERE run_id IN ({marks})",
            tuple(run_ids),
        )
    except sqlite3.OperationalError:
        return {}
    return {r[0]: r[1] for r in cur.fetchall() if _has_deck_json(r[1])}


def _limited_on_play(went_first, winner_went_first, loser_went_first, did_win):
    """True on the play, False on the draw, None when unknown.

    Admin-reported games save "n" for both players, which means nobody knows.
    """
    w = str(winner_went_first or "").lower()
    lo = str(loser_went_first or "").lower()
    if w in ("y", "n") and lo in ("y", "n"):
        if w == lo:
            return None
        return (w == "y") if did_win else (lo == "y")
    return None


def _limited_match_entry(m, player_id, run_decks, is_owner, visibility):
    """One Limited match in the same shape as a Match History entry.

    Limited games save no voice flag and no replay link, and only this
    season's games can be edited.
    """
    archived = m[-1]
    did_win = str(m[1]) == str(player_id)
    winner_url, loser_url = m[12], m[13]
    winner_json, loser_json = m[16], m[17]
    if not archived:
        if not _has_deck_json(winner_json):
            winner_json = run_decks.get(m[18])
        if not _has_deck_json(loser_json):
            loser_json = run_decks.get(m[19])
    my_json, opp_json = (winner_json, loser_json) if did_win else (loser_json, winner_json)
    my_url = winner_url if did_win else loser_url
    my_avatar, my_elements = _extract_deck_info(my_json)
    opp_avatar, opp_elements = _extract_deck_info(opp_json)

    visibility = visibility or {}
    show_urls = is_owner or visibility.get("deck_urls", False)
    show_snapshots = is_owner or visibility.get("deck_snapshots", False)
    on_play = _limited_on_play(m[9], m[10], m[11], did_win)
    elo_change = (m[6] if did_win else m[7]) or 0

    return {
        # Fields the Limited tab used before (kept for anything reading them)
        "match_id": m[0],
        "winner_id": str(m[1]),
        "winner_name": m[2] or "Unknown",
        "loser_id": str(m[3]),
        "loser_name": m[4] or "Unknown",
        "timestamp": m[5],
        "winner_elo_change": m[6] or 0,
        "loser_elo_change": m[7] or 0,
        # Match History fields
        "opponent": (m[4] if did_win else m[2]) or "Unknown",
        "opponent_id": str(m[3]) if did_win else str(m[1]),
        "result": "Win" if did_win else "Loss",
        "elo_change": elo_change,
        "date": m[5],
        "match_time": m[8] or None,
        "first_player": "Play" if on_play else "Draw" if on_play is False else None,
        "match_type": "limited",
        "player_avatar": my_avatar,
        "deck_elements": my_elements,
        "opponent_avatar": opp_avatar,
        "opponent_elements": opp_elements,
        "player_deck_url": my_url if show_urls and my_url and is_deck_url(str(my_url)) else None,
        # Snapshot links look up live games, so archived ones (ids can repeat) get none
        "has_deck_json": bool(show_snapshots and not archived and _has_deck_json(my_json)),
        "match_comment": _own_match_note(m[14], m[15], player_id) if is_owner else None,
        # Only this season's games can have their note or time edited
        "match_source": "limited" if is_owner and not archived else None,
        "archived": bool(archived),
    }


def _limited_deck_snapshot(match_id, player_id):
    """Deck snapshot for one player in a live Limited match (the match's own
    deck JSON, else the arena run's). Same shape as MatchService.get_deck_snapshot."""
    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        try:
            cur = conn.cursor()
            cur.execute(
                f"SELECT match_id, {LIMITED_DETAIL_COLUMNS} FROM limited_match_records WHERE match_id = ?",
                (match_id,),
            )
            row = cur.fetchone()
            if not row:
                return None
            row = (*row, False)
            run_decks = _limited_run_decks(cur, [row])
        finally:
            conn.close()
    except sqlite3.OperationalError:
        return None
    pid = str(player_id)
    if pid == str(row[1]):
        deck_json = row[16] if _has_deck_json(row[16]) else run_decks.get(row[18])
        player_name, opponent_name, result = row[2], row[4], "Win"
    elif pid == str(row[3]):
        deck_json = row[17] if _has_deck_json(row[17]) else run_decks.get(row[19])
        player_name, opponent_name, result = row[4], row[2], "Loss"
    else:
        return {"error": "Player not found in this match"}
    if not _has_deck_json(deck_json):
        return {"error": "No deck data available for this match"}
    try:
        deck = deck_store.loads(deck_json)
    except (json.JSONDecodeError, TypeError):
        return {"error": "Invalid deck data"}
    return {
        "match_id": match_id,
        "player_name": player_name,
        "opponent_name": opponent_name,
        "result": result,
        "date": row[5],
        "deck": deck,
        "mode": "limited",
    }


def _limited_career_runs(cur, player_id: str) -> dict:
    """Perfect (4-0) and trophy (4 wins) Limited runs across every season.

    ``last_perfect`` / ``last_trophy`` are the newest such run's art (its
    Avatar, or for Spellslinger the costliest spell), from live runs that
    still keep their deck; archived runs keep none.
    """
    counts = {"perfect_runs": 0, "trophy_runs": 0, "last_perfect": None, "last_trophy": None}
    for table in ("limited_arena_runs", "limited_arena_runs_archive"):
        try:
            cur.execute(
                f"""SELECT COALESCE(SUM(CASE WHEN losses = 0 THEN 1 ELSE 0 END), 0), COUNT(*)
                    FROM {table}
                    WHERE user_id = ? AND status = 'completed' AND wins = 4""",
                (player_id,),
            )
            perfect, trophies = cur.fetchone()
            counts["perfect_runs"] += perfect or 0
            counts["trophy_runs"] += trophies or 0
        except sqlite3.OperationalError:
            pass
    from services.limited_run_art import run_art

    for key, extra in (("last_perfect", "AND losses = 0"), ("last_trophy", "")):
        try:
            cur.execute(
                f"""SELECT json_deck_data FROM limited_arena_runs
                    WHERE user_id = ? AND status = 'completed' AND wins = 4 {extra}
                      AND json_deck_data IS NOT NULL AND json_deck_data NOT IN ('', '{{}}')
                    ORDER BY completed_at DESC, run_id DESC LIMIT 1""",
                (player_id,),
            )
            row = cur.fetchone()
        except sqlite3.OperationalError:
            row = None
        if row:
            art = run_art(row[0])
            if art["avatar"] or art["art_image"]:
                counts[key] = art
    return counts


def _get_limited_stats(player_id: str, event_filter: str = "current", is_owner: bool = False,
                       visibility: dict | None = None) -> dict:
    """Fetch limited arena stats for a player from match_records.db and elo.db.

    When event_filter is "lifetime", uses lifetime_elo and includes archived data.
    Otherwise shows current season elo and live data only.
    """
    show_lifetime = event_filter == "lifetime"
    result = {
        "has_data": False,
        "elo": 1500,
        "arena_runs": [],
        "recent_matches": [],
        "total_wins": 0,
        "total_losses": 0,
        "total_matches": 0,
        "win_rate": 0,
        # Career run counts (every season, whatever the period picker says),
        # shown on the profile hero: perfect = 4-0, trophy = 4 wins.
        "perfect_runs": 0,
        "trophy_runs": 0,
        "last_perfect": None,
        "last_trophy": None,
    }

    # Limited ELO from elo.db
    try:
        elo_conn = sqlite3.connect(str(ELO_DB_PATH))
        elo_cur = elo_conn.cursor()
        elo_col = "lifetime_elo" if show_lifetime else "elo"
        elo_cur.execute(f"SELECT {elo_col} FROM limited_elo WHERE user_id = ?", (player_id,))
        row = elo_cur.fetchone()
        if row:
            result["elo"] = row[0]
            result["has_data"] = True
        elo_conn.close()
    except sqlite3.OperationalError:
        pass

    # Arena runs + matches from match_records.db
    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur = conn.cursor()

        # Arena runs (live)
        cur.execute(
            """SELECT run_id, wins, losses, deck_url, status, starting_elo, created_at, completed_at
               FROM limited_arena_runs WHERE user_id = ? ORDER BY created_at DESC""",
            (player_id,),
        )
        all_runs = list(cur.fetchall())

        # Include archived runs for lifetime view
        if show_lifetime:
            try:
                cur.execute(
                    """SELECT original_run_id, wins, losses, deck_url, status, starting_elo, created_at, completed_at
                       FROM limited_arena_runs_archive WHERE user_id = ? ORDER BY created_at DESC""",
                    (player_id,),
                )
                all_runs += list(cur.fetchall())
            except sqlite3.OperationalError:
                pass

        result.update(_limited_career_runs(cur, player_id))

        if all_runs:
            result["has_data"] = True
            result["arena_runs"] = [
                {
                    "run_id": r[0], "wins": r[1], "losses": r[2], "deck_url": r[3],
                    "status": r[4], "starting_elo": r[5],
                    "created_at": r[6][:10] if r[6] else None,
                    "completed_at": r[7][:10] if r[7] else None,
                }
                for r in all_runs
                if is_owner or r[4] != "active"
            ]

        # Recent limited matches (live)
        cur.execute(
            f"""SELECT match_id, {LIMITED_DETAIL_COLUMNS}
               FROM limited_match_records
               WHERE winner_id = ? OR loser_id = ?
               ORDER BY timestamp DESC LIMIT 20""",
            (player_id, player_id),
        )
        matches = [(*r, False) for r in cur.fetchall()]

        # Include archived matches for lifetime view
        if show_lifetime:
            try:
                cur.execute(
                    f"""SELECT original_match_id, {LIMITED_DETAIL_COLUMNS}
                       FROM limited_match_records_archive
                       WHERE winner_id = ? OR loser_id = ?
                       ORDER BY timestamp DESC""",
                    (player_id, player_id),
                )
                matches += [(*r, True) for r in cur.fetchall()]
                matches.sort(key=lambda m: m[5] or "", reverse=True)
                matches = matches[:20]
            except sqlite3.OperationalError:
                pass

        if matches:
            result["has_data"] = True
            # For lifetime, count wins/losses across ALL matches (not just recent 20)
            if show_lifetime:
                try:
                    cur.execute(
                        "SELECT COUNT(*) FROM limited_match_records WHERE winner_id = ?",
                        (player_id,),
                    )
                    total_wins = cur.fetchone()[0]
                    cur.execute(
                        "SELECT COUNT(*) FROM limited_match_records WHERE loser_id = ?",
                        (player_id,),
                    )
                    total_losses = cur.fetchone()[0]
                    try:
                        cur.execute(
                            "SELECT COUNT(*) FROM limited_match_records_archive WHERE winner_id = ?",
                            (player_id,),
                        )
                        total_wins += cur.fetchone()[0]
                        cur.execute(
                            "SELECT COUNT(*) FROM limited_match_records_archive WHERE loser_id = ?",
                            (player_id,),
                        )
                        total_losses += cur.fetchone()[0]
                    except sqlite3.OperationalError:
                        pass
                except sqlite3.OperationalError:
                    total_wins = sum(1 for m in matches if str(m[1]) == str(player_id))
                    total_losses = sum(1 for m in matches if str(m[3]) == str(player_id))
            else:
                total_wins = sum(1 for m in matches if str(m[1]) == str(player_id))
                total_losses = sum(1 for m in matches if str(m[3]) == str(player_id))
            total = total_wins + total_losses
            result["total_wins"] = total_wins
            result["total_losses"] = total_losses
            result["total_matches"] = total
            result["win_rate"] = round(total_wins / total * 100, 1) if total > 0 else 0
            run_decks = _limited_run_decks(cur, matches)
            result["recent_matches"] = [
                _limited_match_entry(m, player_id, run_decks, is_owner, visibility)
                for m in matches
            ]

        conn.close()
    except sqlite3.OperationalError:
        pass

    return result


@players_bp.route("/players/search")
def search_players():
    """Public player search for autocomplete. GET /api/players/search?q=<query>&limit=8"""
    query = request.args.get("q", "").strip()
    if len(query) < 2:
        return jsonify({"players": []})
    limit = min(request.args.get("limit", 8, type=int), 20)
    return jsonify({"players": find_players(query, limit)})


def find_players(query: str, limit: int = 8) -> list[dict]:
    """Players whose name matches query (shared by player search and site search)."""
    try:
        repo = UserProfileRepository()
        results = repo.search_users(query, limit=limit)
        players = []
        seen_ids = set()
        for r in results:
            uid = str(r["user_id"])
            # Normalize for dedupe: google users' match/elo data is keyed
            # on the bare ID (google_ prefix stripped)
            normalized = bot_player_id(uid)
            seen_ids.add(normalized)
            players.append(
                {"user_id": uid, "display_name": r["display_name"], "avatar": r.get("avatar"),
                 "provider": r.get("provider", "discord"),
                 "picture_url": picture_url(r.get("profile_picture"))}
            )

        # Fallback: bot players who have ELO standings but have never logged
        # into the web app (no user_profiles row) should still be searchable
        if len(players) < limit:
            from repositories.elo import EloRepository

            elo_repo = EloRepository()
            for r in elo_repo.search_players_by_name(query, limit=limit):
                uid = str(r["user_id"])
                if uid in seen_ids:
                    continue
                seen_ids.add(uid)
                players.append(
                    {"user_id": uid, "display_name": r["display_name"], "avatar": None, "provider": "discord"}
                )

        return players[:limit]
    except Exception as e:
        logger.error(f"Player search error: {e}")
        return []


def _discord_picture_url(profile):
    """Discord or Google profile picture for a stored profile, else None."""
    if not profile or not profile.get("avatar"):
        return None
    if profile.get("provider") == "google":
        return profile["avatar"]
    return f"https://cdn.discordapp.com/avatars/{profile['user_id']}/{profile['avatar']}.png?size=256"


def _profile_picture_url(profile):
    """The picture the player chose on the site, else their Discord or Google one."""
    if not profile:
        return None
    own = picture_url(profile.get("profile_picture"))
    if own:
        return own
    if not profile.get("avatar"):
        return None
    if profile.get("provider") == "google":
        return profile["avatar"]
    return f"https://cdn.discordapp.com/avatars/{profile['user_id']}/{profile['avatar']}.png?size=256"


def _visible_rating_flags(flags: dict, event_filter, show_lifetime) -> dict:
    """The profile's provisional flags, with lifetime ones only where lifetime ELO shows.

    Visitors see the event rating in place of lifetime ELO (see displayed_elo),
    so the displayed_ flags follow the event rating for them.
    """
    flags = dict(flags)
    if not show_lifetime:
        for key in ("lifetime_provisional", "lifetime_provisional_games"):
            flags.pop(key, None)
        if event_filter == "lifetime":
            flags.pop("displayed_provisional", None)
            flags.pop("displayed_provisional_games", None)
            if "event_provisional" in flags:
                flags["displayed_provisional"] = flags["event_provisional"]
                flags["displayed_provisional_games"] = flags["event_provisional_games"]
    return flags


@players_bp.route("/player/<player_id>")
def player_api(player_id):
    """Get comprehensive player stats and match history.

    Query parameters:
    - event: Filter by event. Values: 'lifetime' (default), 'current', or event_id (int)
    - source: ELO source filter. Values: 'web', 'bot', or 'auto' (default)
    """
    # Store original player_id (with google_ prefix if present)
    original_player_id = account_id(player_id)  # a Summit player number maps back to its google_ login

    # Get source parameter (web, bot, or auto)
    # Default to "bot" for now since all matches are in match_records table
    source = request.args.get("source", "bot")

    # Validate source parameter
    if source not in ("web", "bot"):
        return jsonify({"error": "Invalid source parameter. Must be 'web' or 'bot'"}), 400

    # Normalize player_id for INTEGER-based tables (match_records, overall_standings)
    # Strip 'google_' prefix for these legacy tables
    player_id_normalized = original_player_id
    if original_player_id.startswith("google_"):
        player_id_normalized = bot_player_id(original_player_id)  # bot-table id (Summit player number for a Google login that has played)

    # Keep player_id as string to avoid overflow with large Google OAuth IDs
    # SQLite's type affinity will handle string-to-integer comparison automatically
    # Validate that it's numeric (but don't convert to int)
    try:
        int(player_id_normalized)  # Validate numeric format
    except (ValueError, TypeError):
        return jsonify({"error": "Invalid player ID"}), 400

    event_filter = request.args.get("event", "lifetime")

    conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
    cur = conn.cursor()

    # Count matches and find most recent match in both tables to determine available sources
    has_web_matches = False
    has_bot_matches = False
    most_recent_web = None
    most_recent_bot = None

    # Check for web matches (match_reports_web table with TEXT IDs)
    try:
        cur.execute(
            """
            SELECT COUNT(*), MAX(timestamp) FROM match_reports_web
            WHERE winner_id = ? OR losser_id = ?
            """,
            (original_player_id, original_player_id),
        )
        row = cur.fetchone()
        web_count = row[0]
        most_recent_web = row[1]
        has_web_matches = web_count > 0
    except sqlite3.OperationalError:
        # Table may not exist yet
        pass

    # Check for bot matches (match_records table with INTEGER IDs)
    try:
        cur.execute(
            f"""
            SELECT COUNT(*), MAX(timestamp) FROM {live_matches()}
            WHERE winner_id = ? OR losser_id = ?
            """,
            (player_id_normalized, player_id_normalized),
        )
        row = cur.fetchone()
        bot_count = row[0]
        most_recent_bot = row[1]

        # Also check archive table (matches moved there by !end_event)
        try:
            cur.execute(
                """
                SELECT COUNT(*), MAX(timestamp) FROM match_records_archive
                WHERE winner_id = ? OR losser_id = ?
                """,
                (player_id_normalized, player_id_normalized),
            )
            archive_row = cur.fetchone()
            bot_count += archive_row[0] if archive_row else 0
            # Use the most recent timestamp from either table
            if archive_row and archive_row[1]:
                if not most_recent_bot or archive_row[1] > most_recent_bot:
                    most_recent_bot = archive_row[1]
        except sqlite3.OperationalError:
            # Archive table may not exist yet
            pass

        has_bot_matches = bot_count > 0
    except sqlite3.OperationalError:
        pass

    # Fallback: if requested source has no matches, switch to the other
    if source == "bot" and not has_bot_matches and has_web_matches:
        source = "web"
    elif source == "web" and not has_web_matches and has_bot_matches:
        source = "bot"

    # Determine which tables to query based on event filter and source
    include_current_matches = True  # From match_records or match_reports_web table
    include_archived_matches = True  # From match_records_archive table
    archive_event_id = None  # Specific event to filter in archive
    # season_match_records keeps every season from 9 on (never archived): bot
    # games from it are scoped to this event when one is in view
    live_event_id = None

    # Event date range for filtering web matches (which have no event_id column)
    event_start_date = None
    event_end_date = None

    if event_filter == "current":
        # Only current event matches (from match_records or match_reports_web table)
        include_archived_matches = False
        # Look up active event start_date for web match filtering
        try:
            elo_conn_tmp = sqlite3.connect(str(ELO_DB_PATH))
            elo_cur_tmp = elo_conn_tmp.cursor()
            elo_cur_tmp.execute(
                "SELECT start_date, event_id FROM events WHERE is_active = 1 LIMIT 1"
            )
            ev_row = elo_cur_tmp.fetchone()
            if ev_row:
                event_start_date = ev_row[0]
                live_event_id = ev_row[1]
            elo_conn_tmp.close()
        except sqlite3.OperationalError:
            pass
    elif event_filter != "lifetime":
        if isinstance(event_filter, str) and event_filter.startswith("season_"):
            # Season date-range filter - query both tables by timestamp
            for sf in SEASON_FILTERS:
                if sf["id"] == event_filter:
                    event_start_date = sf["start_date"]
                    event_end_date = sf["end_date"]
                    break
            # For season filters, include both current and archived matches
            # (filter by timestamp, not event_id)
            include_current_matches = True
            include_archived_matches = True
        else:
            # Specific past event - only from archive with that event_id
            try:
                archive_event_id = int(event_filter)
                include_current_matches = False
                # Look up past event date range for web match filtering
                elo_conn_tmp = sqlite3.connect(str(ELO_DB_PATH))
                elo_cur_tmp = elo_conn_tmp.cursor()
                elo_cur_tmp.execute(
                    "SELECT start_date, end_date FROM events WHERE event_id = ?",
                    (archive_event_id,),
                )
                ev_row = elo_cur_tmp.fetchone()
                if ev_row:
                    event_start_date = ev_row[0]
                    event_end_date = ev_row[1]
                elo_conn_tmp.close()
                # Season 9 on: past seasons stay in season_match_records, not the archive
                if live_matches() == "season_match_records":
                    include_current_matches = True
                    live_event_id = archive_event_id
            except (ValueError, TypeError):
                pass  # Invalid event_id, fall back to lifetime
            except sqlite3.OperationalError:
                pass

    rows = []
    is_season_filter = isinstance(event_filter, str) and event_filter.startswith("season_")

    # Choose player ID and table based on source
    if source == "web":
        # Use original_player_id (with google_ prefix) for TEXT-based match_reports_web table
        query_player_id = original_player_id
    else:  # bot
        # Use normalized player_id (without google_ prefix) for INTEGER-based match_records table
        query_player_id = player_id_normalized

    # Query current matches if needed
    # For web source: also query when viewing a past event (filter by date range)
    web_should_query = (source == "web") and (
        include_current_matches or archive_event_id is not None
    )
    if web_should_query:
        # Query match_reports_web table (web-based matches)
        # Build date filter for event scoping
        date_filter = ""
        date_params = (query_player_id, query_player_id, query_player_id)
        if event_start_date:
            date_filter += " AND timestamp >= ?"
            date_params += (event_start_date,)
        if event_end_date:
            date_filter += " AND timestamp <= ?"
            date_params += (event_end_date,)
        try:
            cur.execute(
                f"""
                SELECT
                    CASE WHEN winner_id = ? THEN 1 ELSE 0 END as did_win,
                    first_player,
                    json_deck_data,
                    match_time,
                    winner_display_name,
                    losser_display_name,
                    timestamp,
                    winner_elo_change,
                    loser_elo_change,
                    curiosa_url,
                    winner_id,
                    losser_id,
                    match_id,
                    json_deck_data_winner,
                    json_deck_data_loser,
                    curiosa_url_winner,
                    curiosa_url_loser,
                    winner_went_first,
                    loser_went_first,
                    match_type,
                    winner_lifetime_elo_after,
                    loser_lifetime_elo_after,
                    match_comment,
                    reporter_id
                FROM match_reports_web
                WHERE (winner_id = ? OR losser_id = ?){date_filter}
                ORDER BY timestamp DESC
            """,
                date_params,
            )
            rows = cur.fetchall()
        except sqlite3.OperationalError:
            # Table may not exist yet
            rows = []
    elif include_current_matches:
        # Query match_records table (bot-based matches)
        # Build season date filter for bot matches
        bot_date_filter = ""
        bot_base_params = (query_player_id, query_player_id, query_player_id)
        if is_season_filter and event_start_date and event_end_date:
            bot_date_filter = " AND timestamp >= ? AND timestamp <= ?"
            bot_base_params = (query_player_id, query_player_id, query_player_id, event_start_date, event_end_date)
        # Voice games have been flagged only since the voice queue preference shipped
        cur.execute(f"PRAGMA table_info({live_matches()})")
        record_cols = {c[1] for c in cur.fetchall()}
        if live_event_id is None and event_filter == "current":
            # Between seasons "current" is the season that just ended.
            live_event_id = current_season_id(cur)
        if (live_event_id is not None and live_matches() == "season_match_records"
                and "event_id" in record_cols):
            bot_date_filter += " AND event_id = ?"
            bot_base_params = (*bot_base_params, live_event_id)
        voice_select = "voice" if "voice" in record_cols else "NULL as voice"
        lifetime_change_select = _lifetime_change_select(record_cols)
        games_select = provisional.games_select(record_cols)
        # Try new schema first, fallback to old
        try:
            cur.execute(
                f"""
                SELECT
                    CASE WHEN winner_id = ? THEN 1 ELSE 0 END as did_win,
                    first_player,
                    json_deck_data,
                    match_time,
                    winner_display_name,
                    losser_display_name,
                    timestamp,
                    winner_elo_change,
                    loser_elo_change,
                    curiosa_url,
                    winner_id,
                    losser_id,
                    rowid as match_id,
                    json_deck_data_winner,
                    json_deck_data_loser,
                    curiosa_url_winner,
                    curiosa_url_loser,
                    winner_went_first,
                    loser_went_first,
                    match_type,
                    winner_lifetime_elo_after,
                    loser_lifetime_elo_after,
                    match_comment,
                    reporter_id,
                    {voice_select},
                    {lifetime_change_select},
                    {games_select},
                    {_history_select(record_cols)}
                FROM {live_matches()}
                WHERE (winner_id = ? OR losser_id = ?){bot_date_filter}
                ORDER BY timestamp DESC
            """,
                bot_base_params,
            )
            rows = cur.fetchall()
        except sqlite3.OperationalError:
            # Fallback: try without new columns but with deck columns
            try:
                cur.execute(
                    f"""
                    SELECT
                        CASE WHEN winner_id = ? THEN 1 ELSE 0 END as did_win,
                        first_player,
                        json_deck_data,
                        match_time,
                        winner_display_name,
                        losser_display_name,
                        timestamp,
                        winner_elo_change,
                        loser_elo_change,
                        curiosa_url,
                        winner_id,
                        losser_id,
                        rowid as match_id,
                        json_deck_data_winner,
                        json_deck_data_loser,
                        curiosa_url_winner,
                        curiosa_url_loser,
                        NULL as winner_went_first,
                        NULL as loser_went_first,
                        NULL as match_type,
                        NULL as winner_lifetime_elo_after,
                        NULL as loser_lifetime_elo_after,
                        NULL as match_comment,
                        reporter_id
                    FROM {live_matches()}
                    WHERE (winner_id = ? OR losser_id = ?){bot_date_filter}
                    ORDER BY timestamp DESC
                """,
                    bot_base_params,
                )
                rows = cur.fetchall()
            except sqlite3.OperationalError:
                # Final fallback: minimal columns for very old schema or missing table
                try:
                    cur.execute(
                        f"""
                        SELECT
                            CASE WHEN winner_id = ? THEN 1 ELSE 0 END as did_win,
                            first_player,
                            json_deck_data,
                            match_time,
                            winner_display_name,
                            losser_display_name,
                            timestamp,
                            winner_elo_change,
                            loser_elo_change,
                            curiosa_url,
                            winner_id,
                            losser_id,
                            rowid as match_id,
                            NULL as json_deck_data_winner,
                            NULL as json_deck_data_loser,
                            NULL as curiosa_url_winner,
                            NULL as curiosa_url_loser,
                            NULL as winner_went_first,
                            NULL as loser_went_first,
                            NULL as match_type,
                            NULL as winner_lifetime_elo_after,
                            NULL as loser_lifetime_elo_after,
                            NULL as match_comment,
                            reporter_id
                        FROM {live_matches()}
                        WHERE (winner_id = ? OR losser_id = ?){bot_date_filter}
                        ORDER BY timestamp DESC
                    """,
                        bot_base_params,
                    )
                    rows = cur.fetchall()
                except sqlite3.OperationalError:
                    # Table doesn't exist at all - no bot matches available
                    rows = []

    # Also check archive table for historical matches (if needed based on filter)
    # Note: Archive is only available for bot matches (match_records_archive)
    archived_rows = []
    if include_archived_matches and source == "bot":
        # Build the WHERE clause based on event filter
        if archive_event_id is not None:
            event_filter_clause = " AND event_id = ?"
            query_params = (query_player_id, query_player_id, query_player_id, archive_event_id)
        elif is_season_filter and event_start_date and event_end_date:
            event_filter_clause = " AND timestamp >= ? AND timestamp <= ?"
            query_params = (query_player_id, query_player_id, query_player_id, event_start_date, event_end_date)
        else:
            event_filter_clause = ""
            query_params = (query_player_id, query_player_id, query_player_id)

        cur.execute("PRAGMA table_info(match_records_archive)")
        archive_cols = {c[1] for c in cur.fetchall()}
        archive_voice_select = "voice" if "voice" in archive_cols else "NULL as voice"
        archive_lifetime_select = _lifetime_change_select(archive_cols)
        try:
            cur.execute(
                f"""
                SELECT
                    CASE WHEN winner_id = ? THEN 1 ELSE 0 END as did_win,
                    first_player,
                    json_deck_data,
                    match_time,
                    winner_display_name,
                    losser_display_name,
                    timestamp,
                    winner_elo_change,
                    loser_elo_change,
                    curiosa_url,
                    winner_id,
                    losser_id,
                    rowid + 1000000000 as match_id,
                    json_deck_data_winner,
                    json_deck_data_loser,
                    curiosa_url_winner,
                    curiosa_url_loser,
                    winner_went_first,
                    loser_went_first,
                    NULL as match_type,
                    winner_lifetime_elo_after,
                    loser_lifetime_elo_after,
                    match_comment,
                    reporter_id,
                    {archive_voice_select},
                    {archive_lifetime_select},
                    {provisional.games_select(archive_cols)},
                    {_history_select(archive_cols)}
                FROM match_records_archive
                WHERE (winner_id = ? OR losser_id = ?){event_filter_clause}
                ORDER BY timestamp DESC
            """,
                query_params,
            )
            archived_rows = cur.fetchall()
        except sqlite3.OperationalError:
            # Try without new columns
            try:
                cur.execute(
                    f"""
                    SELECT
                        CASE WHEN winner_id = ? THEN 1 ELSE 0 END as did_win,
                        first_player,
                        json_deck_data,
                        match_time,
                        winner_display_name,
                        losser_display_name,
                        timestamp,
                        winner_elo_change,
                        loser_elo_change,
                        curiosa_url,
                        winner_id,
                        losser_id,
                        rowid + 1000000000 as match_id,
                        json_deck_data_winner,
                        json_deck_data_loser,
                        curiosa_url_winner,
                        curiosa_url_loser,
                        NULL as winner_went_first,
                        NULL as loser_went_first,
                        NULL as match_type,
                        NULL as winner_lifetime_elo_after,
                        NULL as loser_lifetime_elo_after,
                        NULL as match_comment,
                        reporter_id
                    FROM match_records_archive
                    WHERE (winner_id = ? OR losser_id = ?){event_filter_clause}
                    ORDER BY timestamp DESC
                """,
                    query_params,
                )
                archived_rows = cur.fetchall()
            except sqlite3.OperationalError:
                pass  # Archive table may not exist

    conn.close()

    # Combine current and archived matches
    rows = list(rows) + list(archived_rows)

    # Get solo match reports (bot-only)
    solo_rows = []
    if source == "bot":
        try:
            solo_conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
            solo_cur = solo_conn.cursor()

            query = """
                SELECT
                    is_winner,
                    first_player,
                    json_deck_data,
                    match_time,
                    CASE WHEN is_winner THEN reporter_name ELSE opponent_name END,
                    CASE WHEN is_winner THEN opponent_name ELSE reporter_name END,
                    report_date,
                    0,
                    0,
                    curiosa_link,
                    CASE WHEN is_winner THEN reporter_id ELSE 0 END,
                    CASE WHEN is_winner THEN 0 ELSE reporter_id END,
                    rowid,
                    CASE WHEN is_winner THEN json_deck_data ELSE NULL END,
                    CASE WHEN is_winner THEN NULL ELSE json_deck_data END,
                    CASE WHEN is_winner THEN curiosa_link ELSE NULL END,
                    CASE WHEN is_winner THEN NULL ELSE curiosa_link END,
                    NULL as winner_went_first,
                    NULL as loser_went_first
                FROM solo_match_reports
                WHERE reporter_id = ?
                ORDER BY report_date DESC
            """
            solo_cur.execute(query, (query_player_id,))
            solo_rows = solo_cur.fetchall()

            solo_conn.close()
        except Exception as e:
            logger.warning(f"Could not fetch solo_match_reports: {e}")

    all_rows = rows + solo_rows

    # Get player ELO and name from ELO database first
    player_elo = 1500
    event_elo = 1500
    rank = 0
    player_name_from_elo = None
    displayed_elo = 1500  # The ELO to display based on filter
    displayed_rank = 0
    paper_elo = 1500  # Always fetch both for toggle
    online_elo = 1500
    paper_event_elo = 1500
    online_event_elo = 1500

    try:
        elo_conn = sqlite3.connect(str(ELO_DB_PATH))
        elo_cur = elo_conn.cursor()

        # Choose ELO columns based on source
        if source == "web":
            # Query paper ELO from paper_standings table (source of truth for web matches)
            # paper_standings uses TEXT primary key to support google_ prefixed IDs
            try:
                elo_cur.execute(
                    "SELECT paper_elo, user_display_name, paper_event_elo FROM paper_standings WHERE user_id = ?",
                    (original_player_id,),
                )
                paper_row = elo_cur.fetchone()
                if paper_row:
                    player_elo = paper_row[0] if paper_row[0] else 1500
                    player_name_from_elo = paper_row[1]
                    event_elo = paper_row[2] if paper_row[2] else 1500
                    paper_elo = player_elo
                    paper_event_elo = event_elo
                    # Calculate rank based on paper_elo among all paper players
                    elo_cur.execute(
                        "SELECT COUNT(*) FROM paper_standings WHERE paper_elo > ?", (player_elo,)
                    )
                    rank = elo_cur.fetchone()[0] + 1
            except sqlite3.OperationalError:
                pass  # paper_standings table may not exist yet

            # Also get online ELO from overall_standings for the toggle
            try:
                elo_cur.execute(
                    "SELECT online_elo, user_display_name, online_event_elo FROM overall_standings WHERE user_id = ?",
                    (player_id_normalized,),
                )
                online_row = elo_cur.fetchone()
                if online_row:
                    online_elo = online_row[0] if online_row[0] else 1500
                    online_event_elo = online_row[2] if len(online_row) > 2 and online_row[2] else 1500
                    if not player_name_from_elo:
                        player_name_from_elo = online_row[1]
            except sqlite3.OperationalError:
                pass
        else:  # bot
            # Query online ELO columns (bot-based matches)
            try:
                elo_cur.execute(
                    "SELECT online_elo, user_display_name, online_event_elo FROM overall_standings WHERE user_id = ?",
                    (player_id_normalized,),
                )
                elo_row = elo_cur.fetchone()
                if elo_row:
                    player_elo = elo_row[0] if elo_row[0] else 1500
                    player_name_from_elo = elo_row[1]
                    event_elo = elo_row[2] if elo_row[2] else 1500
                    online_elo = player_elo
                    online_event_elo = event_elo
                    elo_cur.execute(
                        "SELECT COUNT(*) FROM overall_standings WHERE online_elo > ?", (player_elo,)
                    )
                    rank = elo_cur.fetchone()[0] + 1
            except sqlite3.OperationalError:
                pass

            # Get paper ELO from paper_standings for the source toggle
            try:
                elo_cur.execute(
                    "SELECT paper_elo, paper_event_elo FROM paper_standings WHERE user_id = ?",
                    (original_player_id,),
                )
                paper_row = elo_cur.fetchone()
                if paper_row:
                    paper_elo = paper_row[0] if paper_row[0] else 1500
                    paper_event_elo = paper_row[1] if paper_row[1] else 1500
            except sqlite3.OperationalError:
                pass

        # Determine displayed ELO/rank based on filter
        if event_filter == "lifetime":
            displayed_elo = player_elo
            displayed_rank = rank
        elif event_filter == "current":
            displayed_elo = event_elo
            # For current event, calculate rank among event participants
            try:
                # Get participants from match records
                match_conn_tmp = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
                match_cur_tmp = match_conn_tmp.cursor()
                if source == "web":
                    match_cur_tmp.execute("""
                        SELECT DISTINCT user_id FROM (
                            SELECT winner_id as user_id FROM match_reports_web WHERE timestamp >= ?
                            UNION
                            SELECT losser_id as user_id FROM match_reports_web WHERE timestamp >= ?
                        )
                    """, (event_start_date or "", event_start_date or ""))
                    web_participants = {str(row[0]) for row in match_cur_tmp.fetchall()}
                    match_conn_tmp.close()

                    elo_cur.execute(
                        "SELECT user_id, paper_event_elo FROM paper_standings WHERE paper_event_elo > ?",
                        (event_elo,),
                    )
                    displayed_rank = sum(1 for r in elo_cur.fetchall() if str(r[0]) in web_participants) + 1
                else:
                    match_cur_tmp.execute(f"""
                        SELECT DISTINCT user_id FROM (
                            SELECT winner_id as user_id FROM {live_matches()} WHERE timestamp >= ?
                            UNION
                            SELECT losser_id as user_id FROM {live_matches()} WHERE timestamp >= ?
                        )
                    """, (event_start_date or "", event_start_date or ""))
                    bot_participants = {row[0] for row in match_cur_tmp.fetchall()}
                    match_conn_tmp.close()

                    elo_cur.execute(
                        "SELECT user_id, online_event_elo FROM overall_standings WHERE online_event_elo > ?",
                        (event_elo,),
                    )
                    displayed_rank = sum(1 for r in elo_cur.fetchall() if r[0] in bot_participants) + 1
            except sqlite3.OperationalError:
                displayed_rank = 0
        elif archive_event_id is not None:
            # Get ELO from archived event standings (bot-only for now)
            try:
                elo_cur.execute(
                    "SELECT final_event_elo, final_rank FROM event_standings_archive WHERE event_id = ? AND user_id = ?",
                    (archive_event_id, player_id_normalized),
                )
                archive_row = elo_cur.fetchone()
                if archive_row:
                    displayed_elo = archive_row[0]
                    displayed_rank = archive_row[1]
            except sqlite3.OperationalError:
                pass  # Table may not exist

        elo_conn.close()
    except sqlite3.OperationalError:
        pass

    # Glicko-2 ladders (Season 9 on): a provisional rating shows no number and
    # no rank, and settled players rank among settled players only
    season_games, lifetime_games = provisional.standings_games(ELO_DB_PATH).get(
        str(player_id_normalized), (0, 0)
    )
    rating_flags = {}  # event_/lifetime_/displayed_ provisional flags
    if provisional.event_is_glicko2(elo_db_path=ELO_DB_PATH):
        if provisional.mark(rating_flags, season_games, prefix="event_"):
            online_event_elo = None
        if source == "bot":
            event_elo = online_event_elo
            if event_filter == "current":
                provisional.mark(rating_flags, season_games, prefix="displayed_")
                displayed_elo = event_elo
                displayed_rank = None if event_elo is None else provisional.settled_rank(
                    event_elo, "online_event_elo", "online_event_games", ELO_DB_PATH
                )
    if provisional.lifetime_is_glicko2(ELO_DB_PATH):
        if provisional.mark(rating_flags, lifetime_games, prefix="lifetime_"):
            online_elo = None
        if source == "bot":
            player_elo = online_elo
            rank = None if online_elo is None else provisional.settled_rank(
                online_elo, "online_elo", "online_games", ELO_DB_PATH
            )
            if event_filter == "lifetime":
                provisional.mark(rating_flags, lifetime_games, prefix="displayed_")
                displayed_elo, displayed_rank = player_elo, rank
    if archive_event_id is not None and source == "bot":
        ladder = provisional.archived_ladder(archive_event_id, ELO_DB_PATH, MATCH_RECORDS_DB_PATH)
        own = next(
            (r for r in ladder or [] if str(r["user_id"]) == str(player_id_normalized)), None
        )
        if own:
            displayed_elo, displayed_rank = own["event_elo"], own["rank"]
            rating_flags["displayed_provisional"] = own["provisional"]
            rating_flags["displayed_provisional_games"] = own["provisional_games"]
    legacy_elo = provisional.legacy_elo(player_id_normalized, ELO_DB_PATH)

    # Get player name - custom_display_name has highest priority
    player_name = None
    profile = None

    # Check custom_display_name first (user explicitly set this)
    try:
        from repositories.user_profiles import UserProfileRepository
        user_repo = UserProfileRepository()
        profile = user_repo.get_by_user_id(original_player_id)
        if not profile and original_player_id != player_id_normalized:
            profile = user_repo.get_by_user_id(player_id_normalized)
        if profile:
            if profile.get("custom_display_name"):
                player_name = profile["custom_display_name"]
            elif not player_name:
                player_name = profile["display_name"]
    except Exception:
        pass

    # Fallback: match records, ELO database
    if not player_name:
        if rows:
            first_match = rows[0]
            player_name = first_match[4] if first_match[0] else first_match[5]
        elif solo_rows:
            player_name = solo_rows[0][4]
        elif player_name_from_elo:
            player_name = player_name_from_elo

    # Fallback: get name from session if it's their profile
    if not player_name:
        logged_in_user_id = session.get("user_id")
        if logged_in_user_id is not None:
            logged_in_id_str = str(logged_in_user_id)
            if logged_in_id_str.startswith("google_"):
                logged_in_id_str = bot_player_id(logged_in_id_str)
            # If viewing their own profile, use session username
            if logged_in_id_str == str(player_id_normalized):
                player_name = session.get("username", "Unknown Player")

    # Player not found if no matches AND not in ELO database AND not in user_profiles AND not the logged-in user
    if not rows and not solo_rows and not player_name_from_elo and not player_name:
        return jsonify({"error": "Player not found"}), 404

    # Default player name if still not set
    if not player_name:
        player_name = "Unknown Player"

    # Fresh Start hides matches from before the reset, but never matches from
    # the current season (they back the player's live rank). Admins always see
    # the full history.
    profile_reset_at = profile.get("profile_reset_at") if profile else None
    reset_cutoff = None
    if profile_reset_at and not is_admin():
        reset_cutoff = profile_reset_at
        try:
            elo_conn_tmp = sqlite3.connect(str(ELO_DB_PATH))
            season_row = elo_conn_tmp.execute(
                "SELECT start_date FROM events WHERE is_active = 1 LIMIT 1"
            ).fetchone()
            elo_conn_tmp.close()
            if season_row and season_row[0]:
                reset_cutoff = min(reset_cutoff, str(season_row[0]))
        except sqlite3.OperationalError:
            pass
        rows = [r for r in rows if r[6] and str(r[6]) >= reset_cutoff]
        solo_rows = [r for r in solo_rows if r[6] and str(r[6]) >= reset_cutoff]
        all_rows = rows + solo_rows

    # Split all_rows into ranked and casual for stats computation.
    # Competitive Unranked games count toward neither: they never touch a
    # player's stats (they only show in Match History).
    def _is_casual_row(row):
        return len(row) > 19 and row[19] in ("casual", "testing")

    def _is_unranked_row(row):
        # Competitive Unranked and Dragonlord Only: no rating, no player stats
        return len(row) > 19 and row[19] in ("unranked", "dragonlord")

    ranked_stat_rows = [r for r in all_rows if not _is_casual_row(r) and not _is_unranked_row(r)]
    casual_stat_rows = [r for r in all_rows if _is_casual_row(r)]

    # Calculate stats (ranked by default)
    total_matches = len(ranked_stat_rows)
    wins = sum(1 for row in ranked_stat_rows if row[0])
    losses = total_matches - wins
    win_rate = (wins / total_matches * 100) if total_matches > 0 else 0

    # Casual stats
    casual_total = len(casual_stat_rows)
    casual_wins = sum(1 for row in casual_stat_rows if row[0])
    casual_losses = casual_total - casual_wins
    casual_win_rate = (casual_wins / casual_total * 100) if casual_total > 0 else 0

    # First player stats (on the play)
    # New columns: winner_went_first (index 17), loser_went_first (index 18)
    # did_win (index 0): 1 if viewed player is winner, 0 if loser
    # Matches without play/draw data are excluded (both functions return False)
    # Filter to only include matches from 2-7-2026 forward for play/draw stats
    cutoff_date = "2026-02-07"
    play_draw_rows = [row for row in ranked_stat_rows if row[6] and str(row[6]) >= cutoff_date]
    casual_play_draw_rows = [row for row in casual_stat_rows if row[6] and str(row[6]) >= cutoff_date]

    def player_was_on_play(row):
        did_win = row[0]
        # Try new columns first (indices 17 and 18)
        winner_went_first = row[17] if len(row) > 17 else None
        loser_went_first = row[18] if len(row) > 18 else None

        # Use new columns if available
        if winner_went_first is not None or loser_went_first is not None:
            if did_win:
                # Player is the winner - check if winner went first
                return winner_went_first and "y" in str(winner_went_first).lower()
            else:
                # Player is the loser - check if loser went first
                return loser_went_first and "y" in str(loser_went_first).lower()

        # Fallback to old first_player column (for historical data)
        first_player = row[1]
        if not first_player:
            return False
        fp_lower = str(first_player).lower()
        # Winner went first
        if "y" in fp_lower:
            return did_win  # Player was on play only if they won
        else:
            # Loser went first
            return not did_win  # Player was on play only if they lost

    first_player_matches = sum(1 for row in play_draw_rows if player_was_on_play(row))
    first_player_wins = sum(1 for row in play_draw_rows if row[0] and player_was_on_play(row))
    first_player_win_rate = (
        (first_player_wins / first_player_matches * 100)
        if first_player_matches > 0
        else 0
    )

    # On the draw stats
    def player_was_on_draw(row):
        did_win = row[0]
        # Try new columns first (indices 17 and 18)
        winner_went_first = row[17] if len(row) > 17 else None
        loser_went_first = row[18] if len(row) > 18 else None

        # Use new columns if available
        if winner_went_first is not None or loser_went_first is not None:
            if did_win:
                # Player is the winner - on draw if winner did NOT go first
                return winner_went_first and "n" in str(winner_went_first).lower()
            else:
                # Player is the loser - on draw if loser did NOT go first
                return loser_went_first and "n" in str(loser_went_first).lower()

        # Fallback to old first_player column (for historical data)
        first_player = row[1]
        if not first_player:
            return False
        fp_lower = str(first_player).lower()
        # Winner went first
        if "y" in fp_lower:
            return not did_win  # Player was on draw only if they lost
        else:
            # Loser went first
            return did_win  # Player was on draw only if they won

    draw_matches = sum(1 for row in play_draw_rows if player_was_on_draw(row))
    draw_wins = sum(1 for row in play_draw_rows if row[0] and player_was_on_draw(row))
    draw_win_rate = (draw_wins / draw_matches * 100) if draw_matches > 0 else 0

    # Casual play/draw stats
    casual_fp_matches = sum(1 for row in casual_play_draw_rows if player_was_on_play(row))
    casual_fp_wins = sum(1 for row in casual_play_draw_rows if row[0] and player_was_on_play(row))
    casual_fp_win_rate = (casual_fp_wins / casual_fp_matches * 100) if casual_fp_matches > 0 else 0
    casual_draw_matches = sum(1 for row in casual_play_draw_rows if player_was_on_draw(row))
    casual_draw_wins = sum(1 for row in casual_play_draw_rows if row[0] and player_was_on_draw(row))
    casual_draw_win_rate = (casual_draw_wins / casual_draw_matches * 100) if casual_draw_matches > 0 else 0

    # Average match time (ranked)
    match_times = [
        float(row[3])
        for row in ranked_stat_rows
        if row[3] and str(row[3]).replace(".", "").isdigit()
    ]
    avg_match_time = sum(match_times) / len(match_times) if match_times else 0

    # Average match time (casual)
    casual_match_times = [
        float(row[3])
        for row in casual_stat_rows
        if row[3] and str(row[3]).replace(".", "").isdigit()
    ]
    casual_avg_match_time = sum(casual_match_times) / len(casual_match_times) if casual_match_times else 0

    # Fetch external matches early so they can feed into avatar/deck stats
    external_repo = ExternalMatchRepository()
    external_matches_raw = external_repo.get_player_matches(str(player_id_normalized))

    # External matches follow the period picker like every other list: only
    # games dated inside the selected period (and after any Fresh Start).
    def _norm_ts(value):
        return str(value or "")[:19].replace("T", " ")

    def _external_in_period(em):
        ts = _norm_ts(em.get("timestamp"))
        if event_filter != "lifetime" and not (event_start_date or event_end_date):
            return False  # a period we can't date
        if (event_start_date or event_end_date or reset_cutoff) and not ts:
            return False
        if event_start_date and ts < _norm_ts(event_start_date):
            return False
        if event_end_date and ts > _norm_ts(event_end_date):
            return False
        if reset_cutoff and ts < _norm_ts(reset_cutoff):
            return False
        return True

    external_matches_raw = [em for em in external_matches_raw if _external_in_period(em)]

    # One record per game in the Ranked Match History table (same rows, same
    # avatar reading), so the Avatars and Matchups tabs only show it differently.
    # Casual, solo-reported and external games have their own lists and stay out.
    avatar_games = []
    # Avatar-mode events rate the avatar entry, so use the change the table shows
    history_avatar_changes = get_player_avatar_changes(player_id_normalized, MATCH_RECORDS_DB_PATH)
    for row in rows:
        if _is_casual_row(row):
            continue
        did_win = row[0]
        winner_json = row[13] if len(row) > 13 else None
        loser_json = row[14] if len(row) > 14 else None
        own_avatar, _ = _extract_deck_info(winner_json if did_win else loser_json)
        opponent_avatar, _ = _extract_deck_info(loser_json if did_win else winner_json)
        elo_change = (row[7] if did_win else row[8]) if len(row) > 8 else None
        if _row_change_hidden(row, did_win):
            elo_change = None  # made while provisional: left out of the sums
        avatar_change = history_avatar_changes.get((str(row[6]), str(row[10]), str(row[11])))
        if avatar_change is not None:
            elo_change = avatar_change[0] if did_win else avatar_change[1]
        avatar_games.append({
            "did_win": bool(did_win),
            "own": own_avatar,
            "opponent": opponent_avatar,
            "timestamp": str(row[6]) if row[6] else None,
            "elo_change": elo_change if isinstance(elo_change, (int, float)) else None,
        })

    # Newest first, so each avatar's form reads left to right from the latest game
    avatar_games.sort(key=lambda g: g["timestamp"] or "", reverse=True)

    avatar_stats = {}
    for g in avatar_games:
        if not g["own"]:
            continue
        stats = avatar_stats.setdefault(
            g["own"], {"wins": 0, "losses": 0, "form": [], "last_played": None, "elo_change": 0}
        )
        stats["wins" if g["did_win"] else "losses"] += 1
        if len(stats["form"]) < 10:
            stats["form"].append("W" if g["did_win"] else "L")
        if not stats["last_played"] and g["timestamp"]:
            stats["last_played"] = g["timestamp"]
        if g["elo_change"]:
            stats["elo_change"] += g["elo_change"]

    avatar_performance = []
    for name, stats in avatar_stats.items():
        total = stats["wins"] + stats["losses"]
        rate = (stats["wins"] / total * 100) if total > 0 else 0
        avatar_performance.append(
            {
                "name": name,
                "wins": stats["wins"],
                "losses": stats["losses"],
                "win_rate": round(rate, 1),
                "form": stats["form"],
                "last_played": stats["last_played"],
                "elo_change": round(stats["elo_change"], 1),
            }
        )
    avatar_performance.sort(key=lambda x: x["wins"] + x["losses"], reverse=True)

    # Avatar-mode events: every avatar the player has an event ELO on, with ranks
    try:
        avatar_elo = get_player_avatar_elo(
            player_id_normalized, event_filter, archive_event_id,
            elo_db_path=ELO_DB_PATH, match_db_path=MATCH_RECORDS_DB_PATH,
        )
    except Exception:
        logger.exception("Could not load avatar event ELO for %s", player_id_normalized)
        avatar_elo = {"elo_mode": "player", "entries": [], "history": {}}
    entries_by_avatar = {e["avatar"]: e for e in avatar_elo["entries"]}
    for perf in avatar_performance:
        entry = entries_by_avatar.get(perf["name"])
        perf["event_elo"] = entry["event_elo"] if entry else None
        perf["event_rank"] = entry["rank"] if entry else None
        if entry and "provisional" in entry:
            perf["event_provisional"] = entry["provisional"]
            perf["event_provisional_games"] = entry["provisional_games"]
        if entry and "decay" in entry:
            perf["event_decay"] = entry["decay"]
            perf["event_decay_in_days"] = entry["decay_in_days"]
            perf["event_decay_paused"] = bool(entry.get("decay_paused"))

    def _matchup_rows(counts):
        result = []
        for name, stats in counts.items():
            total = stats["wins"] + stats["losses"]
            result.append(
                {
                    "opponent_avatar": name,
                    "wins": stats["wins"],
                    "losses": stats["losses"],
                    "win_rate": round(stats["wins"] / total * 100, 1) if total else 0,
                    "total_games": total,
                }
            )
        result.sort(key=lambda x: x["total_games"], reverse=True)
        return result

    # Opponent avatar stats, overall and split by the avatar the player was on
    opponent_avatar_stats = {}
    matchups_by_own = {}
    for g in avatar_games:
        if not g["opponent"]:
            continue
        key = "wins" if g["did_win"] else "losses"
        opponent_avatar_stats.setdefault(g["opponent"], {"wins": 0, "losses": 0})[key] += 1
        if g["own"]:
            matchups_by_own.setdefault(g["own"], {}).setdefault(
                g["opponent"], {"wins": 0, "losses": 0}
            )[key] += 1

    avatar_matchups = _matchup_rows(opponent_avatar_stats)
    avatar_matchups_by_avatar = {own: _matchup_rows(c) for own, c in matchups_by_own.items()}

    # Winrate vs ELO brackets
    # Calculate opponent ELO at match time and group by bracket
    elo_bracket_stats = {
        "1700+": {"wins": 0, "losses": 0},
        "1600-1699": {"wins": 0, "losses": 0},
        "1500-1599": {"wins": 0, "losses": 0},
        "1400-1499": {"wins": 0, "losses": 0},
        "1300-1399": {"wins": 0, "losses": 0},
        "1200-1299": {"wins": 0, "losses": 0},
        "1199 or less": {"wins": 0, "losses": 0},
    }

    # Opponent's rating at the time of each game: stored on newer games (left
    # out while it was still provisional), today's rating for older ones
    try:
        elo_conn = sqlite3.connect(str(ELO_DB_PATH))
        try:
            ratings_now = current_ratings(elo_conn, paper=source == "web", default=None)
        except sqlite3.OperationalError:
            ratings_now = {}
        elo_conn.close()

        # Ranked games only, the same ones as the Ranked Match History table
        for row in (r for r in rows if not _is_casual_row(r)):
            did_win = row[0]
            opponent_id = str(row[11]) if did_win else str(row[10])
            if source != "web" and opponent_id.startswith("google_"):
                opponent_id = opponent_id[7:]

            winner_pre, loser_pre, has_snapshot = (
                row[PRE_INDEX:PRE_INDEX + 3] if len(row) > PRE_INDEX + 2 else (None, None, 0)
            )
            # Today's rating stands in for the opponent only; ours isn't needed
            now = ratings_now.get(opponent_id)
            winner_then, loser_then = ratings_then(
                winner_pre, loser_pre, has_snapshot,
                0 if did_win else now, now if did_win else 0,
            )
            opponent_elo = loser_then if did_win else winner_then

            # If we have opponent ELO, categorize by bracket
            if opponent_elo is not None:
                if opponent_elo >= 1700:
                    bracket = "1700+"
                elif opponent_elo >= 1600:
                    bracket = "1600-1699"
                elif opponent_elo >= 1500:
                    bracket = "1500-1599"
                elif opponent_elo >= 1400:
                    bracket = "1400-1499"
                elif opponent_elo >= 1300:
                    bracket = "1300-1399"
                elif opponent_elo >= 1200:
                    bracket = "1200-1299"
                else:
                    bracket = "1199 or less"

                if did_win:
                    elo_bracket_stats[bracket]["wins"] += 1
                else:
                    elo_bracket_stats[bracket]["losses"] += 1
    except Exception as e:
        logger.error(f"Error calculating ELO bracket stats: {e}", exc_info=True)

    # Format ELO bracket stats for response
    elo_vs_brackets = []
    for bracket, stats in elo_bracket_stats.items():
        total = stats["wins"] + stats["losses"]
        if total > 0:
            bracket_win_rate = (stats["wins"] / total * 100)
            elo_vs_brackets.append({
                "bracket": bracket,
                "wins": stats["wins"],
                "losses": stats["losses"],
                "total": total,
                "win_rate": round(bracket_win_rate, 1)
            })

    # Check ownership
    # Normalize logged_in_user_id for comparison (strip 'google_' prefix if present)
    logged_in_user_id = session.get("user_id")
    if logged_in_user_id is not None:
        logged_in_id_str = str(logged_in_user_id)
        if logged_in_id_str.startswith("google_"):
            logged_in_id_str = bot_player_id(logged_in_id_str)  # bot-table id (Summit player number for a Google login that has played)
        # Compare as strings to avoid overflow with large IDs
        is_owner = logged_in_id_str == str(player_id_normalized)
    else:
        is_owner = False

    # API key grants owner-level access (for server-to-server calls)
    api_key = request.headers.get("X-API-Key")
    if api_key and api_key in VALID_API_KEYS:
        is_owner = True

    # Admins have full access to all player profiles
    if is_admin():
        is_owner = True

    # Build match history with pagination
    # Split rows into ranked and casual based on match_type column (index 19)
    match_history = []
    casual_match_history = []
    sorted_rows = sorted(rows, key=lambda x: x[6] if x[6] else "", reverse=True)

    # Competitive Unranked ("unranked") goes with the non-ranked list, so it
    # never shows as a Ranked game; the Type filter can pick it out on its own.
    # Dragonlord Only ("dragonlord") works the same way.
    NON_RANKED_LIST_TYPES = ("casual", "testing", "unranked", "dragonlord")
    OWN_FILTER_TYPES = ("unranked", "dragonlord")
    ranked_rows = [r for r in sorted_rows if not (len(r) > 19 and r[19] in NON_RANKED_LIST_TYPES)]
    casual_rows = [r for r in sorted_rows if len(r) > 19 and r[19] in NON_RANKED_LIST_TYPES]

    def _player_on_play(row):
        """True on the play, False on the draw, None when the match never recorded it."""
        did_win = bool(row[0])
        winner_went_first = row[17] if len(row) > 17 else None
        loser_went_first = row[18] if len(row) > 18 else None
        if winner_went_first is not None or loser_went_first is not None:
            went_first = winner_went_first if did_win else loser_went_first
            if not went_first:
                return None
            return "y" in str(went_first).lower()
        first_player_val = row[1]
        if not first_player_val:
            return None
        return did_win if "y" in str(first_player_val).lower() else not did_win

    # Matches tab filters. The choices come from every game in the period,
    # so picking one never empties its own dropdown.
    def _row_facts(row):
        did_win = row[0]
        my_json, opp_json = _side_deck_jsons(row)
        my_avatar, _ = _extract_deck_info(my_json)
        opp_avatar, _ = _extract_deck_info(opp_json)
        return {
            "opponent_id": str(row[11]) if did_win else str(row[10]),
            "opponent": row[5] if did_win else row[4],
            "result": "win" if did_win else "loss",
            "avatar": my_avatar,
            "opponent_avatar": opp_avatar,
            "play_draw": {True: "play", False: "draw"}.get(_player_on_play(row)),
        }

    row_facts = {id(r): _row_facts(r) for r in sorted_rows}

    # Card filter: the cards this player played, from saved PSO card data.
    # Only their own cards, and only for viewers who may see their Card Stats.
    card_filter_allowed = source == "bot" and (
        is_owner or UserProfileRepository().get_profile_visibility(player_id_normalized).get("card_stats", False)
    )
    row_cards = {}
    if card_filter_allowed and sorted_rows:
        from services.player_card_stats import archive_original_ids, played_cards_by_match
        played_by_match = played_cards_by_match(MATCH_RECORDS_DB_PATH, player_id_normalized)
        if played_by_match:
            archived = archive_original_ids(MATCH_RECORDS_DB_PATH, player_id_normalized)
            for r in sorted_rows:
                if len(r) <= 12 or not isinstance(r[12], int):
                    continue
                if r[12] >= 1_000_000_000:
                    original = archived.get(r[12] - 1_000_000_000)
                else:
                    original = r[12]
                if original is None:
                    continue
                cards = played_by_match.get((original, str(r[10]), str(r[11])))
                if cards:
                    row_cards[id(r)] = cards
    opponent_games = {}
    opponent_names = {}
    for r in sorted_rows:
        facts = row_facts[id(r)]
        if facts["opponent_id"] in ("None", ""):
            continue
        opponent_games[facts["opponent_id"]] = opponent_games.get(facts["opponent_id"], 0) + 1
        opponent_names.setdefault(facts["opponent_id"], facts["opponent"] or "Unknown")
    filter_options = {
        "opponents": sorted(
            ({"id": oid, "name": opponent_names[oid], "games": n} for oid, n in opponent_games.items()),
            key=lambda o: (-o["games"], str(o["name"]).lower()),
        ),
        "avatars": sorted({row_facts[id(r)]["avatar"] for r in sorted_rows} - {None}),
        "opponent_avatars": sorted({row_facts[id(r)]["opponent_avatar"] for r in sorted_rows} - {None}),
    }
    if card_filter_allowed:
        card_games = {}
        for cards in row_cards.values():
            for name in cards:
                card_games[name] = card_games.get(name, 0) + 1
        filter_options["cards"] = sorted(
            ({"name": n, "games": g} for n, g in card_games.items()), key=lambda c: c["name"].lower()
        )
        filter_options["card_games"] = len(row_cards)
    match_filters = {
        "opponent_id": (request.args.get("opponent") or "").strip(),
        "result": (request.args.get("result") or "").strip().lower(),
        "avatar": (request.args.get("avatar") or "").strip(),
        "opponent_avatar": (request.args.get("opponent_avatar") or "").strip(),
        # Matches with no play/draw recorded only show under "All"
        "play_draw": (request.args.get("play_draw") or "").strip().lower(),
    }
    match_filters = {k: v for k, v in match_filters.items() if v}
    # Games where the player played this card (needs saved PSO card data)
    card_filter = (request.args.get("card") or "").strip() if card_filter_allowed else ""
    if card_filter:
        match_filters["card"] = card_filter

    def _passes_filters(row):
        facts = row_facts[id(row)]
        for k, v in match_filters.items():
            if k == "card":
                if v.lower() not in {c.lower() for c in row_cards.get(id(row), ())}:
                    return False
            elif str(facts[k] or "").lower() != v.lower():
                return False
        return True

    if match_filters:
        ranked_rows = [r for r in ranked_rows if _passes_filters(r)]
        casual_rows = [r for r in casual_rows if _passes_filters(r)]

    # Game type filter (ranked includes Omens; casual includes testing;
    # unranked = Competitive Unranked only)
    game_type = (request.args.get("game_type") or "").strip().lower()
    if game_type == "ranked":
        casual_rows = []
    elif game_type == "casual":
        ranked_rows = []
        casual_rows = [r for r in casual_rows if r[19] not in OWN_FILTER_TYPES]
    elif game_type in OWN_FILTER_TYPES:
        ranked_rows = []
        casual_rows = [r for r in casual_rows if r[19] == game_type]
    else:
        game_type = ""
    if game_type:
        match_filters["game_type"] = game_type

    # combined=1: one Match History list with ranked and casual games together,
    # newest first, paged with `page`. Without it the old split lists are kept.
    combined = request.args.get("combined") == "1"

    def _record(rows_in):
        wins = sum(1 for r in rows_in if r[0])
        return {"wins": wins, "losses": len(rows_in) - wins}

    # Get pagination parameters
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 50, type=int)
    casual_page = request.args.get("casual_page", 1, type=int)

    # Validate pagination parameters
    page = max(1, page)  # Ensure page is at least 1
    per_page = min(max(10, per_page), 100)  # Limit per_page between 10 and 100
    casual_page = max(1, casual_page)

    # Calculate ranked pagination
    if combined:
        in_list = {id(r) for r in ranked_rows} | {id(r) for r in casual_rows}
        list_rows = [r for r in sorted_rows if id(r) in in_list]
    else:
        list_rows = ranked_rows
    total_ranked_matches = len(list_rows)
    total_pages = (total_ranked_matches + per_page - 1) // per_page if total_ranked_matches > 0 else 1
    page = min(page, total_pages)  # Ensure page doesn't exceed total pages

    start_idx = (page - 1) * per_page
    end_idx = start_idx + per_page
    paginated_rows = list_rows[start_idx:end_idx]

    # Calculate casual pagination
    total_casual_matches = len(casual_rows)
    total_casual_pages = (total_casual_matches + per_page - 1) // per_page if total_casual_matches > 0 else 1
    casual_page = min(casual_page, total_casual_pages)

    casual_start_idx = (casual_page - 1) * per_page
    casual_end_idx = casual_start_idx + per_page
    paginated_casual_rows = [] if combined else casual_rows[casual_start_idx:casual_end_idx]

    _clean_match_comment = _own_match_note

    def _top_cut_note(comment):
        """A bracket game's note is site-written, not a player's, so both players
        and visitors see it."""
        if comment and str(comment).startswith("Top cut game"):
            return comment
        return None

    # Profile visibility: needed by _build_match_entry for deck URL/snapshot gating
    profile_repo_vis = UserProfileRepository()
    visibility = profile_repo_vis.get_profile_visibility(player_id_normalized)

    def _match_voice(row):
        """Voice flag for a Discord match; every one before tracking began was a voice game."""
        if source != "bot" or len(row) <= 19:
            return None  # Web-reported and solo matches carry no voice flag
        if len(row) > 24 and row[24]:
            return True
        if row[6] and str(row[6]) < VOICE_TRACKING_STARTED:
            return True
        return False if len(row) > 24 and row[24] is not None else None

    # Avatar-mode events rate the avatar entry, so its change is the one to show
    avatar_changes = history_avatar_changes

    def _build_match_entry(row):
        """Convert a raw DB row into a match history dict."""
        did_win = row[0]
        opponent_name = row[5] if did_win else row[4]
        opponent_id = str(row[11]) if did_win else str(row[10])
        elo_change = row[7] if did_win else row[8]
        change_hidden = _row_change_hidden(row, did_win)
        avatar_change = avatar_changes.get((str(row[6]), str(row[10]), str(row[11])))
        if avatar_change is not None:
            elo_change = avatar_change[0] if did_win else avatar_change[1]
            change_hidden = avatar_change[2] if did_win else avatar_change[3]
        # Avatar ratings at game time, so the table can explain the change:
        # ours before -> after and the opponent's going in (Avatar-mode games only)
        rating_info = {}
        if avatar_change is not None and len(avatar_change) >= 8:
            me, opp = (0, 1) if did_win else (1, 0)
            if not change_hidden and avatar_change[4 + me] is not None:
                rating_info["rating_before"] = avatar_change[4 + me]
                rating_info["rating_after"] = avatar_change[6 + me]
            if avatar_change[2 + opp]:
                rating_info["opponent_rating_provisional"] = True
            elif avatar_change[4 + opp] is not None:
                rating_info["opponent_rating"] = avatar_change[4 + opp]
        # The same game on the player's lifetime avatar rating (Season 9 on;
        # left out while that lifetime entry was provisional)
        if avatar_change is not None and len(avatar_change) >= 16:
            me = 0 if did_win else 1
            if not avatar_change[14 + me] and avatar_change[8 + me] is not None:
                rating_info["lifetime_avatar_change"] = avatar_change[8 + me]
                rating_info["lifetime_avatar_before"] = avatar_change[10 + me]
                rating_info["lifetime_avatar_after"] = avatar_change[12 + me]

        player_deck_url = None
        opponent_deck_url = None

        winner_deck_url = row[15] if len(row) > 15 else None
        loser_deck_url = row[16] if len(row) > 16 else None
        winner_json = row[13] if len(row) > 13 else None
        loser_json = row[14] if len(row) > 14 else None

        player_deck_url_check = winner_deck_url if did_win else loser_deck_url
        player_deck_json = winner_json if did_win else loser_json

        has_deck = False
        has_deck_json = False
        if player_deck_url_check and player_deck_url_check not in (
            "No URL provided",
            "Admin reported match",
            "{}",
            "",
            None,
        ) and is_deck_url(str(player_deck_url_check)):
            has_deck = True
        if player_deck_json and player_deck_json not in ("{}", "", None):
            has_deck = True
            has_deck_json = True

        # Avatars also read old games that only saved the winner's deck, so
        # the table agrees with the Avatar filters
        shown_player_json, shown_opponent_json = _side_deck_jsons(row)
        player_avatar_name, deck_elements = _extract_deck_info(shown_player_json)
        opponent_avatar_name, opponent_elements = _extract_deck_info(shown_opponent_json)

        show_deck_urls = is_owner or visibility.get("deck_urls", False)
        show_deck_snapshots = is_owner or visibility.get("deck_snapshots", False)
        if show_deck_urls:
            player_deck_url = winner_deck_url if did_win else loser_deck_url
            opponent_deck_url = loser_deck_url if did_win else winner_deck_url
        if not show_deck_snapshots:
            has_deck_json = False

        player_on_play = _player_on_play(row)

        return {
            "match_id": row[12],
            "opponent": opponent_name,
            "opponent_id": opponent_id,
            "result": "Win" if did_win else "Loss",
            # Glicko-2: null (with elo_change_hidden) while the player was provisional
            "elo_change": None if change_hidden else (elo_change if elo_change else 0),
            **({"elo_change_hidden": True} if change_hidden else {}),
            **rating_info,
            "date": row[6],
            "first_player": "Play"
            if player_on_play
            else "Draw"
            if player_on_play is False
            else None,
            "match_time": row[3] if row[3] else None,
            "replay_url": None,  # filled in below for matches that have one
            "player_deck_url": player_deck_url,
            "opponent_deck_url": opponent_deck_url,
            "has_deck": has_deck,
            "has_deck_json": has_deck_json,
            "match_type": row[19] if len(row) > 19 and row[19] else "ranked",
            "player_avatar": player_avatar_name,
            "deck_elements": deck_elements,
            "opponent_avatar": opponent_avatar_name,
            "opponent_elements": opponent_elements,
            "match_comment": _top_cut_note(row[22] if len(row) > 22 else None)
            or (_clean_match_comment(
                row[22] if len(row) > 22 else None,
                row[23] if len(row) > 23 else None,
                query_player_id,
            ) if is_owner else None),
            "match_source": source if is_owner else None,
            "voice": _match_voice(row),
        }

    # Solo reports reuse low ids and archived ones are offset, so only rows
    # that came from match_records can carry a replay
    record_entries = []
    for rows_in, out in ((paginated_rows, match_history), (paginated_casual_rows, casual_match_history)):
        for row in rows_in:
            entry = _build_match_entry(row)
            out.append(entry)
            if (source == "bot" and len(row) > 19 and isinstance(row[12], int)
                    and row[12] < 1_000_000_000):
                record_entries.append(entry)
    _attach_replays(record_entries, player_id_normalized)

    # External match pagination (data already fetched above for avatar/deck stats)
    external_page = request.args.get("external_page", 1, type=int)
    external_page = max(1, external_page)
    # The avatar / opponent avatar / result filters narrow the external list
    # too (the player avatar page shows one avatar's games); the other filters
    # need facts external games don't have, so they leave it alone.
    external_filter_keys = ("avatar", "opponent_avatar", "result")
    external_list = external_matches_raw
    if any(k in match_filters for k in external_filter_keys):
        def _external_passes(em):
            did_win = str(em.get("winner_id")) == str(player_id_normalized)
            mine = em.get("json_deck_data_winner") if did_win else em.get("json_deck_data_loser")
            theirs = em.get("json_deck_data_loser") if did_win else em.get("json_deck_data_winner")
            facts = {
                "avatar": _extract_deck_info(mine)[0],
                "opponent_avatar": _extract_deck_info(theirs)[0],
                "result": "win" if did_win else "loss",
            }
            return all(
                str(facts[k] or "").lower() == match_filters[k].lower()
                for k in external_filter_keys if k in match_filters
            )

        external_list = [em for em in external_matches_raw if _external_passes(em)]

    total_external_matches = len(external_list)
    total_external_pages = (total_external_matches + per_page - 1) // per_page if total_external_matches > 0 else 1
    external_page = min(external_page, total_external_pages)
    ext_start = (external_page - 1) * per_page
    ext_end = ext_start + per_page
    paginated_external = external_list[ext_start:ext_end]

    external_match_history = []
    ext_wins = 0
    ext_losses = 0
    for em in external_list:
        if str(em["winner_id"]) == str(player_id_normalized):
            ext_wins += 1
        else:
            ext_losses += 1
    ext_total = ext_wins + ext_losses
    ext_win_rate = (ext_wins / ext_total * 100) if ext_total > 0 else 0

    for em in paginated_external:
        did_win = str(em["winner_id"]) == str(player_id_normalized)
        external_match_history.append({
            "match_id": em["id"],
            "did_win": did_win,
            "winner": em["winner_display_name"] or "Unknown",
            "loser": em["loser_display_name"] or "Unknown",
            "timestamp": em["timestamp"],
            "match_time": em.get("match_time") or 0,
            "source": em.get("source", ""),
            "winner_deck_url": em.get("winner_deck_url"),
            "loser_deck_url": em.get("loser_deck_url"),
        })

    # Build ELO history for the chart.
    # Prefer stored winner_lifetime_elo_after / loser_lifetime_elo_after
    # (index 20/21) when available.  For older matches without that column,
    # fall back to reconstructing by walking forward with event-boundary resets.
    elo_history_source = [r for r in all_rows if not _is_casual_row(r)]
    # Filter to rows with a date and elo_change
    elo_history_source = [
        r for r in elo_history_source
        if r[6] and (r[7] if r[0] else r[8]) is not None
    ]
    # Sort chronologically
    elo_history_source.sort(key=lambda r: r[6])

    # Get event start dates for fallback reconstruction
    event_start_dates = []
    try:
        elo_conn_hist = sqlite3.connect(str(ELO_DB_PATH))
        elo_cur_hist = elo_conn_hist.cursor()
        elo_cur_hist.execute("SELECT start_date FROM events ORDER BY start_date")
        event_start_dates = [row[0] for row in elo_cur_hist.fetchall() if row[0]]
        elo_conn_hist.close()
    except sqlite3.OperationalError:
        pass

    # Walk forward, using stored lifetime ELO when available.
    # Each point carries its era: "legacy" for the Elo lifetime (Seasons 1-8,
    # kept as Legacy ELO) and "glicko2" for games on the Glicko-2 lifetime
    # ladder, which restarted at 1500. The chart draws them apart, so the
    # restart doesn't read as a drop.
    elo = 1500
    event_idx = 0
    era = None
    elo_history = []
    for row in elo_history_source:
        did_win = row[0]
        elo_change = row[7] if did_win else row[8]
        match_date = row[6]
        row_era = _row_era(row)
        if row_era != era and row_era == "glicko2":
            elo = 1500  # the Glicko-2 lifetime ladder starts over
        era = row_era

        # Try stored lifetime_elo_after first (index 20 = winner, 21 = loser)
        stored_elo_after = None
        if len(row) > 21:
            stored_elo_after = row[20] if did_win else row[21]

        if era == "glicko2":
            # Lifetime change, so the tooltip adds up to the lifetime line
            # (a Glicko-2 season's change is a different ladder)
            elo_change = _row_lifetime_delta(row, did_win)
            elo = stored_elo_after if stored_elo_after is not None else elo + elo_change
        elif stored_elo_after is not None:
            elo = stored_elo_after
        else:
            # Fallback: reconstruct using event boundaries
            while event_idx < len(event_start_dates) and match_date >= event_start_dates[event_idx]:
                elo = 1500
                event_idx += 1
            elo += elo_change or 0

        # Glicko-2: no point while lifetime was provisional; a season change
        # made while provisional is null (elo_change_hidden)
        if _row_change_hidden(row, did_win, "lifetime"):
            continue
        opponent_name = row[5] if did_win else row[4]
        point = {
            "date": match_date,
            "elo_change": elo_change,
            "elo_after": round(elo),
            "result": "Win" if did_win else "Loss",
            "opponent": opponent_name,
            "era": era,
        }
        if era == "legacy" and _row_change_hidden(row, did_win):
            point.update(elo_change=None, elo_change_hidden=True)
        elo_history.append(point)

    # Recent decks - group matches by deck URL to calculate win rates and ELO impact.
    # Both ELO figures sum the per-match *lifetime* ELO deltas: "season" over the
    # selected event/season window (the active event when viewing lifetime),
    # "lifetime" over every match in scope.
    recent_decks = []
    deck_stats = {}  # deck_url -> {wins, losses, avatar, deck_name, last_date, elo_*}
    if event_filter == "lifetime":
        season_start, season_end = _active_event_window()
    else:
        season_start, season_end = event_start_date, event_end_date

    def _in_season_window(ts):
        if not season_start or not ts:
            return False
        ts = str(ts)
        return ts >= season_start and (not season_end or ts <= season_end)

    def _new_deck_stats(avatar_name, deck_name, last_date):
        return {
            "wins": 0,
            "losses": 0,
            "avatar": avatar_name,
            "deck_name": deck_name,
            "last_date": last_date,
            "elo_season": 0,
            "elo_lifetime": 0,
            "season_wins": 0,
            "season_losses": 0,
        }

    def _add_deck_result(stats, did_win, ts, lifetime_delta=0):
        stats["wins" if did_win else "losses"] += 1
        stats["elo_lifetime"] += lifetime_delta
        if _in_season_window(ts):
            stats["elo_season"] += lifetime_delta
            stats["season_wins" if did_win else "season_losses"] += 1
        if ts and (not stats["last_date"] or ts > stats["last_date"]):
            stats["last_date"] = ts

    for row in all_rows:
        did_win = row[0]
        winner_deck_url = row[15] if len(row) > 15 else row[9]
        loser_deck_url = row[16] if len(row) > 16 else None
        winner_json = row[13] if len(row) > 13 else row[2]
        loser_json = row[14] if len(row) > 14 else None

        player_deck_url = winner_deck_url if did_win else loser_deck_url
        player_deck_json = winner_json if did_win else loser_json

        if not player_deck_url or player_deck_url in (
            "No URL provided",
            "Admin reported match",
            "{}",
        ) or not is_deck_url(str(player_deck_url)):
            continue

        # Canonical form (drops ?tab=view on Curiosa, keeps ?deck= on PSO)
        player_deck_url = normalize_deck_url(player_deck_url)

        # Initialize deck stats if first time seeing this URL
        if player_deck_url not in deck_stats:
            avatar_name = "Unknown"
            deck_name = "Unnamed Deck"
            if player_deck_json and player_deck_json not in ("", "{}"):
                try:
                    deck_data = deck_store.loads(player_deck_json)
                    if deck_data.get("avatar") and len(deck_data["avatar"]) > 0:
                        avatar_name = deck_data["avatar"][0].get("name", "Unknown")
                    if deck_data.get("name"):
                        deck_name = deck_data["name"]
                except (json.JSONDecodeError, KeyError, IndexError, TypeError):
                    pass

            deck_stats[player_deck_url] = _new_deck_stats(avatar_name, deck_name, row[6])

        # Changes made while provisional (Glicko-2) stay out of the totals
        lifetime_delta = 0 if _row_lifetime_delta_hidden(row, did_win) else _row_lifetime_delta(row, did_win)
        _add_deck_result(deck_stats[player_deck_url], did_win, row[6], lifetime_delta)

    # Include external matches in recent decks
    for em in external_matches_raw:
        did_win = str(em["winner_id"]) == str(player_id_normalized)
        player_deck_url = em.get("winner_deck_url") if did_win else em.get("loser_deck_url")
        player_deck_json = em.get("json_deck_data_winner") if did_win else em.get("json_deck_data_loser")

        if not player_deck_url or not is_deck_url(str(player_deck_url)):
            continue

        player_deck_url = normalize_deck_url(player_deck_url)

        if player_deck_url not in deck_stats:
            avatar_name = "Unknown"
            deck_name = "Unnamed Deck"
            if player_deck_json and player_deck_json not in ("", "{}"):
                try:
                    deck_data = deck_store.loads(player_deck_json)
                    if deck_data.get("avatar") and len(deck_data["avatar"]) > 0:
                        avatar_name = deck_data["avatar"][0].get("name", "Unknown")
                    if deck_data.get("name"):
                        deck_name = deck_data["name"]
                except (json.JSONDecodeError, KeyError, IndexError, TypeError):
                    pass
            deck_stats[player_deck_url] = _new_deck_stats(avatar_name, deck_name, em.get("timestamp"))

        # External matches carry no ELO, so they only count toward the record
        _add_deck_result(deck_stats[player_deck_url], did_win, em.get("timestamp"))

    # Convert to list and sort by most recent usage
    for deck_url, stats in sorted(deck_stats.items(), key=lambda x: x[1]["last_date"] or "", reverse=True):
        total_games = stats["wins"] + stats["losses"]
        deck_win_rate = (stats["wins"] / total_games * 100) if total_games > 0 else 0

        recent_decks.append(
            {
                "url": deck_url,
                "avatar": stats["avatar"],
                "deck_name": stats["deck_name"],
                "date": stats["last_date"],
                "wins": stats["wins"],
                "losses": stats["losses"],
                "win_rate": round(deck_win_rate, 1),
                "total_games": total_games,
                # None when no season/event window applies (e.g. between seasons)
                "elo_season": round(stats["elo_season"]) if season_start else None,
                "elo_lifetime": round(stats["elo_lifetime"]),
                "season_wins": stats["season_wins"],
                "season_losses": stats["season_losses"],
            }
        )

        if len(recent_decks) >= 10:
            break

    # Recorded games (owner only)
    recorded_games = []
    sorted_solo_rows = sorted(
        solo_rows, key=lambda x: x[6] if x[6] else "", reverse=True
    )
    for row in sorted_solo_rows[:50]:
        did_win = row[0]
        opponent_name = row[5]
        deck_url = row[9]

        recorded_games.append(
            {
                "report_id": row[12],
                "opponent": opponent_name,
                "result": "Win" if did_win else "Loss",
                "date": row[6],
                "first_player": "Play"
                if row[1] and "y" in str(row[1]).lower()
                else "Draw",
                "match_time": row[3] if row[3] else None,
                "deck_url": deck_url,
            }
        )

    # Check if user has set a custom display name (reuse profile fetched earlier)
    has_custom_display_name = bool(profile and profile.get("custom_display_name")) if profile else False
    display_name_prompt_dismissed = bool(profile and profile.get("display_name_prompt_dismissed_at"))

    # Fetch limited arena stats
    limited_stats = _get_limited_stats(player_id_normalized, event_filter, is_owner=is_owner, visibility=visibility)

    # Fetch pending match confirmations for this player
    pending_match_entries = []
    try:
        from repositories.match_confirmation import MatchConfirmationRepository
        confirmation_repo = MatchConfirmationRepository()
        pending_confirmations = confirmation_repo.get_all_pending_for_player(player_id_normalized)
        # Also check with google_ prefix
        if not str(player_id_normalized).startswith("google_"):
            pending_confirmations += confirmation_repo.get_all_pending_for_player(f"google_{player_id_normalized}")
        else:
            numeric_id = str(player_id_normalized)[7:]
            pending_confirmations += confirmation_repo.get_all_pending_for_player(numeric_id)
        # Deduplicate
        seen_ids = set()
        unique_pending = []
        for c in pending_confirmations:
            if c["id"] not in seen_ids:
                seen_ids.add(c["id"])
                unique_pending.append(c)

        from repositories.user_profiles import UserProfileRepository
        user_profile_repo = UserProfileRepository()
        for c in unique_pending:
            is_winner = str(c["winner_discord_id"]) == str(player_id_normalized)
            opponent_id = c["loser_discord_id"] if is_winner else c["winner_discord_id"]
            # Get opponent display name
            opponent_name = None
            try:
                opp_profile = user_profile_repo.get_by_user_id(str(opponent_id))
                if opp_profile:
                    opponent_name = opp_profile["display_name"]
            except Exception:
                pass
            if not opponent_name:
                opponent_name = f"User {opponent_id}"

            pending_match_entries.append({
                "confirmation_id": c["id"],
                "opponent_id": str(opponent_id),
                "opponent_name": opponent_name,
                "result": "Win" if is_winner else "Loss",
                "status": "pending",
                "source": c.get("source") or "Web",
                "match_type": c.get("match_type", "ranked"),
                "created_at": c["created_at"],
                "expires_at": c["expires_at"],
                "is_submitter": str(c["submitter_discord_id"]) == str(player_id_normalized),
            })
    except Exception as e:
        logger.warning(f"Failed to fetch pending confirmations for player {player_id_normalized}: {e}")

    admin = is_admin()
    show_lifetime = admin or is_owner

    # Avatars the player hid from their profile: gone for visitors, flagged for
    # the owner and admins so they can show them again. Nothing is deleted.
    try:
        hidden_avatars = set(UserProfileRepository().get_hidden_avatars(player_id_normalized))
    except Exception:
        hidden_avatars = set()
    try:
        hidden_badges = UserProfileRepository().get_hidden_badges(player_id_normalized)
        shown_badges = UserProfileRepository().get_shown_badges(player_id_normalized)
    except Exception:
        hidden_badges, shown_badges = [], None
    if hidden_avatars:
        if is_owner:
            for perf in avatar_performance:
                perf["hidden"] = perf["name"] in hidden_avatars
        else:
            avatar_performance = [p for p in avatar_performance if p["name"] not in hidden_avatars]
            avatar_matchups_by_avatar = {
                k: v for k, v in avatar_matchups_by_avatar.items() if k not in hidden_avatars
            }

    def _section_visible(section_key):
        """Return True if the section should be shown to the current viewer."""
        if is_owner:
            return True
        return visibility.get(section_key, False)

    # Lifetime avatar ELO (Glicko-2, first Glicko-2 season on): the owner and
    # admins always see it; other viewers once the lifetime_avatar_ratings
    # pilot is on for them (hidden avatars stay hidden from visitors). Empty
    # before that season. The player's own lifetime ELO keeps its
    # owner/admin-only rule above.
    lifetime_avatar_elo = []
    try:
        if show_lifetime or is_pilot_active_for_viewer("lifetime_avatar_ratings"):
            lifetime_avatar_elo = [
                e for e in get_player_lifetime_avatar_elo(player_id_normalized, ELO_DB_PATH)
                if is_owner or e["avatar"] not in hidden_avatars
            ]
    except Exception:
        logger.exception("Could not load lifetime avatar ELO for %s", player_id_normalized)

    return jsonify(
        {
            "id": player_id_normalized,
            "name": player_name,
            "avatar_url": _profile_picture_url(profile),
            # "discord" | "card" | "upload", and the card for card art (its credit)
            "picture_kind": (parse_picture(profile.get("profile_picture")) or {}).get("kind", "discord")
            if profile else "discord",
            "picture_card": (parse_picture(profile.get("profile_picture")) or {}).get("card")
            if profile else None,
            "elo": player_elo if show_lifetime else None,
            # Seasons 1-8 lifetime ELO, frozen when lifetime moved to Glicko-2
            "legacy_elo": legacy_elo if show_lifetime else None,
            "event_elo": event_elo,
            "displayed_elo": displayed_elo if event_filter != "lifetime" or show_lifetime else event_elo,
            "rank": rank if show_lifetime else None,
            "displayed_rank": displayed_rank if event_filter != "lifetime" or show_lifetime else 0,
            # Glicko-2 only: event_provisional(_games), lifetime_provisional(_games)
            # and displayed_provisional(_games) for whichever rating displayed_elo is
            **_visible_rating_flags(rating_flags, event_filter, show_lifetime),
            "event_filter": event_filter,
            "wins": wins,
            "losses": losses,
            "win_rate": round(win_rate, 1),
            "on_play_wins": first_player_wins,
            "on_play_matches": first_player_matches,
            "on_play_win_rate": round(first_player_win_rate, 1),
            "on_draw_wins": draw_wins,
            "on_draw_matches": draw_matches,
            "on_draw_win_rate": round(draw_win_rate, 1),
            "avg_match_time": round(avg_match_time, 1),
            "casual_stats": {
                "wins": casual_wins,
                "losses": casual_losses,
                "win_rate": round(casual_win_rate, 1),
                "total": casual_total,
                "avg_match_time": round(casual_avg_match_time, 1),
                "on_play_wins": casual_fp_wins,
                "on_play_matches": casual_fp_matches,
                "on_play_win_rate": round(casual_fp_win_rate, 1),
                "on_draw_wins": casual_draw_wins,
                "on_draw_matches": casual_draw_matches,
                "on_draw_win_rate": round(casual_draw_win_rate, 1),
            },
            "avatar_performance": avatar_performance if _section_visible("avatar_performance") else [],
            # Avatar-mode events: one event ELO per avatar (empty in Player mode).
            # The per-avatar ELOs and ranks are public like the event ladder; the
            # graph follows the ELO history section's visibility.
            "avatar_event_elo": {
                "elo_mode": avatar_elo["elo_mode"],
                "event_name": avatar_elo.get("event_name"),
                "entries": avatar_elo["entries"],
                "history": avatar_elo["history"] if _section_visible("elo_history") else {},
            },
            # [{avatar, elo, games, rank, provisional, provisional_games}]; elo and
            # rank are null while provisional (rank counts settled entries only)
            "lifetime_avatar_elo": lifetime_avatar_elo,
            "avatar_matchups": avatar_matchups if _section_visible("avatar_matchups") else [],
            "avatar_matchups_by_avatar": avatar_matchups_by_avatar if _section_visible("avatar_matchups") else {},
            "recent_decks": recent_decks if _section_visible("recent_decks") else [],
            "elo_history": elo_history if _section_visible("elo_history") else [],
            "matches": match_history,
            "casual_matches": casual_match_history,
            "external_stats": {
                "wins": ext_wins,
                "losses": ext_losses,
                "win_rate": round(ext_win_rate, 1),
                "total": ext_total,
            },
            "external_matches": external_match_history,
            "external_pagination": {
                "current_page": external_page,
                "per_page": per_page,
                "total_matches": total_external_matches,
                "total_pages": total_external_pages,
                "has_previous": external_page > 1,
                "has_next": external_page < total_external_pages,
            },
            "pending_matches": pending_match_entries,
            "recorded_games": recorded_games if _section_visible("recorded_games") else [],
            "is_owner": is_owner,
            "is_admin": is_admin(),
            # Badge keys the player keeps off their hero card (badges are public anyway)
            "hidden_badges": hidden_badges,
            # The hero card badges the player picked; None = their best 3
            "shown_badges": shown_badges,
            "has_custom_display_name": has_custom_display_name,
            # Owner closed the "Set a custom display name" bar: it stays closed
            "display_name_prompt_dismissed": display_name_prompt_dismissed if is_owner else False,
            "elo_vs_brackets": elo_vs_brackets if _section_visible("elo_brackets") else [],
            "profile_visibility": visibility,
            "pagination": {
                "current_page": page,
                "per_page": per_page,
                "total_matches": total_ranked_matches,
                "total_pages": total_pages,
                "has_previous": page > 1,
                "has_next": page < total_pages,
            },
            "match_filters": {
                "options": filter_options,
                "active": match_filters,
                "ranked": _record(ranked_rows),
                "casual": _record([r for r in casual_rows if r[19] not in OWN_FILTER_TYPES]),
                "unranked": _record([r for r in casual_rows if r[19] == "unranked"]),
                "dragonlord": _record([r for r in casual_rows if r[19] == "dragonlord"]),
            },
            "casual_pagination": {
                "current_page": casual_page,
                "per_page": per_page,
                "total_matches": total_casual_matches,
                "total_pages": total_casual_pages,
                "has_previous": casual_page > 1,
                "has_next": casual_page < total_casual_pages,
            },
            # Dual ELO system fields
            "elo_source": source,
            "has_web_matches": has_web_matches,
            "has_bot_matches": has_bot_matches,
            "paper_elo": paper_elo,
            "online_elo": online_elo,
            "paper_event_elo": paper_event_elo,
            "online_event_elo": online_event_elo,
            "limited": limited_stats,
            "profile_reset_at": profile_reset_at if is_owner else None,
        }
    )


@players_bp.route("/player/<player_id>/display-name-prompt/dismiss", methods=["POST"])
@require_auth
def dismiss_display_name_prompt(player_id):
    """The owner closed the "Set a custom display name" bar: don't show it again."""
    logged_in_user_id = session.get("user_id")
    if logged_in_user_id is None:
        return jsonify({"error": "Authentication required"}), 401
    from services.summit_player_numbers import same_player

    if not same_player(str(logged_in_user_id), player_id):
        return jsonify({"error": "Only the profile owner can do that"}), 403
    UserProfileRepository().dismiss_display_name_prompt(str(logged_in_user_id))
    return jsonify({"success": True}), 200


@players_bp.route("/player/<player_id>/set-display-name", methods=["POST"])
def set_display_name(player_id):
    """Set or change the logged-in user's chosen display name.

    Players may rename themselves whenever they like.
    """
    logger.info(f"set_display_name API called: player_id={player_id}")

    # Verify session auth - user must be logged in as this player
    logged_in_user_id = session.get("user_id")
    if logged_in_user_id is None:
        return jsonify({"error": "Authentication required"}), 401

    auth_provider = session.get("auth_provider", "discord")
    logger.info(f"set_display_name: logged_in_user_id={logged_in_user_id}, auth_provider={auth_provider}")

    # Normalize IDs for comparison
    original_player_id = account_id(player_id)  # a Summit player number maps back to its google_ login
    logged_in_id_str = str(logged_in_user_id)
    player_id_normalized = original_player_id
    if original_player_id.startswith("google_"):
        player_id_normalized = bot_player_id(original_player_id)
    logged_in_normalized = logged_in_id_str
    if logged_in_id_str.startswith("google_"):
        logged_in_normalized = bot_player_id(logged_in_id_str)

    if logged_in_normalized != player_id_normalized:
        return jsonify({"error": "You can only set your own display name"}), 403

    data = request.get_json()
    if not data or not data.get("display_name"):
        return jsonify({"error": "Display name is required"}), 400

    new_name = data["display_name"].strip()
    logger.info(f"set_display_name: Attempting to set display name to '{new_name}'")

    # Validate length
    if len(new_name) < 1 or len(new_name) > 32:
        return jsonify({"error": "Display name must be 1-32 characters"}), 400

    # Validate characters (alphanumeric, spaces, hyphens, underscores, periods)
    if not re.match(r'^[\w\s\-\.]+$', new_name):
        return jsonify({"error": "Display name can only contain letters, numbers, spaces, hyphens, underscores, and periods"}), 400

    try:
        profile_repo = UserProfileRepository()

        profile_user_id = logged_in_id_str
        success = profile_repo.set_custom_display_name(profile_user_id, auth_provider, new_name)
        if not success:
            return jsonify({"error": "Profile not found"}), 404

        logger.info(f"User {logged_in_id_str} set custom display name to '{new_name}'")
        # The menu shows the session's name, so keep it in step
        session["username"] = new_name

        # Update display name in leaderboard standings and match records
        # These are cosmetic updates - don't fail if they error
        from repositories.elo import EloRepository
        from repositories.matches import MatchRepository

        try:
            elo_repo = EloRepository()
            match_repo = MatchRepository()

            # Update bot standings (uses normalized ID without google_ prefix)
            elo_repo.rename_player(player_id_normalized, new_name)
            match_repo.rename_player_in_matches(player_id_normalized, new_name)

            # Update paper standings (uses original ID with google_ prefix for Google users)
            elo_repo.rename_paper_player(str(logged_in_id_str), new_name)
            match_repo.rename_player_in_web_matches(str(logged_in_id_str), new_name)
        except Exception as e:
            # Log the error but don't fail the whole operation
            # The custom display name was successfully set, which is what matters
            logger.warning(f"Error updating display name in ELO/match tables (non-fatal): {e}", exc_info=True)

        return jsonify({"success": True, "display_name": new_name})

    except Exception as e:
        logger.error(f"Error setting display name: {e}", exc_info=True)
        return jsonify({"error": "Failed to set display name"}), 500


@players_bp.route("/player/<player_id>/visibility", methods=["GET"])
def get_profile_visibility(player_id):
    """Get profile visibility settings for a player."""
    profile_repo = UserProfileRepository()
    sections = profile_repo.get_profile_visibility(str(player_id))
    return jsonify({"sections": sections})


@players_bp.route("/player/<player_id>/visibility", methods=["POST"])
def set_profile_visibility(player_id):
    """Update profile visibility settings (owner only)."""
    logged_in_user_id = session.get("user_id")
    if logged_in_user_id is None:
        return jsonify({"error": "Authentication required"}), 401

    logged_in_id_str = str(logged_in_user_id)
    player_id_normalized = str(player_id)
    if logged_in_id_str.startswith("google_"):
        logged_in_id_str = bot_player_id(logged_in_id_str)
    if player_id_normalized.startswith("google_"):
        player_id_normalized = bot_player_id(player_id_normalized)

    if logged_in_id_str != player_id_normalized and not is_admin():
        return jsonify({"error": "You can only update your own visibility settings"}), 403

    data = request.get_json()
    if not data or "sections" not in data:
        return jsonify({"error": "sections field is required"}), 400

    profile_repo = UserProfileRepository()
    profile_repo.set_profile_visibility(str(player_id), data["sections"])
    updated = profile_repo.get_profile_visibility(str(player_id))
    return jsonify({"success": True, "sections": updated})


@players_bp.route("/player/<player_id>/hidden-avatars", methods=["PUT"])
def set_hidden_avatars(player_id):
    """Hide avatars from the player's own profile (owner or admin). Data is kept."""
    logged_in_user_id = session.get("user_id")
    if logged_in_user_id is None:
        return jsonify({"error": "Authentication required"}), 401
    viewer = bot_player_id(logged_in_user_id)
    player_id_normalized = bot_player_id(player_id)
    if viewer != player_id_normalized and not is_admin():
        return jsonify({"error": "You can only change your own profile"}), 403

    data = request.get_json(silent=True) or {}
    avatars = data.get("avatars")
    if not isinstance(avatars, list) or not all(isinstance(a, str) for a in avatars):
        return jsonify({"error": "avatars must be a list of names"}), 400

    repo = UserProfileRepository()
    if not repo.set_hidden_avatars(player_id_normalized, avatars):
        return jsonify({"error": "Profile not found"}), 404
    return jsonify({"success": True, "avatars": repo.get_hidden_avatars(player_id_normalized)})


@players_bp.route("/player/<player_id>/hidden-badges", methods=["PUT"])
def set_hidden_badges(player_id):
    """Choose which badges show on the profile's hero card (owner or admin).

    Keys are the ones the profile builds ("postseason", "avatar_honours",
    "paper:<event>", "event_avatar:<event>", ...). Hidden badges still show
    in the Postseason tab.
    """
    logged_in_user_id = session.get("user_id")
    if logged_in_user_id is None:
        return jsonify({"error": "Authentication required"}), 401
    viewer = bot_player_id(logged_in_user_id)
    player_id_normalized = bot_player_id(player_id)
    if viewer != player_id_normalized and not is_admin():
        return jsonify({"error": "You can only change your own profile"}), 403

    data = request.get_json(silent=True) or {}
    keys = data.get("hidden")
    if (
        not isinstance(keys, list)
        or len(keys) > 500
        or not all(isinstance(k, str) and 0 < len(k) <= 300 for k in keys)
    ):
        return jsonify({"error": "hidden must be a list of badge keys"}), 400

    repo = UserProfileRepository()
    if not repo.set_hidden_badges(player_id_normalized, keys):
        return jsonify({"error": "Profile not found"}), 404
    return jsonify({"success": True, "hidden": repo.get_hidden_badges(player_id_normalized)})


@players_bp.route("/profile-badge-prefs", methods=["GET"])
def get_profile_badge_prefs():
    """Which badges each player chose for their name (leaderboards show the same).

    Only players who changed the default (their best 3) are listed. The
    badges themselves are public; this is just each player's pick.
    """
    try:
        prefs = UserProfileRepository().get_all_badge_prefs()
    except Exception as e:
        logger.warning("Could not load badge preferences: %s", e)
        prefs = {}
    return jsonify({"success": True, "prefs": prefs})


@players_bp.route("/profile-looks", methods=["GET"])
def get_profile_looks():
    """Each player's picture and theme elements, for the pictures on the leaderboards.

    {"looks": {bare id: {"picture": url | null, "elements": [...]}}}. Only
    players with a picture or elements are listed. Both are already public
    on their profiles. A player who picked no elements gets their featured
    deck's elements, else the combination they played most in their last five
    games; "avatars" ({avatar lower case: elements}) colors avatar leaderboard
    rows by their last five games with that avatar (services/recent_elements).
    """
    complete = True
    try:
        rows = UserProfileRepository().all_profile_looks()
    except Exception as e:
        logger.warning("Could not load profile looks: %s", e)
        rows = {}
        complete = False
    try:
        recent = recent_elements_service.all_recent_elements()
        recent_avatars = recent_elements_service.all_recent_avatar_elements()
    except Exception as e:
        logger.warning("Could not load recent elements: %s", e)
        recent, recent_avatars = {}, {}
        complete = False
    looks = {}
    for bare, row in rows.items():
        picture = picture_url(row.get("profile_picture"))
        if not picture and row.get("avatar"):
            if row.get("provider") == "google":
                picture = row["avatar"]
            elif not str(row.get("user_id", "")).startswith("google_"):
                picture = f"https://cdn.discordapp.com/avatars/{row['user_id']}/{row['avatar']}.png?size=64"
        try:
            showcase = json.loads(row.get("profile_showcase") or "{}")
        except (json.JSONDecodeError, TypeError):
            showcase = {}
        raw = showcase.get("elements") if isinstance(showcase, dict) else None
        picked = [e for e in SHOWCASE_ELEMENTS if isinstance(raw, list) and e in raw]
        elements = recent_elements_service.ring_elements(picked, _manual_featured_deck(row), recent.get(bare))
        if picture or elements:
            looks[bare] = {"picture": picture, "elements": elements}
    for bare, elements in recent.items():
        looks.setdefault(bare, {"picture": None, "elements": list(elements)})
    # Avatar leaderboard rows: what they played most with that avatar lately
    for bare, by_avatar in recent_avatars.items():
        looks.setdefault(bare, {"picture": None, "elements": []})["avatars"] = by_avatar
    resp = jsonify({"success": True, "looks": looks})
    # A partial answer (database busy) must not stick in the browser for 5 minutes
    resp.headers["Cache-Control"] = "private, max-age=300" if complete and looks else "no-store"
    return resp


@players_bp.route("/player/<player_id>/shown-badges", methods=["PUT"])
def set_shown_badges(player_id):
    """Pick the badges on the profile's hero card (owner or admin).

    {"shown": [key, ...]} shows exactly those, in that order;
    {"shown": null} goes back to the default, the player's best 3.
    Every badge still shows in the Postseason tab.
    """
    logged_in_user_id = session.get("user_id")
    if logged_in_user_id is None:
        return jsonify({"error": "Authentication required"}), 401
    viewer = bot_player_id(logged_in_user_id)
    player_id_normalized = bot_player_id(player_id)
    if viewer != player_id_normalized and not is_admin():
        return jsonify({"error": "You can only change your own profile"}), 403

    data = request.get_json(silent=True) or {}
    if "shown" not in data:
        return jsonify({"error": "shown is required (a list of badge keys, or null)"}), 400
    keys = data["shown"]
    if keys is not None and (
        not isinstance(keys, list)
        or len(keys) > 500
        or not all(isinstance(k, str) and 0 < len(k) <= 300 for k in keys)
    ):
        return jsonify({"error": "shown must be a list of badge keys, or null"}), 400

    repo = UserProfileRepository()
    if not repo.set_shown_badges(player_id_normalized, keys):
        return jsonify({"error": "Profile not found"}), 404
    return jsonify({"success": True, "shown": repo.get_shown_badges(player_id_normalized)})


# ---------------------------------------------------------------------------
# Featured deck: a deck the player chose to show on their profile.
#
# Only ever one the player picked themselves. The site never chooses one:
# an automatic "most-played public deck" pick (Oct 2026) showed private
# decks, because the deck sites hand out some private decks too, so it was
# removed and its picks cleared.
# ---------------------------------------------------------------------------

# A kept-updated deck is re-read from its site at most this often
FEATURED_DECK_REFRESH_SECONDS = 6 * 60 * 60
_featured_refreshing: set[str] = set()
_featured_refresh_lock = threading.Lock()


def _fetch_featured_deck(url: str) -> dict:
    """Read a deck from sorcerytcg.com or Sorcery Online, or {} if it can't be."""
    from services.curiosa import CuriosaService

    try:
        deck = json.loads(CuriosaService().fetch_deck_data(url))
    except (TypeError, ValueError):
        return {}
    has_cards = isinstance(deck, dict) and any(
        deck.get(section) for section in ("avatar", "spellbook", "atlas")
    )
    return deck if has_cards else {}


def _refresh_featured_deck(player_id: str, url: str) -> None:
    try:
        deck = _fetch_featured_deck(url)
        UserProfileRepository().refresh_featured_deck(player_id, url, deck or None)
    except Exception as e:
        logger.warning(f"Featured deck refresh failed for {player_id}: {e}")
    finally:
        with _featured_refresh_lock:
            _featured_refreshing.discard(player_id)


def _start_featured_refresh(player_id: str, url: str) -> None:
    """Re-read a kept-updated deck in the background, once at a time per player."""
    with _featured_refresh_lock:
        if player_id in _featured_refreshing:
            return
        _featured_refreshing.add(player_id)
    threading.Thread(
        target=_refresh_featured_deck, args=(player_id, url), daemon=True
    ).start()


def _featured_deck_is_stale(checked_at: str | None) -> bool:
    if not checked_at:
        return True
    try:
        checked = datetime.fromisoformat(checked_at)
    except ValueError:
        return True
    if checked.tzinfo is None:
        checked = checked.replace(tzinfo=timezone.utc)
    age = (datetime.now(timezone.utc) - checked).total_seconds()
    return age >= FEATURED_DECK_REFRESH_SECONDS


def _featured_deck_payload(featured: dict) -> dict:
    deck = featured["deck"]
    # Card images resolve against the site's own image set, as in brackets
    for section in ("avatar", "spellbook", "atlas", "sideboard"):
        attach_images(deck.get(section))
    add_card_thresholds(deck)
    avatar = deck.get("avatar") or []
    return {
        "url": featured["url"],
        "source": deck_url_source(featured["url"]),
        "name": deck.get("name") or "Featured deck",
        "avatar": avatar[0].get("name") if avatar and isinstance(avatar[0], dict) else None,
        "avatar_image": avatar[0].get("image") if avatar and isinstance(avatar[0], dict) else None,
        "spellbook": deck.get("spellbook") or [],
        "atlas": deck.get("atlas") or [],
        "sideboard": deck.get("sideboard") or [],
        "auto_update": featured["auto_update"],
        "checked_at": featured["checked_at"],
    }


def _owner_or_admin(player_id):
    """(normalized id, None) when the viewer may change this profile, else (None, error)."""
    logged_in_user_id = session.get("user_id")
    if logged_in_user_id is None:
        return None, (jsonify({"error": "Authentication required"}), 401)
    viewer = bot_player_id(logged_in_user_id)
    player_id_normalized = bot_player_id(player_id)
    if viewer != player_id_normalized and not is_admin():
        return None, (jsonify({"error": "You can only change your own profile"}), 403)
    return player_id_normalized, None


@players_bp.route("/player/<player_id>/featured-deck", methods=["GET"])
def get_featured_deck(player_id):
    """The deck the player chose to feature, or {"deck": null} when they chose none."""
    player_id_normalized = bot_player_id(player_id)
    featured = UserProfileRepository().get_featured_deck(player_id_normalized)
    if not featured or featured["source"] != "manual" or not featured["url"] or not featured["deck"]:
        return jsonify({"deck": None})

    # A kept-updated deck is re-read in the background; this answer uses the
    # saved copy so the profile never waits on the deck site.
    if featured["auto_update"] and _featured_deck_is_stale(featured["checked_at"]):
        _start_featured_refresh(player_id_normalized, featured["url"])

    return jsonify({"deck": _featured_deck_payload(featured)})


@players_bp.route("/player/<player_id>/featured-deck", methods=["PUT"])
def set_featured_deck(player_id):
    """Feature a deck on the player's profile (owner or admin)."""
    player_id_normalized, error = _owner_or_admin(player_id)
    if error:
        return error

    data = request.get_json(silent=True) or {}
    url = str(data.get("url") or "").strip()
    if not is_deck_url(url):
        return jsonify({"error": "Paste a sorcerytcg.com or Sorcery Online deck link"}), 400
    url = normalize_deck_url(url)

    deck = _fetch_featured_deck(url)
    if not deck:
        return jsonify({
            "error": "We couldn't read that deck. Check the link and that the deck is set to public."
        }), 400

    repo = UserProfileRepository()
    if not repo.set_featured_deck(player_id_normalized, url, deck, bool(data.get("auto_update"))):
        return jsonify({"error": "Profile not found"}), 404
    return jsonify({"success": True, "deck": _featured_deck_payload(repo.get_featured_deck(player_id_normalized))})


@players_bp.route("/player/<player_id>/featured-deck", methods=["DELETE"])
def clear_featured_deck(player_id):
    """Take the featured deck off the player's profile (owner or admin)."""
    player_id_normalized, error = _owner_or_admin(player_id)
    if error:
        return error
    UserProfileRepository().clear_featured_deck(player_id_normalized)
    return jsonify({"success": True})


# The player's own boxes on their profile card. Player-written text is
# public, so it is short, plain and link-free; admins can edit or clear it
# from the profile like the owner (logged in the Audit Log).
SHOWCASE_BIO_MAX = 160
RIVAL_OPTIONS_MAX = 300
_LINK_RE = re.compile(
    r"(https?://|www\.|discord\.gg|\b[a-z0-9-]+\.(com|net|org|gg|io|co|ly|me|tv|xyz|app)\b)",
    re.IGNORECASE,
)


def _showcase_text(raw, limit, label):
    """(cleaned text, error) for one player-written field."""
    from services.article_content import clean_text
    text = clean_text(str(raw or ""))
    if len(text) > limit:
        return None, f"{label} can be at most {limit} characters"
    if _LINK_RE.search(text):
        return None, f"{label} can't include links"
    return text, None


def _showcase_card(raw):
    """({"name", "image"} or None, error). Only cards we serve art for."""
    from services.article_content import clean_text
    from repositories.card_catalog import CardCatalogRepository
    name = clean_text(str(raw or ""))[:80]
    if not name:
        return None, None
    try:
        names = CardCatalogRepository().get_all_card_names()
    except Exception:
        names = []
    lower = name.lower()
    match = next((n for n in names if n.lower() == lower), None)
    image = resolve_card_image(match) if match else None
    if not image:
        return None, "Pick a card from the list"
    return {"name": match, "image": image}, None


def _opponent_records(player_id, opponent_id=None):
    """{opponent id: {"name", "wins", "losses"}} from the player's lifetime bot matches.

    Lifetime = the live match table plus the archive, like the profile's
    Lifetime period. With opponent_id, only games against that player.
    """
    out = {}
    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
    except sqlite3.OperationalError:
        return out
    try:
        for table in dict.fromkeys([live_matches(), "match_records_archive"]):
            sql = (
                f"SELECT winner_id, winner_display_name, losser_id, losser_display_name"
                f" FROM {table} WHERE (winner_id = ? OR losser_id = ?)"
            )
            params = [player_id, player_id]
            if opponent_id is not None:
                sql += " AND (winner_id = ? OR losser_id = ?)"
                params += [opponent_id, opponent_id]
            try:
                rows = conn.execute(sql + " ORDER BY timestamp", params).fetchall()
            except sqlite3.OperationalError:
                continue
            for winner_id, winner_name, loser_id, loser_name in rows:
                won = str(winner_id) == str(player_id)
                opp_id, opp_name = (loser_id, loser_name) if won else (winner_id, winner_name)
                if not opp_id or str(opp_id) == str(player_id):
                    continue
                rec = out.setdefault(str(opp_id), {"name": opp_name, "wins": 0, "losses": 0})
                rec["name"] = opp_name or rec["name"]  # newest name wins
                rec["wins" if won else "losses"] += 1
    finally:
        conn.close()
    return out


def _rival_payload(player_id, rival_id):
    """The rival box: who, their picture, and the head-to-head record. None when hidden."""
    if not rival_id:
        return None
    rival_id = str(rival_id)
    # A rival who blocked this player is never shown on their profile
    try:
        blocked = {
            bot_player_id(b.get("blocked_user_id"))
            for b in BlockedUsersRepository().get_blocked_users(rival_id)
        }
        if str(player_id) in blocked:
            return None
    except Exception as e:
        logger.warning("Could not check blocks for rival %s: %s", rival_id, e)
    record = _opponent_records(player_id, rival_id).get(rival_id, {"name": None, "wins": 0, "losses": 0})
    repo = UserProfileRepository()
    name = repo.get_custom_display_names([rival_id]).get(rival_id) or record["name"]
    profile = None
    try:
        profile = repo.get_by_user_id(rival_id)
    except Exception:
        pass
    if not name and profile:
        name = profile.get("custom_display_name") or profile.get("display_name")
    return {
        "id": rival_id,
        "name": name or "Unknown player",
        "avatar_url": _profile_picture_url(profile),
        "wins": record["wins"],
        "losses": record["losses"],
    }


# Card boxes on the profile: the favorite card and the least favorite one
SHOWCASE_CARD_FIELDS = ("favorite_card", "least_favorite_card")


def _showcase_card_payload(card):
    if isinstance(card, dict) and card.get("name"):
        # The image file can change when card art is updated on the server
        return {"name": card["name"], "image": resolve_card_image(card["name"]) or card.get("image")}
    return None


# The elements a player picks to theme their profile, in this order
SHOWCASE_ELEMENTS = ("Air", "Earth", "Fire", "Water")


def _showcase_elements(raw):
    """(the picked elements in the standard order, error). Empty = no theme."""
    if raw in (None, "", []):
        return [], None
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return None, "Pick elements from the list"
    picked = {str(e or "").strip().lower() for e in raw}
    picked.discard("")
    if "wind" in picked:
        picked.add("air")
        picked.discard("wind")
    known = {e.lower(): e for e in SHOWCASE_ELEMENTS}
    if picked - set(known):
        return None, "Pick elements from the list"
    return [e for e in SHOWCASE_ELEMENTS if e.lower() in picked], None


def _manual_featured_deck(row):
    """The featured deck the player chose (a dict), from a profile row, or None."""
    if (row.get("featured_deck_source") or "manual") != "manual" or not row.get("featured_deck_url"):
        return None
    try:
        deck = json.loads(row.get("featured_deck_json") or "{}")
    except (json.JSONDecodeError, TypeError):
        return None
    return deck if isinstance(deck, dict) else None


def _ring_elements_for(player_id, picked):
    picked = [e for e in SHOWCASE_ELEMENTS if isinstance(picked, list) and e in picked]
    if picked:
        return picked
    try:
        featured = UserProfileRepository().get_featured_deck(player_id)
        deck = featured["deck"] if featured and featured["source"] == "manual" and featured["url"] else None
        return recent_elements_service.ring_elements([], deck, recent_elements_service.recent_elements(player_id))
    except Exception as e:
        logger.warning("Could not work out ring elements for %s: %s", player_id, e)
        return []


def _showcase_payload(player_id, showcase):
    elements = showcase.get("elements")
    return {
        "bio": showcase.get("bio") or None,
        "elements": [e for e in SHOWCASE_ELEMENTS if isinstance(elements, list) and e in elements],
        # The ring's colors: the pick, else the featured deck's, else the last five games'
        "ring_elements": _ring_elements_for(player_id, elements),
        **{field: _showcase_card_payload(showcase.get(field)) for field in SHOWCASE_CARD_FIELDS},
        "rival": _rival_payload(player_id, showcase.get("rival")),
    }


@players_bp.route("/player/<player_id>/showcase", methods=["GET"])
def get_showcase(player_id):
    """The player's short bio, favorite / least favorite card, rival (each null when not set) and theme elements."""
    player_id_normalized = bot_player_id(player_id)
    try:
        showcase = UserProfileRepository().get_showcase(player_id_normalized)
    except Exception as e:
        logger.warning("Could not load profile showcase for %s: %s", player_id_normalized, e)
        showcase = {}
    return jsonify(_showcase_payload(player_id_normalized, showcase))


# Profile view counts. The page posts one view when someone opens a
# profile; the same visitor counts once a day and the owner never counts.
# Everyone can see the number on the profile.
@players_bp.route("/player/<player_id>/view", methods=["POST"])
def record_profile_view(player_id):
    """Count a visit to this profile (not the owner's own, once per visitor per day)."""
    profile_id = bot_player_id(player_id)
    if not profile_id or len(str(profile_id)) > 64:
        return "", 204
    viewer = viewer_id()
    if viewer and str(viewer) == str(profile_id):
        return "", 204
    key = current_visitor_key()
    if key:
        ProfileViewsRepository().record(profile_id, key)
    return "", 204


@players_bp.route("/player/<player_id>/views", methods=["GET"])
def get_profile_views(player_id):
    """How many visitors opened this profile: total, last 7 days and since when (shown to everyone)."""
    profile_id = bot_player_id(player_id)
    if not profile_id or len(str(profile_id)) > 64:
        return jsonify({"error": "Player not found"}), 404
    try:
        return jsonify(ProfileViewsRepository().counts(profile_id))
    except Exception as e:
        logger.warning("Could not load profile views for %s: %s", profile_id, e)
        return jsonify({"total": 0, "last_7_days": 0, "since": None})


@players_bp.route("/player/<player_id>/no-contests", methods=["GET"])
def get_no_contests(player_id):
    """The player's no contest games (Play Sorcery Online tables with no result), newest first.

    Public like Match History. Who reported each one is shown only to the
    player, admins and moderators. ``page``, ``per_page`` (max 50).
    """
    from services.no_contests import player_games

    profile_id = bot_player_id(player_id)
    if not profile_id or len(str(profile_id)) > 64:
        return jsonify({"error": "Player not found"}), 404
    viewer = session.get("user_id")
    show_reporter = (
        (viewer is not None and bot_player_id(viewer) == profile_id)
        or is_admin() or is_moderator()
    )
    try:
        return jsonify(player_games(
            profile_id,
            show_reporter=show_reporter,
            page=request.args.get("page", 1, type=int),
            per_page=request.args.get("per_page", 10, type=int),
        ))
    except Exception as e:
        logger.warning("Could not load no contest games for %s: %s", profile_id, e)
        return jsonify({"games": [], "pagination": None})


@players_bp.route("/player/<player_id>/rival-options", methods=["GET"])
def get_rival_options(player_id):
    """Players this player has played (most games first), to pick a rival from. Owner or admin."""
    player_id_normalized, error = _owner_or_admin(player_id)
    if error:
        return error
    records = _opponent_records(player_id_normalized)
    names = UserProfileRepository().get_custom_display_names(list(records))
    options = [
        {
            "id": opp_id,
            "name": names.get(opp_id) or rec["name"] or "Unknown player",
            "wins": rec["wins"],
            "losses": rec["losses"],
        }
        for opp_id, rec in records.items()
    ]
    options.sort(key=lambda o: (-(o["wins"] + o["losses"]), o["name"].lower()))
    return jsonify({"players": options[:RIVAL_OPTIONS_MAX]})


@players_bp.route("/player/<player_id>/showcase", methods=["PUT"])
def set_showcase(player_id):
    """Change any of bio / favorite_card / least_favorite_card / rival / elements (owner or admin).

    Body fields are optional; a field that is sent replaces the old value,
    and an empty value clears it. The card fields are card names; rival is
    the id of a player they have played; elements is a list of Air / Earth /
    Fire / Water that themes the profile.
    """
    player_id_normalized, error = _owner_or_admin(player_id)
    if error:
        return error
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Send the fields to change"}), 400

    repo = UserProfileRepository()
    before = repo.get_showcase(player_id_normalized)
    showcase = dict(before)

    if "bio" in data:
        bio, err = _showcase_text(data["bio"], SHOWCASE_BIO_MAX, "Your description")
        if err:
            return jsonify({"error": err}), 400
        showcase["bio"] = bio
    for field in SHOWCASE_CARD_FIELDS:
        if field in data:
            card, err = _showcase_card(data[field])
            if err:
                return jsonify({"error": err}), 400
            showcase[field] = card
    if "rival" in data:
        rival = bot_player_id(data["rival"] or "")
        if rival and rival not in _opponent_records(player_id_normalized, rival):
            return jsonify({"error": "Pick a player you have played"}), 400
        showcase["rival"] = rival or None
    if "elements" in data:
        elements, err = _showcase_elements(data["elements"])
        if err:
            return jsonify({"error": err}), 400
        showcase["elements"] = elements

    if not repo.set_showcase(player_id_normalized, showcase):
        return jsonify({"error": "Profile not found"}), 404

    viewer = bot_player_id(session.get("user_id") or "")
    if viewer != player_id_normalized:
        try:
            from repositories.audit import AuditRepository
            AuditRepository().log_action(
                viewer, session.get("username") or viewer,
                "edit_profile_showcase", target_id=player_id_normalized,
                previous_state=before or None, new_state=showcase or None,
            )
        except Exception as e:
            logger.warning("Could not audit-log showcase edit: %s", e)

    return jsonify({"success": True, **_showcase_payload(
        player_id_normalized, repo.get_showcase(player_id_normalized))})


# The player's own profile picture: their Discord one (the default), a crop
# of a card's art we already serve, or a picture they upload. Pictures are
# public, so moderators and admins can put anyone back on Discord's.
def _picture_state(player_id):
    repo = UserProfileRepository()
    profile = repo.get_by_user_id(player_id) or repo.get_by_user_id(f"google_{player_id}")
    choice = parse_picture(profile.get("profile_picture") if profile else None)
    return {
        "kind": choice["kind"] if choice else "discord",
        "card": choice.get("card") if choice else None,
        "url": _profile_picture_url(profile),
        "discord_url": _discord_picture_url(profile),
    }


def _picture_editor(player_id):
    """(normalized id, None) for the owner, a moderator or an admin, else (None, error)."""
    logged_in_user_id = session.get("user_id")
    if logged_in_user_id is None:
        return None, (jsonify({"error": "Authentication required"}), 401)
    viewer = bot_player_id(logged_in_user_id)
    player_id_normalized = bot_player_id(player_id)
    if viewer != player_id_normalized and not is_moderator():
        return None, (jsonify({"error": "You can only change your own profile"}), 403)
    return player_id_normalized, None


def _save_picture(player_id, value, action):
    """Store a new choice, drop the old file, and log changes made by staff."""
    repo = UserProfileRepository()
    before = repo.get_profile_picture(player_id)
    if not repo.set_profile_picture(player_id, value):
        if value:
            delete_picture_file(value)
        return jsonify({"error": "Profile not found"}), 404
    if before and (parse_picture(before) or {}).get("file") != (value or {}).get("file"):
        delete_picture_file(before)

    viewer = bot_player_id(session.get("user_id") or "")
    if viewer != player_id:
        try:
            from repositories.audit import AuditRepository
            AuditRepository().log_action(
                viewer, session.get("username") or viewer, action, target_id=player_id,
                previous_state=parse_picture(before), new_state=value,
            )
        except Exception as e:
            logger.warning("Could not audit-log profile picture change: %s", e)
    return jsonify({"success": True, **_picture_state(player_id)})


@players_bp.route("/player/<player_id>/profile-picture", methods=["GET"])
@require_auth
def get_profile_picture(player_id):
    """Which picture the player uses ("discord" | "card" | "upload"), for the picture editor."""
    player_id_normalized, error = _picture_editor(player_id)
    if error:
        return error
    return jsonify(_picture_state(player_id_normalized))


@players_bp.route("/player/<player_id>/profile-picture", methods=["PUT"])
@require_auth
def set_profile_picture(player_id):
    """{"kind": "discord"} goes back to the Discord picture; {"kind": "card", "card": name} uses card art."""
    player_id_normalized, error = _picture_editor(player_id)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    kind = data.get("kind")
    if kind == "discord":
        viewer = bot_player_id(session.get("user_id") or "")
        action = "set_profile_picture" if viewer == player_id_normalized else "reset_profile_picture"
        return _save_picture(player_id_normalized, None, action)
    if kind == "card":
        card, err = _showcase_card(data.get("card"))
        if err or not card:
            return jsonify({"error": err or "Pick a card from the list"}), 400
        try:
            webp = process_card_picture(card["image"], _is_site(card["name"]))
        except PictureError as e:
            return jsonify({"error": str(e)}), 400
        value = {"kind": "card", "card": card["name"],
                 "file": save_picture_file(player_id_normalized, webp)}
        return _save_picture(player_id_normalized, value, "set_profile_picture")
    return jsonify({"error": "Choose Discord, a card, or upload a picture"}), 400


def _is_site(card_name):
    """Sites are printed sideways, so their art sits in a different place."""
    try:
        from repositories.card_catalog import CardCatalogRepository
        card_type = CardCatalogRepository().get_card_metadata(card_name).get("type") or ""
    except Exception:
        card_type = ""
    return "site" in str(card_type).lower()


@players_bp.route("/player/<player_id>/profile-picture/card-preview", methods=["GET"])
@require_auth
def preview_card_picture(player_id):
    """The round picture a card would make (?card=<name>), as an image. Nothing is saved."""
    _, error = _picture_editor(player_id)
    if error:
        return error
    card, err = _showcase_card(request.args.get("card"))
    if err or not card:
        return jsonify({"error": err or "Pick a card from the list"}), 400
    try:
        webp = process_card_picture(card["image"], _is_site(card["name"]))
    except PictureError as e:
        return jsonify({"error": str(e)}), 400
    resp = Response(webp, mimetype="image/webp")
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp


@players_bp.route("/player/<player_id>/profile-picture/upload", methods=["POST"])
@require_auth
def upload_profile_picture(player_id):
    """Upload a picture (field "image", 5 MB max) with an optional crop box (crop_x, crop_y, crop_size)."""
    player_id_normalized, error = _picture_editor(player_id)
    if error:
        return error
    file = request.files.get("image")
    if not file or not file.filename:
        return jsonify({"error": "Choose a picture to upload."}), 400
    data = file.read(MAX_PICTURE_UPLOAD_BYTES + 1)
    crop = None
    if request.form.get("crop_size"):
        crop = {"x": request.form.get("crop_x"), "y": request.form.get("crop_y"),
                "size": request.form.get("crop_size")}
    try:
        webp = process_upload_picture(data, crop)
    except PictureError as e:
        return jsonify({"error": str(e)}), 400
    value = {"kind": "upload", "file": save_picture_file(player_id_normalized, webp)}
    return _save_picture(player_id_normalized, value, "set_profile_picture")


@players_bp.route("/player/<player_id>/card-stats")
def player_card_stats(player_id):
    """One player's played-card stats from Play Sorcery Online games.

    Private by default: the owner and admins always see it, everyone else
    only when the player turned on the "card_stats" profile section.
    Query parameters: event = 'lifetime' (default), 'current', or an event id;
    queue = 'all' (default), 'ranked', 'unranked', or 'casual'.
    """
    from routes.api.cards import (
        _build_card_image_lookup, _find_card_image, _get_event_date_range, _load_card_elements,
    )
    from services.player_card_stats import QUEUE_FILTERS, load_player_games, summarize

    player_id_normalized = str(player_id)
    if player_id_normalized.startswith("google_"):
        player_id_normalized = bot_player_id(player_id_normalized)

    viewer = session.get("user_id")
    viewer = str(viewer)[7:] if viewer is not None and str(viewer).startswith("google_") else viewer
    is_owner = viewer is not None and str(viewer) == player_id_normalized
    api_key = request.headers.get("X-API-Key")
    if (api_key and api_key in VALID_API_KEYS) or is_admin():
        is_owner = True

    profile_repo = UserProfileRepository()
    if not is_owner:
        visibility = profile_repo.get_profile_visibility(player_id_normalized)
        if not visibility.get("card_stats", False):
            return jsonify({"error": "This player's card stats are private"}), 403

    event_filter = request.args.get("event", "lifetime")
    start, end = (None, None) if event_filter == "lifetime" else _get_event_date_range(event_filter)

    # A Fresh Start hides older games from everyone but admins, same as the rest of the profile
    if not is_admin():
        reset_at = profile_repo.get_profile_reset_at(player_id_normalized) or profile_repo.get_profile_reset_at(str(player_id))
        if reset_at and (not start or str(reset_at) > str(start)):
            start = reset_at

    queue = request.args.get("queue", "all")
    if queue not in QUEUE_FILTERS:
        queue = "all"

    result = summarize(load_player_games(MATCH_RECORDS_DB_PATH, player_id_normalized, start, end, queue))
    result["queue"] = queue
    image_lookup = _build_card_image_lookup()
    elements = _load_card_elements()
    for card in result["cards"]:
        img = _find_card_image(card["name"], image_lookup)
        card["image_url"] = f"/card-images/{img}" if img else None
        element = elements.get(card["name"].lower())
        if isinstance(element, (set, list, tuple)):
            element = " / ".join(sorted(element)) or None
        card["element"] = element
    return jsonify(result)


def _stripped_id(pid) -> str:
    """Strip the google_ prefix for identity comparison across ID forms."""
    s = str(pid)
    return bot_player_id(s)


def _block_list_key(player_id) -> str | None:
    """Resolve the canonical storage key for a player's block list.

    Returns None if the requester is not authorized. When the requester is
    the owner, their session user_id is used as the key regardless of which
    ID form appears in the URL (e.g. 'google_123' vs '123'), so a player's
    block list never splits across two keys. Admins fall back to the URL ID.
    """
    logged_in_user_id = session.get("user_id")
    if logged_in_user_id is None:
        return None
    if _stripped_id(logged_in_user_id) == _stripped_id(player_id):
        return str(logged_in_user_id)
    if is_admin():
        return str(player_id)
    return None


@players_bp.route("/player/<player_id>/blocked-users", methods=["GET"])
def get_blocked_users(player_id):
    """Get a player's block list (owner only)."""
    if session.get("user_id") is None:
        return jsonify({"error": "Authentication required"}), 401

    block_key = _block_list_key(player_id)
    if block_key is None:
        return jsonify({"error": "You can only view your own block list"}), 403

    repo = BlockedUsersRepository()
    blocked_entries = repo.get_blocked_users(block_key)

    # Resolve display names for the blocked users
    from repositories.elo import EloRepository

    profile_repo = UserProfileRepository()
    elo_repo = EloRepository()
    blocked_users = []
    for entry in blocked_entries:
        uid = entry["blocked_user_id"]
        profile = profile_repo.get_by_user_id(uid)
        if profile:
            display_name = profile["display_name"]
        else:
            # Bot-only players have no user_profiles row; use elo standings
            display_name = elo_repo.get_display_name(uid) or uid
        blocked_users.append({
            "user_id": uid,
            "display_name": display_name,
            "avatar": profile.get("avatar") if profile else None,
            "reason": entry["reason"],
        })

    return jsonify({"blocked_users": blocked_users})


@players_bp.route("/player/<player_id>/blocked-users", methods=["POST"])
def block_user(player_id):
    """Add a user to the block list (owner only)."""
    if session.get("user_id") is None:
        return jsonify({"error": "Authentication required"}), 401

    block_key = _block_list_key(player_id)
    if block_key is None:
        return jsonify({"error": "You can only manage your own block list"}), 403

    data = request.get_json()
    if not data or "blocked_user_id" not in data:
        return jsonify({"error": "blocked_user_id field is required"}), 400

    blocked_user_id = str(data["blocked_user_id"]).strip()
    if not blocked_user_id:
        return jsonify({"error": "blocked_user_id field is required"}), 400
    if _stripped_id(blocked_user_id) == _stripped_id(block_key):
        return jsonify({"error": "You cannot block yourself"}), 400

    reason = str(data.get("reason") or "").strip()[:200]
    if not reason:
        return jsonify({"error": "A reason is required when blocking a user"}), 400

    repo = BlockedUsersRepository()
    added = repo.block_user(block_key, blocked_user_id, reason=reason)
    return jsonify({"success": True, "added": added})


@players_bp.route("/player/<player_id>/blocked-users/<blocked_user_id>", methods=["DELETE"])
def unblock_user(player_id, blocked_user_id):
    """Remove a user from the block list (owner only)."""
    if session.get("user_id") is None:
        return jsonify({"error": "Authentication required"}), 401

    block_key = _block_list_key(player_id)
    if block_key is None:
        return jsonify({"error": "You can only manage your own block list"}), 403

    repo = BlockedUsersRepository()
    removed = repo.unblock_user(block_key, str(blocked_user_id))
    return jsonify({"success": True, "removed": removed})


def _queue_settings_key(player_id) -> tuple[str | None, str | None]:
    """(storage key, error) for a player's queue settings: owner or admin, Discord IDs only."""
    key = _block_list_key(player_id)
    if key is None:
        return None, "You can only change your own queue settings"
    if key.startswith("google_") or not key.isdigit():
        return None, "Queue settings are for Discord accounts"
    return key, None


@players_bp.route("/player/<player_id>/queue-settings", methods=["GET"])
def get_queue_settings(player_id):
    """A player's Discord queue settings (owner only): voice only, tag me, skill matching."""
    if session.get("user_id") is None:
        return jsonify({"error": "Authentication required"}), 401
    key, error = _queue_settings_key(player_id)
    if key is None:
        return jsonify({"error": error}), 403
    return jsonify({
        "voice_only": VoiceOnlyRepository().is_voice_only(key),
        "tag_me": TagMeRepository().wants_tag(key),
        "skill_match": SkillMatchRepository().wants_skill_match(key),
        # Queues where an admin turned Skill matching on for everyone
        "skill_match_everyone": sorted(SkillMatchRepository().everyone_queues()),
        # True once the player turned it off themselves (then "on for everyone" skips them)
        "skill_match_opted_out": SkillMatchRepository().opted_out(key),
        **_skill_range_json(SkillMatchRepository().get_range(key)),
    })


def _skill_range_json(rng):
    from repositories import skill_match_repo as r

    return {
        "skill_start_gap": rng[0],
        "skill_max_gap": rng[1],
        "skill_range_limits": {
            "min_start": r.MIN_START_GAP, "max_start": r.MAX_START_GAP,
            "largest_max": r.LARGEST_MAX_GAP, "step": r.RANGE_STEP,
            "default_start": r.DEFAULT_START_GAP, "default_max": r.DEFAULT_MAX_GAP,
        },
    }


_QUEUE_SETTINGS = ("voice_only", "tag_me", "skill_match")


@players_bp.route("/player/<player_id>/queue-settings", methods=["POST"])
def set_queue_settings(player_id):
    """Save a player's Discord queue settings (owner only).

    Send any of voice_only / tag_me / skill_match, and skill_start_gap +
    skill_max_gap (whole numbers, both together) for the Skill matching range;
    settings left out are unchanged.
    """
    if session.get("user_id") is None:
        return jsonify({"error": "Authentication required"}), 401
    key, error = _queue_settings_key(player_id)
    if key is None:
        return jsonify({"error": error}), 403
    data = request.get_json(silent=True) or {}
    sent = [name for name in _QUEUE_SETTINGS if name in data]
    range_sent = "skill_start_gap" in data or "skill_max_gap" in data
    if not sent and not range_sent:
        return jsonify({"error": "Send voice_only, tag_me, skill_match or a skill range"}), 400
    if range_sent:
        gaps = (data.get("skill_start_gap"), data.get("skill_max_gap"))
        if not all(isinstance(g, int) and not isinstance(g, bool) for g in gaps):
            return jsonify({"error": "skill_start_gap and skill_max_gap must both be whole numbers"}), 400
    for name in sent:
        if not isinstance(data[name], bool):
            return jsonify({"error": f"{name} must be true or false"}), 400
    result = {"success": True}
    if "voice_only" in data:
        result["voice_only"] = VoiceOnlyRepository().set_voice_only(key, data["voice_only"])
    if "tag_me" in data:
        result["tag_me"] = TagMeRepository().set_tag_me(key, data["tag_me"])
    if "skill_match" in data:
        result["skill_match"] = SkillMatchRepository().set_skill_match(key, data["skill_match"])
    if range_sent:
        start, top = SkillMatchRepository().set_range(key, data["skill_start_gap"], data["skill_max_gap"])
        result["skill_start_gap"], result["skill_max_gap"] = start, top
    return jsonify(result)


@players_bp.route("/player/<player_id>/queue-settings/wait-estimate", methods=["GET"])
def skill_match_wait_estimate(player_id):
    """Estimated queue wait for a Skill matching range (owner only), from the real queue log.

    ``start`` and ``max`` (default: the player's saved range), ``queue``
    (ranked / unranked / testing, default ranked). See services/skill_match_estimate.
    """
    if session.get("user_id") is None:
        return jsonify({"error": "Authentication required"}), 401
    key, error = _queue_settings_key(player_id)
    if key is None:
        return jsonify({"error": error}), 403
    from repositories.skill_match_repo import clean_range
    from services.skill_match_estimate import estimate_wait

    saved = SkillMatchRepository().get_range(key)
    start = request.args.get("start", saved[0], type=int)
    top = request.args.get("max", saved[1], type=int)
    start, top = clean_range(start, top)
    queue = (request.args.get("queue") or "ranked").strip().lower()
    return jsonify({"success": True, **estimate_wait(key, start, top, queue)})


@players_bp.route("/nav-prefs", methods=["GET"])
def get_nav_prefs():
    """Get the logged-in user's nav bar preferences."""
    user_id = session.get("user_id")
    if user_id is None:
        return jsonify({"labels": None})

    profile_repo = UserProfileRepository()
    labels = profile_repo.get_nav_preferences(str(user_id))
    return jsonify({"labels": labels})


@players_bp.route("/nav-prefs", methods=["POST"])
def set_nav_prefs():
    """Save the logged-in user's nav bar preferences."""
    user_id = session.get("user_id")
    if user_id is None:
        return jsonify({"error": "Authentication required"}), 401

    data = request.get_json()
    if not data or "labels" not in data or not isinstance(data["labels"], list):
        return jsonify({"error": "labels array is required"}), 400

    profile_repo = UserProfileRepository()
    profile_repo.set_nav_preferences(str(user_id), data["labels"])
    return jsonify({"success": True, "labels": data["labels"]})


@players_bp.route("/player/<path:player_id>/reset-profile", methods=["POST"])
def reset_own_profile(player_id):
    """Reset the logged-in user's profile. Hides match history before the reset date."""
    logged_in_user_id = session.get("user_id")
    if logged_in_user_id is None:
        return jsonify({"error": "Authentication required"}), 401

    logged_in_id_str = str(logged_in_user_id)
    player_id_normalized = str(player_id)
    if logged_in_id_str.startswith("google_"):
        logged_in_id_str = bot_player_id(logged_in_id_str)
    if player_id_normalized.startswith("google_"):
        player_id_normalized = bot_player_id(player_id_normalized)

    if logged_in_id_str != player_id_normalized:
        return jsonify({"error": "You can only reset your own profile"}), 403

    profile_repo = UserProfileRepository()
    updated = profile_repo.set_profile_reset_at(str(player_id))

    if not updated:
        # Try with normalized ID
        updated = profile_repo.set_profile_reset_at(player_id_normalized)

    if updated:
        display_name = session.get("username", str(player_id))
        from repositories.audit import AuditRepository
        audit = AuditRepository()
        audit.log_action(
            str(player_id), display_name, "self_reset_profile",
            target_id=str(player_id),
            target_name=display_name,
            details=f"User {display_name} ({player_id}) reset their profile (match history hidden before reset date)",
        )
        return jsonify({"success": True, "message": "Profile reset. Your match history before this point is now hidden."})

    return jsonify({"error": "Profile not found. You must log in at least once before resetting."}), 404


@players_bp.route("/player/<path:player_id>/undo-reset", methods=["POST"])
def undo_profile_reset(player_id):
    """Undo a profile reset, restoring full match history visibility."""
    logged_in_user_id = session.get("user_id")
    if logged_in_user_id is None:
        return jsonify({"error": "Authentication required"}), 401

    logged_in_id_str = str(logged_in_user_id)
    player_id_normalized = str(player_id)
    if logged_in_id_str.startswith("google_"):
        logged_in_id_str = bot_player_id(logged_in_id_str)
    if player_id_normalized.startswith("google_"):
        player_id_normalized = bot_player_id(player_id_normalized)

    if logged_in_id_str != player_id_normalized:
        return jsonify({"error": "You can only undo your own profile reset"}), 403

    profile_repo = UserProfileRepository()
    updated = profile_repo.clear_profile_reset(str(player_id))

    if not updated:
        updated = profile_repo.clear_profile_reset(player_id_normalized)

    if updated:
        display_name = session.get("username", str(player_id))
        from repositories.audit import AuditRepository
        audit = AuditRepository()
        audit.log_action(
            str(player_id), display_name, "self_undo_reset_profile",
            target_id=str(player_id),
            target_name=display_name,
            details=f"User {display_name} ({player_id}) undid their profile reset",
        )
        return jsonify({"success": True, "message": "Profile reset undone. Full match history is now visible."})

    return jsonify({"error": "Profile not found"}), 404


@players_bp.route("/player/<path:player_id>/account", methods=["DELETE"])
def delete_own_account(player_id):
    """Delete the logged-in user's own account and all associated data."""
    logged_in_user_id = session.get("user_id")
    if logged_in_user_id is None:
        return jsonify({"error": "Authentication required"}), 401

    logged_in_id_str = str(logged_in_user_id)
    player_id_normalized = str(player_id)
    if logged_in_id_str.startswith("google_"):
        logged_in_id_str = bot_player_id(logged_in_id_str)
    if player_id_normalized.startswith("google_"):
        player_id_normalized = bot_player_id(player_id_normalized)

    if logged_in_id_str != player_id_normalized:
        return jsonify({"error": "You can only delete your own account"}), 403

    from services.admin import AdminService
    from repositories.audit import AuditRepository

    service = AdminService()
    display_name = session.get("username", str(player_id))
    result = service.delete_account(str(player_id))

    if result.get("success"):
        audit = AuditRepository()
        audit.log_action(
            str(player_id), display_name, "self_delete_account",
            target_id=str(player_id),
            target_name=display_name,
            details=f"User {display_name} ({player_id}) deleted their own account",
        )
        session.clear()

    status = 200 if result.get("success") else 500
    return jsonify(result), status


@players_bp.route("/player/<path:player_id>/data-export", methods=["GET"])
@require_auth
def export_own_data(player_id):
    """Download a zip of everything the site holds for the logged-in player.

    Owner only: admins and API keys cannot pull another player's export.
    """
    logged_in_user_id = session.get("user_id")
    if logged_in_user_id is None:
        return jsonify({"error": "Log in to export your data"}), 401

    logged_in_id_str = str(logged_in_user_id)
    player_id_normalized = str(player_id)
    if logged_in_id_str.startswith("google_"):
        logged_in_id_str = bot_player_id(logged_in_id_str)
    if player_id_normalized.startswith("google_"):
        player_id_normalized = bot_player_id(player_id_normalized)
    if logged_in_id_str != player_id_normalized:
        return jsonify({"error": "You can only export your own data"}), 403

    from io import BytesIO
    from flask import send_file
    from services.data_export import build_export_zip_with_stats
    from repositories.audit import AuditRepository

    display_name = session.get("username", str(logged_in_user_id))

    def _audit(action, details, new_state=None):
        # Feeds the admin "Data Exports" tile; never block the download on it
        try:
            AuditRepository().log_action(
                str(logged_in_user_id), display_name, action,
                target_id=str(logged_in_user_id), target_name=display_name,
                new_state=new_state, details=details,
            )
        except Exception:
            logger.warning("Could not audit-log data export", exc_info=True)

    try:
        payload, filename, stats = build_export_zip_with_stats(str(logged_in_user_id))
    except Exception as e:
        logger.error(f"Data export failed for {logged_in_user_id}: {e}", exc_info=True)
        _audit("self_data_export_failed", f"Data export failed for {display_name}: {type(e).__name__}")
        return jsonify({"error": "Could not build your export, please try again"}), 500

    _audit(
        "self_data_export",
        f"User {display_name} downloaded their data export ({stats['bytes']} bytes, {stats['matches']} matches)",
        new_state=stats,
    )

    resp = send_file(
        BytesIO(payload), mimetype="application/zip",
        as_attachment=True, download_name=filename,
    )
    resp.headers["Cache-Control"] = "no-store"
    return resp
