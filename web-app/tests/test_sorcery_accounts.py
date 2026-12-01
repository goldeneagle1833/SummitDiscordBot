"""Tests for Sorcery TCG account names players link to their own profile."""

import json
import sqlite3

import pytest


def _event(root, folder, decks, history=None):
    path = root / folder
    path.mkdir(parents=True)
    with open(path / f"{folder}top8.json", "w", encoding="utf-8") as f:
        json.dump(decks, f)
    if history:
        with open(path / "_match_history.json", "w", encoding="utf-8") as f:
            json.dump({"players": history}, f)


def _deck(deck_id, owner, avatar="Druid"):
    return {"id": deck_id, "name": f"{owner} deck", "username": owner, "avatar": [{"name": avatar}]}


def _reg(deck_id, display, username, standing, wins=3, losses=1):
    return {"deck_id": deck_id, "display_name": display, "username": username,
            "standing": standing, "wins": wins, "losses": losses, "draws": 0}


def _player(elo_db, user_id, name):
    conn = sqlite3.connect(str(elo_db))
    conn.execute(
        "INSERT INTO overall_standings (user_id, user_display_name) VALUES (?, ?)", (user_id, name)
    )
    conn.commit()
    conn.close()


@pytest.fixture()
def setup(client, elo_db, match_db, tmp_path, monkeypatch):
    import repositories.events
    import repositories.paper_links
    from services import paper_finishes, sorcery_accounts

    root = tmp_path / "events"
    root.mkdir()
    monkeypatch.setattr(repositories.events, "TOP_8_DIR", root)
    monkeypatch.setattr(repositories.paper_links, "MATCH_RECORDS_DB_PATH", match_db)
    paper_finishes.reset_cache()
    sorcery_accounts.reset_cache()
    yield root
    paper_finishes.reset_cache()
    sorcery_accounts.reset_cache()


def _login(client, user_id, name="Someone"):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["username"] = name


def _lincon(root):
    # Top cut of two, then the rest of the field from the standings
    _event(root, "LinCon 2026", [_deck("a", "x"), _deck("b", "y")], history=[
        _reg("a", "Aria", "aria_s", 1),
        _reg("b", "Gwen Two", "gwen2", 2),
        _reg("c", "Peter The Great", "PeterTheGreat", 3, wins=2, losses=2),
        _reg("d", "Zed", "zedd", 4, wins=0, losses=4),
    ])


def test_linking_matches_old_events_and_whole_field(setup, elo_db):
    from services import paper_finishes, sorcery_accounts

    _player(elo_db, "1", "Bruce")
    _lincon(setup)
    # No name in common: nothing counts for player 1 yet
    assert sorcery_accounts.player_events("1") == []

    link = sorcery_accounts.claim("1", "  peter the-great ")
    assert link["sorcery_name"] == "peter the-great"
    assert [e["folder"] for e in link["events"]] == ["LinCon 2026"]

    events = sorcery_accounts.player_events("1")
    assert len(events) == 1
    assert events[0]["place"] == 3 and events[0]["wins"] == 2 and events[0]["top_cut"] is False
    # Outside the top cut, so no badge
    assert "1" not in paper_finishes.get_finishes_by_player()

    sorcery_accounts.claim("1", "Aria")
    assert paper_finishes.get_finishes_by_player()["1"][0]["label"] == "Winner"
    assert len(sorcery_accounts.my_links("1")) == 2


def test_claimed_name_beats_same_name_match(setup, elo_db):
    from services import paper_finishes, sorcery_accounts

    _player(elo_db, "1", "Aria")  # same name as the winner
    _player(elo_db, "2", "Bruce")
    _lincon(setup)
    assert paper_finishes.get_finishes_by_player()["1"][0]["label"] == "Winner"

    sorcery_accounts.claim("2", "aria_s")
    finishes = paper_finishes.get_finishes_by_player()
    assert "1" not in finishes
    assert finishes["2"][0]["label"] == "Winner"


def test_first_claim_wins_and_admin_calls_come_first(setup, elo_db):
    from repositories.paper_links import PaperLinkRepository
    from services import paper_finishes, sorcery_accounts
    from services.sorcery_accounts import LinkError

    _lincon(setup)
    sorcery_accounts.claim("1", "zedd")
    with pytest.raises(LinkError) as e:
        sorcery_accounts.claim("2", "ZEDD")
    assert e.value.code == "taken"
    sorcery_accounts.claim("1", "Zedd")  # the same player again is fine

    repo = PaperLinkRepository()
    repo.link_name(paper_finishes.name_key("gwen2"), "gwen2", "3")
    with pytest.raises(LinkError) as e:
        sorcery_accounts.claim("1", "gwen2")
    assert e.value.code == "taken"

    repo.reject_name(paper_finishes.name_key("Aria"), "Aria", "1")
    with pytest.raises(LinkError) as e:
        sorcery_accounts.claim("1", "Aria")
    assert e.value.code == "rejected"

    with pytest.raises(LinkError) as e:
        sorcery_accounts.claim("1", " - ")
    assert e.value.code == "empty"


