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
    ("avatars_10", "Jack of All Avatars", "10 Ranked wins with every Avatar in one season (members together).", "🎴", ("avatar_wins", 10)),
    ("avatars_50", "Master of Many", "50 Ranked wins with every Avatar in one season.", "🌟", ("avatar_wins", 50)),
    ("avatars_100", "Pantheon", "100 Ranked wins with every Avatar in one season.", "🏛️", ("avatar_wins", 100)),
    ("full_roster", "Full Roster", "Every Avatar picked as a member's identity Avatar.", "🧩", ("identity_all", 1)),
    ("war_won", "Victorious", "Win a guild war.", "⚔️", ("wars_won", 1)),
    ("warlords", "Warlords", "Win 5 guild wars.", "🏆", ("wars_won", 5)),
    ("bounty_hunters", "Bounty Hunters", "Help slay a weekly bounty boss.", "🎯", ("awarded", 1)),
    ("bounty_slayers", "Bounty Slayers", "Deal the most damage to a slain bounty boss.", "💀", ("awarded", 1)),
]
KEYS = {a[0] for a in ACHIEVEMENTS}


def _age_days(created_at: str) -> int:
    try:
        made = datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return 0
    return max(0, (datetime.now(timezone.utc) - made).days)


def _progress(measure: str, guild: dict, member_count: int, records: dict, member_ids, media: dict, season: dict,
              extra: dict) -> int:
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
    if measure == "avatar_wins":
        # The lowest count over every Avatar: the guild is only as far as its weakest Avatar
        avatars = extra.get("avatars") or []
        wins = extra.get("avatar_wins") or {}
        return min((wins.get(a, 0) for a in avatars), default=0)
    if measure == "identity_all":
        avatars = {a.casefold() for a in extra.get("avatars") or []}
        picked = {str(a).casefold() for a in extra.get("identities") or [] if a}
        return len(avatars & picked)
    if measure == "wars_won":
        return (extra.get("war_record") or {}).get("won", 0)
    return 0


def avatar_list() -> list[str]:
    """Every Avatar the per-Avatar achievements count (card catalog, else the known list)."""
    from services.event_avatar_badges import KNOWN_AVATARS
    try:
        from services.deck_guides import avatar_names
        catalog = avatar_names()
    except Exception:
        catalog = []
    names = {n.casefold(): n for n in KNOWN_AVATARS}
    for n in catalog:  # catalog spelling wins; new Avatars join automatically
        if n:
            names[n.casefold()] = n
    return sorted(names.values(), key=str.casefold)


def check(repo, guild: dict, member_ids, records: dict, media: dict, season: dict,
          extra: dict | None = None) -> tuple[list[dict], list[dict]]:
    """(every achievement with earned/progress, the ones newly earned just now).

    extra: avatars (list), avatar_wins ({avatar: wins}), identities (picked
    identity Avatars), war_record. Achievements whose data isn't given stay
    as they are (never awarded from missing data).
    """
    member_ids = list(member_ids)
    extra = extra or {}
    needs = {"avatar_wins": "avatar_wins", "identity_all": "identities", "wars_won": "war_record"}
    earned = repo.achievements(guild["id"])
    rows, new = [], []
    for key, title, desc, icon, (measure, target) in ACHIEVEMENTS:
        if measure in needs and needs[measure] not in extra:
            value = 0  # not checked on this page (the guild list skips the slow ones)
        else:
            value = _progress(measure, guild, len(member_ids), records, member_ids, media, season, extra)
        if measure == "identity_all":
            target = max(1, len(extra.get("avatars") or [])) if extra.get("avatars") else 10 ** 6
        row = {"key": key, "title": title, "description": desc, "icon": icon,
               "target": target, "progress": min(value, target), "earned_at": earned.get(key)}
        if not row["earned_at"] and value >= target:
            row["earned_at"] = repo.award_achievement(guild["id"], key)
            new.append(row)
        rows.append(row)
    return rows, new
