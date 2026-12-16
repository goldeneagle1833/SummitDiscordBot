"""Saved Skill matching wait estimates (services/skill_match_estimate)."""

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from services import skill_match_estimate as est
from services.skill_match_estimate import band, max_grid, needed_wait

T0 = datetime(2026, 12, 1, 20, 0, 0)


def at(seconds):
    return T0 + timedelta(seconds=seconds)


def test_needed_wait_widens_10_every_10_seconds():
    assert needed_wait(100, 120, 400) == 0
    assert needed_wait(121, 120, 400) == 10
    assert needed_wait(200, 120, 400) == 80
    assert needed_wait(401, 120, 400) is None


def test_grid_and_bands():
    assert max_grid(120)[:3] == [120, 150, 200] and max_grid(120)[-1] == 800
    assert max_grid(400)[:2] == [400, 450]
    assert band(1790) == 1800 and band(1774) == 1750
    assert band(500) == est.RATING_LOW and band(3000) == est.RATING_HIGH


@pytest.fixture
def dbs(tmp_path, monkeypatch):
    import repositories.skill_match_repo
    import webapp_config

    match_db = tmp_path / "match_records.db"
    monkeypatch.setattr(webapp_config, "MATCH_RECORDS_DB_PATH", match_db)
    monkeypatch.setattr(repositories.skill_match_repo, "MATCH_RECORDS_DB_PATH", match_db)
    monkeypatch.setattr(webapp_config, "SKILL_WAIT_DB_PATH", tmp_path / "skill_wait.db")
    conn = sqlite3.connect(str(match_db))
    conn.execute("""CREATE TABLE queue_waits (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, queue_type TEXT NOT NULL,
        origin TEXT NOT NULL, outcome TEXT NOT NULL, wait_seconds REAL NOT NULL,
        joined_at TEXT NOT NULL, ended_at TEXT NOT NULL)""")
    conn.commit()
    conn.close()
    return match_db


def _log(match_db, rows):
    conn = sqlite3.connect(str(match_db))
    conn.executemany(
        "INSERT INTO queue_waits (user_id, queue_type, origin, outcome, wait_seconds, joined_at, ended_at)"
        " VALUES (?, 'ranked', 'discord', 'matched', 0, ?, ?)",
        [(uid, j.isoformat(), e.isoformat()) for uid, j, e in rows],
    )
    conn.commit()
    conn.close()


def _ratings(table):
    return lambda queue, user_id=None: (
        table if user_id is None else {k: v for k, v in table.items() if k == str(user_id)}
    )


def test_build_and_lookup(dbs, monkeypatch):
    now = datetime.now().replace(microsecond=0)
    # Sample join "s" at -1 h; "far" (300 above a 1500 player) waits 10 minutes from then
    start = now - timedelta(hours=1)
    _log(dbs, [("s", start - timedelta(seconds=1), start - timedelta(seconds=1)), ("far", start, start + timedelta(minutes=10))])
    monkeypatch.setattr(est, "_ratings", _ratings({"far": (1800.0, None), "s": (1500.0, None), "me": (1500.0, "Sparkmage")}))
    est.build_all(now=now)

    out = est.estimate_wait("me", 120, 400, "ranked")
    assert out["ready"] and out["rating"] == 1500 and out["avatar"] == "Sparkmage"
    # Sample at "s": 300 gap from 120 needs 180 s (far joins 1 s later); sample at "far": "s" already left
    assert out["estimate"]["median_seconds"] == 180
    assert out["estimate"]["found_share"] == 0.5
    assert out["without_skill_matching"]["median_seconds"] == 1
    # Max 250 never reaches 300
    assert est.estimate_wait("me", 120, 250, "ranked")["estimate"]["found_share"] == 0
    # In between saved max ranges blends them (250 -> 0, 300 -> 0.5)
    assert est.estimate_wait("me", 120, 275, "ranked")["estimate"]["found_share"] == pytest.approx(0.25)


def test_opponent_range_counts(dbs, monkeypatch):
    import repositories.skill_match_repo as smr

    now = datetime.now().replace(microsecond=0)
    start = now - timedelta(hours=1)
    _log(dbs, [("s", start - timedelta(seconds=1), start - timedelta(seconds=1)), ("far", start, start + timedelta(minutes=10))])
    repo = smr.SkillMatchRepository()
    repo.set_skill_match("far", True)
    repo.set_range("far", 100, 200)  # "far" never accepts a 300 gap
    monkeypatch.setattr(est, "_ratings", _ratings({"far": (1800.0, None), "s": (1500.0, None)}))
    est.build_all(now=now)
    out = est.estimate_wait("me", 400, 800, "ranked")
    assert out["estimate"]["found_share"] == 0
    assert out["without_skill_matching"]["found_share"] == 0


def test_not_built_yet_and_refresh_due(dbs, monkeypatch):
    monkeypatch.setattr(est, "_ratings", _ratings({}))
    out = est.estimate_wait("me", 120, 400, "ranked")
    assert out["ready"] is False and out["estimate"] is None
    assert est.refresh_if_due() is True  # never built
    assert est.estimate_wait("me", 120, 400, "ranked")["ready"] is True
    assert est.refresh_if_due() is False  # fresh
    later = datetime.now(timezone.utc) + timedelta(days=est.REFRESH_DAYS, minutes=1)
    assert est.refresh_if_due(now_utc=later) is True


def test_ratings_read_from_elo_db(elo_db, monkeypatch):
    import webapp_config

    monkeypatch.setattr(webapp_config, "ELO_DB_PATH", elo_db)
    ratings = est._ratings("ranked")
    assert isinstance(ratings, dict)
    some = next(iter(ratings), None)
    if some:
        assert set(est._ratings("ranked", some)) == {some}
