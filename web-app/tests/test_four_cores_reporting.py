"""Four Cores reports games with its own API key, the same way PSO does.

Its key only opens POST /api/report-external-match. "Four Cores Ranked"
games are held 24 hours like standalone PSO Ranked games, then the bot puts
them on the ranked ladder. It never completes Summit queue tables (opened
on PSO), can't send corrections, and can't file games as "PSO Ranked".
"""

import sqlite3
import time
from unittest.mock import Mock, patch

import pytest
import webapp_config

PSO_HEADERS = {"X-API-Key": "test-api-key-123"}
FOUR_CORES_KEY = "four-cores-test-key"
FC_HEADERS = {"X-API-Key": FOUR_CORES_KEY}
WINNER = "111111111111111111"
LOSER = "222222222222222222"


@pytest.fixture(autouse=True)
def four_cores_key(monkeypatch):
    monkeypatch.setattr(webapp_config, "FOUR_CORES_API_KEY", FOUR_CORES_KEY)


def _sign_in(match_db, user_id, name="Player"):
    """A Summit website login (Four Cores reports only accept known Discord ids)."""
    conn = sqlite3.connect(str(match_db))
    conn.execute(
        """INSERT OR IGNORE INTO user_profiles (user_id, provider, display_name, first_login_at, last_login_at)
           VALUES (?, 'discord', ?, '2026-12-01T00:00:00', '2026-12-01T00:00:00')""",
        (str(user_id), name),
    )
    conn.commit()
    conn.close()


@pytest.fixture(autouse=True)
def known_players(match_db, monkeypatch):
    import repositories.four_cores_links as links_mod
    monkeypatch.setattr(links_mod, "MATCH_RECORDS_DB_PATH", match_db)
    _sign_in(match_db, WINNER, "Alice")
    _sign_in(match_db, LOSER, "Bob")


def _confirmations(match_db):
    conn = sqlite3.connect(str(match_db))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM match_confirmations ORDER BY id")]
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()


def _body(**overrides):
    body = {
        "winner_id": WINNER,
        "loser_id": LOSER,
        "winner_deck_url": "https://curiosa.io/decks/a",
        "loser_deck_url": "https://curiosa.io/decks/b",
        "source": "Four Cores Ranked",
        "winner_went_first": True,
    }
    body.update(overrides)
    return body


def _report(client, headers=FC_HEADERS, **overrides):
    with patch("routes.api.external_matches.relay_to_bot", return_value=({"sent": True}, 200)) as relay:
        resp = client.post("/api/report-external-match", json=_body(**overrides), headers=headers)
    return resp, relay


def _seed_pairing(match_db, p1=WINNER, p2=LOSER):
    conn = sqlite3.connect(str(match_db))
    conn.execute(
        """CREATE TABLE IF NOT EXISTS active_pairings (
            pairing_id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL, player1_id INTEGER NOT NULL,
            player2_id INTEGER NOT NULL, player1_deck_url TEXT, player2_deck_url TEXT,
            created_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
            match_type TEXT DEFAULT 'ranked')"""
    )
    conn.execute(
        """INSERT INTO active_pairings (guild_id, player1_id, player2_id, created_at, status, match_type)
           VALUES (1, ?, ?, '2026-12-04T10:00:00', 'active', 'ranked')""",
        (int(p1), int(p2)),
    )
    conn.commit()
    conn.close()


# ── the key ──────────────────────────────────────────────────────────────


def test_four_cores_ranked_report_is_held_for_24_hours(client, match_db):
    resp, relay = _report(client)
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["pipeline"] == "four_cores_ranked"
    [held] = _confirmations(match_db)
    assert held["source"] == "Four Cores Ranked"
    assert held["status"] == "pending"
    assert held["match_type"] == "ranked"
    # The loser's Discord DM names Four Cores
    sent = relay.call_args.args[2]
    assert sent["source"] == "Four Cores Ranked"
    assert sent["platform"] == "Four Cores"


def test_wrong_key_is_refused(client, match_db):
    resp, _ = _report(client, headers={"X-API-Key": "not-a-key"})
    assert resp.status_code == 401
    assert _confirmations(match_db) == []


