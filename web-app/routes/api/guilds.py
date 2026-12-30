"""Player guilds (repositories/guilds.py).

Anyone:      GET /guilds, /guilds/<id>, /guilds/invite/<code>, /player/<id>/guilds
Players:     create a guild, join with an invite link, leave
Leader:      edit, invite links, officers, kick, hand over leadership, disband,
             upload emblem/banner and set a YouTube video (all wait for review)
Officers:    invite links, kick members, upload emblem/banner/video
Moderators:  Mod Tools > Guilds: approve/reject media, take media down, disband
"""

from __future__ import annotations

import logging

from functools import wraps

from flask import Blueprint, jsonify, request, send_file, session

from repositories.guilds import (DESCRIPTION_MAX, INVITE_DAYS, MAX_GUILDS_PER_PLAYER, MAX_MEMBERS, MAX_RIVALS,
                                 MEDIA_KINDS, NAME_MAX, TAG_MAX, TAG_MIN, WAR_DAYS, GuildError, GuildRepository)
from services import guild_achievements, guild_boss, guild_roles, guild_stats, guild_wars
from services.summit_player_numbers import bot_player_id
from utils import guild_media
from utils.api_auth import partner_for_key, provided_api_key
from utils.auth import is_moderator, require_admin, require_moderator
from utils.profile_pictures import MAX_UPLOAD_BYTES, PictureError

logger = logging.getLogger(__name__)

guilds_bp = Blueprint("guilds", __name__)

REVIEW_PATH = "/mod-tools?tab=guilds"
KIND_LABELS = {"emblem": "emblem", "banner": "banner", "video": "video"}


def _repo() -> GuildRepository:
    return GuildRepository()


def _site(path: str) -> str:
    try:
        from services.store_checkout import _site_url
        return _site_url(path)
    except Exception:
        return f"https://sorcererssummit.com{path}"


MAX_PARTNER_ID = 64


def _partner_user() -> tuple[str, str | None] | None:
    """(Summit player id, name the partner sent) when PSO or Four Cores acts for a player.

    Partners send the player's Summit id (from POST /api/partner/summit-account)
    in the X-Summit-User-Id header, or as summit_user_id in the JSON body,
    form or query string. Only with a partner key; a browser can't use it.
    """
    if not partner_for_key(provided_api_key()):
        return None
    data = request.get_json(silent=True) if request.is_json else None
    raw = (request.headers.get("X-Summit-User-Id")
           or (data.get("summit_user_id") if isinstance(data, dict) else None)
           or request.form.get("summit_user_id") or request.args.get("summit_user_id"))
    raw = str(raw or "").strip()
    if not raw or len(raw) > MAX_PARTNER_ID:
        return None
    name = request.headers.get("X-Summit-User-Name") or (
        data.get("display_name") if isinstance(data, dict) else None) or request.form.get("display_name")
    return bot_player_id(raw), (str(name).strip()[:60] or None) if name else None


def _staff() -> bool:
    """A signed-in Summit moderator. A partner acting for a player never counts."""
    return bool(session.get("user_id")) and is_moderator()


def require_player(f):
    """A signed-in player, or a partner (PSO / Four Cores) acting for one."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if _me() is None:
            if partner_for_key(provided_api_key()):
                return jsonify({"error": "Send the player's Summit id as X-Summit-User-Id"}), 400
            return jsonify({"error": "Log in first"}), 401
        return f(*args, **kwargs)
    decorated._auth_required = True
    return decorated


def require_partner(f):
    """PSO's keys, the general integration keys, or Four Cores' key."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if not partner_for_key(provided_api_key()):
            return jsonify({"error": "Invalid API key"}), 401
        return f(*args, **kwargs)
    decorated._auth_required = True
    return decorated


def _me() -> tuple[str, str] | None:
    """(player id, display name) of the signed-in player (or the partner's player), or None."""
    raw = session.get("user_id")
    if not raw:
        partner = _partner_user()
        if partner is None:
            return None
        user_id, sent_name = partner
        name = _names([user_id]).get(user_id) or sent_name or "Player"
        return user_id, name[:60]
    user_id = bot_player_id(raw)
    name = session.get("username") or "Player"
    try:
        from repositories.user_profiles import UserProfileRepository
        custom = UserProfileRepository().get_custom_display_names([user_id]).get(user_id)
        if custom:
            name = custom
    except Exception:
        pass
    return user_id, name[:60]


def _notify(channel: str, recipient: str, subject: str, body: str) -> None:
    """Discord DM / admin alert through the bot's notification outbox. Never raises."""
    try:
        import repositories.store as store_mod
        store_mod.StoreRepository(store_mod.STORE_DB_PATH).enqueue_notification(None, channel, str(recipient), subject, body)
    except Exception as e:
        logger.warning("Guild notification not queued: %s", e)


def _dm(user_id: str, subject: str, body: str) -> None:
    if str(user_id).isdigit() and len(str(user_id)) >= 15:  # Discord accounts only
        _notify("discord_dm", user_id, subject, body)


def _pictures(user_ids) -> dict:
    out = {}
    try:
        from repositories.user_profiles import UserProfileRepository
        from routes.api.players import _profile_picture_url
        repo = UserProfileRepository()
        for uid in user_ids:
            try:
                out[uid] = _profile_picture_url(repo.get_by_user_id(str(uid)))
            except Exception:
                out[uid] = None
    except Exception:
        pass
    return out


def _names(user_ids) -> dict:
    try:
        from repositories.user_profiles import UserProfileRepository
        return UserProfileRepository().get_custom_display_names(list(user_ids))
    except Exception:
        return {}


def _media_urls(values: dict) -> dict:
    return {
        "emblem_url": guild_media.public_url(values.get("emblem")),
        "banner_url": guild_media.public_url(values.get("banner")),
        "video_id": values.get("video"),
        "video_embed": guild_media.youtube_embed(values.get("video")),
    }


def _guild_card(guild: dict, media: dict, total: dict | None = None) -> dict:
    return {
        "id": guild["id"],
        "name": guild["name"],
        "tag": guild["tag"],
        "description": guild["description"],
        "member_count": guild.get("member_count"),
        "created_at": guild["created_at"],
        **_media_urls(media),
        **({"season": total} if total is not None else {}),
    }


