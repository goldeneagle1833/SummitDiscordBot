"""Estimated queue wait for a Skill matching range (profile Queue Settings).

The estimates are worked out ahead of time and saved in a small table
(``SKILL_WAIT_DB_PATH``), so moving the sliders is a quick lookup. A
background job rebuilds the table every ``REFRESH_DAYS`` days.

How a build works: it replays the bot's real queue log (queue_waits in
match_records.db) for the last ``DAYS`` days. Each logged wait is one player
who was in the queue from ``joined_at`` to ``ended_at``. We pretend a player
of a given rating joined at many real join times and find how long until
someone in the queue is close enough in rating under the range, which widens
by 10 every 10 seconds like the bot (cogs/lfg/skill_match.py). Opponents who
turned Skill matching on also need the gap to fit their own range. That is
done for every rating band (50 points), every starting range and a grid of
max ranges; a lookup in between two saved max ranges blends the two.

It is an estimate: the replay ignores voice choices, blocks and players who
were paired with someone else first, and uses each player's rating now.
"""

import bisect
import fcntl
import logging
import math
import os
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone

import numpy as np

import webapp_config
from repositories.skill_match_repo import (
    DEFAULT_MAX_GAP,
    DEFAULT_START_GAP,
    LARGEST_MAX_GAP,
    MAX_START_GAP,
    MIN_START_GAP,
    RANGE_STEP,
    SkillMatchRepository,
)

logger = logging.getLogger(__name__)

DAYS = 14
REFRESH_DAYS = 3
HORIZON_SECONDS = 30 * 60  # the usual longest LFG time
WIDEN_STEP = 10
WIDEN_EVERY_SECONDS = 10
MAX_SAMPLES = 1000
LOOKBACK_SECONDS = 2 * 3600  # longest wait we look back for at a join time
QUEUES = ("ranked", "unranked", "testing")
START_RATING = 1500
RATING_BAND = 50
RATING_LOW, RATING_HIGH = 1000, 2300
MAX_GRID_STEP = 50
OFF = 0  # start_gap/max_gap 0 = Skill matching off

STARTS = list(range(MIN_START_GAP, MAX_START_GAP + 1, RANGE_STEP))


def max_grid(start: int) -> list[int]:
    """Saved max ranges for a starting range: the start itself, then every 50 above it."""
    return [start] + [m for m in range(MAX_GRID_STEP, LARGEST_MAX_GAP + 1, MAX_GRID_STEP) if m > start]


def band(rating: float) -> int:
    """The 50-point rating band a rating falls in (clamped to the saved bands)."""
    r = min(RATING_HIGH, max(RATING_LOW, rating))
    return int(round(r / RATING_BAND) * RATING_BAND)


def needed_wait(gap: float, start_gap: int, max_gap: int) -> float | None:
    """Seconds of waiting until ``gap`` fits this range; None if it never does."""
    if gap <= start_gap:
        return 0.0
    if gap > max_gap:
        return None
    return math.ceil((gap - start_gap) / WIDEN_STEP) * WIDEN_EVERY_SECONDS


# --- Storage ------------------------------------------------------------------


