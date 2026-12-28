"""Tests for API route endpoints."""

import json
import sqlite3
import pytest
from tests.conftest import seed_elo_data, seed_matches
from repositories.matches import MatchRepository


class TestLeaderboardRoutes:
    def test_get_leaderboard_empty(self, client):
        resp = client.get("/api/leaderboard")
        assert resp.status_code == 200
        data = resp.get_json()
        assert isinstance(data, list)
        assert len(data) == 0

    def test_get_leaderboard_with_data(self, client, elo_db, match_db):
        seed_elo_data(elo_db, [
            {"user_id": "1", "name": "Alice", "online_elo": 1800},
            {"user_id": "2", "name": "Bob", "online_elo": 1600},
        ])
        seed_matches(match_db, [
            {"winner_id": "1", "loser_id": "2"},
        ])
        resp = client.get("/api/leaderboard")
        assert resp.status_code == 200
        data = resp.get_json()
        assert len(data) == 2
        alice = next(p for p in data if p["name"] == "Alice")
        assert alice["elo"] == 1800
        assert alice["wins"] == 1

    def test_get_combined_leaderboard(self, client):
        resp = client.get("/api/leaderboard/combined")
        assert resp.status_code == 200
        data = resp.get_json()
        assert "lifetime" in data
        assert "event" in data

    def test_get_event_leaderboard(self, client, elo_db, match_db):
        seed_elo_data(elo_db, [
            {"user_id": "1", "name": "Alice", "online_event_elo": 1620},
            {"user_id": "2", "name": "Bob", "online_event_elo": 1580},
        ])
        conn = sqlite3.connect(str(elo_db))
        conn.execute("INSERT INTO events (event_name, start_date, is_active) VALUES ('Season 7', '2025-01-01', 1)")
        conn.commit()
        conn.close()
        seed_matches(match_db, [
            {"winner_id": "1", "loser_id": "2", "timestamp": "2025-01-15 12:00:00"},
        ])

        resp = client.get("/api/leaderboard/event")

        assert resp.status_code == 200
        data = resp.get_json()
        assert data["leaderboard"][0] == {
            "id": "1",
            "entry_id": "1",
            "name": "Alice",
            "avatar": None,
            "event_elo": 1620,
            "wins": 1,
            "losses": 0,
            "voice_games": 0,
            "top_cut_eligible": True,  # Elo season: no game minimum
            "is_ticket_holder": False,  # no ticket roster in tests
        }
        assert data["ticket_roster"] is False
        assert data["voice_requirement"] == {"min_games": 5, "enforced": False}
        assert data["leaderboard"][1]["wins"] == 0
        assert data["leaderboard"][1]["losses"] == 1

    def test_event_leaderboard_flags_ticket_holders(self, client, elo_db, match_db, monkeypatch):
        """The home page's Filtered view shows ticket holders only."""
        import services.ticket_holders as ticket_holders

        monkeypatch.setattr(ticket_holders, "ensure_roster_fresh", lambda repo: None)
        monkeypatch.setattr(ticket_holders, "ticket_holder_ids", lambda repo: {"2"})
        seed_elo_data(elo_db, [
            {"user_id": "1", "name": "Alice", "online_event_elo": 1620},
            {"user_id": "2", "name": "Bob", "online_event_elo": 1580},
        ])
        conn = sqlite3.connect(str(elo_db))
        conn.execute("INSERT INTO events (event_name, start_date, is_active) VALUES ('Season 7', '2025-01-01', 1)")
        conn.commit()
        conn.close()
        seed_matches(match_db, [
            {"winner_id": "1", "loser_id": "2", "timestamp": "2025-01-15 12:00:00"},
        ])

        data = client.get("/api/leaderboard/event").get_json()

        assert data["ticket_roster"] is True
        assert {r["id"]: r["is_ticket_holder"] for r in data["leaderboard"]} == {"1": False, "2": True}

    def test_get_events(self, client, elo_db):
        conn = sqlite3.connect(str(elo_db))
        conn.execute("INSERT INTO events (event_name, start_date, is_active) VALUES ('Test', '2025-01-01', 1)")
        conn.commit()
        conn.close()

        resp = client.get("/api/events")
        assert resp.status_code == 200
        data = resp.get_json()
        assert "events" in data
        assert len(data["events"]) >= 1

    def test_get_elo_distribution(self, client):
        resp = client.get("/api/elo-distribution")
        assert resp.status_code == 200
        data = resp.get_json()
        assert "total_players" in data


