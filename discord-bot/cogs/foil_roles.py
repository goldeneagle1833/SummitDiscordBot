"""Rainbow foil Discord roles, one per avatar, kept in step with the website.

The website's rainbow foil badges ("Top Druid · Avatar of the Realm 2026") are
the rows an admin awards from an event's Top 8 page (table
event_avatar_badges in match_records.db, written by the web app). This cog
reads that same table, so Discord never disagrees with the site:

- every avatar gets a role "🌈 Rainbow Foil <avatar>", made even before
  anyone holds its foil
- every holder who is in the server gets that avatar's role
- anyone who has the role but no longer holds a foil for it (the award was
  undone or replaced) loses it

    !foil_roles            preview only: what the server supports, the roles
                           that would be made, who gains and who loses
    !foil_roles go         make the missing roles, sync everyone, and keep
                           syncing every 15 minutes and when someone joins
    !foil_roles restyle    re-apply colour and icon to the foil roles (after
                           the server gains boosts, or to swap the icon)
    !foil_roles off        stop the automatic sync (roles and members stay)

    Options for go / restyle:
      art      avatar portrait as the role icon (default when the server allows icons)
      rainbow  the 🌈 emoji as the role icon instead
      noicon   no role icon
      top      place new roles just below the bot's own role, so the foil
               colour and icon show on names (default: bottom of the list)

How it looks depends on what the server has (the preview reads it live):
- ENHANCED_ROLE_COLORS: Discord's holographic role style, the closest thing
  to rainbow foil (shimmering name).
- otherwise: one solid foil purple.
- ROLE_ICONS: a small icon beside the name (avatar art or 🌈).

Only roles this cog made are ever touched (tracked in table foil_roles), and
it only ever adds or removes those roles. Players who signed up on the site
with Google only have no Discord id, so they are listed and skipped.

    !avatar_emojis         preview: which avatar pictures would be uploaded as
                           server emojis (:Sparkmage:, :Avatar_of_Air:...)
    !avatar_emojis go      upload them (skips any name already taken)

    !create_role <name> [#hex | holo] [emoji]
                           make any new role (no permissions), e.g.
                           !create_role "Judge in training" #3498db
"""

import asyncio
import datetime
import io
import logging
import os
import re
import sqlite3
from dataclasses import dataclass, field

import discord
from discord.ext import commands, tasks

import config
from utils.checks import is_bot_admin

logger = logging.getLogger("discord_bot")

DB_PATH = "match_records.db"
AVATAR_IMAGES_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "web-app", "templates", "avatar_imgs",
)
ROLE_PREFIX = "🌈 Rainbow Foil "  # the emoji shows on servers without role icons
HOLOGRAPHIC = (11127295, 16759788, 16761760)  # Discord's holographic preset
FOIL_PURPLE = 0xA77BFF  # fallback solid colour (the site's foil purple)
RAINBOW_EMOJI = "🌈"
ICON_SIZE = 128
SYNC_MINUTES = 15
EDIT_PAUSE_SECONDS = 0.4  # between member role edits, to stay under rate limits

ICON_ART = "art"
ICON_RAINBOW = "rainbow"
ICON_NONE = "noicon"


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _conn(db_path: str | None = None):
    conn = sqlite3.connect(db_path or DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """CREATE TABLE IF NOT EXISTS foil_roles (
               avatar TEXT PRIMARY KEY,
               role_id TEXT NOT NULL,
               created_at TEXT NOT NULL
           )"""
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS foil_role_settings (key TEXT PRIMARY KEY, value TEXT)"
    )
    return conn


# ---------------------------------------------------------------- data

def load_holders(db_path: str | None = None) -> tuple[dict[str, set[int]], dict[str, set[str]]]:
    """Foil holders per avatar, read from the website's badge table.

    Returns ({avatar: {discord ids}}, {avatar: {site-only ids}}). Site-only
    ids are Google accounts with no Discord id; they can't hold a role.
    """
    conn = _conn(db_path)
    try:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='event_avatar_badges'"
        ).fetchone()
        rows = conn.execute(
            "SELECT avatar, user_id FROM event_avatar_badges"
        ).fetchall() if exists else []
    finally:
        conn.close()
    discord_ids: dict[str, set[int]] = {}
    site_only: dict[str, set[str]] = {}
    for row in rows:
        avatar = (row["avatar"] or "").strip()
        uid = str(row["user_id"] or "").strip()
        if not avatar or not uid:
            continue
        if uid.isdigit():
            discord_ids.setdefault(avatar, set()).add(int(uid))
        else:
            site_only.setdefault(avatar, set()).add(uid)
    return discord_ids, site_only


