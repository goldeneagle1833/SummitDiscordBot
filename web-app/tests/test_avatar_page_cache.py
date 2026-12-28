"""Saved copies of the per-Avatar page endpoints, and stale-file serving."""

import json
import os
import sqlite3
import threading
import time

from routes.api import avatars as avatars_routes
from services import shared_stats_cache
from services.shared_stats_cache import SharedStatsCache


def _deck(avatar):
    return json.dumps({"avatar": [{"name": avatar}], "spellbook": [{"name": "X", "quantity": 1}]})


def _games(match_db, rows):
    conn = sqlite3.connect(str(match_db))
    conn.executemany(
        """INSERT INTO match_records (match_id, winner_id, losser_id, timestamp,
               json_deck_data_winner, json_deck_data_loser, match_type, source)
           VALUES (?, '1', '2', ?, ?, ?, 'ranked', 'Discord')""", rows)
    conn.commit()
    conn.close()


class TestStaleFile:
    def test_stale_file_served_at_once_then_refreshed(self):
        cache = SharedStatsCache("stale-test", version=1, ttl=60)
        path = cache._path(("k",))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"v": "old"}))
        old = time.time() - 3600
        os.utime(path, (old, old))

        release = threading.Event()

        def build():
            release.wait(5)
            return {"v": "new"}

        start = time.time()
        assert cache.get(("k",), build) == {"v": "old"}   # no wait for the rebuild
        assert time.time() - start < 1
        release.set()
        for _ in range(50):
            if cache._mem[("k",)][1] == {"v": "new"}:
                break
            time.sleep(0.05)
        assert cache.get(("k",), build) == {"v": "new"}

    def test_no_file_still_builds(self):
        cache = SharedStatsCache("nofile-test", version=1, ttl=60)
        assert cache.get(("k",), lambda: {"v": 1}) == {"v": 1}


class TestAvatarDetailCache:
    def test_each_avatar_gets_its_own_copy(self, client, match_db, monkeypatch):
        monkeypatch.setattr(avatars_routes, "_is_known_avatar", lambda name: True)
        monkeypatch.setattr(avatars_routes, "MATCH_RECORDS_DB_PATH", match_db)
        rows = [(f"g{i}", f"2026-11-0{1 + i % 8} 12:00:00", _deck("Sparkmage"), _deck("Geomancer"))
                for i in range(12)]
        _games(match_db, rows)

        a = client.get("/api/avatar/Sparkmage/matchups?source=discord").get_json()
        b = client.get("/api/avatar/Geomancer/matchups?source=discord").get_json()
        assert a["matchups"][0]["opponent"] == "Geomancer" and a["matchups"][0]["wins"] == 12
        assert b["matchups"][0]["opponent"] == "Sparkmage" and b["matchups"][0]["losses"] == 12

        # Served from the saved copy: new games don't show until it refreshes
        _games(match_db, [("late", "2026-11-09 12:00:00", _deck("Geomancer"), _deck("Sparkmage"))])
        again = client.get("/api/avatar/Sparkmage/matchups?source=discord").get_json()
        assert again == a

    def test_unknown_avatar_is_not_saved(self, client, monkeypatch):
        monkeypatch.setattr(avatars_routes, "_is_known_avatar", lambda name: False)
        client.get("/api/avatar/NotARealAvatar/matchups?source=discord")
        assert not avatars_routes._avatar_cache._mem
        assert not list(shared_stats_cache.CACHE_DIR.glob("avatar-detail-*.json")) if shared_stats_cache.CACHE_DIR.exists() else True

    def test_odd_query_args_skip_the_cache(self, client, monkeypatch):
        monkeypatch.setattr(avatars_routes, "_is_known_avatar", lambda name: True)
        client.get("/api/avatar/Sparkmage/matchups?source=discord&junk=1")
        assert not avatars_routes._avatar_cache._mem


class TestPrime:
    def test_prime_builds_only_when_no_file(self):
        cache = SharedStatsCache("prime-test", version=1, ttl=60)
        calls = []

        def build():
            calls.append(1)
            return {"v": 1}

        assert cache.prime(("k",), build) is True
        assert cache._path(("k",)).exists()
        assert cache.prime(("k",), build) is False   # saved copy exists
        assert len(calls) == 1


class TestAvatarPrewarm:
    def test_builds_every_avatar_then_visits_use_it(self, app, client, match_db, monkeypatch):
        monkeypatch.setattr(avatars_routes, "_is_known_avatar", lambda name: True)
        monkeypatch.setattr(avatars_routes, "MATCH_RECORDS_DB_PATH", match_db)
        monkeypatch.setattr(avatars_routes, "_avatars_by_play", lambda: ["Sparkmage", "Geomancer"])
        monkeypatch.setattr(avatars_routes, "_prewarm_tried", set())
        rows = [(f"g{i}", f"2026-11-0{1 + i % 8} 12:00:00", _deck("Sparkmage"), _deck("Geomancer"))
                for i in range(12)]
        _games(match_db, rows)

        built = avatars_routes.prewarm_avatar_pages(app, pause=0)
        assert built >= 2   # matchups at least, for both Avatars
        files = list(shared_stats_cache.CACHE_DIR.glob("avatar-detail-*.json"))
        assert len(files) == built

        # A second pass finds everything saved and builds nothing
        assert avatars_routes.prewarm_avatar_pages(app, pause=0) == 0

        # A visit is served from the pre-built copy (new games not in it yet)
        avatars_routes._avatar_cache.clear()
        _games(match_db, [("late", "2026-11-09 12:00:00", _deck("Geomancer"), _deck("Sparkmage"))])
        got = client.get("/api/avatar/Sparkmage/matchups?source=discord").get_json()
        assert got["matchups"][0]["wins"] == 12 and got["matchups"][0]["losses"] == 0

    def test_stop_event_ends_pass(self, app, monkeypatch):
        monkeypatch.setattr(avatars_routes, "_avatars_by_play", lambda: ["Sparkmage"])
        stop = threading.Event()
        stop.set()
        assert avatars_routes.prewarm_avatar_pages(app, pause=0, stop=stop) == 0

    def test_play_order_falls_back_to_names(self, monkeypatch):
        import services.deck_guides as dg
        monkeypatch.setattr(dg, "avatar_names", lambda: ["A", "B"])
        monkeypatch.setattr(avatars_routes, "MATCH_RECORDS_DB_PATH", "/nonexistent/x.db")
        assert avatars_routes._avatars_by_play() == ["A", "B"]

    def test_play_order_most_played_first(self, match_db, monkeypatch):
        import services.deck_guides as dg
        monkeypatch.setattr(dg, "avatar_names", lambda: ["Avalanche", "Geomancer", "Sparkmage"])
        monkeypatch.setattr(avatars_routes, "MATCH_RECORDS_DB_PATH", match_db)
        monkeypatch.setattr(avatars_routes, "live_matches", lambda: "match_records")
        _games(match_db, [(f"g{i}", "2026-11-02 12:00:00", _deck("Sparkmage"), _deck("Sparkmage" if i % 2 else "Geomancer"))
                          for i in range(6)])
        assert avatars_routes._avatars_by_play() == ["Sparkmage", "Geomancer", "Avalanche"]
