"""Tests for top avatar badges awarded from one paper event's whole field."""

import json
import sqlite3

import pytest


def _event(root, folder, top8, full=None, history=None):
    path = root / folder
    path.mkdir(parents=True)
    with open(path / f"{folder}top8.json", "w", encoding="utf-8") as f:
        json.dump(top8, f)
    if full is not None:
        with open(path / f"{folder}.json", "w", encoding="utf-8") as f:
            json.dump(full, f)
    if history is not None:
        with open(path / "_match_history.json", "w", encoding="utf-8") as f:
            json.dump({"players": history}, f)


def _deck(deck_id, owner, avatar):
    return {"id": deck_id, "name": f"{owner} deck", "username": owner, "avatar": [{"name": avatar}]}


def _reg(deck_id, name, standing, wins=3, losses=2):
    return {"deck_id": deck_id, "display_name": name, "username": name.lower(),
            "standing": standing, "wins": wins, "losses": losses, "draws": 0}


def _player(elo_db, user_id, name):
    conn = sqlite3.connect(str(elo_db))
    conn.execute("INSERT INTO overall_standings (user_id, user_display_name) VALUES (?, ?)", (user_id, name))
    conn.commit()
    conn.close()


@pytest.fixture()
def setup(client, elo_db, match_db, tmp_path, monkeypatch):
    import repositories.events
    import repositories.paper_links
    import webapp_config
    from services import paper_finishes

    root = tmp_path / "events"
    root.mkdir()
    monkeypatch.setattr(repositories.events, "TOP_8_DIR", root)
    monkeypatch.setattr(repositories.paper_links, "MATCH_RECORDS_DB_PATH", match_db)
    monkeypatch.setattr(webapp_config, "MATCH_RECORDS_DB_PATH", match_db)
    monkeypatch.setattr(webapp_config, "ELO_DB_PATH", elo_db)
    paper_finishes.reset_cache()
    yield root
    paper_finishes.reset_cache()


EVENT = "Avatar of the Realm 2026"


def _realm(root):
    """Top 8: Ann (Sparkmage) wins, Ben (Druid) 2nd, the rest Sparkmage.
    Outside the cut: Cat 9th on Seer, Dan 10th on Seer, Eve 11th on Geomancer (no account)."""
    top8 = [_deck("d1", "x", "Sparkmage"), _deck("d2", "x2", "Druid")] + [
        _deck(f"t{i}", f"other{i}", "Sparkmage") for i in range(3, 9)
    ]
    full = [_deck("d9", "c", "Seer"), _deck("d10", "d", "Seer"), _deck("d11", "e", "Geomancer")]
    history = [_reg("d1", "Annabel", 1, 5, 0), _reg("d2", "Benjamin", 2)] + [
        _reg(f"t{i}", f"Other{i}", i) for i in range(3, 9)
    ] + [_reg("d10", "Danielle", 10), _reg("d9", "Catherine", 9, 4, 2), _reg("d11", "Evelyn", 11)]
    _event(root, EVENT, top8, full, history)


def test_preview_takes_best_finisher_per_avatar_across_whole_field(setup, elo_db):
    from services.event_avatar_badges import preview

    for uid, name in (("1", "Annabel"), ("2", "Benjamin"), ("3", "Catherine"), ("4", "Danielle")):
        _player(elo_db, uid, name)
    _realm(setup)

    result = preview(EVENT)
    assert result["source"] == "standings"
    assert result["field_size"] == 11
    by_avatar = {a["avatar"]: a for a in result["avatars"]}
    assert set(by_avatar) == {"Sparkmage", "Druid", "Seer", "Geomancer"}
    assert by_avatar["Sparkmage"]["player"]["user_id"] == "1"
    assert by_avatar["Sparkmage"]["avatar_players"] == 7
    assert by_avatar["Druid"]["player"]["user_id"] == "2"
    assert by_avatar["Seer"]["player"]["user_id"] == "3"   # 9th beats Dan's 10th
    assert by_avatar["Seer"]["place"] == 9
    assert (by_avatar["Seer"]["wins"], by_avatar["Seer"]["losses"]) == (4, 2)
    assert by_avatar["Geomancer"]["player"] is None        # no Summit account: nobody gets it
    assert result["awarded"] == []


