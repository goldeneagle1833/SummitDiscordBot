"""Player guilds: groups of players with a leader (guilds.db).

A guild has one leader, optional officers and members. Players join with
an invite link the leader or an officer makes. A player can be in at most
MAX_GUILDS_PER_PLAYER guilds at once.

Pictures (emblem, banner) and the guild video are never shown until a
moderator approves them: every upload or video link is a row in
guild_media with status 'pending'; the guild shows the newest 'approved'
row of each kind.

Player ids are the bot's ids (services.summit_player_numbers.bot_player_id),
the same ids the profile pages use.
"""

from __future__ import annotations

import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

import webapp_config

MAX_GUILDS_PER_PLAYER = 3
MAX_MEMBERS = 50
NAME_MAX = 40
TAG_MIN, TAG_MAX = 2, 5
DESCRIPTION_MAX = 1000
MEDIA_KINDS = ("emblem", "banner", "video")
ROLES = ("leader", "officer", "member")
INVITE_DAYS = (1, 7, 30, 0)  # 0 = never expires
MAX_RIVALS = 3
WAR_DAYS = (3, 7, 14)
TAG_RE = re.compile(r"^[A-Za-z0-9]+$")

_ready_paths: set[str] = set()


class GuildError(ValueError):
    """A request we refuse; the message is shown to the player."""


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def clean_name(value) -> str:
    name = " ".join(str(value or "").split())
    if len(name) < 3:
        raise GuildError("Guild names need at least 3 characters.")
    if len(name) > NAME_MAX:
        raise GuildError(f"Guild names can be up to {NAME_MAX} characters.")
    return name


def clean_tag(value) -> str:
    tag = str(value or "").strip().upper()
    if not (TAG_MIN <= len(tag) <= TAG_MAX) or not TAG_RE.match(tag):
        raise GuildError(f"The tag must be {TAG_MIN}-{TAG_MAX} letters or numbers.")
    return tag


def clean_description(value) -> str:
    text = str(value or "").strip()
    if len(text) > DESCRIPTION_MAX:
        raise GuildError(f"The description can be up to {DESCRIPTION_MAX} characters.")
    return text