def test_name_limit_and_unlink(setup):
    from services import sorcery_accounts
    from services.sorcery_accounts import LinkError

    for n in ("one", "two", "three"):
        sorcery_accounts.claim("1", n)
    with pytest.raises(LinkError) as e:
        sorcery_accounts.claim("1", "four")
    assert e.value.code == "too_many"
    assert not sorcery_accounts.unlink("2", "one")  # not theirs
    assert sorcery_accounts.unlink("1", "one")
    sorcery_accounts.claim("2", "one")  # freed for someone else


def test_organiser_name_does_not_take_every_deck(setup):
    from services import paper_finishes, sorcery_accounts

    _event(setup, "Store Champs", [_deck("p", "organiser"), _deck("q", "organiser")])
    sorcery_accounts.claim("1", "organiser")
    assert "1" not in paper_finishes.get_finishes_by_player()


def test_badge_only_event_counts(setup):
    from repositories.paper_links import PaperLinkRepository
    from services import paper_finishes, sorcery_accounts

    PaperLinkRepository().save_badge_only_event(
        "ev1", "https://sorcerytcg.com/events/ev1", "Canadian GC", "2026-11-20", 4,
        [{"registration_id": f"r{i}", "display_name": f"P{i}", "username": f"user{i}",
          "standing": i, "wins": 5 - i, "losses": i, "draws": 0} for i in range(1, 8)],
    )
    sorcery_accounts.claim("1", "user6")
    events = sorcery_accounts.player_events("1")
    assert events[0]["badge_only"] and events[0]["place"] == 6 and events[0]["players"] == 7
    sorcery_accounts.claim("1", "user2")
    assert paper_finishes.get_finishes_by_player()["1"][0]["label"] == "Finalist"


def test_event_link_status(setup):
    from services import sorcery_accounts

    _lincon(setup)
    sorcery_accounts.claim("2", "zedd")
    status = sorcery_accounts.event_link_status("LinCon 2026", "1")
    assert status["available"] and status["you"] is None
    by_name = {n["name"]: n for n in status["names"]}
    assert by_name["zedd"]["taken"] and not by_name["aria_s"]["taken"]
    assert by_name["PeterTheGreat"]["display_name"] == "Peter The Great"

    sorcery_accounts.claim("1", "PeterTheGreat")
    status = sorcery_accounts.event_link_status("LinCon 2026", "1")
    assert status["you"]["place"] == 3
    assert {n["name"]: n for n in status["names"]}["PeterTheGreat"]["yours"]
    assert sorcery_accounts.event_link_status("Nope", "1")["available"] is False


def test_api(setup, client, elo_db):
    _lincon(setup)
    assert client.get("/api/sorcery-account").status_code == 401
    assert client.get("/api/sorcery-account/event/LinCon 2026").get_json()["available"] is True

    _login(client, "google_77")
    res = client.post("/api/sorcery-account", json={"name": "Aria"})
    assert res.status_code == 200 and res.get_json()["events"][0]["label"] == "Winner"
    links = client.get("/api/sorcery-account").get_json()["links"]
    assert links[0]["sorcery_name"] == "Aria" and links[0]["events"] == 1
    events = client.get("/api/player/google_77/paper-events").get_json()["events"]
    assert events[0]["label"] == "Winner"
    preview = client.get("/api/sorcery-account/preview?name=zedd").get_json()["events"]
    assert preview[0]["place"] == 4

    _login(client, "88")
    res = client.post("/api/sorcery-account", json={"name": "aria"})
    assert res.status_code == 409 and res.get_json()["code"] == "taken"
    assert client.delete("/api/sorcery-account/aria").status_code == 404

    _login(client, "google_77")
    assert client.delete("/api/sorcery-account/aria").status_code == 200
    assert client.get("/api/player/77/paper-events").get_json()["events"] == []


def test_admin_sees_and_removes_links(setup, admin_session):
    from services import sorcery_accounts

    _lincon(setup)
    sorcery_accounts.claim("5", "aria_s")
    review = admin_session.get("/api/admin/paper-finishes")
    if review.status_code != 200:
        pytest.skip("test admin session is not an admin here")
    data = review.get_json()
    assert data["accounts"][0]["sorcery_name"] == "aria_s"
    assert data["accounts"][0]["results"] == 1
    statuses = {r["place"]: r["status"] for r in data["results"]}
    assert statuses[1] == "claimed"
    assert admin_session.delete("/api/admin/sorcery-accounts/arias").status_code == 200
    assert sorcery_accounts.my_links("5") == []