def test_award_stores_badges_and_undo_removes_them(setup, elo_db):
    from services.event_avatar_badges import award, get_badges_by_player, undo

    _player(elo_db, "1", "Annabel")
    _player(elo_db, "3", "Catherine")
    _realm(setup)

    result = award(EVENT, admin="AdminUser")
    assert {b["avatar"] for b in result["awarded"]} == {"Sparkmage", "Seer"}
    badges = get_badges_by_player()
    assert badges["1"][0]["title"] == f"Top Sparkmage · {result['event']}"
    assert badges["3"][0]["label"] == "Top Seer"

    # Awarding again replaces, never duplicates
    award(EVENT, admin="AdminUser")
    assert len(get_badges_by_player()["1"]) == 1

    assert undo(EVENT) == 2
    assert get_badges_by_player() == {}


def test_award_only_ticked_avatars(setup, elo_db):
    from services.event_avatar_badges import award, get_badges_by_player

    _player(elo_db, "1", "Annabel")
    _player(elo_db, "3", "Catherine")
    _realm(setup)

    result = award(EVENT, admin="AdminUser", avatars=["Seer"])
    assert [b["avatar"] for b in result["awarded"]] == ["Seer"]
    assert "1" not in get_badges_by_player()

    # Ticking a different set replaces the earlier pick; nothing ticked = none
    award(EVENT, admin="AdminUser", avatars=["Sparkmage"])
    assert set(get_badges_by_player()) == {"1"}
    assert award(EVENT, admin="AdminUser", avatars=[])["awarded"] == []


def test_rest_of_top_cut_can_be_picked_on_the_same_avatar(setup, elo_db):
    """Older events gave the prize to the whole Top 4, often on one avatar."""
    from services.event_avatar_badges import award, get_badges_by_player, preview

    _player(elo_db, "1", "Annabel")
    _player(elo_db, "3", "Other3")
    _player(elo_db, "4", "Other4")
    _realm(setup)

    result = preview(EVENT)
    others = result["others"]
    assert [o["place"] for o in others] == [3, 4, 5, 6, 7, 8]  # outside-cut Seer players not listed
    assert others[0]["avatar"] == "Sparkmage" and others[0]["player"]["user_id"] == "3"

    picks = [{"avatar": "Sparkmage", "user_id": "1"}, {"avatar": "Sparkmage", "user_id": "3"},
             {"avatar": "Sparkmage", "user_id": "4"}, {"avatar": "Sparkmage", "user_id": "999"}]
    done = award(EVENT, admin="AdminUser", picks=picks)
    assert sorted(b["user_id"] for b in done["awarded"]) == ["1", "3", "4"]
    badges = get_badges_by_player()
    assert badges["4"][0]["label"] == "Top Sparkmage" and badges["4"][0]["place"] == 4


def test_old_table_is_rebuilt_keyed_on_player(setup, match_db):
    conn = sqlite3.connect(str(match_db))
    conn.execute("""CREATE TABLE event_avatar_badges (folder TEXT NOT NULL, avatar TEXT NOT NULL,
        user_id TEXT NOT NULL, event_name TEXT, event_date TEXT, place INTEGER, deck_id TEXT,
        wins INTEGER, losses INTEGER, draws INTEGER, avatar_players INTEGER, field_size INTEGER,
        awarded_by TEXT, awarded_at TEXT NOT NULL, PRIMARY KEY (folder, avatar))""")
    conn.execute("INSERT INTO event_avatar_badges (folder, avatar, user_id, event_name, awarded_at)"
                 " VALUES ('E', 'Druid', '1', 'E', 'now')")
    conn.commit()
    conn.close()

    from services.event_avatar_badges import get_badges_by_player, _conn

    assert get_badges_by_player()["1"][0]["avatar"] == "Druid"
    c = _conn()
    c.execute("INSERT INTO event_avatar_badges (folder, avatar, user_id, event_name, awarded_at)"
              " VALUES ('E', 'Druid', '2', 'E', 'now')")
    c.commit()
    c.close()
    assert set(get_badges_by_player()) == {"1", "2"}


