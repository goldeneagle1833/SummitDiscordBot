"""Meta Report: periods, numbers, publishing and email sign-up."""

import json
import sqlite3
import uuid
from datetime import date

import pytest

from repositories.meta_reports import MetaReportRepository
from services import meta_report
from services.meta_report import Period


def deck(avatar, element, n=40):
    return json.dumps({
        "avatar": [{"name": avatar}],
        "spellbook": [{"name": f"{element} card", "quantity": n, "elements": element}],
    })


def add_game(db, day, winner, loser, match_type="ranked", match_id=None):
    conn = sqlite3.connect(str(db))
    conn.execute(
        """INSERT INTO match_records (match_id, timestamp, json_deck_data_winner,
           json_deck_data_loser, match_type, winner_display_name, losser_display_name)
           VALUES (?, ?, ?, ?, ?, 'secret winner', 'secret loser')""",
        (match_id or uuid.uuid4().hex, f"{day}T12:00:00",
         deck(*winner), deck(*loser), match_type),
    )
    conn.commit()
    conn.close()


@pytest.fixture()
def repo(tmp_path):
    return MetaReportRepository(tmp_path / "meta.db")


@pytest.fixture()
def no_events(monkeypatch):
    monkeypatch.setattr(meta_report, "tournament_section",
                        lambda f, t, a: {"events": [], "deckToTry": None})


# ---------------------------------------------------------------- periods

def test_periods_rolling_lag_before_batch_release():
    assert Period(2026, 9, "a").publish_day == date(2026, 10, 1)
    assert Period(2026, 9, "b").publish_day == date(2026, 10, 15)
    assert Period(2026, 2, "b").end == date(2026, 2, 28)


def test_periods_publish_in_batches_from_november_2026():
    # All of October comes out together on Nov 1.
    assert Period(2026, 10, "a").publish_day == date(2026, 11, 1)
    assert Period(2026, 10, "b").publish_day == date(2026, 11, 1)
    assert Period(2026, 10, "a").end == date(2026, 10, 14)
    assert Period(2026, 10, "b").start == date(2026, 10, 15)
    # From then on, the day after each half-month ends.
    assert Period(2026, 11, "a").publish_day == date(2026, 11, 15)
    assert Period(2026, 11, "b").publish_day == date(2026, 12, 1)
    assert Period(2026, 12, "b").publish_day == date(2027, 1, 1)
    assert Period(2027, 2, "a").publish_day == date(2027, 2, 15)
    assert Period.containing(date(2026, 11, 14)).slug == "2026-11-a"
    assert Period.containing(date(2026, 11, 15)).slug == "2026-11-b"
    # Earlier months keep the 15th / 16th split.
    assert Period.containing(date(2026, 9, 15)).slug == "2026-09-a"


def test_latest_due_period():
    # Oct 1-14 shows Sep 1-15; Oct 15 onward shows Sep 16-30.
    assert latest(date(2026, 10, 1)) == "2026-09-a"
    assert latest(date(2026, 10, 14)) == "2026-09-a"
    assert latest(date(2026, 10, 15)) == "2026-09-b"
    assert latest(date(2026, 10, 31)) == "2026-09-b"
    assert latest(date(2026, 11, 1)) == "2026-10-b"
    assert latest(date(2026, 11, 14)) == "2026-10-b"
    assert latest(date(2026, 11, 15)) == "2026-11-a"
    assert latest(date(2027, 1, 3)) == "2026-12-b"


def latest(day):
    return meta_report.latest_due_period(day).slug


def test_period_slug_round_trip_and_validation():
    assert Period.from_slug("2026-09-b").label() == "Sep 16–30, 2026"
    assert Period(2026, 1, "a").previous().slug == "2025-12-b"
    for bad in ("2026-13-a", "2026-09-c", "nope", ""):
        with pytest.raises(ValueError):
            Period.from_slug(bad)


# ---------------------------------------------------------------- ranked numbers

def test_ranked_games_stay_in_period_and_ranked_only(match_db):
    add_game(match_db, "2026-09-02", ("Sparkmage", "Air"), ("Geomancer", "Earth"))
    add_game(match_db, "2026-09-20", ("Sparkmage", "Air"), ("Geomancer", "Earth"))
    add_game(match_db, "2026-09-03", ("Sparkmage", "Air"), ("Geomancer", "Earth"), match_type="casual")
    games = meta_report.ranked_games("2026-09-01", "2026-09-15", match_db)
    assert [(g["winner"], g["loser"], g["day"]) for g in games] == [
        (("Sparkmage", "Air"), ("Geomancer", "Earth"), "2026-09-02")]
    assert games[0]["winnerCards"] == frozenset({"Air card"})


def test_archetype_stats_tiers_and_minimums():
    games = (
        [{"winner": ("A", "Fire"), "loser": ("B", "Water")}] * 30
        + [{"winner": ("B", "Water"), "loser": ("C", "Earth")}] * 12
        + [{"winner": ("D", "Air"), "loser": None}] * 3  # under the minimum
    )
    stats = meta_report.archetype_stats(games)
    names = [a["avatar"] for a in stats["archetypes"]]
    assert names[0] == "A" and "D" not in names
    top = stats["archetypes"][0]
    assert top["tier"] == "S" and top["winRate"] == 100.0
    assert stats["rankedGames"] == 45


def test_matchups_are_avatar_against_avatar():
    games = [{"winner": ("A", "Fire"), "loser": ("B", "Water")}] * 6 + \
            [{"winner": ("A", "Air"), "loser": ("B", "Earth")}] * 3 + \
            [{"winner": ("B", "Water"), "loser": ("A", "Fire")}] * 6
    grid = meta_report.matchup_grid(games)
    a = [x["avatar"] for x in grid["archetypes"]].index("A")
    b = 1 - a
    assert grid["cells"][a][a] is None
    assert grid["cells"][a][b] == {"games": 15, "winRate": 60.0}
    few = meta_report.matchup_grid(games[:6])
    assert few["cells"][a][b]["winRate"] is None


def test_deck_type_matchups_show_what_a_deck_loses_to():
    games = ([{"winner": ("B", "Water"), "loser": ("A", "Fire")}] * 8
             + [{"winner": ("A", "Fire"), "loser": ("B", "Water")}] * 4
             + [{"winner": ("A", "Fire"), "loser": ("C", "Air / Earth")}] * 9
             + [{"winner": ("C", "Air / Earth"), "loser": ("A", "Fire")}] * 1
             + [{"winner": ("D", "Fire"), "loser": ("A", "Fire")}] * 30)  # mirrors
    dt = meta_report.deck_type_matchups(games, min_deck_games=20)
    keys = [o["key"] for o in dt["options"]]
    assert keys[0] == "Fire" and "any:Fire" in keys and dt["options"][0]["label"] == "Mono Fire"
    mono = dt["picks"]["Fire|"]
    # Fire vs Fire is a mirror for "Mono Fire, any Avatar", so only the 22 other games count.
    assert mono["games"] == 22 and mono["winRate"] == 59.1
    assert [r["elements"] for r in mono["deckType"]] == ["Water", "Air / Earth"]
    assert mono["deckType"][0] == {"elements": "Water", "games": 12, "winRate": 33.3}
    assert mono["avatar"][0]["avatar"] == "B"
    # With an Avatar picked, the other Avatar's Fire decks are opponents, not mirrors.
    a_fire = dt["picks"]["Fire|A"]
    assert a_fire["games"] == 52
    assert {"avatar": "D", "elements": "Fire", "games": 30, "winRate": 0.0} in a_fire["both"]
    assert {"avatar": "A", "games": 52} in dt["options"][0]["avatars"]
    # Water only has 12 games: under the minimum, so it isn't offered.
    assert "Water" not in keys


def test_deck_type_matchups_any_element_and_minimums():
    games = ([{"winner": ("A", "Air / Water"), "loser": ("B", "Earth")}] * 12
             + [{"winner": ("C", "Water"), "loser": ("B", "Earth")}] * 9)
    dt = meta_report.deck_type_matchups(games, min_deck_games=20)
    water = dt["picks"]["any:Water|"]
    assert water["games"] == 21 and water["winRate"] == 100.0
    assert water["deckType"] == [{"elements": "Earth", "games": 21, "winRate": 100.0}]
    # C's 9 games are under the 10-game row minimum.
    assert [r["avatar"] for r in water["avatar"]] == ["B"]
    assert water["both"] == [{"avatar": "B", "elements": "Earth", "games": 21, "winRate": 100.0}]
    assert [r["avatar"] for r in dt["picks"]["Earth|"]["both"]] == ["A"]


def test_old_reports_get_deck_types_from_saved_games(match_db, repo, no_events):
    db = match_db
    for _ in range(25):
        add_game(db, "2026-09-05", ("A", "Fire"), ("B", "Water"))
    payload = {"ranked": {"archetypes": [], "minArchetypeGames": 20}}
    repo.save_build("2026-09-a", "2026-09-01", "2026-09-15", payload, [])
    report = meta_report.with_deck_types(repo.get("2026-09-a"), repo, db_path=str(db))
    assert report["payload"]["ranked"]["deckTypes"]["picks"]["Fire|"]["winRate"] == 100.0
    saved = repo.get("2026-09-a")["payload"]["ranked"]["deckTypes"]
    assert saved["picks"]["Water|"]["deckType"][0] == {"elements": "Fire", "games": 25, "winRate": 0.0}


