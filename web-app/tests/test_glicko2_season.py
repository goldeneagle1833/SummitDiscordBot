"""Glicko-2 seasons (Season 9 on) on the site: schema, admin fixes, top cut minimum."""

import filecmp
import sqlite3
from pathlib import Path

from services import glicko2_season as g2
from tests.conftest import seed_elo_data

EVENT_ID = 9


def _start_glicko_event(elo_db, mode="player"):
    conn = sqlite3.connect(str(elo_db))
    conn.execute(
        "INSERT INTO events (event_id, event_name, start_date, is_active, elo_mode, rating_system) "
        "VALUES (?, 'Season 9', '2027-01-01T00:00:00', 1, ?, 'glicko2')",
        (EVENT_ID, mode),
    )
    conn.commit()
    conn.close()


def _seed_match(match_db, winner, loser, ts):
    conn = sqlite3.connect(str(match_db))
    cols = {row[1] for row in conn.execute("PRAGMA table_info(match_records)")}
    for col in ("winner_lifetime_elo_change", "loser_lifetime_elo_change"):
        if col not in cols:
            conn.execute(f"ALTER TABLE match_records ADD COLUMN {col} INTEGER")
    cur = conn.execute(
        """INSERT INTO match_records
           (winner_id, winner_display_name, winner_elo_change, losser_id, losser_display_name,
            loser_elo_change, timestamp, source, match_type,
            winner_lifetime_elo_change, loser_lifetime_elo_change, event_id, rating_system)
           VALUES (?, ?, 0, ?, ?, 0, ?, 'Discord', 'ranked', 16, -16, ?, 'glicko2')""",
        (winner, f"P{winner}", loser, f"P{loser}", ts, EVENT_ID),
    )
    conn.commit()
    rowid = cur.lastrowid
    conn.close()
    return rowid


def _rebuild(elo_db, match_db):
    elo_conn, match_conn = sqlite3.connect(str(elo_db)), sqlite3.connect(str(match_db))
    try:
        g2.rebuild_season(elo_conn, match_conn, g2.get_event(elo_conn))
        elo_conn.commit()
        match_conn.commit()
    finally:
        elo_conn.close()
        match_conn.close()


def _event_elos(elo_db):
    conn = sqlite3.connect(str(elo_db))
    try:
        return dict(conn.execute("SELECT user_id, online_event_elo FROM overall_standings"))
    finally:
        conn.close()


def test_web_copy_matches_the_bot_module():
    web = Path(__file__).resolve().parents[1] / "services" / "glicko2_season.py"
    bot = Path(__file__).resolve().parents[2] / "discord-bot" / "services" / "glicko2_season.py"
    assert filecmp.cmp(bot, web, shallow=False), "keep both glicko2_season.py copies identical"


def test_startup_migration_adds_the_glicko2_schema(app, elo_db, match_db):
    conn = sqlite3.connect(str(elo_db))
    events = {row[1] for row in conn.execute("PRAGMA table_info(events)")}
    standings = {row[1] for row in conn.execute("PRAGMA table_info(overall_standings)")}
    conn.close()
    assert "rating_system" in events and "online_event_rating" in standings
    conn = sqlite3.connect(str(match_db))
    matches = {row[1] for row in conn.execute("PRAGMA table_info(match_records)")}
    conn.close()
    assert {"event_id", "rating_system"} <= matches


def test_remove_match_rebuilds_the_glicko2_season(admin_session, elo_db, match_db):
    _start_glicko_event(elo_db)
    seed_elo_data(elo_db, [{"user_id": u, "name": f"P{u}"} for u in ("1", "2", "3")])
    _seed_match(match_db, "1", "2", "2027-01-02T10:00:00")
    bad = _seed_match(match_db, "2", "3", "2027-01-02T11:00:00")
    _seed_match(match_db, "3", "1", "2027-01-02T12:00:00")
    _rebuild(elo_db, match_db)

    resp = admin_session.delete(f"/api/admin/remove-match/{bad}")
    assert resp.status_code == 200, resp.get_json()

    # Same as a season that only ever had the two remaining games
    p1, p2 = g2.play(g2.Rating(), g2.Rating(), "2027-01-02T10:00:00")
    p3, p1 = g2.play(g2.Rating(), p1, "2027-01-02T12:00:00")
    assert _event_elos(elo_db) == {"1": p1.display, "2": p2.display, "3": p3.display}


