"""Guild achievements: milestones a guild unlocks and keeps.

Each achievement is checked when the guild page is opened (and when the
guild list is built). Once earned it is saved with its date in
guild_achievements and never taken away, even when a new season resets the
win counts or members leave.

Season numbers are the members' combined Ranked record in the current
season (services/guild_stats.py).
"""

from __future__ import annotations

from datetime import datetime, timezone

# key, title, description, icon, (what it measures, target)
ACHIEVEMENTS = [
    ("founded", "Founded", "Start the guild.", "🏰", ("always", 1)),
    ("party", "Full Party", "Have 5 members.", "👥", ("members", 5)),
    ("warband", "Warband", "Have 10 members.", "⚔️", ("members", 10)),
    ("legion", "Legion", "Have 25 members.", "🛡️", ("members", 25)),
    ("banner_raised", "Banner Raised", "Get an emblem and a banner approved.", "🚩", ("media", 2)),
    ("on_camera", "On Camera", "Get a guild video approved.", "🎬", ("video", 1)),
    ("first_win", "First Blood", "Win a Ranked game this season.", "🗡️", ("wins", 1)),
    ("wins_25", "Seasoned", "25 Ranked wins in one season.", "🔥", ("wins", 25)),
    ("wins_100", "Conquerors", "100 Ranked wins in one season.", "👑", ("wins", 100)),
    ("wins_250", "Unstoppable", "250 Ranked wins in one season.", "🐉", ("wins", 250)),
    ("all_play", "All Hands", "Every member plays Ranked this season (3+ members).", "🤝", ("all_play", 1)),
    ("winning_season", "Winning Season", "55% Ranked win rate over 50+ games in a season.", "📈", ("win_rate", 1)),
    ("veterans", "Veterans", "Guild is 90 days old.", "⏳", ("age_days", 90)),
]
KEYS = {a[0] for a in ACHIEVEMENTS}


def _age_days(created_at: str) -> int:
    try:
        made = datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return 0
    return max(0, (datetime.now(timezone.utc) - made).days)


def _progress(measure: str, guild: dict, member_count: int, records: dict, member_ids, media: dict, season: dict) -> int:
    if measure == "always":
        return 1
    if measure == "members":
        return member_count
    if measure == "media":
        return int(bool(media.get("emblem"))) + int(bool(media.get("banner")))
    if measure == "video":
        return int(bool(media.get("video")))
    if measure == "wins":
        return season.get("wins", 0)
    if measure == "all_play":
        ids = list(member_ids)
        return int(len(ids) >= 3 and all(records.get(str(m), {}).get("games", 0) > 0 for m in ids))
    if measure == "win_rate":
        games = season.get("games", 0)
        return int(games >= 50 and season.get("wins", 0) / games >= 0.55)
    if measure == "age_days":
        return _age_days(guild.get("created_at"))
    return 0


def check(repo, guild: dict, member_ids, records: dict, media: dict, season: dict) -> tuple[list[dict], list[dict]]:
    """(every achievement with earned/progress, the ones newly earned just now)."""
    member_ids = list(member_ids)
    earned = repo.achievements(guild["id"])
    rows, new = [], []
    for key, title, desc, icon, (measure, target) in ACHIEVEMENTS:
        value = _progress(measure, guild, len(member_ids), records, member_ids, media, season)
        row = {"key": key, "title": title, "description": desc, "icon": icon,
               "target": target, "progress": min(value, target), "earned_at": earned.get(key)}
        if not row["earned_at"] and value >= target:
            row["earned_at"] = repo.award_achievement(guild["id"], key)
            new.append(row)
        rows.append(row)
    return rows, new