def test_no_four_cores_key_set_means_nothing_gets_in(client, match_db, monkeypatch):
    monkeypatch.setattr(webapp_config, "FOUR_CORES_API_KEY", "")
    resp, _ = _report(client, headers={"X-API-Key": ""})
    assert resp.status_code == 401
    assert _confirmations(match_db) == []


def test_four_cores_key_does_not_open_other_partner_endpoints(client):
    resp = client.post(
        "/api/partner/correct-match",
        json={"winner_id": WINNER, "match_id": 1},
        headers=FC_HEADERS,
    )
    assert resp.status_code == 401
    resp = client.post(
        "/api/blocks",
        json={"user_id": WINNER, "blocked_user_id": LOSER, "reason": "x"},
        headers=FC_HEADERS,
    )
    assert resp.status_code == 401


def test_site_gate_lets_four_cores_key_reach_only_the_report_endpoint(app, match_db):
    app.config["SITE_GATE_ENABLED"] = True
    try:
        client = app.test_client()
        with patch("routes.api.external_matches.relay_to_bot", return_value=({"sent": True}, 200)):
            resp = client.post("/api/report-external-match", json=_body(), headers=FC_HEADERS)
        assert resp.status_code == 200, resp.get_json()
        assert client.get("/api/status", headers=FC_HEADERS).status_code == 401
    finally:
        app.config["SITE_GATE_ENABLED"] = False


# ── kept apart from PSO ──────────────────────────────────────────────────


def test_four_cores_cannot_file_pso_ranked_games(client, match_db):
    resp, _ = _report(client, source="PSO Ranked")
    assert resp.status_code == 403
    assert _confirmations(match_db) == []


def test_four_cores_cannot_send_corrections(client, match_db):
    resp, _ = _report(client, correction=True, match_id=5)
    assert resp.status_code == 403


def test_four_cores_report_never_completes_a_summit_queue_table(client, match_db):
    _seed_pairing(match_db)
    with patch("routes.api.external_matches._record_via_bot") as via_bot:
        resp, _ = _report(client)
    via_bot.assert_not_called()
    # Refused, so the queued game isn't counted twice or left open
    assert resp.status_code == 409, resp.get_json()
    assert _confirmations(match_db) == []


def test_four_cores_report_between_open_bracket_players_is_refused(client, match_db):
    table = {"bracket_id": 5, "match_no": 3, "p1_user_id": WINNER, "p2_user_id": LOSER, "state": "pending"}
    with patch("repositories.brackets.BracketRepository.find_table_match", return_value=table), \
         patch("services.brackets.BracketService.record_table_result") as record:
        resp, _ = _report(client)
    assert resp.status_code == 409, resp.get_json()
    record.assert_not_called()
    assert _confirmations(match_db) == []


@pytest.mark.parametrize("key", ["match_id", "matchId", "table_id", "pairing_id"])
def test_four_cores_report_naming_a_summit_table_is_refused(client, match_db, key):
    resp, _ = _report(client, **{key: "bracket-5-m3"})
    assert resp.status_code == 400, resp.get_json()
    assert _confirmations(match_db) == []


def test_four_cores_dm_has_no_deck_links(client, match_db):
    _, relay = _report(client)
    sent = relay.call_args.args[2]
    assert sent["winner_deck_url"] == "" and sent["loser_deck_url"] == ""


def test_pso_key_wins_if_four_cores_key_is_set_to_the_same_value(client, match_db, monkeypatch):
    monkeypatch.setattr(webapp_config, "FOUR_CORES_API_KEY", "test-api-key-123")
    resp, _ = _report(client, headers=PSO_HEADERS, source="PSO Ranked")
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["pipeline"] == "pso_ranked"


def test_other_four_cores_sources_stay_stats_only(client, match_db):
    with patch("routes.api.external_matches.ExternalMatchService") as service:
        service.return_value.report_match.return_value = {"match_id": 3}
        resp, _ = _report(client, source="Four Cores Casual")
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["pipeline"] == "external"
    assert _confirmations(match_db) == []
    assert service.return_value.report_match.call_args.kwargs["source"] == "Four Cores Casual"


