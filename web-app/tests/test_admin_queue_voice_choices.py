"""Admin Queue Voice Choices: one box ticked counts for that option, both count for both."""

import sqlite3
from datetime import datetime, timedelta

import pytest

CREATE = """
    CREATE TABLE IF NOT EXISTS queue_voice_joins (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL, queue_type TEXT NOT NULL, origin TEXT NOT NULL,
        voice INTEGER NOT NULL, no_voice INTEGER NOT NULL, joined_at TEXT NOT NULL
    )
"""


@pytest.fixture
def admin(client, match_db, monkeypatch):
    import routes.api.admin as admin_routes

    monkeypatch.setattr(admin_routes, "MATCH_RECORDS_DB_PATH", match_db)
    with client.session_transaction() as sess:
        sess["user_id"] = "admin_user_1"
        sess["username"] = "Admin"
    return client


def _log(match_db, rows):
    conn = sqlite3.connect(str(match_db))
    conn.execute(CREATE)
    conn.executemany(
        "INSERT INTO queue_voice_joins (user_id, queue_type, origin, voice, no_voice, joined_at) "
        "VALUES (?, ?, 'discord', ?, ?, ?)",
        rows,
    )
    conn.commit()
    conn.close()


def test_empty_before_anyone_joins(admin):
    data = admin.get("/api/admin/queue-voice-choices").get_json()
    assert data["joins"] == 0 and data["voice"] == 0 and data["no_voice"] == 0
    assert data["queues"] == [] and data["logging_since"] is None


def test_both_boxes_count_for_both_options(admin, match_db):
    now = datetime.now()
    _log(match_db, [
        ("1", "ranked", 1, 0, now.isoformat()),  # voice only
        ("2", "ranked", 0, 1, now.isoformat()),  # no voice only
        ("3", "ranked", 1, 1, now.isoformat()),  # both
        ("3", "testing", 1, 1, now.isoformat()),  # both again, another queue
    ])
    data = admin.get("/api/admin/queue-voice-choices").get_json()
    assert (data["joins"], data["players"]) == (4, 3)
    assert (data["voice"], data["no_voice"]) == (3, 3)
    assert (data["voice_only"], data["no_voice_only"], data["both"]) == (1, 1, 2)
    ranked = next(q for q in data["queues"] if q["queue_type"] == "ranked")
    assert ranked["label"] == "Ranked" and (ranked["voice"], ranked["no_voice"], ranked["joins"]) == (2, 2, 3)
    casual = next(q for q in data["queues"] if q["queue_type"] == "testing")
    assert casual["label"] == "Casual"


def test_days_filter(admin, match_db):
    now = datetime.now()
    _log(match_db, [
        ("1", "ranked", 1, 0, now.isoformat()),
        ("2", "ranked", 0, 1, (now - timedelta(days=40)).isoformat()),
    ])
    assert admin.get("/api/admin/queue-voice-choices?days=30").get_json()["joins"] == 1
    assert admin.get("/api/admin/queue-voice-choices?days=0").get_json()["joins"] == 2


def test_admin_only(client):
    with client.session_transaction() as sess:
        sess["user_id"] = "123"
    assert client.get("/api/admin/queue-voice-choices").status_code in (401, 403)