def test_tier_moves_against_previous_period():
    current = [{"avatar": "A", "elements": "Fire", "tier": "S"}, {"avatar": "B", "elements": "Water", "tier": "C"}]
    previous = [{"avatar": "A", "elements": "Fire", "tier": "B"}]
    meta_report._with_moves(current, previous)
    assert current[0]["move"] == 2 and current[1]["move"] == "new"


# ---------------------------------------------------------------- PSO cards

def rate(games, wr):
    return {"playerGames": games, "matches": games, "wins": None, "winRate": wr}


def cards_body(rows, released="2026-09-15"):
    return {"dataAvailable": True, "releasedThrough": released, "totalGames": 500,
            "cards": [{"cardKey": k, "cardName": k.title(), "deckShare": s, "played": rate(g, wr)}
                      for k, s, g, wr in rows]}


def test_card_section_movers_and_sleeper():
    now = cards_body([("bolt", 0.40, 300, 0.55), ("trolls", 0.10, 120, 0.48), ("pixies", 0.05, 80, 0.62)])
    before = cards_body([("bolt", 0.30, 200, 0.52), ("trolls", 0.20, 150, 0.50), ("pixies", 0.05, 60, 0.60)])
    section = meta_report.card_section(now, before, [], "2026-09-15")
    assert section["rising"][0]["name"] == "Bolt" and section["rising"][0]["change"] == 10.0
    assert section["falling"][0]["name"] == "Trolls"
    assert section["sleeper"]["name"] == "Pixies"


def test_card_section_without_earlier_period_shows_top_cards():
    now = cards_body([("bolt", 0.40, 300, 0.55), ("pixies", 0.05, 80, 0.62), ("rare", 0.01, 5, 0.9)])
    section = meta_report.card_section(now, None, [], "2026-09-15")
    assert section["mode"] == "top"
    assert [c["name"] for c in section["rising"]][:2] == ["Bolt", "Pixies"]
    assert [c["name"] for c in section["falling"]] == ["Pixies", "Bolt"]


def test_card_section_with_no_rows_is_unavailable():
    assert meta_report.card_section(cards_body([]), None, [], "2026-09-15")["available"] is False


def test_card_section_waits_for_release():
    body = cards_body([("bolt", 0.4, 300, 0.55)], released="2026-09-10")
    assert meta_report.card_section(body, None, [], "2026-09-15")["available"] is False
    assert meta_report.card_section(None, None, [], "2026-09-15") == {"available": False}


# ---------------------------------------------------------------- build + publish

def test_build_never_includes_ranked_player_names(match_db, repo, no_events):
    for _ in range(25):
        add_game(match_db, "2026-09-05", ("Sparkmage", "Air"), ("Geomancer", "Earth"))
    report = meta_report.build(Period(2026, 9, "a"), repo, db_path=match_db, pso=lambda f, t: None)
    assert report["status"] == "draft"
    assert "secret" not in json.dumps(report)
    assert report["story"][0]["headline"].startswith("Sparkmage is the deck to beat")


def test_rebuild_keeps_edited_story(match_db, repo, no_events):
    period = Period(2026, 9, "a")
    meta_report.build(period, repo, db_path=match_db, pso=lambda f, t: None)
    repo.update_story(period.slug, [{"headline": "Edited", "detail": ""}])
    report = meta_report.build(period, repo, db_path=match_db, pso=lambda f, t: None)
    assert report["story"] == [{"headline": "Edited", "detail": ""}]


def test_publish_announces_once(match_db, repo, no_events, monkeypatch):
    calls = {"discord": 0, "banner": 0}
    monkeypatch.setattr(meta_report, "post_to_discord", lambda r: calls.__setitem__("discord", calls["discord"] + 1) or True)
    monkeypatch.setattr(meta_report, "create_banner", lambda r: calls.__setitem__("banner", calls["banner"] + 1))
    sub = repo.add_subscriber("fan@example.com")
    repo.confirm(sub["token"])
    period = Period(2026, 9, "a")
    meta_report.build(period, repo, db_path=match_db, pso=lambda f, t: None)
    report = meta_report.publish(period.slug, "admin", repo=repo)
    assert report["status"] == "published" and report["discordPostedAt"] and report["bannerCreatedAt"]
    assert repo.email_counts(report["id"]) == {"pending": 1}
    meta_report.deliver(repo.get(period.slug), repo)
    assert calls == {"discord": 1, "banner": 1}
    assert repo.queue_report_emails(report["id"]) == 0


def test_quiet_publish_sends_nothing(match_db, repo, no_events, monkeypatch):
    monkeypatch.setattr(meta_report, "post_to_discord", lambda r: pytest.fail("posted"))
    period = Period(2026, 8, "b")
    meta_report.build(period, repo, db_path=match_db, pso=lambda f, t: None)
    report = meta_report.publish(period.slug, "admin", announce=False, repo=repo)
    assert report["status"] == "published" and not report["discordPostedAt"]
    assert repo.undelivered() == []


def test_failed_discord_post_is_retried(match_db, repo, no_events, monkeypatch):
    monkeypatch.setattr(meta_report, "create_banner", lambda r: None)
    monkeypatch.setattr(meta_report, "post_to_discord", lambda r: False)
    period = Period(2026, 9, "a")
    meta_report.build(period, repo, db_path=match_db, pso=lambda f, t: None)
    meta_report.publish(period.slug, "admin", repo=repo)
    assert [r["slug"] for r in repo.undelivered()] == [period.slug]


def test_auto_publish_waits_for_pso_then_publishes(repo, monkeypatch):
    built = []
    monkeypatch.setattr(meta_report, "build", lambda p, r: built.append(p.slug) or r.save_build(
        p.slug, p.start.isoformat(), p.end.isoformat(), {}, []))
    monkeypatch.setattr(meta_report, "deliver", lambda r, repo=None: {})
    assert meta_report.auto_publish_due(date(2026, 10, 1), repo, pso_ready=lambda p: False) is None
    assert built == []
    report = meta_report.auto_publish_due(date(2026, 10, 1), repo, pso_ready=lambda p: True)
    assert report["status"] == "published" and report["publishedBy"] == "auto"
    # Already made: nothing more happens.
    assert meta_report.auto_publish_due(date(2026, 10, 2), repo, pso_ready=lambda p: True) is None


def test_auto_publish_gives_up_waiting_and_skips_stale_periods(repo, monkeypatch):
    monkeypatch.setattr(meta_report, "build", lambda p, r: r.save_build(
        p.slug, p.start.isoformat(), p.end.isoformat(), {}, []))
    monkeypatch.setattr(meta_report, "deliver", lambda r, repo=None: {})
    # Eleven days past Oct 1: too late to announce on its own.
    assert meta_report.auto_publish_due(date(2026, 10, 12), repo, pso_ready=lambda p: True) is None
    # Four days after Oct 15 with no PSO data: publish anyway.
    report = meta_report.auto_publish_due(date(2026, 10, 19), repo, pso_ready=lambda p: False)
    assert report["slug"] == "2026-09-b"


def test_auto_publish_releases_all_of_october_on_nov_1(repo, monkeypatch):
    built, announced = [], []
    monkeypatch.setattr(meta_report, "build", lambda p, r: built.append(p.slug) or r.save_build(
        p.slug, p.start.isoformat(), p.end.isoformat(), {}, []))
    monkeypatch.setattr(meta_report, "deliver", lambda r, repo=None: announced.append(r["slug"]) or {})
    assert meta_report.auto_publish_due(date(2026, 10, 31), repo, pso_ready=lambda p: True) is None
    report = meta_report.auto_publish_due(date(2026, 11, 1), repo, pso_ready=lambda p: True)
    assert report["slug"] == "2026-10-b"
    assert built == ["2026-10-a", "2026-10-b"] and announced == built
    assert meta_report.auto_publish_due(date(2026, 11, 2), repo, pso_ready=lambda p: True) is None
    # Next batch: Nov 1-14 on Nov 15.
    assert meta_report.auto_publish_due(date(2026, 11, 15), repo, pso_ready=lambda p: True)["slug"] == "2026-11-a"


def test_auto_publish_keeps_order_while_waiting_for_pso(repo, monkeypatch):
    monkeypatch.setattr(meta_report, "build", lambda p, r: r.save_build(
        p.slug, p.start.isoformat(), p.end.isoformat(), {}, []))
    monkeypatch.setattr(meta_report, "deliver", lambda r, repo=None: {})
    # PSO has Oct 1-14 but not Oct 15-31 yet: publish the first half only.
    report = meta_report.auto_publish_due(date(2026, 11, 1), repo,
                                          pso_ready=lambda p: p.slug == "2026-10-a")
    assert report["slug"] == "2026-10-a" and repo.get("2026-10-b") is None


# ---------------------------------------------------------------- subscribers

def test_subscriber_confirm_and_unsubscribe(repo):
    sub = repo.add_subscriber("Fan@Example.com")
    assert sub["confirmed_at"] is None
    repo.confirm(sub["token"])
    assert repo.subscriber_counts()["active"] == 1
    repo.unsubscribe(sub["token"])
    assert repo.subscriber_counts() == {"active": 0, "unconfirmed": 0, "unsubscribed": 1}
    again = repo.add_subscriber("fan@example.com")
    assert again["token"] != sub["token"] and again["confirmed_at"] is None


