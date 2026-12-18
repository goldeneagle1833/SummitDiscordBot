"""One player's Summit ratings, for partners (Play Sorcery Online, Four Cores).

Built from the same season and lifetime ladders the Summit site shows, so a
partner gets exactly the numbers on the player's Summit profile. Provisional
ratings (first games on Glicko-2) come back as ``rating: null`` with
``provisional: true``, as on the site. No deck data is included.
"""

import threading
import time

from services.leaderboard import LeaderboardService
from services.summit_player_numbers import bot_player_id

SITE_URL = "https://sorcererssummit.com"
CACHE_SECONDS = 60

_cache: dict = {"at": 0.0, "data": None}
_lock = threading.Lock()


def clear_cache():
    with _lock:
        _cache.update(at=0.0, data=None)


def _ladders():
    """(season leaderboard dict, lifetime rows), rebuilt at most once a minute."""
    with _lock:
        if _cache["data"] is not None and time.monotonic() - _cache["at"] < CACHE_SECONDS:
            return _cache["data"]
    service = LeaderboardService()
    season = service.get_event_leaderboard() or {}
    lifetime = service.get_leaderboard() or []
    data = (season, lifetime)
    with _lock:
        _cache.update(at=time.monotonic(), data=data)
    return data


def _season_entry(row: dict, position: int) -> dict:
    rank = row.get("rank", position)
    return {
        "avatar": row.get("avatar"),
        "rating": row.get("event_elo"),
        "rank": rank,
        "provisional": bool(row.get("provisional")),
        "provisional_games": row.get("provisional_games"),
        "wins": row.get("wins", 0),
        "losses": row.get("losses", 0),
    }


def player_ratings(user_ids: list[str]) -> list[dict]:
    """Ratings for each requested player, in the order asked."""
    season, lifetime = _ladders()
    event = season.get("event") or None
    season_rows = season.get("leaderboard") or []
    by_player: dict[str, list] = {}
    for position, row in enumerate(season_rows, 1):
        by_player.setdefault(str(row.get("id")), []).append((position, row))
    lifetime_by_id = {}
    for position, row in enumerate(lifetime, 1):
        lifetime_by_id[str(row.get("id"))] = (position, row)

    players = []
    for requested in user_ids:
        player_id = str(bot_player_id(requested))
        entries = [_season_entry(row, pos) for pos, row in by_player.get(player_id, [])]
        life = lifetime_by_id.get(player_id)
        name = None
        if by_player.get(player_id):
            name = by_player[player_id][0][1].get("name")
        elif life:
            name = life[1].get("name")
        # Best entry: first settled one (the ladder is best first), else the first
        best = next((e for e in entries if not e["provisional"]), entries[0] if entries else None)
        lifetime_block = None
        if life:
            position, row = life
            lifetime_block = {
                "rating": row.get("elo"),
                "rank": row.get("rank", position),
                "provisional": bool(row.get("provisional")),
                "provisional_games": row.get("provisional_games"),
                "wins": row.get("wins", 0),
                "losses": row.get("losses", 0),
            }
        players.append({
            "user_id": str(requested),
            "found": bool(entries or life),
            "display_name": name,
            "profile_url": f"{SITE_URL}/player/{player_id}",
            "season": None if not event else {
                "name": event.get("event_name"),
                "elo_mode": event.get("elo_mode") or "player",
                "rating": best["rating"] if best else None,
                "rank": best["rank"] if best else None,
                "avatar": best["avatar"] if best else None,
                "provisional": best["provisional"] if best else None,
                "provisional_games": best["provisional_games"] if best else None,
                "wins": best["wins"] if best else 0,
                "losses": best["losses"] if best else 0,
                "avatars": entries if (event.get("elo_mode") == "avatar") else [],
            },
            "lifetime": lifetime_block,
        })
    return players