def test_event_without_match_history_uses_top_cut_only(setup, elo_db):
    from services.event_avatar_badges import preview

    _player(elo_db, "1", "PeterTheGreat")
    _event(setup, "Store Champs", [_deck("a", "PeterTheGreat", "Pathfinder"), _deck("b", "Zed Zed", "Druid")],
           full=[_deck("c", "Someone", "Seer")])
    result = preview("Store Champs")
    assert result["source"] == "top_cut"
    assert [a["avatar"] for a in result["avatars"]] == ["Pathfinder", "Druid"]
    assert result["avatars"][0]["player"]["user_id"] == "1"


def test_admin_routes(setup, elo_db, admin_session, monkeypatch):
    import webapp_config

    monkeypatch.setattr(webapp_config, "ADMIN_USER_IDS", ["admin_user_1"], raising=False)
    _player(elo_db, "1", "Annabel")
    _realm(setup)
    url = f"/api/admin/event-avatar-badges/{EVENT}"
    resp = admin_session.get(url)
    if resp.status_code == 403:
        pytest.skip("admin session fixture is not an admin in this config")
    assert resp.status_code == 200
    assert resp.get_json()["avatars"]
    assert admin_session.post(url, json={"avatars": "Sparkmage"}).status_code == 400
    assert admin_session.post(url, json={"avatars": []}).get_json()["awarded"] == []
    assert admin_session.post(url, json={"picks": [{"avatar": "Sparkmage"}]}).status_code == 400
    picked = admin_session.post(url, json={"picks": [{"avatar": "Sparkmage", "user_id": "1"}]}).get_json()
    assert [b["user_id"] for b in picked["awarded"]] == ["1"]
    assert admin_session.post(url).get_json()["awarded"][0]["avatar"] == "Sparkmage"
    public = admin_session.get("/api/event-avatar-badges").get_json()
    assert public["badges"]["1"][0]["label"] == "Top Sparkmage"
    assert admin_session.delete(url).get_json()["removed"] == 1
    assert admin_session.get("/api/admin/event-avatar-badges/Nope").status_code == 404


def test_admin_routes_need_admin(setup, user_session):
    resp = user_session.post(f"/api/admin/event-avatar-badges/{EVENT}")
    assert resp.status_code in (401, 403)


def test_hidden_badges_owner_only(client, match_db, monkeypatch):
    import webapp_config
    from repositories.user_profiles import UserProfileRepository

    monkeypatch.setattr(webapp_config, "MATCH_RECORDS_DB_PATH", match_db)
    conn = sqlite3.connect(str(match_db))
    conn.execute(
        "INSERT INTO user_profiles (user_id, provider, display_name, first_login_at, last_login_at)"
        " VALUES ('77', 'discord', 'Ann', 'now', 'now')"
    )
    conn.commit()
    conn.close()

    assert client.put("/api/player/77/hidden-badges", json={"hidden": []}).status_code == 401
    with client.session_transaction() as sess:
        sess["user_id"] = "88"
    assert client.put("/api/player/77/hidden-badges", json={"hidden": []}).status_code == 403
    with client.session_transaction() as sess:
        sess["user_id"] = "77"
    assert client.put("/api/player/77/hidden-badges", json={"hidden": "x"}).status_code == 400
    resp = client.put("/api/player/77/hidden-badges", json={"hidden": ["paper:X", "avatar_honours", "paper:X"]})
    assert resp.status_code == 200
    assert resp.get_json()["hidden"] == ["avatar_honours", "paper:X"]
    assert UserProfileRepository(match_db).get_hidden_badges("77") == ["avatar_honours", "paper:X"]


