"""Tests for linking a Four Cores account to a Summit profile and loading its decks."""

from urllib.parse import parse_qs, urlparse

import pytest


class _Resp:
    def __init__(self, status, body=None, headers=None):
        self.status_code = status
        self._body = body
        self.headers = headers or {}
        self.content = b"x" if body is not None else b""

    def json(self):
        return self._body


DECK = {
    "id": "d1", "name": "Wolves", "isPrivate": False, "format": "constructed",
    "lastModified": "2026-12-05T12:00:00.000Z", "url": "https://fourcores.gg/deck/d1",
    "avatar": {"name": "Sorcerer", "zone": "avatar"},
    "cards": [
        {"slug": "sorcerer", "name": "Sorcerer", "count": 1, "zone": "avatar"},
        {"slug": "death_dealer", "name": "Death Dealer", "count": 2, "zone": "spellbook"},
        {"slug": "spire", "name": "Spire", "count": 3, "zone": "atlas"},
        {"slug": "vile_imp", "name": "Vile Imp", "count": 1, "zone": "collection"},
        {"slug": "blink", "name": "Blink", "count": 4, "zone": "maybeboard"},
    ],
}


@pytest.fixture()
def fc(client, match_db, monkeypatch):
    import repositories.four_cores_links as repo_mod
    import webapp_config
    from services import four_cores

    monkeypatch.setattr(repo_mod, "MATCH_RECORDS_DB_PATH", match_db)
    monkeypatch.setattr(webapp_config, "FOUR_CORES_CLIENT_SECRET", "sec")
    monkeypatch.setattr(webapp_config, "FOUR_CORES_PARTNER_KEY", "key")
    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(("POST", url, headers, json))
        if json.get("code") == "good":
            return _Resp(200, {"access_token": "fcp_tok", "user": {"id": "u9", "username": "michael"}})
        return _Resp(400, {"code": "invalid_grant"})

    state = {"decks": _Resp(200, [DECK], {"ETag": '"e1"'})}

    def fake_get(url, params=None, headers=None, timeout=None):
        calls.append(("GET", url, headers, params))
        return state["decks"]

    def fake_delete(url, headers=None, timeout=None):
        calls.append(("DELETE", url, headers, None))
        return _Resp(204)

    monkeypatch.setattr(four_cores.requests, "post", fake_post)
    monkeypatch.setattr(four_cores.requests, "get", fake_get)
    monkeypatch.setattr(four_cores.requests, "delete", fake_delete)
    return {"calls": calls, "state": state, "service": four_cores}


def _login(client, user_id="123"):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["username"] = "Bruce"


def _link(client):
    _login(client)
    start = client.get("/auth/fourcores/start?next=/player/123")
    assert start.status_code == 302
    target = urlparse(start.headers["Location"])
    assert target.netloc == "fourcores.gg" and target.path == "/link/summit"
    q = parse_qs(target.query)
    assert q["redirect_uri"] == ["https://sorcererssummit.com/auth/fourcores/callback"]
    back = client.get(f"/auth/fourcores/callback?code=good&state={q['state'][0]}")
    return back


def test_link_flow_saves_token_and_returns_to_profile(client, fc):
    back = _link(client)
    assert back.status_code == 302
    assert back.headers["Location"] == "/player/123?fourcores=linked"
    post = next(c for c in fc["calls"] if c[0] == "POST")
    assert post[2]["X-API-Key"] == "key"
    assert post[3]["client_id"] == "summit" and post[3]["client_secret"] == "sec"
    acct = client.get("/api/four-cores/account").get_json()
    assert acct["linked"] is True and acct["username"] == "michael"
    assert "token" not in acct


def test_link_tells_four_cores_the_summit_id(client, fc):
    _link(client)
    post = next(c for c in fc["calls"] if c[0] == "POST")
    assert post[3]["summit_user_id"] == "123"