def _role_in(repo: GuildRepository, guild_id: int, user_id: str | None) -> str | None:
    if not user_id:
        return None
    member = repo.member(guild_id, user_id)
    return member["role"] if member else None


def _achievements(repo, guild: dict, member_ids, records: dict, media: dict, season: dict,
                  extra: dict | None = None) -> list[dict]:
    """Every achievement with progress; saves (and tells the leader about) newly earned ones."""
    try:
        rows, new = guild_achievements.check(repo, guild, member_ids, records, media, season, extra)
    except Exception as e:
        logger.warning("Guild achievements failed for %s: %s", guild.get("id"), e)
        return []
    for row in new:
        if row["key"] == "founded":
            continue
        _dm(guild["leader_id"], f"{guild['name']} earned an achievement",
            f"Your guild **{guild['name']}** unlocked **{row['title']}**: {row['description']}\n\n"
            f"{_site('/guilds/' + str(guild['id']))}")
    return rows


def _error(e: Exception, status: int = 400):
    return jsonify({"error": str(e)}), status


def _limits() -> dict:
    return {"max_guilds": MAX_GUILDS_PER_PLAYER, "max_members": MAX_MEMBERS, "name_max": NAME_MAX,
            "tag_min": TAG_MIN, "tag_max": TAG_MAX, "description_max": DESCRIPTION_MAX,
            "invite_days": list(INVITE_DAYS), "upload_max_mb": MAX_UPLOAD_BYTES // (1024 * 1024),
            "max_rivals": MAX_RIVALS, "war_days": list(WAR_DAYS)}


def _clean_avatar(raw) -> str | None:
    """The catalog spelling of an Avatar, None when not given; GuildError for a name that isn't one."""
    raw = str(raw or "").strip()
    if not raw:
        return None
    for name in guild_achievements.avatar_list():
        if name.casefold() == raw.casefold():
            return name
    raise GuildError("That isn't an Avatar.")


# ----------------------------------------------------------------------
# Public reads
# ----------------------------------------------------------------------

@guilds_bp.route("/guilds", methods=["GET"])
def list_guilds():
    repo = _repo()
    guilds = repo.list_active()
    members = repo.all_members()
    records = guild_stats.season_records(m["user_id"] for m in members)
    by_guild: dict[int, list[str]] = {}
    for m in members:
        by_guild.setdefault(m["guild_id"], []).append(m["user_id"])
    media = repo.approved_media([g["id"] for g in guilds])
    cards = []
    for g in guilds:
        member_ids = by_guild.get(g["id"], [])
        total = guild_stats.totals(records, member_ids)
        card = _guild_card(g, media.get(g["id"], {}), total)
        rows = _achievements(repo, g, member_ids, records, media.get(g["id"], {}), total)
        card["achievements"] = [{"key": r["key"], "title": r["title"], "icon": r["icon"]} for r in rows if r["earned_at"]]
        cards.append(card)
    cards.sort(key=lambda c: (-c["season"]["wins"], -(c["member_count"] or 0), c["name"].lower()))
    me = _me()
    mine = []
    if me:
        mine = [{"id": g["id"], "name": g["name"], "tag": g["tag"], "role": g["role"]} for g in repo.guilds_for(me[0])]
    return jsonify({
        "guilds": cards,
        "mine": mine,
        "logged_in": bool(me),
        "can_create": bool(me) and len(mine) < MAX_GUILDS_PER_PLAYER,
        "limits": _limits(),
        "avatars": guild_achievements.avatar_list() if me else [],
    })


@guilds_bp.route("/guilds/<int:guild_id>", methods=["GET"])
def guild_detail(guild_id: int):
    repo = _repo()
    guild = repo.get(guild_id)
    if guild is None:
        return jsonify({"error": "Guild not found"}), 404
    me = _me()
    my_role = _role_in(repo, guild_id, me[0] if me else None)
    moderator = _staff()
    members = repo.members(guild_id)
    ids = [m["user_id"] for m in members]
    records = guild_stats.season_records(ids)
    pictures = _pictures(ids)
    names = _names(ids)
    state = repo.media_state(guild_id)
    approved = {k: (v["approved"] or {}).get("value") for k, v in state.items()}
    season = guild_stats.totals(records, ids)
    _settle_wars(repo)
    avatars = guild_achievements.avatar_list()
    avatar_wins = guild_stats.avatar_wins(ids)
    war_record = repo.war_record(guild_id)
    achievements = _achievements(repo, guild, ids, records, approved, season, {
        "avatars": avatars, "avatar_wins": avatar_wins,
        "identities": [m.get("identity_avatar") for m in members], "war_record": war_record,
    })
    out = {
        "achievements": achievements,
        **_guild_card({**guild, "member_count": len(members)}, approved, guild_stats.totals(records, ids)),
        "leader_id": guild["leader_id"],
        "members": [{
            "user_id": m["user_id"],
            "name": names.get(m["user_id"]) or m["display_name"],
            "role": m["role"],
            "joined_at": m["joined_at"],
            "picture": pictures.get(m["user_id"]),
            "season": records.get(m["user_id"]),
            "identity_avatar": m.get("identity_avatar"),
        } for m in members],
        "avatars": avatars,
        "avatar_wins": avatar_wins,
        "war_record": war_record,
        "rivals": _rivals(repo, guild_id, ids),
        "rivaled_by": [{"id": g["id"], "name": g["name"], "tag": g["tag"]} for g in repo.rivaled_by(guild_id)],
        "wars": [guild_wars.describe(repo, w, guild_id) for w in repo.wars_for(guild_id)],
        "activity": _activity(repo, guild_id, ids, names),
        "mvp": _mvp(members, records, names, pictures),
        "bounty": _guild_bounty(repo, guild_id),
        "my_role": my_role,
        "my_id": me[0] if me else None,
        "is_moderator": moderator,
        "logged_in": bool(me),
        "limits": _limits(),
    }
    if my_role in ("leader", "officer") or moderator:
        media = {}
        for kind, slot in state.items():
            pending, rejected = slot["pending"], slot["rejected"]
            media[kind] = {
                "pending": bool(pending),
                "pending_submitted_at": pending["submitted_at"] if pending else None,
                "pending_preview": (f"/api/guilds/{guild_id}/media/{pending['id']}/preview"
                                    if pending and kind != "video" else None),
                "pending_video_id": pending["value"] if pending and kind == "video" else None,
                "rejected_reason": (rejected["reason"] or "No reason given") if rejected else None,
                "rejected_at": rejected["reviewed_at"] if rejected else None,
            }
        out["media_review"] = media
        out["discord_role"] = guild_roles.role_name(guild) if guild.get("discord_role_id") else None
        out["invites"] = [{
            "code": i["code"], "created_by_name": i["created_by_name"], "created_at": i["created_at"],
            "expires_at": i["expires_at"], "max_uses": i["max_uses"], "uses": i["uses"], "problem": i["problem"],
        } for i in repo.invites(guild_id)]
    if my_role == "leader" or moderator:
        member_ids = set(ids)
        log = repo.log(guild_id, 30)
        if not moderator:
            # Never name the moderator who reviewed or took something down
            for entry in log:
                if entry["action"].endswith(("_approve", "_reject")) or (
                        entry["action"].endswith("_remove") and entry["actor_id"] not in member_ids):
                    entry["actor_name"] = "A Summit moderator"
                    entry["actor_id"] = ""
                    entry["details"] = ""
        out["log"] = log
    return jsonify(out)


