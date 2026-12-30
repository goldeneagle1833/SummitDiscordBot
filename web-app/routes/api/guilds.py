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
import re

from functools import wraps

from flask import Blueprint, jsonify, request, send_file, session

from repositories.guilds import (DESCRIPTION_MAX, INVITE_DAYS, MAX_GUILDS_PER_PLAYER, MAX_MEMBERS, MAX_RIVALS,
                                 MEDIA_KINDS, NAME_MAX, TAG_MAX, TAG_MIN, GuildError, GuildRepository)
from services import guild_achievements, guild_roles, guild_stats
from services.summit_player_numbers import bot_player_id
from utils import guild_media
from utils.api_auth import partner_for_key, provided_api_key
from utils.auth import is_moderator, require_admin, require_moderator
from utils.profile_pictures import MAX_UPLOAD_BYTES, PictureError

logger = logging.getLogger(__name__)

guilds_bp = Blueprint("guilds", __name__)

REVIEW_PATH = "/mod-tools?tab=community-groups"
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


# ----------------------------------------------------------------------
# Pilot: until the "guilds" pilot is on for everyone, only admins and the
# players added to it on Admin > Pilots can see or use guilds.
# ----------------------------------------------------------------------

PILOT = "community_groups"
# Read by every page (tags beside names, profile chips): answer "no guilds" instead of 404
PILOT_EMPTY = {
    "guilds.guild_tags": {"tags": {}},
    "guilds.player_guilds": {"guilds": [], "props_received": 0, "show_banner": True},
}


def pilot_open_to_viewer() -> bool:
    """Groups are on for everyone, or for this admin / pilot player / partner's player."""
    from services.pilots import is_pilot_active
    from utils.auth import is_admin

    if is_pilot_active(PILOT):
        return True
    if session.get("user_id"):
        return is_admin() or is_pilot_active(PILOT, session.get("user_id"))
    if provided_api_key():
        partner = _partner_user()
        if partner is not None:  # PSO / Four Cores acting for a player: that player must be in the pilot
            return is_pilot_active(PILOT, partner[0])
        # A partner key with no player (sync export, reading lists) or a Summit server key
        return bool(partner_for_key(provided_api_key())) or is_admin()
    return False


@guilds_bp.before_request
def _pilot_gate():
    endpoint = (request.endpoint or "").split("api.", 1)[-1]
    if endpoint.startswith("guilds.mod_") or request.path.startswith("/api/mod/"):
        return None  # moderator review queue: moderators always
    if pilot_open_to_viewer():
        return None
    if endpoint in PILOT_EMPTY:
        resp = jsonify(PILOT_EMPTY[endpoint])
        resp.headers["Cache-Control"] = "private, no-store"
        return resp
    return jsonify({"error": "Group not found"}), 404


# Players and partners never see the word "guild": every JSON answer from this
# blueprint renames these keys on the way out (the code and database keep "guild").
_OUT_KEYS = {"guild": "group", "guilds": "groups", "guild_id": "group_id", "guild_name": "group_name",
             "guild_tag": "group_tag", "max_guilds": "max_groups", "guild_count": "group_count"}


def _rename_keys(value):
    if isinstance(value, dict):
        return {_OUT_KEYS.get(k, k): _rename_keys(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_rename_keys(v) for v in value]
    return value


@guilds_bp.after_request
def _group_words(resp):
    if resp.is_json and not resp.direct_passthrough:
        try:
            import json as _json
            data = resp.get_json(silent=True)
            if data is not None:
                resp.set_data(_json.dumps(_rename_keys(data)))
        except Exception:
            logger.warning("renaming group keys failed", exc_info=True)
    return resp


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
            f"Your group **{guild['name']}** unlocked **{row['title']}**: {row['description']}\n\n"
            f"{_site('/groups/' + str(guild['id']))}")
    return rows


def _error(e: Exception, status: int = 400):
    return jsonify({"error": str(e)}), status


def _limits() -> dict:
    return {"max_guilds": MAX_GUILDS_PER_PLAYER, "max_members": MAX_MEMBERS, "name_max": NAME_MAX,
            "tag_min": TAG_MIN, "tag_max": TAG_MAX, "description_max": DESCRIPTION_MAX,
            "invite_days": list(INVITE_DAYS), "upload_max_mb": MAX_UPLOAD_BYTES // (1024 * 1024),
            "max_rivals": MAX_RIVALS}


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

