"""The weekly bounty: one boss Avatar that every guild fights together.

Each week (Monday 00:00 to the next Monday, Eastern) a boss Avatar appears
with 2,000 hit points. Every game against a player on that Avatar chips
damage off it:

* PSO / Four Cores can send the exact life the boss-Avatar player's Avatar
  lost in the game (``avatar_damage_taken`` on that player's entry in the
  result report). That number is used when we have it.
* Any other recorded game against the boss Avatar counts as 20 (a full
  Avatar's life) when the boss-Avatar player lost, 0 when they won.

Damage is credited to the player who faced the boss Avatar and to that
player's main guild (the [TAG] beside their name). When the community's
total reaches the boss's hit points the boss is slain: every guild that hit
it earns Bounty Hunters, and the top-damage guild earns Bounty Slayers.

Everything here reads saved records; nothing calls PSO.
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import webapp_config
from utils.deck_sql import avatar_name
from utils.match_tables import live_matches

logger = logging.getLogger(__name__)

EASTERN = ZoneInfo("America/New_York")
DEFAULT_HP = 2000
FULL_LIFE = 20
MAX_DAMAGE_PER_GAME = 40  # an Avatar can't lose more than this in one game, whatever is sent
PICK_DAYS = 14
PICK_MIN_GAMES = 20
_ready: set[str] = set()


def _db() -> sqlite3.Connection:
    path = str(webapp_config.GUILDS_DB_PATH)
    conn = sqlite3.connect(path, timeout=5)
    conn.row_factory = sqlite3.Row
    if path not in _ready:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS guild_bosses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                week_start TEXT NOT NULL UNIQUE,   -- UTC "YYYY-MM-DD HH:MM:SS" (Monday 00:00 Eastern)
                week_end TEXT NOT NULL,
                avatar TEXT NOT NULL,
                hp INTEGER NOT NULL,
                picked_by TEXT NOT NULL DEFAULT 'auto',
                created_at TEXT NOT NULL,
                slain_at TEXT,
                top_guild_id INTEGER,
                settled_at TEXT
            );
            -- Exact damage partners reported (one row per reported game and boss)
            CREATE TABLE IF NOT EXISTS guild_boss_hits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                boss_id INTEGER NOT NULL,
                game_key TEXT NOT NULL,            -- replay link or partner game id
                attacker_id TEXT NOT NULL,
                boss_player_id TEXT NOT NULL,
                damage INTEGER NOT NULL,
                partner TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                UNIQUE (boss_id, game_key)
            );
        """)
        conn.commit()
        _ready.add(path)
    return conn