def test_shown_badges_default_pick_and_reset(client, match_db, monkeypatch):
    import webapp_config
    from repositories.user_profiles import UserProfileRepository

    monkeypatch.setattr(webapp_config, "MATCH_RECORDS_DB_PATH", match_db)
    conn = sqlite3.connect(str(match_db))
    conn.execute(
        "INSERT INTO user_profiles (user_id, provider, display_name, first_login_at, last_login_at)"
        " VALUES ('78', 'discord', 'Ben', 'now', 'now')"
    )
    conn.commit()
    conn.close()
    repo = UserProfileRepository(match_db)
    assert repo.get_shown_badges("78") is None  # default: best 3

    assert client.put("/api/player/78/shown-badges", json={"shown": []}).status_code == 401
    with client.session_transaction() as sess:
        sess["user_id"] = "79"
    assert client.put("/api/player/78/shown-badges", json={"shown": []}).status_code == 403
    with client.session_transaction() as sess:
        sess["user_id"] = "78"
    assert client.put("/api/player/78/shown-badges", json={}).status_code == 400
    resp = client.put("/api/player/78/shown-badges", json={"shown": ["paper:B", "postseason", "paper:B"]})
    assert resp.get_json()["shown"] == ["paper:B", "postseason"]  # order kept, no repeats
    assert client.put("/api/player/78/shown-badges", json={"shown": []}).get_json()["shown"] == []
    assert client.put("/api/player/78/shown-badges", json={"shown": None}).get_json()["shown"] is None


def test_badge_prefs_list_only_players_who_chose(client, match_db, monkeypatch):
    import webapp_config
    from repositories.user_profiles import UserProfileRepository

    monkeypatch.setattr(webapp_config, "MATCH_RECORDS_DB_PATH", match_db)
    conn = sqlite3.connect(str(match_db))
    for uid in ("81", "google_82", "83"):
        conn.execute(
            "INSERT INTO user_profiles (user_id, provider, display_name, first_login_at, last_login_at)"
            " VALUES (?, 'discord', 'X', 'now', 'now')", (uid,)
        )
    conn.commit()
    conn.close()
    repo = UserProfileRepository(match_db)
    repo.set_shown_badges("81", ["paper:A"])
    repo.set_hidden_badges("82", ["avatar_honours"])

    prefs = client.get("/api/profile-badge-prefs").get_json()["prefs"]
    assert prefs == {
        "81": {"shown": ["paper:A"], "hidden": []},
        "82": {"shown": None, "hidden": ["avatar_honours"]},
    }


def _losing_seer(root):
    """Seer's best finisher (Catherine, 9th) went 4-5; Danielle (10th, 3-2) is lower."""
    top8 = [_deck("d1", "x", "Sparkmage")]
    full = [_deck("d9", "c", "Seer"), _deck("d10", "d", "Seer")]
    history = [_reg("d1", "Annabel", 1, 5, 0), _reg("d9", "Catherine", 9, 4, 5),
               _reg("d10", "Danielle", 10, 3, 2)]
    _event(root, EVENT, top8, full, history)


def test_winning_record():
    from services.event_avatar_badges import winning_record

    assert winning_record(5, 4) is True
    assert winning_record(4, 5) is False
    assert winning_record(4, 4) is False        # even record (pending Bruce's call)
    assert winning_record(None, None) is None   # top cut only events


def test_losing_record_best_finisher_gets_no_badge(setup, elo_db):
    from services.event_avatar_badges import award, preview

    for uid, name in (("1", "Annabel"), ("3", "Catherine"), ("4", "Danielle")):
        _player(elo_db, uid, name)
    _losing_seer(setup)

    by_avatar = {a["avatar"]: a for a in preview(EVENT)["avatars"]}
    seer = by_avatar["Seer"]
    assert seer["player"]["user_id"] == "3" and seer["winning_record"] is False
    assert seer["eligible"] is False
    assert by_avatar["Sparkmage"]["eligible"] is True

    # Default award and an explicit pick both skip her; nobody moves up.
    assert {b["avatar"] for b in award(EVENT, admin="A")["awarded"]} == {"Sparkmage"}
    done = award(EVENT, admin="A", picks=[{"avatar": "Seer", "user_id": "3"},
                                          {"avatar": "Seer", "user_id": "4"}])
    assert done["awarded"] == []


def test_unknown_record_still_earns(setup, elo_db):
    from services.event_avatar_badges import award

    _player(elo_db, "1", "PeterTheGreat")
    _event(setup, "Store Champs", [_deck("a", "PeterTheGreat", "Pathfinder")])
    assert [b["avatar"] for b in award("Store Champs", admin="A")["awarded"]] == ["Pathfinder"]


