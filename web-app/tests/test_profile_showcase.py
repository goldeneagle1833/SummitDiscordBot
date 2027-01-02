"""Profile showcase: the player's short bio, favorite card and rival."""

import json
import sqlite3

import pytest

import routes.api.players as players_routes


@pytest.fixture
def profile(match_db):
    conn = sqlite3.connect(str(match_db))
    conn.execute(
        "INSERT INTO user_profiles (user_id, provider, display_name, first_login_at, last_login_at)"
        " VALUES ('100', 'discord', 'A', 'now', 'now')"
    )
    conn.commit()
    conn.close()


@pytest.fixture(autouse=True)
def cards(monkeypatch):
    from repositories.card_catalog import CardCatalogRepository
    monkeypatch.setattr(CardCatalogRepository, "get_all_card_names", lambda self: ["Pudge Butcher", "No Art"])
    monkeypatch.setattr(
        players_routes, "resolve_card_image",
        lambda name: "bet-pudge_butcher-b-s.png" if name == "Pudge Butcher" else None,
    )


def _login(client, user_id):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id


EMPTY = {"bio": None, "favorite_card": None, "least_favorite_card": None, "rival": None, "elements": [],
         "ring_elements": []}


def test_nothing_shows_until_the_player_fills_it_in(client, profile):
    assert client.get("/api/player/100/showcase").get_json() == EMPTY


def test_owner_fills_every_box_and_visitors_see_them(client, profile):
    _login(client, "100")
    resp = client.put("/api/player/100/showcase", json={
        "bio": "  Ohio  Earth player.\nLoves big golems. ",
        "favorite_card": "pudge butcher",
    })
    assert resp.status_code == 200
    _login(client, "200")
    assert client.get("/api/player/100/showcase").get_json() == {
        "bio": "Ohio Earth player. Loves big golems.",
        "favorite_card": {"name": "Pudge Butcher", "image": "bet-pudge_butcher-b-s.png"},
        "least_favorite_card": None,
        "rival": None,
        "elements": [],
        "ring_elements": [],
    }


def test_fields_change_one_at_a_time_and_empty_clears(client, profile):
    _login(client, "100")
    client.put("/api/player/100/showcase", json={"bio": "Hi", "favorite_card": "Pudge Butcher"})
    client.put("/api/player/100/showcase", json={"bio": ""})
    body = client.get("/api/player/100/showcase").get_json()
    assert body["bio"] is None
    assert body["favorite_card"]["name"] == "Pudge Butcher"
    client.put("/api/player/100/showcase", json={"favorite_card": None})
    assert client.get("/api/player/100/showcase").get_json() == EMPTY


@pytest.mark.parametrize("body", [
    {"bio": "x" * 161},
    {"bio": "Join my server discord.gg/abc"},
    {"bio": "see https://example.com"},
    {"bio": "visit mysite.com"},
    {"rival": "999"},
    {"rival": "100"},
    {"favorite_card": "Not A Card"},
    {"favorite_card": "No Art"},
])
def test_rejects_long_text_links_and_unknown_cards(client, profile, body):
    _login(client, "100")
    assert client.put("/api/player/100/showcase", json=body).status_code == 400
    assert client.get("/api/player/100/showcase").get_json() == EMPTY


def test_only_the_owner_or_an_admin_can_change_it(client, profile):
    assert client.put("/api/player/100/showcase", json={"bio": "x"}).status_code == 401
    _login(client, "200")
    assert client.put("/api/player/100/showcase", json={"bio": "x"}).status_code == 403


def _game(match_db, winner, loser, ts, winner_name=None, loser_name=None):
    # The real match_records layout (winner_id / losser_id), not a made-up one
    conn = sqlite3.connect(str(match_db))
    conn.execute(
        "INSERT INTO match_records (match_id, winner_id, winner_display_name, losser_id,"
        " losser_display_name, timestamp) VALUES (?, ?, ?, ?, ?, ?)",
        (f"{winner}-{loser}-{ts}", winner, winner_name or f"P{winner}", loser, loser_name or f"P{loser}", ts),
    )
    conn.commit()
    conn.close()


@pytest.fixture
def played(match_db, profile):
    _game(match_db, "100", "300", "2026-11-01")
    _game(match_db, "300", "100", "2026-11-02")
    _game(match_db, "100", "300", "2026-11-03", loser_name="Rivalry Rob")
    _game(match_db, "400", "100", "2026-11-04")


def test_rival_options_are_people_they_played_most_first(client, played):
    _login(client, "100")
    players = client.get("/api/player/100/rival-options").get_json()["players"]
    assert [(p["id"], p["name"], p["wins"], p["losses"]) for p in players] == [
        ("300", "Rivalry Rob", 2, 1),
        ("400", "P400", 0, 1),
    ]
    _login(client, "200")
    assert client.get("/api/player/100/rival-options").status_code == 403