def test_leaderboard_marks_entries_short_of_the_top_cut_minimum(client, elo_db, match_db):
    _start_glicko_event(elo_db)
    seed_elo_data(elo_db, [{"user_id": u, "name": f"P{u}"} for u in ("1", "2", "3", "4")])
    for i in range(8):
        _seed_match(match_db, "1", "2", f"2027-01-02T10:{i:02d}:00")
    _seed_match(match_db, "3", "4", "2027-01-03T10:00:00")
    _rebuild(elo_db, match_db)

    data = client.get("/api/leaderboard/event").get_json()

    assert data["top_cut_min_games"] == g2.TOP_CUT_MIN_GAMES
    flags = {row["id"]: row["top_cut_eligible"] for row in data["leaderboard"]}
    assert flags == {"1": True, "2": True, "3": False, "4": False}


def test_elo_seasons_have_no_minimum(client, elo_db):
    conn = sqlite3.connect(str(elo_db))
    conn.execute(
        "INSERT INTO events (event_id, event_name, start_date, is_active) VALUES (8, 'S8', '2026-10-01', 1)"
    )
    conn.commit()
    conn.close()
    assert client.get("/api/leaderboard/event").get_json()["top_cut_min_games"] == 0


# --- Admin Rating Stats + Recalculate ---------------------------------------


def _player(elo_db, uid):
    conn = sqlite3.connect(str(elo_db))
    try:
        return g2.load_player(conn, uid)
    finally:
        conn.close()


def _prod_id_types(match_db):
    """Production's match_records stores player ids as INTEGER (the test fixture uses
    TEXT), the same type event_rating_adjustments uses, so rebuilds see one player."""
    conn = sqlite3.connect(str(match_db))
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'match_records'").fetchone()[0]
    sql = sql.replace("winner_id TEXT", "winner_id INTEGER").replace("losser_id TEXT", "losser_id INTEGER")
    conn.execute("ALTER TABLE match_records RENAME TO match_records_text_ids")
    conn.execute(sql)
    conn.execute("INSERT INTO match_records SELECT * FROM match_records_text_ids")
    conn.execute("DROP TABLE match_records_text_ids")
    conn.commit()
    conn.close()


# Admin sets are stamped with the real time, so these games are in the past
def _three_games(elo_db, match_db):
    _prod_id_types(match_db)
    _start_glicko_event(elo_db)
    seed_elo_data(elo_db, [{"user_id": u, "name": f"P{u}"} for u in ("1", "2", "3")])
    ids = [
        _seed_match(match_db, "1", "2", "2026-01-02T10:00:00"),
        _seed_match(match_db, "2", "3", "2026-01-02T11:00:00"),
        _seed_match(match_db, "3", "1", "2026-01-02T12:00:00"),
    ]
    _rebuild(elo_db, match_db)
    return ids


def test_rating_stats_lists_the_season_entry(admin_session, elo_db, match_db):
    _three_games(elo_db, match_db)
    resp = admin_session.get("/api/admin/rating-stats/1")
    assert resp.status_code == 200, resp.get_json()
    data = resp.get_json()
    season = data["season"][0]
    assert season["ladder"] == "season" and season["system"] == "glicko2"
    assert season["games"] == 2 and season["rd"] and season["vol"]
    assert data["limits"]["rd"] == [g2.RD_MIN, g2.RD_MAX]


def test_rating_stats_needs_an_admin(client, elo_db):
    assert client.get("/api/admin/rating-stats/1").status_code in (401, 403)
    assert client.post("/api/admin/recalculate-ratings").status_code in (401, 403)


def test_set_rd_and_volatility_survive_a_rebuild_and_are_audited(admin_session, elo_db, match_db, app):
    _three_games(elo_db, match_db)
    before = _player(elo_db, "1")
    resp = admin_session.post("/api/admin/rating-stats/1",
                              json={"ladder": "season", "rd": 120, "vol": 0.05})
    assert resp.status_code == 200, resp.get_json()
    after = _player(elo_db, "1")
    assert round(after.rd) == 120 and after.vol == 0.05
    assert after.rating == before.rating  # rating left alone

    _rebuild(elo_db, match_db)
    rebuilt = _player(elo_db, "1")
    assert round(rebuilt.rd) == 120 and rebuilt.vol == 0.05
    assert round(rebuilt.rating, 6) == round(before.rating, 6)

    logs = admin_session.get("/api/admin/audit-log").get_json()
    entries = logs["entries"]
    assert any(e.get("action") == "web_set_rating_stats" for e in entries), logs


