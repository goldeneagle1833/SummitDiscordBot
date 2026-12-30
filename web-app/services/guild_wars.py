"""Guild wars: one guild challenges another for 3, 7 or 14 days.

Once the defender accepts, both rosters are locked (players in both guilds
sit it out) and every Ranked game between the two rosters until the war ends
scores one point for the winner's side. Scores are read live from the match
table while the war runs and saved once it ends.
"""

from __future__ import annotations

import logging

from repositories.guilds import GuildRepository
from services import guild_stats

logger = logging.getLogger(__name__)


def score(repo: GuildRepository, war: dict) -> dict:
    """{challenger_id: wins, defender_id: wins} for a running or finished war."""
    c, d = war["challenger_id"], war["defender_id"]
    if war["status"] == "finished":
        return {c: war["challenger_wins"] or 0, d: war["defender_wins"] or 0}
    if war["status"] != "active":
        return {c: 0, d: 0}
    rosters = repo.war_rosters(war["id"])
    h2h = guild_stats.head_to_head(rosters.get(c, []), rosters.get(d, []),
                                   since=war["starts_at"], until=war["ends_at"])
    return {c: h2h["a_wins"], d: h2h["b_wins"]}


def settle(repo: GuildRepository, notify=None) -> list[dict]:
    """Finish every war whose time is up. notify(war, guilds) is called for each."""
    done = []
    for war in repo.wars_ended_unscored():
        s = score(repo, war)
        finished = repo.finish_war(war["id"], s[war["challenger_id"]], s[war["defender_id"]])
        if finished:
            done.append(finished)
            if notify:
                try:
                    notify(finished)
                except Exception as e:
                    logger.warning("Guild war %s notice failed: %s", war["id"], e)
    return done


def describe(repo: GuildRepository, war: dict, guild_id: int | None = None, cards: dict | None = None) -> dict:
    """A war for the API, from guild_id's side when given."""
    from utils import guild_media
    cards = cards or {}
    s = score(repo, war)
    media = repo.approved_media([war["challenger_id"], war["defender_id"]])
    def side(gid):
        g = cards.get(gid) or repo.get(gid, include_disbanded=True) or {}
        return {"id": gid, "name": g.get("name") or "Disbanded guild", "tag": g.get("tag") or "",
                "emblem_url": guild_media.public_url(media.get(gid, {}).get("emblem")), "wins": s.get(gid, 0)}
    out = {
        "id": war["id"], "status": war["status"], "days": war["days"],
        "created_at": war["created_at"], "starts_at": war["starts_at"], "ends_at": war["ends_at"],
        "challenger": side(war["challenger_id"]), "defender": side(war["defender_id"]),
        "winner_id": war["winner_id"],
    }
    if guild_id is not None:
        out["we_challenged"] = war["challenger_id"] == int(guild_id)
        if war["status"] == "finished":
            out["result"] = ("draw" if war["winner_id"] is None
                             else "won" if war["winner_id"] == int(guild_id) else "lost")
    return out