# ----------------------------------------------------------------------
# Rivals, wars, activity
# ----------------------------------------------------------------------

def _war_notice(war: dict) -> None:
    repo = _repo()
    for gid in (war["challenger_id"], war["defender_id"]):
        g = repo.get(gid)
        if not g:
            continue
        other = repo.get(war["defender_id"] if gid == war["challenger_id"] else war["challenger_id"],
                         include_disbanded=True) or {"name": "the other guild"}
        result = "drew" if war["winner_id"] is None else ("won" if war["winner_id"] == gid else "lost")
        mine, theirs = ((war["challenger_wins"], war["defender_wins"]) if gid == war["challenger_id"]
                        else (war["defender_wins"], war["challenger_wins"]))
        _dm(g["leader_id"], f"{g['name']} {result} the war",
            f"The war between **{g['name']}** and **{other['name']}** is over. You {result}, {mine}-{theirs}.\n\n"
            f"{_site('/guilds/' + str(gid))}")


def _settle_wars(repo) -> None:
    try:
        guild_wars.settle(repo, _war_notice)
    except Exception as e:
        logger.warning("Settling guild wars failed: %s", e)


def _rivals(repo, guild_id: int, member_ids) -> list[dict]:
    out = []
    rivals = repo.rivals(guild_id)
    media = repo.approved_media([r["id"] for r in rivals]) if rivals else {}
    for r in rivals:
        theirs = [m["user_id"] for m in repo.members(r["id"])]
        h2h = guild_stats.head_to_head(member_ids, theirs)
        out.append({"id": r["id"], "name": r["name"], "tag": r["tag"],
                    "emblem_url": guild_media.public_url(media.get(r["id"], {}).get("emblem")),
                    "season_wins": h2h["a_wins"], "season_losses": h2h["b_wins"]})
    return out


LOG_FEED = {
    "create": "founded the guild", "join": "joined", "leave": "left", "transfer_leader": "is the new leader",
    "promote": "became an officer", "war_declare": "declared war", "war_accept": "accepted a war",
    "rival_add": "named a new rival", "achievement": "unlocked", "war_end": "war ended", "avatar": "picked",
    "boss_slain": "helped slay the bounty boss",
}


def _utc(stamp) -> str | None:
    """Match timestamps come in a few shapes; give back UTC "YYYY-MM-DD HH:MM:SS" like the guild log."""
    from datetime import datetime, timezone
    if not stamp:
        return None
    try:
        dt = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return str(stamp)
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _activity(repo, guild_id: int, member_ids, names: dict) -> list[dict]:
    """What's been happening: members' newest Ranked results plus guild events, newest first."""
    items = []
    for g in guild_stats.recent_games(member_ids, 12):
        member = g["winner_id"] if g["member_won"] else g["loser_id"]
        items.append({
            "kind": "game", "at": _utc(g["at"]), "won": g["member_won"], "internal": g["both_members"],
            "user_id": member, "name": names.get(member) or (g["winner_name"] if g["member_won"] else g["loser_name"]),
            "opponent_id": g["loser_id"] if g["member_won"] else g["winner_id"],
            "opponent": names.get(g["loser_id"] if g["member_won"] else g["winner_id"])
            or (g["loser_name"] if g["member_won"] else g["winner_name"]),
        })
    titles = {a[0]: a[1] for a in guild_achievements.ACHIEVEMENTS}
    guild_names = {}
    for entry in repo.log(guild_id, 40):
        action = entry["action"]
        if action not in LOG_FEED:
            continue
        detail = entry["details"]
        if action == "achievement":
            detail = titles.get(detail, detail)
        elif action in ("war_declare", "war_accept", "rival_add"):
            try:
                gid = int(detail)
                if gid not in guild_names:
                    other = repo.get(gid, include_disbanded=True)
                    guild_names[gid] = other["name"] if other else ""
                detail = guild_names[gid]
            except (TypeError, ValueError):
                detail = ""
        elif action == "transfer_leader":
            who = detail
            items.append({"kind": "event", "action": action, "at": entry["created_at"], "user_id": who,
                          "name": names.get(who) or "", "text": LOG_FEED[action], "detail": ""})
            continue
        items.append({"kind": "event", "action": action, "at": entry["created_at"],
                      "user_id": entry["actor_id"] if entry["actor_id"] != "system" else None,
                      "name": names.get(entry["actor_id"]) or entry["actor_name"], "text": LOG_FEED[action],
                      "detail": detail})
    items.sort(key=lambda i: str(i["at"] or "").replace("T", " "), reverse=True)
    return items[:20]


def _guild_bounty(repo, guild_id: int) -> dict | None:
    """This guild's part in this week's bounty, plus bosses it has helped slay."""
    try:
        boss, table = _bounty_summary(repo)
    except Exception as e:
        logger.warning("Bounty unavailable: %s", e)
        return None
    mine = next((g for g in table["guilds"] if g["id"] == guild_id), None)
    rank = next((i + 1 for i, g in enumerate(table["guilds"]) if g["id"] == guild_id), None)
    return {"avatar": boss["avatar"], "hp": boss["hp"], "hp_left": table["hp_left"], "ends_at": boss["week_end"],
            "slain_at": boss.get("slain_at"), "damage": mine["damage"] if mine else 0, "rank": rank,
            "guilds": len(table["guilds"]), **guild_boss.boss_kills(guild_id)}


