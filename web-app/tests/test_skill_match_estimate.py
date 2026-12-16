"""Estimated queue wait for a Skill matching range (services/skill_match_estimate)."""

from datetime import datetime, timedelta

import pytest

from services import skill_match_estimate as est
from services.skill_match_estimate import needed_wait

T0 = datetime(2026, 12, 1, 20, 0, 0)


def test_needed_wait_widens_10_every_10_seconds():
    assert needed_wait(100, 120, 400) == 0
    assert needed_wait(121, 120, 400) == 10
    assert needed_wait(200, 120, 400) == 80
    assert needed_wait(400, 120, 400) == 280
    assert needed_wait(401, 120, 400) is None
    assert needed_wait(150, 150, 150) == 0
    assert needed_wait(160, 150, 150) is None


def _data(waits, ratings, opponent_ranges=None):
    waits = sorted(waits, key=lambda w: w[0])
    return {
        "waits": waits,
        "joins": [w[0] for w in waits],
        "ratings": ratings,
        "opponent_ranges": opponent_ranges or {},
    }


def at(seconds):
    return T0 + timedelta(seconds=seconds)


def test_replay_waits_until_range_fits_and_respects_max():
    # Sample join at 0 (player "s"); "far" waits 0..600 at 1800 (300 away from me at 1500)
    waits = [(at(0), at(0), "s"), (at(0), at(600), "far")]
    data = _data(waits, {"far": (1800, None), "s": (1500, None)})
    samples = [(0, at(0))]
    # 300 gap from start 120 = 18 steps of 10 s = 180 s
    assert est._replay(data, "me", 1500, (120, 400), samples) == [180]
    # Max 250 never reaches 300: no game
    assert est._replay(data, "me", 1500, (120, 250), samples) == [None]
    # Skill matching off: paired with "far" at once
    assert est._replay(data, "me", 1500, None, samples) == [0]


def test_replay_uses_the_longer_wait_and_opponent_range():
    # "near" has been waiting 120 s already when I join: 200 gap needs 80 s, already met
    waits = [(at(-120), at(300), "near"), (at(0), at(0), "s")]
    data = _data(waits, {"near": (1700, None)})
    assert est._replay(data, "me", 1500, (120, 400), [(1, at(0))]) == [0]
    # ...unless "near" turned it on with a max of 150
    data = _data(waits, {"near": (1700, None)}, {"near": (100, 150)})
    assert est._replay(data, "me", 1500, (120, 400), [(1, at(0))]) == [None]


def test_replay_skips_players_who_left_before_the_range_fit():
    waits = [(at(0), at(0), "s"), (at(0), at(30), "gone")]
    data = _data(waits, {"gone": (1800, None)})
    assert est._replay(data, "me", 1500, (120, 400), [(0, at(0))]) == [None]


def test_estimate_wait_reads_log_and_ratings(match_db, elo_db, monkeypatch):
    import sqlite3

    import repositories.skill_match_repo
    import webapp_config

    monkeypatch.setattr(webapp_config, "MATCH_RECORDS_DB_PATH", match_db)
    monkeypatch.setattr(repositories.skill_match_repo, "MATCH_RECORDS_DB_PATH", match_db)
    est.clear_cache()
    now = datetime.now().replace(microsecond=0)
    conn = sqlite3.connect(str(match_db))
    conn.execute("""CREATE TABLE IF NOT EXISTS queue_waits (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, queue_type TEXT NOT NULL,
        origin TEXT NOT NULL, outcome TEXT NOT NULL, wait_seconds REAL NOT NULL,
        joined_at TEXT NOT NULL, ended_at TEXT NOT NULL)""")
    for i in range(80):
        j = now - timedelta(hours=1, minutes=i)
        conn.execute(
            "INSERT INTO queue_waits (user_id, queue_type, origin, outcome, wait_seconds, joined_at, ended_at)"
            " VALUES (?, 'ranked', 'discord', 'matched', 60, ?, ?)",
            (str(1000 + i), j.isoformat(), (j + timedelta(seconds=60)).isoformat()),
        )
    conn.commit()
    conn.close()
    monkeypatch.setattr(est, "_ratings", lambda queue: ({}, None))
    out = est.estimate_wait("123", 120, 400, "ranked", now=now)
    assert out["samples"] == 80
    assert out["estimate"]["found_share"] == 1.0
    assert out["without_skill_matching"]["median_seconds"] is not None
    est.clear_cache()


def test_ratings_read_from_elo_db(elo_db, monkeypatch):
    import webapp_config

    monkeypatch.setattr(webapp_config, "ELO_DB_PATH", elo_db)
    ratings, _ = est._ratings("ranked")
    assert isinstance(ratings, dict)
    for value, avatar in ratings.values():
        assert isinstance(value, float)
