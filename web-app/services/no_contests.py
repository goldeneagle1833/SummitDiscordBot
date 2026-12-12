"""No contest games: Play Sorcery Online tables that ended with no result.

Shown on both players' Match History and, for admins and moderators, as a
list that makes dodging easy to see: who reported the no contest and how soon
each player queued again. Never rated, never counted as a game.
"""

from datetime import datetime, timedelta

from repositories import no_contests as repo

# Queue again within this many minutes of a no contest = a quick requeue
QUICK_REQUEUE_MINUTES = 10
# Look this far ahead for a player's next queue join
REQUEUE_LOOKAHEAD = timedelta(hours=24)

QUEUE_LABELS = {
    "ranked": "Ranked",
    "testing": "Casual",
    "unranked": "Unranked",
    "limited": "Limited",
    "points": "Omens",
    "rumble": "Rumble",
    "precon": "Precon",
}


def queue_label(queue_type):
    return QUEUE_LABELS.get(queue_type or "", (queue_type or "Ranked").capitalize())


def _parse(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace(" ", "T"))
    except ValueError:
        return None


def _names(ids):
    from repositories.elo import EloRepository
    from repositories.user_profiles import UserProfileRepository

    ids = [i for i in ids if i]
    names = {}
    try:
        names.update(EloRepository().get_display_names(ids))
    except Exception:
        pass
    try:
        names.update({k: v for k, v in UserProfileRepository().get_custom_display_names(ids).items() if v})
    except Exception:
        pass
    return names


def player_games(player_id, *, show_reporter=False, page=1, per_page=10):
    """One player's no contest games, newest first, with paging.

    ``show_reporter`` (the player themselves, admins, moderators) adds who
    reported each one ("you", "opponent" or None when Play Sorcery Online did
    not say) and both Avatars, which Match History also shows only to them.
    """
    pid = str(player_id)
    page = max(1, int(page or 1))
    per_page = min(50, max(1, int(per_page or 10)))
    rows, total = repo.for_player(pid, limit=per_page, offset=(page - 1) * per_page)
    opponents = [r["player2_id"] if r["player1_id"] == pid else r["player1_id"] for r in rows]
    names = _names(opponents)
    games = []
    for row, opp in zip(rows, opponents):
        me_first = row["player1_id"] == pid
        game = {
            "id": row["id"],
            "queue_type": row["queue_type"],
            "queue_label": queue_label(row["queue_type"]),
            "reported_at": row["reported_at"],
            "paired_at": row["paired_at"],
            "opponent_id": opp,
            "opponent_name": names.get(opp) or "Unknown player",
        }
        if show_reporter:
            # Like Match History, avatars are shown only to the player (and staff)
            game["avatar"] = row["player1_avatar"] if me_first else row["player2_avatar"]
            game["opponent_avatar"] = row["player2_avatar"] if me_first else row["player1_avatar"]
            reporter = row["reporter_id"]
            game["reported_by"] = None if not reporter else ("you" if reporter == pid else "opponent")
        games.append(game)
    total_pages = max(1, -(-total // per_page))
    return {
        "games": games,
        "pagination": {
            "current_page": page,
            "per_page": per_page,
            "total": total,
            "total_pages": total_pages,
            "has_previous": page > 1,
            "has_next": page < total_pages,
        },
    }


def _requeue_minutes(join_times, reported_at):
    """Minutes from the no contest to the player's next queue join (None = none within a day)."""
    if not reported_at:
        return None
    for at in join_times:
        when = _parse(at)
        if when is None or when < reported_at:
            continue
        if when - reported_at > REQUEUE_LOOKAHEAD:
            return None
        return round((when - reported_at).total_seconds() / 60, 1)
    return None


def admin_summary(days=30):
    """No contests over the last ``days`` (0 = all time) with requeue times, and per-player totals."""
    days = max(0, int(days or 0))
    since_iso = (datetime.now() - timedelta(days=days)).isoformat() if days else ""
    rows, first = repo.since(since_iso)
    player_ids = {r["player1_id"] for r in rows} | {r["player2_id"] for r in rows}
    names = _names(player_ids)
    earliest = min((r["reported_at"] for r in rows), default="")
    joins = repo.queue_joins_after(player_ids, earliest) if rows else {}

    games = []
    totals = {}
    for row in rows:
        reported_at = _parse(row["reported_at"])
        paired_at = _parse(row["paired_at"])
        players = []
        for side in ("player1", "player2"):
            pid = row[f"{side}_id"]
            minutes = _requeue_minutes(joins.get(pid, []), reported_at)
            players.append({
                "id": pid,
                "name": names.get(pid) or "Unknown player",
                "avatar": row[f"{side}_avatar"],
                "reported": row["reporter_id"] == pid,
                "requeue_minutes": minutes,
                "quick_requeue": minutes is not None and minutes <= QUICK_REQUEUE_MINUTES,
            })
            t = totals.setdefault(pid, {
                "id": pid, "name": names.get(pid) or "Unknown player",
                "no_contests": 0, "reported": 0, "quick_requeues": 0,
                "opponents": set(), "last_at": None,
            })
            t["no_contests"] += 1
            t["reported"] += int(row["reporter_id"] == pid)
            t["quick_requeues"] += int(minutes is not None and minutes <= QUICK_REQUEUE_MINUTES)
            t["opponents"].add(row["player2_id"] if side == "player1" else row["player1_id"])
            t["last_at"] = max(filter(None, (t["last_at"], row["reported_at"])))
        games.append({
            "id": row["id"],
            "pairing_id": row["pairing_id"],
            "queue_type": row["queue_type"],
            "queue_label": queue_label(row["queue_type"]),
            "paired_at": row["paired_at"],
            "reported_at": row["reported_at"],
            "minutes_at_table": (
                round((reported_at - paired_at).total_seconds() / 60, 1)
                if reported_at and paired_at and reported_at >= paired_at else None
            ),
            "reporter_known": bool(row["reporter_id"]),
            "players": players,
        })

    players = []
    for t in totals.values():
        t["opponents"] = len(t["opponents"])
        players.append(t)
    players.sort(key=lambda p: (-p["quick_requeues"], -p["reported"], -p["no_contests"], p["name"].lower()))
    return {
        "days": days,
        "logging_since": first,
        "quick_requeue_minutes": QUICK_REQUEUE_MINUTES,
        "total": len(games),
        "quick_requeue_games": sum(1 for g in games if any(p["quick_requeue"] for p in g["players"])),
        "games": games,
        "players": players,
    }
