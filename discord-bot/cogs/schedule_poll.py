"""/schedule: find the time that works best for a group.

Instead of posting one message per time slot and counting reactions, an
organizer runs ``/schedule`` with a title and who to ask (any role or person).
A private panel lets them build 1 to 25 start times by tapping, no typing:
pick a week, pick a day, pick start hours, tap Add, repeat. Dates start 5 days
after today so players get notice.

The bot then posts ONE poll message:
- every time shown in each player's own time zone (Discord timestamps)
- a "Pick every time you can make" dropdown + a "Can't make any" button
- a live tally with names, a star on the best time and who hasn't answered
- organizer-only buttons: Remind the rest (DMs) and Pick a time

Picking a time announces it, pings the tag and the bot pings again an hour
before it starts. The poll stops taking answers at its closing time and the
organizer gets a DM to pick.

Organizers: admins (Admin permission, Bot Admin or Judge role) and anyone with
the "Bracket Organizer" role (or a role in config.BRACKET_ORGANIZER_ROLE_IDS).
"""

import asyncio
import logging
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import discord
from discord import app_commands
from discord.ext import commands, tasks

import config
from cogs.pairing_bans import member_is_admin
from repositories import schedule_polls_repo as repo

logger = logging.getLogger("discord_bot")

MAX_OPTIONS = 25            # Discord's limit for one dropdown
LEAD_DAYS = 5               # first pickable date = today + 5 days
WEEKS_AHEAD = 25            # week dropdown reaches ~6 months out
MAX_NAMES_PER_LINE = 8
MAX_NOT_ANSWERED_SHOWN = 15
MAX_ROLE_SIZE_FOR_TRACKING = 60   # bigger tags (e.g. @everyone) skip "not answered"
MAX_REMINDER_DMS = 60
ORGANIZER_ROLE_NAME = "Bracket Organizer"
CUSTOM_ID_PREFIX = "schpoll"

# key -> (label shown in the command, IANA zone, short label for dropdowns)
TIMEZONES = {
    "eastern": ("Eastern (US)", "America/New_York", "ET"),
    "central": ("Central (US)", "America/Chicago", "CT"),
    "mountain": ("Mountain (US)", "America/Denver", "MT"),
    "pacific": ("Pacific (US)", "America/Los_Angeles", "PT"),
    "uk": ("UK", "Europe/London", "UK"),
    "cet": ("Central Europe", "Europe/Berlin", "CET"),
    "aest": ("Australia East", "Australia/Sydney", "AEST"),
}
DEFAULT_TZ = "eastern"

CLOSE_CHOICES = [
    app_commands.Choice(name="In 1 day", value=1),
    app_commands.Choice(name="In 2 days", value=2),
    app_commands.Choice(name="In 3 days", value=3),
    app_commands.Choice(name="In 5 days", value=5),
    app_commands.Choice(name="In 1 week", value=7),
    app_commands.Choice(name="In 2 weeks", value=14),
]


# ---------------------------------------------------------------- helpers

def tz_info(key: str) -> tuple[str, ZoneInfo, str]:
    label, zone, short = TIMEZONES.get(key, TIMEZONES[DEFAULT_TZ])
    return label, ZoneInfo(zone), short


def first_pickable_date(now: datetime, zone: ZoneInfo) -> date:
    """Today in the organizer's time zone, plus LEAD_DAYS."""
    return now.astimezone(zone).date() + timedelta(days=LEAD_DAYS)


def week_starts(first: date, count: int = WEEKS_AHEAD) -> list[date]:
    return [first + timedelta(days=7 * i) for i in range(count)]


def week_days(start: date) -> list[date]:
    return [start + timedelta(days=i) for i in range(7)]


def hour_label(hour: int) -> str:
    suffix = "AM" if hour < 12 else "PM"
    h = hour % 12 or 12
    return f"{h} {suffix}"


