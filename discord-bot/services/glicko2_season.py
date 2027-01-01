"""Glicko-2 season ratings (Season 9 on).

A season is rated with Elo or Glicko-2, chosen when it starts and locked from
then on (``events.rating_system``). Elo seasons, paper and Limited ratings are
untouched by this module.

How a Glicko-2 season is stored:

- ``overall_standings``: each player's season rating (``online_event_rating``,
  ``online_event_rd``, ``online_event_vol``, ``online_event_last_at``).
  ``online_event_elo`` keeps holding the rounded rating, so every leaderboard
  that already reads it shows the Glicko-2 number unchanged.
- ``event_avatar_standings`` (Avatar mode): the same per (player, avatar)
  entry (``rating``, ``rd``, ``vol``), with ``event_elo`` the rounded rating.
- ``season_match_records`` (created when the first Glicko-2 season starts;
  see ``create_season_match_table``): every match from then on, never
  archived. Each rated match carries ``event_id`` and
  ``rating_system = 'glicko2'``. Its ``*_elo_change`` / ``*_avatar_elo_*``
  columns hold the change in the rounded rating, so they add up to the
  number on the leaderboard.
- ``event_rating_adjustments``: admin spot resets, replayed at their time.

The lifetime ladder moves to Glicko-2 too when the first Glicko-2 season starts
(``freeze_lifetime``): everyone's Elo lifetime is kept in
``overall_standings.legacy_online_elo`` ("Legacy ELO, Seasons 1-8") and
lifetime restarts at 1500. From then on ``online_elo`` is the rounded Glicko-2
lifetime rating (``online_rating`` / ``online_rd`` / ``online_vol``), rated
across seasons from every match marked ``lifetime_system = 'glicko2'``, and
rebuilt the same way after a fix (``rebuild_lifetime``). Ladder challenge
stakes scale the rating move (``*_lifetime_mult``).

Recording a match updates the two entries in place (``apply_match``). Anything
that changes the past (removing, correcting, removing a player) rebuilds the
whole season from its matches (``rebuild_season``): a Glicko-2 result can't be
undone by subtracting it, because every later game depends on it. Both give
the same numbers, since the replay walks the same matches at the same times.

This file is kept identical in discord-bot/services and web-app/services
(the web app can't import the bot); a test checks that the copies match.
"""

from __future__ import annotations

import datetime
import math
import sqlite3
from dataclasses import dataclass

ELO = "elo"
GLICKO2 = "glicko2"
RATING_SYSTEMS = (ELO, GLICKO2)

START_RATING = 1500.0
START_RD = 200.0       # new entries move fast for their first games
RD_FLOOR = 80.0        # ratings never go stiff late in the season
START_VOL = 0.06
TAU = 0.5
# What an admin may set an entry's uncertainty (RD, "variability") and
# volatility to by hand. RD can't usefully go outside the floor and the start
# value: games pull it up to the floor and time away caps it at the start.
RD_MIN, RD_MAX = RD_FLOOR, START_RD
VOL_MIN, VOL_MAX = 0.01, 0.2
PERIOD_DAYS = 1.0      # uncertainty grows a little for each day without games
TOP_CUT_MIN_GAMES = 8  # an entry needs this many games to count for top cut
# Until then the entry is provisional: its rating and its per-game changes are
# not shown (they swing a lot while it settles). The rating shows from this
# game on, and per-game changes from the game after it.
PROVISIONAL_GAMES = TOP_CUT_MIN_GAMES
# Inactivity decay (Avatar mode): an avatar entry nobody has played for
# DECAY_GRACE_DAYS days loses DECAY_PER_DAY points for each further day, until
# it plays again. It stops at DECAY_FLOOR (the start rating), only applies to
# entries with DECAY_MIN_GAMES+ games (the bar for a season top-avatar spot,
# HONOUR_MIN_GAMES in the web app's avatar_honours.py), and stops when the
# season ends. Only the season avatar rating decays: the player ladder and
# lifetime ratings don't.
DECAY_GRACE_DAYS = 10
DECAY_PER_DAY = 10.0
DECAY_FLOOR = START_RATING
DECAY_MIN_GAMES = 10


def decays(games) -> bool:
    """Whether an entry with this many games is subject to inactivity decay."""
    return (games or 0) >= DECAY_MIN_GAMES

_SCALE = 173.7178
_NON_RATED_TYPES = ("testing", "rumble", "points", "unranked", "dragonlord")
_NON_SEASON_SOURCES = ("Bracket",)


@dataclass
class Rating:
    rating: float = START_RATING
    rd: float = START_RD
    vol: float = START_VOL
    last_at: str | None = None  # ISO time of the last game (or reset)
    decay: float = 0.0          # inactivity points already taken off since last_at

    @property
    def display(self) -> int:
        return int(round(self.rating))