TILE_EVENTS = {"join": "joined the group", "achievement": "unlocked", "promote": "became an officer",
               "create": "founded the group", "rival_add": "named a new rival"}


def _tile(repo, guild: dict, summary: dict, names: dict) -> dict:
    """Extra bits for a /guilds tile: most played Avatar, wins this week, a hot tag and the latest news."""
    from datetime import datetime, timedelta, timezone
    out = {"top_avatar": summary.get("top_avatar"), "top_avatar_games": summary.get("top_avatar_games") or 0,
           "week_wins": summary.get("week_wins") or 0, "hot": None, "news": None}
    week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    try:
        log = repo.log(guild["id"], 30)
    except Exception:
        log = []
    streak = summary.get("streak")
    joins = sum(1 for e in log if e["action"] == "join" and e["created_at"] >= week_ago)
    if streak:
        out["hot"] = f"{names.get(streak['user_id']) or 'A member'} is on a {streak['wins']} win run"
    elif joins >= 2:
        out["hot"] = f"{joins} new members this week"
    titles = {a[0]: a[1] for a in guild_achievements.ACHIEVEMENTS}
    news = []
    win = summary.get("latest_win")
    if win:
        news.append({"at": _utc(win["at"]), "user_id": win["winner_id"], "name": names.get(win["winner_id"]) or "",
                     "text": "beat " + (names.get(win["loser_id"]) or win["loser_name"] or "an opponent") + " in Ranked"})
    for e in log:
        if e["action"] not in TILE_EVENTS or (e["action"] == "achievement" and e["details"] not in titles):
            continue
        text = TILE_EVENTS[e["action"]]
        if e["action"] == "achievement":
            text += " " + titles[e["details"]]
        elif e["action"] == "rival_add":
            continue  # needs the other guild's name; keep tiles cheap
        actor = e["details"] if e["action"] == "promote" else e["actor_id"]
        news.append({"at": e["created_at"], "user_id": None if actor == "system" else actor,
                     "name": guild["name"] if e["action"] == "achievement" else (names.get(actor) or e["actor_name"]),
                     "text": text})
        break
    if news:
        out["news"] = max(news, key=lambda n: str(n["at"] or ""))
    return out


@guilds_bp.route("/community-groups", methods=["GET"])
def list_guilds():
    repo = _repo()
    guilds = repo.list_active()
    members = repo.all_members()
    records = guild_stats.season_records(m["user_id"] for m in members)
    by_guild: dict[int, list[str]] = {}
    for m in members:
        by_guild.setdefault(m["guild_id"], []).append(m["user_id"])
    media = repo.approved_media([g["id"] for g in guilds])
    summaries = guild_stats.guild_summaries({g["id"]: by_guild.get(g["id"], []) for g in guilds})
    display = {m["user_id"]: m["display_name"] for m in members}
    names = {**display, **_names(list(display))}
    cards = []
    for g in guilds:
        member_ids = by_guild.get(g["id"], [])
        total = guild_stats.totals(records, member_ids)
        card = _guild_card(g, media.get(g["id"], {}), total)
        rows = _achievements(repo, g, member_ids, records, media.get(g["id"], {}), total)
        card["achievements"] = [{"key": r["key"], "title": r["title"], "icon": r["icon"]} for r in rows if r["earned_at"]]
        card.update(_tile(repo, g, summaries.get(g["id"]) or {}, names))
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


