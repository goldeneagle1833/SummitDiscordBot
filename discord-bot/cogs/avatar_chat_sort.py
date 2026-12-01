"""Sort the private avatar chats into the same sets as the avatar role messages.

The groups come straight from the reaction-role messages (Alpha/Beta,
Arthurian Legends, Gothic, Baldassare Travels...), in the order they were
posted, and each chat is matched to its avatar by the role its own permissions
let in. So adding an avatar to a role message is all it takes; there is no
second list to keep.

    !sort_avatar_chats          preview only, nothing changes
    !sort_avatar_chats go       apply it

Two layouts:
    sets  (default)  one category per set, named like "-----Gothic-----"
    one              keep every chat in the current category, sorted by set

Moving a chat never touches its permission overwrites (lock_permissions is
always False), so private chats stay exactly as private as they were.
"""

import asyncio
import logging
import re
import sqlite3
from dataclasses import dataclass, field

import discord
from discord.ext import commands

import config
from cogs import reaction_roles as rr
from utils.checks import is_bot_admin

logger = logging.getLogger("discord_bot")

MODE_SETS = "sets"
MODE_ONE = "one"
DEFAULT_MODE = getattr(config, "AVATAR_CHAT_SORT_MODE", MODE_SETS)
MOVE_PAUSE_SECONDS = 0.5  # between category moves, to stay under Discord rate limits

_TITLE_SUFFIX = re.compile(r"\s*avatar\s+roles?\s*$", re.IGNORECASE)


def group_name(title: str) -> str:
    """'Gothic Avatar Roles' -> 'Gothic'."""
    name = _TITLE_SUFFIX.sub("", title or "").strip()
    return name or (title or "").strip() or "Avatars"


def category_name(group: str) -> str:
    """Set category name, styled like the existing '-----Avatar-Chats-----'."""
    return f"-----{group}-----"


@dataclass
class Group:
    name: str
    role_ids: list[int]  # in the order the role message lists them


@dataclass
class ChatInfo:
    id: int
    name: str
    role_ids: set[int]  # roles this chat's own overwrites let in


@dataclass
class Plan:
    groups: list[tuple[Group, list[ChatInfo]]] = field(default_factory=list)
    unmatched: list[ChatInfo] = field(default_factory=list)  # stay put, at the top
    clashes: list[tuple[ChatInfo, list[str]]] = field(default_factory=list)