class GuildRepository:
    def __init__(self, db_path=None):
        self.db_path = str(db_path or webapp_config.GUILDS_DB_PATH)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        if self.db_path not in _ready_paths:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS guilds (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    tag TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    leader_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',   -- active | disbanded
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    disbanded_at TEXT,
                    disbanded_by TEXT,
                    disband_reason TEXT
                );
                CREATE TABLE IF NOT EXISTS guild_members (
                    guild_id INTEGER NOT NULL REFERENCES guilds(id),
                    user_id TEXT NOT NULL,
                    display_name TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'member',     -- leader | officer | member
                    joined_at TEXT NOT NULL,
                    invite_code TEXT,
                    PRIMARY KEY (guild_id, user_id)
                );
                CREATE INDEX IF NOT EXISTS idx_guild_members_user ON guild_members (user_id);
                CREATE TABLE IF NOT EXISTS guild_invites (
                    code TEXT PRIMARY KEY,
                    guild_id INTEGER NOT NULL REFERENCES guilds(id),
                    created_by TEXT NOT NULL,
                    created_by_name TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    expires_at TEXT,                         -- NULL = never
                    max_uses INTEGER,                        -- NULL = no limit
                    uses INTEGER NOT NULL DEFAULT 0,
                    revoked_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_guild_invites_guild ON guild_invites (guild_id);
                CREATE TABLE IF NOT EXISTS guild_media (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL REFERENCES guilds(id),
                    kind TEXT NOT NULL,                      -- emblem | banner | video
                    value TEXT NOT NULL,                     -- file name, or YouTube video id
                    status TEXT NOT NULL DEFAULT 'pending',  -- pending | approved | rejected | replaced | removed
                    submitted_by TEXT NOT NULL,
                    submitted_by_name TEXT NOT NULL DEFAULT '',
                    submitted_at TEXT NOT NULL,
                    reviewed_by TEXT,
                    reviewed_by_name TEXT,
                    reviewed_at TEXT,
                    reason TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_guild_media_guild ON guild_media (guild_id, kind, status);
                CREATE INDEX IF NOT EXISTS idx_guild_media_status ON guild_media (status);
                CREATE TABLE IF NOT EXISTS guild_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    actor_id TEXT NOT NULL,
                    actor_name TEXT NOT NULL DEFAULT '',
                    action TEXT NOT NULL,
                    details TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_guild_log_guild ON guild_log (guild_id, id);
                CREATE TABLE IF NOT EXISTS guild_rivals (
                    guild_id INTEGER NOT NULL,
                    rival_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (guild_id, rival_id)
                );
                CREATE TABLE IF NOT EXISTS guild_wars (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    challenger_id INTEGER NOT NULL,
                    defender_id INTEGER NOT NULL,
                    days INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',  -- pending | active | finished | declined | cancelled
                    created_by TEXT NOT NULL,
                    created_by_name TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    starts_at TEXT,
                    ends_at TEXT,
                    challenger_wins INTEGER,
                    defender_wins INTEGER,
                    winner_id INTEGER                       -- NULL on a draw
                );
                CREATE INDEX IF NOT EXISTS idx_guild_wars_c ON guild_wars (challenger_id, status);
                CREATE INDEX IF NOT EXISTS idx_guild_wars_d ON guild_wars (defender_id, status);
                -- Who fights for each side: the rosters when the war starts
                CREATE TABLE IF NOT EXISTS guild_war_members (
                    war_id INTEGER NOT NULL,
                    guild_id INTEGER NOT NULL,
                    user_id TEXT NOT NULL,
                    PRIMARY KEY (war_id, user_id)
                );
                -- Weekly bounty bosses this guild helped slay (services/guild_boss.py)
                CREATE TABLE IF NOT EXISTS guild_boss_kills (
                    guild_id INTEGER NOT NULL,
                    boss_id INTEGER NOT NULL,
                    top_damage INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (guild_id, boss_id)
                );
                CREATE TABLE IF NOT EXISTS guild_achievements (
                    guild_id INTEGER NOT NULL,
                    key TEXT NOT NULL,
                    earned_at TEXT NOT NULL,
                    PRIMARY KEY (guild_id, key)
                );
            """)
            columns = {r[1] for r in conn.execute("PRAGMA table_info(guilds)")}
            if "discord_role_id" not in columns:  # the guild's Discord role (services/guild_roles.py)
                conn.execute("ALTER TABLE guilds ADD COLUMN discord_role_id TEXT")
            member_cols = {r[1] for r in conn.execute("PRAGMA table_info(guild_members)")}
            if "is_main" not in member_cols:  # the guild whose tag shows beside the player's name
                conn.execute("ALTER TABLE guild_members ADD COLUMN is_main INTEGER NOT NULL DEFAULT 0")
            if "identity_avatar" not in member_cols:  # the Avatar a member stands for; one member per Avatar
                conn.execute("ALTER TABLE guild_members ADD COLUMN identity_avatar TEXT")
            conn.commit()
            _ready_paths.add(self.db_path)
        return conn

    # ------------------------------------------------------------------
    # Guilds

    def get(self, guild_id: int, include_disbanded: bool = False) -> dict | None:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM guilds WHERE id = ?", (int(guild_id),)).fetchone()
        finally:
            conn.close()
        if row is None or (row["status"] != "active" and not include_disbanded):
            return None
        return dict(row)

    def list_active(self) -> list[dict]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """SELECT g.*, (SELECT COUNT(*) FROM guild_members m WHERE m.guild_id = g.id) AS member_count
                   FROM guilds g WHERE g.status = 'active' ORDER BY g.created_at"""
            ).fetchall()
        finally:
            conn.close()
        return [dict(r) for r in rows]

    def _name_taken(self, conn, name: str, tag: str, skip_id: int | None = None) -> str | None:
        row = conn.execute(
            """SELECT name, tag FROM guilds WHERE status = 'active' AND id != ?
               AND (LOWER(name) = LOWER(?) OR UPPER(tag) = UPPER(?))""",
            (skip_id or 0, name, tag),
        ).fetchone()
        if row is None:
            return None
        if row["name"].lower() == name.lower():
            return "Another guild already has that name."
        return "Another guild already has that tag."

    def guild_count_for(self, user_id: str, conn=None) -> int:
        own = conn is None
        conn = conn or self._connect()
        try:
            return conn.execute(
                """SELECT COUNT(*) FROM guild_members m JOIN guilds g ON g.id = m.guild_id
                   WHERE m.user_id = ? AND g.status = 'active'""",
                (str(user_id),),
            ).fetchone()[0]
        finally:
            if own:
                conn.close()

    def create(self, user_id: str, display_name: str, name, tag, description="", identity_avatar=None) -> dict:
        name, tag, description = clean_name(name), clean_tag(tag), clean_description(description)
        now = _now()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if self.guild_count_for(user_id, conn) >= MAX_GUILDS_PER_PLAYER:
                raise GuildError(f"You're already in {MAX_GUILDS_PER_PLAYER} guilds, the most you can be in. "
                                 "Leave one first.")
            taken = self._name_taken(conn, name, tag)
            if taken:
                raise GuildError(taken)
            cur = conn.execute(
                """INSERT INTO guilds (name, tag, description, leader_id, created_by, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (name, tag, description, str(user_id), str(user_id), now, now),
            )
            guild_id = cur.lastrowid
            conn.execute(
                """INSERT INTO guild_members (guild_id, user_id, display_name, role, joined_at, identity_avatar)
                   VALUES (?, ?, ?, 'leader', ?, ?)""",
                (guild_id, str(user_id), display_name, now, (str(identity_avatar).strip() or None) if identity_avatar else None),
            )
            self._log(conn, guild_id, user_id, display_name, "create", f"{name} [{tag}]")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return self.get(guild_id)

    def update(self, guild_id: int, actor_id: str, actor_name: str, *, name=None, tag=None,
               description=None) -> dict:
        guild = self.get(guild_id)
        if guild is None:
            raise GuildError("Guild not found.")
        new_name = clean_name(name) if name is not None else guild["name"]
        new_tag = clean_tag(tag) if tag is not None else guild["tag"]
        new_desc = clean_description(description) if description is not None else guild["description"]
        conn = self._connect()
        try:
            taken = self._name_taken(conn, new_name, new_tag, skip_id=guild["id"])
            if taken:
                raise GuildError(taken)
            conn.execute(
                "UPDATE guilds SET name = ?, tag = ?, description = ?, updated_at = ? WHERE id = ?",
                (new_name, new_tag, new_desc, _now(), guild["id"]),
            )
            changed = [k for k, old, new in (("name", guild["name"], new_name), ("tag", guild["tag"], new_tag),
                                             ("description", guild["description"], new_desc)) if old != new]
            if changed:
                self._log(conn, guild["id"], actor_id, actor_name, "edit", ", ".join(changed))
            conn.commit()
        finally:
            conn.close()
        return self.get(guild_id)

    # ------------------------------------------------------------------
    # Identity Avatars: each member stands for one Avatar (they don't have to
    # play it), and no two members of a guild can pick the same one.

    @staticmethod
    def _avatar_taken(conn, guild_id: int, avatar: str, skip_user: str | None = None) -> str | None:
        row = conn.execute(
            """SELECT display_name FROM guild_members WHERE guild_id = ? AND user_id != ?
               AND identity_avatar = ? COLLATE NOCASE""",
            (int(guild_id), str(skip_user or ""), avatar),
        ).fetchone()
        return row[0] if row else None

    def set_identity_avatar(self, guild_id: int, user_id: str, avatar: str | None, actor_name: str = "") -> None:
        """Pick (or clear, with None) a member's identity Avatar."""
        avatar = (str(avatar).strip() or None) if avatar is not None else None
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM guild_members WHERE guild_id = ? AND user_id = ?",
                            (int(guild_id), str(user_id))).fetchone() is None:
                raise GuildError("You're not in this guild.")
            if avatar:
                holder = self._avatar_taken(conn, guild_id, avatar, skip_user=user_id)
                if holder:
                    raise GuildError(f"{holder} already stands for {avatar} in this guild. Pick another Avatar.")
            conn.execute("UPDATE guild_members SET identity_avatar = ? WHERE guild_id = ? AND user_id = ?",
                         (avatar, int(guild_id), str(user_id)))
            self._log(conn, guild_id, user_id, actor_name, "avatar", avatar or "")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def taken_avatars(self, guild_id: int) -> dict:
        """{avatar: display name} already picked in this guild."""
        conn = self._connect()
        try:
            rows = conn.execute("SELECT identity_avatar, display_name FROM guild_members "
                                "WHERE guild_id = ? AND identity_avatar IS NOT NULL", (int(guild_id),)).fetchall()
        finally:
            conn.close()
        return {r[0]: r[1] for r in rows}

    # ------------------------------------------------------------------
    # Main guild: the one tag shown beside a player's name (leaderboards,
    # profile). The player picks it; otherwise the guild they joined first.

    def set_main_guild(self, user_id: str, guild_id: int) -> None:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM guild_members WHERE guild_id = ? AND user_id = ?",
                            (int(guild_id), str(user_id))).fetchone() is None:
                raise GuildError("You're not in this guild.")
            conn.execute("UPDATE guild_members SET is_main = (guild_id = ?) WHERE user_id = ?",
                         (int(guild_id), str(user_id)))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def main_guilds(self) -> dict:
        """{user_id: {id, name, tag}} for every player in an active guild."""
        conn = self._connect()
        try:
            rows = conn.execute(
                """SELECT m.user_id, g.id, g.name, g.tag FROM guild_members m JOIN guilds g ON g.id = m.guild_id
                   WHERE g.status = 'active' ORDER BY m.user_id, m.is_main DESC, m.joined_at"""
            ).fetchall()
        finally:
            conn.close()
        out = {}
        for r in rows:
            out.setdefault(r["user_id"], {"id": r["id"], "name": r["name"], "tag": r["tag"]})
        return out

    # ------------------------------------------------------------------
    # Rivals

    def rivals(self, guild_id: int) -> list[dict]:
        """Guilds this guild picked as rivals (active ones only)."""
        conn = self._connect()
        try:
            rows = conn.execute(
                """SELECT g.* FROM guild_rivals r JOIN guilds g ON g.id = r.rival_id
                   WHERE r.guild_id = ? AND g.status = 'active' ORDER BY r.created_at""",
                (int(guild_id),),
            ).fetchall()
        finally:
            conn.close()
        return [dict(r) for r in rows]

    def rivaled_by(self, guild_id: int) -> list[dict]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """SELECT g.* FROM guild_rivals r JOIN guilds g ON g.id = r.guild_id
                   WHERE r.rival_id = ? AND g.status = 'active' ORDER BY r.created_at""",
                (int(guild_id),),
            ).fetchall()
        finally:
            conn.close()
        return [dict(r) for r in rows]

    def add_rival(self, guild_id: int, rival_id: int, actor_id: str, actor_name: str) -> None:
        if int(guild_id) == int(rival_id):
            raise GuildError("A guild can't be its own rival.")
        if self.get(rival_id) is None:
            raise GuildError("That guild doesn't exist.")
        conn = self._connect()
        try:
            count = conn.execute("SELECT COUNT(*) FROM guild_rivals r JOIN guilds g ON g.id = r.rival_id "
                                 "WHERE r.guild_id = ? AND g.status = 'active'", (int(guild_id),)).fetchone()[0]
            if count >= MAX_RIVALS:
                raise GuildError(f"You can pick up to {MAX_RIVALS} rivals. Drop one first.")
            cur = conn.execute("INSERT OR IGNORE INTO guild_rivals (guild_id, rival_id, created_at) VALUES (?, ?, ?)",
                               (int(guild_id), int(rival_id), _now()))
            if not cur.rowcount:
                raise GuildError("They're already a rival.")
            self._log(conn, guild_id, actor_id, actor_name, "rival_add", str(rival_id))
            conn.commit()
        finally:
            conn.close()

    def remove_rival(self, guild_id: int, rival_id: int, actor_id: str, actor_name: str) -> bool:
        conn = self._connect()
        try:
            cur = conn.execute("DELETE FROM guild_rivals WHERE guild_id = ? AND rival_id = ?", (int(guild_id), int(rival_id)))
            if cur.rowcount:
                self._log(conn, guild_id, actor_id, actor_name, "rival_remove", str(rival_id))
            conn.commit()
            return bool(cur.rowcount)
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Guild wars: one guild challenges another; once accepted, every Ranked
    # game between the two rosters until it ends scores for its side.

    def get_war(self, war_id: int) -> dict | None:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM guild_wars WHERE id = ?", (int(war_id),)).fetchone()
        finally:
            conn.close()
        return dict(row) if row else None

    def wars_for(self, guild_id: int, statuses=("pending", "active", "finished"), limit: int = 20) -> list[dict]:
        conn = self._connect()
        try:
            marks = ",".join("?" * len(statuses))
            rows = conn.execute(
                f"""SELECT * FROM guild_wars WHERE (challenger_id = ? OR defender_id = ?) AND status IN ({marks})
                    ORDER BY CASE status WHEN 'active' THEN 0 WHEN 'pending' THEN 1 ELSE 2 END, id DESC LIMIT ?""",
                (int(guild_id), int(guild_id), *statuses, int(limit)),
            ).fetchall()
        finally:
            conn.close()
        return [dict(r) for r in rows]

    def wars_ended_unscored(self) -> list[dict]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM guild_wars WHERE status = 'active' AND ends_at <= ?", (_now(),)).fetchall()
        finally:
            conn.close()
        return [dict(r) for r in rows]

    def declare_war(self, challenger_id: int, defender_id: int, days: int, actor_id: str, actor_name: str) -> dict:
        if days not in WAR_DAYS:
            raise GuildError("Pick how long the war lasts: 3, 7 or 14 days.")
        if int(challenger_id) == int(defender_id):
            raise GuildError("A guild can't fight itself.")
        if self.get(defender_id) is None:
            raise GuildError("That guild doesn't exist.")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            busy = conn.execute(
                """SELECT challenger_id, defender_id, status FROM guild_wars WHERE status IN ('pending', 'active')
                   AND (challenger_id IN (?, ?) OR defender_id IN (?, ?))""",
                (challenger_id, defender_id, challenger_id, defender_id),
            ).fetchall()
            for w in busy:
                pair = {w["challenger_id"], w["defender_id"]}
                if pair == {int(challenger_id), int(defender_id)}:
                    raise GuildError("These guilds already have a war waiting or running.")
                if w["status"] == "active":
                    who = "Your guild is" if int(challenger_id) in pair else "They're"
                    raise GuildError(f"{who} already in a war. Wait until it ends.")
            cur = conn.execute(
                """INSERT INTO guild_wars (challenger_id, defender_id, days, created_by, created_by_name, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (int(challenger_id), int(defender_id), int(days), str(actor_id), actor_name, _now()),
            )
            self._log(conn, challenger_id, actor_id, actor_name, "war_declare", str(defender_id))
            conn.commit()
            war_id = cur.lastrowid
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return self.get_war(war_id)

    def answer_war(self, war_id: int, guild_id: int, accept: bool, actor_id: str, actor_name: str) -> dict:
        """The defender accepts (war starts now, rosters locked) or declines."""
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            war = conn.execute("SELECT * FROM guild_wars WHERE id = ?", (int(war_id),)).fetchone()
            if war is None or war["defender_id"] != int(guild_id):
                raise GuildError("War not found.")
            if war["status"] != "pending":
                raise GuildError(f"This war is already {war['status']}.")
            if accept:
                active = conn.execute(
                    """SELECT 1 FROM guild_wars WHERE status = 'active'
                       AND (challenger_id IN (?, ?) OR defender_id IN (?, ?))""",
                    (war["challenger_id"], war["defender_id"], war["challenger_id"], war["defender_id"]),
                ).fetchone()
                if active:
                    raise GuildError("One of the guilds is already in a war. Accept after it ends.")
                start = datetime.now(timezone.utc)
                end = start + timedelta(days=war["days"])
                conn.execute("UPDATE guild_wars SET status = 'active', starts_at = ?, ends_at = ? WHERE id = ?",
                             (start.strftime("%Y-%m-%d %H:%M:%S"), end.strftime("%Y-%m-%d %H:%M:%S"), int(war_id)))
                rosters = {}
                for gid in (war["challenger_id"], war["defender_id"]):
                    rosters[gid] = {r[0] for r in conn.execute(
                        "SELECT user_id FROM guild_members WHERE guild_id = ?", (gid,))}
                both = rosters[war["challenger_id"]] & rosters[war["defender_id"]]
                for gid, ids in rosters.items():
                    for uid in ids - both:  # players in both guilds sit the war out
                        conn.execute("INSERT OR IGNORE INTO guild_war_members (war_id, guild_id, user_id) VALUES (?, ?, ?)",
                                     (int(war_id), gid, uid))
            else:
                conn.execute("UPDATE guild_wars SET status = 'declined' WHERE id = ?", (int(war_id),))
            self._log(conn, guild_id, actor_id, actor_name, "war_accept" if accept else "war_decline",
                      str(war["challenger_id"]))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return self.get_war(war_id)

    def cancel_war(self, war_id: int, guild_id: int, actor_id: str, actor_name: str) -> bool:
        """The challenger takes back a war that hasn't been accepted yet."""
        conn = self._connect()
        try:
            cur = conn.execute(
                "UPDATE guild_wars SET status = 'cancelled' WHERE id = ? AND challenger_id = ? AND status = 'pending'",
                (int(war_id), int(guild_id)),
            )
            if cur.rowcount:
                self._log(conn, guild_id, actor_id, actor_name, "war_cancel", str(war_id))
            conn.commit()
            return bool(cur.rowcount)
        finally:
            conn.close()

    def war_rosters(self, war_id: int) -> dict:
        """{guild_id: [user ids]} locked when the war started."""
        conn = self._connect()
        try:
            rows = conn.execute("SELECT guild_id, user_id FROM guild_war_members WHERE war_id = ?", (int(war_id),)).fetchall()
        finally:
            conn.close()
        out: dict = {}
        for r in rows:
            out.setdefault(r["guild_id"], []).append(r["user_id"])
        return out

    def finish_war(self, war_id: int, challenger_wins: int, defender_wins: int) -> dict | None:
        """Save the final score once (None when it was already finished)."""
        conn = self._connect()
        try:
            war = conn.execute("SELECT * FROM guild_wars WHERE id = ?", (int(war_id),)).fetchone()
            if war is None or war["status"] != "active":
                return None
            winner = (war["challenger_id"] if challenger_wins > defender_wins
                      else war["defender_id"] if defender_wins > challenger_wins else None)
            conn.execute(
                """UPDATE guild_wars SET status = 'finished', challenger_wins = ?, defender_wins = ?, winner_id = ?
                   WHERE id = ? AND status = 'active'""",
                (int(challenger_wins), int(defender_wins), winner, int(war_id)),
            )
            for gid in (war["challenger_id"], war["defender_id"]):
                result = "draw" if winner is None else ("won" if winner == gid else "lost")
                self._log(conn, gid, "system", "Summit", "war_end", f"{result} {challenger_wins}-{defender_wins}")
            conn.commit()
        finally:
            conn.close()
        return self.get_war(war_id)

    def war_record(self, guild_id: int) -> dict:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT winner_id FROM guild_wars WHERE status = 'finished' AND (challenger_id = ? OR defender_id = ?)",
                (int(guild_id), int(guild_id)),
            ).fetchall()
        finally:
            conn.close()
        won = sum(1 for r in rows if r["winner_id"] == int(guild_id))
        drawn = sum(1 for r in rows if r["winner_id"] is None)
        return {"won": won, "lost": len(rows) - won - drawn, "drawn": drawn}

    def add_boss_kill(self, guild_id: int, boss_id: int, top_damage: bool = False) -> None:
        conn = self._connect()
        try:
            conn.execute("INSERT OR IGNORE INTO guild_boss_kills (guild_id, boss_id, top_damage) VALUES (?, ?, ?)",
                         (int(guild_id), int(boss_id), int(bool(top_damage))))
            self._log(conn, guild_id, "system", "Summit", "boss_slain", str(boss_id))
            conn.commit()
        finally:
            conn.close()

    def achievements(self, guild_id: int) -> dict:
        """{key: earned_at} of the guild's saved achievements."""
        conn = self._connect()
        try:
            rows = conn.execute("SELECT key, earned_at FROM guild_achievements WHERE guild_id = ?",
                                (int(guild_id),)).fetchall()
        finally:
            conn.close()
        return {r["key"]: r["earned_at"] for r in rows}

    def award_achievement(self, guild_id: int, key: str) -> str:
        now = _now()
        conn = self._connect()
        try:
            cur = conn.execute("INSERT OR IGNORE INTO guild_achievements (guild_id, key, earned_at) VALUES (?, ?, ?)",
                               (int(guild_id), key, now))
            if cur.rowcount:
                self._log(conn, guild_id, "system", "Summit", "achievement", key)
            conn.commit()
            row = conn.execute("SELECT earned_at FROM guild_achievements WHERE guild_id = ? AND key = ?",
                               (int(guild_id), key)).fetchone()
        finally:
            conn.close()
        return row["earned_at"] if row else now

    def set_discord_role(self, guild_id: int, role_id: str | None) -> None:
        conn = self._connect()
        try:
            conn.execute("UPDATE guilds SET discord_role_id = ? WHERE id = ?", (role_id, int(guild_id)))
            conn.commit()
        finally:
            conn.close()

    def disband(self, guild_id: int, actor_id: str, actor_name: str, reason: str = "") -> bool:
        conn = self._connect()
        try:
            cur = conn.execute(
                """UPDATE guilds SET status = 'disbanded', disbanded_at = ?, disbanded_by = ?, disband_reason = ?
                   WHERE id = ? AND status = 'active'""",
                (_now(), str(actor_id), reason[:500], int(guild_id)),
            )
            if cur.rowcount:
                # Members are free again: a disbanded guild no longer counts toward the limit
                conn.execute("DELETE FROM guild_members WHERE guild_id = ?", (int(guild_id),))
                conn.execute("UPDATE guild_invites SET revoked_at = ? WHERE guild_id = ? AND revoked_at IS NULL",
                             (_now(), int(guild_id)))
                conn.execute("UPDATE guild_media SET status = 'removed' WHERE guild_id = ? AND status = 'pending'",
                             (int(guild_id),))
                conn.execute("UPDATE guild_wars SET status = 'cancelled' WHERE status = 'pending' "
                             "AND (challenger_id = ? OR defender_id = ?)", (int(guild_id), int(guild_id)))
                conn.execute("DELETE FROM guild_rivals WHERE guild_id = ? OR rival_id = ?", (int(guild_id), int(guild_id)))
                self._log(conn, guild_id, actor_id, actor_name, "disband", reason[:500])
            conn.commit()
            return bool(cur.rowcount)
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Members

    def members(self, guild_id: int) -> list[dict]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """SELECT * FROM guild_members WHERE guild_id = ?
                   ORDER BY CASE role WHEN 'leader' THEN 0 WHEN 'officer' THEN 1 ELSE 2 END, joined_at""",
                (int(guild_id),),
            ).fetchall()
        finally:
            conn.close()
        return [dict(r) for r in rows]

    def all_members(self) -> list[dict]:
        """Every member of every active guild (for the guild list stats)."""
        conn = self._connect()
        try:
            rows = conn.execute(
                """SELECT m.* FROM guild_members m JOIN guilds g ON g.id = m.guild_id
                   WHERE g.status = 'active'"""
            ).fetchall()
        finally:
            conn.close()
        return [dict(r) for r in rows]

    def member(self, guild_id: int, user_id: str) -> dict | None:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM guild_members WHERE guild_id = ? AND user_id = ?",
                               (int(guild_id), str(user_id))).fetchone()
        finally:
            conn.close()
        return dict(row) if row else None

    def guilds_for(self, user_id: str) -> list[dict]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """SELECT g.*, m.role, m.joined_at, m.is_main,
                          (SELECT COUNT(*) FROM guild_members x WHERE x.guild_id = g.id) AS member_count
                   FROM guild_members m JOIN guilds g ON g.id = m.guild_id
                   WHERE m.user_id = ? AND g.status = 'active' ORDER BY m.is_main DESC, m.joined_at""",
                (str(user_id),),
            ).fetchall()
        finally:
            conn.close()
        return [dict(r) for r in rows]

    def set_role(self, guild_id: int, user_id: str, role: str, actor_id: str, actor_name: str) -> None:
        if role not in ("officer", "member"):
            raise GuildError("Role must be officer or member.")
        conn = self._connect()
        try:
            cur = conn.execute(
                "UPDATE guild_members SET role = ? WHERE guild_id = ? AND user_id = ? AND role != 'leader'",
                (role, int(guild_id), str(user_id)),
            )
            if not cur.rowcount:
                raise GuildError("That player isn't a member you can change.")
            self._log(conn, guild_id, actor_id, actor_name, "promote" if role == "officer" else "demote", str(user_id))
            conn.commit()
        finally:
            conn.close()

    def transfer_leader(self, guild_id: int, new_leader_id: str, actor_id: str, actor_name: str) -> None:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            target = conn.execute("SELECT role FROM guild_members WHERE guild_id = ? AND user_id = ?",
                                  (int(guild_id), str(new_leader_id))).fetchone()
            if target is None:
                raise GuildError("The new leader has to be in the guild.")
            if target["role"] == "leader":
                raise GuildError("They're already the leader.")
            conn.execute("UPDATE guild_members SET role = 'officer' WHERE guild_id = ? AND role = 'leader'",
                         (int(guild_id),))
            conn.execute("UPDATE guild_members SET role = 'leader' WHERE guild_id = ? AND user_id = ?",
                         (int(guild_id), str(new_leader_id)))
            conn.execute("UPDATE guilds SET leader_id = ?, updated_at = ? WHERE id = ?",
                         (str(new_leader_id), _now(), int(guild_id)))
            self._log(conn, guild_id, actor_id, actor_name, "transfer_leader", str(new_leader_id))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def remove_member(self, guild_id: int, user_id: str, actor_id: str, actor_name: str,
                      action: str = "kick") -> bool:
        conn = self._connect()
        try:
            cur = conn.execute(
                "DELETE FROM guild_members WHERE guild_id = ? AND user_id = ? AND role != 'leader'",
                (int(guild_id), str(user_id)),
            )
            if cur.rowcount:
                self._log(conn, guild_id, actor_id, actor_name, action, str(user_id))
            conn.commit()
            return bool(cur.rowcount)
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Invites

    def create_invite(self, guild_id: int, actor_id: str, actor_name: str, days: int = 7,
                      max_uses: int | None = None) -> dict:
        if days not in INVITE_DAYS:
            raise GuildError("Pick how long the link works: 1, 7 or 30 days, or never ends.")
        if max_uses is not None and not (1 <= int(max_uses) <= MAX_MEMBERS):
            raise GuildError(f"Uses must be between 1 and {MAX_MEMBERS}.")
        code = secrets.token_urlsafe(9)
        now = datetime.now(timezone.utc)
        expires = (now + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S") if days else None
        conn = self._connect()
        try:
            conn.execute(
                """INSERT INTO guild_invites (code, guild_id, created_by, created_by_name, created_at, expires_at, max_uses)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (code, int(guild_id), str(actor_id), actor_name, now.strftime("%Y-%m-%d %H:%M:%S"), expires,
                 int(max_uses) if max_uses else None),
            )
            self._log(conn, guild_id, actor_id, actor_name, "invite_create", code)
            conn.commit()
        finally:
            conn.close()
        return self.get_invite(code)

    def get_invite(self, code: str) -> dict | None:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM guild_invites WHERE code = ?", (str(code),)).fetchone()
        finally:
            conn.close()
        return dict(row) if row else None

    @staticmethod
    def invite_problem(invite: dict | None) -> str | None:
        """Why an invite link can't be used, or None when it works."""
        if invite is None:
            return "This invite link doesn't exist."
        if invite["revoked_at"]:
            return "This invite link was turned off."
        if invite["expires_at"] and invite["expires_at"] <= _now():
            return "This invite link has expired. Ask the guild for a new one."
        if invite["max_uses"] and invite["uses"] >= invite["max_uses"]:
            return "This invite link has been used up. Ask the guild for a new one."
        return None

    def invites(self, guild_id: int) -> list[dict]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM guild_invites WHERE guild_id = ? AND revoked_at IS NULL ORDER BY created_at DESC",
                (int(guild_id),),
            ).fetchall()
        finally:
            conn.close()
        return [{**dict(r), "problem": self.invite_problem(dict(r))} for r in rows]

    def revoke_invite(self, guild_id: int, code: str, actor_id: str, actor_name: str) -> bool:
        conn = self._connect()
        try:
            cur = conn.execute(
                "UPDATE guild_invites SET revoked_at = ? WHERE code = ? AND guild_id = ? AND revoked_at IS NULL",
                (_now(), str(code), int(guild_id)),
            )
            if cur.rowcount:
                self._log(conn, guild_id, actor_id, actor_name, "invite_revoke", code)
            conn.commit()
            return bool(cur.rowcount)
        finally:
            conn.close()

    def join(self, code: str, user_id: str, display_name: str, identity_avatar=None) -> dict:
        """Join a guild with an invite link; returns the guild."""
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM guild_invites WHERE code = ?", (str(code),)).fetchone()
            invite = dict(row) if row else None
            problem = self.invite_problem(invite)
            if problem:
                raise GuildError(problem)
            guild = conn.execute("SELECT * FROM guilds WHERE id = ? AND status = 'active'",
                                 (invite["guild_id"],)).fetchone()
            if guild is None:
                raise GuildError("That guild doesn't exist anymore.")
            if conn.execute("SELECT 1 FROM guild_members WHERE guild_id = ? AND user_id = ?",
                            (guild["id"], str(user_id))).fetchone():
                raise GuildError("You're already in this guild.")
            if self.guild_count_for(user_id, conn) >= MAX_GUILDS_PER_PLAYER:
                raise GuildError(f"You're already in {MAX_GUILDS_PER_PLAYER} guilds, the most you can be in. "
                                 "Leave one first.")
            size = conn.execute("SELECT COUNT(*) FROM guild_members WHERE guild_id = ?", (guild["id"],)).fetchone()[0]
            if size >= MAX_MEMBERS:
                raise GuildError(f"This guild is full ({MAX_MEMBERS} members).")
            avatar = (str(identity_avatar).strip() or None) if identity_avatar else None
            if avatar:
                holder = self._avatar_taken(conn, guild["id"], avatar)
                if holder:
                    raise GuildError(f"{holder} already stands for {avatar} in this guild. Pick another Avatar.")
            conn.execute(
                """INSERT INTO guild_members (guild_id, user_id, display_name, role, joined_at, invite_code, identity_avatar)
                   VALUES (?, ?, ?, 'member', ?, ?, ?)""",
                (guild["id"], str(user_id), display_name, _now(), invite["code"], avatar),
            )
            conn.execute("UPDATE guild_invites SET uses = uses + 1 WHERE code = ?", (invite["code"],))
            self._log(conn, guild["id"], user_id, display_name, "join", invite["code"])
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return self.get(guild["id"])

    # ------------------------------------------------------------------
    # Media (emblem, banner, video) and moderation

    def add_media(self, guild_id: int, kind: str, value: str, actor_id: str, actor_name: str) -> dict:
        if kind not in MEDIA_KINDS:
            raise GuildError("Unknown media kind.")
        conn = self._connect()
        try:
            # A newer upload replaces one still waiting, so the queue holds one per kind
            old = conn.execute(
                "SELECT value FROM guild_media WHERE guild_id = ? AND kind = ? AND status = 'pending'",
                (int(guild_id), kind),
            ).fetchall()
            conn.execute(
                "UPDATE guild_media SET status = 'replaced' WHERE guild_id = ? AND kind = ? AND status = 'pending'",
                (int(guild_id), kind),
            )
            cur = conn.execute(
                """INSERT INTO guild_media (guild_id, kind, value, submitted_by, submitted_by_name, submitted_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (int(guild_id), kind, value, str(actor_id), actor_name, _now()),
            )
            self._log(conn, guild_id, actor_id, actor_name, f"{kind}_submit", "")
            conn.commit()
            media_id = cur.lastrowid
        finally:
            conn.close()
        media = self.get_media(media_id)
        media["superseded"] = [r["value"] for r in old]
        return media

    def get_media(self, media_id: int) -> dict | None:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM guild_media WHERE id = ?", (int(media_id),)).fetchone()
        finally:
            conn.close()
        return dict(row) if row else None

    def media_state(self, guild_id: int) -> dict:
        """{kind: {"approved": row|None, "pending": row|None, "rejected": row|None}}.

        rejected is the newest rejection, only when nothing newer was sent since.
        """
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM guild_media WHERE guild_id = ? ORDER BY id DESC", (int(guild_id),)
            ).fetchall()
        finally:
            conn.close()
        state = {k: {"approved": None, "pending": None, "rejected": None} for k in MEDIA_KINDS}
        newest_seen: set[str] = set()
        for r in rows:
            r = dict(r)
            slot = state.get(r["kind"])
            if slot is None:
                continue
            if r["status"] == "approved" and slot["approved"] is None:
                slot["approved"] = r
            elif r["status"] == "pending" and slot["pending"] is None:
                slot["pending"] = r
            elif r["status"] == "rejected" and r["kind"] not in newest_seen:
                slot["rejected"] = r
            newest_seen.add(r["kind"])
        return state

    def approved_media(self, guild_ids) -> dict:
        """{guild_id: {kind: value}} of the live (approved) media."""
        ids = [int(i) for i in guild_ids]
        if not ids:
            return {}
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""SELECT guild_id, kind, value FROM guild_media WHERE status = 'approved'
                    AND guild_id IN ({','.join('?' * len(ids))}) ORDER BY id""",
                ids,
            ).fetchall()
        finally:
            conn.close()
        out: dict = {}
        for r in rows:
            out.setdefault(r["guild_id"], {})[r["kind"]] = r["value"]  # newest wins
        return out

    def pending_media(self) -> list[dict]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """SELECT m.*, g.name AS guild_name, g.tag AS guild_tag FROM guild_media m
                   JOIN guilds g ON g.id = m.guild_id
                   WHERE m.status = 'pending' AND g.status = 'active' ORDER BY m.submitted_at"""
            ).fetchall()
        finally:
            conn.close()
        return [dict(r) for r in rows]

    def reviewed_media(self, limit: int = 30) -> list[dict]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """SELECT m.*, g.name AS guild_name, g.tag AS guild_tag FROM guild_media m
                   JOIN guilds g ON g.id = m.guild_id
                   WHERE m.status IN ('approved', 'rejected', 'removed') AND m.reviewed_at IS NOT NULL
                   ORDER BY m.reviewed_at DESC LIMIT ?""",
                (int(limit),),
            ).fetchall()
        finally:
            conn.close()
        return [dict(r) for r in rows]

    def pending_count(self) -> int:
        conn = self._connect()
        try:
            return conn.execute(
                """SELECT COUNT(*) FROM guild_media m JOIN guilds g ON g.id = m.guild_id
                   WHERE m.status = 'pending' AND g.status = 'active'"""
            ).fetchone()[0]
        finally:
            conn.close()

    def review_media(self, media_id: int, approve: bool, actor_id: str, actor_name: str,
                     reason: str = "") -> tuple[dict, dict | None]:
        """Approve or reject a pending item. Returns (item, previously approved item or None)."""
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM guild_media WHERE id = ?", (int(media_id),)).fetchone()
            if row is None:
                raise GuildError("Not found.")
            if row["status"] != "pending":
                raise GuildError(f"This was already {row['status']}.")
            previous = None
            if approve:
                prev = conn.execute(
                    """SELECT * FROM guild_media WHERE guild_id = ? AND kind = ? AND status = 'approved'
                       ORDER BY id DESC LIMIT 1""",
                    (row["guild_id"], row["kind"]),
                ).fetchone()
                previous = dict(prev) if prev else None
                conn.execute(
                    "UPDATE guild_media SET status = 'replaced' WHERE guild_id = ? AND kind = ? AND status = 'approved'",
                    (row["guild_id"], row["kind"]),
                )
            conn.execute(
                """UPDATE guild_media SET status = ?, reviewed_by = ?, reviewed_by_name = ?, reviewed_at = ?, reason = ?
                   WHERE id = ?""",
                ("approved" if approve else "rejected", str(actor_id), actor_name, _now(), reason[:500], int(media_id)),
            )
            self._log(conn, row["guild_id"], actor_id, actor_name,
                      f"{row['kind']}_{'approve' if approve else 'reject'}", reason[:500])
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return self.get_media(media_id), previous

    def remove_media(self, guild_id: int, kind: str, actor_id: str, actor_name: str, reason: str = "") -> dict | None:
        """Take down the live emblem/banner/video (leader clearing it, or a moderator)."""
        conn = self._connect()
        try:
            row = conn.execute(
                """SELECT * FROM guild_media WHERE guild_id = ? AND kind = ? AND status = 'approved'
                   ORDER BY id DESC LIMIT 1""",
                (int(guild_id), kind),
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                """UPDATE guild_media SET status = 'removed', reviewed_by = ?, reviewed_by_name = ?,
                   reviewed_at = ?, reason = ? WHERE guild_id = ? AND kind = ? AND status = 'approved'""",
                (str(actor_id), actor_name, _now(), reason[:500], int(guild_id), kind),
            )
            self._log(conn, guild_id, actor_id, actor_name, f"{kind}_remove", reason[:500])
            conn.commit()
            return dict(row)
        finally:
            conn.close()

    # ------------------------------------------------------------------

    def _log(self, conn, guild_id, actor_id, actor_name, action, details=""):
        conn.execute(
            "INSERT INTO guild_log (guild_id, actor_id, actor_name, action, details, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (int(guild_id), str(actor_id), actor_name or "", action, details or "", _now()),
        )

    def changes_after(self, after_id: int, limit: int = 200) -> list[dict]:
        """Log entries of every guild after after_id, oldest first (partner sync)."""
        conn = self._connect()
        try:
            rows = conn.execute(
                """SELECT l.*, g.leader_id FROM guild_log l LEFT JOIN guilds g ON g.id = l.guild_id
                   WHERE l.id > ? ORDER BY l.id LIMIT ?""",
                (int(after_id), int(limit)),
            ).fetchall()
        finally:
            conn.close()
        return [dict(r) for r in rows]

    def last_log_id(self) -> int:
        conn = self._connect()
        try:
            return conn.execute("SELECT COALESCE(MAX(id), 0) FROM guild_log").fetchone()[0]
        finally:
            conn.close()

    def log(self, guild_id: int, limit: int = 50) -> list[dict]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM guild_log WHERE guild_id = ? ORDER BY id DESC LIMIT ?",
                                (int(guild_id), int(limit))).fetchall()
        finally:
            conn.close()
        return [dict(r) for r in rows]
