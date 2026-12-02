"""Caps a player's season ratings at 1500 when they get a ticket after the grace week.

Watches for a ticket holder role being added: this season's ticket role (set
with !ticket_role) plus the always-counted Patreon roles, falling back to
config.TICKET_HOLDER_ROLE_IDS for a season without its own role (the same set
the leaderboard uses). The rules live in services/ticket_reset.py.
"""

import logging

import discord
from discord.ext import commands

import config
from repositories.elo_repo import get_active_event
from repositories.audit_repo import log_admin_action
from repositories.ticket_roles_repo import get_role, ticket_holder_role_ids
from services.ticket_reset import (
    KEPT_PREFIX, RESET_CAP, apply_ticket_reset, mark_ticket_keeps_stats, plan_ticket_reset,
    ticket_reset_details,
)
from utils.checks import is_bot_admin

logger = logging.getLogger("discord_bot")


def _ticket_roles() -> set[int]:
    return ticket_holder_role_ids(getattr(config, "TICKET_HOLDER_ROLE_IDS", ()) or ())


def _has_ticket(member, ticket_roles=None) -> bool:
    if ticket_roles is None:
        ticket_roles = _ticket_roles()
    return any(role.id in ticket_roles for role in member.roles)


def _dm_text(event_name: str, entries) -> str:
    lines = "\n".join(
        f"- {avatar}: {old} → {RESET_CAP}" if avatar else f"- {old} → {RESET_CAP}"
        for avatar, old in entries
    )
    return (
        f"Thanks for picking up a ticket for **{event_name}**! "
        f"Because it came after the first week of the season, your season ratings above {RESET_CAP} "
        f"were set to {RESET_CAP}:\n{lines}\n"
        f"Anything at or below {RESET_CAP} stays where it was. Good luck on the climb!"
    )


class TicketResetCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        guild_id = getattr(config, "GUILD_ID", None)
        if guild_id and getattr(after.guild, "id", None) != guild_id:
            return
        ticket_roles = _ticket_roles()
        if _has_ticket(before, ticket_roles) or not _has_ticket(after, ticket_roles):
            return
        await self.handle_new_ticket(after)

    @commands.command(aliases=["add_ticket"])
    @is_bot_admin()
    async def give_ticket(self, ctx, member: discord.Member = None):
        """Give someone this season's ticket role without touching their ratings.

        Usage: !give_ticket @player

        Marks them as exempt from the late-ticket 1500 cap first, then adds
        the role, so their rating, RD and record stay exactly as they are
        (also after a Recalculate Season).
        """
        if member is None:
            await ctx.send("Usage: `!give_ticket @player`: gives this season's ticket role and keeps their stats.")
            return
        active = get_role("active")
        guild = ctx.guild or self.bot.get_guild(getattr(config, "GUILD_ID", 0))
        role = guild.get_role(int(active["role_id"])) if (active and guild) else None
        if role is None:
            await ctx.send(
                "There's no ticket role set for this season, so there's nothing to give. "
                "Set one with `!ticket_role now @Role` first."
            )
            return
        name = getattr(member, "global_name", None) or member.display_name
        if role in member.roles:
            await ctx.send(f"{member.mention} already has {role.mention}. Nothing changed.",
                           allowed_mentions=discord.AllowedMentions.none())
            return

        event = get_active_event()
        note = ""
        if event:
            if not mark_ticket_keeps_stats(event["event_id"], member.id, str(ctx.author.display_name)):
                earlier = ticket_reset_details(event["event_id"], member.id) or ""
                if not earlier.startswith(KEPT_PREFIX):
                    note = (f"\nHeads up: they were already capped earlier this season ({earlier}). "
                            "That earlier change stays; this command only stops a new one.")
        try:
            await member.add_roles(role, reason=f"Ticket given by {ctx.author} (stats kept)")
        except discord.Forbidden:
            await ctx.send(f"The bot can't give {role.mention}. It needs Manage Roles and its own role "
                           "above the ticket role in Server Settings > Roles.",
                           allowed_mentions=discord.AllowedMentions.none())
            return

        log_admin_action(
            ctx.author.id, ctx.author.display_name, "ticket_given_kept_stats",
            target_id=member.id, target_name=name,
            new_state={"role_id": str(role.id), "role": role.name},
            details=f"Gave {role.name} by hand; late-ticket reset skipped",
        )
        await ctx.send(
            f"Gave {member.mention} {role.mention}. Their ratings, RD and record weren't touched.{note}",
            allowed_mentions=discord.AllowedMentions.none(),
        )
        lfg = self.bot.get_cog("LFGCog")
        if lfg is not None:
            try:
                await lfg.update_leaderboard()
            except Exception:
                logger.exception("Leaderboard refresh after !give_ticket failed")

    async def handle_new_ticket(self, member) -> None:
        event = get_active_event()
        try:
            plan = plan_ticket_reset(event, member.id)
        except Exception:
            logger.exception("Could not check the late-ticket reset for %s", member.id)
            return
        if not plan.will_reset:
            logger.info("New ticket for %s: no reset (%s, %s games)", member.id, plan.reason, plan.games)
            return

        name = getattr(member, "global_name", None) or member.display_name
        try:
            apply_ticket_reset(event, member.id, name, plan)
        except Exception:
            logger.exception("Late-ticket reset failed for %s", member.id)
            return

        lfg = self.bot.get_cog("LFGCog")
        if lfg is not None:
            try:
                await lfg.update_leaderboard()
            except Exception:
                logger.exception("Leaderboard refresh after late-ticket reset failed")

        try:
            await member.send(_dm_text(event["event_name"], plan.entries))
        except (discord.Forbidden, discord.HTTPException):
            logger.info("Could not DM %s about their late-ticket reset", member.id)


async def setup(bot):
    await bot.add_cog(TicketResetCog(bot))
