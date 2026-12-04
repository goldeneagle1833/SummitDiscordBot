"""Admin decay pauses: an admin stops a player's rating decay clock.

Idle time inside a pause doesn't count, points already lost stay lost, no
warning DM goes out while paused, and a season rebuild lands on the same
numbers. Uses the real record_match / table layout (via test_rating_decay).
"""

import datetime
import sqlite3

import pytest

from cogs.rating_decay import parse_pause_end, run_decay, take_warnings
from services import glicko2_season as g2

from test_rating_decay import A, B, _backdate, _entry, _rebuild, _settled_seer, _shift


def _r(rating, last_at="2026-11-01T12:00:00", decay=0.0):
    return g2.Rating(rating, 100.0, 0.06, last_at, decay)


LAST = "2026-11-01T12:00:00"


def _at(days):
    return _shift(LAST, -days)


# ── The rule ──


def test_paused_time_does_not_count_as_idle():
    # Idle 15 days, 5 of them paused -> counts as 10 -> nothing owed yet
    paused = [(_at(8), _at(13))]
    assert g2.decay_owed(_r(1800), 10, _at(15), paused) == 0
    assert g2.decay_owed(_r(1800), 10, _at(17), paused) == 20  # 12 counted days


def test_open_pause_freezes_decay_and_keeps_points_lost():
    paused = [(_at(13), None)]  # paused on day 13, 30 points already gone
    assert g2.decay_owed(_r(1770, decay=30), 10, _at(13), paused) == 30
    assert g2.decay_owed(_r(1770, decay=30), 10, _at(40), paused) == 30  # frozen, no refund


def test_overlapping_and_out_of_range_pauses():
    paused = [(_at(5), _at(9)), (_at(7), _at(11)), (_at(-10), _at(-5))]  # merged 5..11; one before last game
    assert g2.idle_days(LAST, _at(20), paused) == 14
    assert g2.idle_days(LAST, _at(20), [(_at(30), None)]) == 20  # starts after `until`


def test_decay_status_while_paused():
    s = g2.decay_status(1700, 10, LAST, 0, _at(10.5), paused=[(_at(10), None)])
    assert s["decay_paused"] is True
    assert s["decay_in_days"] is None  # no countdown while paused
    assert "decay_paused" not in g2.decay_status(1700, 10, LAST, 0, _at(10.5))


def test_parse_pause_end():
    now = datetime.datetime(2026, 12, 4, 13, 0)
    assert parse_pause_end(None, now) is None
    assert parse_pause_end("4", now) == "2026-12-08T13:00:00"
    assert parse_pause_end("4d", now) == "2026-12-08T13:00:00"
    assert parse_pause_end("2026-12-07", now) == "2026-12-07T23:59:59"
    for bad in ("0", "2026-12-01", "soon"):
        with pytest.raises(ValueError):
            parse_pause_end(bad, now)


# ── The live job, warnings and rebuilds ──


def _conn():
    return sqlite3.connect("elo.db")


def _pause(user_id, until=None, now=None):
    c = _conn()
    try:
        p = g2.pause_decay(c, user_id, until, "At Siege", "Bruce", now=now)
        c.commit()
        return p
    finally:
        c.close()


def _lift(user_id, now=None):
    c = _conn()
    try:
        ok = g2.lift_decay_pause(c, user_id, now=now)
        c.commit()
        return ok
    finally:
        c.close()


@pytest.mark.asyncio
async def test_pause_stops_the_job_and_rebuild_agrees():
    await _settled_seer()
    _backdate(12)
    start = _entry(A, "Seer")["rating"]
    now = datetime.datetime.now()
    iso = now.isoformat()

    run_decay(now=iso)
    assert _entry(A, "Seer")["decay_points"] == 20  # day 12: two days' worth

    _pause(A, now=iso)
    run_decay(now=(now + datetime.timedelta(days=5)).isoformat())
    assert _entry(A, "Seer")["decay_points"] == 20  # frozen while paused

    # Lifted 5 days later: the clock carries on from day 12
    _lift(A, now=(now + datetime.timedelta(days=5)).isoformat())
    later = (now + datetime.timedelta(days=7)).isoformat()
    run_decay(now=later)
    assert _entry(A, "Seer")["decay_points"] == 40  # 14 counted days
    assert _entry(A, "Seer")["rating"] == pytest.approx(start - 40)

    _rebuild(now=later)
    assert _entry(A, "Seer")["decay_points"] == 40
    assert _entry(A, "Seer")["rating"] == pytest.approx(start - 40)


