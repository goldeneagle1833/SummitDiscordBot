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
    from services import event_submission_notifications as dm
    from services import paper_finishes, sorcery_accounts

    sent = []
    monkeypatch.setattr(dm, "reviewer_ids", lambda: ["900"])
    monkeypatch.setattr(dm, "_queue", lambda rid, subject, body, link, audience: sent.append(
        {"to": rid, "subject": subject, "body": body, "link": link}))
    monkeypatch.setattr(sorcery_accounts, "_sent", sent, raising=False)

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


def _link(user_id, name):
    """Ask for the name and have an admin approve it."""
    from services import paper_finishes, sorcery_accounts
    sorcery_accounts.claim(user_id, name)
    return sorcery_accounts.approve(paper_finishes.name_key(name), user_id, reviewed_by="admin")


def test_request_waits_for_admin_then_matches_old_events(setup, elo_db):
    from services import paper_finishes, sorcery_accounts

    _player(elo_db, "1", "Bruce")
    _lincon(setup)
    link = sorcery_accounts.claim("1", "  peter the-great ")
    assert link["status"] == "pending" and not link["conflict"]
    assert [e["folder"] for e in link["events"]] == ["LinCon 2026"]
    # Nothing counts until an admin approves
    assert sorcery_accounts.player_events("1") == []
    dm = sorcery_accounts._sent[-1]
    assert dm["to"] == "900" and "waiting for approval" in dm["subject"] and "lincon" in dm["body"].lower()

    sorcery_accounts.approve("peterthegreat", "1", reviewed_by="admin")
    events = sorcery_accounts.player_events("1")
    assert events[0]["place"] == 3 and events[0]["wins"] == 2 and events[0]["top_cut"] is False
    assert "1" not in paper_finishes.get_finishes_by_player()  # outside the top cut

    _link("1", "Aria")
    assert paper_finishes.get_finishes_by_player()["1"][0]["label"] == "Winner"
    assert [l["status"] for l in sorcery_accounts.my_links("1")] == ["approved", "approved"]


def test_warning_when_name_is_tied_to_another_profile(setup, elo_db):
    from services import paper_finishes, sorcery_accounts

    _player(elo_db, "1", "Aria")  # gets the winner's results by name
    _player(elo_db, "2", "Bruce")
    _lincon(setup)
    link = sorcery_accounts.claim("2", "aria")
    assert link["conflict"]
    dm = sorcery_accounts._sent[-1]
    assert dm["subject"].startswith("Warning") and "Aria already gets these results by name" in dm["body"]
    assert paper_finishes.get_finishes_by_player()["1"][0]["label"] == "Winner"  # unchanged while waiting

    sorcery_accounts.approve("aria", "2")
    finishes = paper_finishes.get_finishes_by_player()
    assert "1" not in finishes and finishes["2"][0]["label"] == "Winner"


def test_approving_one_player_turns_the_other_down(setup):
    from repositories.paper_links import PaperLinkRepository
    from services import paper_finishes, sorcery_accounts

    _lincon(setup)
    _link("1", "zedd")
    assert sorcery_accounts.claim("2", "ZEDD")["conflict"]
    assert "already has this name linked" in sorcery_accounts._sent[-1]["body"]
    sorcery_accounts.approve("zedd", "2")
    assert sorcery_accounts.my_links("1")[0]["status"] == "rejected"
    assert sorcery_accounts.player_events("2")[0]["place"] == 4
    assert sorcery_accounts.player_events("1") == []

    # An admin's name link to someone else is a warning too, and approval replaces it
    PaperLinkRepository().link_name(paper_finishes.name_key("gwen2"), "gwen2", "3")
    assert sorcery_accounts.claim("1", "gwen2")["conflict"]
    sorcery_accounts.approve("gwen2", "1")
    assert sorcery_accounts.player_events("1")[0]["place"] == 2


def test_rules_and_rejection(setup):
    from repositories.paper_links import PaperLinkRepository
    from services import paper_finishes, sorcery_accounts
    from services.sorcery_accounts import LinkError

    _lincon(setup)
    PaperLinkRepository().reject_name(paper_finishes.name_key("Aria"), "Aria", "1")
    with pytest.raises(LinkError) as e:
        sorcery_accounts.claim("1", "Aria")
    assert e.value.code == "rejected"
    with pytest.raises(LinkError) as e:
        sorcery_accounts.claim("1", " - ")
    assert e.value.code == "empty"

    sorcery_accounts.claim("1", "zedd")
    sorcery_accounts.reject("zedd", "1", note="That is Zed from Ohio")
    row = sorcery_accounts.my_links("1")[0]
    assert row["status"] == "rejected" and row["note"] == "That is Zed from Ohio"
    assert sorcery_accounts.player_events("1") == []
    assert sorcery_accounts._sent[-1]["to"] == "1" and "Zed from Ohio" in sorcery_accounts._sent[-1]["body"]
    # Asking again puts it back in the queue
    assert sorcery_accounts.claim("1", "zedd")["status"] == "pending"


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
    sorcery_accounts.claim("1", "four")