class TestMatchRoutes:
    def test_available_dates_empty(self, client):
        resp = client.get("/api/match-history/available-dates")
        assert resp.status_code == 200
        data = resp.get_json()
        assert isinstance(data, list)

    def test_match_history_no_date(self, client):
        resp = client.get("/api/match-history")
        assert resp.status_code == 200

    def test_match_history_with_date(self, client, match_db):
        seed_matches(match_db, [
            {"winner_id": "1", "loser_id": "2", "timestamp": "2025-03-10 10:00:00"},
        ])
        resp = client.get("/api/match-history?date=2025-03-10")
        assert resp.status_code == 200
        data = resp.get_json()
        assert isinstance(data, list)

    def test_match_history_includes_replay_link(self, client, match_db):
        import sqlite3
        seed_matches(match_db, [
            {"winner_id": "1", "loser_id": "2", "timestamp": "2025-03-10 10:00:00"},
            {"winner_id": "3", "loser_id": "4", "timestamp": "2025-03-10 11:00:00"},
        ])
        replay = "https://playsorceryonline.com/replay/abc123"
        conn = sqlite3.connect(str(match_db))
        try:
            conn.execute("ALTER TABLE match_records ADD COLUMN replay_url TEXT")
        except sqlite3.OperationalError:
            pass
        conn.execute("UPDATE match_records SET replay_url = ? WHERE winner_id = '1'", (replay,))
        conn.commit()
        conn.close()
        def replays():
            resp = client.get("/api/match-history?date=2025-03-10")
            assert resp.status_code == 200
            return {m["winner_id"]: m["replay_url"] for m in resp.get_json()}

        # Logged out: nobody sees the link
        assert replays() == {"1": None, "3": None}
        # A player in the match sees it, winner or loser
        for player in ("1", "2"):
            with client.session_transaction() as sess:
                sess["user_id"] = player
            assert replays() == {"1": replay, "3": None}
        # Anyone else does not
        with client.session_transaction() as sess:
            sess["user_id"] = "3"
        assert replays() == {"1": None, "3": None}

    def test_replay_is_public_when_both_players_opt_in(self, client, match_db):
        import sqlite3
        from repositories.user_profiles import UserProfileRepository
        seed_matches(match_db, [
            {"winner_id": "1", "loser_id": "2", "timestamp": "2025-03-10 10:00:00"},
            {"winner_id": "3", "loser_id": "4", "timestamp": "2025-03-10 11:00:00"},
        ])
        replay = "https://playsorceryonline.com/replay/abc123"
        conn = sqlite3.connect(str(match_db))
        try:
            conn.execute("ALTER TABLE match_records ADD COLUMN replay_url TEXT")
        except sqlite3.OperationalError:
            pass
        conn.execute("UPDATE match_records SET replay_url = ?", (replay,))
        for user_id in ("1", "google_2", "3"):
            conn.execute(
                "INSERT INTO user_profiles (user_id, provider, display_name, first_login_at, last_login_at)"
                " VALUES (?, 'discord', 'P', 'now', 'now')",
                (user_id,),
            )
        conn.commit()
        conn.close()
        repo = UserProfileRepository(match_db)
        for user_id in ("1", "google_2", "3"):
            repo.set_profile_visibility(user_id, {"replays": True})

        resp = client.get("/api/match-history?date=2025-03-10")
        replays = {m["winner_id"]: m["replay_url"] for m in resp.get_json()}
        # 1 and 2 both opted in; 4 never did, so 3's match stays private
        assert replays == {"1": replay, "3": None}

    def test_admin_sees_every_replay_link(self, admin_session, match_db):
        import sqlite3
        seed_matches(match_db, [
            {"winner_id": "1", "loser_id": "2", "timestamp": "2025-03-10 10:00:00"},
        ])
        replay = "https://playsorceryonline.com/replay/abc123"
        conn = sqlite3.connect(str(match_db))
        try:
            conn.execute("ALTER TABLE match_records ADD COLUMN replay_url TEXT")
        except sqlite3.OperationalError:
            pass
        conn.execute("UPDATE match_records SET replay_url = ?", (replay,))
        conn.commit()
        conn.close()
        resp = admin_session.get("/api/match-history?date=2025-03-10")
        assert [m["replay_url"] for m in resp.get_json()] == [replay]

    def test_match_history_recap(self, client, match_db):
        import json
        import sqlite3

        conn = sqlite3.connect(match_db)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS daily_summaries (kind TEXT NOT NULL, date TEXT NOT NULL, "
            "payload TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY (kind, date))"
        )
        conn.execute(
            "INSERT INTO daily_summaries VALUES (?, ?, ?, ?)",
            ("daily", "2025-03-10", json.dumps({"title": "Daily Recap", "stats": {"total_matches": 4}}), "2025-03-10T23:00:00"),
        )
        conn.commit()
        conn.close()

        resp = client.get("/api/match-history/recap?date=2025-03-10")
        assert resp.status_code == 200
        assert resp.get_json()["stats"]["total_matches"] == 4

        assert client.get("/api/match-history/recap?date=2025-03-11").status_code == 404
        assert client.get("/api/match-history/recap?kind=weekly&date=2025-03-10").status_code == 404
        assert client.get("/api/match-history/recap?kind=monthly&date=2025-03-10").status_code == 400
        assert client.get("/api/match-history/recap?date=bad").status_code == 400


