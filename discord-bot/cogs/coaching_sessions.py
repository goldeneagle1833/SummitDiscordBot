"""Coaching sessions bought in the Summit Store.

When a coaching order is paid, the web app queues a ``coaching_session`` row
in store.db's notifications outbox (recipient = coach's Discord id, body =
{"session_id": N}). StoreNotificationsCog hands it to deliver_session(),
which:

  1. opens a private text channel for the buyer and coach in the
     "Coaching Sessions" category (config.COACHING_CATEGORY_ID overrides),
  2. posts the order there with a "Mark session done" button,
  3. DMs the coach and the buyer a link to it.

Each step is skipped on a retry once it's done (the channel id is saved on
the session), so a failed DM never makes a second channel.

"Mark session done" (coach or an admin) makes the session payable to the
coach; the web app pays coaches monthly (services/coaching_payouts.py).

When a session is marked done (here or on the website, which queues a
``coaching_done`` row), the buyer gets a DM with the coach's delivery link
(if any) and 1-5 star buttons, and the private channel gets a note.
"""

import json
import logging
import re
import sqlite3

import discord

import config

logger = logging.getLogger("discord_bot")

SESSION_CHANNEL = "coaching_session"
CATEGORY_NAME = "Coaching Sessions"
DONE_PREFIX = "coaching-done:"
DONE_CHANNEL = "coaching_done"
RATE_PREFIX = "coaching-rate:"
MEMBER_PERMS = dict(
    view_channel=True, send_messages=True, read_message_history=True,
    attach_files=True, embed_links=True, add_reactions=True,
)
GOLD = discord.Color.from_rgb(255, 215, 0)


class CoachingProblem(Exception):
    """Something a retry won't fix (session gone, coach not in the server)."""


def _store_db():
    from cogs.store_notifications import STORE_DB_PATH
    return STORE_DB_PATH


def load_session(session_id: int) -> dict | None:
    conn = sqlite3.connect(_store_db())
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            """SELECT cs.*, o.order_number, o.status AS order_status,
                      c.display_name AS coach_name, c.user_id AS coach_user_id
               FROM coaching_sessions cs
               JOIN orders o ON o.id = cs.order_id
               JOIN coaches c ON c.id = cs.coach_id
               WHERE cs.id = ?""",
            (session_id,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    s = dict(row)
    for key in ("options", "answers"):
        try:
            s[key] = json.loads(s.get(key) or "[]")
        except (TypeError, ValueError):
            s[key] = []
    return s


def save_channel(session_id: int, channel_id: int) -> None:
    conn = sqlite3.connect(_store_db())
    try:
        conn.execute(
            "UPDATE coaching_sessions SET channel_id = ?, updated_at = datetime('now') "
            "WHERE id = ?", (str(channel_id), session_id))
        conn.commit()
    finally:
        conn.close()


def mark_done(session_id: int, by_user_id: int) -> bool:
    conn = sqlite3.connect(_store_db())
    try:
        cur = conn.execute(
            """UPDATE coaching_sessions
               SET status = 'done', done_at = datetime('now'), done_by = ?,
                   updated_at = datetime('now')
               WHERE id = ? AND status = 'paid'""",
            (str(by_user_id), session_id))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def save_rating(session_id: int, buyer_id: int, rating: int) -> bool:
    conn = sqlite3.connect(_store_db())
    try:
        cur = conn.execute(
            """UPDATE coaching_sessions
               SET rating = ?, rated_at = datetime('now'), updated_at = datetime('now')
               WHERE id = ? AND buyer_user_id = ? AND status = 'done'""",
            (int(rating), session_id, str(buyer_id)))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def _site(path: str) -> str:
    base = str(getattr(config, "WEB_APP_URL", "") or "https://sorcererssummit.com").rstrip("/")
    return f"{base}{path}"


def _money(cents) -> str:
    return f"${(cents or 0) / 100:,.2f}"


def _options_text(s: dict) -> str:
    return "\n".join(f"- {o['name']} ({_money(o['price_cents'])})"
                     for o in s["options"]) or "-"


def session_embed(s: dict, title: str) -> discord.Embed:
    embed = discord.Embed(title=title, color=GOLD)
    embed.add_field(name="Player", value=f"<@{s['buyer_user_id']}>", inline=True)
    embed.add_field(name="Coach", value=f"<@{s['coach_user_id']}>", inline=True)
    embed.add_field(name="Order", value=s["order_number"], inline=True)
    embed.add_field(name="Booked", value=_options_text(s), inline=False)
    if s.get("buyer_note"):
        embed.add_field(name="What they want help with",
                        value=s["buyer_note"][:1024], inline=False)
    # The coach's questions and the buyer's answers (Discord allows 25 fields)
    for a in (s.get("answers") or [])[:15]:
        try:
            embed.add_field(name=f"{a['question']} ({a['option']})"[:256],
                            value=str(a["answer"])[:1024] or "-", inline=False)
        except (KeyError, TypeError):
            continue
    embed.set_footer(text="Sorcerers Summit coaching")
    return embed


def _channel_name(s: dict) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(s["buyer_username"]).lower()).strip("-")
    return f"coaching-{slug or 'player'}-{s['id']}"[:90]