def test_google_login_link_sends_its_player_number(client, fc):
    from services.summit_player_numbers import is_summit_player_number
    _login(client, "google_998877665544332211")
    start = client.get("/auth/fourcores/start?next=/")
    q = parse_qs(urlparse(start.headers["Location"]).query)
    client.get(f"/auth/fourcores/callback?code=good&state={q['state'][0]}")
    post = next(c for c in fc["calls"] if c[0] == "POST")
    assert is_summit_player_number(post[3]["summit_user_id"])


def test_callback_rejects_bad_state(client, fc):
    _login(client)
    client.get("/auth/fourcores/start?next=/player/123")
    back = client.get("/auth/fourcores/callback?code=good&state=forged")
    assert back.headers["Location"].endswith("fourcores=error")
    assert client.get("/api/four-cores/account").get_json()["linked"] is False


def test_deny_links_nothing(client, fc):
    _login(client)
    start = client.get("/auth/fourcores/start?next=/player/123")
    state = parse_qs(urlparse(start.headers["Location"]).query)["state"][0]
    back = client.get(f"/auth/fourcores/callback?error=access_denied&state={state}")
    assert back.headers["Location"] == "/player/123?fourcores=denied"
    assert client.get("/api/four-cores/account").get_json()["linked"] is False


def test_start_never_redirects_off_site(client, fc):
    _login(client)
    start = client.get("/auth/fourcores/start?next=//evil.example")
    state = parse_qs(urlparse(start.headers["Location"]).query)["state"][0]
    back = client.get(f"/auth/fourcores/callback?error=access_denied&state={state}")
    assert back.headers["Location"] == "/?fourcores=denied"
    assert client.get("/auth/fourcores/start?next=/%5Cevil.example").status_code == 302


def test_off_until_keys_set(client, match_db, monkeypatch):
    import repositories.four_cores_links as repo_mod
    import webapp_config
    monkeypatch.setattr(repo_mod, "MATCH_RECORDS_DB_PATH", match_db)
    monkeypatch.setattr(webapp_config, "FOUR_CORES_CLIENT_SECRET", "")
    monkeypatch.setattr(webapp_config, "FOUR_CORES_PARTNER_KEY", "")
    _login(client)
    start = client.get("/auth/fourcores/start?next=/player/123")
    assert start.headers["Location"] == "/player/123?fourcores=off"
    assert client.get("/api/four-cores/account").get_json()["enabled"] is False


def test_needs_signed_in_player(client, fc):
    assert client.get("/api/four-cores/account").status_code == 401
    assert client.get("/api/four-cores/decks").status_code == 401


def test_decks_list_and_load_in_visualizer_shape(client, fc):
    _link(client)
    decks = client.get("/api/four-cores/decks").get_json()["decks"]
    assert decks == [{"id": "d1", "name": "Wolves", "avatar": "Sorcerer", "format": "constructed",
                      "is_private": False, "last_modified": "2026-12-05T12:00:00.000Z",
                      "url": "https://fourcores.gg/deck/d1"}]
    get = next(c for c in fc["calls"] if c[0] == "GET")
    assert get[2]["Authorization"] == "Bearer fcp_tok" and get[3] == {"include": "cards"}

    deck = client.get("/api/four-cores/decks/d1").get_json()
    assert [c["name"] for c in deck["avatar"]] == ["Sorcerer"]
    assert [(c["name"], c["quantity"]) for c in deck["spellbook"]] == [("Death Dealer", 2)]
    assert [(c["name"], c["quantity"]) for c in deck["atlas"]] == [("Spire", 3)]
    assert [(c["name"], c["quantity"]) for c in deck["sideboard"]] == [("Vile Imp", 1)]
    assert deck["source_url"] == "https://fourcores.gg/deck/d1"
    assert client.get("/api/four-cores/decks/nope").status_code == 404


