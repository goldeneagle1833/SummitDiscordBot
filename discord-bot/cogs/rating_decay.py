"""Inactivity decay for Glicko-2 Avatar-mode seasons.

An avatar entry nobody has played for 10 days loses 10 points for each further
day until it plays again (rules in services/glicko2_season.py, DECAY_*). This
job takes what is owed off the live standings every few minutes, so the
leaderboard, !rank and the site always show the decayed number. Recording a
match and rebuilding a season apply the same rule, so nothing drifts if the
job is late.

A day before an avatar starts decaying, the player gets one DM about it
(once per idle stretch; playing that avatar resets it).

Admins can stop a player's decay clock (for example while they're at a paper
event) with !pause_decay, until a date, until !resume_decay or their next ranked game. Idle time inside
a pause doesn't count and no warning goes out while paused.
"""

import datetime
import logging
import sqlite3

import discord

from discord.ext import commands, tasks

from repositories.audit_repo import log_admin_action
from services import glicko2_season
from utils.checks import is_bot_admin

logger = logging.getLogger(__name__)


def run_decay(db_path: str = "elo.db", now: str | None = None) -> list[dict]:
    """Apply decay owed for the active season. Returns the entries that moved."""
    conn = sqlite3.connect(db_path)
    try:
        event = glicko2_season.get_event(conn)
        moved = glicko2_season.apply_decay(conn, event, now)
        if moved:
            conn.commit()
        return moved
    finally:
        conn.close()


def take_warnings(db_path: str = "elo.db", now: str | None = None) -> tuple[dict | None, list[dict]]:
    """Entries due a 24-hour warning, marked as sent (so each goes out once)."""
    conn = sqlite3.connect(db_path)
    try:
        event = glicko2_season.get_event(conn)
        warnings = glicko2_season.decay_warnings(conn, event, now)
        if warnings:
            glicko2_season.mark_decay_warned(conn, event, warnings)
            conn.commit()
        return event, warnings
    finally:
        conn.close()


def warning_text(event: dict, warnings: list[dict]) -> str:
    """One DM for all of a player's avatars that start decaying in the next day."""
    per_day = int(glicko2_season.DECAY_PER_DAY)
    lines = []
    for w in sorted(warnings, key=lambda w: w["starts_at"]):
        unix = int(datetime.datetime.fromisoformat(w["starts_at"]).timestamp())
        lines.append(f"- **{w['avatar']}** ({w['rating']}): starts <t:{unix}:R>")
    many = len(warnings) > 1
    return (
        f"⏳ **Rating decay heads-up ({event['event_name']})**\n"
        f"You haven't played {'these avatars' if many else 'this avatar'} in a ranked game for "
        f"{glicko2_season.DECAY_GRACE_DAYS} days. Starting tomorrow, "
        f"{'each one' if many else 'it'} loses {per_day} points a day until you play "
        f"{'it' if not many else 'that avatar'} again "
        f"(never below {int(glicko2_season.DECAY_FLOOR)}):\n" + "\n".join(lines)
    )


def parse_pause_end(text: str | None, now: datetime.datetime | None = None) -> str | None:
    """'5' / '5d' -> five days from now, '2026-12-10' -> end of that day; None/'' -> until lifted.

    Raises ValueError for anything else.
    """
    if not text:
        return None
    now = now or datetime.datetime.now()
    t = text.strip().lower()
    if t.endswith("d"):
        t = t[:-1]
    if t.isdigit():
        days = int(t)
        if not 1 <= days <= 365:
            raise ValueError("Days has to be between 1 and 365.")
        return (now + datetime.timedelta(days=days)).isoformat()
    try:
        day = datetime.date.fromisoformat(text.strip())
    except ValueError:
        raise ValueError("Give a number of days (like `5`) or a date (like `2026-12-10`).")
    end = datetime.datetime.combine(day, datetime.time(23, 59, 59))
    if end <= now:
        raise ValueError("That date has already passed.")
    return end.isoformat()


def pause_line(pause: dict, name: str | None = None) -> str:
    """One line describing a pause, for replies and the list."""
    who = name or f"<@{pause['user_id']}>"
    if pause.get("ends_at"):
        unix = int(datetime.datetime.fromisoformat(pause["ends_at"]).timestamp())
        until = f"until <t:{unix}:f> (<t:{unix}:R>)"
    else:
        until = "until lifted"
    reason = f" — {pause['reason']}" if pause.get("reason") else ""
    by = f" (by {pause['created_by']})" if pause.get("created_by") else ""
    return f"{who}: paused {until}{reason}{by}"


def do_pause(user_id, until, reason, by, db_path: str = "elo.db") -> dict:
    conn = sqlite3.connect(db_path)
    try:
        pause = glicko2_season.pause_decay(conn, user_id, until, reason, by)
        conn.commit()
        return pause
    finally:
        conn.close()