def tracked_roles(db_path: str | None = None) -> dict[str, int]:
    conn = _conn(db_path)
    try:
        return {r["avatar"]: int(r["role_id"]) for r in conn.execute("SELECT avatar, role_id FROM foil_roles")}
    finally:
        conn.close()


def track_role(avatar: str, role_id: int, db_path: str | None = None) -> None:
    conn = _conn(db_path)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO foil_roles (avatar, role_id, created_at) VALUES (?, ?, ?)",
            (avatar, str(role_id), _now()),
        )
        conn.commit()
    finally:
        conn.close()


def untrack_role(avatar: str, db_path: str | None = None) -> None:
    conn = _conn(db_path)
    try:
        conn.execute("DELETE FROM foil_roles WHERE avatar = ?", (avatar,))
        conn.commit()
    finally:
        conn.close()


def auto_sync_on(db_path: str | None = None) -> bool:
    conn = _conn(db_path)
    try:
        row = conn.execute("SELECT value FROM foil_role_settings WHERE key = 'auto_sync'").fetchone()
        return bool(row and row["value"] == "1")
    finally:
        conn.close()


def set_auto_sync(on: bool, db_path: str | None = None) -> None:
    conn = _conn(db_path)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO foil_role_settings (key, value) VALUES ('auto_sync', ?)",
            ("1" if on else "0",),
        )
        conn.commit()
    finally:
        conn.close()


def role_name(avatar: str) -> str:
    return f"{ROLE_PREFIX}{avatar}"[:100]


def avatar_image_file(avatar: str, folder: str | None = None) -> str | None:
    """The avatar's portrait on the site, matched the same way the site does
    (utils/avatarBadges.js getAvatarImagePath): exact, then contains, then contained."""
    folder = folder or AVATAR_IMAGES_DIR
    try:
        files = sorted(f for f in os.listdir(folder) if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp")))
    except OSError:
        return None
    norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())  # noqa: E731
    n = norm(avatar)
    if not n:
        return None
    stems = [(f, norm(os.path.splitext(f)[0])) for f in files]
    for test in (lambda s: s == n, lambda s: n in s, lambda s: s and s in n):
        for f, s in stems:
            if test(s):
                return os.path.join(folder, f)
    return None


def icon_bytes(path: str) -> bytes | None:
    """Square crop of the portrait's art (below the card's name bar), 128px PNG."""
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        with Image.open(path) as im:
            im = im.convert("RGBA")
            # the portraits are whole cards: skip the name bar and the frame
            side = int(min(im.width, im.height) * 0.78)
            left = (im.width - side) // 2
            top = min(int(im.height * 0.11), im.height - side)
            im = im.crop((left, top, left + side, top + side)).resize((ICON_SIZE, ICON_SIZE), Image.LANCZOS)
            out = io.BytesIO()
            im.save(out, format="PNG", optimize=True)
            data = out.getvalue()
            return data if len(data) < 256 * 1024 else None
    except Exception:
        logger.warning("FoilRoles: could not make icon from %s", path, exc_info=True)
        return None


# ---------------------------------------------------------------- planning

@dataclass
class Plan:
    create: list[str] = field(default_factory=list)          # avatars needing a new role
    add: dict[str, list[int]] = field(default_factory=dict)  # avatar -> member ids gaining
    remove: dict[str, list[int]] = field(default_factory=dict)  # avatar -> member ids losing
    not_in_server: dict[str, list[int]] = field(default_factory=dict)
    site_only: dict[str, int] = field(default_factory=dict)  # avatar -> Google-only holder count
    stale_roles: list[str] = field(default_factory=list)     # tracked avatars with no holders left
    empty: list[str] = field(default_factory=list)           # avatars whose role nobody holds yet


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").casefold())