def test_saved_copy_used_within_a_minute_and_when_four_cores_is_down(client, fc):
    _link(client)
    client.get("/api/four-cores/decks")
    client.get("/api/four-cores/decks")
    assert sum(1 for c in fc["calls"] if c[0] == "GET") == 1  # second read came from our copy

    from repositories.four_cores_links import FourCoresLinkRepository
    repo = FourCoresLinkRepository()
    conn = repo._get_connection()
    conn.execute("UPDATE four_cores_links SET decks_fetched_at = '2000-01-01T00:00:00+00:00'")
    conn.commit()
    conn.close()
    fc["state"]["decks"] = _Resp(503, {})
    assert client.get("/api/four-cores/decks").get_json()["decks"][0]["name"] == "Wolves"


def test_401_from_four_cores_drops_the_link(client, fc):
    _link(client)
    fc["state"]["decks"] = _Resp(401, {})
    r = client.get("/api/four-cores/decks")
    assert r.status_code == 404 and r.get_json()["code"] == "not_linked"
    assert client.get("/api/four-cores/account").get_json()["linked"] is False


def test_unlink_revokes_and_deletes(client, fc):
    _link(client)
    assert client.delete("/api/four-cores/account").status_code == 200
    delete = next(c for c in fc["calls"] if c[0] == "DELETE")
    assert delete[2]["Authorization"] == "Bearer fcp_tok"
    assert client.get("/api/four-cores/account").get_json()["linked"] is False
    assert client.delete("/api/four-cores/account").status_code == 404


def test_one_player_cannot_see_another_players_decks(client, fc):
    _link(client)
    _login(client, "456")
    assert client.get("/api/four-cores/decks").status_code == 404
    assert client.get("/api/four-cores/account").get_json()["linked"] is False


def test_odd_answers_from_four_cores_do_not_break_pages(client, fc):
    _link(client)
    from repositories.four_cores_links import FourCoresLinkRepository
    conn = FourCoresLinkRepository()._get_connection()
    conn.execute("UPDATE four_cores_links SET decks_fetched_at = NULL")
    conn.commit()
    conn.close()
    bad = dict(DECK, url="javascript:alert(1)", cards=[{"name": "Spire", "count": "lots", "zone": "atlas"}])
    fc["state"]["decks"] = _Resp(200, {"decks": [bad]}, {"ETag": '"e2"'})
    decks = client.get("/api/four-cores/decks").get_json()["decks"]
    assert decks[0]["url"] is None
    deck = client.get("/api/four-cores/decks/d1").get_json()
    assert deck["source_url"] == "" and deck["atlas"][0]["quantity"] == 1


def test_token_answer_that_is_not_json_goes_back_with_error(client, fc, monkeypatch):
    class NotJson(_Resp):
        def json(self):
            raise ValueError("no")
    monkeypatch.setattr(fc["service"].requests, "post", lambda *a, **k: NotJson(200, "x"))
    back = _link(client)
    assert back.headers["Location"] == "/player/123?fourcores=error"


PRIVATE = dict(DECK, id="d2", name="Secret ranked list", isPrivate=True)


def _two_decks(fc):
    fc["state"]["decks"] = _Resp(200, [DECK, PRIVATE], {"ETag": '"e3"'})


def test_profile_decks_owner_sees_all_visitors_only_shown(client, fc):
    _two_decks(fc)
    _link(client)
    mine = client.get("/api/four-cores/profile/123").get_json()
    assert mine["is_owner"] is True and [d["name"] for d in mine["decks"]] == ["Wolves", "Secret ranked list"]
    assert all(d["shown"] is False for d in mine["decks"])
    assert mine["decks"][0]["spellbook"][0]["name"] == "Death Dealer"

    # Nothing shared yet: a visitor (logged out or another player) sees nothing
    with client.session_transaction() as sess:
        sess.clear()
    assert client.get("/api/four-cores/profile/123").get_json()["decks"] == []

    _login(client)
    assert client.put("/api/four-cores/decks/d1/shown", json={"shown": True}).status_code == 200
    r = client.put("/api/four-cores/decks/d2/shown", json={"shown": True})
    assert r.status_code == 400 and r.get_json()["code"] == "private_deck"

    gets_before = sum(1 for c in fc["calls"] if c[0] == "GET")
    _login(client, "456")
    seen = client.get("/api/four-cores/profile/123").get_json()
    assert seen["is_owner"] is False and [d["name"] for d in seen["decks"]] == ["Wolves"]
    assert sum(1 for c in fc["calls"] if c[0] == "GET") == gets_before  # visitors never call Four Cores