def _mvp(members, records: dict, names: dict, pictures: dict) -> dict | None:
    """The member with the most Ranked wins this season (ties: better win rate)."""
    best = None
    for m in members:
        r = records.get(m["user_id"]) or {}
        if not r.get("wins"):
            continue
        key = (r["wins"], r["wins"] / max(1, r["games"]))
        if best is None or key > best[0]:
            best = (key, m, r)
    if best is None:
        return None
    _, m, r = best
    return {"user_id": m["user_id"], "name": names.get(m["user_id"]) or m["display_name"],
            "picture": pictures.get(m["user_id"]), "season": r}


@guilds_bp.route("/guilds/invite/<code>", methods=["GET"])
def invite_preview(code: str):
    repo = _repo()
    invite = repo.get_invite(code)
    problem = repo.invite_problem(invite)
    guild = repo.get(invite["guild_id"]) if invite else None
    if invite and guild is None:
        problem = "That guild doesn't exist anymore."
    me = _me()
    out = {"problem": problem, "logged_in": bool(me)}
    if guild:
        media = repo.approved_media([guild["id"]]).get(guild["id"], {})
        out["guild"] = _guild_card({**guild, "member_count": len(repo.members(guild["id"]))}, media)
        out["avatars"] = guild_achievements.avatar_list()
        out["taken_avatars"] = sorted(repo.taken_avatars(guild["id"]))
        if me:
            out["already_member"] = repo.member(guild["id"], me[0]) is not None
            out["guild_count"] = repo.guild_count_for(me[0])
            out["max_guilds"] = MAX_GUILDS_PER_PLAYER
    return jsonify(out)


@guilds_bp.route("/player/<player_id>/guilds", methods=["GET"])
def player_guilds(player_id: str):
    repo = _repo()
    rows = repo.guilds_for(bot_player_id(player_id))
    media = repo.approved_media([g["id"] for g in rows])
    return jsonify({"guilds": [{
        "id": g["id"], "name": g["name"], "tag": g["tag"], "role": g["role"], "is_main": i == 0,
        "emblem_url": guild_media.public_url(media.get(g["id"], {}).get("emblem")),
    } for i, g in enumerate(rows)]})


def _bounty_table(repo, boss: dict) -> dict:
    mains = repo.main_guilds()
    table = guild_boss.standings(boss, mains)
    names = _names([h["user_id"] for h in table["hunters"]])
    for h in table["hunters"]:
        h["name"] = names.get(h["user_id"]) or h["name"]
    return table


def _bounty_summary(repo) -> tuple[dict, dict]:
    boss = guild_boss.current_boss()
    table = _bounty_table(repo, boss)
    boss = guild_boss.settle(boss, table, repo)
    return boss, table


@guilds_bp.route("/guilds/bounty", methods=["GET"])
def guild_bounty():
    """This week's bounty boss: Avatar, hit points left, the guild and hunter boards, last week's result."""
    repo = _repo()
    try:
        boss, table = _bounty_summary(repo)
    except Exception as e:
        logger.warning("Bounty unavailable: %s", e)
        return jsonify({"boss": None})
    out = {"boss": {
        "id": boss["id"], "avatar": boss["avatar"], "hp": boss["hp"], "starts_at": boss["week_start"],
        "ends_at": boss["week_end"], "slain_at": boss.get("slain_at"),
        "top_guild_id": boss.get("top_guild_id"), "full_life": guild_boss.FULL_LIFE,
    }, **table}
    last = guild_boss.previous_boss(boss)
    if last:
        last_table = _bounty_table(repo, last)
        last = guild_boss.settle(last, last_table, repo)
        out["previous"] = {"avatar": last["avatar"], "hp": last["hp"], "damage": last_table["damage"],
                           "slain_at": last.get("slain_at"),
                           "top_guild": last_table["guilds"][0] if last_table["guilds"] else None}
    return jsonify(out)


@guilds_bp.route("/admin/guild-bounty", methods=["POST"])
@require_admin
def set_guild_bounty():
    """Admin: change this week's boss. Body {avatar, hp}."""
    data = request.get_json(silent=True) or {}
    try:
        avatar = _clean_avatar(data.get("avatar"))
        hp = int(data.get("hp") or guild_boss.DEFAULT_HP)
    except (GuildError, ValueError) as e:
        return _error(e)
    if not avatar or not 100 <= hp <= 100000:
        return jsonify({"error": "Pick an Avatar and hit points between 100 and 100,000"}), 400
    me = _me() or ("api", "API")
    boss = guild_boss.set_boss(avatar, hp, me[0])
    _log_staff(me, "guild_bounty_set", f"{avatar} {hp}")
    return jsonify({"boss": boss})


@guilds_bp.route("/guilds/tags", methods=["GET"])
def guild_tags():
    """{"tags": {player id: {id, name, tag}}}: the guild tag shown beside each player's name."""
    tags = _repo().main_guilds()
    resp = jsonify({"tags": tags})
    resp.headers["Cache-Control"] = "public, max-age=120"
    return resp


# ----------------------------------------------------------------------
# Players
# ----------------------------------------------------------------------

@guilds_bp.route("/guilds", methods=["POST"])
@require_player
def create_guild():
    me = _me()
    if me is None:
        return jsonify({"error": "Log in to create a guild"}), 401
    data = request.get_json(silent=True) or {}
    try:
        avatar = _clean_avatar(data.get("identity_avatar"))
        guild = _repo().create(me[0], me[1], data.get("name"), data.get("tag"), data.get("description", ""), avatar)
    except GuildError as e:
        return _error(e)
    guild_roles.ensure_role(_repo(), guild, [me[0]])
    return jsonify({"guild": {"id": guild["id"], "name": guild["name"], "tag": guild["tag"]}}), 201


