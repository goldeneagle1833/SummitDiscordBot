"""Dragonlord ladder: one Glicko-2 rating per (player, champion dragon).

Games come from the Dragonlord Only queue (match_type "dragonlord") in
match_records.db. Each deck's champion is the one Unique Dragon in its
collection (sideboard), read from the deck saved with the game; the bot's
join check makes sure every deck has exactly one. Ratings are rebuilt from
the games in time order (all time, no seasons), so nothing extra is stored.

Each leaderboard row is a champion entry laid out like the main season
board: the player's name, then the champion dragon where the main board
shows the Avatar. A player with two champions has two rows.
"""

import json
import logging
import sqlite3

import webapp_config
from services import glicko2_season as g2
from utils.match_tables import LEGACY_MATCH_TABLE, SEASON_MATCH_TABLE
from utils.card_images import card_image_key, get_card_image_map
from services import deck_store
from services.shared_stats_cache import SharedStatsCache

logger = logging.getLogger(__name__)

MATCH_TYPE = "dragonlord"
# Same as the main board: an entry is provisional (no rating shown, no rank)
# for its first 8 games
MIN_RANKED_GAMES = g2.PROVISIONAL_GAMES
# Bruce 2026-12-22: the champion can also sit in the maybe board
_COLLECTION_SECTIONS = ("sideboard", "collection", "maybeboard")
# The home page asks for this on every visit. One saved copy is shared by
# every web worker (and survives a worker restart); a stale copy keeps being
# served while one background build refreshes it, so no visitor waits on it.
# Production 2026-12-31: built per worker every minute it cost 7 s a load.
_CACHE_SECONDS = 120

_shared_cache = SharedStatsCache("dragonlord-ladder", version=1, ttl=_CACHE_SECONDS, max_keys=4)


def clear_cache():
    _shared_cache.clear()


def unique_dragon_names(conn_elo) -> set[str] | None:
    """Lower-cased Unique Dragon names from the card catalog (None: catalog can't say)."""
    try:
        rows = conn_elo.execute("SELECT name, rarity, sub_types FROM card_catalog").fetchall()
    except sqlite3.Error:
        return None
    if not rows or not any(str(sub or "").strip() for _, _, sub in rows):
        return None
    return {
        str(name).lower()
        for name, rarity, sub in rows
        if name and str(rarity or "").lower() == "unique" and "dragon" in str(sub or "").lower()
    }


def deck_champion(deck_json, dragons: set[str] | None) -> str | None:
    """The one Unique Dragon in the deck's collection (None: none or several)."""
    try:
        deck = deck_store.loads(deck_json) if isinstance(deck_json, str) else (deck_json or {})
    except (TypeError, ValueError):
        return None
    if not isinstance(deck, dict):
        return None
    found = set()
    for section in _COLLECTION_SECTIONS:
        for card in deck.get(section) or []:
            if not isinstance(card, dict):
                continue
            name = (card.get("name") or "").strip()
            if not name:
                continue
            if dragons is not None:
                if name.lower() in dragons:
                    found.add(name)
            elif (card.get("rarity") or "").lower() == "unique" and (card.get("type") or "").lower() == "minion":
                found.add(name)
    return next(iter(found)) if len(found) == 1 else None


def _naive_utc(ts) -> str:
    """ISO time without an offset (UTC), so every game compares with every other."""
    import datetime

    parsed = datetime.datetime.fromisoformat(str(ts or "").replace("Z", "+00:00"))
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return parsed.isoformat()


def _tables(conn) -> list[str]:
    names = {
        r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN (?, ?)",
            (LEGACY_MATCH_TABLE, SEASON_MATCH_TABLE),
        )
    }
    return [t for t in (LEGACY_MATCH_TABLE, SEASON_MATCH_TABLE) if t in names]


def load_games(match_conn) -> list[dict]:
    """Every Dragonlord Only game, oldest first."""
    games = []
    for table in _tables(match_conn):
        cols = {r[1] for r in match_conn.execute(f"PRAGMA table_info({table})")}
        if not {"match_type", "json_deck_data_winner", "json_deck_data_loser"} <= cols:
            continue
        rows = match_conn.execute(
            # rowid, like the rest of the site: the live tables don't all have
            # a match_id column (production's didn't: "no such column")
            f"""SELECT rowid, winner_id, winner_display_name, losser_id, losser_display_name,
                       timestamp, json_deck_data_winner, json_deck_data_loser
                FROM {table}
                WHERE match_type = ?
                ORDER BY timestamp ASC, rowid ASC""",
            (MATCH_TYPE,),
        ).fetchall()
        for r in rows:
            games.append({
                "match_id": r[0], "winner_id": str(r[1]), "winner_name": r[2],
                "loser_id": str(r[3]), "loser_name": r[4], "timestamp": r[5],
                "winner_deck": r[6], "loser_deck": r[7],
            })
    games.sort(key=lambda g: (g["timestamp"] or "", g["match_id"] or 0))
    return games