def merge_spellings(holders: dict[str, set[int]], all_avatars) -> dict[str, set[int]]:
    """Use the official avatar spelling ('Frost Mage' -> 'Frostmage') so one
    avatar never gets two roles."""
    official = {_key(a): a for a in all_avatars}
    out: dict[str, set[int]] = {}
    for avatar, ids in holders.items():
        out.setdefault(official.get(_key(avatar), avatar), set()).update(ids)
    return out


def plan_sync(holders: dict[str, set[int]], site_only: dict[str, set[str]],
              roles: dict[str, int], role_members: dict[int, set[int]],
              server_members: set[int], all_avatars=()) -> Plan:
    """What a sync would do.

    roles: tracked avatar -> role id that still exists in the server.
    role_members: role id -> member ids who have it now.
    all_avatars: every avatar gets a role, even before anyone holds its foil.
    """
    plan = Plan()
    holders = merge_spellings(holders, all_avatars)
    every = set(all_avatars)
    for avatar in sorted(set(holders) | set(roles) | every):
        want = holders.get(avatar, set())
        role_id = roles.get(avatar)
        if role_id is None:
            plan.create.append(avatar)
            have = set()
        else:
            have = role_members.get(role_id, set())
        gaining = sorted(m for m in want if m in server_members and m not in have)
        losing = sorted(m for m in have if m not in want)
        missing = sorted(m for m in want if m not in server_members)
        if gaining:
            plan.add[avatar] = gaining
        if losing:
            plan.remove[avatar] = losing
        if missing:
            plan.not_in_server[avatar] = missing
        if role_id is not None and not want and avatar not in every:
            plan.stale_roles.append(avatar)
        if not want:
            plan.empty.append(avatar)
    for avatar, ids in site_only.items():
        if ids:
            plan.site_only[avatar] = len(ids)
    return plan


@dataclass
class ServerStyle:
    holographic: bool
    icons: bool
    boost_tier: int
    boosts: int


def server_style(guild) -> ServerStyle:
    features = set(getattr(guild, "features", []) or [])
    return ServerStyle(
        holographic="ENHANCED_ROLE_COLORS" in features,
        icons="ROLE_ICONS" in features,
        boost_tier=int(getattr(guild, "premium_tier", 0) or 0),
        boosts=int(getattr(guild, "premium_subscription_count", 0) or 0),
    )


def style_kwargs(avatar: str, style: ServerStyle, icon_mode: str) -> tuple[dict, str]:
    """Role edit/create arguments for this server, plus a short description."""
    kw: dict = {}
    if style.holographic:
        kw["colour"] = HOLOGRAPHIC[0]
        kw["secondary_colour"] = HOLOGRAPHIC[1]
        kw["tertiary_colour"] = HOLOGRAPHIC[2]
        look = "holographic"
    else:
        kw["colour"] = FOIL_PURPLE
        look = "foil purple"
    if style.icons and icon_mode != ICON_NONE:
        data = None
        if icon_mode == ICON_ART:
            path = avatar_image_file(avatar)
            data = icon_bytes(path) if path else None
        if data:
            kw["display_icon"] = data
            look += " + avatar icon"
        else:
            kw["display_icon"] = RAINBOW_EMOJI
            look += f" + {RAINBOW_EMOJI} icon"
    return kw, look


