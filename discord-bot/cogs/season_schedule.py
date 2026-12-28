"""Start the next season by itself.

Admins queue the next constructed season with its start and end time:

    !schedule_season avatar glicko2 Season 10 <t:START:F> <t:END:F>

and the next Limited season with its start time:

    !schedule_limited_season Limited Season 10 <t:START:F>

Once the start time passes, this job starts the season exactly as
!start_event / !start_limited_season would: ratings reset to 1500, the
ticket role on sale becomes this season's, the end time is set so the season
ends (and drafts its brackets) by itself, and the leaderboard channel hears
about it. A season that is still running is never ended to make room: the
queued one waits until it is over. Elo mode and rating system default to the
running season's when left out.
"""

import datetime
import logging

import discord
from discord.ext import commands, tasks

import config
from repositories import season_schedule_repo
from repositories.audit_repo import log_admin_action
from services.postseason import extract_end_time
from utils.checks import is_bot_admin

logger = logging.getLogger("discord_bot")

SEASON_USAGE = (
    "Usage: `!schedule_season [player|avatar] [elo|glicko2] Season Name <t:START:F> <t:END:F>` "
    "(mode and rating system copy the running season's when left out). "
    "`!schedule_season` alone shows what's queued; `!schedule_season clear` drops it."
)
LIMITED_USAGE = (
    "Usage: `!schedule_limited_season Season Name <t:START:F>`. "
    "`!schedule_limited_season clear` drops it."
)


def parse_season_args(text: str, default_mode: str = "player", default_system: str = "elo"):
    """'avatar glicko2 Season 10 <t:A> <t:B>' -> (mode, system, name, start, end).

    The first timestamp is the start, the second the end.
    """
    start_at, rest = extract_end_time(text or "")
    end_at, rest = extract_end_time(rest)
    elo_mode, rating_system = default_mode, default_system
    for _ in range(2):
        if not rest:
            break
        first, _, remainder = rest.partition(" ")
        word = first.lower()
        if word in ("player", "avatar"):
            elo_mode = word
        elif word in ("elo", "glicko2", "glicko-2", "glicko"):
            rating_system = "elo" if word == "elo" else "glicko2"
        else:
            break
        rest = remainder.strip()
    return elo_mode, rating_system, rest.strip(), start_at, end_at


def _system_label(rating_system) -> str:
    return "Glicko-2" if rating_system == "glicko2" else "Elo"


def describe(row: dict) -> str:
    """One line for a queued season."""
    if row["kind"] == "limited":
        text = f"**{row['event_name']}** (Limited) starts <t:{row['start_at']}:F> (<t:{row['start_at']}:R>)"
    else:
        text = (
            f"**{row['event_name']}** ({row['elo_mode']} mode, {_system_label(row['rating_system'])}) "
            f"starts <t:{row['start_at']}:F> (<t:{row['start_at']}:R>)"
            + (f", ends <t:{row['end_at']}:F>" if row.get("end_at") else ", no end time")
        )
    if row.get("note"):
        text += f"\n  ⚠️ {row['note']}"
    return text