def test_report_email_has_unsubscribe_link(repo):
    report = {"slug": "2026-09-a", "story": [{"headline": "Big news", "detail": "Details."}],
              "payload": {"period": {"label": "Sep 1–15, 2026"}}}
    subject, text, html = meta_report.report_email(report, "tok123")
    assert "Sep 1–15" in subject
    assert "unsubscribe=tok123" in text and "unsubscribe=tok123" in html


# ---------------------------------------------------------------- routes

@pytest.fixture()
def api_repo(tmp_path, monkeypatch):
    path = tmp_path / "meta_reports.db"
    monkeypatch.setattr("repositories.meta_reports.META_REPORTS_DB_PATH", path)
    return MetaReportRepository(path)


def test_public_routes_hide_drafts(client, api_repo):
    api_repo.save_build("2026-09-a", "2026-09-01", "2026-09-15",
                        {"period": {"label": "Sep 1–15, 2026"}, "cards": {"available": True, "index": {"x": [1, 2]}}}, [])
    assert client.get("/api/meta-reports/2026-09-a").status_code == 404
    assert client.get("/api/meta-reports").get_json()["reports"] == []
    api_repo.publish("2026-09-a", "admin", announce=False)
    body = client.get("/api/meta-reports/2026-09-a").get_json()
    assert body["slug"] == "2026-09-a" and "index" not in body["cards"]
    assert client.get("/api/meta-reports").get_json()["reports"][0]["label"] == "Sep 1–15, 2026"


def test_map_history_published_only_oldest_first(client, api_repo):
    def arch(avatar, share, wr):
        return {"avatar": avatar, "elements": "", "games": 40, "wins": 20, "winRate": wr,
                "share": share, "score": 1.0, "tier": "B"}
    for slug, frm, thru, rows in (
        ("2026-10-a", "2026-10-01", "2026-10-14", [arch("Druid", 5.0, 48.0)]),
        ("2026-10-b", "2026-10-15", "2026-10-31", [arch("Druid", 6.0, 52.0)]),
        ("2026-11-a", "2026-11-01", "2026-11-14", [arch("Druid", 7.0, 55.0), arch("Witch", 3.0, 45.0)]),
    ):
        api_repo.save_build(slug, frm, thru, {"ranked": {"archetypes": rows}}, [])
    api_repo.publish("2026-10-a", "admin", announce=False)
    api_repo.publish("2026-11-a", "admin", announce=False)
    assert client.get("/api/meta-reports/2026-10-b/map-history").status_code == 404
    body = client.get("/api/meta-reports/2026-11-a/map-history").get_json()
    assert [r["slug"] for r in body["reports"]] == ["2026-10-a", "2026-11-a"]  # draft skipped
    assert body["reports"][1]["archetypes"][0] == {"avatar": "Druid", "share": 7.0, "winRate": 55.0,
                                                   "games": 40, "tier": "B"}
    # An older report only sees itself and what came before it.
    assert [r["slug"] for r in client.get("/api/meta-reports/2026-10-a/map-history").get_json()["reports"]] == ["2026-10-a"]


def test_admin_routes_need_admin(client, user_session, api_repo):
    assert user_session.get("/api/meta-reports/admin").status_code == 403
    assert user_session.post("/api/meta-reports/admin/build", json={"period": "2026-09-a"}).status_code == 403


def test_admin_can_edit_story(admin_session, api_repo):
    api_repo.save_build("2026-09-a", "2026-09-01", "2026-09-15", {}, [])
    res = admin_session.put("/api/meta-reports/admin/2026-09-a/story",
                            json={"story": [{"headline": " New take ", "detail": "x"}, {"headline": ""}]})
    assert res.get_json()["story"] == [{"headline": "New take", "detail": "x"}]
    listing = admin_session.get("/api/meta-reports/admin").get_json()
    assert listing["reports"][0]["slug"] == "2026-09-a" and len(listing["periods"]) == 12


def test_admin_cannot_build_future_period(admin_session, api_repo):
    res = admin_session.post("/api/meta-reports/admin/build", json={"period": "2099-01-a"})
    assert res.status_code == 400


def test_subscribe_validates_and_sends_confirmation(client, api_repo, monkeypatch):
    sent = []
    monkeypatch.setattr(meta_report, "email_configured", lambda: True)
    monkeypatch.setattr(meta_report, "send_confirmation", lambda sub: sent.append(sub["email"]) or True)
    assert client.post("/api/meta-reports/subscribe", json={"email": "nope"}).status_code == 400
    res = client.post("/api/meta-reports/subscribe", json={"email": "fan@example.com"})
    assert res.get_json() == {"status": "confirm_sent"} and sent == ["fan@example.com"]
    token = api_repo.add_subscriber("fan@example.com")["token"]
    assert client.post("/api/meta-reports/email/confirm", json={"token": token}).get_json() == {"status": "subscribed"}
    assert client.post("/api/meta-reports/email/unsubscribe", json={"token": token}).get_json() == {"status": "unsubscribed"}
    assert client.post("/api/meta-reports/email/confirm", json={"token": "x" * 20}).status_code == 404


def test_tournament_section_picks_deck_from_climbing_archetype(monkeypatch):
    class FakeEvents:
        def get_all_events(self):
            return [
                {"folder": "cup", "name": "Cup", "event_date": "2026-09-10", "player_count": 20,
                 "rating": 3, "winner_username": "Ann", "winner_avatar": "Sparkmage"},
                {"folder": "old", "name": "Old", "event_date": "2026-08-01", "player_count": 9},
            ]

        def get_event_decks(self, folder):
            return {"top8_decks": [
                {"player": "Ann", "avatar": "Sparkmage", "deck_id": "spark123", "elements": ["Fire", "Air"]},
                {"player": "Bo", "avatar": "Geomancer", "deck_id": "geo12345", "elements": ["Earth"]},
            ]}

    monkeypatch.setattr("repositories.events.EventRepository", FakeEvents)
    arch = [{"avatar": "Sparkmage", "elements": "Air / Fire", "tier": "A", "move": 0},
            {"avatar": "Geomancer", "elements": "Earth", "tier": "B", "move": 2}]
    section = meta_report.tournament_section("2026-09-01", "2026-09-15", arch)
    assert [e["name"] for e in section["events"]] == ["Cup"]
    assert section["events"][0]["winnerElements"] == "Air / Fire"
    assert section["deckToTry"]["deckId"] == "geo12345" and section["deckToTry"]["placement"] == 2


def test_og_preview_shows_headline_to_link_bots(client, api_repo):
    api_repo.save_build("2026-09-a", "2026-09-01", "2026-09-15", {},
                        [{"headline": "Sparkmage is the deck to beat.", "detail": ""}])
    api_repo.publish("2026-09-a", "admin", announce=False)
    res = client.get("/meta-report/2026-09-a", headers={"User-Agent": "Discordbot/2.0"})
    html = res.get_data(as_text=True)
    assert "Meta Report: Sep 1–15, 2026" in html and "Sparkmage is the deck to beat." in html
    latest = client.get("/meta-report", headers={"User-Agent": "Discordbot/2.0"}).get_data(as_text=True)
    assert "/meta-report/2026-09-a" in latest


def test_fragmented_meta_keeps_tiers_small():
    games = []
    for i in range(30):
        games += [{"winner": (f"Av{i}", "Fire"), "loser": (f"Av{(i + 1) % 30}", "Fire")}] * (20 + i)
    stats = meta_report.archetype_stats(games)
    tiers = [a["tier"] for a in stats["archetypes"]]
    assert tiers.count("S") <= 4 and tiers.count("A") <= 8


def test_tiny_archetypes_are_left_out():
    games = [{"winner": ("Big", "Fire"), "loser": ("Big2", "Water")}] * 200 + \
            [{"winner": ("Tiny", "Air"), "loser": None}] * 15
    names = [a["avatar"] for a in meta_report.archetype_stats(games)["archetypes"]]
    assert "Tiny" not in names and "Big" in names


def test_tiers_group_by_avatar_only():
    games = [{"winner": ("Imposter", "Air / Water"), "loser": ("Druid", "Air / Water")}] * 15 + \
            [{"winner": ("Imposter", "Air / Earth"), "loser": ("Druid", "Water")}] * 15
    rows = meta_report.archetype_stats(games)["archetypes"]
    assert [(a["avatar"], a["elements"], a["games"]) for a in rows] == [("Imposter", "", 30), ("Druid", "", 30)]


def test_best_win_rate_and_sleeper_skip_losing_cards():
    now = cards_body([("toolbox", 0.71, 40, 0.469), ("grapple", 0.56, 25, 0.56), ("odd", 0.04, 22, 0.45)])
    section = meta_report.card_section(now, None, [], "2026-09-15")
    assert [c["name"] for c in section["falling"]] == ["Grapple"]
    assert section["sleeper"] is None