def to_unix(day: date, hour: int, zone: ZoneInfo) -> int:
    return int(datetime.combine(day, time(hour=hour), tzinfo=zone).timestamp())


def option_label(ts: int, zone: ZoneInfo, short: str) -> str:
    """Plain text (dropdowns can't show Discord timestamps), e.g. 'Sat Dec 12 · 10 AM ET'."""
    dt = datetime.fromtimestamp(ts, tz=zone)
    return f"{dt.strftime('%a %b')} {dt.day} · {hour_label(dt.hour)}" + (
        f":{dt.minute:02d}" if dt.minute else ""
    ) + f" {short}"


def summarize_options(options: list[int], zone: ZoneInfo) -> str:
    """Group the builder's options by day: 'Sat, Dec 12 · 8 AM, 9 AM'."""
    if not options:
        return "_None yet. Pick a day and start times, then tap **Add these times**._"
    by_day: dict[date, list[int]] = {}
    for ts in sorted(options):
        dt = datetime.fromtimestamp(ts, tz=zone)
        by_day.setdefault(dt.date(), []).append(dt.hour)
    lines = []
    for day, hours in by_day.items():
        lines.append(f"**{day.strftime('%a, %b')} {day.day}** · " + ", ".join(hour_label(h) for h in hours))
    return "\n".join(lines)


def tally(poll: dict, votes: list[dict]) -> dict:
    """Counts and names per option, plus who can't make any and who answered."""
    n = len(poll["options"])
    names: list[list[str]] = [[] for _ in range(n)]
    cant: list[str] = []
    answered: set[int] = set()
    for vote in votes:
        name = vote.get("display_name") or str(vote["user_id"])
        if vote["cant_make"]:
            cant.append(name)
            answered.add(int(vote["user_id"]))
            continue
        picks = [c for c in vote["choices"] if 0 <= c < n]
        if picks:
            answered.add(int(vote["user_id"]))
        for c in picks:
            names[c].append(name)
    counts = [len(x) for x in names]
    top = max(counts) if counts else 0
    best = [i for i, c in enumerate(counts) if top and c == top]
    return {"counts": counts, "names": names, "cant": cant, "answered": answered, "best": best}


def _name_list(names: list[str], limit: int = MAX_NAMES_PER_LINE) -> str:
    if len(names) <= limit:
        return ", ".join(names)
    return ", ".join(names[:limit]) + f" +{len(names) - limit} more"


def build_poll_embed(poll: dict, votes: list[dict], not_answered: list[str] | None = None,
                     total: int | None = None) -> discord.Embed:
    t = tally(poll, votes)
    status = poll.get("status", "open")
    picked = poll.get("picked_index")
    lines = []
    if status == "picked" and picked is not None:
        lines.append(f"✅ **Set for <t:{poll['options'][picked]}:F>** (<t:{poll['options'][picked]}:R>)\n")
    else:
        lines.append("Times show in **your own time zone**. Pick every time you can make.\n")
    for i, ts in enumerate(poll["options"]):
        count = t["counts"][i]
        mark = ""
        if status == "picked" and i == picked:
            mark = " ✅ **Picked**"
        elif i in t["best"]:
            mark = " ★ **Best**"
        of = f" of {total}" if total else ""
        lines.append(f"**{i + 1}.** <t:{ts}:F> · **{count}**{of}{mark}")
        if t["names"][i]:
            lines.append(f"└ {_name_list(t['names'][i])}")
    if t["cant"]:
        lines.append(f"\n❌ Can't make any: {_name_list(t['cant'])}")
    if not_answered:
        lines.append(f"⏳ Not answered yet: {_name_list(not_answered, MAX_NOT_ANSWERED_SHOWN)}")
    answered = len(t["answered"])
    tail = f"{answered} of {total} answered" if total else f"{answered} answered"
    if status == "open":
        lines.append(f"\nCloses <t:{poll['closes_at']}:R> · {tail}")
    elif status == "closed":
        lines.append(f"\nAnswers closed · {tail} · waiting for the organizer to pick")
    else:
        lines.append(f"\n{tail}")

    description = "\n".join(lines)
    if len(description) > 4000:  # embed limit is 4096; drop names if a huge poll overflows
        description = "\n".join(l for l in lines if not l.startswith("└"))[:4000]
    color = {"open": discord.Color.gold(), "closed": discord.Color.dark_grey()}.get(
        status, discord.Color.green()
    )
    return discord.Embed(title=f"📅 {poll['title']}", description=description, color=color)