def _fmt(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def week_bounds(now: datetime | None = None) -> tuple[str, str]:
    """(start, end) in UTC of the bounty week holding ``now``: Monday 00:00 Eastern to the next."""
    now = (now or datetime.now(timezone.utc)).astimezone(EASTERN)
    monday = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    nxt = (monday + timedelta(days=7)).replace(tzinfo=None)
    return _fmt(monday), _fmt(nxt.replace(tzinfo=EASTERN))


def _match_rows(since: str, until: str) -> list[sqlite3.Row]:
    """Every recorded game in the window with both Avatars (any game type)."""
    table = live_matches()
    conn = sqlite3.connect(str(webapp_config.MATCH_RECORDS_DB_PATH), timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        replay = "replay_url" if "replay_url" in cols else "NULL"
        return conn.execute(
            f"""SELECT winner_id, winner_display_name, losser_id, losser_display_name, timestamp,
                       {replay} AS replay_url,
                       {avatar_name('json_deck_data_winner')} AS winner_avatar,
                       {avatar_name('json_deck_data_loser')} AS loser_avatar
                FROM {table}
                WHERE datetime(timestamp) >= datetime(?) AND datetime(timestamp) < datetime(?)""",
            (since, until),
        ).fetchall()
    except sqlite3.Error as e:
        logger.warning("Bounty: could not read games: %s", e)
        return []
    finally:
        conn.close()


def pick_avatar(now: datetime | None = None) -> str:
    """The Avatar with the best win rate in recent Ranked games (most played as a fallback)."""
    end = now or datetime.now(timezone.utc)
    rows = _match_rows(_fmt(end - timedelta(days=PICK_DAYS)), _fmt(end))
    games: dict[str, int] = {}
    wins: dict[str, int] = {}
    for r in rows:
        if r["winner_avatar"] and r["loser_avatar"] and r["winner_avatar"] == r["loser_avatar"]:
            continue  # mirrors say nothing about strength
        for av, won in ((r["winner_avatar"], 1), (r["loser_avatar"], 0)):
            if av:
                games[av] = games.get(av, 0) + 1
                wins[av] = wins.get(av, 0) + won
    eligible = [a for a, g in games.items() if g >= PICK_MIN_GAMES]
    if eligible:
        return max(eligible, key=lambda a: (wins[a] / games[a], games[a]))
    if games:
        return max(games, key=games.get)
    return "Dragonlord"


def current_boss(now: datetime | None = None) -> dict:
    """This week's boss, made on first look (Avatar picked automatically)."""
    start, end = week_bounds(now)
    conn = _db()
    try:
        row = conn.execute("SELECT * FROM guild_bosses WHERE week_start = ?", (start,)).fetchone()
        if row is None:
            conn.execute(
                "INSERT OR IGNORE INTO guild_bosses (week_start, week_end, avatar, hp, created_at) VALUES (?, ?, ?, ?, ?)",
                (start, end, pick_avatar(now), DEFAULT_HP, _fmt(datetime.now(timezone.utc))),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM guild_bosses WHERE week_start = ?", (start,)).fetchone()
        return dict(row)
    finally:
        conn.close()


def previous_boss(boss: dict) -> dict | None:
    conn = _db()
    try:
        row = conn.execute("SELECT * FROM guild_bosses WHERE week_start < ? ORDER BY week_start DESC LIMIT 1",
                           (boss["week_start"],)).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def set_boss(avatar: str, hp: int, actor: str, now: datetime | None = None) -> dict:
    """Admin: change this week's boss Avatar and/or hit points."""
    boss = current_boss(now)
    conn = _db()
    try:
        conn.execute("UPDATE guild_bosses SET avatar = ?, hp = ?, picked_by = ? WHERE id = ?",
                     (avatar, int(hp), str(actor), boss["id"]))
        conn.commit()
    finally:
        conn.close()
    return current_boss(now)


def record_hit(boss_player_id: str, attacker_id: str, avatar: str | None, damage, game_key: str | None,
               partner: str = "", now: datetime | None = None) -> bool:
    """Save the exact damage a partner reported for one game. True when it hit this week's boss."""
    if not game_key or not avatar:
        return False
    try:
        damage = max(0, min(MAX_DAMAGE_PER_GAME, int(damage)))
    except (TypeError, ValueError):
        return False
    boss = current_boss(now)
    if boss["avatar"].casefold() != str(avatar).strip().casefold():
        return False
    conn = _db()
    try:
        conn.execute(
            """INSERT OR REPLACE INTO guild_boss_hits
               (boss_id, game_key, attacker_id, boss_player_id, damage, partner, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (boss["id"], str(game_key)[:300], str(attacker_id), str(boss_player_id), damage, partner,
             _fmt(now or datetime.now(timezone.utc))),
        )
        conn.commit()
    finally:
        conn.close()
    return True


def _hits(boss_id: int) -> dict:
    conn = _db()
    try:
        rows = conn.execute("SELECT * FROM guild_boss_hits WHERE boss_id = ?", (boss_id,)).fetchall()
    finally:
        conn.close()
    return {r["game_key"]: dict(r) for r in rows}


def damage_log(boss: dict) -> list[dict]:
    """Every hit on the boss: {attacker_id, attacker_name, damage, at, exact}."""
    target = boss["avatar"].casefold()
    exact = _hits(boss["id"])
    used = set()
    out = []
    for r in _match_rows(boss["week_start"], boss["week_end"]):
        w_av = (r["winner_avatar"] or "").casefold()
        l_av = (r["loser_avatar"] or "").casefold()
        if target not in (w_av, l_av) or w_av == l_av:
            continue  # boss mirrors don't count (who would be hitting whom?)
        boss_won = w_av == target
        attacker = r["losser_id"] if boss_won else r["winner_id"]
        name = r["losser_display_name"] if boss_won else r["winner_display_name"]
        key = r["replay_url"] if r["replay_url"] in exact else None
        if key is None:
            # No replay link on the row: the partner's report for the same two players
            key = next((k for k, h in exact.items() if k not in used
                        and h["attacker_id"] == str(attacker)
                        and h["boss_player_id"] == str(r["winner_id"] if boss_won else r["losser_id"])), None)
        if key is not None and key not in used:
            used.add(key)
            damage, is_exact = exact[key]["damage"], True
        else:
            damage, is_exact = (0 if boss_won else FULL_LIFE), False
        out.append({"attacker_id": str(attacker), "attacker_name": name, "damage": damage,
                    "at": r["timestamp"], "exact": is_exact, "boss_won": boss_won})
    # Partner-reported games that aren't in match history (casual / external tables)
    for key, h in exact.items():
        if key not in used:
            out.append({"attacker_id": h["attacker_id"], "attacker_name": None, "damage": h["damage"],
                        "at": h["created_at"], "exact": True, "boss_won": None})
    return out


def standings(boss: dict, main_guilds: dict, names: dict | None = None) -> dict:
    """Totals, the guild board and the hunter board for one boss."""
    names = names or {}
    log = damage_log(boss)
    total = sum(h["damage"] for h in log)
    hunters: dict[str, dict] = {}
    guilds: dict[int, dict] = {}
    for h in log:
        uid = h["attacker_id"]
        p = hunters.setdefault(uid, {"user_id": uid, "name": names.get(uid) or h["attacker_name"] or "Player",
                                     "damage": 0, "games": 0})
        p["damage"] += h["damage"]
        p["games"] += 1
        g = main_guilds.get(uid)
        if g:
            row = guilds.setdefault(g["id"], {"id": g["id"], "name": g["name"], "tag": g["tag"],
                                              "damage": 0, "hunters": set()})
            row["damage"] += h["damage"]
            row["hunters"].add(uid)
            p["guild"] = {"id": g["id"], "tag": g["tag"]}
    guild_rows = sorted(({**g, "hunters": len(g["hunters"])} for g in guilds.values()),
                        key=lambda g: -g["damage"])
    hunter_rows = sorted(hunters.values(), key=lambda p: (-p["damage"], p["games"]))
    return {
        "damage": total,
        "hp_left": max(0, boss["hp"] - total),
        "guilds": [g for g in guild_rows if g["damage"] > 0],
        "hunters": [p for p in hunter_rows if p["damage"] > 0][:25],
        "hits": len([h for h in log if h["damage"] > 0]),
        "exact_hits": len([h for h in log if h["exact"]]),
    }


def settle(boss: dict, table: dict, repo=None) -> dict:
    """Mark the boss slain the first time its HP reaches 0; award guild achievements once."""
    if boss.get("settled_at") or table["damage"] < boss["hp"]:
        return boss
    top = table["guilds"][0]["id"] if table["guilds"] else None
    now = _fmt(datetime.now(timezone.utc))
    conn = _db()
    try:
        cur = conn.execute(
            "UPDATE guild_bosses SET slain_at = COALESCE(slain_at, ?), top_guild_id = ?, settled_at = ? "
            "WHERE id = ? AND settled_at IS NULL", (now, top, now, boss["id"]))
        conn.commit()
        changed = cur.rowcount
    finally:
        conn.close()
    if changed and repo is not None:
        for g in table["guilds"]:
            repo.award_achievement(g["id"], "bounty_hunters")
            repo.add_boss_kill(g["id"], boss["id"], top_damage=g["id"] == top)
        if top:
            repo.award_achievement(top, "bounty_slayers")
    return {**boss, "slain_at": boss.get("slain_at") or now, "top_guild_id": top, "settled_at": now}


def boss_kills(guild_id: int) -> dict:
    """{"kills": bosses this guild helped slay, "top": times it dealt the most}."""
    conn = _db()
    try:
        try:
            row = conn.execute("SELECT COUNT(*), SUM(top_damage) FROM guild_boss_kills WHERE guild_id = ?",
                               (int(guild_id),)).fetchone()
        except sqlite3.OperationalError:
            return {"kills": 0, "top": 0}
    finally:
        conn.close()
    return {"kills": row[0] or 0, "top": row[1] or 0}
