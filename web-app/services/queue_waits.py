"""Admin > Queue Wait Times: how long players wait in each LFG queue.

A "wait" is one player in one queue, from their first join to when it ended:
matched (paired with an opponent), left, or expired (their time ran out).
Wait stats (median, 90%, average, within a minute) are over matched waits; a
player who joins and finds someone already waiting counts as a 0 second wait
("instant"); ``waited_median_seconds`` is the median of the rest.
Left and expired waits are counted as "gave up".
"""

import math
from datetime import datetime, timedelta, timezone

from repositories.queue_waits import fetch_waits

QUEUE_LABELS = {
    "ranked": "Ranked",
    "unranked": "Competitive Unranked",
    "dragonlord": "Dragonlord Only",
    "testing": "Casual",
    "limited": "Limited",
    "points": "Rumble (Omens)",
    "rumble": "Rumble",
    "precon": "Precon",
}

# A match within this many seconds of joining counts as instant (someone was already waiting)
INSTANT_SECONDS = 1

# Display order: the busiest queues first, then anything new
QUEUE_ORDER = ["ranked", "unranked", "dragonlord", "testing", "limited", "points", "rumble", "precon"]


def _percentile(sorted_values, q):
    """Nearest-rank percentile of an already sorted list (None when empty)."""
    if not sorted_values:
        return None
    rank = max(1, math.ceil(q * len(sorted_values)))
    return sorted_values[rank - 1]


def _stats(rows):
    matched = sorted(r[3] for r in rows if r[2] == "matched")
    gave_up = sorted(r[3] for r in rows if r[2] != "matched")
    # Players who joined when nobody suitable was waiting (over a second)
    had_to_wait = [w for w in matched if w > INSTANT_SECONDS]
    return {
        "waits": len(rows),
        "players": len({r[0] for r in rows}),
        "matched": len(matched),
        "left": sum(1 for r in rows if r[2] == "left"),
        "expired": sum(1 for r in rows if r[2] == "expired"),
        "median_seconds": _percentile(matched, 0.5),
        "p90_seconds": _percentile(matched, 0.9),
        "avg_seconds": round(sum(matched) / len(matched), 1) if matched else None,
        "longest_seconds": matched[-1] if matched else None,
        "within_minute": sum(1 for w in matched if w <= 60),
        "instant": len(matched) - len(had_to_wait),
        "waited_median_seconds": _percentile(had_to_wait, 0.5),
        "gave_up_median_seconds": _percentile(gave_up, 0.5),
    }


def _local(stamp, offset):
    """Naive server-local ISO stamp -> the viewer's local time (``offset`` = their UTC offset)."""
    parsed = datetime.fromisoformat(str(stamp))
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()  # naive = server local time
    return parsed.astimezone(timezone(offset))


def _with_server_zone(stamp):
    if not stamp:
        return stamp
    try:
        parsed = datetime.fromisoformat(str(stamp))
    except ValueError:
        return stamp
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed.isoformat()


def queue_wait_summary(days=30, queue=None, tz_offset_minutes=0, now=None):
    """Totals, per-queue table, by hour of day and by day for the admin section.

    ``queue`` limits the totals, hours and days to one queue type (the
    per-queue table always shows every queue). ``tz_offset_minutes`` is the
    viewer's offset east of UTC, so hours and days are in their own time.
    """
    now = now or datetime.now()
    tz_offset_minutes = max(-14 * 60, min(14 * 60, int(tz_offset_minutes or 0)))
    offset = timedelta(minutes=tz_offset_minutes)
    since = (now - timedelta(days=days)).isoformat() if days else ""
    rows, first = fetch_waits(since)

    by_queue = {}
    for r in rows:
        by_queue.setdefault(r[1], []).append(r)
    order = {q: i for i, q in enumerate(QUEUE_ORDER)}
    queues = [
        {"queue_type": q, "label": QUEUE_LABELS.get(q, q.capitalize()), **_stats(subset)}
        for q, subset in sorted(by_queue.items(), key=lambda kv: (order.get(kv[0], 99), kv[0]))
    ]

    picked = by_queue.get(queue, []) if queue else rows

    hours = {h: [] for h in range(24)}
    day_rows = {}
    for r in picked:
        try:
            local = _local(r[4], offset)
        except ValueError:
            continue
        hours[local.hour].append(r)
        day_rows.setdefault(local.date().isoformat(), []).append(r)

    by_hour = []
    for h in range(24):
        s = _stats(hours[h])
        by_hour.append({
            "hour": h, "matched": s["matched"], "gave_up": s["left"] + s["expired"],
            "median_seconds": s["median_seconds"], "p90_seconds": s["p90_seconds"],
            "instant": s["instant"], "waited_median_seconds": s["waited_median_seconds"],
        })
    by_day = []
    for day in sorted(day_rows, reverse=True):
        s = _stats(day_rows[day])
        by_day.append({
            "date": day, "matched": s["matched"], "gave_up": s["left"] + s["expired"],
            "median_seconds": s["median_seconds"], "p90_seconds": s["p90_seconds"],
            "instant": s["instant"], "waited_median_seconds": s["waited_median_seconds"],
        })

    return {
        "days": days,
        "queue": queue or None,
        "logging_since": _with_server_zone(first),
        **_stats(picked),
        "queues": queues,
        "by_hour": by_hour,
        "by_day": by_day,
    }