def test_rival_shows_head_to_head_record_to_visitors(client, played):
    _login(client, "100")
    assert client.put("/api/player/100/showcase", json={"rival": "300"}).status_code == 200
    _login(client, "200")
    rival = client.get("/api/player/100/showcase").get_json()["rival"]
    assert rival == {"id": "300", "name": "Rivalry Rob", "avatar_url": None, "wins": 2, "losses": 1}


def test_rival_who_blocked_the_player_is_hidden(client, played):
    from repositories.blocked_users_repo import BlockedUsersRepository
    _login(client, "100")
    client.put("/api/player/100/showcase", json={"rival": "300"})
    BlockedUsersRepository().block_user("300", "100")
    assert client.get("/api/player/100/showcase").get_json()["rival"] is None


def test_admin_edit_is_audit_logged(client, played, monkeypatch):
    monkeypatch.setattr(players_routes, "is_admin", lambda: True)
    _login(client, "999")
    assert client.put("/api/player/100/showcase", json={"bio": ""}).status_code == 200
    from repositories.audit import AuditRepository
    assert AuditRepository().get_logs()[0]["action"] == "edit_profile_showcase"


def test_least_favorite_card_sits_beside_the_favorite(client, profile):
    _login(client, "100")
    client.put("/api/player/100/showcase", json={"favorite_card": "Pudge Butcher"})
    # Picking the least favorite leaves the old favorite untouched
    resp = client.put("/api/player/100/showcase", json={"least_favorite_card": "pudge butcher"})
    assert resp.status_code == 200
    body = client.get("/api/player/100/showcase").get_json()
    assert body["favorite_card"]["name"] == "Pudge Butcher"
    assert body["least_favorite_card"] == {"name": "Pudge Butcher", "image": "bet-pudge_butcher-b-s.png"}
    assert client.put("/api/player/100/showcase", json={"least_favorite_card": "No Art"}).status_code == 400
    client.put("/api/player/100/showcase", json={"least_favorite_card": ""})
    body = client.get("/api/player/100/showcase").get_json()
    assert body["least_favorite_card"] is None
    assert body["favorite_card"]["name"] == "Pudge Butcher"


def test_elements_theme_the_profile_in_a_set_order(client, profile):
    _login(client, "100")
    resp = client.put("/api/player/100/showcase", json={"elements": ["water", "Fire", "fire"]})
    assert resp.status_code == 200
    assert resp.get_json()["elements"] == ["Fire", "Water"]
    _login(client, "200")
    assert client.get("/api/player/100/showcase").get_json()["elements"] == ["Fire", "Water"]


def test_elements_keep_other_boxes_and_clear_back_to_plain(client, profile):
    _login(client, "100")
    client.put("/api/player/100/showcase", json={"bio": "Hi", "elements": ["Air", "Earth", "Fire", "Water"]})
    assert client.put("/api/player/100/showcase", json={"elements": ["Wind"]}).get_json()["elements"] == ["Air"]
    body = client.put("/api/player/100/showcase", json={"elements": []}).get_json()
    assert body["elements"] == [] and body["bio"] == "Hi"


def test_unknown_elements_are_refused(client, profile):
    _login(client, "100")
    assert client.put("/api/player/100/showcase", json={"elements": ["Void"]}).status_code == 400
    assert client.put("/api/player/100/showcase", json={"elements": {"a": 1}}).status_code == 400
    _login(client, "200")
    assert client.put("/api/player/100/showcase", json={"elements": ["Fire"]}).status_code in (401, 403)


def test_profile_looks_list_pictures_and_elements_for_leaderboards(client, match_db):
    conn = sqlite3.connect(str(match_db))
    conn.execute(
        "INSERT INTO user_profiles (user_id, provider, display_name, avatar, first_login_at, last_login_at)"
        " VALUES ('100', 'discord', 'A', 'abc', 'now', 'now')"
    )
    conn.execute(
        "INSERT INTO user_profiles (user_id, provider, display_name, first_login_at, last_login_at)"
        " VALUES ('300', 'discord', 'C', 'now', 'now')"
    )
    conn.commit()
    conn.close()
    _login(client, "100")
    client.put("/api/player/100/showcase", json={"elements": ["Water", "Earth"]})
    looks = client.get("/api/profile-looks").get_json()["looks"]
    assert looks["100"] == {
        "picture": "https://cdn.discordapp.com/avatars/100/abc.png?size=64",
        "elements": ["Earth", "Water"],
    }
    assert "300" not in looks  # no picture, no elements


def _deck_dict(*elements, avatar="Sparkmage"):
    return {
        "avatar": [{"name": avatar, "type": "Avatar"}],
        "spellbook": [{"name": f"Card {e}", "elements": e} for e in elements],
    }