def test_pso_ranked_unchanged(client, match_db):
    resp, relay = _report(client, headers=PSO_HEADERS, source="PSO Ranked")
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["pipeline"] == "pso_ranked"
    [held] = _confirmations(match_db)
    assert held["source"] == "PSO Ranked"
    sent = relay.call_args.args[2]
    assert sent["platform"] == "Play Sorcery Online"
    assert sent["winner_deck_url"] == "https://curiosa.io/decks/a"  # PSO DM unchanged


# ── onto the ranked ladder ───────────────────────────────────────────────


def test_after_24_hours_the_bot_records_it_as_a_four_cores_game(client, match_db):
    _report(client)
    [held] = _confirmations(match_db)
    conn = sqlite3.connect(str(match_db))
    conn.execute("UPDATE match_confirmations SET expires_at = ?", (int(time.time()) - 60,))
    conn.commit()
    conn.close()

    upstream = Mock(status_code=200)
    upstream.json.return_value = {"recorded": True, "duplicate": False, "match_id": 901}
    with patch("routes.api.matchmaking.requests.request", return_value=upstream) as req:
        resp = client.post(f"/api/match-report/auto-confirm/{held['id']}", headers=PSO_HEADERS)

    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["match_id"] == 901
    method, url = req.call_args.args[:2]
    assert url.endswith("/standalone-results")
    sent = req.call_args.kwargs["json"]
    assert sent["played_on"] == "Four Cores"
    assert sent["match_comment"] == "Reported by Four Cores"
    assert sent["winner_id"] == WINNER
    assert sent["winner_went_first"] is True


# ── account lookup by email ──────────────────────────────────────────────


def test_four_cores_can_look_up_a_player_by_email(client, match_db):
    conn = sqlite3.connect(str(match_db))
    conn.execute(
        """INSERT OR REPLACE INTO user_profiles (user_id, provider, display_name, email, email_verified,
                                      first_login_at, last_login_at)
           VALUES (?, 'discord', 'Alice', 'alice@example.com', 1, '2026-11-01', '2026-11-01')""",
        (WINNER,),
    )
    conn.commit()
    conn.close()
    resp = client.post("/api/partner/summit-account", json={"email": "alice@example.com"}, headers=FC_HEADERS)
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["found"] is True and body["summit_user_id"] == WINNER
    missing = client.post("/api/partner/summit-account", json={"email": "nobody@example.com"}, headers=FC_HEADERS)
    assert missing.get_json() == {"success": True, "found": False}


def test_account_lookup_wrong_key_is_refused(client):
    resp = client.post("/api/partner/summit-account", json={"email": "a@b.co"}, headers={"X-API-Key": "nope"})
    assert resp.status_code == 401


def test_site_gate_lets_four_cores_key_reach_account_lookup(app, match_db):
    app.config["SITE_GATE_ENABLED"] = True
    try:
        client = app.test_client()
        resp = client.post("/api/partner/summit-account", json={"email": "x@example.com"}, headers=FC_HEADERS)
        assert resp.status_code == 200, resp.get_json()
    finally:
        app.config["SITE_GATE_ENABLED"] = False


# ── player badges (what PSO shows on its profiles) ───────────────────────


def test_four_cores_can_read_season_badges(app, match_db):
    app.config["SITE_GATE_ENABLED"] = True
    try:
        client = app.test_client()
        resp = client.get(f"/api/partner/season-badges?user_id={WINNER}", headers=FC_HEADERS)
        assert resp.status_code == 200, resp.get_json()
        pso = client.get(f"/api/partner/season-badges?user_id={WINNER}", headers=PSO_HEADERS)
        assert pso.get_json() == resp.get_json()
        # Still nothing else
        assert client.get("/api/partner/season-top-avatars", headers=FC_HEADERS).status_code == 401
    finally:
        app.config["SITE_GATE_ENABLED"] = False


def test_season_badges_wrong_key_is_refused(client):
    assert client.get("/api/partner/season-badges", headers={"X-API-Key": "nope"}).status_code == 401