def is_organizer(member) -> bool:
    if member_is_admin(member):
        return True
    roles = getattr(member, "roles", []) or []
    ids = {int(r) for r in (getattr(config, "BRACKET_ORGANIZER_ROLE_IDS", None) or []) if str(r).isdigit()}
    for role in roles:
        if role.id in ids or str(getattr(role, "name", "")).strip().lower() == ORGANIZER_ROLE_NAME.lower():
            return True
    return False


def _display(user) -> str:
    return getattr(user, "display_name", None) or getattr(user, "global_name", None) or str(user)


def ping_text(poll: dict, guild) -> str:
    kind, pid = poll.get("ping_kind"), poll.get("ping_id")
    if not kind or not pid:
        return ""
    if kind == "role":
        if guild is not None and int(pid) == guild.id:
            return "@everyone"
        return f"<@&{pid}>"
    return f"<@{pid}>"


def ping_members(poll: dict, guild) -> list | None:
    """The people the poll asks, or None when the tag is too big to track."""
    kind, pid = poll.get("ping_kind"), poll.get("ping_id")
    if guild is None or not kind or not pid:
        return None
    if kind == "user":
        member = guild.get_member(int(pid))
        return [member] if member else None
    role = guild.get_role(int(pid))
    if role is None:
        return None
    members = [m for m in role.members if not m.bot]
    if len(members) > MAX_ROLE_SIZE_FOR_TRACKING:
        return None
    return members


def _allowed_mentions() -> discord.AllowedMentions:
    return discord.AllowedMentions(everyone=True, roles=True, users=True)


# ---------------------------------------------------------------- builder panel