def _parse(ts: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(str(ts).replace("Z", ""))


def _g(phi: float) -> float:
    return 1 / math.sqrt(1 + 3 * phi ** 2 / math.pi ** 2)


def rd_at(entry: Rating, at: str) -> float:
    """The entry's uncertainty at ``at``: it grows with time away, up to the start value."""
    if not entry.last_at:
        return entry.rd
    days = max((_parse(at) - _parse(entry.last_at)).total_seconds() / 86400, 0)
    phi = entry.rd / _SCALE
    grown = math.sqrt(phi ** 2 + entry.vol ** 2 * days / PERIOD_DAYS) * _SCALE
    return min(grown, START_RD)


def manual_set(entry: Rating, rating, at: str, rd=None, vol=None) -> Rating:
    """``entry`` after an admin sets its rating to ``rating`` at ``at``.

    By default only the number moves: the entry keeps the uncertainty it had
    at that moment (``rd_at``) and its volatility, so its next game swings by
    the usual amount for its game count. An entry with no games yet keeps the
    start uncertainty. ``rating=None`` keeps the rating; ``rd`` / ``vol`` set
    the uncertainty / volatility too (clamped to RD_MIN..RD_MAX and
    VOL_MIN..VOL_MAX). Inactivity decay counts again from ``at``.
    """
    new_rating = entry.rating if rating is None else float(rating)
    new_rd = rd_at(entry, at) if rd is None else min(max(float(rd), RD_MIN), RD_MAX)
    new_vol = entry.vol if vol is None else min(max(float(vol), VOL_MIN), VOL_MAX)
    return Rating(new_rating, new_rd, new_vol, at)


def _adjustment_values(conn, table) -> str:
    """The rd / vol / keep_rating columns of an adjustments table (NULL/0 on old tables)."""
    have = _columns(conn, table)
    return ", ".join(col if col in have else default for col, default in (
        ("rd", "NULL"), ("vol", "NULL"), ("keep_rating", "0"),
    ))


def _idle(since: str | None, until: str | None, paused=()) -> float:
    """Days from ``since`` to ``until``, leaving out any time decay was paused.

    ``paused`` is [(starts_at, ends_at or None)] for the player (see
    load_decay_pauses); an open pause runs on past ``until``.
    """
    if not since or not until:
        return 0.0
    start, end = _parse(since), _parse(until)
    if end <= start:
        return 0.0
    spans = []
    for p_start, p_end in paused or ():
        a = max(_parse(p_start), start)
        b = min(_parse(p_end), end) if p_end else end
        if b > a:
            spans.append((a, b))
    stopped = datetime.timedelta(0)
    cur_a = cur_b = None
    for a, b in sorted(spans):  # merge overlapping pauses so no time counts twice
        if cur_b is None or a > cur_b:
            if cur_b is not None:
                stopped += cur_b - cur_a
            cur_a, cur_b = a, b
        else:
            cur_b = max(cur_b, b)
    if cur_b is not None:
        stopped += cur_b - cur_a
    return max((end - start - stopped).total_seconds() / 86400, 0.0)


def decay_owed(entry: Rating, games, until: str | None, paused=()) -> float:
    """Inactivity points the entry owes at ``until``, counted from its last game.

    Nothing for the first DECAY_GRACE_DAYS full days, then DECAY_PER_DAY for
    each further full day, never taking the rating below DECAY_FLOOR.
    Entries under DECAY_MIN_GAMES games don't decay. Time inside an admin
    decay pause (``paused``) doesn't count as idle: the clock stops, points
    already lost stay lost, and it carries on from there when the pause ends.
    """
    if not entry.last_at or not until or not decays(games):
        return 0.0
    idle = _idle(entry.last_at, until, paused)
    days = max(int(idle) - DECAY_GRACE_DAYS, 0)
    base = entry.rating + entry.decay  # the rating it finished its last game on
    return max(0.0, min(days * DECAY_PER_DAY, base - DECAY_FLOOR))


def decayed(entry: Rating, games, until: str | None, paused=()) -> Rating:
    """The entry with every inactivity point it owes at ``until`` taken off."""
    owed = decay_owed(entry, games, until, paused)
    if owed == entry.decay:
        return entry
    return Rating(entry.rating + entry.decay - owed, entry.rd, entry.vol, entry.last_at, owed)


def idle_days(last_at: str | None, until: str | None, paused=()) -> int:
    """Whole days since ``last_at`` (not counting time decay was paused)."""
    return int(_idle(last_at, until, paused))


def decay_status(rating, games, last_at, decay, now: str | None = None, paused=()) -> dict:
    """What a page shows about an avatar entry's decay.

    {"decay": points lost since its last game, "idle_days": whole days idle,
     "decay_in_days": days until it starts losing points (only when 1-2 days
     away and it would actually decay), else None,
     plus "decay_paused": True while an admin pause covers now}.
    """
    now = now or datetime.datetime.now().isoformat()
    idle = idle_days(last_at, now, paused)
    decay = int(round(decay or 0))
    is_paused = pause_active(paused, now)
    left = DECAY_GRACE_DAYS + 1 - idle
    soon = (not decay and not is_paused and 0 < left <= 2 and decays(games)
            and (rating or 0) > DECAY_FLOOR)
    out = {"decay": decay, "idle_days": idle, "decay_in_days": left if soon else None}
    if is_paused:
        out["decay_paused"] = True
    return out


def pause_active(paused, now: str | None = None) -> bool:
    """Whether any of these pause windows covers ``now``."""
    now_dt = _parse(now or datetime.datetime.now().isoformat())
    for p_start, p_end in paused or ():
        if _parse(p_start) <= now_dt and (not p_end or _parse(p_end) > now_dt):
            return True
    return False


def decay_until(event: dict | None, now: str | None = None) -> str:
    """The time decay is counted to: now, or the season's end once it has ended."""
    now = now or datetime.datetime.now().isoformat()
    end = (event or {}).get("end_date")
    if end:
        try:
            if _parse(end) < _parse(now):
                return str(end)
        except ValueError:
            pass
    return now


def _update(mu, phi, vol, mu_j, phi_j, score):
    """One Glicko-2 rating period with a single game (Glickman, 2012)."""
    g = _g(phi_j)
    expected = 1 / (1 + math.exp(-g * (mu - mu_j)))
    v = 1 / (g ** 2 * expected * (1 - expected))
    delta = v * g * (score - expected)
    a = math.log(vol ** 2)

    def f(x):
        ex = math.exp(x)
        return (ex * (delta ** 2 - phi ** 2 - v - ex) / (2 * (phi ** 2 + v + ex) ** 2)
                - (x - a) / TAU ** 2)

    big_a = a
    if delta ** 2 > phi ** 2 + v:
        big_b = math.log(delta ** 2 - phi ** 2 - v)
    else:
        k = 1
        while f(a - k * TAU) < 0:
            k += 1
        big_b = a - k * TAU
    f_a, f_b = f(big_a), f(big_b)
    while abs(big_b - big_a) > 1e-6:
        big_c = big_a + (big_a - big_b) * f_a / (f_b - f_a)
        f_c = f(big_c)
        if f_c * f_b <= 0:
            big_a, f_a = big_b, f_b
        else:
            f_a /= 2
        big_b, f_b = big_c, f_c
    new_vol = math.exp(big_a / 2)
    phi_star = math.sqrt(phi ** 2 + new_vol ** 2)
    new_phi = 1 / math.sqrt(1 / phi_star ** 2 + 1 / v)
    new_phi = max(new_phi, RD_FLOOR / _SCALE)
    new_mu = mu + new_phi ** 2 * g * (score - expected)
    return new_mu, new_phi, new_vol


# Upset cushion (Bruce, 2027-01-01): Sorcery is swingy, so when a player loses
# to someone whose LIFETIME rating is well below theirs, part of the season
# loss (player ladder and Avatar entry) is taken off. Nothing off up to a
# 150-point lifetime gap (Bruce), rising evenly to half off at 300, and half off
# beyond. The winner's gain is unchanged. Lifetime ratings themselves are
# never cushioned. Applies from the start of Season 10; games before
# CUSHION_SINCE keep the old rule, also in a rebuild.
CUSHION_FROM_GAP = 150
CUSHION_FULL_GAP = 300
CUSHION_MAX = 0.5
CUSHION_SINCE = "2027-01-01T00:00:00"


def upset_cushion(winner_lifetime, loser_lifetime, at: str | None = None) -> float:
    """Share of the loser's season loss taken off (0 to CUSHION_MAX) for an upset by lifetime rating."""
    if winner_lifetime is None or loser_lifetime is None:
        return 0.0
    if at is not None and str(at) < CUSHION_SINCE:
        return 0.0
    gap = float(loser_lifetime) - float(winner_lifetime)
    if gap <= CUSHION_FROM_GAP:
        return 0.0
    share = CUSHION_MAX * (gap - CUSHION_FROM_GAP) / (CUSHION_FULL_GAP - CUSHION_FROM_GAP)
    return min(CUSHION_MAX, share)


def cushioned(before: Rating, after: Rating, share: float) -> Rating:
    """``after`` with ``share`` of the rating drop taken off (uncertainty as rated)."""
    if share <= 0 or after.rating >= before.rating:
        return after
    rating = before.rating + (after.rating - before.rating) * (1 - share)
    return Rating(rating, after.rd, after.vol, after.last_at, after.decay)


def play(winner: Rating, loser: Rating, at: str, cushion: float = 0.0) -> tuple[Rating, Rating]:
    """Both entries after ``winner`` beat ``loser`` at time ``at`` (ISO)."""
    w_mu, w_phi = (winner.rating - START_RATING) / _SCALE, rd_at(winner, at) / _SCALE
    l_mu, l_phi = (loser.rating - START_RATING) / _SCALE, rd_at(loser, at) / _SCALE
    nw = _update(w_mu, w_phi, winner.vol, l_mu, l_phi, 1)
    nl = _update(l_mu, l_phi, loser.vol, w_mu, w_phi, 0)
    new_loser = Rating(START_RATING + nl[0] * _SCALE, nl[1] * _SCALE, nl[2], at)
    return (
        Rating(START_RATING + nw[0] * _SCALE, nw[1] * _SCALE, nw[2], at),
        cushioned(loser, new_loser, cushion),
    )


def win_chance(a: Rating, b: Rating, at: str) -> float:
    """Chance that ``a`` beats ``b`` at ``at``."""
    phi = math.hypot(rd_at(a, at), rd_at(b, at)) / _SCALE
    return 1 / (1 + math.exp(-_g(phi) * (a.rating - b.rating) / _SCALE))


# --- Schema ---------------------------------------------------------------


def _columns(conn, table):
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _table_exists(conn, table):
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone() is not None


def _add_columns(conn, table, columns):
    if not _table_exists(conn, table):
        return
    have = _columns(conn, table)
    for name, decl in columns:
        if name not in have:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


# Admin "Rating stats" sets: also the uncertainty / volatility, and
# keep_rating = 1 when the admin left the rating itself alone (``rating`` then
# holds the value it had, for the record, and a rebuild doesn't apply it).
ADJUSTMENT_EXTRA_COLUMNS = (
    ("rd", "REAL"),
    ("vol", "REAL"),
    ("keep_rating", "INTEGER NOT NULL DEFAULT 0"),
)


def ensure_elo_schema(conn: sqlite3.Connection) -> None:
    """Add the rating-system setting, its lock and the Glicko-2 columns to elo.db."""
    if _table_exists(conn, "events"):
        if "rating_system" not in _columns(conn, "events"):
            conn.execute(
                "ALTER TABLE events ADD COLUMN rating_system TEXT NOT NULL DEFAULT 'elo' "
                "CHECK (rating_system IN ('elo', 'glicko2'))"
            )
        conn.execute(
            """CREATE TRIGGER IF NOT EXISTS events_rating_system_locked
               BEFORE UPDATE OF rating_system ON events
               WHEN OLD.rating_system IS NOT NEW.rating_system
               BEGIN
                   SELECT RAISE(ABORT, 'rating_system cannot change after an event starts');
               END"""
        )
    _add_columns(conn, "overall_standings", (
        ("online_event_games", "INTEGER DEFAULT 0"),  # the bot's own migration adds it too
        ("online_event_rating", "REAL"),
        ("online_event_rd", "REAL"),
        ("online_event_vol", "REAL"),
        ("online_event_last_at", "TEXT"),
    ))
    ensure_lifetime_schema(conn)
    _add_columns(conn, "event_avatar_standings", (
        ("rating", "REAL"),
        ("rd", "REAL"),
        ("vol", "REAL"),
        ("decay_points", "REAL DEFAULT 0"),  # inactivity points taken off since the last game
        ("decay_warned_for", "TEXT"),  # last_played_at the 24-hour decay DM was sent for
    ))
    conn.execute(
        """CREATE TABLE IF NOT EXISTS event_rating_adjustments (
               adjustment_id INTEGER PRIMARY KEY AUTOINCREMENT,
               event_id      INTEGER NOT NULL,
               user_id       INTEGER NOT NULL,
               avatar        TEXT,
               rating        REAL    NOT NULL,
               created_at    TEXT    NOT NULL
           )"""
    )
    _add_columns(conn, "event_rating_adjustments", ADJUSTMENT_EXTRA_COLUMNS)


# Seasons 1-8 live in match_records / match_records_archive and never change.
# The first Glicko-2 season creates SEASON_MATCH_TABLE; from then on every
# new match goes there (tagged with its event) and is never archived.
SNAPSHOT_COLUMNS = (
    "winner_event_before", "loser_event_before",      # season rating before the game
    "winner_event_rank", "loser_event_rank",          # season rank before it (NULL: unranked/provisional)
    "winner_avatar_before", "loser_avatar_before",    # Avatar mode: the avatar entry's rating
    "winner_avatar_rank", "loser_avatar_rank",
    "winner_lifetime_before", "loser_lifetime_before",
)

AVATAR_LIFETIME_COLUMNS = (
    "winner_avatar_lifetime_change", "loser_avatar_lifetime_change",
    "winner_avatar_lifetime_after", "loser_avatar_lifetime_after",
    "winner_avatar_lifetime_before", "loser_avatar_lifetime_before",
    "winner_avatar_lifetime_games", "loser_avatar_lifetime_games",
)

LEGACY_MATCH_TABLE = "match_records"
SEASON_MATCH_TABLE = "season_match_records"


def live_match_table(conn: sqlite3.Connection) -> str:
    """The table current matches are read from and written to."""
    return SEASON_MATCH_TABLE if _table_exists(conn, SEASON_MATCH_TABLE) else LEGACY_MATCH_TABLE


def ensure_match_schema(conn: sqlite3.Connection) -> None:
    """Add the season and rating-system columns, and keep the season table in step."""
    _add_columns(conn, LEGACY_MATCH_TABLE, (
        ("event_id", "INTEGER"),
        ("rating_system", "TEXT"),
        ("winner_lifetime_elo_change", "INTEGER"),
        ("loser_lifetime_elo_change", "INTEGER"),
        # Lifetime on Glicko-2 (from the first Glicko-2 season): which rows it
        # replays, and the ladder challenge stakes each side played at
        ("lifetime_system", "TEXT"),
        ("winner_lifetime_mult", "REAL"),
        ("loser_lifetime_mult", "REAL"),
        # Each side's game count after this match (Glicko-2 ladders only), so
        # a change made while still provisional can be kept out of sight
        ("winner_event_games", "INTEGER"),
        ("loser_event_games", "INTEGER"),
        ("winner_avatar_games", "INTEGER"),
        ("loser_avatar_games", "INTEGER"),
        ("winner_lifetime_games", "INTEGER"),
        ("loser_lifetime_games", "INTEGER"),
        # Each side's standing just before the game (every season from the
        # switch on, Elo or Glicko-2): for skill matrices and history
        *((c, "INTEGER") for c in SNAPSHOT_COLUMNS),
        # Lifetime avatar ELO (per player and avatar, across seasons)
        *((c, "INTEGER") for c in AVATAR_LIFETIME_COLUMNS),
        # Each side's deck, stored once in decks.db (see deck_store.py), so
        # a new season table created from this layout has them too
        ("winner_deck_id", "INTEGER"),
        ("loser_deck_id", "INTEGER"),
    ))
    if _table_exists(conn, LEGACY_MATCH_TABLE):
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_match_records_event ON match_records (event_id, rating_system)"
        )
    sync_season_match_table(conn)