# ── one player's rating (PSO and Four Cores) ─────────────────────────────

SEASON = {
    "event": {"event_id": 9, "event_name": "Gothic Season 9", "elo_mode": "avatar"},
    "leaderboard": [
        {"id": WINNER, "name": "Alice", "avatar": "Imposter", "event_elo": 1712, "rank": 1,
         "provisional": False, "provisional_games": 31, "wins": 20, "losses": 11},
        {"id": LOSER, "name": "Bob", "avatar": "Sparkmage", "event_elo": 1650, "rank": 2,
         "provisional": False, "provisional_games": 12, "wins": 8, "losses": 4},
        {"id": WINNER, "name": "Alice", "avatar": "Pathfinder", "event_elo": None, "rank": None,
         "provisional": True, "provisional_games": 3, "wins": 2, "losses": 1},
    ],
}
LIFETIME = [
    {"id": WINNER, "name": "Alice", "elo": 1690, "rank": 1, "provisional": False,
     "provisional_games": 80, "wins": 50, "losses": 30},
]


@pytest.fixture()
def ladders():
    from services import partner_ratings
    partner_ratings.clear_cache()
    with patch("services.partner_ratings.LeaderboardService") as service:
        service.return_value.get_event_leaderboard.return_value = SEASON
        service.return_value.get_leaderboard.return_value = LIFETIME
        yield service
    partner_ratings.clear_cache()


@pytest.mark.parametrize("headers", [FC_HEADERS, PSO_HEADERS], ids=["four_cores", "pso"])
def test_player_rating_returns_season_and_lifetime(client, ladders, headers):
    resp = client.get(f"/api/partner/player-rating?user_id={WINNER},{LOSER},999999999999999999",
                      headers=headers)
    assert resp.status_code == 200, resp.get_json()
    alice, bob, nobody = resp.get_json()["players"]
    assert alice["found"] and alice["display_name"] == "Alice"
    assert alice["season"]["name"] == "Gothic Season 9"
    assert alice["season"]["rating"] == 1712 and alice["season"]["rank"] == 1
    assert alice["season"]["avatar"] == "Imposter"
    assert [a["avatar"] for a in alice["season"]["avatars"]] == ["Imposter", "Pathfinder"]
    assert alice["season"]["avatars"][1]["rating"] is None
    assert alice["season"]["avatars"][1]["provisional"] is True
    assert alice["lifetime"]["rating"] == 1690
    assert bob["season"]["rating"] == 1650 and bob["lifetime"] is None
    assert nobody["found"] is False and nobody["season"]["rating"] is None
    assert "deck" not in str(resp.get_json()).lower()


def test_player_rating_needs_ids_and_a_key(client, ladders):
    assert client.get("/api/partner/player-rating", headers=FC_HEADERS).status_code == 400
    assert client.get(f"/api/partner/player-rating?user_id={WINNER}",
                      headers={"X-API-Key": "nope"}).status_code == 401


def test_player_rating_through_site_gate_on_real_tables(app, match_db):
    from services import partner_ratings
    partner_ratings.clear_cache()
    app.config["SITE_GATE_ENABLED"] = True
    try:
        client = app.test_client()
        resp = client.get(f"/api/partner/player-rating?user_id={WINNER}", headers=FC_HEADERS)
        assert resp.status_code == 200, resp.get_json()
        assert resp.get_json()["players"][0]["user_id"] == WINNER
        # The leaderboards themselves stay closed to Four Cores
        assert client.get("/api/leaderboard/ticket-holders", headers=FC_HEADERS).status_code == 401
        assert client.get("/api/leaderboard/event", headers=FC_HEADERS).status_code == 401
    finally:
        app.config["SITE_GATE_ENABLED"] = False
        partner_ratings.clear_cache()
# ── avatars ──────────────────────────────────────────────────────────────