def _deck(*elements, avatar="Sparkmage"):
    return json.dumps(_deck_dict(*elements, avatar=avatar))


def _deck_game(conn, ts, winner, loser, winner_deck, loser_deck="{}"):
    conn.execute(
        "INSERT INTO match_records (winner_id, losser_id, winner_display_name, losser_display_name,"
        " timestamp, json_deck_data_winner, json_deck_data_loser) VALUES (?, ?, 'W', 'L', ?, ?, ?)",
        (winner, loser, ts, winner_deck, loser_deck),
    )


def test_no_pick_rings_with_what_they_played_most_in_last_five_games(client, match_db, profile):
    conn = sqlite3.connect(str(match_db))
    # Older games (6th and 7th newest) are past the last five and don't count
    _deck_game(conn, "2026-11-01 10:00:00", "100", "900", _deck("Air"))
    _deck_game(conn, "2026-11-02 10:00:00", "100", "900", _deck("Air"))
    _deck_game(conn, "2026-11-20 10:00:00", "100", "900", _deck("Fire", "Water"))
    _deck_game(conn, "2026-11-21 10:00:00", "900", "100", "{}", _deck("Water", "Fire"))  # a loss counts too
    _deck_game(conn, "2026-11-22 10:00:00", "100", "900", _deck("Earth"))
    _deck_game(conn, "2026-11-23 10:00:00", "100", "900", _deck("Fire", "Water"))
    _deck_game(conn, "2026-11-24 10:00:00", "100", "900", _deck("Earth"))
    conn.commit()
    conn.close()

    body = client.get("/api/player/100/showcase").get_json()
    assert body["elements"] == [] and body["ring_elements"] == ["Fire", "Water"]
    looks = client.get("/api/profile-looks").get_json()["looks"]
    assert looks["100"]["elements"] == ["Fire", "Water"]
    assert "900" not in looks  # its games have no deck saved

    # A pick always wins over the recent decks
    _login(client, "100")
    client.put("/api/player/100/showcase", json={"elements": ["Air"]})
    from services import recent_elements
    recent_elements.clear_cache()
    assert client.get("/api/profile-looks").get_json()["looks"]["100"]["elements"] == ["Air"]


def test_most_played_tie_goes_to_newest_deck_game():
    from services.recent_elements import most_played
    assert most_played([["Earth"], ["Fire"], ["Fire"], ["Earth"], []]) == ["Earth"]
    assert most_played([[], []]) == []


def test_featured_deck_comes_before_recent_games(client, match_db, profile):
    from repositories.user_profiles import UserProfileRepository
    conn = sqlite3.connect(str(match_db))
    _deck_game(conn, "2026-11-20 10:00:00", "100", "900", _deck("Fire"))
    conn.commit()
    conn.close()
    UserProfileRepository(match_db).set_featured_deck(
        "100", "https://curiosa.io/decks/abc", _deck_dict("Earth", "Air"), auto_update=False)

    assert client.get("/api/player/100/showcase").get_json()["ring_elements"] == ["Air", "Earth"]
    assert client.get("/api/profile-looks").get_json()["looks"]["100"]["elements"] == ["Air", "Earth"]
    _login(client, "100")
    body = client.put("/api/player/100/showcase", json={"elements": ["Water"]}).get_json()
    assert body["ring_elements"] == ["Water"]  # their own pick comes first


def test_avatar_rows_use_their_games_with_that_avatar(client, match_db):
    conn = sqlite3.connect(str(match_db))
    for i in range(6):  # six newer Seer games push the Sparkmage ones out of the last five overall
        _deck_game(conn, f"2026-11-2{i} 10:00:00", "100", "900", _deck("Water", avatar="Seer"))
    _deck_game(conn, "2026-11-01 10:00:00", "100", "900", _deck("Fire", avatar="Sparkmage"))
    _deck_game(conn, "2026-11-02 10:00:00", "100", "900", _deck("Fire", avatar="Sparkmage"))
    conn.execute("UPDATE match_records SET winner_avatar = CASE WHEN json_deck_data_winner LIKE '%Seer%'"
                 " THEN 'Seer' ELSE 'Sparkmage' END")
    conn.commit()
    conn.close()
    look = client.get("/api/profile-looks").get_json()["looks"]["100"]
    assert look["elements"] == ["Water"]
    assert look["avatars"] == {"seer": ["Water"], "sparkmage": ["Fire"]}


def test_profile_looks_failure_is_not_cached_by_the_browser(client, monkeypatch):
    from repositories.user_profiles import UserProfileRepository

    def boom(self):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(UserProfileRepository, "all_profile_looks", boom)
    resp = client.get("/api/profile-looks")
    assert resp.status_code == 200
    assert resp.headers["Cache-Control"] == "no-store"