class ScheduleBuilderView(discord.ui.View):
    """Private panel where the organizer taps together the poll's times."""

    def __init__(self, cog, *, organizer_id: int, title: str, ping, tz_key: str,
                 close_days: int, now: datetime | None = None):
        super().__init__(timeout=20 * 60)
        self.cog = cog
        self.organizer_id = organizer_id
        self.title = title
        self.ping = ping
        self.tz_key = tz_key
        self.close_days = close_days
        _, self.zone, self.short = tz_info(tz_key)
        now = now or datetime.now(timezone.utc)
        self.weeks = week_starts(first_pickable_date(now, self.zone))
        self.week_index = 0
        self.day = self.weeks[0]
        self.hours: list[int] = []
        self.options: list[int] = []
        self.history: list[list[int]] = []
        self.posted = False
        self._rebuild()

    # -- rendering
    def content(self, note: str = "") -> str:
        tz_label = tz_info(self.tz_key)[0]
        parts = [
            f"**Build your times for {self.title}** ({tz_label} time)",
            "Pick a week, a day and start times, then tap **Add these times**. Repeat for each day.",
            "",
            f"**Your options so far ({len(self.options)} of {MAX_OPTIONS})**",
            summarize_options(self.options, self.zone),
        ]
        if note:
            parts += ["", note]
        return "\n".join(parts)

    def _rebuild(self):
        self.clear_items()

        week = discord.ui.Select(placeholder="Week", row=0, min_values=1, max_values=1, options=[
            discord.SelectOption(
                label=("Starting " if i == 0 else "Week of ") + f"{w.strftime('%a, %b')} {w.day}",
                value=str(i),
                default=(i == self.week_index),
            )
            for i, w in enumerate(self.weeks)
        ])
        week.callback = self._on_week
        self.add_item(week)

        day = discord.ui.Select(placeholder="Day", row=1, min_values=1, max_values=1, options=[
            discord.SelectOption(
                label=f"{d.strftime('%A, %b')} {d.day}", value=d.isoformat(), default=(d == self.day)
            )
            for d in week_days(self.weeks[self.week_index])
        ])
        day.callback = self._on_day
        self.add_item(day)

        hours = discord.ui.Select(
            placeholder="Start times (pick as many as you like)", row=2,
            min_values=0, max_values=24,
            options=[
                discord.SelectOption(label=hour_label(h), value=str(h), default=(h in self.hours))
                for h in range(24)
            ],
        )
        hours.callback = self._on_hours
        self.add_item(hours)

        for label, style, emoji, cb, disabled in [
            ("Add these times", discord.ButtonStyle.success, "➕", self._on_add, not self.hours),
            ("Undo", discord.ButtonStyle.secondary, "↩️", self._on_undo, not self.history),
            ("Clear", discord.ButtonStyle.danger, None, self._on_clear, not self.options),
            ("Post poll", discord.ButtonStyle.primary, "📅", self._on_post, not self.options),
            ("Cancel", discord.ButtonStyle.secondary, None, self._on_cancel, False),
        ]:
            button = discord.ui.Button(label=label, style=style, emoji=emoji, row=3, disabled=disabled)
            button.callback = cb
            self.add_item(button)

    async def _refresh(self, interaction: discord.Interaction, note: str = ""):
        self._rebuild()
        await interaction.response.edit_message(content=self.content(note), view=self)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.organizer_id

    # -- callbacks
    async def _on_week(self, interaction: discord.Interaction):
        self.week_index = int(interaction.data["values"][0])
        self.day = self.weeks[self.week_index]
        await self._refresh(interaction)

    async def _on_day(self, interaction: discord.Interaction):
        self.day = date.fromisoformat(interaction.data["values"][0])
        await self._refresh(interaction)

    async def _on_hours(self, interaction: discord.Interaction):
        self.hours = sorted(int(v) for v in interaction.data.get("values", []))
        await self._refresh(interaction)

    def add_current(self) -> str:
        """Add the picked day + hours. Returns a note for the organizer ('' if fine)."""
        new = [to_unix(self.day, h, self.zone) for h in self.hours]
        merged = sorted(set(self.options) | set(new))
        note = ""
        if len(merged) > MAX_OPTIONS:
            room = MAX_OPTIONS - len(self.options)
            fresh = [ts for ts in sorted(new) if ts not in self.options][:max(room, 0)]
            merged = sorted(set(self.options) | set(fresh))
            note = f"⚠️ Discord allows {MAX_OPTIONS} options, so only the first {len(fresh)} of those were added."
        if merged != self.options:
            self.history.append(list(self.options))
            self.options = merged
        self.hours = []
        return note

    async def _on_add(self, interaction: discord.Interaction):
        note = self.add_current()
        await self._refresh(interaction, note)

    async def _on_undo(self, interaction: discord.Interaction):
        if self.history:
            self.options = self.history.pop()
        await self._refresh(interaction)

    async def _on_clear(self, interaction: discord.Interaction):
        if self.options:
            self.history.append(list(self.options))
            self.options = []
        await self._refresh(interaction)

    async def _on_cancel(self, interaction: discord.Interaction):
        self.stop()
        await interaction.response.edit_message(content="Cancelled. No poll was posted.", view=None)

    async def _on_post(self, interaction: discord.Interaction):
        if self.posted or not self.options:
            await interaction.response.defer()
            return
        self.posted = True
        self.stop()
        await interaction.response.edit_message(content="Posting your poll…", view=None)
        try:
            message = await self.cog.post_poll(interaction, self)
        except Exception as e:
            logger.error(f"/schedule post failed: {e}", exc_info=True)
            await interaction.edit_original_response(
                content="Something went wrong posting the poll. Check the bot can send messages here and try again."
            )
            return
        await interaction.edit_original_response(content=f"✅ Poll posted: {message.jump_url}")