def test_rd_only_set_keeps_the_replayed_rating_after_a_match_is_removed(admin_session, elo_db, match_db):
    ids = _three_games(elo_db, match_db)
    admin_session.post("/api/admin/rating-stats/1", json={"ladder": "season", "rd": 150})
    # Removing the first game changes P1's rating; the RD-only set must not pin
    # the old rating back on
    resp = admin_session.delete(f"/api/admin/remove-match/{ids[0]}")
    assert resp.status_code == 200, resp.get_json()
    p2, p3 = g2.play(g2.Rating(), g2.Rating(), "2026-01-02T11:00:00")
    p3, p1 = g2.play(p3, g2.Rating(), "2026-01-02T12:00:00")
    entry = _player(elo_db, "1")
    assert entry.display == p1.display and round(entry.rd) == 150


def test_set_rating_and_rd_together(admin_session, elo_db, match_db):
    _three_games(elo_db, match_db)
    resp = admin_session.post("/api/admin/rating-stats/2",
                              json={"ladder": "season", "rating": 1700, "rd": 90})
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["after"]["rating"] == 1700 and round(body["after"]["rd"]) == 90
    _rebuild(elo_db, match_db)
    entry = _player(elo_db, "2")
    assert entry.display == 1700 and round(entry.rd) == 90


def test_set_rating_stats_rejects_out_of_range_values(admin_session, elo_db, match_db):
    _three_games(elo_db, match_db)
    for body in ({"rd": 20}, {"rd": 400}, {"vol": 0.9}, {"rating": -5}, {"rating": "abc"}, {}):
        resp = admin_session.post("/api/admin/rating-stats/1", json={"ladder": "season", **body})
        assert resp.status_code == 400, body


def test_set_avatar_entry_in_an_avatar_season(admin_session, elo_db, match_db):
    _prod_id_types(match_db)
    _start_glicko_event(elo_db, mode="avatar")
    seed_elo_data(elo_db, [{"user_id": u, "name": f"P{u}"} for u in ("1", "2")])
    conn = sqlite3.connect(str(match_db))
    _seed_match(match_db, "1", "2", "2026-01-02T10:00:00")
    conn.execute("UPDATE match_records SET winner_avatar = 'Sorcerer', loser_avatar = 'Druid'")
    conn.commit()
    conn.close()
    _rebuild(elo_db, match_db)

    resp = admin_session.post("/api/admin/rating-stats/1",
                              json={"ladder": "season", "avatar": "Sorcerer", "rating": 1650, "rd": 100})
    assert resp.status_code == 200, resp.get_json()
    _rebuild(elo_db, match_db)
    conn = sqlite3.connect(str(elo_db))
    entry = g2.load_avatar(conn, EVENT_ID, "1", "Sorcerer")
    conn.close()
    assert entry.display == 1650 and round(entry.rd) == 100
    stats = admin_session.get("/api/admin/rating-stats/1").get_json()
    assert [e["avatar"] for e in stats["season"]] == [None, "Sorcerer"]


def test_lifetime_avatar_set_survives_a_lifetime_rebuild(admin_session, elo_db, match_db):
    _start_glicko_event(elo_db)
    seed_elo_data(elo_db, [{"user_id": "1", "name": "P1"}])
    conn = sqlite3.connect(str(elo_db))
    g2.freeze_lifetime(conn)
    conn.commit()
    conn.close()
    resp = admin_session.post("/api/admin/rating-stats/1",
                              json={"ladder": "lifetime", "avatar": "Sorcerer", "rating": 1600, "vol": 0.04})
    assert resp.status_code == 200, resp.get_json()
    elo_conn, match_conn = sqlite3.connect(str(elo_db)), sqlite3.connect(str(match_db))
    g2.ensure_match_schema(match_conn)
    g2.rebuild_lifetime(elo_conn, match_conn)
    entry = g2.load_lifetime_avatar(elo_conn, "1", "Sorcerer")
    elo_conn.close()
    match_conn.close()
    assert entry.display == 1600 and entry.vol == 0.04