class TestMiscRoutes:
    def test_status(self, client):
        resp = client.get("/api/status")
        assert resp.status_code == 200
        assert resp.get_json()["status"] == "online"

    def test_community_endpoint(self, client):
        resp = client.get("/api/community")
        assert resp.status_code in (200, 500)

    def test_spotlight_endpoint(self, client):
        resp = client.get("/api/spotlight")
        assert resp.status_code == 200
        data = resp.get_json()
        assert "success" in data
        assert data["success"] is True
        # spotlight may be None if no data in test DBs
        if data.get("spotlight"):
            s = data["spotlight"]
            for key in ("type", "badge_text", "color", "title", "subtitle", "link"):
                assert key in s, f"Missing key: {key}"


class TestExternalMatchRoute:
    def test_missing_fields_returns_400(self, client):
        resp = client.post(
            "/api/report-external-match",
            json={"winner_id": "1"},
            headers={"X-API-Key": "test-api-key-123"},
        )
        assert resp.status_code == 400
        data = resp.get_json()
        assert "Missing required fields" in data["error"]

    def test_same_player_returns_400(self, client):
        resp = client.post(
            "/api/report-external-match",
            json={
                "winner_id": "1", "loser_id": "1",
                "winner_deck_url": "http://example.com",
                "loser_deck_url": "http://example.com",
                "source": "TestPlatform",
            },
            headers={"X-API-Key": "test-api-key-123"},
        )
        assert resp.status_code == 400
        assert "must be different" in resp.get_json()["error"]

    def test_empty_source_returns_400(self, client):
        resp = client.post(
            "/api/report-external-match",
            json={
                "winner_id": "1", "loser_id": "2",
                "winner_deck_url": "http://example.com",
                "loser_deck_url": "http://example.com",
                "source": "   ",
            },
            headers={"X-API-Key": "test-api-key-123"},
        )
        assert resp.status_code == 400