def test_deck_made_private_on_four_cores_disappears_for_visitors(client, fc):
    _two_decks(fc)
    _link(client)
    client.put("/api/four-cores/decks/d1/shown", json={"shown": True})
    from repositories.four_cores_links import FourCoresLinkRepository
    import json as _json
    conn = FourCoresLinkRepository()._get_connection()
    conn.execute("UPDATE four_cores_links SET decks_json = ?", (_json.dumps([dict(DECK, isPrivate=True)]),))
    conn.commit()
    conn.close()
    _login(client, "456")
    assert client.get("/api/four-cores/profile/123").get_json()["decks"] == []


def test_unlink_clears_shown_decks(client, fc):
    _link(client)
    client.put("/api/four-cores/decks/d1/shown", json={"shown": True})
    client.delete("/api/four-cores/account")
    from repositories.four_cores_links import FourCoresLinkRepository
    assert FourCoresLinkRepository().shown_ids("123") == set()
    assert client.get("/api/four-cores/profile/123").get_json()["linked"] is False


def test_profile_decks_rejects_odd_ids(client, fc):
    assert client.get("/api/four-cores/profile/..%2Fx").status_code in (400, 404)


def test_profile_deck_cards_show_game_records(client, fc, match_db, monkeypatch):
    """Games played with the deck's own link (Four Cores reports) or the Curiosa
    deck it was imported from count toward the record shown on the card."""
    import sqlite3
    import webapp_config

    monkeypatch.setattr(webapp_config, "MATCH_RECORDS_DB_PATH", match_db)
    imported = dict(DECK, curiosaUrl="https://curiosa.io/decks/abc123")
    fc["state"]["decks"] = _Resp(200, [imported, dict(DECK, id="d3", name="No games", url="https://fourcores.gg/deck/d3")],
                                 {"ETag": '"e4"'})
    conn = sqlite3.connect(str(match_db))
    conn.execute("""CREATE TABLE IF NOT EXISTS external_matches (
        id INTEGER PRIMARY KEY AUTOINCREMENT, winner_id TEXT NOT NULL, loser_id TEXT NOT NULL,
        winner_display_name TEXT, loser_display_name TEXT, winner_deck_url TEXT, loser_deck_url TEXT,
        json_deck_data_winner TEXT, json_deck_data_loser TEXT, winner_went_first TEXT, match_time INTEGER,
        match_comment TEXT, source TEXT NOT NULL, timestamp TEXT NOT NULL)""")
    games = [
        # (winner, loser, winner deck, loser deck, time)
        ("123", "9", "https://sorcerytcg.com/decks/abc123?tab=list", "https://curiosa.io/decks/zzz", "2026-12-01 10:00:00"),
        ("123", "9", "https://curiosa.io/decks/abc123", None, "2026-12-02 10:00:00"),
        ("9", "123", "https://curiosa.io/decks/zzz", "https://curiosa.io/decks/abc123", "2026-12-03 10:00:00"),
        ("9", "123", "https://curiosa.io/decks/abc123", "https://curiosa.io/decks/other", "2026-12-03 11:00:00"),  # opponent's copy
        ("456", "9", "https://curiosa.io/decks/abc123", None, "2026-12-03 12:00:00"),  # someone else
    ]
    for w, l, wu, lu, ts in games:
        conn.execute("INSERT INTO match_records (winner_id, losser_id, curiosa_url_winner, curiosa_url_loser, timestamp)"
                     " VALUES (?,?,?,?,?)", (w, l, wu, lu, ts))
    conn.execute("INSERT INTO external_matches (winner_id, loser_id, winner_deck_url, loser_deck_url, source, timestamp)"
                 " VALUES ('123','9','https://fourcores.gg/deck/d1',NULL,'Four Cores Ranked','2026-12-04 09:00:00')")
    conn.commit()
    conn.close()

    _link(client)
    mine = {d["name"]: d for d in client.get("/api/four-cores/profile/123").get_json()["decks"]}
    rec = mine["Wolves"]["record"]
    # wins: 2 ranked + 1 Four Cores report; loss: 1 (the opponent's copy of the list doesn't count)
    assert (rec["wins"], rec["losses"], rec["games"]) == (3, 1, 4)
    assert rec["win_rate"] == 75.0 and rec["last_played"] == "2026-12-04 09:00:00"
    assert mine["No games"]["record"] is None

    client.put("/api/four-cores/decks/d1/shown", json={"shown": True})
    _login(client, "456")
    seen = client.get("/api/four-cores/profile/123").get_json()["decks"]
    assert [d["name"] for d in seen] == ["Wolves"] and seen[0]["record"]["games"] == 4


