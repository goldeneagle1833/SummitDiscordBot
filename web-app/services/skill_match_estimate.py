"""Estimated queue wait for a Skill matching range (profile Queue Settings).

Replays the bot's real queue log (queue_waits in match_records.db): each
logged wait is one player who was in the queue from ``joined_at`` until
``ended_at``. We pretend the player joined at many real join times from the
last ``DAYS`` days (around the same time of day as now when there are enough
of them) and find, for each, how long until someone in the queue is close
enough in rating under the player's range, which widens by 10 every 10
seconds like the bot (cogs/lfg/skill_match.py). Opponents who turned Skill
matching on also need the gap to fit their own range.

It is an estimate: the replay ignores voice choices, blocks and players who
were paired with someone else first. Ratings are each player's rating now.
The log and ratings are read once every few minutes, not per request.
"""

import bisect
import math
import sqlite3
import threading
import time
from datetime import datetime, timedelta

import webapp_config
from repositories.skill_match_repo import DEFAULT_MAX_GAP, DEFAULT_START_GAP, SkillMatchRepository

DAYS = 14
HORIZON_SECONDS = 30 * 60  # the usual longest LFG time
WIDEN_STEP = 10
WIDEN_EVERY_SECONDS = 10
MAX_SAMPLES = 400
MIN_HOUR_SAMPLES = 60  # fewer joins at this time of day: use every join
LOOKBACK_SECONDS = 2 * 3600  # longest wait we look back for at a join time
CACHE_SECONDS = 600
QUEUES = ("ranked", "unranked", "testing")
START_RATING = 1500

_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()


def needed_wait(gap: float, start_gap: int, max_gap: int) -> float | None:
    """Seconds of waiting until ``gap`` fits this range; None if it never does."""
    if gap <= start_gap:
        return 0.0
    if gap > max_gap:
        return None
    return math.ceil((gap - start_gap) / WIDEN_STEP) * WIDEN_EVERY_SECONDS


def _parse(stamp):
    try:
        return datetime.fromisoformat(str(stamp)).replace(tzinfo=None)
    except ValueError:
        return None


def _columns(conn, table):
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _ratings(queue: str) -> tuple[dict[str, tuple[float, str | None]], dict | None]:
    """{user_id: (rating, avatar or None)} for everyone with a season rating.

    Ranked in an Avatar season uses each player's most-played avatar this
    season (the bot rates Ranked on the avatar queued with); otherwise the
    player's season rating.
    """
    from services.glicko2_season import get_event, is_glicko2
    from services.leaderboard import is_avatar_mode

    out: dict[str, tuple[float, str | None]] = {}
    conn = sqlite3.connect(str(webapp_config.ELO_DB_PATH))
    try:
        event = get_event(conn)
        glicko = is_glicko2(event)
        cols = _columns(conn, "overall_standings")
        col = "online_event_rating" if glicko and "online_event_rating" in cols else "online_event_elo"
        if col in cols:
            for uid, value in conn.execute(f"SELECT user_id, {col} FROM overall_standings"):
                if value is not None:
                    out[str(uid)] = (float(value), None)
        if queue != "testing" and event and is_avatar_mode(event):
            acols = _columns(conn, "event_avatar_standings")
            acol = "rating" if glicko and "rating" in acols else "event_elo"
            best: dict[str, tuple[int, float, str]] = {}
            for uid, avatar, value, games in conn.execute(
                f"SELECT user_id, avatar, {acol}, games_played FROM event_avatar_standings WHERE event_id = ?",
                (event["event_id"],),
            ):
                if value is None:
                    continue
                key = str(uid)
                if key not in best or (games or 0) > best[key][0]:
                    best[key] = (games or 0, float(value), avatar)
            for key, (_, value, avatar) in best.items():
                out[key] = (value, avatar)
        return out, event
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


