"""Admin Controls > Give Season Ticket: adds the role without the late-ticket cap."""

import sqlite3
from types import SimpleNamespace

import pytest

import webapp_config
from services import admin_ticket

PLAYER = "111111111111111111"
ROLE = "900000000000000009"


def _season(elo_db, with_role=True):
    conn = sqlite3.connect(str(elo_db))
    conn.execute("INSERT INTO events (event_id, event_name, start_date, is_active) "
                 "VALUES (9, 'Gothic Season 9', '2026-11-13T00:00:00', 1)")
    conn.execute("""CREATE TABLE IF NOT EXISTS season_ticket_roles (
        role_id TEXT PRIMARY KEY, name TEXT NOT NULL, status TEXT NOT NULL, event_id INTEGER,
        created_by TEXT, created_at TEXT NOT NULL, activated_at TEXT)""")
    if with_role:
        conn.execute("INSERT INTO season_ticket_roles VALUES (?, 'Gothic season 9', 'active', 9, NULL, '2026-11-14', '2026-11-14')",
                     (ROLE,))
    conn.commit()
    conn.close()


class FakeDiscord:
    def __init__(self, roles=(), in_server=True, put_status=204):
        self.roles = list(roles)
        self.in_server = in_server
        self.put_status = put_status
        self.puts = []

    def get(self, url, headers=None, timeout=None):
        if not self.in_server:
            return SimpleNamespace(status_code=404, json=lambda: {})
        return SimpleNamespace(status_code=200, json=lambda: {"roles": list(self.roles)})

    def put(self, url, headers=None, timeout=None):
        self.puts.append((url, headers))
        if self.put_status in (200, 204):
            self.roles.append(url.rsplit("/", 1)[-1])
        return SimpleNamespace(status_code=self.put_status)


@pytest.fixture()
def discord(monkeypatch):
    fake = FakeDiscord()
    monkeypatch.setattr(admin_ticket, "requests", fake)
    monkeypatch.setattr(webapp_config, "DISCORD_BOT_TOKEN", "token")
    return fake


def _rows(elo_db):
    conn = sqlite3.connect(str(elo_db))
    try:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='ticket_resets'").fetchone():
            return []
        return conn.execute("SELECT user_id, details FROM ticket_resets").fetchall()
    finally:
        conn.close()


def test_status_then_give_marks_kept_stats_and_adds_the_role(admin_session, elo_db, discord):
    _season(elo_db)
    status = admin_session.get(f"/api/admin/season-ticket/{PLAYER}").get_json()
    assert status["success"] and status["role_name"] == "Gothic season 9"
    assert status["in_server"] and not status["has_ticket"] and not status["capped_earlier"]

    resp = admin_session.post(f"/api/admin/season-ticket/{PLAYER}")
    body = resp.get_json()
    assert resp.status_code == 200 and body["success"] and not body["already"]
    assert discord.puts and discord.puts[0][0].endswith(f"/members/{PLAYER}/roles/{ROLE}")
    rows = _rows(elo_db)
    assert len(rows) == 1 and str(rows[0][0]) == PLAYER and rows[0][1].startswith("Kept stats")

    # The bot's listener reads this row and skips the reset
    conn = sqlite3.connect(str(elo_db))
    assert conn.execute("SELECT 1 FROM ticket_resets WHERE event_id = 9 AND user_id = ?",
                        (int(PLAYER),)).fetchone()
    conn.close()

    logs = admin_session.get("/api/admin/audit-log").get_json()
    entries = logs.get("entries") or logs.get("logs") or []
    assert any(e.get("action") == "web_give_ticket_kept_stats" for e in entries)


def test_no_rating_adjustment_is_written(admin_session, elo_db, discord):
    _season(elo_db)
    admin_session.post(f"/api/admin/season-ticket/{PLAYER}")
    conn = sqlite3.connect(str(elo_db))
    has = conn.execute("SELECT 1 FROM sqlite_master WHERE name='event_rating_adjustments'").fetchone()
    count = conn.execute("SELECT COUNT(*) FROM event_rating_adjustments").fetchone()[0] if has else 0
    conn.close()
    assert count == 0


def test_already_has_the_role_changes_nothing(admin_session, elo_db, discord):
    _season(elo_db)
    discord.roles = [ROLE]
    body = admin_session.post(f"/api/admin/season-ticket/{PLAYER}").get_json()
    assert body["already"] and not discord.puts and not _rows(elo_db)


def test_an_earlier_cap_is_reported_and_kept(admin_session, elo_db, discord):
    _season(elo_db)
    admin_ticket.mark_keeps_stats(str(elo_db), 9, PLAYER, "x")  # make the table
    conn = sqlite3.connect(str(elo_db))
    conn.execute("UPDATE ticket_resets SET details = 'Imposter: 1620 -> 1500'")
    conn.commit()
    conn.close()
    assert admin_session.get(f"/api/admin/season-ticket/{PLAYER}").get_json()["capped_earlier"]
    body = admin_session.post(f"/api/admin/season-ticket/{PLAYER}").get_json()
    assert "already capped" in body["message"]
    assert _rows(elo_db)[0][1] == "Imposter: 1620 -> 1500"


def test_errors(admin_session, elo_db, discord):
    _season(elo_db, with_role=False)
    resp = admin_session.post(f"/api/admin/season-ticket/{PLAYER}")
    assert resp.status_code == 400 and "No ticket role" in resp.get_json()["error"]


def test_not_in_server_or_role_too_high(admin_session, elo_db, discord):
    _season(elo_db)
    discord.in_server = False
    assert "isn't in the Summit Discord" in admin_session.post(f"/api/admin/season-ticket/{PLAYER}").get_json()["error"]
    discord.in_server = True
    discord.put_status = 403
    assert "Manage Roles" in admin_session.post(f"/api/admin/season-ticket/{PLAYER}").get_json()["error"]


def test_google_login_has_no_discord(admin_session, elo_db, discord):
    _season(elo_db)
    resp = admin_session.post("/api/admin/season-ticket/google_123")
    assert resp.status_code == 400 and "no Discord account" in resp.get_json()["error"]


def test_needs_an_admin(client, elo_db):
    assert client.get(f"/api/admin/season-ticket/{PLAYER}").status_code in (401, 403)
    assert client.post(f"/api/admin/season-ticket/{PLAYER}").status_code in (401, 403)