async def _category(guild):
    cat_id = int(getattr(config, "COACHING_CATEGORY_ID", 0) or 0)
    if cat_id:
        category = guild.get_channel(cat_id)
        if category is not None:
            return category
    for category in getattr(guild, "categories", []) or []:
        if str(category.name).lower() == CATEGORY_NAME.lower():
            return category
    return await guild.create_category(
        CATEGORY_NAME,
        overwrites={
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            guild.me: discord.PermissionOverwrite(view_channel=True, manage_channels=True),
        },
        reason="Private channels for Summit Store coaching sessions",
    )


async def _member(guild, user_id):
    member = guild.get_member(int(user_id))
    if member is not None:
        return member
    try:
        return await guild.fetch_member(int(user_id))
    except discord.NotFound:
        return None


async def _open_channel(bot, s: dict):
    guild = bot.get_guild(config.GUILD_ID) or await bot.fetch_guild(config.GUILD_ID)
    coach = await _member(guild, s["coach_user_id"])
    if coach is None:
        raise CoachingProblem("The coach isn't in the Summit Discord server")
    buyer = await _member(guild, s["buyer_user_id"])
    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        guild.me: discord.PermissionOverwrite(manage_channels=True, **MEMBER_PERMS),
        coach: discord.PermissionOverwrite(**MEMBER_PERMS),
    }
    if buyer is not None:
        overwrites[buyer] = discord.PermissionOverwrite(**MEMBER_PERMS)
    channel = await guild.create_text_channel(
        _channel_name(s), category=await _category(guild), overwrites=overwrites,
        topic=f"Coaching session {s['order_number']} with {s['coach_name']}",
        reason=f"Summit Store coaching order {s['order_number']}",
    )
    save_channel(s["id"], channel.id)
    intro = (f"<@{s['buyer_user_id']}> <@{s['coach_user_id']}> this is your private "
             f"coaching channel. Use it to set a time and share decks or replays.")
    if buyer is None:
        intro += ("\n\nThe player isn't in the Summit server yet, so they can't see "
                  "this channel. A store admin has been told.")
    await channel.send(
        intro, embed=session_embed(s, "Coaching session booked"),
        view=done_view(s["id"]),
        allowed_mentions=discord.AllowedMentions(users=True),
    )
    return channel, buyer is not None


def done_view(session_id: int) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(CoachingDoneButton(session_id))
    return view


async def _dm(bot, user_id, content: str, embed: discord.Embed | None = None) -> bool:
    try:
        user = bot.get_user(int(user_id)) or await bot.fetch_user(int(user_id))
        await user.send(content, embed=embed)
        return True
    except discord.HTTPException as e:
        logger.info(f"Coaching DM to {user_id} not sent: {e}")
        return False


async def deliver_session(bot, n: dict, send_admin) -> None:
    """Handle one coaching_session outbox row. Raises to retry."""
    try:
        session_id = int(json.loads(n["body"])["session_id"])
    except (TypeError, ValueError, KeyError):
        raise CoachingProblem("Bad coaching notification")
    s = load_session(session_id)
    if s is None:
        raise CoachingProblem(f"Coaching session {session_id} not found")
    if s["status"] in ("refunded", "cancelled"):
        return  # nothing to set up any more

    if s.get("channel_id"):
        return  # done on an earlier try
    channel, buyer_in_server = await _open_channel(bot, s)
    link = f"https://discord.com/channels/{config.GUILD_ID}/{channel.id}"

    await _dm(bot, s["coach_user_id"],
              f"New coaching session from **{s['buyer_username']}**. "
              f"Talk to them in {channel.mention} ({link}). Press **Mark session done** "
              f"there when you've finished, so you get paid for it.",
              session_embed(s, f"New coaching session: {_money(s['coach_cents'])} to you"))
    if buyer_in_server:
        await _dm(bot, s["buyer_user_id"],
                  f"Your coaching with **{s['coach_name']}** is booked. Your private "
                  f"channel is {channel.mention} ({link}).")
    else:
        await _dm(bot, s["buyer_user_id"],
                  f"Your coaching with **{s['coach_name']}** is booked. Join the Sorcerers "
                  f"Summit Discord so we can add you to your private coaching channel.")
        await send_admin({
            "subject": f"Coaching buyer not in the server ({s['order_number']})",
            "body": f"<@{s['buyer_user_id']}> ({s['buyer_user_id']}) booked coaching with "
                    f"{s['coach_name']} but isn't in the server. Add them to "
                    f"{channel.mention} once they join.",
        })