def sync_season_match_table(conn: sqlite3.Connection) -> None:
    """Give the season table every column and index match_records has.

    Column migrations are written against match_records; this repeats them
    on the season table so both always have the same layout.
    """
    if not (_table_exists(conn, SEASON_MATCH_TABLE) and _table_exists(conn, LEGACY_MATCH_TABLE)):
        return
    have = _columns(conn, SEASON_MATCH_TABLE)
    for row in conn.execute(f"PRAGMA table_info({LEGACY_MATCH_TABLE})").fetchall():
        name, decl = row[1], row[2] or ""
        if name not in have:
            conn.execute(f"ALTER TABLE {SEASON_MATCH_TABLE} ADD COLUMN {name} {decl}")
    indexes = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type = 'index' AND tbl_name = ? AND sql IS NOT NULL",
        (LEGACY_MATCH_TABLE,),
    ).fetchall()
    for name, sql in indexes:
        new_name = f"season_{name}"
        conn.execute(
            sql.replace(f"INDEX {name}", f"INDEX IF NOT EXISTS {new_name}", 1)
               .replace(f"INDEX IF NOT EXISTS {name}", f"INDEX IF NOT EXISTS {new_name}", 1)
               .replace(f" ON {LEGACY_MATCH_TABLE}", f" ON {SEASON_MATCH_TABLE}", 1)
        )


def create_season_match_table(conn: sqlite3.Connection) -> bool:
    """Create the Season 9+ match table (once). Returns True if it was created now.

    Same layout as match_records. Match ids continue above every id used so
    far (live and archived), so a match number never points at two games.
    Rows still in match_records at this point (games reported between seasons,
    after the last Elo season was archived) move across with their ids.
    Does not commit.
    """
    if _table_exists(conn, SEASON_MATCH_TABLE):
        return False
    ensure_match_schema(conn)
    sql = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (LEGACY_MATCH_TABLE,)
    ).fetchone()[0]
    head, rest = sql.split("(", 1)
    conn.execute(f"CREATE TABLE {SEASON_MATCH_TABLE} ({rest}")

    top = conn.execute(f"SELECT COALESCE(MAX(rowid), 0) FROM {LEGACY_MATCH_TABLE}").fetchone()[0]
    if _table_exists(conn, "match_records_archive") and "original_match_id" in _columns(
        conn, "match_records_archive"
    ):
        archived = conn.execute(
            "SELECT COALESCE(MAX(original_match_id), 0) FROM match_records_archive"
        ).fetchone()[0]
        top = max(top, archived or 0)
    if _table_exists(conn, "sqlite_sequence"):
        seq = conn.execute(
            "SELECT seq FROM sqlite_sequence WHERE name = ?", (LEGACY_MATCH_TABLE,)
        ).fetchone()
        top = max(top, seq[0] if seq else 0)
        if "AUTOINCREMENT" in rest.upper():
            conn.execute("DELETE FROM sqlite_sequence WHERE name = ?", (SEASON_MATCH_TABLE,))
            conn.execute(
                "INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (SEASON_MATCH_TABLE, top)
            )

    info = conn.execute(f"PRAGMA table_info({LEGACY_MATCH_TABLE})").fetchall()
    cols = ", ".join(row[1] for row in info)
    # Keep each row's id: copy rowid unless a column already is the rowid
    has_rowid_alias = any(row[5] and (row[2] or "").upper() == "INTEGER" for row in info)
    ids = "" if has_rowid_alias else "rowid, "
    conn.execute(
        f"INSERT INTO {SEASON_MATCH_TABLE} ({ids}{cols}) SELECT {ids}{cols} FROM {LEGACY_MATCH_TABLE}"
    )
    conn.execute(f"DELETE FROM {LEGACY_MATCH_TABLE}")
    sync_season_match_table(conn)
    return True


# --- Reading and writing one entry ------------------------------------------


def get_event(elo_conn: sqlite3.Connection, event_id: int | None = None) -> dict | None:
    """An event (the active one by default) with its mode and rating system."""
    cols = _columns(elo_conn, "events")
    system = "rating_system" if "rating_system" in cols else "'elo'"
    mode = "elo_mode" if "elo_mode" in cols else "'player'"
    where = "event_id = ?" if event_id is not None else "is_active = 1"
    row = elo_conn.execute(
        f"SELECT event_id, event_name, start_date, end_date, {mode}, {system} FROM events "
        f"WHERE {where} ORDER BY event_id DESC LIMIT 1",
        (event_id,) if event_id is not None else (),
    ).fetchone()
    if not row:
        return None
    return {
        "event_id": row[0], "event_name": row[1], "start_date": row[2], "end_date": row[3],
        "elo_mode": row[4] or "player", "rating_system": row[5] or ELO,
    }


def is_glicko2(event: dict | None) -> bool:
    return bool(event) and event.get("rating_system") == GLICKO2


def is_provisional(games) -> bool:
    """A Glicko-2 entry with fewer than PROVISIONAL_GAMES games: rating not shown."""
    return (games or 0) < PROVISIONAL_GAMES


def change_hidden(games_after) -> bool:
    """A match change made while that side was provisional (Glicko-2 rows only).

    ``games_after`` is the side's game count after the match, stored on the
    row; None (Elo rows, older rows) is always shown.
    """
    return games_after is not None and games_after <= PROVISIONAL_GAMES


def provisional_label(games) -> str:
    return f"Provisional ({min(games or 0, PROVISIONAL_GAMES)}/{PROVISIONAL_GAMES})"