def describe(plan: Plan, style: ServerStyle, icon_mode: str, names: dict[int, str]) -> str:
    who = lambda ids: ", ".join(names.get(i, f"<{i}>") for i in ids)  # noqa: E731
    look = "holographic (rainbow shimmer)" if style.holographic else "solid foil purple (server has no holographic role style)"
    if style.icons and icon_mode != ICON_NONE:
        look += ", avatar art icon" if icon_mode == ICON_ART else f", {RAINBOW_EMOJI} icon"
    elif not style.icons:
        look += ", no icon (role icons need Boost Level 2)"
    lines = [
        f"**Server:** Boost Level {style.boost_tier} ({style.boosts} boosts) · "
        f"role icons {'✅' if style.icons else '❌'} · holographic style {'✅' if style.holographic else '❌'}",
        f"**Look:** {look}",
    ]
    if plan.create:
        lines.append(f"\n**New roles ({len(plan.create)}):** " + ", ".join(role_name(a) for a in plan.create))
    if plan.add:
        lines.append("\n**Gaining a role:**")
        lines += [f"• {role_name(a)}: {who(ids)}" for a, ids in plan.add.items()]
    if plan.remove:
        lines.append("\n**Losing a role (no longer holds that foil on the site):**")
        lines += [f"• {role_name(a)}: {who(ids)}" for a, ids in plan.remove.items()]
    if plan.not_in_server:
        n = sum(len(v) for v in plan.not_in_server.values())
        lines.append(f"\n**Not in the server ({n}):** they get the role automatically if they join.")
    if plan.site_only:
        n = sum(plan.site_only.values())
        lines.append(f"**Site-only accounts ({n}):** signed up with Google, no Discord link, skipped.")
    waiting = [a for a in plan.empty if a in plan.create]
    if waiting:
        lines.append(f"({len(waiting)} of the new roles have no holder yet; they're made now and handed out "
                     "as soon as someone earns that foil.)")
    if plan.stale_roles:
        lines.append("\n**Roles with no holders left (kept, now empty):** "
                     + ", ".join(role_name(a) for a in plan.stale_roles))
    if not (plan.create or plan.add or plan.remove):
        lines.append("\nEverything already matches the website.")
    return "\n".join(lines)


def _chunks(text: str, limit: int = 1900):
    buf = ""
    for line in text.split("\n"):
        while len(line) > limit:
            if buf:
                yield buf
                buf = ""
            yield line[:limit]
            line = line[limit:]
        if len(buf) + len(line) + 1 > limit:
            yield buf
            buf = ""
        buf = f"{buf}\n{line}" if buf else line
    if buf:
        yield buf


def emoji_name(avatar: str) -> str:
    """Discord emoji name: letters, digits and _ only, 2-32 long. 'Realm-Eater' -> 'Realm_Eater'."""
    name = re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9_]", "_", avatar or "")).strip("_")[:32]
    return name if len(name) >= 2 else ""


@dataclass
class EmojiPlan:
    upload: list[tuple[str, str, str]] = field(default_factory=list)  # (avatar, emoji name, image path)
    existing: list[str] = field(default_factory=list)                 # emoji names already in the server
    no_picture: list[str] = field(default_factory=list)
    over_limit: list[str] = field(default_factory=list)               # avatars past the free slots


def plan_emojis(avatars: list[str], taken: set[str], free_slots: int, folder: str | None = None) -> EmojiPlan:
    plan = EmojiPlan()
    taken_keys = {t.lower() for t in taken}
    for avatar in avatars:
        name = emoji_name(avatar)
        if not name:
            continue
        if name.lower() in taken_keys:
            plan.existing.append(name)
            continue
        path = avatar_image_file(avatar, folder)
        if not path:
            plan.no_picture.append(avatar)
            continue
        if len(plan.upload) >= free_slots:
            plan.over_limit.append(avatar)
            continue
        plan.upload.append((avatar, name, path))
        taken_keys.add(name.lower())
    return plan


def parse_colour(text: str):
    """'#a77bff' / 'a77bff' -> int; 'holo' -> HOLOGRAPHIC; else None."""
    t = (text or "").strip().lower()
    if t in ("holo", "holographic", "foil"):
        return HOLOGRAPHIC
    m = re.fullmatch(r"#?([0-9a-f]{6})", t)
    return int(m.group(1), 16) if m else None


# ---------------------------------------------------------------- cog

class FoilRolesCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._lock = asyncio.Lock()
        self.auto_sync.start()

    def cog_unload(self):
        self.auto_sync.cancel()

    def _guild(self, ctx=None):
        return (ctx.guild if ctx else None) or self.bot.get_guild(config.GUILD_ID)

    def _scan(self, guild):
        holders, site_only = load_holders()
        tracked = tracked_roles()
        roles = {}
        for avatar, rid in tracked.items():
            if guild.get_role(rid) is not None:
                roles[avatar] = rid
            else:
                untrack_role(avatar)  # deleted by hand: make it again
        role_members = {rid: {m.id for m in guild.get_role(rid).members} for rid in roles.values()}
        server_members = {m.id for m in guild.members}
        from utils.avatars import get_avatar_names
        plan = plan_sync(holders, site_only, roles, role_members, server_members, get_avatar_names())
        return plan, roles

    def _problems(self, guild, roles: dict[str, int]) -> list[str]:
        me = guild.me
        out = []
        if not me.guild_permissions.manage_roles:
            out.append("The bot needs the **Manage Roles** permission.")
        for avatar, rid in roles.items():
            role = guild.get_role(rid)
            if role and role >= me.top_role:
                out.append(f"{role.name} is above the bot's own role; drag the bot's role above it.")
        return out

    async def _apply(self, guild, plan: Plan, roles: dict[str, int], icon_mode: str, top: bool) -> tuple[int, int, int]:
        style = server_style(guild)
        made = added = removed = 0
        for avatar in plan.create:
            kw, _ = style_kwargs(avatar, style, icon_mode)
            try:
                role = await guild.create_role(
                    name=role_name(avatar), permissions=discord.Permissions.none(),
                    hoist=False, mentionable=False, reason="Rainbow foil role (website badge)", **kw,
                )
            except discord.HTTPException:
                # icon or style refused: make it plain rather than not at all
                logger.warning("FoilRoles: styled create failed for %s, retrying plain", avatar, exc_info=True)
                role = await guild.create_role(
                    name=role_name(avatar), permissions=discord.Permissions.none(),
                    colour=FOIL_PURPLE, reason="Rainbow foil role (website badge)",
                )
            if top:
                try:
                    await role.edit(position=max(1, guild.me.top_role.position - 1))
                except discord.HTTPException:
                    logger.warning("FoilRoles: could not move %s up", role.name, exc_info=True)
            track_role(avatar, role.id)
            roles[avatar] = role.id
            made += 1
            await asyncio.sleep(EDIT_PAUSE_SECONDS)
        # members gaining a role that was just made were planned under create
        for avatar, ids in plan.add.items():
            role = guild.get_role(roles.get(avatar, 0))
            for mid in ids:
                member = guild.get_member(mid)
                if role and member and role not in member.roles:
                    await member.add_roles(role, reason="Holds this rainbow foil on the website")
                    added += 1
                    await asyncio.sleep(EDIT_PAUSE_SECONDS)
        for avatar, ids in plan.remove.items():
            role = guild.get_role(roles.get(avatar, 0))
            for mid in ids:
                member = guild.get_member(mid)
                if role and member and role in member.roles:
                    await member.remove_roles(role, reason="No longer holds this rainbow foil on the website")
                    removed += 1
                    await asyncio.sleep(EDIT_PAUSE_SECONDS)
        return made, added, removed

    async def sync(self, guild, icon_mode: str = ICON_ART, top: bool = False):
        """Make missing roles and match members to the website. Returns (plan, counts)."""
        async with self._lock:
            plan, roles = self._scan(guild)
            if plan.create:
                # second pass so holders of brand-new roles are planned as adds
                counts = await self._apply(guild, Plan(create=plan.create), roles, icon_mode, top)
                plan, roles = self._scan(guild)
                rest = await self._apply(guild, plan, roles, icon_mode, top)
                return plan, (counts[0], rest[1], rest[2])
            return plan, await self._apply(guild, plan, roles, icon_mode, top)

    @tasks.loop(minutes=SYNC_MINUTES)
    async def auto_sync(self):
        if not auto_sync_on():
            return
        guild = self._guild()
        if guild is None or not guild.me.guild_permissions.manage_roles:
            return
        try:
            _, (made, added, removed) = await self.sync(guild)
            if made or added or removed:
                logger.info("FoilRoles: auto sync made %d, added %d, removed %d", made, added, removed)
        except Exception:
            logger.exception("FoilRoles: auto sync failed")

    @auto_sync.before_loop
    async def before_auto_sync(self):
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot or not auto_sync_on():
            return
        from utils.avatars import get_avatar_names
        holders, _ = load_holders()
        holders = merge_spellings(holders, get_avatar_names())
        roles = tracked_roles()
        give = [member.guild.get_role(roles[a]) for a, ids in holders.items() if member.id in ids and a in roles]
        give = [r for r in give if r is not None]
        if give:
            try:
                await member.add_roles(*give, reason="Holds these rainbow foils on the website")
            except discord.HTTPException:
                logger.warning("FoilRoles: could not give %s their foil roles", member, exc_info=True)

    @commands.command(name="foil_roles")
    @is_bot_admin()
    async def foil_roles(self, ctx, *args: str):
        """Rainbow foil roles from the website badges. Add 'go' to apply."""
        words = {a.lower() for a in args}
        guild = self._guild(ctx)
        if guild is None:
            await ctx.send("Run this in the server.")
            return
        icon_mode = ICON_NONE if ICON_NONE in words else ICON_RAINBOW if ICON_RAINBOW in words else ICON_ART
        top = "top" in words
        style = server_style(guild)

        if "off" in words:
            set_auto_sync(False)
            await ctx.send("Automatic foil role sync is off. The roles and who has them stay as they are.")
            return

        if "restyle" in words:
            roles = tracked_roles()
            problems = self._problems(guild, roles)
            if problems:
                await ctx.send("\n".join(problems))
                return
            done = []
            for avatar, rid in roles.items():
                role = guild.get_role(rid)
                if role is None:
                    continue
                kw, look = style_kwargs(avatar, style, icon_mode)
                if not style.icons:
                    kw.pop("display_icon", None)
                elif icon_mode == ICON_NONE:
                    kw["display_icon"] = None
                await role.edit(reason="Rainbow foil restyle", **kw)
                done.append(f"{role.name}: {look}")
                await asyncio.sleep(EDIT_PAUSE_SECONDS)
            for part in _chunks("Restyled:\n" + ("\n".join(done) or "no foil roles yet")):
                await ctx.send(part)
            return

        plan, roles = self._scan(guild)
        names = {m.id: m.display_name for m in guild.members}
        apply = "go" in words
        text = ("Applying" if apply else "Preview (nothing changed yet)") + "\n" + describe(plan, style, icon_mode, names)
        problems = self._problems(guild, roles)
        if problems:
            text += "\n\n⛔ " + "\n⛔ ".join(problems)
        if not apply:
            opts = " ".join(o for o in (ICON_RAINBOW if icon_mode == ICON_RAINBOW else "",
                                         ICON_NONE if icon_mode == ICON_NONE else "", "top" if top else "") if o)
            text += (f"\n\nRun `!foil_roles go{(' ' + opts) if opts else ''}` to apply. After that the bot keeps "
                     f"the roles matched to the website every {SYNC_MINUTES} minutes and when someone joins.")
        for part in _chunks(text):
            await ctx.send(part)
        if not apply:
            return
        if problems:
            await ctx.send("Nothing changed. Fix the above and run it again.")
            return
        try:
            _, (made, added, removed) = await self.sync(guild, icon_mode, top)
        except discord.Forbidden:
            await ctx.send("Discord refused a role change (missing permission or role order). Run the preview again to see where it stopped.")
            return
        set_auto_sync(True)
        await ctx.send(f"Done. Made {made} roles, gave {added}, took away {removed}. "
                       f"Automatic sync is on (`!foil_roles off` stops it).")

    @commands.command(name="avatar_emojis")
    @is_bot_admin()
    async def avatar_emojis(self, ctx, *args: str):
        """Upload each avatar's picture as a server emoji. Add 'go' to apply."""
        from utils.avatars import get_avatar_names

        guild = self._guild(ctx)
        if guild is None:
            await ctx.send("Run this in the server.")
            return
        static_used = sum(1 for e in guild.emojis if not e.animated)
        free = max(0, guild.emoji_limit - static_used)
        plan = plan_emojis(get_avatar_names(), {e.name for e in guild.emojis}, free)
        apply = "go" in {a.lower() for a in args}
        lines = [("Uploading" if apply else "Preview (nothing changed yet)")
                 + f": {static_used}/{guild.emoji_limit} emoji slots used, {free} free."]
        if plan.upload:
            lines.append(f"**New emojis ({len(plan.upload)}):** " + ", ".join(f":{n}:" for _, n, _ in plan.upload))
        if plan.existing:
            lines.append(f"**Already in the server (skipped):** " + ", ".join(f":{n}:" for n in plan.existing))
        if plan.no_picture:
            lines.append("**No picture on the site yet:** " + ", ".join(plan.no_picture))
        if plan.over_limit:
            lines.append("**Not enough emoji slots for:** " + ", ".join(plan.over_limit))
        perms = guild.me.guild_permissions
        can = getattr(perms, "create_expressions", False) or perms.manage_emojis
        if not can:
            lines.append("⛔ The bot needs the **Create Expressions** (or Manage Expressions) permission.")
        if not plan.upload:
            lines.append("Nothing to upload.")
        elif not apply:
            lines.append("Run `!avatar_emojis go` to upload them.")
        for part in _chunks("\n".join(lines)):
            await ctx.send(part)
        if not apply or not plan.upload or not can:
            return
        made, failed = [], []
        for avatar, name, path in plan.upload:
            data = icon_bytes(path)
            if not data:
                failed.append(avatar)
                continue
            try:
                emoji = await guild.create_custom_emoji(name=name, image=data, reason="Avatar emoji (!avatar_emojis)")
                made.append(str(emoji))
            except discord.HTTPException as e:
                logger.warning("FoilRoles: emoji upload failed for %s: %s", avatar, e)
                failed.append(avatar)
                if isinstance(e, discord.Forbidden):
                    break
            await asyncio.sleep(EDIT_PAUSE_SECONDS)
        text = f"Done. Uploaded {len(made)}: " + " ".join(made) if made else "Uploaded none."
        if failed:
            text += "\nCouldn't upload: " + ", ".join(failed)
        for part in _chunks(text):
            await ctx.send(part)

    @commands.command(name="create_role")
    @is_bot_admin()
    async def create_role(self, ctx, name: str, colour: str = "", icon: str = ""):
        """Make a new role with no permissions: !create_role "Name" [#hex|holo] [emoji]"""
        guild = self._guild(ctx)
        if guild is None:
            await ctx.send("Run this in the server.")
            return
        if not guild.me.guild_permissions.manage_roles:
            await ctx.send("The bot needs the **Manage Roles** permission.")
            return
        if discord.utils.get(guild.roles, name=name):
            await ctx.send(f"A role called **{name}** already exists.")
            return
        style = server_style(guild)
        kw: dict = {}
        notes = []
        picked = parse_colour(colour) if colour else None
        if colour and picked is None:
            icon, colour = colour, ""  # second word was the emoji
        if picked == HOLOGRAPHIC:
            if style.holographic:
                kw.update(colour=HOLOGRAPHIC[0], secondary_colour=HOLOGRAPHIC[1], tertiary_colour=HOLOGRAPHIC[2])
            else:
                kw["colour"] = FOIL_PURPLE
                notes.append("this server has no holographic role style, so it's solid foil purple")
        elif picked is not None:
            kw["colour"] = picked
        if icon:
            if style.icons:
                kw["display_icon"] = icon
            else:
                notes.append("role icons need Boost Level 2, so no icon")
        role = await guild.create_role(name=name[:100], permissions=discord.Permissions.none(),
                                       reason=f"!create_role by {ctx.author}", **kw)
        await ctx.send(f"Made {role.mention} (no permissions)." + (f" Note: {'; '.join(notes)}." if notes else ""),
                       allowed_mentions=discord.AllowedMentions.none())

    @foil_roles.error
    @avatar_emojis.error
    @create_role.error
    async def foil_roles_error(self, ctx, error):
        """Always answer: other cogs' error listeners swallow errors silently."""
        if isinstance(error, (commands.MissingPermissions, commands.CheckFailure)):
            await ctx.send("You need administrator, Bot Admin or Judge to use this command.")
            return
        if isinstance(error, commands.MissingRequiredArgument):
            await ctx.send('Usage: `!create_role "Role name" [#hex|holo] [emoji]`')
            return
        original = getattr(error, "original", error)
        logger.error("FoilRoles: command failed", exc_info=original)
        await ctx.send(f"Couldn't do that: {type(original).__name__}: {original}"[:1900])


async def setup(bot: commands.Bot):
    await bot.add_cog(FoilRolesCog(bot))