# ---------------------------------------------------------------- poll message

def poll_view(poll: dict) -> discord.ui.View | None:
    """Persistent controls for a posted poll; None once a time is picked."""
    status = poll.get("status", "open")
    if status == "picked":
        return None
    pid = poll["id"]
    _, zone, short = tz_info(poll["timezone"])
    view = discord.ui.View(timeout=None)
    if status == "open":
        view.add_item(discord.ui.Select(
            custom_id=f"{CUSTOM_ID_PREFIX}:{pid}:vote",
            placeholder="Pick every time you can make…",
            min_values=0,
            max_values=len(poll["options"]),
            options=[
                discord.SelectOption(label=f"{i + 1}. {option_label(ts, zone, short)}", value=str(i))
                for i, ts in enumerate(poll["options"])
            ],
            row=0,
        ))
        view.add_item(discord.ui.Button(
            custom_id=f"{CUSTOM_ID_PREFIX}:{pid}:none", label="Can't make any",
            style=discord.ButtonStyle.danger, row=1,
        ))
        view.add_item(discord.ui.Button(
            custom_id=f"{CUSTOM_ID_PREFIX}:{pid}:remind", label="Remind the rest",
            emoji="🔔", style=discord.ButtonStyle.secondary, row=1,
        ))
    view.add_item(discord.ui.Button(
        custom_id=f"{CUSTOM_ID_PREFIX}:{pid}:pick", label="Pick a time",
        emoji="✅", style=discord.ButtonStyle.primary, row=1,
    ))
    return view


class PickTimeView(discord.ui.View):
    """Private dropdown the organizer uses to choose the final time."""

    def __init__(self, cog, poll: dict, votes: list[dict]):
        super().__init__(timeout=10 * 60)
        self.cog = cog
        self.poll_id = poll["id"]
        _, zone, short = tz_info(poll["timezone"])
        t = tally(poll, votes)
        order = sorted(range(len(poll["options"])), key=lambda i: (-t["counts"][i], poll["options"][i]))
        select = discord.ui.Select(placeholder="Choose the time", options=[
            discord.SelectOption(
                label=f"{i + 1}. {option_label(poll['options'][i], zone, short)}",
                description=f"{t['counts'][i]} can make it" + (" · best" if i in t["best"] else ""),
                value=str(i),
            )
            for i in order
        ])
        select.callback = self._on_pick
        self.add_item(select)

    async def _on_pick(self, interaction: discord.Interaction):
        index = int(interaction.data["values"][0])
        await interaction.response.edit_message(content="Setting the time…", view=None)
        ok = await self.cog.pick_time(interaction, self.poll_id, index)
        await interaction.edit_original_response(
            content="✅ Time set and announced." if ok else "That poll already has a time."
        )


# ---------------------------------------------------------------- cog

class SchedulePollCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._locks: dict[int, asyncio.Lock] = {}

    async def cog_load(self):
        repo.create_schedule_poll_tables()
        # Presses on poll messages are handled in on_interaction by custom id,
        # so they keep working after a restart without re-registering views.
        self.poll_jobs.start()

    async def cog_unload(self):
        self.poll_jobs.cancel()

    def _lock(self, poll_id: int) -> asyncio.Lock:
        return self._locks.setdefault(poll_id, asyncio.Lock())

    # -- the command
    # /schedule-poll is the same command under a name nothing else uses:
    # Discord's scheduled-messages beta and other bots can also show a
    # /schedule, so players may not spot ours in the menu (2026-12-31).
    @app_commands.command(name="schedule", description="📅 Ask a group which times work, in one poll")
    @app_commands.describe(
        title="What it's for, e.g. Limited Top 8 Draft",
        ping="Who to ask: any role or person",
        tz="The time zone you're picking times in (players see their own)",
        closes="When answers close (default: in 2 days)",
    )
    @app_commands.choices(
        tz=[app_commands.Choice(name=v[0], value=k) for k, v in TIMEZONES.items()],
        closes=CLOSE_CHOICES,
    )
    @app_commands.rename(tz="timezone")
    @app_commands.guild_only()
    async def schedule(self, interaction: discord.Interaction, title: app_commands.Range[str, 1, 100],
                       ping: discord.Role | discord.Member | None = None,
                       tz: app_commands.Choice[str] | None = None,
                       closes: app_commands.Choice[int] | None = None):
        await self._start_builder(interaction, title, ping, tz, closes)

    @app_commands.command(name="schedule-poll", description="📅 Same as /schedule: ask a group which times work, in one poll")
    @app_commands.describe(
        title="What it's for, e.g. Limited Top 8 Draft",
        ping="Who to ask: any role or person",
        tz="The time zone you're picking times in (players see their own)",
        closes="When answers close (default: in 2 days)",
    )
    @app_commands.choices(
        tz=[app_commands.Choice(name=v[0], value=k) for k, v in TIMEZONES.items()],
        closes=CLOSE_CHOICES,
    )
    @app_commands.rename(tz="timezone")
    @app_commands.guild_only()
    async def schedule_poll(self, interaction: discord.Interaction, title: app_commands.Range[str, 1, 100],
                            ping: discord.Role | discord.Member | None = None,
                            tz: app_commands.Choice[str] | None = None,
                            closes: app_commands.Choice[int] | None = None):
        await self._start_builder(interaction, title, ping, tz, closes)

    async def _start_builder(self, interaction: discord.Interaction, title: str, ping, tz, closes):
        if not is_organizer(interaction.user):
            await interaction.response.send_message(
                f"Only admins and the **{ORGANIZER_ROLE_NAME}** role can start a schedule poll.",
                ephemeral=True,
            )
            return
        view = ScheduleBuilderView(
            self,
            organizer_id=interaction.user.id,
            title=title.strip(),
            ping=ping,
            tz_key=tz.value if tz else DEFAULT_TZ,
            close_days=closes.value if closes else 2,
        )
        await interaction.response.send_message(view.content(), view=view, ephemeral=True)

    # -- posting
    async def post_poll(self, interaction: discord.Interaction, builder: ScheduleBuilderView):
        now_ts = int(datetime.now(timezone.utc).timestamp())
        closes_at = now_ts + builder.close_days * 86400
        # Never keep taking answers past the first option.
        closes_at = max(now_ts + 3600, min(closes_at, min(builder.options) - 3600))
        ping = builder.ping
        ping_kind = "role" if isinstance(ping, discord.Role) else ("user" if ping is not None else None)
        poll_id = repo.create_poll(
            guild_id=interaction.guild_id,
            channel_id=interaction.channel_id,
            organizer_id=builder.organizer_id,
            title=builder.title,
            ping_kind=ping_kind,
            ping_id=ping.id if ping is not None else None,
            timezone_name=builder.tz_key,
            options=builder.options,
            closes_at=closes_at,
        )
        poll = repo.get_poll(poll_id)
        embed, _ = self._render(poll, interaction.guild)
        mention = ping_text(poll, interaction.guild)
        content = f"{mention} when can you play? Pick every time that works for you." if mention else None
        try:
            message = await interaction.channel.send(
                content=content, embed=embed, view=poll_view(poll), allowed_mentions=_allowed_mentions()
            )
        except Exception:
            repo.delete_poll(poll_id)
            raise
        repo.set_message_id(poll_id, message.id)
        return message

    def _render(self, poll: dict, guild) -> tuple[discord.Embed, list]:
        votes = repo.get_votes(poll["id"])
        members = ping_members(poll, guild)
        not_answered, total = None, None
        missing = []
        if members is not None:
            answered = tally(poll, votes)["answered"]
            missing = [m for m in members if m.id not in answered]
            not_answered = [_display(m) for m in missing]
            total = len(members)
        return build_poll_embed(poll, votes, not_answered, total), missing

    async def _refresh_message(self, poll: dict, message: discord.Message | None = None):
        guild = self.bot.get_guild(poll["guild_id"]) if poll.get("guild_id") else None
        embed, _ = self._render(poll, guild)
        try:
            if message is None:
                channel = self.bot.get_channel(poll["channel_id"]) or await self.bot.fetch_channel(poll["channel_id"])
                message = await channel.fetch_message(poll["message_id"])
            await message.edit(embed=embed, view=poll_view(poll))
        except Exception as e:
            logger.warning(f"Could not update schedule poll {poll['id']}: {e}")

    # -- button / dropdown presses on poll messages
    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction):
        if interaction.type != discord.InteractionType.component:
            return
        custom_id = (interaction.data or {}).get("custom_id", "")
        if not custom_id.startswith(f"{CUSTOM_ID_PREFIX}:"):
            return
        try:
            _, pid, action = custom_id.split(":")
            poll_id = int(pid)
        except ValueError:
            return
        try:
            await self.handle_press(interaction, poll_id, action)
        except Exception as e:
            logger.error(f"Schedule poll press failed ({custom_id}): {e}", exc_info=True)
            if not interaction.response.is_done():
                await interaction.response.send_message("Something went wrong. Try again.", ephemeral=True)

    async def handle_press(self, interaction: discord.Interaction, poll_id: int, action: str):
        poll = repo.get_poll(poll_id)
        if poll is None:
            await interaction.response.send_message("This poll no longer exists.", ephemeral=True)
            return
        organizer_only = action in ("remind", "pick")
        if organizer_only and interaction.user.id != poll["organizer_id"] and not member_is_admin(interaction.user):
            await interaction.response.send_message(
                "Only the person who started this poll can use that button.", ephemeral=True
            )
            return
        if action in ("vote", "none", "remind") and poll["status"] != "open":
            await interaction.response.send_message("This poll isn't taking answers any more.", ephemeral=True)
            return

        if action == "vote":
            choices = [int(v) for v in interaction.data.get("values", [])]
            repo.save_vote(poll_id, interaction.user.id, _display(interaction.user), choices, cant_make=False)
            _, zone, short = tz_info(poll["timezone"])
            if choices:
                picked = ", ".join(f"<t:{poll['options'][c]}:f>" for c in sorted(choices) if 0 <= c < len(poll["options"]))
                text = f"Saved. You can make: {picked}\nPick again any time to change it."
            else:
                text = "Cleared your times. Pick again any time."
            await interaction.response.send_message(text, ephemeral=True)
            async with self._lock(poll_id):
                await self._refresh_message(repo.get_poll(poll_id), interaction.message)
        elif action == "none":
            repo.save_vote(poll_id, interaction.user.id, _display(interaction.user), [], cant_make=True)
            await interaction.response.send_message(
                "Saved: you can't make any of these times. Pick times from the dropdown if that changes.",
                ephemeral=True,
            )
            async with self._lock(poll_id):
                await self._refresh_message(repo.get_poll(poll_id), interaction.message)
        elif action == "remind":
            await interaction.response.defer(ephemeral=True, thinking=True)
            sent, total = await self.remind_missing(poll, interaction.guild, interaction.message)
            if total is None:
                text = "I can only remind a role or person with 60 or fewer members."
            elif total == 0:
                text = "Everyone has answered. 🎉"
            else:
                text = f"Sent a reminder to {sent} of {total} who haven't answered" + (
                    "." if sent == total else " (the rest have DMs turned off)."
                )
            await interaction.followup.send(text, ephemeral=True)
        elif action == "pick":
            if poll["status"] == "picked":
                await interaction.response.send_message("This poll already has a time.", ephemeral=True)
                return
            view = PickTimeView(self, poll, repo.get_votes(poll_id))
            await interaction.response.send_message(
                "Which time should it be? The most popular are at the top.", view=view, ephemeral=True
            )

    async def remind_missing(self, poll: dict, guild, message) -> tuple[int, int | None]:
        _, missing = self._render(poll, guild)
        if ping_members(poll, guild) is None:
            return 0, None
        sent = 0
        link = getattr(message, "jump_url", "")
        for member in missing[:MAX_REMINDER_DMS]:
            try:
                await member.send(
                    f"📅 **{poll['title']}**: you haven't picked your times yet. "
                    f"Answers close <t:{poll['closes_at']}:R>.\n{link}"
                )
                sent += 1
            except Exception:
                pass
        return sent, len(missing)

    async def pick_time(self, interaction: discord.Interaction, poll_id: int, index: int) -> bool:
        async with self._lock(poll_id):
            poll = repo.get_poll(poll_id)
            if poll is None or poll["status"] == "picked" or not (0 <= index < len(poll["options"])):
                return False
            repo.mark_picked(poll_id, index)
            poll = repo.get_poll(poll_id)
            await self._refresh_message(poll)
        guild = interaction.guild
        votes = repo.get_votes(poll_id)
        t = tally(poll, votes)
        ts = poll["options"][index]
        mention = ping_text(poll, guild)
        embed = discord.Embed(
            title=f"✅ {poll['title']} is set",
            description=f"<t:{ts}:F> (<t:{ts}:R>)",
            color=discord.Color.green(),
        )
        if t["names"][index]:
            embed.add_field(name="Can make it", value=_name_list(t["names"][index], 25)[:1024], inline=False)
        cant = [v.get("display_name") for v in votes if v["cant_make"] or (v["choices"] and index not in v["choices"])]
        if cant:
            embed.add_field(name="Can't make it", value=_name_list(cant, 25)[:1024], inline=False)
        reminder = " I'll ping you an hour before." if poll["reminder_sent"] == 0 else ""
        channel = self.bot.get_channel(poll["channel_id"]) or interaction.channel
        await channel.send(
            content=(f"{mention} " if mention else "") + f"**{poll['title']}** is set.{reminder}",
            embed=embed,
            allowed_mentions=_allowed_mentions(),
        )
        return True

    # -- background: close polls at their deadline, send 1-hour reminders
    @tasks.loop(minutes=1)
    async def poll_jobs(self):
        try:
            for poll in repo.get_polls_to_close():
                async with self._lock(poll["id"]):
                    repo.mark_closed(poll["id"])
                    poll = repo.get_poll(poll["id"])
                    await self._refresh_message(poll)
                organizer = self.bot.get_user(poll["organizer_id"])
                if organizer:
                    try:
                        link = f"https://discord.com/channels/{poll['guild_id']}/{poll['channel_id']}/{poll['message_id']}"
                        await organizer.send(
                            f"📅 Answers for **{poll['title']}** have closed. Tap **Pick a time** on the poll "
                            f"to choose: {link}"
                        )
                    except Exception:
                        pass
            for poll in repo.get_reminders_due():
                repo.mark_reminder_sent(poll["id"])
                channel = self.bot.get_channel(poll["channel_id"])
                if channel is None:
                    continue
                ts = poll["options"][poll["picked_index"]]
                mention = ping_text(poll, getattr(channel, "guild", None))
                await channel.send(
                    (f"{mention} " if mention else "") + f"⏰ **{poll['title']}** starts <t:{ts}:R> (<t:{ts}:t>).",
                    allowed_mentions=_allowed_mentions(),
                )
        except Exception as e:
            logger.error(f"Schedule poll jobs failed: {e}", exc_info=True)

    @poll_jobs.before_loop
    async def _before_jobs(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(SchedulePollCog(bot))
