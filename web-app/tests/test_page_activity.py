"""Page activity: time on page, exits, next pages and click heat map data."""

import pytest

from repositories.page_activity import LEFT_SITE, PageActivityRepository
from services import page_activity

BROWSER = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/120"}
URL = "/api/analytics/page-visit"


def _visit(vid, page="/store", **extra):
    return {"visit_id": vid, "sid": "sess-1", "page": page, "device": "desktop",
            "seconds": 40, "scroll_pct": 50, **extra}


def _login(client, uid):
    with client.session_transaction() as sess:
        sess["user_id"] = uid
        sess["username"] = "Someone"


def test_clean_drops_private_pages_and_typed_values():
    assert page_activity.clean(_visit("visit-0001", page="/admin/views")) is None
    assert page_activity.clean(_visit("visit-0001", page="/store/checkout")) is None
    assert page_activity.clean(_visit("visit-0001", page="https://evil.example/x")) is None
    assert page_activity.clean(_visit("bad id")) is None
    assert page_activity.clean({**_visit("visit-0001"), "device": "fridge"}) is None
    visit, clicks = page_activity.clean({**_visit("visit-0001", page="/store?storefront=coaching"),
                                         "seconds": 10**9, "clicks": [
                                             {"x": 20, "vw": 1366, "y": 300, "h": 2000, "label": "Book   coaching"},
                                             {"x": 900, "vw": 1366, "y": 1, "h": 1},  # off the window
                                             {"x": -400, "vw": 1366, "y": 5, "h": 900},  # nothing clickable
                                         ]})
    assert visit["page"] == "/store?storefront=coaching"
    assert visit["seconds"] == page_activity.MAX_SECONDS
    assert [c["label"] for c in clicks] == ["Book coaching", "(not a link or button)"]
    # Other query strings aren't part of the page name
    assert page_activity.clean(_visit("visit-0001", page="/store?coach=7")) is None
    assert page_activity.clean_page("/cards/") == "/cards"


def test_visit_updates_in_place_and_records_exit_or_next_page(client):
    for body in (
        # Tab hidden: counts as leaving the site for now
        {**_visit("visit-0001", seconds=20, left_site=True), "clicks": [{"x": 50, "vw": 1366, "y": 100, "h": 1000, "label": "Tokens"}]},
        # Came back and went on to another page: no longer an exit
        {**_visit("visit-0001", seconds=45, scroll_pct=80, next_page="/coaching"),
         "clicks": [{"x": -40, "vw": 1366, "y": 400, "h": 1000, "label": "Tokens"}]},
        _visit("visit-0002", seconds=5, scroll_pct=10, left_site=True),
        {**_visit("visit-0003", seconds=200, scroll_pct=100), "device": "phone"},
    ):
        assert client.post(URL, json=body, headers=BROWSER).status_code == 204
    # Bots are ignored
    client.post(URL, json=_visit("visit-0009"), headers={"User-Agent": "Googlebot/2.1"})

    repo = PageActivityRepository()
    d = repo.page_detail("/store", days=7)
    assert d["visits"] == 3
    assert d["median_seconds"] == 45 and d["avg_seconds"] == round((45 + 5 + 200) / 3)
    assert d["left_site_pct"] == 33
    assert {n["page"]: n["visits"] for n in d["next_pages"]} == {"/coaching": 1, LEFT_SITE: 1}
    assert d["top_clicked"] == [{"label": "Tokens", "clicks": 2}]
    assert sorted(d["points"]) == [[-40, 400], [50, 100]]
    assert [b["visits"] for b in d["time_buckets"]] == [1, 0, 1, 0, 1, 0]
    assert repo.page_detail("/store", days=7, device="phone")["visits"] == 1

    pages = repo.pages(7)
    assert pages[0]["page"] == "/store" and pages[0]["visits"] == 3 and pages[0]["clicks"] == 2


def test_dead_clicks_are_counted_with_or_without_a_hint(client):
    labels = ["Tokens", "", '(not a link or button) text "Druid 1848"']
    client.post(URL, headers=BROWSER, json={**_visit("visit-0001"), "clicks": [
        {"x": 1, "vw": 1366, "y": 10, "h": 1000, "label": label} for label in labels]})
    d = PageActivityRepository().page_detail("/store", days=7)
    assert (d["total_clicks"], d["dead_clicks"]) == (3, 2)
    assert labels[2] in [t["label"] for t in d["top_clicked"]]


def test_admin_endpoints(client):
    client.post(URL, json=_visit("visit-0001"), headers=BROWSER)
    _login(client, "regular_user_1")
    assert client.get("/api/admin/page-activity").status_code in (401, 403)
    _login(client, "admin_user_1")
    pages = client.get("/api/admin/page-activity?days=7").get_json()
    assert pages["pages"][0]["page"] == "/store"
    detail = client.get("/api/admin/page-activity/page?page=/store&days=7&device=desktop").get_json()
    assert detail["visits"] == 1
    assert client.get("/api/admin/page-activity/page?page=nope").status_code == 400


def test_prune_drops_old_rows():
    repo = PageActivityRepository()
    repo.record({"visit_id": "visit-old1", "page": "/x", "device": "desktop", "seconds": 1,
                 "scroll_pct": 0}, [{"x": 1, "vw": 1000, "y": 1, "doc_h": 10, "label": "a"}])
    conn = repo._connect()
    conn.execute("UPDATE page_visits SET day = '2020-01-01'")
    conn.execute("UPDATE page_clicks SET day = '2020-01-01'")
    conn.commit()
    conn.close()
    repo.prune()
    assert repo.pages(0) == []