def test_movers_use_saved_previous_report_when_pso_has_no_earlier_data(match_db, repo, no_events):
    before = cards_body([("bolt", 0.30, 100, 0.55), ("trolls", 0.20, 80, 0.50)])
    meta_report.build(Period(2026, 8, "b"), repo, db_path=match_db, pso=lambda f, t: before)
    now = cards_body([("bolt", 0.40, 100, 0.56), ("trolls", 0.10, 80, 0.48)])
    report = meta_report.build(Period(2026, 9, "a"), repo, db_path=match_db,
                               pso=lambda f, t: now if f == "2026-09-01" else None)
    cards = report["payload"]["cards"]
    assert cards["mode"] == "movers"
    assert [c["name"] for c in cards["rising"]] == ["Bolt"]
    assert [c["name"] for c in cards["falling"]] == ["Trolls"]
    assert cards["rising"][0]["trend"] == [55.0, 56.0]


def _full_card(key, share, played, unplayed, opening):
    return {"cardKey": key, "cardName": key.title(), "deckShare": share,
            "played": rate(*played), "inDeckUnplayed": rate(*unplayed), "openingHand": rate(*opening)}


def test_spotlights_pick_changer_trap_and_opener():
    body = {"dataAvailable": True, "releasedThrough": "2026-09-15", "cards": [
        _full_card("bolt", 0.40, (100, 0.60), (50, 0.45), (40, 0.52)),
        _full_card("toolbox", 0.70, (100, 0.46), (60, 0.55), (50, 0.50)),
        _full_card("pixies", 0.05, (30, 0.58), (25, 0.55), (22, 0.66)),
        _full_card("wolves", 0.08, (30, 0.57), (25, 0.50), (10, 0.70)),
    ]}
    section = meta_report.card_section(body, None, [], "2026-09-15")
    tiles = {t["kind"]: t["name"] for t in section["spotlights"]}
    assert tiles == {"changer": "Bolt", "trap": "Toolbox", "opener": "Pixies"}
    assert [c["name"] for c in section["staples"]] == ["Toolbox", "Bolt", "Wolves", "Pixies"]

    last = [{"payload": {"cards": section}}]
    again = meta_report.card_section(body, None, last, "2026-09-15")
    assert {t["kind"]: t["name"] for t in again["spotlights"]} == {"changer": "Wolves"}


def _g(w, l, minutes=None, first=None, wcards=(), lcards=(), wcost=None, lcost=None, day="2026-09-02"):
    return {"winner": w, "loser": l, "day": day, "minutes": minutes, "winnerFirst": first,
            "winnerCards": frozenset(wcards), "loserCards": frozenset(lcards),
            "winnerCost": wcost, "loserCost": lcost}


NEC, DRU, ELF = ("Necromancer", "Fire"), ("Druid", "Earth / Water"), ("Elf", "Air")


def test_counter_pick_explains_itself():
    games = []
    # Druid beats Necromancer 8-4, fast, on a lower curve, with Sinkhole in its winning decks.
    games += [_g(DRU, NEC, 15, True, {"Sinkhole", "Bear"}, {"Skeleton"}, 2.5, 3.5) for _ in range(6)]
    games += [_g(DRU, NEC, 16, False, {"Sinkhole", "Bear"}, {"Skeleton"}, 2.5, 3.5) for _ in range(6)]
    games += [_g(NEC, DRU, 25, True, {"Skeleton"}, {"Bear"}, 3.5, 2.5) for _ in range(4)]
    # Necromancer beats everyone else, in long games; other Druid decks rarely run Sinkhole.
    games += [_g(NEC, ELF, 30, None) for _ in range(30)]
    games += [_g(DRU, ELF, 20, None, {"Bear"}) for _ in range(20)]
    archetypes = [{"avatar": "Necromancer", "tier": "S"}, {"avatar": "Druid", "tier": "A"}]
    [pick] = meta_report.counter_picks(games, archetypes)
    assert (pick["target"], pick["counter"], pick["games"], pick["winRate"]) == ("Necromancer", "Druid", 16, 75.0)
    assert pick["targetElsewhere"] == 100.0
    text = " | ".join(pick["signals"])
    assert "Faster games: 16 min vs 30" in text
    assert "Lower curve: 2.5 average cost vs 3.5" in text
    assert "Mostly Earth / Water Druid" in text
    assert "ran Sinkhole" in text
    assert pick["why"].startswith("Druid wins it fast")


def test_counter_pick_needs_enough_games():
    games = [_g(DRU, NEC) for _ in range(5)] + [_g(NEC, ELF) for _ in range(30)]
    assert meta_report.counter_picks(games, [{"avatar": "Necromancer", "tier": "S"}]) == []


def test_admin_note_replaces_auto_why(repo):
    report = {"slug": "2026-09-a", "from": "2026-09-01", "through": "2026-09-15", "publishedAt": None,
              "story": [], "notes": {"counters": {"Necromancer": "Water removal answers the graveyard."}},
              "payload": {"ranked": {"counters": [{"target": "Necromancer", "why": "auto"}]}}}
    pick = meta_report.public_report(report)["ranked"]["counters"][0]
    assert pick["why"] == "Water removal answers the graveyard." and pick["whyBy"] == "team"


def test_element_trend_is_daily():
    games = [_g(DRU, NEC, day="2026-09-01"), _g(ELF, NEC, day="2026-09-03")]
    trend = meta_report.element_trend(games, [_g(NEC, NEC)], Period(2026, 9, "a"))
    assert len(trend["days"]) == 15 and trend["days"][0] == "2026-09-01"
    assert trend["series"]["Water"][:3] == [50.0, None, 0.0]
    assert trend["share"]["Fire"] == 50.0 and trend["change"]["Fire"] == -50.0


def test_tournament_vs_ladder():
    games = [_g(NEC, DRU) for _ in range(50)]
    top8 = ["Elf"] * 4 + ["Druid"] * 4
    result = meta_report.tournament_vs_ladder(games, top8)
    assert [x["avatar"] for x in result["tournament"]] == ["Elf"]
    assert [x["avatar"] for x in result["ladder"]] == ["Necromancer"]
    assert meta_report.tournament_vs_ladder(games, top8[:5]) == {"available": False}


def test_publish_dms_opted_in_players_once(match_db, repo, no_events, monkeypatch):
    sent = []
    monkeypatch.setattr(meta_report, "post_to_discord", lambda r: True)
    monkeypatch.setattr(meta_report, "create_banner", lambda r: None)
    monkeypatch.setattr(meta_report, "send_dms", lambda r, ids: sent.append(list(ids)) or True)
    repo.set_dm("111", True)
    repo.set_dm("222", True)
    repo.set_dm("222", False)
    period = Period(2026, 9, "a")
    meta_report.build(period, repo, db_path=match_db, pso=lambda f, t: None)
    report = meta_report.publish(period.slug, "admin", repo=repo)
    assert sent == [["111"]] and report["dmsSentAt"]
    meta_report.deliver(repo.get(period.slug), repo)
    assert sent == [["111"]]


def test_dm_toggle_needs_a_discord_login(client, api_repo):
    assert client.get("/api/meta-reports/dm").status_code == 401
    with client.session_transaction() as sess:
        sess["user_id"] = "google_123"
    assert client.get("/api/meta-reports/dm").get_json() == {"canDm": False, "subscribed": False}
    assert client.put("/api/meta-reports/dm", json={"on": True}).status_code == 400
    with client.session_transaction() as sess:
        sess["user_id"] = 123456789
    assert client.put("/api/meta-reports/dm", json={"on": True}).get_json() == {"canDm": True, "subscribed": True}
    assert client.get("/api/meta-reports/dm").get_json()["subscribed"] is True
    assert client.put("/api/meta-reports/dm", json={"on": False}).get_json()["subscribed"] is False


def test_report_today_rolls_over_at_0001_utc():
    from datetime import datetime, timezone
    utc = timezone.utc
    assert meta_report.report_today(datetime(2026, 10, 15, 0, 0, 59, tzinfo=utc)) == date(2026, 10, 14)
    assert meta_report.report_today(datetime(2026, 10, 15, 0, 1, tzinfo=utc)) == date(2026, 10, 15)
    # Not due until 00:01 UTC on publish day.
    assert latest(meta_report.report_today(datetime(2026, 10, 14, 23, 30, tzinfo=utc))) == "2026-09-a"
    assert latest(meta_report.report_today(datetime(2026, 10, 15, 0, 5, tzinfo=utc))) == "2026-09-b"


def test_match_days_are_utc():
    from datetime import datetime, timezone
    assert meta_report._utc_day("2026-09-30T23:30:00+00:00") == "2026-09-30"
    assert meta_report._utc_day("2026-09-30T22:30:00-04:00") == "2026-10-01"
    naive = "2026-09-30 22:30:00"
    expected = datetime.fromisoformat(naive).astimezone(timezone.utc).date().isoformat()
    assert meta_report._utc_day(naive) == expected
    assert meta_report._utc_day("garbage-ish") == "garbage-is"


# ---------------------------------------------------------------- home slide art

def _art_dir(tmp_path, monkeypatch, *files):
    from services import spotlight
    folder = tmp_path / "avatars"
    folder.mkdir()
    for name in files:
        (folder / name).write_bytes(b"x")
    monkeypatch.setattr(spotlight, "AVATAR_IMAGES_DIR", folder)