@guilds_bp.route("/guilds/join/<code>", methods=["POST"])
@require_player
def join_guild(code: str):
    me = _me()
    if me is None:
        return jsonify({"error": "Log in to join"}), 401
    repo = _repo()
    data = request.get_json(silent=True) or {}
    try:
        guild = repo.join(code, me[0], me[1], _clean_avatar(data.get("identity_avatar")))
    except GuildError as e:
        return _error(e)
    if guild.get("discord_role_id"):
        guild_roles.give(me[0], guild["discord_role_id"], guild["name"])
    else:
        guild_roles.ensure_role(repo, guild, [m["user_id"] for m in repo.members(guild["id"])])
    _dm(guild["leader_id"], f"{me[1]} joined {guild['name']}",
        f"**{me[1]}** joined your guild **{guild['name']}** [{guild['tag']}].\n\n{_site('/guilds/' + str(guild['id']))}")
    return jsonify({"guild": {"id": guild["id"], "name": guild["name"]}})


@guilds_bp.route("/guilds/<int:guild_id>/leave", methods=["POST"])
@require_player
def leave_guild(guild_id: int):
    me = _me()
    repo = _repo()
    role = _role_in(repo, guild_id, me[0] if me else None)
    if role is None:
        return jsonify({"error": "You're not in this guild"}), 400
    if role == "leader":
        return jsonify({"error": "Leaders can't leave. Hand the guild to another member first, or disband it."}), 400
    repo.remove_member(guild_id, me[0], me[0], me[1], action="leave")
    guild = repo.get(guild_id)
    if guild and guild.get("discord_role_id"):
        guild_roles.take(me[0], guild["discord_role_id"], guild["name"])
    return jsonify({"success": True})


# ----------------------------------------------------------------------
# Leader and officers
# ----------------------------------------------------------------------

def _manager(guild_id: int, leader_only: bool = False):
    """(repo, guild, me, role) for a leader/officer (or moderator), else an error response."""
    repo = _repo()
    guild = repo.get(guild_id)
    if guild is None:
        return None, (jsonify({"error": "Guild not found"}), 404)
    me = _me()
    if me is None:
        return None, (jsonify({"error": "Log in first"}), 401)
    role = _role_in(repo, guild_id, me[0])
    allowed = ("leader",) if leader_only else ("leader", "officer")
    if role not in allowed and not _staff():
        who = "the guild leader" if leader_only else "the guild leader or an officer"
        return None, (jsonify({"error": f"Only {who} can do that"}), 403)
    return (repo, guild, me, role), None


@guilds_bp.route("/guilds/<int:guild_id>", methods=["PATCH"])
@require_player
def edit_guild(guild_id: int):
    ctx, err = _manager(guild_id, leader_only=True)
    if err:
        return err
    repo, guild, me, _ = ctx
    data = request.get_json(silent=True) or {}
    try:
        updated = repo.update(guild_id, me[0], me[1], name=data.get("name"), tag=data.get("tag"),
                              description=data.get("description"))
    except GuildError as e:
        return _error(e)
    if (updated["name"], updated["tag"]) != (guild["name"], guild["tag"]) and updated.get("discord_role_id"):
        guild_roles.rename_role(updated["discord_role_id"], updated)
    else:
        guild_roles.ensure_role(repo, updated, [m["user_id"] for m in repo.members(guild_id)])
    return jsonify({"guild": {"id": updated["id"], "name": updated["name"], "tag": updated["tag"],
                              "description": updated["description"]}})


@guilds_bp.route("/guilds/<int:guild_id>", methods=["DELETE"])
@require_player
def disband_guild(guild_id: int):
    ctx, err = _manager(guild_id, leader_only=True)
    if err:
        return err
    repo, guild, me, role = ctx
    reason = str((request.get_json(silent=True) or {}).get("reason") or "").strip()[:500]
    members = repo.members(guild_id)
    if not repo.disband(guild_id, me[0], me[1], reason):
        return jsonify({"error": "Guild not found"}), 404
    if guild.get("discord_role_id"):
        guild_roles.delete_role(guild["discord_role_id"], guild["name"])
    by_staff = role != "leader"
    for m in members:
        if m["user_id"] == me[0]:
            continue
        body = f"The guild **{guild['name']}** [{guild['tag']}] was disbanded"
        body += " by a Summit moderator." if by_staff else " by its leader."
        if by_staff and reason:
            body += f"\n\n**Reason:** {reason}"
        _dm(m["user_id"], f"{guild['name']} was disbanded", body)
    if by_staff:
        _log_staff(me, "guild_disband", f"guild={guild_id} {guild['name']}", reason)
    return jsonify({"success": True})


@guilds_bp.route("/guilds/<int:guild_id>/members/<user_id>/role", methods=["POST"])
@require_player
def set_member_role(guild_id: int, user_id: str):
    ctx, err = _manager(guild_id, leader_only=True)
    if err:
        return err
    repo, guild, me, _ = ctx
    role = str((request.get_json(silent=True) or {}).get("role") or "")
    try:
        repo.set_role(guild_id, user_id, role, me[0], me[1])
    except GuildError as e:
        return _error(e)
    return jsonify({"success": True})


@guilds_bp.route("/guilds/<int:guild_id>/members/<user_id>/kick", methods=["POST"])
@require_player
def kick_member(guild_id: int, user_id: str):
    ctx, err = _manager(guild_id)
    if err:
        return err
    repo, guild, me, role = ctx
    target = repo.member(guild_id, user_id)
    if target is None:
        return jsonify({"error": "That player isn't in the guild"}), 404
    if target["role"] == "leader":
        return jsonify({"error": "The leader can't be removed"}), 400
    if role == "officer" and target["role"] == "officer":
        return jsonify({"error": "Officers can't remove other officers. Ask the leader."}), 403
    if target["user_id"] == me[0]:
        return jsonify({"error": "Use Leave guild to leave"}), 400
    repo.remove_member(guild_id, user_id, me[0], me[1])
    if guild.get("discord_role_id"):
        guild_roles.take(user_id, guild["discord_role_id"], guild["name"])
    _dm(user_id, f"You were removed from {guild['name']}",
        f"You're no longer a member of the guild **{guild['name']}** [{guild['tag']}].")
    return jsonify({"success": True})