def test_recalculate_ratings_replays_the_season(admin_session, elo_db, match_db):
    _three_games(elo_db, match_db)
    expected = _event_elos(elo_db)
    conn = sqlite3.connect(str(elo_db))
    conn.execute("UPDATE overall_standings SET online_event_elo = 1999, online_event_rating = 1999 WHERE user_id = '1'")
    conn.commit()
    conn.close()
    resp = admin_session.post("/api/admin/recalculate-ratings", json={})
    assert resp.status_code == 200, resp.get_json()
    assert "Recalculated" in resp.get_json()["message"]
    assert _event_elos(elo_db) == expected


def test_recalculate_ratings_refuses_when_nothing_is_glicko2(admin_session, elo_db):
    seed_elo_data(elo_db, [{"user_id": "1", "name": "P1"}])
    resp = admin_session.post("/api/admin/recalculate-ratings", json={})
    assert resp.status_code == 400


def test_old_spot_resets_still_replay(app, elo_db, match_db):
    """Adjustments saved before the rd/vol/keep_rating columns still rebuild as rating sets."""
    _three_games(elo_db, match_db)
    conn = sqlite3.connect(str(elo_db))
    conn.execute(
        "INSERT INTO event_rating_adjustments (event_id, user_id, avatar, rating, created_at) "
        "VALUES (?, '3', NULL, 1800, '2026-01-02T13:00:00')",
        (EVENT_ID,),
    )
    conn.commit()
    conn.close()
    _rebuild(elo_db, match_db)
    assert _event_elos(elo_db)["3"] == 1800


def _seed_avatar_match(match_db, winner, w_avatar, loser, l_avatar, ts):
    conn = sqlite3.connect(str(match_db))
    cols = {row[1] for row in conn.execute("PRAGMA table_info(match_records)")}
    for col in ("winner_lifetime_elo_change", "loser_lifetime_elo_change"):
        if col not in cols:
            conn.execute(f"ALTER TABLE match_records ADD COLUMN {col} INTEGER")
    conn.execute(
        """INSERT INTO match_records
           (winner_id, winner_display_name, winner_elo_change, losser_id, losser_display_name,
            loser_elo_change, timestamp, source, match_type,
            winner_lifetime_elo_change, loser_lifetime_elo_change, event_id, rating_system,
            winner_avatar, loser_avatar)
           VALUES (?, ?, 0, ?, ?, 0, ?, 'Discord', 'ranked', 16, -16, ?, 'glicko2', ?, ?)""",
        (winner, f"P{winner}", loser, f"P{loser}", ts, EVENT_ID, w_avatar, l_avatar),
    )
    conn.commit()
    conn.close()


def test_avatar_top_players_match_the_glicko2_leaderboard(client, elo_db, match_db):
    """PSO's per-avatar top player (default call) = the season leaderboard's order and rank."""
    _start_glicko_event(elo_db, mode="avatar")
    seed_elo_data(elo_db, [{"user_id": u, "name": f"P{u}"} for u in ("1", "2", "3", "4", "5")])
    # 1 (Imposter) settles high, 3 (Imposter) settles a bit lower, 5 (Imposter) is provisional
    for i in range(9):
        _seed_avatar_match(match_db, "1", "Imposter", "2", "Witch", f"2027-01-02T10:{i:02d}:00")
    for i in range(5):
        _seed_avatar_match(match_db, "3", "Imposter", "4", "Witch", f"2027-01-03T10:{i:02d}:00")
        _seed_avatar_match(match_db, "4", "Witch", "3", "Imposter", f"2027-01-03T11:{i:02d}:00")
    _seed_avatar_match(match_db, "5", "Imposter", "2", "Witch", "2027-01-04T10:00:00")
    _rebuild(elo_db, match_db)

    board = client.get("/api/leaderboard/event").get_json()["leaderboard"]
    imposter_board = [(r["id"], r["rank"]) for r in board if r["avatar"] == "Imposter"]

    data = client.get("/api/leaderboard/avatars?avatar=imposter").get_json()
    assert data["rank_by"] == "elo"
    entries = data["avatars"][0]["entries"]
    assert [(e["user_id"], e["overall_rank"]) for e in entries] == imposter_board
    assert [e["user_id"] for e in entries] == ["1", "3", "5"]
    assert [e["rank"] for e in entries] == [1, 2, None]
    assert entries[2]["provisional"] is True