def _report_with_top(avatar):
    archetypes = [{"avatar": avatar, "tier": "S"}, {"avatar": "Sparkmage", "tier": "A"}] if avatar else []
    return {"slug": "2026-11-a", "payload": {"ranked": {"archetypes": archetypes}}}


def test_banner_image_uses_deck_to_beat(tmp_path, monkeypatch):
    _art_dir(tmp_path, monkeypatch, "Imposter.png", "Sparkmage.png")
    assert meta_report.deck_to_beat(_report_with_top("Imposter")) == "Imposter"
    assert meta_report.banner_image(_report_with_top("Imposter")) == "/avatar-images/Imposter.png"


def test_banner_image_none_without_art_or_avatar(tmp_path, monkeypatch):
    _art_dir(tmp_path, monkeypatch, "Sparkmage.png")
    assert meta_report.banner_image(_report_with_top("Templar")) is None
    assert meta_report.banner_image(_report_with_top(None)) is None
    assert meta_report.banner_image(None) is None


def test_fill_banner_art_only_touches_meta_slides_without_images(tmp_path, monkeypatch):
    _art_dir(tmp_path, monkeypatch, "Imposter.png")

    class Repo:
        def get(self, slug):
            return _report_with_top("Imposter") if slug == "2026-11-a" else None

    banners = [
        {"link": "/meta-report/2026-11-a", "images": []},
        {"link": "/meta-report/2026-11-a", "images": ["/custom.png"]},
        {"link": "/store", "images": []},
        {"link": "/meta-report/missing", "images": []},
    ]
    meta_report.fill_banner_art(banners, repo=Repo())
    assert [b["images"] for b in banners] == [["/avatar-images/Imposter.png"], ["/custom.png"], [], []]


# ---------------------------------------------------------------- top players view

def _season_db(match_db):
    """season_match_records in the live layout (avatar columns included)."""
    from migrations import add_avatar_elo_mode
    from services import glicko2_season as g2
    add_avatar_elo_mode.migrate(match_db_path=match_db, elo_db_path=match_db)
    conn = sqlite3.connect(str(match_db))
    g2.create_season_match_table(conn)
    conn.commit()
    return conn


def _season_game(conn, ts, winner, loser, w_avatar, l_avatar, w_elo, l_elo, w_n=10, l_n=10):
    conn.execute(
        """INSERT INTO season_match_records (match_id, timestamp, winner_id, losser_id,
               winner_display_name, losser_display_name, json_deck_data_winner, json_deck_data_loser,
               match_type, event_id, rating_system, winner_avatar, loser_avatar,
               winner_avatar_elo_after, loser_avatar_elo_after, winner_avatar_games, loser_avatar_games)
           VALUES (?, ?, ?, ?, 'secret winner', 'secret loser', ?, ?, 'ranked', 9, 'glicko2', ?, ?, ?, ?, ?, ?)""",
        (uuid.uuid4().hex, ts, winner, loser, deck(w_avatar, "Fire"), deck(l_avatar, "Water"),
         w_avatar, l_avatar, w_elo, l_elo, w_n, l_n),
    )


@pytest.fixture()
def top_season(match_db):
    """Nov 15-30: 12 Necromancer players (n1 lowest .. n12 highest) play 4 games each
    against 6 Sorcerer players; 3 Druid players play a few games; one Necromancer
    plays an unsettled newcomer."""
    conn = _season_db(match_db)
    for i in range(1, 13):
        for k in range(4):
            s = f"s{(i + k) % 6 + 1}"
            ts = f"2026-11-{16 + k}T12:00:00"
            if k % 2:
                _season_game(conn, ts, f"n{i}", s, "Necromancer", "Sorcerer", 1500 + 10 * i, 1450)
            else:
                _season_game(conn, ts, s, f"n{i}", "Sorcerer", "Necromancer", 1460, 1500 + 10 * i)
    for i in range(1, 4):
        for k in range(15):
            _season_game(conn, f"2026-11-2{k % 9}T09:00:00", f"d{i}", f"s{k % 6 + 1}", "Druid", "Sorcerer", 1700, 1450)
    _season_game(conn, "2026-11-25T09:00:00", "n12", "rookie", "Necromancer", "Sorcerer", 1630, 1400, 11, 3)
    # After the period: n1 shoots up, but the report uses the standings the period ended with.
    _season_game(conn, "2026-12-03T09:00:00", "n1", "s1", "Necromancer", "Sorcerer", 2000, 1400, 11, 11)
    conn.commit()
    conn.close()
    return match_db


def test_top_players_view_uses_each_avatars_top_ten(top_season):
    period = Period(2026, 11, "b")
    games = meta_report.ranked_games("2026-11-15", "2026-11-30", top_season)
    top = meta_report.top_ranked_section(games, [], period, top_season)
    rows = {r["avatar"]: r for r in top["ranked"]["archetypes"]}
    assert top["available"] is True
    # n1 and n2 are 11th and 12th: their 8 games drop out.
    assert rows["Necromancer"]["players"] == 10
    assert rows["Necromancer"]["games"] == 41  # 10 players x 4 + n12 against the newcomer
    # Six settled Sorcerer players, all top; the unsettled newcomer doesn't count.
    assert rows["Sorcerer"]["players"] == 6
    # Only 3 Druid players: hidden however many games they play.
    assert "Druid" not in rows
    assert top["definition"] == {"perAvatar": 10, "minGames": 8, "minPlayers": 5, "minAvatarGames": 40}


def test_top_players_matchups_need_two_top_players(top_season):
    games = meta_report.ranked_games("2026-11-15", "2026-11-30", top_season)
    top = meta_report.top_ranked_section(games, [], Period(2026, 11, "b"), top_season)
    m = top["ranked"]["matchups"]
    i, j = (next(k for k, a in enumerate(m["archetypes"]) if a["avatar"] == name)
            for name in ("Necromancer", "Sorcerer"))
    assert m["cells"][i][j]["games"] == 40  # n12 vs the newcomer and n1/n2 games left out


def test_top_players_view_is_saved_with_the_build_and_names_nobody(top_season, repo, no_events):
    report = meta_report.build(Period(2026, 11, "b"), repo, db_path=top_season, pso=lambda f, t: None)
    text = json.dumps(report)
    assert report["payload"]["top"]["available"] is True
    assert "secret" not in text and '"n12"' not in text and "rookie" not in text
    assert "Fire card" not in json.dumps(report["payload"]["top"])


def test_old_reports_get_top_players_view_once(top_season, repo, no_events):
    meta_report.build(Period(2026, 11, "b"), repo, db_path=top_season, pso=lambda f, t: None)
    report = repo.get("2026-11-b")
    report["payload"].pop("top")
    repo.update_payload("2026-11-b", report["payload"])
    report = meta_report.with_top_players(repo.get("2026-11-b"), repo, db_path=top_season)
    assert report["payload"]["top"]["available"] is True
    assert repo.get("2026-11-b")["payload"]["top"]["available"] is True


def test_no_avatar_ladder_means_no_top_players_view(match_db):
    for _ in range(25):
        add_game(match_db, "2026-09-05", ("Sparkmage", "Air"), ("Geomancer", "Earth"))
    games = meta_report.ranked_games("2026-09-01", "2026-09-15", match_db)
    top = meta_report.top_ranked_section(games, [], Period(2026, 9, "a"), match_db)
    assert top["available"] is False and top["ranked"]["archetypes"] == []


def test_map_history_top_view_uses_saved_top_totals(client, api_repo):
    def arch(avatar, wr):
        return {"avatar": avatar, "elements": "", "games": 40, "wins": 20, "winRate": wr,
                "share": 5.0, "score": 1.0, "tier": "B"}
    api_repo.save_build("2026-11-a", "2026-11-01", "2026-11-14",
                        {"ranked": {"archetypes": [arch("Druid", 50.0)]}, "top": {"available": False}}, [])
    api_repo.save_build("2026-11-b", "2026-11-15", "2026-11-30",
                        {"ranked": {"archetypes": [arch("Druid", 51.0)]},
                         "top": {"available": True, "ranked": {"archetypes": [arch("Druid", 61.0)]}}}, [])
    api_repo.publish("2026-11-a", "admin", announce=False)
    api_repo.publish("2026-11-b", "admin", announce=False)
    everyone = client.get("/api/meta-reports/2026-11-b/map-history").get_json()["reports"]
    top = client.get("/api/meta-reports/2026-11-b/map-history?view=top").get_json()["reports"]
    assert [r["slug"] for r in everyone] == ["2026-11-a", "2026-11-b"]
    assert [r["slug"] for r in top] == ["2026-11-b"]  # no top view for Nov 1-14
    assert top[0]["archetypes"][0]["winRate"] == 61.0


# ---------------------------------------------------------------- evenly matched view

def _even_game(conn, ts, w_avatar, l_avatar, w_before, l_before, w_n=10, l_n=10, winner="p1", loser="p2"):
    conn.execute(
        """INSERT INTO season_match_records (match_id, timestamp, winner_id, losser_id,
               winner_display_name, losser_display_name, json_deck_data_winner, json_deck_data_loser,
               match_type, event_id, rating_system, winner_avatar, loser_avatar,
               winner_avatar_before, loser_avatar_before, winner_avatar_games, loser_avatar_games)
           VALUES (?, ?, ?, ?, 'secret winner', 'secret loser', ?, ?, 'ranked', 9, 'glicko2', ?, ?, ?, ?, ?, ?)""",
        (uuid.uuid4().hex, ts, winner, loser, deck(w_avatar, "Fire"), deck(l_avatar, "Water"),
         w_avatar, l_avatar, w_before, l_before, w_n, l_n),
    )