class SeasonScheduleCog(commands.Cog):
    """Queues the next seasons and starts them on time."""

    def __init__(self, bot):
        self.bot = bot
        self.start_due_seasons.start()

    def cog_unload(self):
        self.start_due_seasons.cancel()

    # ── Commands ──

    @commands.command()
    @is_bot_admin()
    async def schedule_season(self, ctx, *, text: str = None):
        """Queue the next constructed season to start (and end) by itself."""
        from utils.database import get_active_event

        if not text:
            rows = season_schedule_repo.pending()
            await ctx.send(
                "\n".join(describe(r) for r in rows) if rows else f"No season is queued.\n{SEASON_USAGE}"
            )
            return
        if text.strip().lower() == "clear":
            dropped = season_schedule_repo.cancel("constructed")
            await ctx.send("Queued season dropped." if dropped else "No season was queued.")
            return

        active = get_active_event() or {}
        elo_mode, rating_system, name, start_at, end_at = parse_season_args(
            text, active.get("elo_mode") or "player", active.get("rating_system") or "elo"
        )
        now = datetime.datetime.now().timestamp()
        problem = None
        if not name:
            problem = "Give the season a name."
        elif not start_at or not end_at:
            problem = "Give two Discord timestamps: the start, then the end."
        elif start_at <= now:
            problem = f"The start time <t:{start_at}:F> is in the past."
        elif end_at <= start_at:
            problem = "The end time has to be after the start time."
        if problem:
            await ctx.send(f"{problem} Nothing was queued. {SEASON_USAGE}")
            return

        row = season_schedule_repo.schedule(
            "constructed", name, start_at, end_at, elo_mode=elo_mode,
            rating_system=rating_system, created_by=ctx.author.id,
        )
        log_admin_action(
            ctx.author.id, ctx.author.display_name, "schedule_season",
            new_state={k: row[k] for k in ("event_name", "elo_mode", "rating_system", "start_at", "end_at")},
            details=f"Queued '{name}' to start <t:{start_at}>",
        )
        await ctx.send(
            f"✅ Queued: {describe(row)}.\n"
            "It starts by itself if no season is running then (a running season is never cut short). "
            "Put the ticket role on sale beforehand with `!ticket_role`."
        )

    @commands.command()
    @is_bot_admin()
    async def schedule_limited_season(self, ctx, *, text: str = None):
        """Queue the next Limited season to start by itself."""
        if not text:
            rows = season_schedule_repo.pending("limited")
            await ctx.send(
                "\n".join(describe(r) for r in rows) if rows else f"No Limited season is queued.\n{LIMITED_USAGE}"
            )
            return
        if text.strip().lower() == "clear":
            dropped = season_schedule_repo.cancel("limited")
            await ctx.send("Queued Limited season dropped." if dropped else "No Limited season was queued.")
            return

        start_at, name = extract_end_time(text)
        if not name or not start_at:
            await ctx.send(f"Give a name and a start timestamp. Nothing was queued. {LIMITED_USAGE}")
            return
        if start_at <= datetime.datetime.now().timestamp():
            await ctx.send(f"The start time <t:{start_at}:F> is in the past. Nothing was queued.")
            return
        row = season_schedule_repo.schedule("limited", name, start_at, created_by=ctx.author.id)
        log_admin_action(
            ctx.author.id, ctx.author.display_name, "schedule_limited_season",
            new_state={"event_name": name, "start_at": start_at},
            details=f"Queued Limited '{name}' to start <t:{start_at}>",
        )
        await ctx.send(f"✅ Queued: {describe(row)}.")

    # ── The job ──

    @tasks.loop(minutes=1)
    async def start_due_seasons(self):
        for row in season_schedule_repo.due():
            try:
                if row["kind"] == "limited":
                    await self._start_limited(row)
                else:
                    await self._start_constructed(row)
            except Exception as e:
                logger.error(f"Scheduled season {row['schedule_id']} failed to start: {e}", exc_info=True)
                season_schedule_repo.set_note(row["schedule_id"], f"Start failed, retrying: {e}"[:300])

    @start_due_seasons.before_loop
    async def before_start_due_seasons(self):
        await self.bot.wait_until_ready()

    async def _start_constructed(self, row) -> dict | None:
        """Start a queued constructed season, unless one is still running."""
        from repositories.ticket_roles_repo import activate_on_sale_role
        from utils.database import get_active_event, start_new_event

        active = get_active_event()
        if active:
            ends = active.get("scheduled_end_at")
            note = (
                f"Waiting for {active['event_name']} to finish ending."
                if ends and ends <= datetime.datetime.now().timestamp()
                else f"Waiting: {active['event_name']} is still running (end it or set its end time)."
            )
            if row.get("note") != note:
                season_schedule_repo.set_note(row["schedule_id"], note)
                logger.warning("Scheduled season '%s' not started: %s", row["event_name"], note)
            return None

        end_at = row.get("end_at")
        if end_at and end_at <= datetime.datetime.now().timestamp():
            end_at = None  # far too late; an admin sets a new end with !set_event_end
        result = start_new_event(
            row["event_name"], elo_mode=row["elo_mode"] or "player",
            scheduled_end_at=end_at, rating_system=row["rating_system"] or "elo",
        )
        season_schedule_repo.mark_started(row["schedule_id"], result["event_id"])
        try:
            ticket_role = activate_on_sale_role(result["event_id"])
        except Exception as e:
            logger.error(f"Could not switch the season ticket role: {e}")
            ticket_role = None

        await self._announce(self._constructed_embed(row, end_at, ticket_role))
        lfg = self.bot.get_cog("LFGCog")
        if lfg:
            try:
                await lfg.update_leaderboard()
            except Exception as e:
                logger.error(f"Leaderboard refresh after season start failed: {e}")
        log_admin_action(
            self.bot.user.id, "Scheduled season start", "start_event",
            new_state={
                "event_name": row["event_name"], "event_id": result["event_id"],
                "elo_mode": row["elo_mode"], "rating_system": row["rating_system"],
                "scheduled_end_at": end_at,
                "ticket_role": ticket_role["role_id"] if ticket_role else None,
            },
            details=f"Season '{row['event_name']}' started on schedule",
        )
        logger.info("Scheduled season '%s' started (event %s)", row["event_name"], result["event_id"])
        return result

    async def _start_limited(self, row) -> dict | None:
        """Start a queued Limited season, unless one is still running."""
        from repositories.limited_repo import get_active_limited_event
        from services.limited_service import reset_limited_for_new_event

        active = get_active_limited_event()
        if active:
            note = f"Waiting: Limited season {active['event_name']} is still running (!end_limited_season)."
            if row.get("note") != note:
                season_schedule_repo.set_note(row["schedule_id"], note)
                logger.warning("Scheduled Limited season '%s' not started: %s", row["event_name"], note)
            return None

        reset_limited_for_new_event(row["event_name"])
        info = get_active_limited_event()
        event_id = (info or {}).get("event_id")
        season_schedule_repo.mark_started(row["schedule_id"], event_id)
        await self._announce(discord.Embed(
            title=f"🃏 {row['event_name']} has started",
            description="A new Limited season is live. Every Limited rating starts again at 1500.",
            color=discord.Color.green(),
        ))
        log_admin_action(
            self.bot.user.id, "Scheduled season start", "start_limited_season",
            new_state={"event_name": row["event_name"], "event_id": event_id},
            details=f"Limited season '{row['event_name']}' started on schedule",
        )
        return info

    @staticmethod
    def _constructed_embed(row, end_at, ticket_role) -> discord.Embed:
        lines = [
            f"**{row['event_name']}** is live. Every season rating starts at 1500.",
            f"**Rating:** {_system_label(row['rating_system'])}"
            + (" · one rating per player and Avatar" if row["elo_mode"] == "avatar" else ""),
        ]
        if end_at:
            lines.append(f"**Ends:** <t:{end_at}:F> (<t:{end_at}:R>)")
        if ticket_role:
            lines.append(f"<@&{ticket_role['role_id']}> holders are this season's ticket holders.")
        return discord.Embed(
            title=f"🏔️ {row['event_name']} has started",
            description="\n".join(lines),
            color=discord.Color.green(),
        )

    async def _announce(self, embed) -> None:
        channel = self.bot.get_channel(config.LEADERBOARD_CHANNEL_ID)
        if not channel:
            logger.warning("Leaderboard channel not found; season start not posted")
            return
        try:
            await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
        except Exception as e:
            logger.error(f"Could not post the season start: {e}", exc_info=True)