class TestAdminRoutes:
    """Admin routes tested via an admin session (localhost no longer grants admin)."""

    def test_audit_log_returns_entries(self, admin_session):
        resp = admin_session.get("/api/admin/audit-log")
        assert resp.status_code == 200
        data = resp.get_json()
        assert "entries" in data
        assert "total" in data

    def test_voice_stats_requires_admin(self, client):
        assert client.get("/api/admin/voice-stats").status_code in (401, 403)

    def test_voice_stats_counts_queue_games(self, admin_session, match_db):
        seed_matches(match_db, [
            {"winner_id": "1", "loser_id": "2", "timestamp": "2026-09-21 12:00:00"},
            {"winner_id": "1", "loser_id": "2", "timestamp": "2026-09-22T09:30:00.123456"},
            {"winner_id": "1", "loser_id": "2", "match_type": "testing",
             "timestamp": "2026-09-22T10:00:00"},
        ])
        MatchRepository._columns_ensured = False
        MatchRepository(db_path=match_db)
        conn = sqlite3.connect(str(match_db))
        conn.execute("ALTER TABLE match_records ADD COLUMN pairing_id INTEGER")
        conn.execute("UPDATE match_records SET pairing_id = rowid")
        conn.execute("UPDATE match_records SET voice = 1 WHERE rowid = 1")
        conn.commit()
        conn.close()

        resp = admin_session.get("/api/admin/voice-stats")

        assert resp.status_code == 200
        data = resp.get_json()

        def counts(split):
            return {"voice": split["voice"], "no_voice": split["no_voice"]}

        quiet = {"voice": 0, "no_voice": 0}
        assert {q: counts(c) for q, c in data["queues"].items()} == {
            "ranked": {"voice": 1, "no_voice": 1},
            "testing": {"voice": 0, "no_voice": 1},
            "limited": quiet,
        }
        assert [{k: v if k == "date" else counts(v) for k, v in day.items()} for day in data["days"]] == [
            {"date": "2026-09-21", "limited": quiet,
             "ranked": {"voice": 1, "no_voice": 0}, "testing": quiet},
            {"date": "2026-09-22", "limited": quiet,
             "ranked": {"voice": 0, "no_voice": 1}, "testing": {"voice": 0, "no_voice": 1}},
        ]

    def test_voice_stats_sums_pre_match_lifetime_elo(self, admin_session, match_db):
        seed_matches(match_db, [
            {"winner_id": "1", "loser_id": "2", "timestamp": "2026-09-21 12:00:00"},
            {"winner_id": "3", "loser_id": "4", "timestamp": "2026-09-21 13:00:00"},
            {"winner_id": "5", "loser_id": "6", "timestamp": "2026-09-21 14:00:00"},
        ])
        MatchRepository._columns_ensured = False
        MatchRepository(db_path=match_db)
        conn = sqlite3.connect(str(match_db))
        conn.execute("ALTER TABLE match_records ADD COLUMN pairing_id INTEGER")
        cols = {row[1] for row in conn.execute("PRAGMA table_info(match_records)")}
        for col in ("winner_lifetime_elo_change", "loser_lifetime_elo_change"):
            if col not in cols:
                conn.execute(f"ALTER TABLE match_records ADD COLUMN {col} INTEGER")
        conn.execute("UPDATE match_records SET pairing_id = rowid")
        conn.execute("UPDATE match_records SET voice = 1 WHERE rowid = 1")
        # Pre-match: voice game 1210 and 1190; no-voice game 1010 and 990;
        # the third game's loser has no stored change, so only its winner counts.
        conn.execute("""UPDATE match_records SET winner_lifetime_elo_after = 1220, winner_lifetime_elo_change = 10,
                        loser_lifetime_elo_after = 1180, loser_lifetime_elo_change = -10 WHERE rowid = 1""")
        conn.execute("""UPDATE match_records SET winner_lifetime_elo_after = 1020, winner_lifetime_elo_change = 10,
                        loser_lifetime_elo_after = 980, loser_lifetime_elo_change = -10 WHERE rowid = 2""")
        conn.execute("""UPDATE match_records SET winner_lifetime_elo_after = 1110, winner_lifetime_elo_change = 10,
                        loser_lifetime_elo_after = 1000, loser_lifetime_elo_change = NULL WHERE rowid = 3""")
        conn.commit()
        conn.close()

        ranked = admin_session.get("/api/admin/voice-stats").get_json()["queues"]["ranked"]

        assert (ranked["voice_elo_sum"], ranked["voice_elo_players"]) == (2400, 2)
        assert (ranked["no_voice_elo_sum"], ranked["no_voice_elo_players"]) == (3100, 3)

    def test_database_status(self, admin_session):
        resp = admin_session.get("/api/debug/database-status")
        assert resp.status_code == 200
        data = resp.get_json()
        assert "elo" in data
        assert "match_records" in data


@pytest.fixture()
def event_dir(tmp_path, monkeypatch):
    """Point the event repository at a temporary folder holding one event."""
    import repositories.events as events_module

    events_dir = tmp_path / "events"
    (events_dir / "Test Event").mkdir(parents=True)
    with open(events_dir / "Test Event" / "Test Eventtop8.json", "w",
              encoding="utf-8") as f:
        json.dump([{"id": "deck-1", "username": "winner",
                    "avatar": [{"name": "Druid"}], "spellbook": []}], f)
    monkeypatch.setattr(events_module, "TOP_8_DIR", events_dir)
    return events_dir


def _save_history(events_dir, url="https://sorcerytcg.com/events/abc123"):
    from repositories.events import EventRepository
    EventRepository(events_dir=events_dir).save_match_history("Test Event", {
        "event_url": url,
        "fetched_at": "2026-09-12T18:00:00",
        "players": [{
            "display_name": "Christian V",
            "username": "winner",
            "deck_id": "deck-1",
            "profile_image": "",
            "wins": 1,
            "losses": 0,
            "draws": 0,
            "matches": [{
                "round": 1,
                "phase": "Swiss",
                "result": "Win",
                "is_bye": False,
                "opponent": {"display_name": "Gideon M", "deck_id": "deck-2",
                             "profile_image": ""},
            }],
        }],
    })


