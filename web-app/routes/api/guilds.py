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

from flask import Blueprint, jsonify, request, send_file, session

from repositories.guilds import (DESCRIPTION_MAX, INVITE_DAYS, MAX_GUILDS_PER_PLAYER, MAX_MEMBERS,
                                 MEDIA_KINDS, NAME_MAX, TAG_MAX, TAG_MIN, GuildError, GuildRepository)
from services import guild_achievements, guild_roles, guild_stats
from services.summit_player_numbers import bot_player_id
from utils import guild_media
from utils.auth import is_moderator, require_auth, require_moderator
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


def _me() -> tuple[str, str] | None:
    """(player id, display name) of the signed-in player, or None."""
    raw = session.get("user_id")
    if not raw:
        return None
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


def _achievements(repo, guild: dict, member_ids, records: dict, media: dict, season: dict) -> list[dict]:
    """Every achievement with progress; saves (and tells the leader about) newly earned ones."""
    try:
        rows, new = guild_achievements.check(repo, guild, member_ids, records, media, season)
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
            "invite_days": list(INVITE_DAYS), "upload_max_mb": MAX_UPLOAD_BYTES // (1024 * 1024)}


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
    })


@guilds_bp.route("/guilds/<int:guild_id>", methods=["GET"])
def guild_detail(guild_id: int):
    repo = _repo()
    guild = repo.get(guild_id)
    if guild is None:
        return jsonify({"error": "Guild not found"}), 404
    me = _me()
    my_role = _role_in(repo, guild_id, me[0] if me else None)
    moderator = is_moderator()
    members = repo.members(guild_id)
    ids = [m["user_id"] for m in members]
    records = guild_stats.season_records(ids)
    pictures = _pictures(ids)
    names = _names(ids)
    state = repo.media_state(guild_id)
    approved = {k: (v["approved"] or {}).get("value") for k, v in state.items()}
    season = guild_stats.totals(records, ids)
    achievements = _achievements(repo, guild, ids, records, approved, season)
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
        } for m in members],
        "my_role": my_role,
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
        "id": g["id"], "name": g["name"], "tag": g["tag"], "role": g["role"],
        "emblem_url": guild_media.public_url(media.get(g["id"], {}).get("emblem")),
    } for g in rows]})


# ----------------------------------------------------------------------
# Players
# ----------------------------------------------------------------------

@guilds_bp.route("/guilds", methods=["POST"])
@require_auth
def create_guild():
    me = _me()
    if me is None:
        return jsonify({"error": "Log in to create a guild"}), 401
    data = request.get_json(silent=True) or {}
    try:
        guild = _repo().create(me[0], me[1], data.get("name"), data.get("tag"), data.get("description", ""))
    except GuildError as e:
        return _error(e)
    guild_roles.ensure_role(_repo(), guild, [me[0]])
    return jsonify({"guild": {"id": guild["id"], "name": guild["name"], "tag": guild["tag"]}}), 201


@guilds_bp.route("/guilds/join/<code>", methods=["POST"])
@require_auth
def join_guild(code: str):
    me = _me()
    if me is None:
        return jsonify({"error": "Log in to join"}), 401
    repo = _repo()
    try:
        guild = repo.join(code, me[0], me[1])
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
@require_auth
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
    if role not in allowed and not is_moderator():
        who = "the guild leader" if leader_only else "the guild leader or an officer"
        return None, (jsonify({"error": f"Only {who} can do that"}), 403)
    return (repo, guild, me, role), None


@guilds_bp.route("/guilds/<int:guild_id>", methods=["PATCH"])
@require_auth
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
@require_auth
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
@require_auth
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
@require_auth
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
@require_auth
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
@require_auth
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
@require_auth
def revoke_invite(guild_id: int, code: str):
    ctx, err = _manager(guild_id)
    if err:
        return err
    repo, guild, me, _ = ctx
    if not repo.revoke_invite(guild_id, code, me[0], me[1]):
        return jsonify({"error": "Invite not found"}), 404
    return jsonify({"success": True})


@guilds_bp.route("/guilds/<int:guild_id>/media/<kind>", methods=["POST"])
@require_auth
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
@require_auth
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
@require_auth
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
