"""Website-only players (email or Google login, no Discord) in the Summit queue.

Play Sorcery Online can queue a player by their Summit player number (see
:mod:`utils.player_ids`). The queue code was written for Discord members, so a
:class:`WebsitePlayer` stands in for the member: it has the same id, name and
mention attributes, and every Discord-only action (DMs, roles) quietly does
nothing. Their match details reach them through Play Sorcery Online instead.

Only numbers the website actually handed out are accepted, so Play Sorcery
Online can't queue a made-up id.
"""

import logging
import sqlite3

from utils.player_ids import is_summit_player_number

logger = logging.getLogger("discord_bot")

DB_NAME = "match_records.db"
GOOGLE_PREFIX = "google_"
FALLBACK_NAME = "Summit player"


class WebsitePlayer:
    """Stands in for a ``discord.Member`` for a player with no Discord account."""

    bot = False
    roles = ()
    is_website_player = True

    def __init__(self, user_id, name=None):
        self.id = int(user_id)
        self.name = str(name or FALLBACK_NAME)[:100]
        self.display_name = self.name
        self.global_name = self.name

    @property
    def mention(self):
        # No Discord account to ping: just the bold name
        return f"**{self.name}**"

    async def send(self, *args, **kwargs):
        """No Discord DMs: Play Sorcery Online shows them their match."""
        return None

    async def add_roles(self, *args, **kwargs):
        return None

    async def remove_roles(self, *args, **kwargs):
        return None

    def __eq__(self, other):
        return getattr(other, "id", None) == self.id

    def __hash__(self):
        return hash(self.id)

    def __repr__(self):
        return f"<WebsitePlayer id={self.id} name={self.name!r}>"


def is_website_player(user) -> bool:
    return bool(getattr(user, "is_website_player", False))


def _table_exists(conn, name):
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone() is not None


def website_player_name(user_id, db_path=None):
    """The website name of a handed-out Summit player number, or None if it isn't one.

    Email-code logins use the number itself as their profile id; Google logins
    are linked through ``summit_player_numbers``. A number with no profile row
    yet still counts (the name falls back to "Summit player").
    """
    if not is_summit_player_number(user_id):
        return None
    number = int(str(user_id).strip())
    try:
        conn = sqlite3.connect(db_path or DB_NAME, timeout=10)
    except sqlite3.Error as e:
        logger.warning("Could not open the database to look up player %s: %s", number, e)
        return None
    try:
        if not _table_exists(conn, "summit_player_numbers"):
            return None
        row = conn.execute(
            "SELECT google_user_id FROM summit_player_numbers WHERE number = ?", (number,)
        ).fetchone()
        if not row:
            return None
        profile_ids = [str(number)]
        if str(row[0]).startswith(GOOGLE_PREFIX):
            profile_ids.append(str(row[0]))
        if _table_exists(conn, "user_profiles"):
            columns = {c[1] for c in conn.execute("PRAGMA table_info(user_profiles)")}
            name_expr = (
                "COALESCE(NULLIF(custom_display_name, ''), display_name)"
                if "custom_display_name" in columns else "display_name"
            )
            for profile_id in profile_ids:
                found = conn.execute(
                    f"SELECT {name_expr} FROM user_profiles WHERE user_id = ? LIMIT 1",
                    (profile_id,),
                ).fetchone()
                if found and found[0]:
                    return str(found[0])
        return FALLBACK_NAME
    except sqlite3.Error as e:
        logger.warning("Could not look up website player %s: %s", number, e)
        return None
    finally:
        conn.close()


def website_player(user_id, name=None, db_path=None):
    """A :class:`WebsitePlayer` for a handed-out Summit player number, else None.

    ``name`` (sent by Play Sorcery Online) is used only when the website has
    no name for them.
    """
    found = website_player_name(user_id, db_path=db_path)
    if found is None:
        return None
    if found == FALLBACK_NAME and name:
        found = str(name).strip() or FALLBACK_NAME
    return WebsitePlayer(user_id, found)


async def queue_member(bot, guild, user_id):
    """The Discord member, or a :class:`WebsitePlayer`, for a queued player id.

    Returns None when neither can be found.
    """
    if is_summit_player_number(user_id):
        return website_player(user_id)
    member = guild.get_member(user_id) if guild else None
    if member is None and guild:
        try:
            member = await guild.fetch_member(user_id)
        except Exception as e:
            logger.error(f"Could not fetch member {user_id}: {e}")
    return member