def _connect():
    conn = sqlite3.connect(str(webapp_config.SKILL_WAIT_DB_PATH), timeout=5)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS skill_wait_estimates (
            queue TEXT NOT NULL,
            rating_band INTEGER NOT NULL,
            start_gap INTEGER NOT NULL,
            max_gap INTEGER NOT NULL,
            median_seconds REAL,
            p90_seconds REAL,
            found_share REAL,
            PRIMARY KEY (queue, rating_band, start_gap, max_gap)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS skill_wait_builds (
            queue TEXT PRIMARY KEY,
            built_at TEXT NOT NULL,
            samples INTEGER NOT NULL,
            days INTEGER NOT NULL
        )
    """)
    return conn


def _save(queue, rows, samples):
    conn = _connect()
    try:
        with conn:
            conn.execute("DELETE FROM skill_wait_estimates WHERE queue = ?", (queue,))
            conn.executemany(
                "INSERT INTO skill_wait_estimates VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(queue, *r) for r in rows],
            )
            conn.execute(
                "INSERT OR REPLACE INTO skill_wait_builds VALUES (?, ?, ?, ?)",
                (queue, datetime.now(timezone.utc).isoformat(timespec="seconds"), samples, DAYS),
            )
    finally:
        conn.close()


def last_built() -> datetime | None:
    """When the oldest queue's estimates were last built (None = some queue never)."""
    conn = _connect()
    try:
        rows = conn.execute("SELECT queue, built_at FROM skill_wait_builds").fetchall()
    finally:
        conn.close()
    if {q for q, _ in rows} != set(QUEUES):
        return None
    return min(datetime.fromisoformat(b) for _, b in rows)


# --- Reading the log and ratings ---------------------------------------------


def _parse(stamp):
    try:
        return datetime.fromisoformat(str(stamp)).replace(tzinfo=None)
    except ValueError:
        return None


def _columns(conn, table):
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _ratings(queue: str, user_id=None) -> dict[str, tuple[float, str | None]]:
    """{user_id: (rating, avatar or None)}; everyone, or just ``user_id``.

    Ranked in an Avatar season uses each player's most-played avatar this
    season (the bot rates Ranked on the avatar queued with); otherwise the
    player's season rating.
    """
    from services.glicko2_season import get_event, is_glicko2
    from services.leaderboard import is_avatar_mode

    out: dict[str, tuple[float, str | None]] = {}
    one = "" if user_id is None else " AND user_id = ?"
    args = () if user_id is None else (str(user_id),)
    conn = sqlite3.connect(str(webapp_config.ELO_DB_PATH))
    try:
        event = get_event(conn)
        glicko = is_glicko2(event)
        cols = _columns(conn, "overall_standings")
        col = "online_event_rating" if glicko and "online_event_rating" in cols else "online_event_elo"
        if col in cols:
            for uid, value in conn.execute(
                f"SELECT user_id, {col} FROM overall_standings WHERE 1 = 1{one}", args
            ):
                if value is not None:
                    out[str(uid)] = (float(value), None)
        if queue != "testing" and event and is_avatar_mode(event):
            acols = _columns(conn, "event_avatar_standings")
            acol = "rating" if glicko and "rating" in acols else "event_elo"
            best: dict[str, tuple[int, float, str]] = {}
            for uid, avatar, value, games in conn.execute(
                f"SELECT user_id, avatar, {acol}, games_played FROM event_avatar_standings "
                f"WHERE event_id = ?{one}",
                (event["event_id"], *args),
            ):
                if value is None:
                    continue
                key = str(uid)
                if key not in best or (games or 0) > best[key][0]:
                    best[key] = (games or 0, float(value), avatar)
            for key, (_, value, avatar) in best.items():
                out[key] = (value, avatar)
        return out
    finally:
        conn.close()


def _waits(queue: str, since: datetime) -> list[tuple[datetime, datetime, str]]:
    """(joined, ended, user_id) for this queue's logged waits, by join time."""
    conn = sqlite3.connect(str(webapp_config.MATCH_RECORDS_DB_PATH))
    try:
        rows = conn.execute(
            "SELECT user_id, joined_at, ended_at FROM queue_waits WHERE queue_type = ? AND ended_at >= ?",
            (queue, since.isoformat()),
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()
    out = []
    for uid, joined, ended in rows:
        j, e = _parse(joined), _parse(ended)
        if j and e:
            out.append((j, max(e, j), str(uid)))
    out.sort(key=lambda r: r[0])
    return out


# --- Building -----------------------------------------------------------------


def _pairs(waits, ratings, opp_ranges, max_samples=MAX_SAMPLES):
    """Every (sample join, player in the queue then) pair, as numpy columns.

    Times are seconds from the sample join: ``a`` when the player is there
    (0 if already waiting), ``e0`` when the earlier of the two joined (<= 0),
    ``end`` when that player's wait ended.
    """
    joins = [w[0] for w in waits]
    n = len(waits)
    picks = list(range(n)) if n <= max_samples else [int(k * n / max_samples) for k in range(max_samples)]
    cols = {k: [] for k in ("s", "a", "e0", "end", "rating", "ostart", "omax")}
    for s, index in enumerate(picks):
        t0 = waits[index][0]
        lo = bisect.bisect_left(joins, t0 - timedelta(seconds=LOOKBACK_SECONDS))
        hi = bisect.bisect_right(joins, t0 + timedelta(seconds=HORIZON_SECONDS))
        for k in range(lo, hi):
            if k == index:
                continue
            joined, ended, uid = waits[k]
            if ended < t0:
                continue
            rel_join = (joined - t0).total_seconds()
            ostart, omax = opp_ranges.get(uid, (math.inf, math.inf))
            cols["s"].append(s)
            cols["a"].append(max(0.0, rel_join))
            cols["e0"].append(min(0.0, rel_join))
            cols["end"].append((ended - t0).total_seconds())
            cols["rating"].append(ratings.get(uid, (START_RATING, None))[0])
            cols["ostart"].append(ostart)
            cols["omax"].append(omax)
    arrays = {k: np.asarray(v, dtype=float) for k, v in cols.items()}
    arrays["s"] = arrays["s"].astype(int)
    return arrays, len(picks)


def _need(gap, start):
    """Seconds until each gap fits a range starting at ``start`` (inf start = no range, 0)."""
    finite = np.isfinite(start)
    over = np.maximum(gap - np.where(finite, start, 0.0), 0.0)
    return np.where(finite, np.ceil(over / WIDEN_STEP) * WIDEN_EVERY_SECONDS, 0.0)


def _summary(best, samples):
    if samples == 0:
        return None, None, None
    found = np.sort(best[np.isfinite(best)])
    share = round(len(found) / samples, 3)
    if len(found) == 0:
        return None, None, share

    def pct(q):
        return float(found[max(1, math.ceil(q * len(found))) - 1])

    return pct(0.5), pct(0.9), share


def _per_sample_min(values, s, samples):
    out = np.full(samples, np.inf)
    if len(values):
        np.minimum.at(out, s, values)
    return out


def build_queue(queue: str, now=None) -> int:
    """Work out and save every estimate for one queue. Returns rows saved."""
    now = now or datetime.now()
    waits = _waits(queue, now - timedelta(days=DAYS))
    ratings = _ratings(queue)
    repo = SkillMatchRepository()
    ranges = repo.all_ranges()
    opp_ranges = {uid: ranges.get(uid, (DEFAULT_START_GAP, DEFAULT_MAX_GAP)) for uid in repo.opted_in_ids()}
    p, samples = _pairs(waits, ratings, opp_ranges)
    rows = []
    if samples:
        s = p["s"]
        for rating_band in range(RATING_LOW, RATING_HIGH + 1, RATING_BAND):
            gap = np.abs(p["rating"] - rating_band)
            their_ok = gap <= p["omax"]
            their_need = _need(gap, p["ostart"])
            # Skill matching off: only opponents' own ranges apply
            wait = np.maximum(p["a"], p["e0"] + their_need)
            ok = their_ok & (wait <= p["end"]) & (wait <= HORIZON_SECONDS)
            rows.append((rating_band, OFF, OFF, *_summary(_per_sample_min(wait[ok], s[ok], samples), samples)))
            for start in STARTS:
                need = np.maximum(_need(gap, np.full_like(gap, start)), their_need)
                wait = np.maximum(p["a"], p["e0"] + need)
                ok_start = their_ok & (wait <= p["end"]) & (wait <= HORIZON_SECONDS)
                for top in max_grid(start):
                    ok = ok_start & (gap <= top)
                    best = _per_sample_min(wait[ok], s[ok], samples)
                    rows.append((rating_band, start, top, *_summary(best, samples)))
    _save(queue, rows, samples)
    return len(rows)


def build_all(now=None) -> dict[str, int]:
    out = {}
    for queue in QUEUES:
        started = time.monotonic()
        out[queue] = build_queue(queue, now)
        logger.info("Skill wait estimates for %s: %d rows in %.1f s", queue, out[queue], time.monotonic() - started)
    return out


# --- Lookup -------------------------------------------------------------------


def _row(conn, queue, rating_band, start, top):
    return conn.execute(
        "SELECT median_seconds, p90_seconds, found_share FROM skill_wait_estimates "
        "WHERE queue = ? AND rating_band = ? AND start_gap = ? AND max_gap = ?",
        (queue, rating_band, start, top),
    ).fetchone()


def _blend(lo, hi, weight):
    """Mix two saved rows (median, p90, found share); weight 0 = lo, 1 = hi."""
    if lo is None or hi is None or weight == 0:
        return lo or hi
    return tuple(None if x is None or y is None else x + (y - x) * weight for x, y in zip(lo, hi))


def _as_summary(row):
    if row is None:
        return None
    median, p90, share = row
    return {"median_seconds": median, "p90_seconds": p90, "found_share": share}


def estimate_wait(user_id: str, start_gap: int, max_gap: int, queue: str = "ranked") -> dict:
    """Saved estimate for this range at the player's rating, vs Skill matching off."""
    queue = queue if queue in QUEUES else "ranked"
    rating, avatar = _ratings(queue, user_id).get(str(user_id), (START_RATING, None))
    rating_band = band(rating)
    max_gap = max(max_gap, start_gap)
    grid = max_grid(start_gap)
    lo = max(m for m in grid if m <= max_gap)
    higher = [m for m in grid if m >= max_gap]
    hi = higher[0] if higher else lo
    weight = 0.0 if hi == lo else (max_gap - lo) / (hi - lo)
    conn = _connect()
    try:
        build = conn.execute(
            "SELECT built_at, samples, days FROM skill_wait_builds WHERE queue = ?", (queue,)
        ).fetchone()
        with_range = _blend(_row(conn, queue, rating_band, start_gap, lo),
                            _row(conn, queue, rating_band, start_gap, hi), weight)
        without = _row(conn, queue, rating_band, OFF, OFF)
    finally:
        conn.close()
    has_data = bool(build and build[1])
    return {
        "queue": queue,
        "rating": round(rating),
        "avatar": avatar,
        "start_gap": start_gap,
        "max_gap": max_gap,
        "ready": build is not None,
        "built_at": build[0] if build else None,
        "samples": build[1] if build else 0,
        "days": build[2] if build else DAYS,
        "horizon_seconds": HORIZON_SECONDS,
        "estimate": _as_summary(with_range) if has_data else None,
        "without_skill_matching": _as_summary(without) if has_data else None,
    }


# --- Background refresh ---------------------------------------------------------

CHECK_SECONDS = 6 * 3600
_started_pid = None
_start_lock = threading.Lock()


def refresh_if_due(now_utc=None) -> bool:
    """Rebuild when the saved estimates are missing or ``REFRESH_DAYS`` old."""
    now_utc = now_utc or datetime.now(timezone.utc)
    built = last_built()
    if built is not None and now_utc - built < timedelta(days=REFRESH_DAYS):
        return False
    build_all()
    return True


def _loop():
    lock_path = webapp_config.SKILL_WAIT_DB_PATH.with_suffix(".lock")
    time.sleep(90)  # let the worker finish starting
    while True:
        try:
            with open(lock_path, "w") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    pass  # another worker is on it
                else:
                    refresh_if_due()
        except Exception:
            logger.exception("Skill wait estimate refresh failed")
        time.sleep(CHECK_SECONDS)


def start_refresher() -> None:
    """Start the background refresh once per process (gunicorn forks workers)."""
    global _started_pid
    pid = os.getpid()
    with _start_lock:
        if _started_pid == pid:
            return
        threading.Thread(target=_loop, name="skill-wait-estimates", daemon=True).start()
        _started_pid = pid