def load_player(elo_conn, user_id) -> Rating:
    row = elo_conn.execute(
        "SELECT online_event_rating, online_event_rd, online_event_vol, online_event_last_at "
        "FROM overall_standings WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    if not row or row[0] is None:
        return Rating()
    return Rating(row[0], row[1] or START_RD, row[2] or START_VOL, row[3])


def _decay_col(elo_conn) -> str:
    return "decay_points" if "decay_points" in _columns(elo_conn, "event_avatar_standings") else "0"


def load_avatar(elo_conn, event_id, user_id, avatar) -> Rating:
    row = elo_conn.execute(
        f"SELECT rating, rd, vol, last_played_at, {_decay_col(elo_conn)} FROM event_avatar_standings "
        "WHERE event_id = ? AND user_id = ? AND avatar = ?",
        (event_id, user_id, avatar),
    ).fetchone()
    if not row or row[0] is None:
        return Rating()
    return Rating(row[0], row[1] or START_RD, row[2] or START_VOL, row[3], row[4] or 0.0)


def _save_player(elo_conn, user_id, name, entry: Rating, games_delta=1):
    elo_conn.execute(
        "INSERT OR IGNORE INTO overall_standings (user_id, user_display_name) VALUES (?, ?)",
        (user_id, name),
    )
    elo_conn.execute(
        """UPDATE overall_standings SET
               online_event_elo = ?, online_event_rating = ?, online_event_rd = ?,
               online_event_vol = ?, online_event_last_at = ?,
               online_event_games = COALESCE(online_event_games, 0) + ?,
               user_display_name = COALESCE(?, user_display_name)
           WHERE user_id = ?""",
        (entry.display, entry.rating, entry.rd, entry.vol, entry.last_at, games_delta, name, user_id),
    )


def _save_avatar(elo_conn, event_id, user_id, name, avatar, entry: Rating, games_delta=1):
    if _decay_col(elo_conn) != "0":
        elo_conn.execute(
            "UPDATE event_avatar_standings SET decay_points = ? "
            "WHERE event_id = ? AND user_id = ? AND avatar = ?",
            (entry.decay, event_id, user_id, avatar),
        )
    elo_conn.execute(
        """INSERT INTO event_avatar_standings
               (event_id, user_id, avatar, user_display_name, event_elo, games_played,
                last_played_at, rating, rd, vol)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT (event_id, user_id, avatar) DO UPDATE SET
               event_elo = excluded.event_elo,
               user_display_name = COALESCE(excluded.user_display_name, user_display_name),
               games_played = games_played + ?,
               last_played_at = excluded.last_played_at,
               rating = excluded.rating, rd = excluded.rd, vol = excluded.vol""",
        (event_id, user_id, avatar, name, entry.display, games_delta, entry.last_at,
         entry.rating, entry.rd, entry.vol, games_delta),
    )


def apply_match(elo_conn, event, winner_id, winner_name, loser_id, loser_name, at,
                winner_avatar=None, loser_avatar=None) -> dict:
    """Rate one new match in place and return its changes for the match record.

    Updates the player ladder always, and the two avatar entries when both
    avatars are known in an Avatar-mode season. Ends either player's admin
    decay pause. Does not commit.
    """
    w_before, l_before = load_player(elo_conn, winner_id), load_player(elo_conn, loser_id)
    # Read before the lifetime ladder rates this game (the caller does that after)
    cushion = upset_cushion(_lifetime_rating(elo_conn, winner_id), _lifetime_rating(elo_conn, loser_id), at)
    w_after, l_after = play(w_before, l_before, at, cushion)
    _save_player(elo_conn, winner_id, winner_name, w_after)
    _save_player(elo_conn, loser_id, loser_name, l_after)
    out = {
        "winner_change": w_after.display - w_before.display,
        "loser_change": l_after.display - l_before.display,
        "winner_rating": w_after.display,
        "loser_rating": l_after.display,
        "winner_games": _player_games(elo_conn, winner_id),
        "loser_games": _player_games(elo_conn, loser_id),
        "winner_avatar_change": None, "loser_avatar_change": None,
        "winner_avatar_after": None, "loser_avatar_after": None,
        "winner_avatar_games": None, "loser_avatar_games": None,
        "loser_cushion": cushion,
    }
    if event.get("elo_mode") == "avatar" and winner_avatar and loser_avatar:
        eid = event["event_id"]
        # Any inactivity decay still owed comes off before the game is rated
        pauses = load_decay_pauses(elo_conn)
        wa_before = decayed(load_avatar(elo_conn, eid, winner_id, winner_avatar),
                            _avatar_games(elo_conn, eid, winner_id, winner_avatar), at,
                            pauses.get(str(winner_id), ()))
        la_before = decayed(load_avatar(elo_conn, eid, loser_id, loser_avatar),
                            _avatar_games(elo_conn, eid, loser_id, loser_avatar), at,
                            pauses.get(str(loser_id), ()))
        wa_after, la_after = play(wa_before, la_before, at, cushion)
        _save_avatar(elo_conn, eid, winner_id, winner_name, winner_avatar, wa_after)
        _save_avatar(elo_conn, eid, loser_id, loser_name, loser_avatar, la_after)
        out.update({
            "winner_avatar_change": wa_after.display - wa_before.display,
            "loser_avatar_change": la_after.display - la_before.display,
            "winner_avatar_after": wa_after.display,
            "loser_avatar_after": la_after.display,
            "winner_avatar_games": _avatar_games(elo_conn, eid, winner_id, winner_avatar),
            "loser_avatar_games": _avatar_games(elo_conn, eid, loser_id, loser_avatar),
        })
    # Playing a ranked game ends any admin decay pause: the player is back
    for uid in (winner_id, loser_id):
        lift_decay_pause(elo_conn, uid, now=str(at))
    return out


def _lifetime_rating(elo_conn, user_id):
    """The player's lifetime rating now (online_elo), 1500 with none, None if unreadable."""
    try:
        row = elo_conn.execute(
            "SELECT online_elo FROM overall_standings WHERE user_id = ?", (user_id,)
        ).fetchone()
    except sqlite3.Error:
        return None
    return row[0] if row and row[0] is not None else START_RATING


def _player_games(elo_conn, user_id) -> int:
    row = elo_conn.execute(
        "SELECT online_event_games FROM overall_standings WHERE user_id = ?", (user_id,)
    ).fetchone()
    return (row[0] or 0) if row else 0


def _avatar_games(elo_conn, event_id, user_id, avatar) -> int:
    row = elo_conn.execute(
        "SELECT games_played FROM event_avatar_standings WHERE event_id = ? AND user_id = ? AND avatar = ?",
        (event_id, user_id, avatar),
    ).fetchone()
    return (row[0] or 0) if row else 0


def add_adjustment(elo_conn, event, user_id, name, rating, avatar=None, at=None,
                   rd=None, vol=None) -> Rating:
    """An admin spot reset: set an entry's rating, keeping its uncertainty (``manual_set``).

    ``rating=None`` leaves the rating as it is; ``rd`` / ``vol`` set the
    uncertainty / volatility as well. Stored so a later season rebuild applies
    it again at the same point. Returns the entry as set. Does not commit.
    """
    at = at or datetime.datetime.now().isoformat()
    _add_columns(elo_conn, "event_rating_adjustments", ADJUSTMENT_EXTRA_COLUMNS)
    if avatar:
        current = load_avatar(elo_conn, event["event_id"], user_id, avatar)
    else:
        current = load_player(elo_conn, user_id)
    entry = manual_set(current, rating, at, rd, vol)
    elo_conn.execute(
        "INSERT INTO event_rating_adjustments "
        "(event_id, user_id, avatar, rating, created_at, rd, vol, keep_rating) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (event["event_id"], user_id, avatar, entry.rating, at,
         None if rd is None else entry.rd, None if vol is None else entry.vol,
         1 if rating is None else 0),
    )
    if avatar:
        _save_avatar(elo_conn, event["event_id"], user_id, name, avatar, entry, games_delta=0)
    else:
        _save_player(elo_conn, user_id, name, entry, games_delta=0)
    return entry


# --- Inactivity decay ---------------------------------------------------------

# Admin decay pauses: an admin can stop a player's decay clock (for example while
# they're away at a paper event), until a date, until lifted, or until they next
# play a ranked game (apply_match ends it). A pause covers all
# of the player's avatars. Idle time inside a pause doesn't count (see _idle), so
# a season rebuild lands on the same numbers. Pauses live in elo.db.