@pytest.mark.asyncio
async def test_pause_with_end_date_runs_out_by_itself():
    await _settled_seer()
    _backdate(10.5)
    now = datetime.datetime.now()
    _pause(A, until=(now + datetime.timedelta(days=3)).isoformat(), now=now.isoformat())
    run_decay(now=(now + datetime.timedelta(days=2)).isoformat())
    assert _entry(A, "Seer")["decay_points"] == 0
    run_decay(now=(now + datetime.timedelta(days=4)).isoformat())  # 10.5 + 1 counted days
    assert _entry(A, "Seer")["decay_points"] == 10


@pytest.mark.asyncio
async def test_no_warning_while_paused_and_a_fresh_one_after():
    await _settled_seer()
    _backdate(10.2)
    now = datetime.datetime.now()
    # The warning went out before the pause (like Zachattack's)
    _, warned = take_warnings(now=now.isoformat())
    assert [w["user_id"] for w in warned] == [A]

    _pause(A, now=now.isoformat())
    mid = (now + datetime.timedelta(days=3)).isoformat()
    assert take_warnings(now=mid)[1] == []
    _lift(A, now=mid)

    # Back on: told again, because decay starts within a day
    _, again = take_warnings(now=mid)
    assert [w["user_id"] for w in again] == [A]
    starts = datetime.datetime.fromisoformat(again[0]["starts_at"])
    assert datetime.timedelta(0) < starts - datetime.datetime.fromisoformat(mid) < datetime.timedelta(days=1)
    assert take_warnings(now=mid)[1] == []  # only once


@pytest.mark.asyncio
async def test_pausing_again_changes_the_end_and_list_shows_running_pauses():
    await _settled_seer()
    now = datetime.datetime.now()
    first = _pause(A, until=(now + datetime.timedelta(days=2)).isoformat(), now=now.isoformat())
    second = _pause(A, now=now.isoformat())
    assert second["pause_id"] == first["pause_id"]
    assert second["ends_at"] is None
    c = _conn()
    try:
        assert [p["user_id"] for p in g2.list_decay_pauses(c)] == [A]
        assert g2.active_decay_pause(c, B) is None
    finally:
        c.close()
    assert _lift(A) is True
    assert _lift(A) is False
    with pytest.raises(ValueError):
        _pause(B, until=(now - datetime.timedelta(days=1)).isoformat())


def test_nothing_breaks_without_the_table():
    c = sqlite3.connect(":memory:")
    assert g2.load_decay_pauses(c) == {}
    assert g2.list_decay_pauses(c) == []
    assert g2.active_decay_pause(c, A) is None


@pytest.mark.asyncio
async def test_playing_a_ranked_game_ends_the_pause():
    from test_rating_decay import _record, C
    await _settled_seer()
    _backdate(12)
    run_decay()
    _pause(A)
    _pause(C)
    await _record(A, B, "Seer", "Witch")
    c = _conn()
    try:
        assert g2.active_decay_pause(c, A) is None  # played: pause over
        assert g2.active_decay_pause(c, C) is not None  # didn't play: still paused
        assert g2.active_decay_pause(c, B) is None
    finally:
        c.close()
    # The clock restarts from that game, and a rebuild agrees
    seer = _entry(A, "Seer")
    assert seer["decay_points"] == 0
    _rebuild()
    assert _entry(A, "Seer")["rating"] == pytest.approx(seer["rating"])
