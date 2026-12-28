"""No contest games: profile list + Mod Tools / Audit Log summary, read from the bot's log."""

import importlib.util
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import webapp_config
from tests.conftest import seed_elo_data

# Build the tables with the bot's own code so the layout matches production
_BOT_REPOS = Path(__file__).resolve().parents[2] / "discord-bot" / "repositories"


def _load(name):
    spec = importlib.util.spec_from_file_location(f"bot_{name}", _BOT_REPOS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bot_no_contest = _load("no_contest_repo")
bot_waits = _load("queue_wait_log_repo")


@pytest.fixture
def db(app, elo_db, monkeypatch):
    path = webapp_config.MATCH_RECORDS_DB_PATH
    monkeypatch.setattr(bot_no_contest, "DB_NAME", str(path))
    monkeypatch.setattr(bot_waits, "DB_NAME", str(path))
    seed_elo_data(elo_db, [
        {"user_id": "10", "name": "Dodger"},
        {"user_id": "20", "name": "Strong Player"},
        {"user_id": "30", "name": "Third"},
    ])
    return path


def _pairing(pid, p1, p2, paired_at, a1=None, a2=None):
    return {
        "pairing_id": pid, "guild_id": 1, "player1_id": p1, "player2_id": p2,
        "player1_avatar": a1, "player2_avatar": a2, "created_at": paired_at.isoformat(),
    }


def _no_contest(pid, p1, p2, reported_at, reporter=None, queue="ranked", a1=None, a2=None):
    pairing = _pairing(pid, p1, p2, reported_at - timedelta(minutes=2), a1, a2)
    return bot_no_contest.record_no_contest(pairing, queue, reporter_id=reporter, reported_at=reported_at)


def test_profile_empty_before_the_bot_logs_anything(client, db):
    data = client.get("/api/player/10/no-contests").get_json()
    assert data["games"] == [] and data["pagination"]["total"] == 0


def test_profile_lists_games_and_hides_reporter_from_visitors(client, db):
    now = datetime.now()
    _no_contest(1, 10, 20, now - timedelta(hours=1), reporter=10, a1="Sparkmage", a2="Witch")
    _no_contest(2, 30, 10, now, reporter=None, queue="testing")
    _no_contest(3, 20, 30, now)  # not this player's

    data = client.get("/api/player/10/no-contests").get_json()
    games = data["games"]
    assert [g["opponent_name"] for g in games] == ["Third", "Strong Player"]
    assert games[0]["queue_label"] == "Casual"
    assert all("reported_by" not in g and "avatar" not in g for g in games)
    assert data["pagination"]["total"] == 2


def test_owner_sees_who_reported_and_avatars(client, db):
    _no_contest(1, 10, 20, datetime.now(), reporter=20, a1="Sparkmage", a2="Witch")
    with client.session_transaction() as sess:
        sess["user_id"] = "10"
    games = client.get("/api/player/10/no-contests").get_json()["games"]
    assert games[0]["reported_by"] == "opponent"
    assert games[0]["avatar"] == "Sparkmage" and games[0]["opponent_avatar"] == "Witch"


def test_admin_sees_who_reported(admin_session, db):
    _no_contest(1, 10, 20, datetime.now(), reporter=10)
    games = admin_session.get("/api/player/20/no-contests").get_json()["games"]
    assert games[0]["reported_by"] == "opponent"
    games = admin_session.get("/api/player/10/no-contests").get_json()["games"]
    assert games[0]["reported_by"] == "you"


def test_paging(client, db):
    now = datetime.now()
    for i in range(12):
        _no_contest(i + 1, 10, 20, now - timedelta(minutes=i))
    data = client.get("/api/player/10/no-contests?page=2&per_page=5").get_json()
    assert len(data["games"]) == 5
    assert data["pagination"]["total_pages"] == 3 and data["pagination"]["has_next"]


def test_summary_needs_a_moderator(client, user_session, db):
    assert user_session.get("/api/mod-tools/no-contests").status_code in (401, 403)


def test_summary_shows_reporter_and_quick_requeue(admin_session, db):
    reported = datetime.now() - timedelta(hours=2)
    _no_contest(1, 10, 20, reported, reporter=10, a1="Sparkmage", a2="Witch")
    # Dodger queues again 3 minutes later; the opponent only 40 minutes later
    bot_waits.record_queue_wait("10", "ranked", "pso", "matched",
                                reported + timedelta(minutes=3), reported + timedelta(minutes=5))
    bot_waits.record_queue_wait("20", "ranked", "pso", "left",
                                reported + timedelta(minutes=40), reported + timedelta(minutes=50))
    # A wait that began before the no contest does not count as a requeue
    bot_waits.record_queue_wait("20", "ranked", "pso", "matched",
                                reported - timedelta(minutes=30), reported - timedelta(minutes=2))

    data = admin_session.get("/api/mod-tools/no-contests?days=7").get_json()
    assert data["success"] and data["total"] == 1 and data["quick_requeue_games"] == 1
    game = data["games"][0]
    assert game["queue_label"] == "Ranked" and game["reporter_known"]
    assert game["minutes_at_table"] == 2.0
    dodger, other = game["players"]
    assert (dodger["name"], dodger["reported"], dodger["requeue_minutes"], dodger["quick_requeue"]) == (
        "Dodger", True, 3.0, True)
    assert (other["reported"], other["requeue_minutes"], other["quick_requeue"]) == (False, 40.0, False)
    top = data["players"][0]
    assert (top["name"], top["no_contests"], top["reported"], top["quick_requeues"]) == ("Dodger", 1, 1, 1)


def test_summary_days_filter(admin_session, db):
    _no_contest(1, 10, 20, datetime.now() - timedelta(days=40))
    _no_contest(2, 10, 30, datetime.now())
    assert admin_session.get("/api/mod-tools/no-contests").get_json()["total"] == 1
    assert admin_session.get("/api/mod-tools/no-contests?days=0").get_json()["total"] == 2


def test_no_contests_never_count_as_matches(client, db):
    """The log lives in its own table; the match tables stay empty."""
    _no_contest(1, 10, 20, datetime.now(), reporter=10)
    conn = sqlite3.connect(str(db))
    try:
        assert conn.execute("SELECT COUNT(*) FROM match_records").fetchone()[0] == 0
    finally:
        conn.close()
    data = client.get("/api/player/10").get_json()
    assert data.get("wins", 0) == 0 and data.get("losses", 0) == 0


# ── admins pick the winner of a no contest game ──────────────────────

def _game_id(admin_session):
    return admin_session.get("/api/mod-tools/no-contests").get_json()["games"][0]["id"]


def test_admin_can_pick_a_winner_and_bot_finishes_it(admin_session, db):
    _no_contest(1, 10, 20, datetime.now() - timedelta(minutes=5), reporter=10)
    data = admin_session.get("/api/mod-tools/no-contests").get_json()
    assert data["can_pick_winner"] is True
    gid = data["games"][0]["id"]
    assert data["games"][0]["winner_pick"] is None

    res = admin_session.post(f"/api/mod-tools/no-contests/{gid}/winner", json={"winner_id": "20", "confirm": True})
    assert res.status_code == 201
    pick = res.get_json()["winner_pick"]
    assert pick["status"] == "pending" and pick["winner_id"] == "20" and pick["winner_name"] == "Strong Player"

    # The bot's side sees it with the game details, and loser filled in
    pending = bot_no_contest.get_pending_awards()
    assert len(pending) == 1
    assert (pending[0]["winner_id"], pending[0]["loser_id"]) == ("20", "10")
    assert pending[0]["pairing_id"] == 1 and pending[0]["queue_type"] == "ranked"

    # A second pick is refused while the first waits
    again = admin_session.post(f"/api/mod-tools/no-contests/{gid}/winner", json={"winner_id": "10", "confirm": True})
    assert again.status_code == 409

    bot_no_contest.finish_award(pending[0]["id"], "done", "Strong Player beat Dodger, match #77", match_id=77)
    game = admin_session.get("/api/mod-tools/no-contests").get_json()["games"][0]
    assert game["winner_pick"]["status"] == "done" and game["winner_pick"]["match_id"] == 77
    assert bot_no_contest.award_already_done(gid) == 77

    # Both players' lists say a moderator picked it
    with admin_session.session_transaction() as sess:
        sess["user_id"] = "10"
    mine = admin_session.get("/api/player/10/no-contests").get_json()["games"][0]
    assert mine["winner_picked"] == {"won": False, "match_id": 77}


def test_failed_pick_can_be_tried_again(admin_session, db):
    _no_contest(1, 10, 20, datetime.now() - timedelta(minutes=5))
    gid = _game_id(admin_session)
    admin_session.post(f"/api/mod-tools/no-contests/{gid}/winner", json={"winner_id": "10", "confirm": True})
    award = bot_no_contest.get_pending_awards()[0]
    bot_no_contest.finish_award(award["id"], "error", "Something went wrong")
    game = admin_session.get("/api/mod-tools/no-contests").get_json()["games"][0]
    assert game["winner_pick"]["status"] == "error"
    res = admin_session.post(f"/api/mod-tools/no-contests/{gid}/winner", json={"winner_id": "20", "confirm": True})
    assert res.status_code == 201


def test_pick_checks_winner_and_confirmation(admin_session, db):
    _no_contest(1, 10, 20, datetime.now() - timedelta(minutes=5))
    gid = _game_id(admin_session)
    url = f"/api/mod-tools/no-contests/{gid}/winner"
    assert admin_session.post(url, json={"winner_id": "10"}).status_code == 400
    assert admin_session.post(url, json={"winner_id": "30", "confirm": True}).status_code == 400
    assert admin_session.post(f"/api/mod-tools/no-contests/{gid + 99}/winner",
                              json={"winner_id": "10", "confirm": True}).status_code == 404
    assert bot_no_contest.get_pending_awards() == []


def test_moderators_and_players_cannot_pick(client, user_session, db):
    from repositories.moderation_repo import ModeratorsRepository
    _no_contest(1, 10, 20, datetime.now() - timedelta(minutes=5))
    assert user_session.post("/api/mod-tools/no-contests/1/winner",
                             json={"winner_id": "10", "confirm": True}).status_code in (401, 403)
    ModeratorsRepository().add("444444444444444444", "Mod")
    with client.session_transaction() as sess:
        sess["user_id"] = "444444444444444444"
        sess["username"] = "Mod"
    assert client.get("/api/mod-tools/no-contests").get_json()["can_pick_winner"] is False
    assert client.post("/api/mod-tools/no-contests/1/winner",
                       json={"winner_id": "10", "confirm": True}).status_code == 403


def test_players_without_a_ladder_name_get_their_match_card_name(admin_session, db):
    """Casual/Unranked-only players have no standing; their Discord name comes from the match card."""
    _no_contest(1, 10, 40, datetime.now() - timedelta(minutes=5), queue="unranked")
    conn = sqlite3.connect(str(db))
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS active_match_cards (id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " pairing_id INTEGER NOT NULL, player1_id INTEGER NOT NULL, player1_global TEXT NOT NULL,"
            " player2_id INTEGER NOT NULL, player2_global TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT INTO active_match_cards (pairing_id, player1_id, player1_global, player2_id, player2_global)"
            " VALUES (1, 10, 'Dodger', 40, 'Newcomer')"
        )
        conn.commit()
    finally:
        conn.close()
    game = admin_session.get("/api/mod-tools/no-contests").get_json()["games"][0]
    assert [p["name"] for p in game["players"]] == ["Dodger", "Newcomer"]
    assert game["pairing_id"] == 1


def test_games_carry_the_pso_replay_link(admin_session, db, monkeypatch):
    """Replay link saved on the pairing (bot's own active_pairings layout); Limited has none."""
    conn = sqlite3.connect(str(db))
    try:
        # Same shape the bot builds (create_active_pairings_table + replay_url migration)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS active_pairings (pairing_id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " guild_id INTEGER, player1_id INTEGER, player2_id INTEGER, created_at TEXT,"
            " status TEXT DEFAULT 'active', match_type TEXT DEFAULT 'ranked')"
        )
        conn.execute("ALTER TABLE active_pairings ADD COLUMN replay_url TEXT")
        conn.execute("INSERT INTO active_pairings (pairing_id, replay_url) VALUES (7, 'https://play.example/replay/7')")
        conn.execute("INSERT INTO active_pairings (pairing_id, replay_url) VALUES (8, 'javascript:alert(1)')")
        conn.commit()
    finally:
        conn.close()
    now = datetime.now()
    _no_contest(7, 10, 20, now - timedelta(minutes=5))
    _no_contest(8, 10, 30, now - timedelta(minutes=6))
    _no_contest(9, 20, 30, now - timedelta(minutes=7))
    _no_contest(7, 20, 30, now - timedelta(minutes=8), queue="limited")  # Limited pairing ids are separate
    games = {(g["pairing_id"], g["queue_type"]): g for g in admin_session.get("/api/mod-tools/no-contests").get_json()["games"]}
    assert games[(7, "ranked")]["replay_url"] == "https://play.example/replay/7"
    assert games[(8, "ranked")]["replay_url"] is None
    assert games[(9, "ranked")]["replay_url"] is None
    assert games[(7, "limited")]["replay_url"] is None