def test_failing_awards_lists_old_losing_badges(setup, elo_db, match_db):
    from services.event_avatar_badges import _conn, failing_awards

    _player(elo_db, "3", "Catherine")
    c = _conn()
    c.executemany(
        "INSERT INTO event_avatar_badges (folder, avatar, user_id, event_name, event_date, place,"
        " wins, losses, draws, awarded_at) VALUES (?, ?, ?, 'E', '2026-11-15', ?, ?, ?, 0, 'now')",
        [("E", "Seer", "3", 147, 4, 5), ("E", "Druid", "5", 3, 6, 1), ("E", "Geomancer", "6", 1, None, None)],
    )
    c.commit()
    c.close()
    rows = failing_awards()
    assert [(r["avatar"], r["player"]["name"]) for r in rows] == [("Seer", "Catherine")]
    assert (rows[0]["wins"], rows[0]["losses"]) == (4, 5)


def test_manual_foil_add_list_delete(setup, elo_db):
    from services import event_avatar_badges as eab

    _player(elo_db, "5", "Hand Given")
    foil = eab.add_manual("5", "flamecaller", "Organiser prize", "2026-11-15", admin="A")
    assert foil["avatar"] == "Flamecaller" and foil["manual"] is True
    assert foil["player"]["name"] == "Hand Given"

    badges = eab.get_badges_by_player()["5"]
    assert badges[0]["label"] == "Top Flamecaller" and badges[0]["manual"] is True
    assert eab.failing_awards() == []            # no record: never flagged
    assert [f["folder"] for f in eab.list_manual()] == [foil["folder"]]

    # Awarding or undoing a real event leaves it alone
    _realm(setup)
    eab.award(EVENT, admin="A")
    eab.undo(EVENT)
    assert eab.list_manual()

    assert eab.delete_manual(EVENT) is False      # not a hand-given folder
    assert eab.delete_manual(foil["folder"]) is True
    assert "5" not in eab.get_badges_by_player()


def test_manual_foil_rejects_bad_input(setup):
    from services import event_avatar_badges as eab

    for args in (("", "Druid", "E", None), ("5", "Not An Avatar", "E", None),
                 ("5", "Druid", " ", None), ("5", "Druid", "E", "15/11/2026")):
        with pytest.raises(ValueError):
            eab.add_manual(*args, admin="A")


def test_manual_foil_routes(setup, elo_db, admin_session, monkeypatch):
    import webapp_config

    monkeypatch.setattr(webapp_config, "ADMIN_USER_IDS", ["admin_user_1"], raising=False)
    resp = admin_session.get("/api/admin/manual-foils")
    if resp.status_code == 403:
        pytest.skip("admin session fixture is not an admin in this config")
    assert "Druid" in resp.get_json()["avatars"]
    bad = admin_session.post("/api/admin/manual-foils", json={"user_id": "5", "avatar": "Nope", "event": "E"})
    assert bad.status_code == 400
    ok = admin_session.post("/api/admin/manual-foils", json={"user_id": "5", "avatar": "Druid", "event": "E"})
    folder = ok.get_json()["foil"]["folder"]
    assert admin_session.delete(f"/api/admin/manual-foils/{folder}").status_code == 200
    assert admin_session.delete(f"/api/admin/manual-foils/{folder}").status_code == 404


def test_manual_foil_tied_to_top8_event(setup, elo_db):
    from services import event_avatar_badges as eab

    _player(elo_db, "5", "Hand Given")
    _realm(setup)
    assert EVENT in [e["folder"] for e in eab.top8_events()]

    foil = eab.add_manual("5", "Druid", "", None, admin="A", event_folder=EVENT)
    assert foil["event_folder"] == EVENT
    assert foil["event"]                        # filled from the event
    assert eab.get_badges_by_player()["5"][0]["event_folder"] == EVENT

    eab.undo(EVENT)                             # the event's own Undo keeps it
    assert eab.list_manual()[0]["event_folder"] == EVENT

    with pytest.raises(ValueError):
        eab.add_manual("5", "Druid", "", None, admin="A", event_folder="No Such Event")