def test_reported_avatars_are_kept_in_official_spelling(client, match_db):
    resp, relay = _report(client, winner_avatar="imposter", loser_avatar="realm eater")
    assert resp.status_code == 200, resp.get_json()
    [held] = _confirmations(match_db)
    assert (held["winner_avatar"], held["loser_avatar"]) == ("Imposter", "Realm-Eater")
    # The loser sees them in the DM and can dispute a wrong one
    sent = relay.call_args.args[2]
    assert (sent["winner_avatar"], sent["loser_avatar"]) == ("Imposter", "Realm-Eater")


def test_unknown_avatar_is_refused(client, match_db):
    resp, _ = _report(client, winner_avatar="Impostor King")
    assert resp.status_code == 400
    assert resp.get_json()["code"] == "UNKNOWN_AVATAR"
    assert _confirmations(match_db) == []


def test_avatars_go_to_the_bot_with_the_game(client, match_db):
    _report(client, winner_avatar="Imposter", loser_avatar="Pathfinder")
    [held] = _confirmations(match_db)
    conn = sqlite3.connect(str(match_db))
    conn.execute("UPDATE match_confirmations SET expires_at = ?", (int(time.time()) - 60,))
    conn.commit()
    conn.close()
    upstream = Mock(status_code=200)
    upstream.json.return_value = {"recorded": True, "duplicate": False, "match_id": 902}
    with patch("routes.api.matchmaking.requests.request", return_value=upstream) as req:
        resp = client.post(f"/api/match-report/auto-confirm/{held['id']}", headers=PSO_HEADERS)
    assert resp.status_code == 200, resp.get_json()
    sent = req.call_args.kwargs["json"]
    assert (sent["winner_avatar"], sent["loser_avatar"]) == ("Imposter", "Pathfinder")
    [held] = _confirmations(match_db)
    assert held["match_id"] == "902"


# ── game ids: safe retries, several games per pair ─────────────────────────


def test_two_games_between_the_same_players_with_game_ids_are_both_held(client, match_db):
    first, _ = _report(client, game_id="fc-1")
    second, _ = _report(client, game_id="fc-2", winner_id=LOSER, loser_id=WINNER)
    assert first.status_code == 200 and second.status_code == 200, second.get_json()
    assert [c["external_game_id"] for c in _confirmations(match_db)] == ["fc-1", "fc-2"]


def test_without_a_game_id_the_one_hour_pair_block_stays(client, match_db):
    _report(client)
    resp, _ = _report(client)
    assert resp.status_code == 409
    assert len(_confirmations(match_db)) == 1


def test_resending_a_game_is_a_duplicate_and_messages_nobody(client, match_db):
    first, _ = _report(client, game_id="fc-9")
    again, relay = _report(client, game_id="fc-9")
    assert again.status_code == 200
    body = again.get_json()
    assert body["duplicate"] is True
    assert body["confirmation_id"] == first.get_json()["confirmation_id"]
    assert body["status"] == "pending"
    relay.assert_not_called()
    assert len(_confirmations(match_db)) == 1


def test_resending_a_game_with_the_other_winner_is_refused(client, match_db):
    _report(client, game_id="fc-10")
    resp, _ = _report(client, game_id="fc-10", winner_id=LOSER, loser_id=WINNER)
    assert resp.status_code == 409
    assert len(_confirmations(match_db)) == 1


def test_replay_link_stands_in_for_a_game_id(client, match_db):
    _report(client, replay_url="https://fourcores.gg/replay/77")
    again, _ = _report(client, replay_url="https://fourcores.gg/replay/77")
    assert again.get_json()["duplicate"] is True
    [held] = _confirmations(match_db)
    assert held["external_game_id"] == "https://fourcores.gg/replay/77"


def test_bad_game_id_is_refused(client, match_db):
    resp, _ = _report(client, game_id={"id": 1})
    assert resp.status_code == 400
    resp, _ = _report(client, game_id="x" * 201)
    assert resp.status_code == 400


# ── report status ────────────────────────────────────────────────────────


