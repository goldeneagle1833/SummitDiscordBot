"""View counts for articles and deck rec pages, and the admin View Counts page."""

import pytest

import webapp_config
from repositories.articles import ArticleRepository
from repositories.item_views import ItemViewsRepository
from repositories.profile_views import ProfileViewsRepository

BROWSER = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/120"}
URL = "/api/admin/view-counts"
BODY = "## Guide\n\n" + "Play your sites early and keep pressure on the opponent. " * 4


@pytest.fixture()
def articles(tmp_path, monkeypatch):
    monkeypatch.setattr(webapp_config, "ARTICLES_DB_PATH", tmp_path / "articles.db")
    monkeypatch.setattr(webapp_config, "ARTICLE_UPLOADS_DIR", tmp_path / "uploads")
    monkeypatch.setattr(webapp_config, "ARTICLE_REVIEWER_IDS", ["111111111111111111"])
    return ArticleRepository()


@pytest.fixture(autouse=True)
def no_seeds(monkeypatch):
    import routes.api.deck_recommendations as dr
    monkeypatch.setattr(dr, "_load_seeds", lambda: (None, []))


def _login(client, uid, name="Someone"):
    with client.session_transaction() as sess:
        sess["user_id"] = uid
        sess["username"] = name
        sess["auth_provider"] = "discord"


def _logout(client):
    with client.session_transaction() as sess:
        sess.clear()


def _approved_article(client, title="Frog Tempo Primer"):
    _login(client, "333333333333333333", "Writer")
    aid = client.post("/api/articles", data={
        "title": title, "summary": "How to pilot frogs.", "category": "Deck Guide",
        "tags": "frogs", "body": BODY,
    }, content_type="multipart/form-data").get_json()["id"]
    _login(client, "111111111111111111", "Reviewer")
    client.post(f"/api/articles/{aid}/review", json={"action": "approve"})
    _logout(client)
    return aid


def test_deck_rec_view_counts_once_a_day_and_skips_bots(client):
    _login(client, "200")
    for _ in range(3):
        r = client.post("/api/deck-rec/abc123/view", json={"name": "Frog Tempo"}, headers=BROWSER)
        assert r.status_code == 200 and r.get_json() == {"views": 1}
    _logout(client)
    client.post("/api/deck-rec/abc123/view", headers={"User-Agent": "Googlebot/2.1"})
    r = client.post("/api/deck-rec/abc123/view", headers=BROWSER, environ_base={"REMOTE_ADDR": "1.2.3.4"})
    assert r.get_json() == {"views": 2}
    assert client.post("/api/deck-rec/bad id!/view", headers=BROWSER).get_json() == {"views": 0}
    data = ItemViewsRepository().summary(7)["deck_rec"]
    assert data["items"] == {"abc123": 2}
    assert ItemViewsRepository().labels("deck_rec", ["abc123"]) == {"abc123": "Frog Tempo"}


def test_article_open_counts_daily_view(client, articles):
    aid = _approved_article(client)
    _login(client, "200")
    client.get(f"/api/articles/{aid}", headers=BROWSER)
    client.get(f"/api/articles/{aid}", headers=BROWSER)
    _login(client, "300")
    client.get(f"/api/articles/{aid}", headers=BROWSER)
    # The author reading their own article doesn't count
    _login(client, "333333333333333333")
    client.get(f"/api/articles/{aid}", headers=BROWSER)
    assert ItemViewsRepository().summary(7)["article"]["items"] == {str(aid): 2}


def test_summary_windows():
    repo = ItemViewsRepository()
    repo.record("deck_rec", "d1", "u:1", day="2026-10-01")
    repo.record("deck_rec", "d1", "u:2", day="2026-11-29")
    repo.record("deck_rec", "d2", "u:2", day="2026-11-30")
    ProfileViewsRepository().record("100", "u:2", day="2026-11-30")
    week = repo.summary(7, today="2026-11-30")
    assert week["deck_rec"]["items"] == {"d1": 1, "d2": 1}
    assert week["deck_rec"]["visitors"] == 1
    assert week["deck_rec"]["since"] == "2026-10-01"
    assert week["profile"]["items"] == {"100": 1}
    assert repo.summary(None, today="2026-11-30")["deck_rec"]["items"] == {"d1": 2, "d2": 1}
    assert not repo.record("profile", "100", "u:3")  # profiles use their own table


def test_admin_only(client):
    assert client.get(URL).status_code in (401, 403)
    _login(client, "someone")
    assert client.get(URL).status_code == 403


def test_admin_page_ranks_everything(client, articles):
    aid = _approved_article(client)
    for viewer in ("200", "300", "400"):
        _login(client, viewer)
        client.get(f"/api/articles/{aid}", headers=BROWSER)
        client.post("/api/player/100/view", headers=BROWSER)
    _login(client, "200")
    client.post("/api/deck-rec/abc123/view", json={"name": "Frog Tempo"}, headers=BROWSER)

    _login(client, "admin_user_1")
    body = client.get(URL + "?days=7").get_json()
    by_kind = {k["kind"]: k for k in body["kinds"]}
    assert by_kind["profile"]["views"] == 3
    assert by_kind["profile"]["rows"][0]["url"] == "/player/100"
    art = by_kind["article"]["rows"][0]
    assert art["name"] == "Frog Tempo Primer" and art["views"] == 3 and art["url"].startswith("/articles/")
    assert by_kind["deck_rec"]["rows"][0] == {
        "kind": "deck_rec", "id": "abc123", "name": "Frog Tempo", "url": "/deck-rec/abc123", "views": 1,
    }
    assert [r["kind"] for r in body["top"]][-1] == "deck_rec"
    assert len(body["top"]) == 3


