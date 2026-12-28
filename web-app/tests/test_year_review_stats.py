"""Admin Year in Review Stats: counts of opens, shares and notice closes, no names."""

import json
import time

from services import year_review, year_review_stats
from tests.test_year_review import _login, _win, clock, tables  # noqa: F401  (fixtures)


def test_opens_count_once_a_day_and_events_are_allowed_list_only(app):
    t = time.time()
    assert year_review_stats.log_event("100", 2026, "open", now=t) is True
    assert year_review_stats.log_event("100", 2026, "open", now=t + 60) is False
    assert year_review_stats.log_event("100", 2026, "share", now=t) is True
    assert year_review_stats.log_event("100", 2026, "share", now=t + 1) is True  # every share counts
    assert year_review_stats.log_event("100", 2026, "steal_data") is False


def test_summary_counts_players_shares_and_notice(app):
    t = time.time()
    year_review._save("100", 2026, {"x": 1})
    year_review._save("200", 2026, {"x": 1})
    year_review._save("__community_cards__2026", 2026, {"cards": {}})  # not a player
    year_review_stats.log_event("100", 2026, "open", now=t)
    year_review_stats.log_event("300", 2026, "open", now=t)
    year_review_stats.log_event("100", 2026, "share", now=t)
    year_review_stats.log_event("200", 2026, "download", now=t)
    year_review_stats.log_event("200", 2026, "preview", now=t)
    year_review_stats.log_event("300", 2026, "notice_click", now=t)
    year_review.dismiss("200", 2026)
    # Admin testing is left out by default
    year_review_stats.log_event("admin_user_1", 2026, "open", now=t)
    year_review_stats.log_event("admin_user_1", 2026, "share", now=t)

    s = year_review_stats.summary(2026, admins=["admin_user_1"])
    assert s["players_opened"] == 3
    assert s["shares"] == 2 and s["sharers"] == 2
    acts = {a["key"]: a for a in s["share_actions"]}
    assert acts["share"]["count"] == 1 and acts["download"]["count"] == 1 and acts["preview"]["count"] == 1
    assert s["notice"] == {"dismissed": 1, "clicks": 1, "click_players": 1}
    assert sum(d["players"] for d in s["daily"]) >= 3
    assert "100" not in json.dumps(s)  # counts only, no player ids

    with_admins = year_review_stats.summary(2026, include_admins=True, admins=["admin_user_1"])
    assert with_admins["players_opened"] == 4 and with_admins["shares"] == 3


def test_opening_the_review_logs_an_open(client, tables, clock):  # noqa: F811
    _win(tables, "season_match_records", "2026-03-01 10:00:00", "200")
    _login(client, "100")
    assert client.get("/api/me/year-review").status_code == 200
    assert client.get("/api/me/year-review").status_code == 200
    s = year_review_stats.summary(2026, admins=[])
    assert s["players_opened"] == 1
    assert sum(d["players"] for d in s["daily"]) == 1


def test_track_endpoint(client, tables, clock):  # noqa: F811
    assert client.post("/api/me/year-review/track", json={"kind": "share"}).status_code == 401
    _login(client, "100")
    assert client.post("/api/me/year-review/track", json={"kind": "nope"}).status_code == 400
    assert client.post("/api/me/year-review/track", json={"kind": "share", "year": 2026}).get_json() == {"ok": True}
    # A year the player can't open isn't counted
    assert client.post("/api/me/year-review/track", json={"kind": "share", "year": 2020}).get_json() == {"ok": False}
    assert year_review_stats.summary(2026, admins=[])["shares"] == 1


def test_admin_stats_endpoint_is_admin_only(client, tables, clock):  # noqa: F811
    _login(client, "100")
    assert client.get("/api/admin/year-review-stats").status_code in (401, 403)
    _login(client, "admin_user_1")
    body = client.get("/api/admin/year-review-stats?year=2026&admins=1").get_json()
    assert body["year"] == 2026 and body["include_admins"] is True
    assert 2026 in body["years"]
    assert client.get("/api/admin/year-review-stats?year=abc").status_code == 400