@guilds_bp.route("/guilds/<int:guild_id>/transfer", methods=["POST"])
@require_player
def transfer_leadership(guild_id: int):
    ctx, err = _manager(guild_id, leader_only=True)
    if err:
        return err
    repo, guild, me, _ = ctx
    new_leader = str((request.get_json(silent=True) or {}).get("user_id") or "")
    try:
        repo.transfer_leader(guild_id, new_leader, me[0], me[1])
    except GuildError as e:
        return _error(e)
    _dm(new_leader, f"You're now the leader of {guild['name']}",
        f"**{me[1]}** handed you the leadership of **{guild['name']}** [{guild['tag']}].\n\n"
        f"{_site(f'/guilds/{guild_id}')}")
    return jsonify({"success": True})


@guilds_bp.route("/guilds/<int:guild_id>/invites", methods=["POST"])
@require_player
def create_invite(guild_id: int):
    ctx, err = _manager(guild_id)
    if err:
        return err
    repo, guild, me, _ = ctx
    data = request.get_json(silent=True) or {}
    try:
        days = int(data.get("days", 7))
        max_uses = int(data["max_uses"]) if data.get("max_uses") else None
        invite = repo.create_invite(guild_id, me[0], me[1], days=days, max_uses=max_uses)
    except (TypeError, ValueError) as e:
        return _error(e if isinstance(e, GuildError) else GuildError("Bad invite settings"))
    return jsonify({"invite": {"code": invite["code"], "expires_at": invite["expires_at"],
                               "max_uses": invite["max_uses"], "uses": 0,
                               "url": _site(f"/guilds/join/{invite['code']}")}}), 201


@guilds_bp.route("/guilds/<int:guild_id>/invites/<code>", methods=["DELETE"])
@require_player
def revoke_invite(guild_id: int, code: str):
    ctx, err = _manager(guild_id)
    if err:
        return err
    repo, guild, me, _ = ctx
    if not repo.revoke_invite(guild_id, code, me[0], me[1]):
        return jsonify({"error": "Invite not found"}), 404
    return jsonify({"success": True})


@guilds_bp.route("/guilds/<int:guild_id>/media/<kind>", methods=["POST"])
@require_player
def submit_media(guild_id: int, kind: str):
    """Emblem/banner: multipart field "image" (+ optional crop_x, crop_y, crop_w).
    Video: JSON {"url": "<YouTube link>"}. Everything waits for a moderator."""
    if kind not in MEDIA_KINDS:
        return jsonify({"error": "Unknown kind"}), 404
    ctx, err = _manager(guild_id)
    if err:
        return err
    repo, guild, me, _ = ctx
    try:
        if kind == "video":
            value = guild_media.youtube_id((request.get_json(silent=True) or {}).get("url"))
        else:
            file = request.files.get("image")
            if not file or not file.filename:
                return jsonify({"error": "Choose a picture to upload."}), 400
            crop = None
            if request.form.get("crop_w"):
                crop = {"x": request.form.get("crop_x"), "y": request.form.get("crop_y"),
                        "w": request.form.get("crop_w")}
            webp = guild_media.process(kind, file.read(MAX_UPLOAD_BYTES + 1), crop)
            value = guild_media.save_pending(guild_id, kind, webp)
    except PictureError as e:
        return _error(e)
    media = repo.add_media(guild_id, kind, value, me[0], me[1])
    if kind != "video":
        for old in media.get("superseded", []):
            guild_media.delete(old)
    _notify("discord_mod", "guild-review", f"Guild {KIND_LABELS[kind]} to review",
            f"**{guild['name']}** [{guild['tag']}] sent a new {KIND_LABELS[kind]} for review "
            f"(by {me[1]}).\n\nReview it in Mod Tools > Guilds: {_site(REVIEW_PATH)}")
    return jsonify({"success": True, "status": "pending"}), 201


@guilds_bp.route("/guilds/<int:guild_id>/media/<kind>", methods=["DELETE"])
@require_player
def clear_media(guild_id: int, kind: str):
    if kind not in MEDIA_KINDS:
        return jsonify({"error": "Unknown kind"}), 404
    ctx, err = _manager(guild_id, leader_only=True)
    if err:
        return err
    repo, guild, me, role = ctx
    reason = str((request.get_json(silent=True) or {}).get("reason") or "").strip()[:500]
    removed = repo.remove_media(guild_id, kind, me[0], me[1], reason)
    if removed is None:
        return jsonify({"error": f"No {kind} to remove"}), 404
    if kind != "video":
        guild_media.delete(removed["value"])
    if role != "leader":
        _log_staff(me, f"guild_{kind}_remove", f"guild={guild_id} {guild['name']}", reason)
        body = f"A Summit moderator took down the {kind} of your guild **{guild['name']}**."
        if reason:
            body += f"\n\n**Reason:** {reason}"
        _dm(guild["leader_id"], f"Your guild {kind} was taken down", body)
    return jsonify({"success": True})


@guilds_bp.route("/guilds/<int:guild_id>/media/<int:media_id>/preview", methods=["GET"])
@require_player
def preview_pending(guild_id: int, media_id: int):
    """A pending emblem/banner, only for that guild's leader/officers and moderators."""
    ctx, err = _manager(guild_id)
    if err:
        return err
    repo = ctx[0]
    media = repo.get_media(media_id)
    if not media or media["guild_id"] != guild_id or media["kind"] == "video":
        return jsonify({"error": "Not found"}), 404
    path = guild_media.pending_path(media["value"])
    if path is None:
        public = guild_media.public_url(media["value"])
        return (jsonify({"error": "Not found"}), 404) if not public else send_file(
            str(guild_media._public_dir() / media["value"]), mimetype="image/webp")
    resp = send_file(str(path), mimetype="image/webp")
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


# ----------------------------------------------------------------------
# Identity Avatar, rivals, wars
# ----------------------------------------------------------------------

@guilds_bp.route("/guilds/<int:guild_id>/me/avatar", methods=["POST"])
@require_player
def set_identity_avatar(guild_id: int):
    """Body {avatar}: the Avatar this member stands for (empty clears it). One member per Avatar."""
    me = _me()
    data = request.get_json(silent=True) or {}
    try:
        _repo().set_identity_avatar(guild_id, me[0], _clean_avatar(data.get("avatar")), me[1])
    except GuildError as e:
        return _error(e)
    return jsonify({"success": True})