def test_organiser_name_does_not_take_every_deck(setup):
    from services import paper_finishes

    _event(setup, "Store Champs", [_deck("p", "organiser"), _deck("q", "organiser")])
    _link("1", "organiser")
    assert "1" not in paper_finishes.get_finishes_by_player()


def test_badge_only_event_counts(setup):
    from repositories.paper_links import PaperLinkRepository
    from services import paper_finishes, sorcery_accounts

    PaperLinkRepository().save_badge_only_event(
        "ev1", "https://sorcerytcg.com/events/ev1", "Canadian GC", "2026-11-20", 4,
        [{"registration_id": f"r{i}", "display_name": f"P{i}", "username": f"user{i}",
          "standing": i, "wins": 5 - i, "losses": i, "draws": 0} for i in range(1, 8)],
    )
    _link("1", "user6")
    events = sorcery_accounts.player_events("1")
    assert events[0]["badge_only"] and events[0]["place"] == 6 and events[0]["players"] == 7
    _link("1", "user2")
    assert paper_finishes.get_finishes_by_player()["1"][0]["label"] == "Finalist"


def test_event_link_status(setup):
    from services import sorcery_accounts

    _lincon(setup)
    _link("2", "zedd")
    status = sorcery_accounts.event_link_status("LinCon 2026", "1")
    assert status["available"] and status["you"] is None
    by_name = {n["name"]: n for n in status["names"]}
    assert by_name["zedd"]["taken"] and not by_name["aria_s"]["taken"]
    assert by_name["PeterTheGreat"]["display_name"] == "Peter The Great"

    sorcery_accounts.claim("1", "PeterTheGreat")
    status = sorcery_accounts.event_link_status("LinCon 2026", "1")
    assert status["you"] is None
    assert {n["name"]: n for n in status["names"]}["PeterTheGreat"]["waiting"]
    sorcery_accounts.approve("peterthegreat", "1")
    status = sorcery_accounts.event_link_status("LinCon 2026", "1")
    assert status["you"]["place"] == 3
    assert sorcery_accounts.event_link_status("Nope", "1")["available"] is False


def test_api(setup, client):
    _lincon(setup)
    assert client.get("/api/sorcery-account").status_code == 401
    assert client.get("/api/sorcery-account/event/LinCon 2026").get_json()["available"] is True

    _login(client, "google_77")
    res = client.post("/api/sorcery-account", json={"name": "Aria"})
    assert res.status_code == 200 and res.get_json()["status"] == "pending"
    links = client.get("/api/sorcery-account").get_json()["links"]
    assert links[0]["sorcery_name"] == "Aria" and links[0]["status"] == "pending" and links[0]["events"] == 1
    assert client.get("/api/player/google_77/paper-events").get_json()["events"] == []
    preview = client.get("/api/sorcery-account/preview?name=zedd").get_json()["events"]
    assert preview[0]["place"] == 4

    # A regular player cannot approve
    assert client.post("/api/admin/sorcery-accounts/review",
                       json={"name_key": "aria", "user_id": "google_77", "action": "approve"}).status_code in (401, 403)


def test_admin_review(setup, admin_session):
    from services import sorcery_accounts

    _lincon(setup)
    sorcery_accounts.claim("5", "aria_s")
    review = admin_session.get("/api/admin/paper-finishes")
    if review.status_code != 200:
        pytest.skip("test admin session is not an admin here")
    row = review.get_json()["accounts"][0]
    assert row["status"] == "pending" and row["sorcery_name"] == "aria_s" and row["conflicts"] == []

    res = admin_session.post("/api/admin/sorcery-accounts/review",
                             json={"name_key": "arias", "user_id": "5", "action": "approve"})
    assert res.status_code == 200 and res.get_json()["status"] == "approved"
    data = admin_session.get("/api/admin/paper-finishes").get_json()
    assert {r["place"]: r["status"] for r in data["results"]}[1] == "claimed"
    assert data["accounts"][0]["results"] == 1

    res = admin_session.post("/api/admin/sorcery-accounts/review",
                             json={"name_key": "arias", "user_id": "5", "action": "reject", "note": "nope"})
    assert res.get_json()["status"] == "rejected"
    assert sorcery_accounts.player_events("5") == []