def load_groups(db_path: str | None = None) -> tuple[int | None, list[Group]]:
    """Read the avatar role messages as set groups.

    Returns (role-message channel id, groups in posting order). The channel is
    AVATAR_ROLES_CHANNEL_ID if set, else the channel holding the most
    bot-posted role messages. Only the bot's own posts count when it has any,
    so old hand-made role messages don't add stray groups.
    """
    conn = sqlite3.connect(db_path or rr.DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        messages = [dict(r) for r in conn.execute(
            "SELECT channel_id, message_id, label, title, managed FROM reaction_role_messages"
        ).fetchall()]
        mappings = [dict(r) for r in conn.execute(
            "SELECT message_id, role_id FROM reaction_role_mappings ORDER BY id"
        ).fetchall()]
    finally:
        conn.close()
    if not messages:
        return None, []

    channel_id = getattr(config, "AVATAR_ROLES_CHANNEL_ID", None)
    if not channel_id:
        pool = [m for m in messages if m["managed"]] or messages
        counts: dict[str, int] = {}
        for m in pool:
            counts[m["channel_id"]] = counts.get(m["channel_id"], 0) + 1
        channel_id = max(counts, key=counts.get)
    channel_id = str(channel_id)

    in_channel = [m for m in messages if m["channel_id"] == channel_id]
    managed = [m for m in in_channel if m["managed"]]
    chosen = sorted(managed or in_channel, key=lambda m: int(m["message_id"]))

    groups = []
    for m in chosen:
        roles = []
        for row in mappings:
            if row["message_id"] == m["message_id"]:
                rid = int(row["role_id"])
                if rid not in roles:
                    roles.append(rid)
        groups.append(Group(group_name(m["title"] or m["label"]), roles))
    return int(channel_id), groups


def plan_layout(groups: list[Group], chats: list[ChatInfo]) -> Plan:
    """Put each chat in the set whose role lets it in, in role-message order.

    chats is the current order. A chat whose roles match no group stays
    unmatched; one matching several groups goes to the first and is reported.
    """
    plan = Plan()
    first_group: dict[int, int] = {}
    rank: dict[int, int] = {}
    for gi, g in enumerate(groups):
        for ri, rid in enumerate(g.role_ids):
            first_group.setdefault(rid, gi)
            rank.setdefault(rid, ri)

    buckets: list[list[tuple[int, int, ChatInfo]]] = [[] for _ in groups]
    for ci, chat in enumerate(chats):
        hits = sorted({first_group[r] for r in chat.role_ids if r in first_group})
        if not hits:
            plan.unmatched.append(chat)
            continue
        gi = hits[0]
        if len(hits) > 1:
            plan.clashes.append((chat, [groups[i].name for i in hits]))
        order = min(rank[r] for r in chat.role_ids if r in first_group and first_group[r] == gi)
        buckets[gi].append((order, ci, chat))

    for g, bucket in zip(groups, buckets):
        plan.groups.append((g, [c for _, _, c in sorted(bucket, key=lambda t: (t[0], t[1]))]))
    return plan


def chat_roles(channel: discord.abc.GuildChannel) -> set[int]:
    """Roles (not @everyone) the channel's own overwrites allow to view it."""
    out = set()
    for target, ow in channel.overwrites.items():
        if isinstance(target, discord.Role) and not target.is_default() and ow.view_channel is True:
            out.add(target.id)
    return out


def describe(plan: Plan, mode: str, home: str) -> str:
    lines = []
    if mode == MODE_SETS:
        lines.append(f"**{home}**")
        lines += [f"  #{c.name}" for c in plan.unmatched] or ["  (empty)"]
        for g, chats in plan.groups:
            if not chats:
                continue
            lines.append(f"**{category_name(g.name)}**")
            lines += [f"  #{c.name}" for c in chats]
    else:
        lines.append(f"**{home}**")
        lines += [f"  #{c.name}" for c in plan.unmatched]
        for g, chats in plan.groups:
            if chats:
                lines.append(f"  — {g.name} —")
                lines += [f"  #{c.name}" for c in chats]
    for chat, names in plan.clashes:
        lines.append(f"⚠️ #{chat.name} matches {', '.join(names)}; put in {names[0]}.")
    return "\n".join(lines)


def _chunks(text: str, size: int = 1900):
    buf = ""
    for line in text.split("\n"):
        if len(buf) + len(line) + 1 > size:
            yield buf
            buf = ""
        buf += line + "\n"
    if buf.strip():
        yield buf


class AvatarChatSortCog(commands.Cog):
    """Admin command that groups the avatar chats by set."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    def _scan(self, guild: discord.Guild):
        """Find the home category and every avatar chat (home + existing set categories)."""
        roles_channel_id, groups = load_groups()
        if roles_channel_id is None or not groups:
            return None, None, groups, "No avatar role messages found."
        roles_channel = guild.get_channel(roles_channel_id)
        if roles_channel is None or roles_channel.category is None:
            return None, None, groups, "The avatar role messages' channel isn't in a category."
        home = roles_channel.category
        set_cat_names = {category_name(g.name) for g in groups}
        cats = [home] + [c for c in guild.categories if c.name in set_cat_names and c.id != home.id]
        chats = []
        for cat in cats:
            for ch in sorted(cat.text_channels, key=lambda c: (c.position, c.id)):
                chats.append(ch)
        return home, chats, groups, None

    @commands.command(name="sort_avatar_chats")
    @is_bot_admin()
    async def sort_avatar_chats(self, ctx, *args: str):
        """Group the avatar chats by set. Add 'go' to apply; 'one' keeps one category."""
        words = {a.lower() for a in args}
        apply = "go" in words
        mode = MODE_ONE if MODE_ONE in words else MODE_SETS if MODE_SETS in words else DEFAULT_MODE

        guild = ctx.guild or self.bot.get_guild(config.GUILD_ID)
        if guild is None:
            await ctx.send("Run this in the server.")
            return
        home, channels, groups, error = self._scan(guild)
        if error:
            await ctx.send(error)
            return

        by_id = {c.id: c for c in channels}
        infos = [ChatInfo(c.id, c.name, chat_roles(c)) for c in channels]
        plan = plan_layout(groups, infos)

        me = guild.me
        blocked = [
            c.name for c in channels
            if not (c.permissions_for(me).view_channel and c.permissions_for(me).manage_channels)
        ]
        if not guild.me.guild_permissions.manage_channels and mode == MODE_SETS:
            blocked.insert(0, "(server-wide Manage Channels, needed to make the set categories)")

        header = ("Applying" if apply else "Preview (nothing changed yet)") + f", layout: {mode}\n"
        text = header + describe(plan, mode, home.name)
        if blocked:
            text += "\n\n⛔ The bot needs View Channel + Manage Channels on: " + ", ".join(blocked)
        if not apply:
            text += f"\n\nRun `!sort_avatar_chats go{' one' if mode == MODE_ONE else ''}` to apply."
        for part in _chunks(text):
            await ctx.send(part)
        if not apply:
            return
        if blocked:
            await ctx.send("Nothing moved. Fix the permissions above and run it again.")
            return

        try:
            moved = await self._apply(guild, home, plan, mode, by_id)
        except discord.Forbidden:
            await ctx.send("Discord refused the move (missing permission). Nothing else was changed.")
            return
        except discord.HTTPException as e:
            logger.exception("AvatarChatSort: apply failed")
            await ctx.send(f"Discord error: {e}")
            return
        await ctx.send(f"Done. Sorted {moved} avatar chats.")

    @sort_avatar_chats.error
    async def sort_avatar_chats_error(self, ctx, error):
        """Always answer: other cogs' error listeners swallow errors silently."""
        if isinstance(error, (commands.MissingPermissions, commands.CheckFailure)):
            await ctx.send("You need administrator, Bot Admin or Judge to use this command.")
            return
        original = getattr(error, "original", error)
        logger.error("AvatarChatSort: command failed", exc_info=original)
        await ctx.send(f"Couldn't sort the avatar chats: {type(original).__name__}: {original}"[:1900])

    async def _apply(self, guild, home, plan: Plan, mode: str, by_id: dict) -> int:
        reason = "Group avatar chats by set (!sort_avatar_chats)"
        payload = []
        moved = 0

        if mode == MODE_SETS:
            # Find or create each set category, then order categories right after home.
            set_cats = []
            for g, chats in plan.groups:
                if not chats:
                    continue
                name = category_name(g.name)
                cat = discord.utils.get(guild.categories, name=name)
                if cat is None:
                    cat = await guild.create_category(
                        name, overwrites=home.overwrites, reason=reason
                    )
                set_cats.append((cat, chats))
            new_ids = {c.id for c, _ in set_cats}
            others = [c for c in sorted(guild.categories, key=lambda c: (c.position, c.id))
                      if c.id not in new_ids]
            idx = next(i for i, c in enumerate(others) if c.id == home.id)
            ordered = others[: idx + 1] + [c for c, _ in set_cats] + others[idx + 1:]
            await guild._state.http.bulk_channel_update(
                guild.id, [{"id": c.id, "position": i} for i, c in enumerate(ordered)], reason=reason
            )
            # Home keeps whatever didn't match (e.g. #avatar-roles), in its current order.
            for pos, chat in enumerate(plan.unmatched):
                payload.append({"id": chat.id, "position": pos, "parent_id": home.id,
                                "lock_permissions": False})
            for cat, chats in set_cats:
                for pos, chat in enumerate(chats):
                    payload.append({"id": chat.id, "position": pos, "parent_id": cat.id,
                                    "lock_permissions": False})
                    moved += 1
        else:
            order = list(plan.unmatched) + [c for _, chats in plan.groups for c in chats]
            for pos, chat in enumerate(order):
                payload.append({"id": chat.id, "position": pos, "parent_id": home.id,
                                "lock_permissions": False})
            moved = sum(len(chats) for _, chats in plan.groups)

        # Discord allows only one parent (category) change per request, so chats
        # that change category move one at a time; then one request sets every
        # position. Chats already in the right category are skipped, so a re-run
        # after a partial run just finishes the job.
        for item in payload:
            current = getattr(by_id.get(item["id"]), "category_id", None)
            if current == item["parent_id"]:
                continue
            await guild._state.http.bulk_channel_update(
                guild.id,
                [{"id": item["id"], "parent_id": item["parent_id"], "lock_permissions": False}],
                reason=reason,
            )
            await asyncio.sleep(MOVE_PAUSE_SECONDS)
        if payload:
            await guild._state.http.bulk_channel_update(
                guild.id, [{"id": i["id"], "position": i["position"]} for i in payload], reason=reason
            )
        logger.info("AvatarChatSort: sorted %d chats (%s)", moved, mode)
        return moved


async def setup(bot: commands.Bot):
    await bot.add_cog(AvatarChatSortCog(bot))