def build_ladder(games: list[dict], dragons: set[str] | None) -> dict:
    """Ratings for every (player, champion) entry, from ``games`` in time order."""
    entries: dict[tuple[str, str], dict] = {}
    names: dict[str, str] = {}
    skipped = 0

    def entry(player_id, champion):
        key = (player_id, champion)
        if key not in entries:
            entries[key] = {
                "player_id": player_id, "champion": champion, "rating": g2.Rating(),
                "wins": 0, "losses": 0, "last_played": None,
            }
        return entries[key]

    for game in games:
        w_champ = deck_champion(game["winner_deck"], dragons)
        l_champ = deck_champion(game["loser_deck"], dragons)
        if game["winner_name"]:
            names[game["winner_id"]] = game["winner_name"]
        if game["loser_name"]:
            names[game["loser_id"]] = game["loser_name"]
        if not w_champ or not l_champ:
            skipped += 1  # a deck we can't place on the ladder
            continue
        at = _naive_utc(game["timestamp"])
        winner, loser = entry(game["winner_id"], w_champ), entry(game["loser_id"], l_champ)
        try:
            winner["rating"], loser["rating"] = g2.play(winner["rating"], loser["rating"], at)
        except (TypeError, ValueError):
            skipped += 1
            continue
        winner["wins"] += 1
        loser["losses"] += 1
        winner["last_played"] = loser["last_played"] = game["timestamp"]

    rows = []
    for e in entries.values():
        games_played = e["wins"] + e["losses"]
        provisional = games_played < MIN_RANKED_GAMES
        rows.append({
            # Main-board row shape (EventLeaderboardTable): id, entry_id, name,
            # avatar (here the champion dragon), event_elo, provisional
            "id": e["player_id"],
            "entry_id": f"{e['player_id']}:{e['champion']}",
            "name": names.get(e["player_id"]) or f"Player {e['player_id']}",
            "avatar": e["champion"],
            "event_elo": None if provisional else e["rating"].display,
            "provisional": provisional,
            "provisional_games": games_played,
            "champion": e["champion"],
            "player_id": e["player_id"],
            "player_name": names.get(e["player_id"]) or f"Player {e['player_id']}",
            "rating": e["rating"].display,
            "wins": e["wins"],
            "losses": e["losses"],
            "games": games_played,
            "win_rate": round(100 * e["wins"] / games_played, 1) if games_played else 0.0,
            "ranked": games_played >= MIN_RANKED_GAMES,
            "last_played": e["last_played"],
        })
    rows.sort(key=lambda r: (not r["ranked"], -r["rating"], -r["games"], r["champion"].lower()))
    rank = 0
    for row in rows:
        if row["ranked"]:
            rank += 1
            row["rank"] = rank
        else:
            row["rank"] = None

    champions: dict[str, dict] = {}
    for row in rows:
        c = champions.setdefault(row["champion"], {"champion": row["champion"], "wins": 0, "losses": 0, "players": 0})
        c["wins"] += row["wins"]
        c["losses"] += row["losses"]
        c["players"] += 1
    return {
        "standings": rows,
        "champions": sorted(champions.values(), key=lambda c: (-(c["wins"] + c["losses"]), c["champion"].lower())),
        "stats": {
            "games": len(games) - skipped,
            "players": len({r["player_id"] for r in rows}),
            "entries": len(rows),
            "champions": len(champions),
        },
        "min_ranked_games": MIN_RANKED_GAMES,
    }


def add_champion_images(ladder: dict, image_map: dict | None = None) -> dict:
    """Give each row and champion the dragon's card image file (under /card-images/), or None."""
    if image_map is None:
        try:
            image_map = get_card_image_map()
        except Exception:  # pragma: no cover - a missing image folder must not break the ladder
            logger.warning("Dragonlord ladder: card images unavailable", exc_info=True)
            image_map = {}
    for item in [*ladder.get("standings", []), *ladder.get("champions", [])]:
        item["champion_image"] = image_map.get(card_image_key(item["champion"]))
    return ladder


def leaderboard(match_db=None, elo_db=None) -> dict:
    """The Dragonlord ladder, from the shared cache (rebuilt at most every _CACHE_SECONDS)."""
    key = (str(match_db), str(elo_db))
    data = _shared_cache.get(key, lambda: build_leaderboard(match_db, elo_db))
    if data is None:
        raise RuntimeError("Dragonlord ladder could not be built")
    return data


def build_leaderboard(match_db=None, elo_db=None) -> dict:
    """Build the Dragonlord ladder from the match tables (no cache)."""
    match_conn = sqlite3.connect(str(match_db or webapp_config.MATCH_RECORDS_DB_PATH), timeout=10)
    try:
        games = load_games(match_conn)
    finally:
        match_conn.close()
    dragons = None
    try:
        elo_conn = sqlite3.connect(str(elo_db or webapp_config.ELO_DB_PATH), timeout=10)
        try:
            dragons = unique_dragon_names(elo_conn)
        finally:
            elo_conn.close()
    except sqlite3.Error:
        logger.warning("Dragonlord ladder: card catalog unreadable, using any Unique minion")
    return add_champion_images(build_ladder(games, dragons))
