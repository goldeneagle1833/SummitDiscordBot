"""Filling in past view counts from the site's existing page tracking."""

import sqlite3

import pytest

import webapp_config
from repositories.item_views import ItemViewsRepository
from repositories.profile_views import ProfileViewsRepository
from services.view_backfill import backfill


@pytest.fixture()
def tracked(monkeypatch, tmp_path):
    monkeypatch.setattr(webapp_config, "ANALYTICS_DB_PATH", tmp_path / "analytics-backfill.db")
    import services.view_targets as vt
    monkeypatch.setattr(vt, "resolve", lambda kind, raw: raw if raw in {"Pudge Butcher", "Templar"} else None)
    conn = sqlite3.connect(str(webapp_config.ANALYTICS_DB_PATH))
    conn.execute("""CREATE TABLE IF NOT EXISTS session_page_views (
        id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, path TEXT NOT NULL,
        timestamp TEXT NOT NULL, user_id TEXT, username TEXT)""")
    conn.commit()
    conn.close()

    def add(sid, path, day, user_id=None):
        conn = sqlite3.connect(str(webapp_config.ANALYTICS_DB_PATH))
        conn.execute(
            "INSERT INTO session_page_views (session_id, path, timestamp, user_id) VALUES (?, ?, ?, ?)",
            (sid, path, f"{day} 12:00:00", user_id),
        )
        conn.commit()
        conn.close()
    return add


def _login(client, uid):
    with client.session_transaction() as sess:
        sess["user_id"] = uid
        sess["username"] = uid


def test_counts_past_visits_once_a_day(tracked):
    tracked("s1", "/player/100", "2026-11-01")
    tracked("s1", "/player/100", "2026-11-01")          # same visitor, same day
    tracked("s2", "/player/100", "2026-11-01", "200")
    tracked("s3", "/player/100", "2026-11-01", "200")   # same player, other tab
    tracked("s4", "/player/100", "2026-11-02", "100")   # owner: skipped
    tracked("s5", "/card/Pudge%20Butcher", "2026-11-03")
    tracked("s5", "/card/Not%20A%20Card", "2026-11-03")  # not a real page
    tracked("s6", "/deck-rec/abc123", "2026-11-04")
    tracked("s6", "/top-8/compare", "2026-11-04")        # not an event
    tracked("s7", "/player/100/avatar/Druid", "2026-11-04")  # different page

    preview = backfill(write=False, today="2026-12-03")
    assert preview["kinds"]["profile"] == {"views": 2, "pages": 1, "from": "2026-11-01", "to": "2026-11-01"}
    assert preview["kinds"]["card"]["views"] == 1
    assert preview["kinds"]["deck_rec"]["views"] == 1
    assert "top8_event" not in preview["kinds"]
    # Preview writes nothing
    assert ProfileViewsRepository().counts("100", today="2026-12-03")["total"] == 0

    backfill(write=True, today="2026-12-03")
    assert ProfileViewsRepository().counts("100", today="2026-12-03")["total"] == 2
    assert ItemViewsRepository().summary(None, today="2026-12-03")["card"]["items"] == {"Pudge Butcher": 1}
    # Running again adds nothing
    again = backfill(write=True, today="2026-12-03")
    assert ProfileViewsRepository().counts("100", today="2026-12-03")["total"] == 2
    assert again["kinds"]["profile"]["views"] == 2  # same rows, ignored on insert


def test_only_days_before_live_counting(tracked):
    ProfileViewsRepository().record("100", "u:300", day="2026-11-30")  # live counting started Nov 30
    tracked("s1", "/player/100", "2026-11-29")
    tracked("s2", "/player/100", "2026-11-30")
    tracked("s3", "/player/100", "2026-12-01")
    tracked("s4", "/avatar/Templar", "2026-12-03")  # today: skipped, live counting covers it
    result = backfill(write=True, today="2026-12-03")
    assert result["kinds"]["profile"]["views"] == 1
    assert "avatar" not in result["kinds"]
    assert ProfileViewsRepository().counts("100", today="2026-12-03")["total"] == 2


def test_admin_endpoint(client, tracked):
    tracked("s1", "/deck-rec/abc123", "2026-11-01")
    assert client.post("/api/admin/view-counts/backfill", json={}).status_code in (401, 403)
    _login(client, "admin_user_1")
    body = client.post("/api/admin/view-counts/backfill", json={"write": False}).get_json()
    assert body["written"] is False and body["kinds"]["deck_rec"]["views"] == 1
    assert ItemViewsRepository().summary(None)["deck_rec"]["items"] == {}
    body = client.post("/api/admin/view-counts/backfill", json={"write": True}).get_json()
    assert body["written"] is True
    assert ItemViewsRepository().summary(None)["deck_rec"]["items"] == {"abc123": 1}