@guilds_bp.route("/community-groups/<int:guild_id>", methods=["GET"])
def guild_detail(guild_id: int):
    repo = _repo()
    guild = repo.get(guild_id)
    if guild is None:
        return jsonify({"error": "Group not found"}), 404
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
    avatars = guild_achievements.avatar_list()
    avatar_wins = guild_stats.avatar_wins(ids)
    achievements = _achievements(repo, guild, ids, records, approved, season, {
        "avatars": avatars, "avatar_wins": avatar_wins,
        "identities": [m.get("identity_avatar") for m in members],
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
        "rivals": _rivals(repo, guild_id, ids),
        "rivaled_by": [{"id": g["id"], "name": g["name"], "tag": g["tag"]} for g in repo.rivaled_by(guild_id)],
        "activity": _with_reactions(repo, guild_id, _activity(
            repo, guild_id, ids, {**{m["user_id"]: m["display_name"] for m in members}, **names}, records, pictures),
            me[0] if me else None, bool(my_role) or moderator),
        "mvp": _mvp(members, records, names, pictures),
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
                "pending_preview": (f"/api/community-groups/{guild_id}/media/{pending['id']}/preview"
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
# Rivals, activity
# ----------------------------------------------------------------------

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
    "create": "founded the group", "join": "joined", "leave": "left", "transfer_leader": "is the new leader",
    "promote": "became an officer",
    "rival_add": "named a new rival", "achievement": "unlocked", "avatar": "picked",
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


WIN_MILESTONES = (10, 25, 50, 75, 100, 150, 200, 250, 300, 400, 500)
STREAK_MIN = 3


def _member_milestones(games: list[dict], records: dict, names: dict) -> list[dict]:
    """Accomplishments read from members' newest games: win streaks and season win milestones.

    ``games`` are newest first. A member's Nth most recent win is their
    (season wins - N + 1)th win, so a milestone shows at the game that reached it.
    """
    items = []
    by_member: dict[str, list[dict]] = {}
    for g in games:
        for member, won in ((g["winner_id"], True), (g["loser_id"], False)):
            if member in g["_members"]:
                by_member.setdefault(member, []).append({"won": won, "at": g["at"]})
    for member, played in by_member.items():
        name = names.get(member) or ""
        streak = 0
        for p in played:
            if not p["won"]:
                break
            streak += 1
        if streak >= STREAK_MIN:
            items.append({"kind": "milestone", "action": "streak", "at": _utc(played[0]["at"]), "user_id": member,
                          "key": f"streak:{member}:{_utc(played[0]['at'])}",
                          "name": name, "text": f"is on a {streak} game Ranked win streak", "detail": str(streak)})
        total = int((records.get(member) or {}).get("wins") or 0)
        wins = [p for p in played if p["won"]]
        for n, p in enumerate(wins):
            number = total - n
            if number in WIN_MILESTONES:
                items.append({"kind": "milestone", "action": "wins", "at": _utc(p["at"]), "user_id": member,
                              "key": f"wins:{member}:{number}",
                              "name": name, "text": f"hit {number} Ranked wins this season", "detail": str(number)})
    return items


def _activity(repo, guild_id: int, member_ids, names: dict, records: dict | None = None,
              pictures: dict | None = None) -> list[dict]:
    """What members have been up to, newest first: Ranked results (rival games marked),
    accomplishments (win streaks, season win milestones, guild achievements) and guild events."""
    items = []
    members = {str(u) for u in member_ids}
    rival_ids = set()
    try:
        for r in repo.rivals(guild_id):
            rival_ids.update(m["user_id"] for m in repo.members(r["id"]))
    except Exception as e:
        logger.warning("Guild rival members unavailable: %s", e)
    games = guild_stats.recent_games(member_ids, 40)
    for g in games:
        g["_members"] = members
    for g in games[:12]:
        member = g["winner_id"] if g["member_won"] else g["loser_id"]
        opponent_id = g["loser_id"] if g["member_won"] else g["winner_id"]
        items.append({
            "kind": "game", "at": _utc(g["at"]), "won": g["member_won"], "internal": g["both_members"],
            "key": f"game:{g['winner_id']}:{g['loser_id']}:{_utc(g['at'])}",
            "rival": not g["both_members"] and opponent_id in rival_ids,
            "user_id": member, "name": names.get(member) or (g["winner_name"] if g["member_won"] else g["loser_name"]),
            "opponent_id": opponent_id,
            "opponent": names.get(opponent_id) or (g["loser_name"] if g["member_won"] else g["winner_name"]),
        })
    items.extend(_member_milestones(games, records or {}, names))
    titles = {a[0]: a[1] for a in guild_achievements.ACHIEVEMENTS}
    guild_names = {}
    for entry in repo.log(guild_id, 40):
        action = entry["action"]
        if action not in LOG_FEED:
            continue
        detail = entry["details"]
        if action == "achievement":
            if detail not in titles:
                continue  # an achievement that no longer exists
            detail = titles[detail]
        elif action in ("join", "create"):
            detail = ""  # join holds the invite code, which stays private
        elif action == "rival_add":
            try:
                gid = int(detail)
                if gid not in guild_names:
                    other = repo.get(gid, include_disbanded=True)
                    guild_names[gid] = other["name"] if other else ""
                detail = guild_names[gid]
            except (TypeError, ValueError):
                detail = ""
        elif action in ("transfer_leader", "promote"):
            who = detail
            items.append({"kind": "event", "action": action, "at": entry["created_at"], "user_id": who,
                          "key": f"log:{entry['id']}",
                          "name": names.get(who) or "", "text": LOG_FEED[action], "detail": ""})
            continue
        items.append({"kind": "event", "action": action, "at": entry["created_at"], "key": f"log:{entry['id']}",
                      "user_id": entry["actor_id"] if entry["actor_id"] != "system" else None,
                      "name": names.get(entry["actor_id"]) or entry["actor_name"], "text": LOG_FEED[action],
                      "detail": detail})
    for i in items:
        i["picture"] = (pictures or {}).get(i.get("user_id")) if i.get("user_id") else None
    items.sort(key=lambda i: str(i["at"] or "").replace("T", " "), reverse=True)
    return items[:25]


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


REPLY_MAX = 140
REPLIES_PER_HOUR = 30
_KEY_RE = re.compile(r"^(game|streak|wins|log):[A-Za-z0-9:_ .-]{1,120}$")


def _with_reactions(repo, guild_id: int, items: list[dict], me_id: str | None, show_replies: bool) -> list[dict]:
    """Add Props (count, who, mine) to every item, and replies for members and moderators."""
    keys = [i["key"] for i in items if i.get("key")]
    try:
        props = repo.props_for(guild_id, keys)
        replies = repo.replies_for(guild_id, keys) if show_replies else {}
    except Exception as e:
        logger.warning("Guild reactions unavailable: %s", e)
        props, replies = {}, {}
    for i in items:
        given = props.get(i.get("key"), [])
        i["props"] = len(given)
        i["props_names"] = [g["giver_name"] for g in given][-5:]
        i["props_mine"] = bool(me_id) and any(g["giver_id"] == me_id for g in given)
        i["replies"] = [{"id": r["id"], "user_id": r["author_id"], "name": r["author_name"], "body": r["body"],
                         "at": r["created_at"]} for r in replies.get(i.get("key"), [])] if show_replies else None
    return items


def _eastern_day() -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")


def _reaction_dm(repo, guild: dict, receiver_id: str, giver_name: str, what: str) -> None:
    """Tell a player about Props / replies, at most once a day (the first one each Eastern day)."""
    if not receiver_id:
        return
    try:
        if not repo.claim_daily_dm(receiver_id, _eastern_day()):
            return
    except Exception:
        return
    _dm(receiver_id, f"{guild['name']}: {giver_name} {what}",
        f"**{giver_name}** {what} in **{guild['name']}** [{guild['tag']}]. "
        f"You get one message like this a day; see everything on the group page.\n\n{_site('/groups/' + str(guild['id']))}")


def _reaction_target(repo, guild_id: int):
    """(repo, group, me, item key, receiver id) for a member reacting to an activity item, or an error."""
    me = _me()
    guild = repo.get(guild_id)
    if guild is None:
        return None, (jsonify({"error": "Group not found"}), 404)
    if not repo.member(guild_id, me[0]):
        return None, (jsonify({"error": "Only group members can do that"}), 403)
    data = request.get_json(silent=True) or {}
    key = str(data.get("key") or "").strip()
    if not _KEY_RE.match(key):
        return None, (jsonify({"error": "Unknown activity"}), 400)
    receiver = str(data.get("user_id") or "").strip()
    if receiver and not repo.member(guild_id, receiver):
        receiver = ""  # a guild-wide item, or someone who has since left: no one to notify
    return (guild, me, key, receiver, data), None


@guilds_bp.route("/community-groups/<int:guild_id>/activity/props", methods=["POST"])
@require_player
def give_props(guild_id: int):
    """Body {key, user_id}: give Props on an activity item, or take them back. Members only."""
    repo = _repo()
    ctx, err = _reaction_target(repo, guild_id)
    if err:
        return err
    guild, me, key, receiver, _ = ctx
    try:
        given = repo.toggle_props(guild_id, key, me[0], me[1], receiver)
    except GuildError as e:
        return _error(e)
    if given and receiver:
        _reaction_dm(repo, guild, receiver, me[1], "gave you Props")
    return jsonify({"success": True, "given": given,
                    "props": len(repo.props_for(guild_id, [key]).get(key, []))})


@guilds_bp.route("/community-groups/<int:guild_id>/activity/replies", methods=["POST"])
@require_player
def add_activity_reply(guild_id: int):
    """Body {key, user_id, body}: a short reply (up to 140 letters) on an activity item. Members only."""
    repo = _repo()
    ctx, err = _reaction_target(repo, guild_id)
    if err:
        return err
    guild, me, key, receiver, data = ctx
    body = " ".join(str(data.get("body") or "").split())
    if not body:
        return jsonify({"error": "Write something first"}), 400
    if len(body) > REPLY_MAX:
        return jsonify({"error": f"Keep it to {REPLY_MAX} letters"}), 400
    from datetime import datetime, timedelta, timezone
    hour_ago = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
    if repo.replies_since(me[0], hour_ago) >= REPLIES_PER_HOUR:
        return jsonify({"error": "That's a lot of replies. Try again in a bit."}), 429
    reply_id = repo.add_reply(guild_id, key, me[0], me[1], receiver, body)
    if receiver and receiver != me[0]:
        _reaction_dm(repo, guild, receiver, me[1], "replied to your activity")
    return jsonify({"success": True, "reply": {"id": reply_id, "user_id": me[0], "name": me[1], "body": body}})


@guilds_bp.route("/community-groups/<int:guild_id>/activity/replies/<int:reply_id>", methods=["DELETE"])
@require_player
def remove_activity_reply(guild_id: int, reply_id: int):
    """The reply's author, the guild's leader/officers, or a moderator can take a reply down."""
    repo = _repo()
    reply = repo.get_reply(reply_id)
    if not reply or reply["guild_id"] != guild_id or reply["removed_by"]:
        return jsonify({"error": "Reply not found"}), 404
    me = _me()
    role = _role_in(repo, guild_id, me[0])
    if reply["author_id"] != me[0] and role not in ("leader", "officer") and not _staff():
        return jsonify({"error": "You can't remove that reply"}), 403
    repo.remove_reply(reply_id, me[0])
    return jsonify({"success": True})


@guilds_bp.route("/community-groups/invite/<code>", methods=["GET"])
def invite_preview(code: str):
    repo = _repo()
    invite = repo.get_invite(code)
    problem = repo.invite_problem(invite)
    guild = repo.get(invite["guild_id"]) if invite else None
    if invite and guild is None:
        problem = "That group doesn't exist anymore."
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


@guilds_bp.route("/player/<player_id>/community-groups", methods=["GET"])
def player_guilds(player_id: str):
    repo = _repo()
    rows = repo.guilds_for(bot_player_id(player_id))
    media = repo.approved_media([g["id"] for g in rows])
    uid = bot_player_id(player_id)
    try:
        props = repo.props_received(uid)
    except Exception:
        props = 0
    try:
        show_banner = uid not in repo.banner_hidden()
    except Exception:
        show_banner = True
    return jsonify({"props_received": props, "show_banner": show_banner, "guilds": [{
        "id": g["id"], "name": g["name"], "tag": g["tag"], "role": g["role"], "is_main": i == 0,
        "emblem_url": guild_media.public_url(media.get(g["id"], {}).get("emblem")),
    } for i, g in enumerate(rows)]})


@guilds_bp.route("/community-groups/me/banner", methods=["POST"])
@require_player
def set_banner_shown():
    """Body {show}: show (or hide) your main guild's banner behind your profile and leaderboard row."""
    data = request.get_json(silent=True) or {}
    me = _me()
    _repo().set_show_banner(me[0], bool(data.get("show", True)))
    return jsonify({"success": True, "show_banner": bool(data.get("show", True))})


@guilds_bp.route("/community-groups/tags", methods=["GET"])
def guild_tags():
    """{"tags": {player id: {id, name, tag, banner_url, emblem_url}}}: the guild tag shown beside each
    player's name, and the banner shown behind their leaderboard row / profile (None when they turned it off)."""
    repo = _repo()
    tags = repo.main_guilds()
    media = repo.approved_media(list({t["id"] for t in tags.values()}))
    hidden = repo.banner_hidden()
    for uid, t in tags.items():
        m = media.get(t["id"], {})
        show = uid not in hidden
        t["banner_url"] = guild_media.public_url(m.get("banner")) if show else None
        t["emblem_url"] = guild_media.public_url(m.get("emblem")) if show else None
    resp = jsonify({"tags": tags})
    # Only cache it publicly once the pilot is open to everyone
    from services.pilots import is_pilot_active
    resp.headers["Cache-Control"] = "public, max-age=120" if is_pilot_active(PILOT) else "private, max-age=120"
    return resp


# ----------------------------------------------------------------------
# Players
# ----------------------------------------------------------------------

@guilds_bp.route("/community-groups", methods=["POST"])
@require_player
def create_guild():
    me = _me()
    if me is None:
        return jsonify({"error": "Log in to create a group"}), 401
    data = request.get_json(silent=True) or {}
    try:
        avatar = _clean_avatar(data.get("identity_avatar"))
        guild = _repo().create(me[0], me[1], data.get("name"), data.get("tag"), data.get("description", ""), avatar)
    except GuildError as e:
        return _error(e)
    guild_roles.ensure_role(_repo(), guild, [me[0]])
    return jsonify({"guild": {"id": guild["id"], "name": guild["name"], "tag": guild["tag"]}}), 201


@guilds_bp.route("/community-groups/join/<code>", methods=["POST"])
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
        f"**{me[1]}** joined your group **{guild['name']}** [{guild['tag']}].\n\n{_site('/groups/' + str(guild['id']))}")
    return jsonify({"guild": {"id": guild["id"], "name": guild["name"]}})


@guilds_bp.route("/community-groups/<int:guild_id>/leave", methods=["POST"])
@require_player
def leave_guild(guild_id: int):
    me = _me()
    repo = _repo()
    role = _role_in(repo, guild_id, me[0] if me else None)
    if role is None:
        return jsonify({"error": "You're not in this group"}), 400
    if role == "leader":
        return jsonify({"error": "Leaders can't leave. Hand the group to another member first, or disband it."}), 400
    repo.remove_member(guild_id, me[0], me[0], me[1], action="leave")
    guild = repo.get(guild_id)
    if guild and guild.get("discord_role_id"):
        guild_roles.take(me[0], guild["discord_role_id"], guild["name"])
    return jsonify({"success": True})


# ----------------------------------------------------------------------
# Leader and officers
# ----------------------------------------------------------------------

def _manager(guild_id: int, leader_only: bool = False):
    """(repo, group, me, role) for a leader/officer (or moderator), else an error response."""
    repo = _repo()
    guild = repo.get(guild_id)
    if guild is None:
        return None, (jsonify({"error": "Group not found"}), 404)
    me = _me()
    if me is None:
        return None, (jsonify({"error": "Log in first"}), 401)
    role = _role_in(repo, guild_id, me[0])
    allowed = ("leader",) if leader_only else ("leader", "officer")
    if role not in allowed and not _staff():
        who = "the group leader" if leader_only else "the group leader or an officer"
        return None, (jsonify({"error": f"Only {who} can do that"}), 403)
    return (repo, guild, me, role), None


@guilds_bp.route("/community-groups/<int:guild_id>", methods=["PATCH"])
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


@guilds_bp.route("/community-groups/<int:guild_id>", methods=["DELETE"])
@require_player
def disband_guild(guild_id: int):
    ctx, err = _manager(guild_id, leader_only=True)
    if err:
        return err
    repo, guild, me, role = ctx
    reason = str((request.get_json(silent=True) or {}).get("reason") or "").strip()[:500]
    members = repo.members(guild_id)
    if not repo.disband(guild_id, me[0], me[1], reason):
        return jsonify({"error": "Group not found"}), 404
    if guild.get("discord_role_id"):
        guild_roles.delete_role(guild["discord_role_id"], guild["name"])
    by_staff = role != "leader"
    for m in members:
        if m["user_id"] == me[0]:
            continue
        body = f"The group **{guild['name']}** [{guild['tag']}] was disbanded"
        body += " by a Summit moderator." if by_staff else " by its leader."
        if by_staff and reason:
            body += f"\n\n**Reason:** {reason}"
        _dm(m["user_id"], f"{guild['name']} was disbanded", body)
    if by_staff:
        _log_staff(me, "guild_disband", f"guild={guild_id} {guild['name']}", reason)
    return jsonify({"success": True})


@guilds_bp.route("/community-groups/<int:guild_id>/members/<user_id>/role", methods=["POST"])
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


@guilds_bp.route("/community-groups/<int:guild_id>/members/<user_id>/kick", methods=["POST"])
@require_player
def kick_member(guild_id: int, user_id: str):
    ctx, err = _manager(guild_id)
    if err:
        return err
    repo, guild, me, role = ctx
    target = repo.member(guild_id, user_id)
    if target is None:
        return jsonify({"error": "That player isn't in the group"}), 404
    if target["role"] == "leader":
        return jsonify({"error": "The leader can't be removed"}), 400
    if role == "officer" and target["role"] == "officer":
        return jsonify({"error": "Officers can't remove other officers. Ask the leader."}), 403
    if target["user_id"] == me[0]:
        return jsonify({"error": "Use Leave group to leave"}), 400
    repo.remove_member(guild_id, user_id, me[0], me[1])
    if guild.get("discord_role_id"):
        guild_roles.take(user_id, guild["discord_role_id"], guild["name"])
    _dm(user_id, f"You were removed from {guild['name']}",
        f"You're no longer a member of the group **{guild['name']}** [{guild['tag']}].")
    return jsonify({"success": True})


@guilds_bp.route("/community-groups/<int:guild_id>/transfer", methods=["POST"])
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


@guilds_bp.route("/community-groups/<int:guild_id>/invites", methods=["POST"])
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
                               "url": _site(f"/groups/join/{invite['code']}")}}), 201