def _data(queue: str) -> dict:
    with _lock:
        hit = _cache.get(queue)
        if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
            return hit[1]
    now = datetime.now()
    waits = _waits(queue, now - timedelta(days=DAYS))
    ratings, _ = _ratings(queue)
    repo = SkillMatchRepository()
    opted = repo.opted_in_ids()
    ranges = repo.all_ranges()
    data = {
        "waits": waits,
        "joins": [w[0] for w in waits],
        "ratings": ratings,
        "opponent_ranges": {uid: ranges.get(uid, (DEFAULT_START_GAP, DEFAULT_MAX_GAP)) for uid in opted},
    }
    with _lock:
        _cache[queue] = (time.monotonic(), data)
    return data


def _sample_times(waits, now: datetime) -> tuple[list[tuple[int, datetime]], bool]:
    """((index, join time) of real joins to replay, whether they are near this time of day)."""
    hour = now.hour
    near = [
        (i, w[0]) for i, w in enumerate(waits)
        if min((w[0].hour - hour) % 24, (hour - w[0].hour) % 24) <= 1
    ]
    same_hour = len(near) >= MIN_HOUR_SAMPLES
    pool = near if same_hour else list(enumerate(w[0] for w in waits))
    if len(pool) > MAX_SAMPLES:
        step = len(pool) / MAX_SAMPLES
        pool = [pool[int(k * step)] for k in range(MAX_SAMPLES)]
    return pool, same_hour


def _replay(data, user_id, my_rating, my_range, samples) -> list[float | None]:
    """Seconds until a fair opponent for each sample join (None = none within the horizon)."""
    waits, joins, ratings = data["waits"], data["joins"], data["ratings"]
    opp_ranges = data["opponent_ranges"]
    results = []
    for index, t0 in samples:
        lo = bisect.bisect_left(joins, t0 - timedelta(seconds=LOOKBACK_SECONDS))
        hi = bisect.bisect_right(joins, t0 + timedelta(seconds=HORIZON_SECONDS))
        best = None
        for k in range(lo, hi):
            if k == index:
                continue
            joined, ended, uid = waits[k]
            if uid == user_id or ended < t0:
                continue
            theirs = ratings.get(uid, (START_RATING, None))[0]
            gap = abs(my_rating - theirs)
            need = 0.0
            if my_range is not None:
                need = needed_wait(gap, *my_range)
                if need is None:
                    continue
            if uid in opp_ranges:
                other = needed_wait(gap, *opp_ranges[uid])
                if other is None:
                    continue
                need = max(need, other)
            # The longer-waiting player's time widens the range
            at = max(t0, joined, min(t0, joined) + timedelta(seconds=need))
            if at > ended:
                continue  # they had left or been paired before the range fit
            wait = (at - t0).total_seconds()
            if wait <= HORIZON_SECONDS and (best is None or wait < best):
                best = wait
                if best == 0:
                    break
        results.append(best)
    return results


def _percentile(values, q):
    if not values:
        return None
    s = sorted(values)
    return s[max(1, math.ceil(q * len(s))) - 1]


def _summary(results):
    found = [r for r in results if r is not None]
    return {
        "median_seconds": _percentile(found, 0.5),
        "p75_seconds": _percentile(found, 0.75),
        "p90_seconds": _percentile(found, 0.9),
        "found_share": round(len(found) / len(results), 3) if results else None,
    }


def estimate_wait(user_id: str, start_gap: int, max_gap: int, queue: str = "ranked", now=None) -> dict:
    """Estimated wait with this range vs with Skill matching off, from the real queue log."""
    queue = queue if queue in QUEUES else "ranked"
    now = now or datetime.now()
    data = _data(queue)
    rating, avatar = data["ratings"].get(str(user_id), (START_RATING, None))
    samples, same_hour = _sample_times(data["waits"], now)
    base = {
        "queue": queue,
        "rating": round(rating),
        "avatar": avatar,
        "start_gap": start_gap,
        "max_gap": max_gap,
        "samples": len(samples),
        "same_time_of_day": same_hour,
        "days": DAYS,
        "horizon_seconds": HORIZON_SECONDS,
    }
    if not samples:
        return {**base, "estimate": None, "without_skill_matching": None}
    with_range = _replay(data, str(user_id), rating, (start_gap, max_gap), samples)
    without = _replay(data, str(user_id), rating, None, samples)
    return {**base, "estimate": _summary(with_range), "without_skill_matching": _summary(without)}


def clear_cache():
    with _lock:
        _cache.clear()