def test_status_of_a_pending_report(client, match_db):
    resp, _ = _report(client, game_id="fc-20", winner_avatar="Seer")
    cid = resp.get_json()["confirmation_id"]
    status = client.get(f"/api/partner/match-report/{cid}", headers=FC_HEADERS)
    assert status.status_code == 200
    body = status.get_json()
    assert body["status"] == "pending"
    assert body["recorded"] is False and body["match_id"] is None
    assert body["game_id"] == "fc-20"
    assert body["winner_avatar"] == "Seer"
    by_game = client.get("/api/partner/match-report?game_id=fc-20", headers=FC_HEADERS)
    assert by_game.get_json()["confirmation_id"] == cid


def test_status_after_confirmed_and_disputed(client, match_db):
    a, _ = _report(client, game_id="fc-21")
    b, _ = _report(client, game_id="fc-22")
    conn = sqlite3.connect(str(match_db))
    conn.execute("UPDATE match_confirmations SET status='confirmed', match_id='905' WHERE id=?",
                 (a.get_json()["confirmation_id"],))
    conn.execute("UPDATE match_confirmations SET status='disputed' WHERE id=?",
                 (b.get_json()["confirmation_id"],))
    conn.commit()
    conn.close()
    done = client.get(f"/api/partner/match-report/{a.get_json()['confirmation_id']}", headers=FC_HEADERS).get_json()
    assert (done["status"], done["recorded"], done["match_id"]) == ("confirmed", True, 905)
    disputed = client.get("/api/partner/match-report?game_id=fc-22", headers=FC_HEADERS).get_json()
    assert (disputed["status"], disputed["recorded"]) == ("disputed", False)


def test_partners_only_see_their_own_reports(client, match_db):
    with patch("routes.api.external_matches.relay_to_bot", return_value=({"sent": True}, 200)):
        pso = client.post(
            "/api/report-external-match", json=_body(source="PSO Ranked"), headers=PSO_HEADERS
        ).get_json()
    resp = client.get(f"/api/partner/match-report/{pso['confirmation_id']}", headers=FC_HEADERS)
    assert resp.status_code == 404
    assert client.get("/api/partner/match-report/999", headers=FC_HEADERS).status_code == 404
    assert client.get("/api/partner/match-report", headers=FC_HEADERS).status_code == 400
    assert client.get("/api/partner/match-report/1", headers={"X-API-Key": "nope"}).status_code == 401


def test_site_gate_lets_four_cores_key_reach_the_status_lookup(app, match_db):
    app.config["SITE_GATE_ENABLED"] = True
    try:
        client = app.test_client()
        assert client.get("/api/partner/match-report?game_id=none", headers=FC_HEADERS).status_code == 404
    finally:
        app.config["SITE_GATE_ENABLED"] = False


# ── test mode ────────────────────────────────────────────────────────────


def test_test_report_saves_nothing_and_messages_nobody(client, match_db):
    resp, relay = _report(client, test=True, game_id="fc-30", winner_avatar="Witch")
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["test"] is True and body["saved"] is False
    assert body["pipeline"] == "four_cores_ranked"
    assert body["winner"]["avatar"] == "Witch"
    relay.assert_not_called()
    assert _confirmations(match_db) == []


def test_test_report_still_checks_everything(client, match_db):
    resp, _ = _report(client, test=True, winner_avatar="Nobody")
    assert resp.status_code == 400
    resp, _ = _report(client, test=True, loser_id=WINNER)
    assert resp.status_code == 400
    resp, _ = _report(client, test="yes")
    assert resp.status_code == 400
    _report(client, game_id="fc-31")
    resp, _ = _report(client, test=True, game_id="fc-31")
    assert resp.get_json()["duplicate"] is True and resp.get_json()["test"] is True
    assert len(_confirmations(match_db)) == 1


def test_test_report_of_an_unrated_game_saves_nothing(client, match_db):
    with patch("routes.api.external_matches.ExternalMatchService") as service:
        resp, _ = _report(client, test=True, source="Four Cores Casual")
    assert resp.get_json()["pipeline"] == "external"
    service.assert_not_called()


def test_test_flag_is_four_cores_only(client, match_db):
    resp, _ = _report(client, headers=PSO_HEADERS, test=True, source="PSO Ranked")
    assert resp.status_code == 400
    assert _confirmations(match_db) == []