@guilds_bp.route("/community-groups/<int:guild_id>/invites/<code>", methods=["DELETE"])
@require_player
def revoke_invite(guild_id: int, code: str):
    ctx, err = _manager(guild_id)
    if err:
        return err
    repo, guild, me, _ = ctx
    if not repo.revoke_invite(guild_id, code, me[0], me[1]):
        return jsonify({"error": "Invite not found"}), 404
    return jsonify({"success": True})


@guilds_bp.route("/community-groups/<int:guild_id>/media/<kind>", methods=["POST"])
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
    _notify("discord_mod", "guild-review", f"Group {KIND_LABELS[kind]} to review",
            f"**{guild['name']}** [{guild['tag']}] sent a new {KIND_LABELS[kind]} for review "
            f"(by {me[1]}).\n\nReview it in Mod Tools > Groups: {_site(REVIEW_PATH)}")
    return jsonify({"success": True, "status": "pending"}), 201


@guilds_bp.route("/community-groups/<int:guild_id>/media/<kind>", methods=["DELETE"])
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
        body = f"A Summit moderator took down the {kind} of your group **{guild['name']}**."
        if reason:
            body += f"\n\n**Reason:** {reason}"
        _dm(guild["leader_id"], f"Your group {kind} was taken down", body)
    return jsonify({"success": True})