def test_all_time_articles_use_reads(client, articles):
    aid = _approved_article(client)
    for _ in range(5):
        articles.add_view(aid)  # reads from before daily counting started
    _login(client, "admin_user_1")
    body = client.get(URL + "?days=0").get_json()
    art = next(k for k in body["kinds"] if k["kind"] == "article")
    assert art["rows"][0]["views"] == 5
    week = client.get(URL + "?days=7").get_json()
    assert next(k for k in week["kinds"] if k["kind"] == "article")["rows"] == []


# ---------------------------------------------------------------------------
# Top 8 events, cards, Avatars, Meta Reports (POST /api/views/<kind>)


@pytest.fixture()
def fake_targets(monkeypatch):
    import routes.api.views as views
    real = {("card", "Pudge Butcher"), ("avatar", "Druid"), ("top8_event", "scg_con_2025"), ("meta_report", "2026-12-01")}
    monkeypatch.setattr(views, "resolve", lambda kind, raw: raw if (kind, raw) in real else None)


def test_generic_view_counts_and_returns_total(client, fake_targets):
    _login(client, "200")
    for _ in range(2):
        r = client.post("/api/views/card", json={"id": "Pudge Butcher"}, headers=BROWSER)
        assert r.get_json() == {"views": 1}
    _login(client, "300")
    assert client.post("/api/views/card", json={"id": "Pudge Butcher"}, headers=BROWSER).get_json() == {"views": 2}
    # Not a real page: not counted
    assert client.post("/api/views/card", json={"id": "Made Up Card"}, headers=BROWSER).get_json() == {"views": 0}
    assert client.post("/api/views/nope", json={"id": "x"}, headers=BROWSER).status_code == 404
    # Bots read the number but don't add to it
    assert client.post("/api/views/card", json={"id": "Pudge Butcher"},
                       headers={"User-Agent": "Googlebot/2.1"}).get_json() == {"views": 2}
    assert ItemViewsRepository().summary(7)["card"]["items"] == {"Pudge Butcher": 2}


def test_admin_page_lists_new_kinds(client, fake_targets, monkeypatch):
    import services.view_targets as vt
    _login(client, "200")
    client.post("/api/views/avatar", json={"id": "Druid"}, headers=BROWSER)
    client.post("/api/views/top8_event", json={"id": "scg_con_2025"}, headers=BROWSER)
    client.post("/api/views/meta_report", json={"id": "2026-12-01"}, headers=BROWSER)
    monkeypatch.setattr(vt, "describe", lambda kind, ids: {i: {"name": f"{kind}:{i}", "url": f"/x/{i}"} for i in ids})
    _login(client, "admin_user_1")
    body = client.get(URL).get_json()
    by_kind = {k["kind"]: k for k in body["kinds"]}
    assert set(by_kind) == {"profile", "article", "deck_rec", "top8_event", "card", "avatar", "meta_report", "year_review",
                            "store", "coaching"}
    assert by_kind["store"]["label"] == "Store" and by_kind["coaching"]["label"] == "Coaching"
    assert by_kind["avatar"]["label"] == "Avatars"
    assert by_kind["top8_event"]["rows"][0]["name"] == "top8_event:scg_con_2025"
    assert by_kind["meta_report"]["views"] == 1


def test_resolve_rejects_bad_ids():
    from services.view_targets import resolve
    assert resolve("top8_event", "../etc") is None
    assert resolve("card", "x" * 200) is None
    assert resolve("meta_report", "") is None


def test_store_and_coaching_targets(tmp_path, monkeypatch):
    """Store tabs count by storefront slug; coaching by tab, apply page and coach link."""
    from repositories.coaching import CoachingRepository
    from repositories.store import StoreRepository
    import repositories.store as store_mod
    import repositories.coaching as coaching_mod
    from services.view_targets import describe, resolve

    store = StoreRepository(db_path=tmp_path / "store.db")
    coaching = CoachingRepository(store)
    coach = coaching.add_coach("222222222222222222", "coachy", display_name="Coach Ana")
    monkeypatch.setattr(store_mod, "StoreRepository", lambda *a, **k: store)
    monkeypatch.setattr(coaching_mod, "CoachingRepository", lambda *a, **k: coaching)

    assert resolve("store", "summit") == "summit"
    assert resolve("store", "no-such-shop") is None
    assert resolve("coaching", "store_tab") == "store_tab"
    assert resolve("coaching", "apply") == "apply"
    assert resolve("coaching", f"coach-{coach['id']}") == f"coach-{coach['id']}"
    assert resolve("coaching", "coach-999") is None
    assert resolve("coaching", "coach-x") is None
    assert resolve("coaching", "anything") is None

    assert describe("store", ["summit"])["summit"] == {"name": "Summit Store (Tokens tab)", "url": "/store"}
    names = describe("coaching", ["store_tab", "apply", f"coach-{coach['id']}"])
    assert names["store_tab"]["url"] == "/store?storefront=coaching"
    assert names["apply"]["url"] == "/coaching"
    assert names[f"coach-{coach['id']}"] == {
        "name": "Coach link: Coach Ana", "url": f"/store?storefront=coaching&coach={coach['id']}"}