def ensure_pause_schema(conn) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS decay_pauses (
               pause_id INTEGER PRIMARY KEY AUTOINCREMENT,
               user_id INTEGER NOT NULL,
               starts_at TEXT NOT NULL,
               ends_at TEXT,
               reason TEXT,
               created_by TEXT,
               created_at TEXT NOT NULL
           )"""
    )


def _has_pause_table(conn) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'decay_pauses'"
    ).fetchone() is not None


def load_decay_pauses(conn, user_id=None) -> dict:
    """{str(user_id): [(starts_at, ends_at or None), ...]} for every pause (or one player's)."""
    if not _has_pause_table(conn):
        return {}
    sql = "SELECT user_id, starts_at, ends_at FROM decay_pauses"
    args = ()
    if user_id is not None:
        sql += " WHERE CAST(user_id AS TEXT) = ?"
        args = (str(user_id),)
    out: dict = {}
    for uid, start, end in conn.execute(sql + " ORDER BY starts_at", args).fetchall():
        out.setdefault(str(uid), []).append((start, end))
    return out


def active_decay_pause(conn, user_id, now: str | None = None) -> dict | None:
    """The player's pause covering ``now``, or None."""
    if not _has_pause_table(conn):
        return None
    now = now or datetime.datetime.now().isoformat()
    row = conn.execute(
        "SELECT pause_id, user_id, starts_at, ends_at, reason, created_by, created_at "
        "FROM decay_pauses WHERE CAST(user_id AS TEXT) = ? AND starts_at <= ? "
        "AND (ends_at IS NULL OR ends_at > ?) ORDER BY starts_at DESC LIMIT 1",
        (str(user_id), now, now),
    ).fetchone()
    return _pause_dict(row) if row else None


def list_decay_pauses(conn, now: str | None = None) -> list[dict]:
    """Pauses running now, newest first."""
    if not _has_pause_table(conn):
        return []
    now = now or datetime.datetime.now().isoformat()
    rows = conn.execute(
        "SELECT pause_id, user_id, starts_at, ends_at, reason, created_by, created_at "
        "FROM decay_pauses WHERE starts_at <= ? AND (ends_at IS NULL OR ends_at > ?) "
        "ORDER BY starts_at DESC",
        (now, now),
    ).fetchall()
    return [_pause_dict(r) for r in rows]


def _pause_dict(row) -> dict:
    keys = ("pause_id", "user_id", "starts_at", "ends_at", "reason", "created_by", "created_at")
    return dict(zip(keys, row))


def pause_decay(conn, user_id, until: str | None = None, reason: str | None = None,
                by: str | None = None, now: str | None = None) -> dict:
    """Stop the player's decay clock from now, until ``until`` (ISO time) or until lifted.

    A player already paused has that pause's end changed instead of a second
    one added. Their decay warning marker is cleared, so once the pause ends
    and the clock reaches the grace period again they get a fresh DM.
    Returns the pause. Does not commit.
    """
    now = now or datetime.datetime.now().isoformat()
    if until and _parse(until) <= _parse(now):
        raise ValueError("The pause end has to be in the future.")
    ensure_pause_schema(conn)
    current = active_decay_pause(conn, user_id, now)
    if current:
        conn.execute(
            "UPDATE decay_pauses SET ends_at = ?, reason = COALESCE(?, reason) WHERE pause_id = ?",
            (until, reason, current["pause_id"]),
        )
        pause_id = current["pause_id"]
    else:
        cur = conn.execute(
            "INSERT INTO decay_pauses (user_id, starts_at, ends_at, reason, created_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (int(user_id), now, until, reason, by, now),
        )
        pause_id = cur.lastrowid
    _clear_warned(conn, user_id)
    row = conn.execute(
        "SELECT pause_id, user_id, starts_at, ends_at, reason, created_by, created_at "
        "FROM decay_pauses WHERE pause_id = ?", (pause_id,),
    ).fetchone()
    return _pause_dict(row)


def lift_decay_pause(conn, user_id, now: str | None = None) -> bool:
    """End the player's running pause now. False if they weren't paused. Does not commit."""
    now = now or datetime.datetime.now().isoformat()
    current = active_decay_pause(conn, user_id, now)
    if not current:
        return False
    conn.execute("UPDATE decay_pauses SET ends_at = ? WHERE pause_id = ?", (now, current["pause_id"]))
    _clear_warned(conn, user_id)
    return True


def _clear_warned(conn, user_id) -> None:
    if "decay_warned_for" in _columns(conn, "event_avatar_standings"):
        conn.execute(
            "UPDATE event_avatar_standings SET decay_warned_for = NULL WHERE CAST(user_id AS TEXT) = ?",
            (str(user_id),),
        )



def apply_decay(elo_conn, event, now: str | None = None) -> list[dict]:
    """Take any inactivity decay now owed off the season's avatar entries.

    Glicko-2 Avatar-mode seasons only. Safe to run as often as you like: each
    entry stores what it has already lost since its last game, so only the
    difference comes off. The same rule runs inside ``apply_match`` and
    ``rebuild_season``, so a rebuild lands on the same numbers.
    Returns [{user_id, avatar, before, after, decay}] for entries that moved.
    Does not commit.
    """
    if not is_glicko2(event) or event.get("elo_mode") != "avatar":
        return []
    if _decay_col(elo_conn) == "0":
        return []
    until = decay_until(event, now)
    rows = elo_conn.execute(
        "SELECT user_id, avatar, rating, rd, vol, last_played_at, decay_points, games_played "
        "FROM event_avatar_standings WHERE event_id = ? AND rating IS NOT NULL",
        (event["event_id"],),
    ).fetchall()
    pauses = load_decay_pauses(elo_conn)
    moved = []
    for user_id, avatar, rating, rd, vol, last_at, paid, games in rows:
        entry = Rating(rating, rd or START_RD, vol or START_VOL, last_at, paid or 0.0)
        new = decayed(entry, games, until, pauses.get(str(user_id), ()))
        if new.decay == entry.decay:
            continue
        elo_conn.execute(
            "UPDATE event_avatar_standings SET rating = ?, event_elo = ?, decay_points = ? "
            "WHERE event_id = ? AND user_id = ? AND avatar = ?",
            (new.rating, new.display, new.decay, event["event_id"], user_id, avatar),
        )
        moved.append({"user_id": user_id, "avatar": avatar, "before": entry.display,
                      "after": new.display, "decay": new.decay})
    return moved


def decay_warnings(elo_conn, event, now: str | None = None) -> list[dict]:
    """Avatar entries that start decaying within 24 hours and haven't been told yet.

    An entry qualifies once it has gone DECAY_GRACE_DAYS full days without a
    game (decay starts a day later), would actually decay (settled, above
    DECAY_FLOOR) and hasn't had a warning for this idle stretch. A bot that was
    down past the start skips the warning: the decay itself shows by then.
    Returns [{user_id, avatar, rating, last_played_at, starts_at}].
    """
    if not is_glicko2(event) or event.get("elo_mode") != "avatar" or event.get("end_date"):
        return []
    if "decay_warned_for" not in _columns(elo_conn, "event_avatar_standings"):
        return []
    now = now or datetime.datetime.now().isoformat()
    rows = elo_conn.execute(
        "SELECT user_id, avatar, event_elo, games_played, last_played_at, decay_warned_for "
        "FROM event_avatar_standings WHERE event_id = ? AND rating IS NOT NULL",
        (event["event_id"],),
    ).fetchall()
    pauses = load_decay_pauses(elo_conn)
    out = []
    for user_id, avatar, elo, games, last_at, warned_for in rows:
        if not last_at or warned_for == _warn_key(last_at) or not decays(games) or (elo or 0) <= DECAY_FLOOR:
            continue
        paused = pauses.get(str(user_id), ())
        if pause_active(paused, now):
            continue  # no heads-up while an admin has decay paused for them
        idle = _idle(last_at, now, paused)
        if int(idle) != DECAY_GRACE_DAYS:
            continue
        starts = _parse(now) + datetime.timedelta(days=DECAY_GRACE_DAYS + 1 - idle)
        out.append({"user_id": user_id, "avatar": avatar, "rating": elo,
                    "last_played_at": last_at, "starts_at": starts.isoformat()})
    return out


def _warn_key(last_at: str) -> str:
    """What decay_warned_for holds: the idle stretch and the grace period it was warned under.

    Including the grace period means a warning sent under an older rule
    doesn't count once the rule changes, so the player is told again when
    decay really starts.
    """
    return f"{last_at}#{DECAY_GRACE_DAYS}d"


def mark_decay_warned(elo_conn, event, warnings) -> None:
    """Record that these warnings went out (once per idle stretch). Does not commit."""
    elo_conn.executemany(
        "UPDATE event_avatar_standings SET decay_warned_for = ? "
        "WHERE event_id = ? AND user_id = ? AND avatar = ?",
        [(_warn_key(w["last_played_at"]), event["event_id"], w["user_id"], w["avatar"]) for w in warnings],
    )


# --- Standing before each game -------------------------------------------------


def _ranked(games, glicko) -> bool:
    """Whether an entry holds a rank: it has played, and is settled on Glicko-2."""
    return (games or 0) >= (PROVISIONAL_GAMES if glicko else 1)


def _rank_of(rating, games, others, glicko):
    """1 + how many ranked entries are above ``rating``; None when unranked.

    ``others`` is (rating, games) for every entry on the ladder (the entry
    itself included; it never counts as above itself).
    """
    if rating is None or not _ranked(games, glicko):
        return None
    return 1 + sum(1 for r, g in others if _ranked(g, glicko) and r > rating)


def pre_game_snapshot(elo_conn, event, winner_id, loser_id, winner_avatar=None, loser_avatar=None) -> dict:
    """Both players' ratings and ranks just before a game, from the live standings.

    Read before the game is applied. Keys are SNAPSHOT_COLUMNS; values None
    where there is nothing to say (no season running, Player mode avatars).
    """
    out = dict.fromkeys(SNAPSHOT_COLUMNS)
    glicko = is_glicko2(event)
    cols = _columns(elo_conn, "overall_standings")
    games_col = "online_event_games" if "online_event_games" in cols else "0"
    rows = {
        uid: (elo, games, life)
        for uid, elo, games, life in elo_conn.execute(
            f"SELECT user_id, online_event_elo, {games_col}, online_elo FROM overall_standings"
        ).fetchall()
    }
    ladder = [(r[0], r[1]) for r in rows.values() if r[0] is not None]
    for side, uid in (("winner", winner_id), ("loser", loser_id)):
        elo, games, life = rows.get(uid, (1500, 0, 1500))
        out[f"{side}_lifetime_before"] = life if life is not None else 1500
        if event:
            elo = elo if elo is not None else 1500
            out[f"{side}_event_before"] = elo
            out[f"{side}_event_rank"] = _rank_of(elo, games, ladder, glicko)

    if event and event.get("elo_mode") == "avatar" and winner_avatar and loser_avatar \
            and _table_exists(elo_conn, "event_avatar_standings"):
        entries = elo_conn.execute(
            "SELECT user_id, avatar, event_elo, games_played FROM event_avatar_standings WHERE event_id = ?",
            (event["event_id"],),
        ).fetchall()
        lookup = {(u, a): (e, g) for u, a, e, g in entries}
        others = [(e, g) for _, _, e, g in entries if e is not None]
        for side, uid, avatar in (("winner", winner_id, winner_avatar), ("loser", loser_id, loser_avatar)):
            elo, games = lookup.get((uid, avatar), (1500, 0))
            out[f"{side}_avatar_before"] = elo
            out[f"{side}_avatar_rank"] = _rank_of(elo, games, others, glicko)
    return out


# --- Rebuilding a season -----------------------------------------------------


def season_matches(match_conn, event) -> list[dict]:
    """The season's rated Glicko-2 matches, oldest first."""
    conn_factory = match_conn.row_factory
    match_conn.row_factory = sqlite3.Row
    try:
        params = [event["event_id"]]
        table = live_match_table(match_conn)
        cols = _columns(match_conn, table)
        lifetime = ", ".join(
            c if c in cols else f"NULL AS {c}" for c in ("winner_lifetime_before", "loser_lifetime_before")
        )
        rows = match_conn.execute(
            f"""SELECT rowid AS row_id, winner_id, losser_id, winner_display_name,
                       losser_display_name, timestamp, winner_avatar, loser_avatar, {lifetime}
                FROM {table}
                WHERE event_id = ? AND rating_system = '{GLICKO2}'
                  AND (match_type IS NULL OR match_type NOT IN
                       ({", ".join(f"'{t}'" for t in _NON_RATED_TYPES)}))
                  AND (source IS NULL OR source NOT IN
                       ({", ".join(f"'{s}'" for s in _NON_SEASON_SOURCES)}))
                ORDER BY timestamp ASC, rowid ASC""",
            params,
        ).fetchall()
    finally:
        match_conn.row_factory = conn_factory
    return [dict(r) for r in rows]


def rebuild_season(elo_conn, match_conn, event, now: str | None = None) -> dict:
    """Replay a Glicko-2 season from its matches and admin resets, and rewrite it.

    Rewrites every player's season rating, the season's avatar entries and
    each match's change columns. Does not commit either connection.
    Returns {"matches": n, "players": n, "entries": n, "moved": {key: (before, after)}}.
    """
    if not is_glicko2(event):
        raise ValueError("rebuild_season only rebuilds Glicko-2 seasons")
    event_id = event["event_id"]
    avatar_mode = event.get("elo_mode") == "avatar"
    matches = season_matches(match_conn, event)
    adjustments = elo_conn.execute(
        "SELECT user_id, avatar, rating, created_at, "
        f"{_adjustment_values(elo_conn, 'event_rating_adjustments')} "
        "FROM event_rating_adjustments WHERE event_id = ? ORDER BY created_at, adjustment_id",
        (event_id,),
    ).fetchall()

    # Merge matches and resets into one timeline (a reset at the same moment goes first)
    timeline = [(str(a[3]), 0, i, "adj", a) for i, a in enumerate(adjustments)]
    timeline += [(str(m["timestamp"]), 1, i, "match", m) for i, m in enumerate(matches)]
    backfill = lifetime_backfill_matches(elo_conn)
    timeline += [(str(m["timestamp"]), 1, -len(backfill) + i, "backfill", m) for i, m in enumerate(backfill)]
    timeline.sort(key=lambda item: (item[0], item[1], item[2]))

    pauses = load_decay_pauses(elo_conn)
    players: dict[int, Rating] = {}
    avatars: dict[tuple[int, str], Rating] = {}
    player_games: dict[int, int] = {}
    avatar_games: dict[tuple[int, str], int] = {}
    names: dict[int, str] = {}
    match_updates = []
    for at, _, _, kind, item in timeline:
        if kind == "adj":
            user_id, avatar, rating, created_at, rd, vol, keep = item
            rating = None if keep else rating
            if avatar:
                key = (user_id, avatar)
                avatars[key] = manual_set(avatars.get(key, Rating()), rating, created_at, rd, vol)
            else:
                players[user_id] = manual_set(players.get(user_id, Rating()), rating, created_at, rd, vol)
            continue
        m = item
        w, l = m["winner_id"], m["losser_id"]
        if kind == "backfill":
            # A Seasons 1-8 game: only the two lifetime avatar entries move
            wk, lk = (_entry_id(w), m["winner_avatar"]), (_entry_id(l), m["loser_avatar"])
            avatar_entries[wk], avatar_entries[lk] = play_lifetime(
                avatar_entries.get(wk, Rating()), avatar_entries.get(lk, Rating()), m["timestamp"]
            )
            avatar_games[wk] = avatar_games.get(wk, 0) + 1
            avatar_games[lk] = avatar_games.get(lk, 0) + 1
            backfill_names[wk], backfill_names[lk] = m["winner_display_name"], m["losser_display_name"]
            continue
        names[w], names[l] = m["winner_display_name"], m["losser_display_name"]
        w_before, l_before = players.get(w, Rating()), players.get(l, Rating())
        ladder = [(e.display, player_games.get(u, 0)) for u, e in players.items()]
        snapshot = [w_before.display, l_before.display,
                    _rank_of(w_before.display, player_games.get(w, 0), ladder, True),
                    _rank_of(l_before.display, player_games.get(l, 0), ladder, True),
                    None, None, None, None]
        # Lifetime ratings going into the game were saved on the match row
        cushion = upset_cushion(m.get("winner_lifetime_before"), m.get("loser_lifetime_before"),
                                m["timestamp"])
        players[w], players[l] = play(w_before, l_before, m["timestamp"], cushion)
        player_games[w] = player_games.get(w, 0) + 1
        player_games[l] = player_games.get(l, 0) + 1
        change = [players[w].display - w_before.display, players[l].display - l_before.display,
                  None, None, None, None, player_games[w], player_games[l], None, None]
        if avatar_mode and m["winner_avatar"] and m["loser_avatar"]:
            wk, lk = (w, m["winner_avatar"]), (l, m["loser_avatar"])
            # Inactivity decay owed at this game comes off first (as apply_match does)
            at_ts = m["timestamp"]
            wa_before = decayed(avatars.get(wk, Rating()), avatar_games.get(wk, 0), at_ts,
                                pauses.get(str(w), ()))
            la_before = decayed(avatars.get(lk, Rating()), avatar_games.get(lk, 0), at_ts,
                                pauses.get(str(l), ()))
            entries = [(decayed(e, avatar_games.get(k, 0), at_ts, pauses.get(str(k[0]), ())).display,
                        avatar_games.get(k, 0))
                       for k, e in avatars.items()]
            snapshot[4:] = [wa_before.display, la_before.display,
                            _rank_of(wa_before.display, avatar_games.get(wk, 0), entries, True),
                            _rank_of(la_before.display, avatar_games.get(lk, 0), entries, True)]
            avatars[wk], avatars[lk] = play(wa_before, la_before, m["timestamp"], cushion)
            avatar_games[wk] = avatar_games.get(wk, 0) + 1
            avatar_games[lk] = avatar_games.get(lk, 0) + 1
            change[2:6] = [avatars[wk].display - wa_before.display, avatars[lk].display - la_before.display,
                           avatars[wk].display, avatars[lk].display]
            change[8:10] = [avatar_games[wk], avatar_games[lk]]
        match_updates.append((*change, *snapshot, m["row_id"]))

    # event_k is the Elo K a match was played at; a Glicko-2 match has none
    table = live_match_table(match_conn)
    clear_k = ", event_k = NULL" if "event_k" in _columns(match_conn, table) else ""
    match_conn.executemany(
        f"UPDATE {table} SET winner_elo_change = ?, loser_elo_change = ?, "
        "winner_avatar_elo_change = ?, loser_avatar_elo_change = ?, "
        f"winner_avatar_elo_after = ?, loser_avatar_elo_after = ?, "
        "winner_event_games = ?, loser_event_games = ?, "
        "winner_avatar_games = ?, loser_avatar_games = ?, "
        "winner_event_before = ?, loser_event_before = ?, winner_event_rank = ?, loser_event_rank = ?, "
        "winner_avatar_before = ?, loser_avatar_before = ?, winner_avatar_rank = ?, loser_avatar_rank = ?"
        f"{clear_k} WHERE rowid = ?",
        match_updates,
    )

    # Player ladder: everyone back to the start, then the replayed ratings
    before = {
        uid: elo for uid, elo in elo_conn.execute(
            "SELECT user_id, online_event_elo FROM overall_standings"
        ).fetchall()
    }
    elo_conn.execute(
        "UPDATE overall_standings SET online_event_elo = 1500, online_event_games = 0, "
        "online_event_rating = NULL, online_event_rd = NULL, online_event_vol = NULL, "
        "online_event_last_at = NULL"
    )
    for uid, entry in players.items():
        elo_conn.execute(
            "INSERT OR IGNORE INTO overall_standings (user_id, user_display_name) VALUES (?, ?)",
            (uid, names.get(uid)),
        )
        elo_conn.execute(
            """UPDATE overall_standings SET online_event_elo = ?, online_event_games = ?,
                   online_event_rating = ?, online_event_rd = ?, online_event_vol = ?,
                   online_event_last_at = ?
               WHERE user_id = ?""",
            (entry.display, player_games.get(uid, 0), entry.rating, entry.rd, entry.vol,
             entry.last_at, uid),
        )
    moved = {
        uid: (before.get(uid, 1500), entry.display)
        for uid, entry in players.items()
        if before.get(uid, 1500) != entry.display
    }

    if avatar_mode:
        # Decay owed from each entry's last game up to now (or the season's end)
        until = decay_until(event, now)
        avatars = {k: decayed(e, avatar_games.get(k, 0), until, pauses.get(str(k[0]), ()))
                   for k, e in avatars.items()}
        decay_col = _decay_col(elo_conn) != "0"
        avatar_names = {
            (row[0], row[1]): row[2] for row in elo_conn.execute(
                "SELECT user_id, avatar, user_display_name FROM event_avatar_standings WHERE event_id = ?",
                (event_id,),
            ).fetchall()
        }
        warned = {}
        if "decay_warned_for" in _columns(elo_conn, "event_avatar_standings"):
            warned = {
                (row[0], row[1]): row[2] for row in elo_conn.execute(
                    "SELECT user_id, avatar, decay_warned_for FROM event_avatar_standings "
                    "WHERE event_id = ? AND decay_warned_for IS NOT NULL",
                    (event_id,),
                ).fetchall()
            }
        elo_conn.execute("DELETE FROM event_avatar_standings WHERE event_id = ?", (event_id,))
        elo_conn.executemany(
            """INSERT INTO event_avatar_standings
                   (event_id, user_id, avatar, user_display_name, event_elo, games_played,
                    last_played_at, rating, rd, vol)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (event_id, uid, avatar, names.get(uid) or avatar_names.get((uid, avatar)),
                 entry.display, avatar_games.get((uid, avatar), 0), entry.last_at,
                 entry.rating, entry.rd, entry.vol)
                for (uid, avatar), entry in avatars.items()
            ],
        )
        if warned:
            elo_conn.executemany(
                "UPDATE event_avatar_standings SET decay_warned_for = ? "
                "WHERE event_id = ? AND user_id = ? AND avatar = ?",
                [(w, event_id, uid, avatar) for (uid, avatar), w in warned.items()],
            )
        if decay_col:
            elo_conn.executemany(
                "UPDATE event_avatar_standings SET decay_points = ? "
                "WHERE event_id = ? AND user_id = ? AND avatar = ?",
                [(entry.decay, event_id, uid, avatar)
                 for (uid, avatar), entry in avatars.items() if entry.decay],
            )

    return {
        "matches": len(matches),
        "players": len(players),
        "entries": len(avatars) if avatar_mode else len(players),
        "moved": moved,
    }


# --- Lifetime ladder ---------------------------------------------------------

LIFETIME_SETTING = "lifetime_rating_system"
LIFETIME_SINCE_SETTING = "lifetime_glicko2_since"


def ensure_lifetime_schema(conn: sqlite3.Connection) -> None:
    _add_columns(conn, "overall_standings", (
        ("legacy_online_elo", "INTEGER"),  # Elo lifetime frozen at the switch (Seasons 1-8)
        ("online_rating", "REAL"),
        ("online_rd", "REAL"),
        ("online_vol", "REAL"),
        ("online_last_at", "TEXT"),
        ("online_games", "INTEGER DEFAULT 0"),
    ))
    conn.execute(
        "CREATE TABLE IF NOT EXISTS rating_settings (key TEXT PRIMARY KEY, value TEXT)"
    )
    # Lifetime avatar ELO: one Glicko-2 entry per player and avatar, never reset
    conn.execute(
        """CREATE TABLE IF NOT EXISTS lifetime_avatar_standings (
               user_id           INTEGER NOT NULL,
               avatar            TEXT    NOT NULL,
               user_display_name TEXT,
               elo               INTEGER NOT NULL DEFAULT 1500,
               rating            REAL,
               rd                REAL,
               vol               REAL,
               last_at           TEXT,
               games             INTEGER NOT NULL DEFAULT 0,
               PRIMARY KEY (user_id, avatar)
           )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS lifetime_rating_adjustments (
               adjustment_id INTEGER PRIMARY KEY AUTOINCREMENT,
               user_id       INTEGER NOT NULL,
               rating        REAL    NOT NULL,
               created_at    TEXT    NOT NULL
           )"""
    )
    # avatar: a lifetime avatar entry's set (NULL = the player's lifetime rating)
    _add_columns(conn, "lifetime_rating_adjustments", (("avatar", "TEXT"), *ADJUSTMENT_EXTRA_COLUMNS))
    # Seasons 1-8 Ranked games fed into lifetime avatar entries (Bruce,
    # 2027-01-01). Those games were rated on Elo and sit in the archive; the
    # backfill script saves each one whose two Avatars it could read, once, and
    # every lifetime rebuild replays them before the Glicko-2 games. They move
    # only lifetime avatar entries: the player lifetime ladder still starts at
    # Season 9 (Legacy ELO keeps Seasons 1-8).
    conn.execute(
        """CREATE TABLE IF NOT EXISTS lifetime_avatar_backfill (
               archive_match_id INTEGER PRIMARY KEY,
               event_id         INTEGER,
               timestamp        TEXT    NOT NULL,
               winner_id        INTEGER NOT NULL,
               winner_name      TEXT,
               winner_avatar    TEXT    NOT NULL,
               loser_id         INTEGER NOT NULL,
               loser_name       TEXT,
               loser_avatar     TEXT    NOT NULL
           )"""
    )


def _setting(elo_conn, key):
    if not _table_exists(elo_conn, "rating_settings"):
        return None
    row = elo_conn.execute("SELECT value FROM rating_settings WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def lifetime_is_glicko2(elo_conn: sqlite3.Connection) -> bool:
    """True once the lifetime ladder has moved to Glicko-2 (first Glicko-2 season on)."""
    return _setting(elo_conn, LIFETIME_SETTING) == GLICKO2


def freeze_lifetime(elo_conn: sqlite3.Connection, at: str | None = None) -> bool:
    """Keep everyone's Elo lifetime as Legacy ELO and restart lifetime at 1500 on Glicko-2.

    Runs once, when the first Glicko-2 season starts. Returns True if it ran now.
    Does not commit.
    """
    ensure_lifetime_schema(elo_conn)
    if lifetime_is_glicko2(elo_conn):
        return False
    at = at or datetime.datetime.now().isoformat()
    if _table_exists(elo_conn, "overall_standings"):
        elo_conn.execute(
            """UPDATE overall_standings SET
                   legacy_online_elo = COALESCE(online_elo, 1500),
                   online_elo = 1500, online_rating = NULL, online_rd = NULL,
                   online_vol = NULL, online_last_at = NULL, online_games = 0"""
        )
    elo_conn.executemany(
        "INSERT OR REPLACE INTO rating_settings (key, value) VALUES (?, ?)",
        ((LIFETIME_SETTING, GLICKO2), (LIFETIME_SINCE_SETTING, at)),
    )
    return True


def load_lifetime(elo_conn, user_id) -> Rating:
    row = elo_conn.execute(
        "SELECT online_rating, online_rd, online_vol, online_last_at FROM overall_standings "
        "WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    if not row or row[0] is None:
        return Rating()
    return Rating(row[0], row[1] or START_RD, row[2] or START_VOL, row[3])


def _save_lifetime(elo_conn, user_id, name, entry: Rating, games_delta=1):
    elo_conn.execute(
        "INSERT OR IGNORE INTO overall_standings (user_id, user_display_name) VALUES (?, ?)",
        (user_id, name),
    )
    elo_conn.execute(
        """UPDATE overall_standings SET
               online_elo = ?, online_rating = ?, online_rd = ?, online_vol = ?,
               online_last_at = ?, online_games = COALESCE(online_games, 0) + ?,
               user_display_name = COALESCE(?, user_display_name)
           WHERE user_id = ?""",
        (entry.display, entry.rating, entry.rd, entry.vol, entry.last_at, games_delta, name, user_id),
    )


def _staked(before: Rating, after: Rating, mult) -> Rating:
    """A ladder challenge's stakes scale how far the rating moves."""
    if mult is None or mult == 1:
        return after
    return Rating(before.rating + (after.rating - before.rating) * mult, after.rd, after.vol, after.last_at)


def play_lifetime(w_before: Rating, l_before: Rating, at: str, winner_mult=1.0, loser_mult=1.0):
    w_after, l_after = play(w_before, l_before, at)
    return _staked(w_before, w_after, winner_mult), _staked(l_before, l_after, loser_mult)


def apply_lifetime_match(elo_conn, winner_id, winner_name, loser_id, loser_name, at,
                         winner_mult=1.0, loser_mult=1.0) -> dict:
    """Rate one new match on the Glicko-2 lifetime ladder. Does not commit.

    The caller marks the match row ``lifetime_system = 'glicko2'`` with the
    changes and multipliers returned, so a rebuild replays it.
    """
    w_before, l_before = load_lifetime(elo_conn, winner_id), load_lifetime(elo_conn, loser_id)
    w_after, l_after = play_lifetime(w_before, l_before, at, winner_mult, loser_mult)
    _save_lifetime(elo_conn, winner_id, winner_name, w_after)
    _save_lifetime(elo_conn, loser_id, loser_name, l_after)
    return {
        "winner_change": w_after.display - w_before.display,
        "loser_change": l_after.display - l_before.display,
        "winner_rating": w_after.display,
        "loser_rating": l_after.display,
        "winner_games": lifetime_games(elo_conn, winner_id),
        "loser_games": lifetime_games(elo_conn, loser_id),
    }


def lifetime_games(elo_conn, user_id) -> int:
    row = elo_conn.execute(
        "SELECT online_games FROM overall_standings WHERE user_id = ?", (user_id,)
    ).fetchone()
    return (row[0] or 0) if row else 0


def load_lifetime_avatar(elo_conn, user_id, avatar) -> Rating:
    row = elo_conn.execute(
        "SELECT rating, rd, vol, last_at FROM lifetime_avatar_standings WHERE user_id = ? AND avatar = ?",
        (user_id, avatar),
    ).fetchone()
    if not row or row[0] is None:
        return Rating()
    return Rating(row[0], row[1] or START_RD, row[2] or START_VOL, row[3])


def _save_lifetime_avatar(elo_conn, user_id, name, avatar, entry: Rating) -> int:
    elo_conn.execute(
        """INSERT INTO lifetime_avatar_standings
               (user_id, avatar, user_display_name, elo, rating, rd, vol, last_at, games)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
           ON CONFLICT (user_id, avatar) DO UPDATE SET
               user_display_name = COALESCE(excluded.user_display_name, user_display_name),
               elo = excluded.elo, rating = excluded.rating, rd = excluded.rd,
               vol = excluded.vol, last_at = excluded.last_at, games = games + 1""",
        (user_id, avatar, name, entry.display, entry.rating, entry.rd, entry.vol, entry.last_at),
    )
    return elo_conn.execute(
        "SELECT games FROM lifetime_avatar_standings WHERE user_id = ? AND avatar = ?", (user_id, avatar)
    ).fetchone()[0]


def apply_lifetime_avatar_match(elo_conn, winner_id, winner_name, winner_avatar,
                                loser_id, loser_name, loser_avatar, at,
                                winner_mult=1.0, loser_mult=1.0) -> dict:
    """Rate one match on the two players' lifetime avatar entries. Does not commit.

    Returns the AVATAR_LIFETIME_COLUMNS values for the match record.
    """
    ensure_lifetime_schema(elo_conn)
    w_before = load_lifetime_avatar(elo_conn, winner_id, winner_avatar)
    l_before = load_lifetime_avatar(elo_conn, loser_id, loser_avatar)
    w_after, l_after = play_lifetime(w_before, l_before, at, winner_mult, loser_mult)
    w_games = _save_lifetime_avatar(elo_conn, winner_id, winner_name, winner_avatar, w_after)
    l_games = _save_lifetime_avatar(elo_conn, loser_id, loser_name, loser_avatar, l_after)
    return {
        "winner_avatar_lifetime_change": w_after.display - w_before.display,
        "loser_avatar_lifetime_change": l_after.display - l_before.display,
        "winner_avatar_lifetime_after": w_after.display,
        "loser_avatar_lifetime_after": l_after.display,
        "winner_avatar_lifetime_before": w_before.display,
        "loser_avatar_lifetime_before": l_before.display,
        "winner_avatar_lifetime_games": w_games,
        "loser_avatar_lifetime_games": l_games,
    }


def add_lifetime_adjustment(elo_conn, user_id, name, rating, at=None,
                            avatar=None, rd=None, vol=None) -> Rating:
    """An admin reset of a Glicko-2 lifetime rating, kept so rebuilds apply it again.

    Keeps the player's uncertainty (``manual_set``) unless ``rd`` is given;
    ``rating=None`` leaves the rating as it is. With ``avatar`` it sets that
    lifetime avatar entry instead of the player's lifetime rating. Returns the
    entry as set. Does not commit.
    """
    at = at or datetime.datetime.now().isoformat()
    ensure_lifetime_schema(elo_conn)
    current = load_lifetime_avatar(elo_conn, user_id, avatar) if avatar else load_lifetime(elo_conn, user_id)
    entry = manual_set(current, rating, at, rd, vol)
    elo_conn.execute(
        "INSERT INTO lifetime_rating_adjustments "
        "(user_id, rating, created_at, avatar, rd, vol, keep_rating) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (user_id, entry.rating, at, avatar,
         None if rd is None else entry.rd, None if vol is None else entry.vol,
         1 if rating is None else 0),
    )
    if avatar:
        elo_conn.execute(
            """INSERT INTO lifetime_avatar_standings
                   (user_id, avatar, user_display_name, elo, rating, rd, vol, last_at, games)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
               ON CONFLICT (user_id, avatar) DO UPDATE SET
                   user_display_name = COALESCE(excluded.user_display_name, user_display_name),
                   elo = excluded.elo, rating = excluded.rating, rd = excluded.rd,
                   vol = excluded.vol, last_at = excluded.last_at""",
            (user_id, avatar, name, entry.display, entry.rating, entry.rd, entry.vol, entry.last_at),
        )
    else:
        _save_lifetime(elo_conn, user_id, name, entry, games_delta=0)
    return entry


def lifetime_matches(match_conn) -> list[dict]:
    """Every match rated on the Glicko-2 lifetime ladder, oldest first."""
    table = live_match_table(match_conn)
    if "lifetime_system" not in _columns(match_conn, table):
        return []
    conn_factory = match_conn.row_factory
    match_conn.row_factory = sqlite3.Row
    try:
        rows = match_conn.execute(
            f"""SELECT rowid AS row_id, winner_id, losser_id, winner_display_name,
                       losser_display_name, timestamp, winner_lifetime_mult, loser_lifetime_mult,
                       winner_avatar, loser_avatar
                FROM {table} WHERE lifetime_system = '{GLICKO2}'
                ORDER BY timestamp ASC, rowid ASC"""
        ).fetchall()
    finally:
        match_conn.row_factory = conn_factory
    return [dict(r) for r in rows]


def _entry_id(user_id):
    """A player id as lifetime_avatar_standings keeps it (INTEGER), so a Season 9
    game and a Seasons 1-8 game of one player land on the same entry even when
    one table stored the id as text."""
    try:
        return int(user_id)
    except (TypeError, ValueError):
        return user_id


def lifetime_backfill_matches(elo_conn) -> list[dict]:
    """Seasons 1-8 games saved for the lifetime avatar entries, oldest first."""
    if not _table_exists(elo_conn, "lifetime_avatar_backfill"):
        return []
    rows = elo_conn.execute(
        """SELECT archive_match_id, timestamp, winner_id, winner_name, winner_avatar,
                  loser_id, loser_name, loser_avatar
           FROM lifetime_avatar_backfill ORDER BY timestamp ASC, archive_match_id ASC"""
    ).fetchall()
    keys = ("archive_match_id", "timestamp", "winner_id", "winner_display_name", "winner_avatar",
            "losser_id", "losser_display_name", "loser_avatar")
    return [dict(zip(keys, r)) for r in rows]


def rebuild_lifetime(elo_conn, match_conn) -> dict:
    """Replay the Glicko-2 lifetime ladder from its matches and admin resets.

    Rewrites everyone's lifetime rating, every lifetime avatar entry and each
    match's lifetime changes. Legacy ELO is never touched. Does not commit.
    """
    if not lifetime_is_glicko2(elo_conn):
        raise ValueError("the lifetime ladder is still Elo")
    matches = lifetime_matches(match_conn)
    have = _columns(elo_conn, "lifetime_rating_adjustments")
    adjustments = elo_conn.execute(
        f"SELECT user_id, rating, created_at, {'avatar' if 'avatar' in have else 'NULL'}, "
        f"{_adjustment_values(elo_conn, 'lifetime_rating_adjustments')} "
        "FROM lifetime_rating_adjustments ORDER BY created_at, adjustment_id"
    ).fetchall()
    timeline = [(str(a[2]), 0, i, "adj", a) for i, a in enumerate(adjustments)]
    timeline += [(str(m["timestamp"]), 1, i, "match", m) for i, m in enumerate(matches)]
    backfill = lifetime_backfill_matches(elo_conn)
    timeline += [(str(m["timestamp"]), 1, -len(backfill) + i, "backfill", m) for i, m in enumerate(backfill)]
    timeline.sort(key=lambda item: (item[0], item[1], item[2]))

    players: dict[int, Rating] = {}
    games: dict[int, int] = {}
    names: dict[int, str] = {}
    updates = []
    avatar_entries: dict[tuple[int, str], Rating] = {}
    avatar_games: dict[tuple[int, str], int] = {}
    avatar_names: dict[tuple[int, str], str] = {}
    avatar_updates = []
    backfill_names: dict[tuple[int, str], str] = {}
    for _, _, _, kind, item in timeline:
        if kind == "adj":
            user_id, rating, created_at, avatar, rd, vol, keep = item
            rating = None if keep else rating
            if avatar:
                key = (user_id, avatar)
                avatar_entries[key] = manual_set(avatar_entries.get(key, Rating()), rating, created_at, rd, vol)
            else:
                players[user_id] = manual_set(players.get(user_id, Rating()), rating, created_at, rd, vol)
            continue
        m = item
        w, l = m["winner_id"], m["losser_id"]
        if kind == "backfill":
            # A Seasons 1-8 game: only the two lifetime avatar entries move
            wk, lk = (_entry_id(w), m["winner_avatar"]), (_entry_id(l), m["loser_avatar"])
            avatar_entries[wk], avatar_entries[lk] = play_lifetime(
                avatar_entries.get(wk, Rating()), avatar_entries.get(lk, Rating()), m["timestamp"]
            )
            avatar_games[wk] = avatar_games.get(wk, 0) + 1
            avatar_games[lk] = avatar_games.get(lk, 0) + 1
            backfill_names[wk], backfill_names[lk] = m["winner_display_name"], m["losser_display_name"]
            continue
        names[w], names[l] = m["winner_display_name"], m["losser_display_name"]
        w_before, l_before = players.get(w, Rating()), players.get(l, Rating())
        players[w], players[l] = play_lifetime(
            w_before, l_before, m["timestamp"], m["winner_lifetime_mult"], m["loser_lifetime_mult"]
        )
        games[w] = games.get(w, 0) + 1
        games[l] = games.get(l, 0) + 1
        if m["winner_avatar"] and m["loser_avatar"]:
            wk, lk = (_entry_id(w), m["winner_avatar"]), (_entry_id(l), m["loser_avatar"])
            wa_before, la_before = avatar_entries.get(wk, Rating()), avatar_entries.get(lk, Rating())
            avatar_entries[wk], avatar_entries[lk] = play_lifetime(
                wa_before, la_before, m["timestamp"], m["winner_lifetime_mult"], m["loser_lifetime_mult"]
            )
            avatar_games[wk] = avatar_games.get(wk, 0) + 1
            avatar_games[lk] = avatar_games.get(lk, 0) + 1
            avatar_names[wk], avatar_names[lk] = names[w], names[l]
            avatar_updates.append((
                avatar_entries[wk].display - wa_before.display, avatar_entries[lk].display - la_before.display,
                avatar_entries[wk].display, avatar_entries[lk].display,
                wa_before.display, la_before.display, avatar_games[wk], avatar_games[lk], m["row_id"],
            ))
        w_change = players[w].display - w_before.display
        l_change = players[l].display - l_before.display
        updates.append((w_change, l_change, players[w].display, players[l].display,
                        games[w], games[l], w_before.display, l_before.display, m["row_id"]))

    table = live_match_table(match_conn)
    cols = _columns(match_conn, table)
    if "winner_lifetime_elo_after" in cols:
        match_conn.executemany(
            f"UPDATE {table} SET winner_lifetime_elo_change = ?, loser_lifetime_elo_change = ?, "
            "winner_lifetime_elo_after = ?, loser_lifetime_elo_after = ?, "
            "winner_lifetime_games = ?, loser_lifetime_games = ?, "
            "winner_lifetime_before = ?, loser_lifetime_before = ? WHERE rowid = ?",
            updates,
        )
    else:
        match_conn.executemany(
            f"UPDATE {table} SET winner_lifetime_elo_change = ?, loser_lifetime_elo_change = ?, "
            "winner_lifetime_games = ?, loser_lifetime_games = ?, "
            "winner_lifetime_before = ?, loser_lifetime_before = ? WHERE rowid = ?",
            [(u[0], u[1], u[4], u[5], u[6], u[7], u[8]) for u in updates],
        )

    if "winner_avatar_lifetime_change" in cols:
        match_conn.executemany(
            f"UPDATE {table} SET {' = ?, '.join(AVATAR_LIFETIME_COLUMNS)} = ? WHERE rowid = ?",
            avatar_updates,
        )
    lifetime_avatar_names = {
        (row[0], row[1]): row[2] for row in elo_conn.execute(
            "SELECT user_id, avatar, user_display_name FROM lifetime_avatar_standings"
        ).fetchall()
    }
    # Entries played only in Seasons 1-8 take the player's current name
    current_names = dict(elo_conn.execute(
        "SELECT user_id, user_display_name FROM overall_standings"
    ).fetchall())
    elo_conn.execute("DELETE FROM lifetime_avatar_standings")
    elo_conn.executemany(
        """INSERT INTO lifetime_avatar_standings
               (user_id, avatar, user_display_name, elo, rating, rd, vol, last_at, games)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (uid, avatar, avatar_names.get((uid, avatar)) or lifetime_avatar_names.get((uid, avatar))
             or current_names.get(uid) or backfill_names.get((uid, avatar)),
             e.display, e.rating, e.rd, e.vol, e.last_at, avatar_games.get((uid, avatar), 0))
            for (uid, avatar), e in avatar_entries.items()
        ],
    )

    existing = {row[0] for row in elo_conn.execute("SELECT user_id FROM overall_standings")}
    elo_conn.execute(
        "UPDATE overall_standings SET online_elo = 1500, online_rating = NULL, online_rd = NULL, "
        "online_vol = NULL, online_last_at = NULL, online_games = 0"
    )
    for uid, entry in players.items():
        if uid not in existing and not games.get(uid):
            continue  # a removed player's reset alone doesn't bring them back
        elo_conn.execute(
            "INSERT OR IGNORE INTO overall_standings (user_id, user_display_name) VALUES (?, ?)",
            (uid, names.get(uid)),
        )
        elo_conn.execute(
            """UPDATE overall_standings SET online_elo = ?, online_rating = ?, online_rd = ?,
                   online_vol = ?, online_last_at = ?, online_games = ? WHERE user_id = ?""",
            (entry.display, entry.rating, entry.rd, entry.vol, entry.last_at, games.get(uid, 0), uid),
        )
    return {"matches": len(matches), "players": len(players), "backfill": len(backfill)}


def rebuild_after_fix(elo_conn, match_conn, event) -> dict:
    """After any change to past matches: replay whatever is rated by Glicko-2.

    The running season (if it is a Glicko-2 season) and the lifetime ladder
    (once it is Glicko-2). Elo ladders are left to the caller. Does not commit.
    """
    out = {}
    # Lifetime first: it rewrites each game's lifetime-before numbers, which
    # the season's upset cushion reads
    if lifetime_is_glicko2(elo_conn):
        out["lifetime"] = rebuild_lifetime(elo_conn, match_conn)
    if is_glicko2(event):
        out["season"] = rebuild_season(elo_conn, match_conn, event)
    return out