def test_summary_shows_reasons_and_counts(admin_session, db):
    now = datetime.now()
    pairing = _pairing(1, 10, 20, now - timedelta(minutes=2))
    bot_no_contest.record_no_contest(pairing, "ranked", reporter_id=10, reported_at=now,
                                     reason="other", reason_note="power cut")
    bot_no_contest.record_no_contest(_pairing(2, 10, 30, now), "ranked", reporter_id=10,
                                     reported_at=now, reason="opponent_no_show")
    _no_contest(3, 20, 30, now)  # no reason sent
    data = admin_session.get("/api/mod-tools/no-contests").get_json()
    by_pairing = {g["pairing_id"]: g for g in data["games"]}
    assert by_pairing[1]["reason_label"] == "Other" and by_pairing[1]["reason_note"] == "power cut"
    assert by_pairing[2]["reason_label"] == "Opponent didn't show up"
    assert by_pairing[3]["reason"] is None and by_pairing[3]["reason_label"] == "No reason given"
    assert {r["label"]: r["count"] for r in data["reasons"]} == {
        "Other": 1, "Opponent didn't show up": 1, "No reason given": 1,
    }


def test_summary_works_on_a_table_without_reason_columns(admin_session, db):
    conn = sqlite3.connect(str(db))
    conn.execute("""CREATE TABLE no_contest_games (
        id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, pairing_id INTEGER NOT NULL,
        queue_type TEXT NOT NULL, player1_id TEXT NOT NULL, player2_id TEXT NOT NULL,
        player1_avatar TEXT, player2_avatar TEXT, reporter_id TEXT, paired_at TEXT,
        reported_at TEXT NOT NULL, source TEXT NOT NULL DEFAULT 'pso', UNIQUE (queue_type, pairing_id))""")
    conn.execute("INSERT INTO no_contest_games (pairing_id, queue_type, player1_id, player2_id, reported_at)"
                 " VALUES (1, 'ranked', '10', '20', ?)", (datetime.now().isoformat(),))
    conn.commit()
    conn.close()
    data = admin_session.get("/api/mod-tools/no-contests").get_json()
    assert data["total"] == 1 and data["games"][0]["reason_label"] == "No reason given"