@pytest.fixture()
def even_season(match_db):
    """Nov 15-30. Necromancer vs Sorcerer: 50 evenly matched games split 25-25
    (ratings 1500 and 1600, exactly 100 apart), plus 40 Necromancer wins over
    players rated 101+ below. Druid vs Sorcerer: 44 even games, Druid wins 30.
    Two even-looking games where one side is still provisional."""
    conn = _season_db(match_db)
    for k in range(25):
        _even_game(conn, f"2026-11-{16 + k % 10}T12:00:00", "Necromancer", "Sorcerer", 1500, 1600)
        _even_game(conn, f"2026-11-{16 + k % 10}T13:00:00", "Sorcerer", "Necromancer", 1600, 1500)
    for k in range(40):
        _even_game(conn, f"2026-11-{16 + k % 10}T14:00:00", "Necromancer", "Sorcerer", 1700, 1599)
    for k in range(44):
        if k < 30:
            _even_game(conn, f"2026-11-{16 + k % 10}T15:00:00", "Druid", "Sorcerer", 1610, 1650)
        else:
            _even_game(conn, f"2026-11-{16 + k % 10}T15:00:00", "Sorcerer", "Druid", 1650, 1610)
    _even_game(conn, "2026-11-20T16:00:00", "Druid", "Sorcerer", 1600, 1600, w_n=3)
    _even_game(conn, "2026-11-20T17:00:00", "Druid", "Sorcerer", 1600, 1600, l_n=2)
    conn.commit()
    conn.close()
    return match_db


def test_evenly_matched_view_keeps_games_within_100_points(even_season, tmp_path):
    games = meta_report.ranked_games("2026-11-15", "2026-11-30", even_season)
    even = meta_report.even_ranked_section(games, [], Period(2026, 11, "b"), tmp_path / "none.db")
    rows = {r["avatar"]: r for r in even["ranked"]["archetypes"]}
    assert even["available"] is True
    assert even["ranked"]["evenGames"] == 50 + 44  # the 101-point gaps and provisional games are out
    assert even["ranked"]["allGames"] == 50 + 40 + 44 + 2
    assert (rows["Necromancer"]["games"], rows["Necromancer"]["wins"]) == (50, 25)
    assert (rows["Druid"]["games"], rows["Druid"]["wins"]) == (44, 30)
    assert rows["Sorcerer"]["games"] == 94
    assert even["definition"] == {"gap": 100, "minAvatarGames": 40}


def test_evenly_matched_view_is_saved_with_the_build_and_names_nobody(even_season, repo, no_events):
    report = meta_report.build(Period(2026, 11, "b"), repo, db_path=even_season, pso=lambda f, t: None)
    assert report["payload"]["even"]["available"] is True
    text = json.dumps(report["payload"]["even"])
    assert "secret" not in text and '"p1"' not in text and "Fire card" not in text
    # The All players view still counts every game.
    rows = {r["avatar"]: r for r in report["payload"]["ranked"]["archetypes"]}
    assert rows["Necromancer"]["games"] == 90


def test_old_reports_get_evenly_matched_view_once(even_season, repo, no_events):
    meta_report.build(Period(2026, 11, "b"), repo, db_path=even_season, pso=lambda f, t: None)
    report = repo.get("2026-11-b")
    report["payload"].pop("even")
    repo.update_payload("2026-11-b", report["payload"])
    report = meta_report.with_even_matches(repo.get("2026-11-b"), repo, db_path=even_season)
    assert report["payload"]["even"]["available"] is True
    assert repo.get("2026-11-b")["payload"]["even"]["available"] is True


def test_map_history_even_view_uses_saved_even_totals(client, api_repo):
    def arch(avatar, wr):
        return {"avatar": avatar, "elements": "", "games": 40, "wins": 20, "winRate": wr,
                "share": 5.0, "score": 1.0, "tier": "B"}
    api_repo.save_build("2026-11-a", "2026-11-01", "2026-11-14",
                        {"ranked": {"archetypes": [arch("Druid", 50.0)]}, "even": {"available": False}}, [])
    api_repo.save_build("2026-11-b", "2026-11-15", "2026-11-30",
                        {"ranked": {"archetypes": [arch("Druid", 51.0)]},
                         "even": {"available": True, "ranked": {"archetypes": [arch("Druid", 47.0)]}}}, [])
    api_repo.publish("2026-11-a", "admin", announce=False)
    api_repo.publish("2026-11-b", "admin", announce=False)
    even = client.get("/api/meta-reports/2026-11-b/map-history?view=even").get_json()["reports"]
    assert [r["slug"] for r in even] == ["2026-11-b"]
    assert even[0]["archetypes"][0]["winRate"] == 47.0


def test_ranked_games_count_competitive_unranked_but_not_casual(match_db):
    """Competitive Unranked plays by Ranked rules: it feeds the Meta Report data."""
    add_game(match_db, "2026-09-02", ("Sparkmage", "Air"), ("Geomancer", "Earth"))
    add_game(match_db, "2026-09-03", ("Seer", "Water"), ("Witch", "Fire"), match_type="unranked")
    add_game(match_db, "2026-09-04", ("Druid", "Earth"), ("Witch", "Fire"), match_type="testing")
    games = meta_report.ranked_games("2026-09-01", "2026-09-15", match_db)
    assert sorted(g["winner"][0] for g in games) == ["Seer", "Sparkmage"]


# ---------------------------------------------------------------- Limited tab

LIMITED_ARCHIVE_DDL = """CREATE TABLE limited_match_records_archive (
    archive_id INTEGER PRIMARY KEY AUTOINCREMENT, event_id INTEGER NOT NULL, original_match_id INTEGER,
    reporter_id INTEGER, winner_id INTEGER, winner_display_name TEXT, loser_id INTEGER,
    loser_display_name TEXT, did_win BOOLEAN, timestamp TEXT, first_player TEXT, match_time INTEGER,
    curiosa_url_winner TEXT, curiosa_url_loser TEXT, match_comment TEXT, json_deck_data_winner TEXT,
    json_deck_data_loser TEXT, winner_elo_change INTEGER, loser_elo_change INTEGER,
    winner_went_first TEXT, loser_went_first TEXT, winner_run_id INTEGER, loser_run_id INTEGER,
    archived_at TEXT)"""


def limited_deck(avatar, elements, cards=()):
    spellbook = [{"name": f"{e} card", "quantity": 15, "elements": e} for e in elements]
    spellbook += [{"name": c, "quantity": 1, "elements": elements[0]} for c in cards]
    return json.dumps({"avatar": [{"name": avatar}], "spellbook": spellbook})


@pytest.fixture()
def limited_db(match_db, monkeypatch):
    """match_records.db with the real Limited tables (same DDL the site and bot use)."""
    import webapp_config
    from repositories import limited_repo

    monkeypatch.setattr(webapp_config, "MATCH_RECORDS_DB_PATH", match_db)
    monkeypatch.setattr(webapp_config, "ELO_DB_PATH", match_db.parent / "elo.db")
    limited_repo.create_limited_tables()
    conn = sqlite3.connect(str(match_db))
    conn.execute(LIMITED_ARCHIVE_DDL)
    conn.commit()
    conn.close()
    return match_db


def add_limited(db, day, winner, loser, w_id=1, l_id=2, first=("y", "n"), minutes=30,
                table="limited_match_records", runs=(None, None)):
    conn = sqlite3.connect(str(db))
    extra_cols, extra_vals = ("", ()) if table == "limited_match_records" else (", event_id", (7,))
    conn.execute(
        f"""INSERT INTO {table} (timestamp, winner_id, winner_display_name, loser_id, loser_display_name,
               json_deck_data_winner, json_deck_data_loser, match_time, winner_went_first, loser_went_first,
               winner_run_id, loser_run_id{extra_cols})
            VALUES (?, ?, 'secret winner', ?, 'secret loser', ?, ?, ?, ?, ?, ?, ?{', ?' * len(extra_vals)})""",
        (f"{day}T12:00:00", w_id, l_id, winner, loser, minutes, first[0], first[1], runs[0], runs[1], *extra_vals),
    )
    conn.commit()
    conn.close()