# ── players named by their linked Four Cores account ─────────────────────

GOOGLE_PLAYER = "google_998877665544332211"


def _link(match_db, user_id, fc_user_id):
    from repositories.four_cores_links import FourCoresLinkRepository
    FourCoresLinkRepository(db_path=match_db).save_link(user_id, "fcp_tok", fc_user_id, "someone")


def test_report_names_players_by_four_cores_account(client, match_db):
    _link(match_db, WINNER, "fc-alice")
    _link(match_db, LOSER, "fc-bob")
    resp, _ = _report(
        client, winner_id="fourcores:fc-alice", loser_id="fourcores:fc-bob",
        players=[{"player_id": "fourcores:fc-alice", "played_cards": ["Spire"]}],
    )
    assert resp.status_code == 200, resp.get_json()
    [held] = _confirmations(match_db)
    assert (held["winner_discord_id"], held["loser_discord_id"]) == (WINNER, LOSER)
    assert WINNER in held["played_cards"]


def test_google_login_linked_to_four_cores_is_reported_by_player_number(client, match_db):
    _sign_in(match_db, GOOGLE_PLAYER, "Gee")
    _link(match_db, GOOGLE_PLAYER, "fc-gee")
    resp, _ = _report(client, winner_id="fourcores:fc-gee")
    assert resp.status_code == 200, resp.get_json()
    [held] = _confirmations(match_db)
    from services.summit_player_numbers import is_summit_player_number
    assert is_summit_player_number(held["winner_discord_id"])


def test_unlinked_four_cores_account_is_refused(client, match_db):
    resp, _ = _report(client, winner_id="fourcores:nobody")
    assert resp.status_code == 404
    assert resp.get_json()["code"] == "UNKNOWN_PLAYER"
    assert _confirmations(match_db) == []


def test_discord_id_summit_has_never_seen_is_refused(client, match_db):
    resp, _ = _report(client, loser_id="333333333333333333")
    assert resp.status_code == 404
    assert resp.get_json()["code"] == "UNKNOWN_PLAYER"
    assert _confirmations(match_db) == []


def test_discord_id_on_the_ladder_is_known_without_a_website_login(client, match_db, elo_db):
    conn = sqlite3.connect(str(elo_db))
    conn.execute("INSERT OR REPLACE INTO overall_standings (user_id) VALUES (?)", ("444444444444444444",))
    conn.commit()
    conn.close()
    resp, _ = _report(client, loser_id="444444444444444444")
    assert resp.status_code == 200, resp.get_json()


def test_pso_reports_keep_accepting_any_discord_id(client, match_db):
    with patch("routes.api.external_matches.relay_to_bot", return_value=({"sent": True}, 200)):
        resp = client.post(
            "/api/report-external-match",
            json=_body(source="PSO Ranked", loser_id="333333333333333333"),
            headers=PSO_HEADERS,
        )
    assert resp.status_code == 200, resp.get_json()


def test_player_rating_says_whether_summit_knows_the_player(client, match_db):
    _link(match_db, WINNER, "fc-alice")
    resp = client.get(
        "/api/partner/player-rating?user_id=fourcores:fc-alice,333333333333333333,fourcores:nobody",
        headers=FC_HEADERS,
    )
    assert resp.status_code == 200, resp.get_json()
    alice, stranger, unlinked = resp.get_json()["players"]
    assert alice["user_id"] == "fourcores:fc-alice"
    assert alice["summit_user_id"] == WINNER and alice["summit_account"] is True
    assert stranger["summit_account"] is False and stranger["found"] is False
    assert unlinked["summit_account"] is False and unlinked["summit_user_id"] is None


def test_season_badges_accept_four_cores_accounts(client, match_db):
    _link(match_db, WINNER, "fc-alice")
    resp = client.get("/api/partner/season-badges?user_id=fourcores:fc-alice", headers=FC_HEADERS)
    assert resp.status_code == 200, resp.get_json()
    [player] = resp.get_json()["players"]
    assert player["user_id"] == "fourcores:fc-alice"
    assert player["summit_user_id"] == WINNER