def rating_view(session_id: int) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    for n in range(1, 6):
        view.add_item(CoachingRateButton(session_id, n))
    return view


async def announce_done(bot, s: dict) -> None:
    """DM the buyer (delivery link + rating buttons) and note it in the channel."""
    link = s.get("delivery_url")
    text = (f"Your coaching session with **{s['coach_name']}** is marked done.")
    if link:
        text += f"\n\nYour coach left this for you: {link}"
    text += "\n\nHow was it? Tap a rating below (1 = poor, 5 = great)."
    try:
        user = bot.get_user(int(s["buyer_user_id"])) or await bot.fetch_user(int(s["buyer_user_id"]))
        await user.send(text, view=rating_view(s["id"]))
    except Exception as e:  # DMs closed etc.: the session is done either way
        logger.info(f"Coaching done DM to {s['buyer_user_id']} not sent: {e}")
    if s.get("channel_id") and link:
        try:
            channel = bot.get_channel(int(s["channel_id"])) or await bot.fetch_channel(int(s["channel_id"]))
            await channel.send(f"<@{s['buyer_user_id']}> {s['coach_name']} marked this session "
                               f"done and shared: {link}",
                               allowed_mentions=discord.AllowedMentions(users=True))
        except Exception as e:
            logger.info(f"Coaching done note in channel {s['channel_id']} not sent: {e}")


async def deliver_done(bot, n: dict) -> None:
    """Handle one coaching_done outbox row (marked done on the website)."""
    try:
        session_id = int(json.loads(n["body"])["session_id"])
    except (TypeError, ValueError, KeyError):
        raise CoachingProblem("Bad coaching notification")
    s = load_session(session_id)
    if s is None:
        raise CoachingProblem(f"Coaching session {session_id} not found")
    if s["status"] != "done":
        return  # reopened since
    await announce_done(bot, s)


class CoachingRateButton(discord.ui.DynamicItem[discord.ui.Button],
                         template=r"coaching-rate:(?P<sid>\d+):(?P<n>[1-5])"):
    """One of the 1-5 buttons in the buyer's "session done" DM."""

    def __init__(self, session_id: int, rating: int):
        self.session_id = int(session_id)
        self.rating = int(rating)
        super().__init__(discord.ui.Button(
            label="★" * self.rating, style=discord.ButtonStyle.secondary,
            custom_id=f"{RATE_PREFIX}{self.session_id}:{self.rating}"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["sid"]), int(match["n"]))

    async def callback(self, interaction: discord.Interaction):
        if not save_rating(self.session_id, interaction.user.id, self.rating):
            await interaction.response.send_message(
                "I couldn't save that rating.", ephemeral=True)
            return
        await interaction.response.send_message(
            f"Thanks! You rated this session {self.rating}/5. Want to add a comment? "
            f"{_site('/store/orders')}")


class CoachingDoneButton(discord.ui.DynamicItem[discord.ui.Button],
                         template=r"coaching-done:(?P<sid>\d+)"):
    """Mark session done: the coach (or an admin) says the session happened."""

    def __init__(self, session_id: int):
        self.session_id = int(session_id)
        super().__init__(discord.ui.Button(
            label="Mark session done", style=discord.ButtonStyle.success,
            custom_id=f"{DONE_PREFIX}{self.session_id}"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["sid"]))

    async def callback(self, interaction: discord.Interaction):
        s = load_session(self.session_id)
        if s is None:
            await interaction.response.send_message("I can't find that session.", ephemeral=True)
            return
        perms = getattr(interaction.user, "guild_permissions", None)
        is_admin = bool(perms and perms.manage_guild)
        if str(interaction.user.id) != str(s["coach_user_id"]) and not is_admin:
            await interaction.response.send_message(
                "Only the coach can mark this session done.", ephemeral=True)
            return
        if s["status"] == "done":
            await interaction.response.send_message("This session is already done.",
                                                    ephemeral=True)
            return
        if not mark_done(self.session_id, interaction.user.id):
            await interaction.response.send_message(
                f"This session can't be marked done (it's {s['status']}).", ephemeral=True)
            return
        await interaction.response.send_message(
            f"Session marked done by {interaction.user.mention}. Thanks for coaching! "
            f"It's paid out with the next monthly coach payout. To share notes or a video "
            f"link with the player, mark sessions done on {_site('/coaching')} instead.")
        done = load_session(self.session_id)
        if done is not None:
            await announce_done(interaction.client, done)