def test_limited_tab_groups_by_colours_and_names_nobody(limited_db):
    fire_water = limited_deck("Spellslinger", ["Fire", "Water"], ["Lightning Bolt"])
    earth = limited_deck("Spellslinger", ["Earth"], ["Wall of Stone"])
    for i in range(6):
        add_limited(limited_db, "2026-12-03", fire_water, earth, w_id=10 + i, l_id=20 + i)
    for _ in range(3):
        add_limited(limited_db, "2026-12-04", earth, fire_water, first=("n", "n"))
    # An archived season's game counts too.
    add_limited(limited_db, "2026-12-05", fire_water, earth, table="limited_match_records_archive")
    # Out of period.
    add_limited(limited_db, "2026-11-20", earth, fire_water)

    lim = meta_report.limited_payload(Period(2026, 12, "a"), limited_db)
    assert lim["available"] is True
    assert lim["summary"]["games"] == 10
    assert lim["summary"]["firstGames"] == 7          # "n"/"n" admin reports don't count
    assert lim["summary"]["firstWinRate"] == 100.0
    rows = {r["avatar"]: r for r in lim["ranked"]["archetypes"]}
    assert set(rows) == {"Fire / Water", "Mono Earth"}
    assert rows["Fire / Water"]["games"] == 10 and rows["Fire / Water"]["winRate"] == 70.0
    assert rows["Mono Earth"]["elements"] == "Earth"
    assert lim["avatars"][0]["avatar"] == "Spellslinger" and lim["avatars"][0]["games"] == 20
    cell = lim["ranked"]["matchups"]["cells"][0][1]
    assert cell["games"] == 10
    most = {c["name"] for c in lim["cards"]["mostPlayed"]}
    assert "Lightning Bolt" in most
    assert lim["cards"]["bestWinRate"][0]["name"] in ("Fire card", "Water card", "Lightning Bolt")
    assert "secret" not in json.dumps(lim)


def test_limited_uses_run_deck_when_match_saved_none(limited_db):
    conn = sqlite3.connect(str(limited_db))
    conn.execute("""INSERT INTO limited_arena_runs (run_id, user_id, user_display_name, deck_url, json_deck_data, created_at)
                    VALUES (5, 1, 'x', 'u', ?, '2026-12-01')""", (limited_deck("Spellslinger", ["Air"]),))
    conn.commit()
    conn.close()
    for _ in range(8):
        add_limited(limited_db, "2026-12-03", "{}", limited_deck("Spellslinger", ["Fire"]), runs=(5, None))
    lim = meta_report.limited_payload(Period(2026, 12, "a"), limited_db)
    assert {r["avatar"] for r in lim["ranked"]["archetypes"]} == {"Mono Air", "Mono Fire"}


def test_no_limited_games_means_no_limited_tab(limited_db):
    lim = meta_report.limited_payload(Period(2026, 12, "a"), limited_db)
    assert lim["available"] is False


def test_limited_tab_saved_with_build_and_backfilled_once(limited_db, repo, no_events):
    d = limited_deck("Spellslinger", ["Fire"])
    for _ in range(8):
        add_limited(limited_db, "2026-12-03", d, limited_deck("Spellslinger", ["Water"]))
    report = meta_report.build(Period(2026, 12, "a"), repo, db_path=limited_db, pso=lambda f, t: None)
    assert report["payload"]["limited"]["available"] is True
    report["payload"].pop("limited")
    repo.update_payload("2026-12-a", report["payload"])
    report = meta_report.with_limited(repo.get("2026-12-a"), repo, db_path=limited_db)
    assert report["payload"]["limited"]["summary"]["games"] == 8
    assert repo.get("2026-12-a")["payload"]["limited"]["available"] is True


def test_limited_all_time_has_avatar_tiers_and_format_filter(limited_db):
    conn = sqlite3.connect(str(limited_db))
    conn.execute("ALTER TABLE limited_match_records ADD COLUMN format TEXT")
    conn.commit()
    conn.close()
    fire = limited_deck("Sorcerer", ["Fire"])
    water = limited_deck("Spellslinger", ["Water"])
    for day in ("2026-10-03", "2026-11-20", "2026-12-03"):
        for _ in range(4):
            add_limited(limited_db, day, fire, water)
    conn = sqlite3.connect(str(limited_db))
    conn.execute("UPDATE limited_match_records SET format = 'cube' WHERE timestamp LIKE '2026-10%'")
    conn.execute("UPDATE limited_match_records SET format = 'Gothic' WHERE timestamp NOT LIKE '2026-10%'")
    conn.commit()
    conn.close()
    today = date(2026, 12, 15)  # Dec 1-14 is out; nothing later counts
    add_limited(limited_db, "2026-12-15", water, fire)

    alltime = meta_report.limited_stats("all", None, limited_db, today=today)
    assert alltime["summary"]["games"] == 12
    assert {f["format"]: f["games"] for f in alltime["formats"]} == {"Gothic": 8, "Cube (Gothic)": 4}
    assert "elementTrend" not in alltime["ranked"]
    assert all("move" not in r for r in alltime["ranked"]["archetypes"])
    tiers = {r["avatar"]: r for r in alltime["avatarRanked"]["archetypes"]}
    assert tiers["Sorcerer"]["winRate"] == 100.0 and tiers["Spellslinger"]["games"] == 12

    gothic = meta_report.limited_stats("all", "gothic", limited_db, today=today)
    assert gothic["summary"]["games"] == 8 and gothic["format"] == "Gothic"

    period = meta_report.limited_stats("2026-12-a", None, limited_db, today=today)
    assert period["summary"]["games"] == 4 and period["ranked"]["elementTrend"]
    with pytest.raises(ValueError):
        meta_report.limited_stats("2026-12-b", None, limited_db, today=today)


def test_limited_endpoint(client, monkeypatch):
    monkeypatch.setattr(meta_report, "cached_limited_stats",
                        lambda r, f: {"range": r, "format": f, "summary": {"games": 0}})
    assert client.get("/api/meta-reports/limited").get_json()["range"] == "all"
    assert client.get("/api/meta-reports/limited?range=2026-12-a&format=Cube").get_json()["format"] == "Cube"
    assert client.get("/api/meta-reports/limited?range=nope").status_code == 400


GOTHIC_CARDS = ['Aaj-kegon Ghost Crabs', 'Abaddon Succubus', 'Abyssal Assault', 'Accursed Desert',
                'Accursed Tower', 'Accusation', 'Acid Rain', 'Active Volcano', 'Aethermoeba', 'Aino',
                'Alabaster Box', 'Algae Bloom']
BETA_CARDS = ['Blood Ravens', 'Candlemas Monks', 'Cloud Spirit', 'Daperyll Vampire', 'Dead of Night Demon',
              'East-West Dragon', 'Grim Reaper', 'Gyre Hippogriffs', 'Haast Eagle', 'Highland Clansmen',
              'Highland Falconer', 'Highland Princess']
AL_CARDS = ['13 Treasures of Britain', "A Midsummer Night's Dream", 'Amulet of Niniane', 'Annual Fair',
            'Arcane Barrage', 'Arc Lightning']


def test_deck_format_reads_the_set_from_the_cards():
    assert meta_report.deck_format(GOTHIC_CARDS) == "Gothic"
    # Alpha/Beta cards are in both: the newer set wins.
    assert meta_report.deck_format(BETA_CARDS) == "Beta"
    assert meta_report.deck_format(GOTHIC_CARDS[:6] + AL_CARDS) == "Cube"
    assert meta_report.deck_format(GOTHIC_CARDS[:5]) is None  # too few known cards
    assert meta_report.game_format("Gothic", "Gothic") == "Gothic"
    assert meta_report.game_format("Gothic", None) == "Gothic"
    assert meta_report.game_format("Gothic", "Cube") == "Cube"
    assert meta_report.game_format("Gothic", "Beta") == "Cube"


@pytest.fixture()
def no_season_formats(monkeypatch):
    """Every game reads its format from the cards (no season format set)."""
    monkeypatch.setattr(meta_report, "LIMITED_SEASON_FORMATS", [("2000-01-02T00:00:00", None)])


def test_limited_games_get_a_format_from_their_decks(limited_db, no_season_formats):
    gothic = limited_deck("Sorcerer", ["Fire"], GOTHIC_CARDS)
    cube = limited_deck("Sorcerer", ["Water"], GOTHIC_CARDS[:6] + AL_CARDS)
    for _ in range(3):
        add_limited(limited_db, "2026-12-03", gothic, gothic)
    add_limited(limited_db, "2026-12-03", gothic, cube)
    add_limited(limited_db, "2026-12-03", "{}", "{}")
    stats = meta_report.limited_stats("all", None, limited_db, today=date(2026, 12, 15))
    assert {f["format"]: f["games"] for f in stats["formats"]} == {"Gothic": 3, "Cube (Gothic)": 1, "Unknown": 1}
    assert meta_report.limited_stats("all", "Gothic", limited_db, today=date(2026, 12, 15))["summary"]["games"] == 3


def test_cube_splits_by_the_main_set_out_on_the_game_day(monkeypatch):
    monkeypatch.setitem(meta_report._card_sets_cache, "at", 1e18)
    monkeypatch.setitem(meta_report._card_sets_cache, "sets", {})
    monkeypatch.setitem(meta_report._card_sets_cache, "order", {})
    monkeypatch.setitem(meta_report._card_sets_cache, "eras", [
        ("2024-10-04", "Arthurian Legends"), ("2025-12-05", "Gothic"), ("2027-03-01", "Baldassare's Travels")])
    assert meta_report.cube_label("2025-06-01") == "Cube (Arthurian Legends)"
    assert meta_report.cube_label("2026-12-17") == "Cube (Gothic)"
    assert meta_report.cube_label("2027-03-01") == "Cube (Baldassare's Travels)"
    assert meta_report.cube_label("2020-01-01") == "Cube"