@guilds_bp.route("/guilds/<int:guild_id>/me/main", methods=["POST"])
@require_player
def set_main_guild(guild_id: int):
    """Show this guild's tag beside my name (I can be in up to 3)."""
    me = _me()
    try:
        _repo().set_main_guild(me[0], guild_id)
    except GuildError as e:
        return _error(e)
    return jsonify({"success": True})


@guilds_bp.route("/guilds/<int:guild_id>/rivals", methods=["POST"])
@require_player
def add_rival(guild_id: int):
    """Body {rival_id}. Leader or officer; up to MAX_RIVALS."""
    ctx, err = _manager(guild_id)
    if err:
        return err
    repo, guild, me, _ = ctx
    data = request.get_json(silent=True) or {}
    try:
        rival_id = int(data.get("rival_id"))
    except (TypeError, ValueError):
        return jsonify({"error": "Pick a guild"}), 400
    try:
        repo.add_rival(guild_id, rival_id, me[0], me[1])
    except GuildError as e:
        return _error(e)
    rival = repo.get(rival_id)
    if rival:
        _dm(rival["leader_id"], f"{guild['name']} named you a rival",
            f"**{guild['name']}** [{guild['tag']}] named your guild **{rival['name']}** as a rival.\n\n"
            f"{_site('/guilds/' + str(guild_id))}")
    return jsonify({"success": True})


@guilds_bp.route("/guilds/<int:guild_id>/rivals/<int:rival_id>", methods=["DELETE"])
@require_player
def remove_rival(guild_id: int, rival_id: int):
    ctx, err = _manager(guild_id)
    if err:
        return err
    repo, _, me, _ = ctx
    if not repo.remove_rival(guild_id, rival_id, me[0], me[1]):
        return jsonify({"error": "They're not a rival"}), 404
    return jsonify({"success": True})


@guilds_bp.route("/guilds/<int:guild_id>/wars", methods=["POST"])
@require_player
def declare_war(guild_id: int):
    """Body {opponent_id, days}: challenge another guild (leader or officer). Their leader or officers accept."""
    ctx, err = _manager(guild_id)
    if err:
        return err
    repo, guild, me, _ = ctx
    data = request.get_json(silent=True) or {}
    try:
        opponent_id, days = int(data.get("opponent_id")), int(data.get("days") or 7)
    except (TypeError, ValueError):
        return jsonify({"error": "Pick a guild and how long the war lasts"}), 400
    _settle_wars(repo)
    try:
        war = repo.declare_war(guild_id, opponent_id, days, me[0], me[1])
    except GuildError as e:
        return _error(e)
    opponent = repo.get(opponent_id)
    if opponent:
        _dm(opponent["leader_id"], f"{guild['name']} declared war",
            f"**{guild['name']}** [{guild['tag']}] challenged **{opponent['name']}** to a {days}-day guild war. "
            "Every Ranked game between your members and theirs scores a point.\n\n"
            f"Accept or decline: {_site('/guilds/' + str(opponent_id) + '?tab=wars')}")
    return jsonify({"war": guild_wars.describe(repo, war, guild_id)}), 201


@guilds_bp.route("/guilds/<int:guild_id>/wars/<int:war_id>/<action>", methods=["POST"])
@require_player
def answer_war(guild_id: int, war_id: int, action: str):
    """accept / decline (the challenged guild) or cancel (the challenger, before it starts)."""
    if action not in ("accept", "decline", "cancel"):
        return jsonify({"error": "Unknown action"}), 404
    ctx, err = _manager(guild_id)
    if err:
        return err
    repo, guild, me, _ = ctx
    _settle_wars(repo)
    if action == "cancel":
        if not repo.cancel_war(war_id, guild_id, me[0], me[1]):
            return jsonify({"error": "Only a war you declared that hasn't started can be called off"}), 400
        return jsonify({"success": True})
    try:
        war = repo.answer_war(war_id, guild_id, action == "accept", me[0], me[1])
    except GuildError as e:
        return _error(e)
    challenger = repo.get(war["challenger_id"])
    if challenger:
        if action == "accept":
            text = (f"**{guild['name']}** accepted your war. It runs until {war['ends_at']} UTC. "
                    "Every Ranked game between your members and theirs counts.")
        else:
            text = f"**{guild['name']}** declined your war."
        _dm(challenger["leader_id"], f"War {action}ed", f"{text}\n\n{_site('/guilds/' + str(challenger['id']))}")
    return jsonify({"war": guild_wars.describe(repo, war, guild_id)})


@guilds_bp.route("/guilds/wars", methods=["GET"])
def list_wars():
    """Running wars (and the 10 newest finished ones) across every guild."""
    repo = _repo()
    _settle_wars(repo)
    seen, active, finished = set(), [], []
    for g in repo.list_active():
        for w in repo.wars_for(g["id"], ("active", "finished"), 10):
            if w["id"] in seen:
                continue
            seen.add(w["id"])
            (active if w["status"] == "active" else finished).append(w)
    finished.sort(key=lambda w: w["ends_at"] or "", reverse=True)
    return jsonify({"active": [guild_wars.describe(repo, w) for w in active],
                    "finished": [guild_wars.describe(repo, w) for w in finished[:10]]})


# ----------------------------------------------------------------------
# Partner sync (PSO, Four Cores)
# ----------------------------------------------------------------------

SYNC_ACTIONS = {"create", "join", "leave", "kick", "promote", "demote", "transfer_leader", "edit", "disband",
                "avatar", "rival_add", "rival_remove", "war_declare", "war_accept", "war_decline",
                "war_cancel", "war_end", "achievement", "boss_slain", "emblem_approve", "banner_approve", "video_approve",
                "emblem_remove", "banner_remove", "video_remove"}
STAFF_ACTIONS = ("_approve", "_remove")