def do_resume(user_id, db_path: str = "elo.db") -> bool:
    conn = sqlite3.connect(db_path)
    try:
        lifted = glicko2_season.lift_decay_pause(conn, user_id)
        conn.commit()
        return lifted
    finally:
        conn.close()


def current_pauses(db_path: str = "elo.db") -> list[dict]:
    conn = sqlite3.connect(db_path)
    try:
        return glicko2_season.list_decay_pauses(conn)
    finally:
        conn.close()


class RatingDecayCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.decay_job.start()

    def cog_unload(self):
        self.decay_job.cancel()

    @tasks.loop(minutes=10)
    async def decay_job(self):
        try:
            moved = run_decay()
        except sqlite3.Error as e:
            logger.warning("Inactivity decay skipped: %s", e)
            return
        except Exception:
            logger.error("Inactivity decay failed", exc_info=True)
            return
        for row in moved:
            logger.info(
                "Inactivity decay: user %s %s %s -> %s (-%d since last game)",
                row["user_id"], row["avatar"], row["before"], row["after"], row["decay"],
            )
        await self._send_warnings()

    async def _send_warnings(self):
        try:
            event, warnings = take_warnings()
        except sqlite3.Error as e:
            logger.warning("Decay warnings skipped: %s", e)
            return
        by_user: dict[int, list[dict]] = {}
        for w in warnings:
            by_user.setdefault(w["user_id"], []).append(w)
        for user_id, items in by_user.items():
            try:
                user = await self.bot.fetch_user(int(user_id))
                await user.send(warning_text(event, items))
                logger.info("Decay warning sent to %s for %s", user_id, [w["avatar"] for w in items])
            except (discord.Forbidden, discord.NotFound):
                logger.info("Decay warning not delivered to %s (DMs closed or no user)", user_id)
            except Exception:
                logger.error("Decay warning to %s failed", user_id, exc_info=True)

    @commands.command(aliases=["stop_decay", "decay_pause"])
    @is_bot_admin()
    async def pause_decay(self, ctx, member: discord.Member = None, length: str = None, *, reason: str = None):
        """Stop a player's rating decay, for all their avatars.

        Usage: !pause_decay @player [days | YYYY-MM-DD] [reason]
        No length = until !resume_decay. Points already lost stay lost; the
        idle clock just stops, and no decay warning DM goes out while paused.
        Their next ranked game ends the pause.
        """
        if member is None:
            await ctx.send(
                "Usage: `!pause_decay @player [days | YYYY-MM-DD] [reason]`\n"
                "Example: `!pause_decay @Zach 4 At Siege`. Leave out the length to pause until `!resume_decay @player`."
            )
            return
        try:
            until = parse_pause_end(length)
        except ValueError as e:
            # Not a length: treat it as the start of the reason (pause until lifted)
            if length and not any(ch.isdigit() for ch in length):
                until, reason = None, f"{length} {reason or ''}".strip()
            else:
                await ctx.send(str(e))
                return
        pause = do_pause(member.id, until, reason, ctx.author.display_name)
        name = getattr(member, "global_name", None) or member.display_name
        log_admin_action(
            ctx.author.id, ctx.author.display_name, "decay_paused",
            target_id=member.id, target_name=name,
            new_state={"ends_at": pause.get("ends_at"), "reason": pause.get("reason")},
            details=f"Rating decay paused {'until ' + pause['ends_at'] if pause.get('ends_at') else 'until lifted'}",
        )
        await ctx.send("⏸️ Rating decay " + pause_line(pause, name).replace(": paused", " paused", 1)
                       + ". Their idle clock is stopped until then or their next ranked game.",
                       allowed_mentions=discord.AllowedMentions.none())

    @commands.command(aliases=["unpause_decay", "decay_resume"])
    @is_bot_admin()
    async def resume_decay(self, ctx, member: discord.Member = None):
        """Lift a player's decay pause now. Usage: !resume_decay @player"""
        if member is None:
            await ctx.send("Usage: `!resume_decay @player`")
            return
        name = getattr(member, "global_name", None) or member.display_name
        if not do_resume(member.id):
            await ctx.send(f"{name} doesn't have rating decay paused.",
                           allowed_mentions=discord.AllowedMentions.none())
            return
        log_admin_action(ctx.author.id, ctx.author.display_name, "decay_resumed",
                         target_id=member.id, target_name=name, details="Rating decay pause lifted")
        await ctx.send(f"▶️ Rating decay is back on for {name}. Their idle clock carries on from where it stopped.",
                       allowed_mentions=discord.AllowedMentions.none())

    @commands.command(aliases=["paused_decay"])
    @is_bot_admin()
    async def decay_pauses(self, ctx):
        """List players with rating decay paused right now."""
        pauses = current_pauses()
        if not pauses:
            await ctx.send("Nobody has rating decay paused.")
            return
        await ctx.send("**Rating decay paused:**\n" + "\n".join("- " + pause_line(p) for p in pauses),
                       allowed_mentions=discord.AllowedMentions.none())

    @decay_job.before_loop
    async def before_decay_job(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(RatingDecayCog(bot))