def test_cube_eras_skip_small_sets(limited_db):
    meta_report._card_sets_cache["sets"] = None
    try:
        eras = [name for _, name in (meta_report._card_sets() and meta_report._card_sets_cache["eras"])]
    finally:
        meta_report._card_sets_cache["sets"] = None
    assert "Gothic" in eras and "Beta" in eras
    assert "Dragonlord" not in eras  # 13 cards


def test_limited_deck_without_an_avatar_is_spellslinger(limited_db):
    no_avatar = json.dumps({"avatar": [], "spellbook": [{"name": "Fire card", "quantity": 20, "elements": "Fire"}]})
    for _ in range(8):
        add_limited(limited_db, "2026-12-03", no_avatar, limited_deck("Sorcerer", ["Water"]))
    games = meta_report.limited_games("2026-12-01", "2026-12-14", limited_db)
    assert {g["winnerAvatar"] for g in games} == {"Spellslinger"}
    # No deck at all stays unknown.
    add_limited(limited_db, "2026-12-04", "{}", "{}")
    games = meta_report.limited_games("2026-12-04", "2026-12-04", limited_db)
    assert games[0]["winnerAvatar"] is None


PSO_CALLBACKS_DDL = """CREATE TABLE IF NOT EXISTS sorcery_online_match_callbacks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, pairing_id INTEGER NOT NULL,
    queue_type TEXT NOT NULL, outcome TEXT NOT NULL, reporter_id INTEGER, winner_id INTEGER,
    loser_id INTEGER, match_id TEXT, played_cards TEXT, raw_players TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"""


def add_pso_report(db, created, played, w_id=1, l_id=2, queue="limited"):
    conn = sqlite3.connect(str(db))
    conn.execute(PSO_CALLBACKS_DDL)
    conn.execute(
        """INSERT INTO sorcery_online_match_callbacks (guild_id, pairing_id, queue_type, outcome,
               winner_id, loser_id, played_cards, created_at) VALUES (1, 1, ?, 'decided', ?, ?, ?, ?)""",
        (queue, w_id, l_id, json.dumps(played), created))
    conn.commit()
    conn.close()


def test_games_with_no_deck_get_their_format_from_cards_pso_saw_played(limited_db, no_season_formats):
    add_limited(limited_db, "2026-12-03", "{}", "{}")
    add_pso_report(limited_db, "2026-12-03 12:10:00", {"1": GOTHIC_CARDS, "2": GOTHIC_CARDS[2:]})
    add_limited(limited_db, "2026-12-04", "{}", "{}", w_id=3, l_id=4)
    add_pso_report(limited_db, "2026-12-04 12:05:00", {"3": GOTHIC_CARDS[:5] + AL_CARDS,
                                                       "4": GOTHIC_CARDS}, w_id=3, l_id=4)
    # A report for the same players days away, or from another queue, isn't used.
    add_limited(limited_db, "2026-12-08", "{}", "{}", w_id=5, l_id=6)
    add_pso_report(limited_db, "2026-12-01 12:00:00", {"5": GOTHIC_CARDS, "6": GOTHIC_CARDS}, w_id=5, l_id=6)
    add_pso_report(limited_db, "2026-12-08 12:00:00", {"5": GOTHIC_CARDS, "6": GOTHIC_CARDS},
                   w_id=5, l_id=6, queue="ranked")
    games = {g["winnerId"]: g["format"] for g in meta_report.limited_games("2026-12-01", "2026-12-14", limited_db)}
    assert games == {1: "Gothic", 3: "Cube (Gothic)", 5: None}


def test_season_dates_decide_the_format(limited_db):
    gothic_cards = limited_deck("Sorcerer", ["Fire"], GOTHIC_CARDS)
    add_limited(limited_db, "2026-07-01", gothic_cards, gothic_cards)   # before seasons were recorded
    add_limited(limited_db, "2026-09-01", "{}", "{}")                   # first cube season
    add_limited(limited_db, "2026-11-15", "{}", "{}")                   # between seasons, Gothic
    add_limited(limited_db, "2026-12-03", gothic_cards, gothic_cards)   # cube season wins over cards
    days = {g["day"]: g["format"] for g in meta_report.limited_games("2026-06-01", "2026-12-14", limited_db)}
    assert days == {"2026-07-01": None, "2026-09-01": "Frogimago's Cube (Gothic)",
                    "2026-11-15": "Gothic", "2026-12-03": "Frogimago's Cube (Gothic)"}


def test_a_new_season_uses_the_format_saved_when_it_started(limited_db):
    elo = sqlite3.connect(str(limited_db.parent / "elo.db"))
    elo.execute("CREATE TABLE IF NOT EXISTS limited_events (event_id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "event_name TEXT NOT NULL, start_date TEXT NOT NULL, end_date TEXT, is_active INTEGER, format TEXT)")
    elo.execute("INSERT INTO limited_events (event_name, start_date, is_active, format) "
                "VALUES ('BT launch', '2027-03-01T18:00:00', 1, 'Frogimago''s Cube')")
    elo.execute("INSERT INTO limited_events (event_name, start_date, is_active, format) "
                "VALUES ('No format', '2027-04-01T18:00:00', 1, NULL)")
    elo.commit()
    elo.close()
    add_limited(limited_db, "2027-03-05", "{}", "{}")
    add_limited(limited_db, "2027-04-05", "{}", "{}")
    days = {g["day"]: g["format"] for g in meta_report.limited_games("2027-03-01", "2027-04-30", limited_db)}
    # No BT cards in the test catalog yet, so the era is still Gothic here.
    assert days == {"2027-03-05": "Frogimago's Cube (Gothic)", "2027-04-05": None}


def test_a_format_pso_reports_beats_season_dates(limited_db):
    add_limited(limited_db, "2026-12-03", "{}", "{}")
    add_pso_report(limited_db, "2026-12-03 12:05:00", {})
    conn = sqlite3.connect(str(limited_db))
    conn.execute("ALTER TABLE sorcery_online_match_callbacks ADD COLUMN format TEXT")
    conn.execute("UPDATE sorcery_online_match_callbacks SET format = 'Gothic'")
    conn.commit()
    conn.close()
    add_limited(limited_db, "2026-12-04", "{}", "{}", w_id=3, l_id=4)
    add_pso_report(limited_db, "2026-12-04 12:05:00", {}, w_id=3, l_id=4)
    conn = sqlite3.connect(str(limited_db))
    conn.execute("UPDATE sorcery_online_match_callbacks SET format = 'Frogimago''s Cube' WHERE winner_id = 3")
    conn.commit()
    conn.close()
    games = {g["winnerId"]: g["format"] for g in meta_report.limited_games("2026-12-01", "2026-12-14", limited_db)}
    assert games == {1: "Gothic", 3: "Frogimago's Cube (Gothic)"}


def test_limited_tab_can_show_one_season(limited_db):
    elo = sqlite3.connect(str(limited_db.parent / "elo.db"))
    elo.execute("INSERT INTO limited_events (event_name, start_date, end_date, is_active) VALUES "
                "('<Gothic>', '2026-09-28T01:52:00', '2026-11-13T18:00:00', 0)")
    elo.commit()
    elo.close()
    deck = limited_deck("Sorcerer", ["Fire"], GOTHIC_CARDS)
    add_limited(limited_db, "2026-05-02", deck, deck, table="limited_match_records_archive")  # older season
    add_limited(limited_db, "2026-09-01", deck, deck)   # first cube season
    add_limited(limited_db, "2026-10-01", deck, deck)   # Gothic season
    add_limited(limited_db, "2026-10-02", deck, deck)
    add_limited(limited_db, "2026-11-15", deck, deck)   # between seasons
    add_limited(limited_db, "2026-12-03", deck, deck)   # current cube season
    today = date(2026, 12, 15)
    stats = meta_report.limited_stats("all", None, limited_db, today=today)
    labels = [s["label"] for s in stats["seasons"]]
    assert labels == ["Frogimago's Cube (since Nov 20)", "Between seasons (Nov 13 – Nov 20)",
                      "Gothic (Sep 28 – Nov 13)", "Frogimago's Cube (Aug 22 – Sep 28)",
                      "Earlier season (May 2 – Aug 22)"]
    keys = [s["key"] for s in stats["seasons"]]
    gothic = meta_report.limited_stats(keys[2], None, limited_db, today=today)
    assert gothic["summary"]["games"] == 2 and gothic["label"] == "Gothic (Sep 28 – Nov 13)"
    assert meta_report.limited_stats(keys[1], None, limited_db, today=today)["summary"]["games"] == 1
    assert meta_report.limited_stats(keys[4], None, limited_db, today=today)["summary"]["games"] == 1
    assert meta_report.limited_stats(keys[0], None, limited_db, today=today)["summary"]["games"] == 1


def test_limited_endpoint_takes_a_season(client, monkeypatch):
    monkeypatch.setattr(meta_report, "cached_limited_stats", lambda r, f: {"range": r})
    assert client.get("/api/meta-reports/limited?range=season-2026-09-28").get_json()["range"] == "season-2026-09-28"
    assert client.get("/api/meta-reports/limited?range=season-2026-11-13-gap").status_code == 200
    assert client.get("/api/meta-reports/limited?range=season-x").status_code == 400
