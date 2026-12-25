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
    "dragonlord": "Dragonlord Only",
    "limited": "Limited",
    "points": "Omens",
    "rumble": "Rumble",
    "precon": "Precon",
}


# Same keys as the bot's services/no_contest_reasons.py (what PSO sends)
REASON_LABELS = {
    "opponent_no_show": "Opponent didn't show up",
    "opponent_left": "Opponent left or stopped responding",
    "game_broken": "Game broke (ruling or bug)",
    "technical": "Technical problem",
    "not_playing": "Didn't want to play this opponent",
    "other": "Other",
}
NO_REASON_LABEL = "No reason given"


def reason_label(key):
    if not key:
        return NO_REASON_LABEL
    return REASON_LABELS.get(key, str(key).replace("_", " ").capitalize())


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
    missing = [i for i in ids if not names.get(i)]
    if missing:
        # New or Casual/Unranked-only players have no ladder standing yet
        try:
            found = repo.recent_names(missing)
        except Exception:
            found = {}
        profiles = UserProfileRepository()
        for uid in missing:
            name = found.get(uid)
            if not name:
                try:
                    profile = profiles.get_by_user_id(uid)
                    name = profile and profile.get("display_name")
                except Exception:
                    name = None
            if name:
                names[uid] = name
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
    awards = repo.awards_for([r["id"] for r in rows])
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
        award = awards.get(row["id"])
        if award and award["status"] == "done":
            # A moderator picked the winner: the game is now a normal match
            game["winner_picked"] = {"won": award["winner_id"] == pid, "match_id": award["match_id"]}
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
    awards = repo.awards_for([r["id"] for r in rows]) if rows else {}
    replays = repo.replay_links(
        [r["pairing_id"] for r in rows if r["queue_type"] != "limited"]
    ) if rows else {}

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
            "reason": row.get("reason"),
            "reason_label": reason_label(row.get("reason")),
            "reason_note": row.get("reason_note"),
            "players": players,
            "winner_pick": _award_view(awards.get(row["id"]), names),
            "replay_url": _safe_link(replays.get(row["pairing_id"])) if row["queue_type"] != "limited" else None,
        })

    reason_counts = {}
    for g in games:
        reason_counts[g["reason_label"]] = reason_counts.get(g["reason_label"], 0) + 1
    reasons = [
        {"label": label, "count": n}
        for label, n in sorted(reason_counts.items(), key=lambda x: (-x[1], x[0]))
    ]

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
        "reasons": reasons,
    }


def _award_view(award, names):
    if not award:
        return None
    return {
        "status": award["status"],  # pending, done or error
        "winner_id": award["winner_id"],
        "winner_name": names.get(award["winner_id"]) or "Unknown player",
        "match_id": award["match_id"],
        "result": award["result"],
        "picked_by": award["requested_by_name"],
        "picked_at": award["created_at"],
    }


class PickWinnerError(ValueError):
    pass


def pick_winner(no_contest_id, winner_id, by_id, by_name):
    """Queue an admin's winner pick for a no contest game. Returns (pick, created).

    The bot records it like a normal result of that queue (rated, counted)
    within about 30 seconds.
    """
    game = repo.get_game(no_contest_id)
    if not game:
        raise PickWinnerError("No contest game not found")
    winner_id = str(winner_id or "")
    players = (game["player1_id"], game["player2_id"])
    if winner_id not in players:
        raise PickWinnerError("The winner must be one of the two players")
    loser_id = players[1] if winner_id == players[0] else players[0]
    award, created = repo.request_award(game["id"], winner_id, loser_id, by_id, by_name)
    return _award_view(award, _names(players)), created


def _safe_link(url):
    """Only http(s) links reach the page."""
    url = (url or "").strip()
    return url if url.startswith(("https://", "http://")) else None
