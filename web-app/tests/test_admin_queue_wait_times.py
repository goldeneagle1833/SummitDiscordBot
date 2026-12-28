"""Admin Queue Wait Times: median / 90% / average wait per queue from the bot's queue_waits log."""

import importlib.util
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import webapp_config

# Build the table with the bot's own code so the layout matches production
_BOT_REPO = Path(__file__).resolve().parents[2] / "discord-bot" / "repositories" / "queue_wait_log_repo.py"
_spec = importlib.util.spec_from_file_location("bot_queue_wait_log_repo", _BOT_REPO)
bot_repo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bot_repo)


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "match_records.db"
    monkeypatch.setattr(webapp_config, "MATCH_RECORDS_DB_PATH", path)
    monkeypatch.setattr(bot_repo, "DB_NAME", str(path))
    return path


@pytest.fixture
def admin(client, db):
    with client.session_transaction() as sess:
        sess["user_id"] = "admin_user_1"
        sess["username"] = "Admin"
    return client


def _wait(user, queue, outcome, seconds, ended=None):
    ended = ended or datetime.now()
    bot_repo.record_queue_wait(user, queue, "discord", outcome, ended - timedelta(seconds=seconds), ended)


def test_empty_before_the_bot_logs_anything(admin):
    data = admin.get("/api/admin/queue-wait-times").get_json()
    assert data["success"] and data["waits"] == 0 and data["matched"] == 0
    assert data["median_seconds"] is None and data["queues"] == [] and data["logging_since"] is None
    assert len(data["by_hour"]) == 24 and data["by_day"] == []


def test_stats_per_queue(admin, db):
    for i, secs in enumerate([0, 0, 5, 10, 30, 60, 90, 120, 200, 400]):
        _wait(str(i), "ranked", "matched", secs)
    _wait("20", "ranked", "left", 300)
    _wait("21", "ranked", "expired", 1800)
    _wait("30", "testing", "matched", 45)
    data = admin.get("/api/admin/queue-wait-times").get_json()
    assert (data["waits"], data["matched"], data["left"], data["expired"]) == (13, 11, 1, 1)
    ranked = data["queues"][0]
    assert ranked["queue_type"] == "ranked" and ranked["label"] == "Ranked"
    assert ranked["matched"] == 10
    assert ranked["median_seconds"] == 30  # nearest rank: 5th of 10
    assert ranked["p90_seconds"] == 200  # 9th of 10
    assert ranked["avg_seconds"] == 91.5
    assert ranked["within_minute"] == 6
    assert ranked["instant"] == 2
    assert ranked["waited_median_seconds"] == 60  # 4th of the 8 who had to wait
    assert ranked["gave_up_median_seconds"] == 300
    assert data["queues"][1]["label"] == "Casual"


def test_queue_filter_limits_totals_but_not_the_table(admin, db):
    _wait("1", "ranked", "matched", 10)
    _wait("2", "testing", "matched", 100)
    data = admin.get("/api/admin/queue-wait-times?queue=testing").get_json()
    assert data["queue"] == "testing" and data["matched"] == 1 and data["median_seconds"] == 100
    assert len(data["queues"]) == 2


def test_days_filter(admin, db):
    _wait("1", "ranked", "matched", 10)
    _wait("2", "ranked", "matched", 10, datetime.now() - timedelta(days=40))
    assert admin.get("/api/admin/queue-wait-times?days=30").get_json()["matched"] == 1
    assert admin.get("/api/admin/queue-wait-times?days=0").get_json()["matched"] == 2


def test_hours_are_in_the_viewers_time(admin, db):
    ended_utc = datetime(2026, 12, 7, 23, 30, tzinfo=timezone.utc)
    ended_server = ended_utc.astimezone().replace(tzinfo=None)  # naive server-local, as the bot saves
    _wait("1", "ranked", "matched", 10, ended_server)
    data = admin.get("/api/admin/queue-wait-times?days=0&tz=-300").get_json()  # US Eastern
    busy = [h for h in data["by_hour"] if h["matched"]]
    assert [h["hour"] for h in busy] == [18]
    assert data["by_day"][0]["date"] == "2026-12-07"


def test_admin_only(client, db):
    with client.session_transaction() as sess:
        sess["user_id"] = "123"
    assert client.get("/api/admin/queue-wait-times").status_code in (401, 403)
