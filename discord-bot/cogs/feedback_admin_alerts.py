"""DM the owner when someone sends feedback from the website.

The web app saves each submission from the Feedback page to the feedback
table in web-app/feedback.db (source = 'site'). This cog polls that table and
DMs every new item to FEEDBACK_ALERT_USER_IDS (config.py), else OWNER_ID.

Items that came in from Discord (the bug/feature channel or "@bot feedback:")
are skipped, since they were already posted in Discord.

The bot remembers the last item it alerted on in a small bot-only table
(feedback_admin_alert_state). On the very first run it starts from the newest
item, so old feedback is never sent all at once.
"""

import logging
import os
import sqlite3
from pathlib import Path

import discord
from discord.ext import commands, tasks

import config

logger = logging.getLogger("discord_bot")

FEEDBACK_DB_PATH = Path(
    os.environ.get(
        "FEEDBACK_DB_PATH",
        Path(__file__).resolve().parent.parent.parent / "web-app" / "feedback.db",
    )
)

TYPE_LABELS = {
    "bug_report": "🐞 Bug report",
    "feature_request": "💡 Feature request",
    "general": "💬 General feedback",
    "contact": "✉️ Contact us",
}
TYPE_COLORS = {
    "bug_report": discord.Color.red(),
    "feature_request": discord.Color.gold(),
    "general": discord.Color.blurple(),
}


def alert_recipient_ids() -> list[int]:
    """Who gets the DMs: FEEDBACK_ALERT_USER_IDS, else the owner."""
    ids = getattr(config, "FEEDBACK_ALERT_USER_IDS", None) or [getattr(config, "OWNER_ID", 0)]
    out = []
    for value in ids:
        try:
            num = int(value)
        except (TypeError, ValueError):
            continue
        if num and num not in out:
            out.append(num)
    return out


def feedback_page_url() -> str:
    base = str(getattr(config, "WEB_APP_URL", "") or "https://sorcererssummit.com").rstrip("/")
    return base + "/feedback"


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_state(conn: sqlite3.Connection) -> int:
    """Create the bot's bookmark row if needed and return the last alerted id.

    The first time, the bookmark starts at the newest feedback item.
    """
    conn.execute(
        """CREATE TABLE IF NOT EXISTS feedback_admin_alert_state (
               id INTEGER PRIMARY KEY CHECK (id = 1),
               last_feedback_id INTEGER NOT NULL
           )"""
    )
    row = conn.execute(
        "SELECT last_feedback_id FROM feedback_admin_alert_state WHERE id = 1"
    ).fetchone()
    if row is not None:
        return int(row[0])
    newest = conn.execute("SELECT COALESCE(MAX(id), 0) FROM feedback").fetchone()[0]
    conn.execute(
        "INSERT INTO feedback_admin_alert_state (id, last_feedback_id) VALUES (1, ?)",
        (int(newest),),
    )
    conn.commit()
    return int(newest)


def fetch_new_feedback(db_path: Path = FEEDBACK_DB_PATH) -> list[dict]:
    """New website feedback since the last alert, oldest first."""
    if not Path(db_path).exists():
        return []
    conn = _connect(db_path)
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(feedback)")}
        if not cols:
            return []  # web app hasn't created the table yet
        last_id = _ensure_state(conn)
        site_only = " AND COALESCE(source, 'site') = 'site'" if "source" in cols else ""
        rows = conn.execute(
            f"SELECT * FROM feedback WHERE id > ?{site_only} ORDER BY id LIMIT 20",
            (last_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    except sqlite3.OperationalError as e:
        logger.warning(f"Feedback alerts: could not read feedback.db: {e}")
        return []
    finally:
        conn.close()


def mark_alerted(feedback_id: int, db_path: Path = FEEDBACK_DB_PATH) -> None:
    conn = _connect(db_path)
    try:
        _ensure_state(conn)
        conn.execute(
            """UPDATE feedback_admin_alert_state
               SET last_feedback_id = MAX(last_feedback_id, ?) WHERE id = 1""",
            (int(feedback_id),),
        )
        conn.commit()
    finally:
        conn.close()


def feedback_embed(item: dict) -> discord.Embed:
    ftype = item.get("type") or "general"
    title = (item.get("title") or "(no title)").strip()
    description = (item.get("description") or "").strip()
    embed = discord.Embed(
        title=(f"New message: {title}" if ftype == "contact" else f"New feedback: {title}")[:256],
        description=description[:4000] or "(no details)",
        color=TYPE_COLORS.get(ftype, discord.Color.blurple()),
        url=feedback_page_url(),
    )
    embed.add_field(name="Type", value=TYPE_LABELS.get(ftype, ftype.replace("_", " ").title()), inline=True)

    user_id = item.get("user_id")
    username = item.get("username")
    if user_id and str(user_id).isdigit():
        sender = f"<@{user_id}>" + (f" ({username})" if username else "")
    elif username:
        sender = str(username)
    else:
        sender = "Not logged in (anonymous)"
    embed.add_field(name="From", value=sender[:1024], inline=True)
    email = (item.get("contact_email") or "").strip()
    if email:
        embed.add_field(name="Email", value=email[:1024], inline=False)
    embed.set_footer(text=f"Feedback #{item.get('id')} · open the Feedback page to reply or resolve")
    return embed


class FeedbackAdminAlertsCog(commands.Cog):
    """DMs the owner each new piece of website feedback."""

    def __init__(self, bot, db_path: Path | None = None):
        self.bot = bot
        self.db_path = Path(db_path or FEEDBACK_DB_PATH)
        self.check_new_feedback.start()
        logger.info("FeedbackAdminAlertsCog initialized")

    def cog_unload(self):
        self.check_new_feedback.cancel()

    async def _get_user(self, user_id: int):
        user = self.bot.get_user(user_id)
        if user is None:
            user = await self.bot.fetch_user(user_id)
        return user

    async def send_alert(self, item: dict) -> bool:
        """DM one item to every recipient. True when it should not be retried."""
        recipients = alert_recipient_ids()
        if not recipients:
            return True
        embed = feedback_embed(item)
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label="Open Feedback page", url=feedback_page_url()))
        done = False
        for uid in recipients:
            try:
                user = await self._get_user(uid)
                await user.send(embed=embed, view=view)
                done = True
            except (discord.Forbidden, discord.NotFound):
                logger.info(f"Feedback alert: cannot DM {uid} (item {item.get('id')})")
                done = True  # retrying won't help
            except Exception as e:
                logger.warning(f"Feedback alert to {uid} failed (item {item.get('id')}): {e}")
        return done

    async def run_once(self) -> int:
        sent = 0
        for item in fetch_new_feedback(self.db_path):
            if not await self.send_alert(item):
                break  # try again next time so nothing is skipped
            mark_alerted(item["id"], self.db_path)
            sent += 1
        return sent

    @tasks.loop(seconds=60)
    async def check_new_feedback(self):
        try:
            await self.run_once()
        except Exception as e:
            logger.error(f"Feedback alerts loop error: {e}")

    @check_new_feedback.before_loop
    async def before_check(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(FeedbackAdminAlertsCog(bot))