class TestEventMatchHistoryRoutes:
    def test_reports_unavailable_before_any_import(self, client, event_dir):
        resp = client.get("/api/events/Test Event/match-history")
        assert resp.status_code == 200
        assert resp.get_json() == {
            "available": False, "by_deck_id": {}, "by_username": {},
            "avatar_stats": [],
        }

    def test_returns_history_keyed_by_deck(self, client, event_dir):
        _save_history(event_dir)
        resp = client.get("/api/events/Test Event/match-history")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["available"] is True
        assert data["event_url"] == "https://sorcerytcg.com/events/abc123"
        entry = data["by_deck_id"]["deck-1"]
        assert entry["avatar"] == "Druid"
        assert entry["matches"][0]["opponent"]["display_name"] == "Gideon M"

    def test_import_requires_admin(self, client, event_dir):
        resp = client.post("/api/events/Test Event/match-history",
                           json={"event_url": "https://sorcerytcg.com/events/abc123"})
        assert resp.status_code in (401, 403)

    def test_import_rejects_unknown_event(self, admin_session, event_dir):
        resp = admin_session.post(
            "/api/events/Nope/match-history",
            json={"event_url": "https://sorcerytcg.com/events/abc123"})
        assert resp.status_code == 404

    def test_import_rejects_a_non_event_url(self, admin_session, event_dir):
        resp = admin_session.post("/api/events/Test Event/match-history",
                                  json={"event_url": "https://example.com/nope"})
        assert resp.status_code == 400

    def test_import_reuses_the_url_from_a_previous_import(
        self, admin_session, event_dir, monkeypatch
    ):
        _save_history(event_dir, "https://sorcerytcg.com/events/stored123")
        started = {}

        import routes.api.events as events_routes

        def fake_start_job(target, args):
            started["args"] = args
            started["started"] = True

        monkeypatch.setattr(events_routes, "_start_job", fake_start_job)

        resp = admin_session.post("/api/events/Test Event/match-history", json={})
        assert resp.status_code == 202
        assert resp.get_json()["success"] is True
        assert started["started"] is True
        # (job_id, event_folder, event_url)
        assert started["args"][2] == "https://sorcerytcg.com/events/stored123"

    def test_import_without_any_url_is_rejected(self, admin_session, event_dir):
        resp = admin_session.post("/api/events/Test Event/match-history", json={})
        assert resp.status_code == 400


class TestSetDisplayName:
    """Players choose the name the site shows, and may change it later."""

    def _login(self, client, user_id="phil_1"):
        from repositories.user_profiles import UserProfileRepository
        UserProfileRepository().upsert_profile(user_id=user_id, display_name="schotti", provider="discord")
        with client.session_transaction() as sess:
            sess["user_id"] = user_id
            sess["username"] = "schotti"
            sess["auth_provider"] = "discord"
        return client

    def test_name_can_be_changed_after_it_was_set(self, client):
        from repositories.user_profiles import UserProfileRepository
        self._login(client)

        first = client.post("/api/player/phil_1/set-display-name", json={"display_name": "schotti"})
        assert first.status_code == 200
        second = client.post("/api/player/phil_1/set-display-name", json={"display_name": "Phil"})
        assert second.status_code == 200
        assert second.get_json()["display_name"] == "Phil"
        assert UserProfileRepository().get_by_user_id("phil_1")["custom_display_name"] == "Phil"

    def test_only_the_owner_can_rename(self, client):
        self._login(client)
        resp = client.post("/api/player/someone_else/set-display-name", json={"display_name": "Phil"})
        assert resp.status_code == 403

    def test_rename_requires_login(self, client):
        resp = client.post("/api/player/phil_1/set-display-name", json={"display_name": "Phil"})
        assert resp.status_code == 401

    def test_closing_the_name_bar_is_remembered(self, client):
        from repositories.user_profiles import UserProfileRepository
        self._login(client)
        assert not UserProfileRepository().get_by_user_id("phil_1").get("display_name_prompt_dismissed_at")
        assert client.post("/api/player/phil_1/display-name-prompt/dismiss").status_code == 200
        assert UserProfileRepository().get_by_user_id("phil_1")["display_name_prompt_dismissed_at"]
        assert client.post("/api/player/someone_else/display-name-prompt/dismiss").status_code == 403
        with client.session_transaction() as sess:
            sess.clear()
        assert client.post("/api/player/phil_1/display-name-prompt/dismiss").status_code == 401