@guilds_bp.route("/community-groups/<int:guild_id>/media/<int:media_id>/preview", methods=["GET"])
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
# Identity Avatar, rivals
# ----------------------------------------------------------------------

@guilds_bp.route("/community-groups/<int:guild_id>/me/avatar", methods=["POST"])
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


@guilds_bp.route("/community-groups/<int:guild_id>/me/main", methods=["POST"])
@require_player
def set_main_guild(guild_id: int):
    """Show this guild's tag beside my name (I can be in up to 3)."""
    me = _me()
    try:
        _repo().set_main_guild(me[0], guild_id)
    except GuildError as e:
        return _error(e)
    return jsonify({"success": True})


@guilds_bp.route("/community-groups/<int:guild_id>/rivals", methods=["POST"])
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
        return jsonify({"error": "Pick a group"}), 400
    try:
        repo.add_rival(guild_id, rival_id, me[0], me[1])
    except GuildError as e:
        return _error(e)
    rival = repo.get(rival_id)
    if rival:
        _dm(rival["leader_id"], f"{guild['name']} named you a rival",
            f"**{guild['name']}** [{guild['tag']}] named your group **{rival['name']}** as a rival.\n\n"
            f"{_site('/groups/' + str(guild_id))}")
    return jsonify({"success": True})