@guilds_bp.route("/partner/guilds/changes", methods=["GET"])
@require_partner
def partner_guild_changes():
    """GET /api/partner/guilds/changes?after=<last id>&limit=200

    Every guild change since the last one the partner saw, oldest first, so
    PSO / Four Cores can keep their copy of guilds and memberships in step.
    Moderators are never named.
    """
    try:
        after = max(0, int(request.args.get("after") or 0))
        limit = max(1, min(500, int(request.args.get("limit") or 200)))
    except ValueError:
        return jsonify({"error": "after and limit must be numbers"}), 400
    rows = _repo().changes_after(after, limit)
    changes = []
    for r in rows:
        if r["action"] not in SYNC_ACTIONS:
            continue
        action = r["action"]
        staff = action.endswith(STAFF_ACTIONS) or action == "kick" or (
            action == "disband" and r["actor_id"] != r.get("leader_id"))
        changes.append({
            "id": r["id"], "guild_id": r["guild_id"], "action": action, "at": r["created_at"],
            # who did it (never a moderator); for kick / promote / demote / transfer_leader,
            # target is the player it happened to; for rival_* / war_declare, the other guild's id
            "user_id": None if staff or r["actor_id"] == "system" else r["actor_id"],
            "target": None if action in ("disband", "edit") or action.endswith(STAFF_ACTIONS)
            else (r["details"] or None),
        })
    last = rows[-1]["id"] if rows else after
    return jsonify({"changes": changes, "last_id": last, "more": len(rows) == limit})


@guilds_bp.route("/partner/guilds/export", methods=["GET"])
@require_partner
def partner_guild_export():
    """Every active guild with its members, roles and identity Avatars: a full copy to start a sync from."""
    repo = _repo()
    guilds = repo.list_active()
    media = repo.approved_media([g["id"] for g in guilds])
    by_guild: dict = {}
    for m in repo.all_members():
        by_guild.setdefault(m["guild_id"], []).append({
            "summit_user_id": m["user_id"], "display_name": m["display_name"], "role": m["role"],
            "joined_at": m["joined_at"], "identity_avatar": m.get("identity_avatar"),
        })
    return jsonify({
        "last_id": repo.last_log_id(),
        "guilds": [{
            **_guild_card(g, media.get(g["id"], {})),
            "page_url": _site("/guilds/" + str(g["id"])),
            "leader_id": g["leader_id"],
            "members": by_guild.get(g["id"], []),
            "rivals": [r["id"] for r in repo.rivals(g["id"])],
        } for g in guilds],
    })


# ----------------------------------------------------------------------
# Moderators (Mod Tools > Guilds)
# ----------------------------------------------------------------------

def _log_staff(me, action: str, target: str, reason: str = "") -> None:
    try:
        from repositories.audit import AuditRepository
        AuditRepository().log_action(me[0], me[1], action, target_name=target, details=reason or None)
    except Exception as e:
        logger.warning("Guild staff action not audit-logged: %s", e)


def _review_row(m: dict) -> dict:
    return {
        "id": m["id"], "guild_id": m["guild_id"], "guild_name": m["guild_name"], "guild_tag": m["guild_tag"],
        "kind": m["kind"], "status": m["status"],
        "submitted_by": m["submitted_by"], "submitted_by_name": m["submitted_by_name"],
        "submitted_at": m["submitted_at"], "reviewed_by_name": m.get("reviewed_by_name"),
        "reviewed_at": m.get("reviewed_at"), "reason": m.get("reason"),
        "preview": (f"/api/mod/guilds/media/{m['id']}/file" if m["kind"] != "video" else None),
        "video_id": m["value"] if m["kind"] == "video" else None,
    }


@guilds_bp.route("/mod/guilds", methods=["GET"])
@require_moderator
def mod_guilds():
    repo = _repo()
    guilds = repo.list_active()
    media = repo.approved_media([g["id"] for g in guilds])
    return jsonify({
        "pending": [_review_row(m) for m in repo.pending_media()],
        "recent": [_review_row(m) for m in repo.reviewed_media()],
        "guilds": [{**_guild_card(g, media.get(g["id"], {})), "leader_id": g["leader_id"]} for g in guilds],
    })


@guilds_bp.route("/mod/guilds/pending-count", methods=["GET"])
@require_moderator
def mod_pending_count():
    return jsonify({"pending": _repo().pending_count()})


@guilds_bp.route("/mod/guilds/media/<int:media_id>/file", methods=["GET"])
@require_moderator
def mod_media_file(media_id: int):
    media = _repo().get_media(media_id)
    if not media or media["kind"] == "video":
        return jsonify({"error": "Not found"}), 404
    path = guild_media.pending_path(media["value"])
    if path is None and guild_media.valid_file(media["value"]):
        candidate = guild_media._public_dir() / media["value"]
        path = candidate if candidate.is_file() else None
    if path is None:
        return jsonify({"error": "File is gone (rejected or replaced)"}), 404
    resp = send_file(str(path), mimetype="image/webp")
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


@guilds_bp.route("/mod/guilds/media/<int:media_id>/<action>", methods=["POST"])
@require_moderator
def mod_review_media(media_id: int, action: str):
    if action not in ("approve", "reject"):
        return jsonify({"error": "action must be approve or reject"}), 404
    reason = str((request.get_json(silent=True) or {}).get("reason") or "").strip()[:500]
    me = _me() or ("api", "API")
    repo = _repo()
    item = repo.get_media(media_id)
    if item is None:
        return jsonify({"error": "Not found"}), 404
    guild = repo.get(item["guild_id"])
    if guild is None:
        return jsonify({"error": "That guild was disbanded"}), 400
    approve = action == "approve"
    if approve and item["kind"] != "video" and not guild_media.publish(item["value"]):
        return jsonify({"error": "The picture file is missing. Ask the guild to upload it again."}), 400
    try:
        item, previous = repo.review_media(media_id, approve, me[0], me[1], reason)
    except GuildError as e:
        return _error(e)
    if item["kind"] != "video":
        if not approve:
            guild_media.delete(item["value"])
        elif previous:
            guild_media.delete(previous["value"])
    _log_staff(me, f"guild_{item['kind']}_{action}", f"guild={guild['id']} {guild['name']}", reason)
    label = KIND_LABELS[item["kind"]]
    if approve:
        body = f"Your new {label} for **{guild['name']}** was approved and is live.\n\n{_site('/guilds/' + str(guild['id']))}"
        subject = f"Guild {label} approved"
    else:
        body = f"Your new {label} for **{guild['name']}** wasn't approved."
        if reason:
            body += f"\n\n**Reason:** {reason}"
        body += f"\n\nYou can send a different one from the guild page: {_site('/guilds/' + str(guild['id']))}"
        subject = f"Guild {label} not approved"
    _dm(item["submitted_by"], subject, body)
    return jsonify({"success": True, "status": item["status"]})