def test_profile_deck_page_follows_decks_tab_privacy(client, fc, monkeypatch):
    import routes.api.deck_recommendations as rec

    monkeypatch.setattr(rec, "_archetype_for", lambda corpus, seed: {"cluster_size": 0, "similar_seeds": [],
                                                                      "names": sorted(seed.card_names)})
    monkeypatch.setattr(rec, "_load_and_cluster", lambda: None)
    _link(client)
    mine = client.get("/api/four-cores/profile/123/decks/d1/info")
    assert mine.status_code == 200
    body = mine.get_json()
    assert body["seed"]["deck_name"] == "Wolves" and body["seed"]["fourcores_url"] == "https://fourcores.gg/deck/d1"
    assert {c["name"] for c in body["seed_spellbook"]} == {"Death Dealer", "Spire"}
    assert [c["name"] for c in body["seed_sideboard"]] == ["Vile Imp"]
    recs = client.get("/api/four-cores/profile/123/decks/d1/recommendations").get_json()
    assert recs["names"] == ["death dealer"] and recs["cluster_size"] == 0

    # Not shown yet: visitors get 404, never the list
    _login(client, "456")
    assert client.get("/api/four-cores/profile/123/decks/d1/info").status_code == 404
    _login(client)
    client.put("/api/four-cores/decks/d1/shown", json={"shown": True})
    _login(client, "456")
    assert client.get("/api/four-cores/profile/123/decks/d1/info").status_code == 200
    assert client.get("/api/four-cores/profile/123/decks/..%2Fx/info").status_code in (400, 404)


def test_link_bar_dismissed_for_good(client, fc):
    _login(client)
    assert client.get("/api/four-cores/account").get_json()["prompt_dismissed"] is False
    assert client.post("/api/four-cores/account/dismiss-prompt").status_code == 200
    assert client.get("/api/four-cores/account").get_json()["prompt_dismissed"] is True
    # Only for that player
    _login(client, "456")
    assert client.get("/api/four-cores/account").get_json()["prompt_dismissed"] is False
    with client.session_transaction() as sess:
        sess.clear()
    assert client.post("/api/four-cores/account/dismiss-prompt").status_code == 401


def test_profile_deck_page_fills_type_and_cost_from_catalog(client, fc, monkeypatch):
    """Four Cores sends names and counts only; the deck page needs type and cost
    for its Type groups and mana curve, like a Top 8 deck."""
    import routes.api.deck_builder as builder

    monkeypatch.setattr(builder, "_get_card_metadata", lambda: {
        "deathdealer": {"type": "Minion", "cost": 4},
        "spire": {"type": "Site", "cost": None},
        "vileimp": {"type": "Minion", "cost": 1},
    })
    _link(client)
    body = client.get("/api/four-cores/profile/123/decks/d1/info").get_json()
    cards = {c["name"]: c for c in body["seed_spellbook"]}
    assert cards["Death Dealer"]["type"] == "Minion" and cards["Death Dealer"]["threshold"] == 4
    assert cards["Spire"]["type"] == "Site"
    assert body["seed_sideboard"][0]["type"] == "Minion"