@guilds_bp.route("/community-groups/<int:guild_id>/rivals/<int:rival_id>", methods=["DELETE"])
@require_player
def remove_rival(guild_id: int, rival_id: int):
    ctx, err = _manager(guild_id)
    if err:
        return err
    repo, _, me, _ = ctx
    if not repo.remove_rival(guild_id, rival_id, me[0], me[1]):
        return jsonify({"error": "They're not a rival"}), 404
    return jsonify({"success": True})


# ----------------------------------------------------------------------
# Partner sync (PSO, Four Cores)
# ----------------------------------------------------------------------

SYNC_ACTIONS = {"create", "join", "leave", "kick", "promote", "demote", "transfer_leader", "edit", "disband",
                "avatar", "rival_add", "rival_remove", "achievement", "emblem_approve", "banner_approve", "video_approve",
                "emblem_remove", "banner_remove", "video_remove"}
STAFF_ACTIONS = ("_approve", "_remove")


@guilds_bp.route("/partner/community-groups/changes", methods=["GET"])
@require_partner
def partner_guild_changes():
    """GET /api/partner/community-groups/changes?after=<last id>&limit=200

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
            # target is the player it happened to; for rival_*, the other guild's id
            "user_id": None if staff or r["actor_id"] == "system" else r["actor_id"],
            "target": None if action in ("disband", "edit") or action.endswith(STAFF_ACTIONS)
            else (r["details"] or None),
        })
    last = rows[-1]["id"] if rows else after
    return jsonify({"changes": changes, "last_id": last, "more": len(rows) == limit})


@guilds_bp.route("/partner/community-groups/export", methods=["GET"])
@require_partner
def partner_guild_export():
    """Every active group with its members, roles and identity Avatars: a full copy to start a sync from."""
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
            "page_url": _site("/groups/" + str(g["id"])),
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
        "preview": (f"/api/mod/community-groups/media/{m['id']}/file" if m["kind"] != "video" else None),
        "video_id": m["value"] if m["kind"] == "video" else None,
    }


@guilds_bp.route("/mod/community-groups", methods=["GET"])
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


@guilds_bp.route("/mod/community-groups/pending-count", methods=["GET"])
@require_moderator
def mod_pending_count():
    return jsonify({"pending": _repo().pending_count()})


@guilds_bp.route("/mod/community-groups/media/<int:media_id>/file", methods=["GET"])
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


@guilds_bp.route("/mod/community-groups/media/<int:media_id>/<action>", methods=["POST"])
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
        return jsonify({"error": "That group was disbanded"}), 400
    approve = action == "approve"
    if approve and item["kind"] != "video" and not guild_media.publish(item["value"]):
        return jsonify({"error": "The picture file is missing. Ask the group to upload it again."}), 400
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
        body = f"Your new {label} for **{guild['name']}** was approved and is live.\n\n{_site('/groups/' + str(guild['id']))}"
        subject = f"Group {label} approved"
    else:
        body = f"Your new {label} for **{guild['name']}** wasn't approved."
        if reason:
            body += f"\n\n**Reason:** {reason}"
        body += f"\n\nYou can send a different one from the group page: {_site('/groups/' + str(guild['id']))}"
        subject = f"Group {label} not approved"
    _dm(item["submitted_by"], subject, body)
    return jsonify({"success": True, "status": item["status"]})
