"""Tournament reports tied to a Top 8 page event, and the notice on that event page."""

import json

import pytest

import repositories.events as events_module
import webapp_config
from repositories.articles import ArticleRepository

EVENT = "Cold Foil Heros 3 30 2026"
BODY = ("<h2>Round one</h2><p>I sat down against Frogs and it went about how you'd expect. "
        "Then the next rounds got much better and I made the Top 8 with water. "
        "Round four was the toughest match of the day and came down to the last turn.</p>")


@pytest.fixture()
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(webapp_config, "ARTICLES_DB_PATH", tmp_path / "articles.db")
    monkeypatch.setattr(webapp_config, "ARTICLE_UPLOADS_DIR", tmp_path / "uploads")
    monkeypatch.setattr(webapp_config, "ARTICLE_REVIEWER_IDS", ["111111111111111111"])
    events_dir = tmp_path / "top8"
    folder = events_dir / EVENT
    folder.mkdir(parents=True)
    (folder / "top8.json").write_text(json.dumps([{"username": "a", "avatar": []}]))
    monkeypatch.setattr(events_module, "TOP_8_DIR", events_dir)
    return ArticleRepository()


def _login(client, uid="333333333333333333", name="Writer"):
    with client.session_transaction() as sess:
        sess.clear()
        sess["user_id"] = uid
        sess["username"] = name
        sess["auth_provider"] = "discord"


def _submit(client, **overrides):
    data = {"title": "My Cold Foil run", "summary": "How the day went.",
            "category": "Tournament Report", "body": BODY, "body_format": "html",
            "event_folder": EVENT}
    data.update(overrides)
    return client.post("/api/articles", data=data, content_type="multipart/form-data")


def _approve(client, aid):
    _login(client, uid="111111111111111111", name="Bruce")
    assert client.post(f"/api/articles/{aid}/review", json={"action": "approve"}).status_code == 200


def test_columns_added_to_real_table(setup):
    import sqlite3
    conn = sqlite3.connect(webapp_config.ARTICLES_DB_PATH)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(articles)")}
    conn.close()
    assert {"event_folder", "event_name"} <= cols


def test_report_saves_event_and_shows_on_event_page_once_published(client, setup):
    _login(client)
    r = _submit(client)
    assert r.status_code == 201, r.get_json()
    aid = r.get_json()["id"]
    art = setup.get(aid)
    assert art["event_folder"] == EVENT and art["event_name"]
    assert "Top 8 event" in setup.notifications()[0]["body"]

    # Waiting for review: not on the event page yet
    assert client.get(f"/api/events/{EVENT}").get_json()["articles"] == []

    _approve(client, aid)
    with client.session_transaction() as sess:
        sess.clear()
    listed = client.get(f"/api/events/{EVENT}").get_json()["articles"]
    assert [a["id"] for a in listed] == [aid]
    assert listed[0]["title"] == "My Cold Foil run"
    assert "body_md" not in listed[0]

    detail = client.get(f"/api/articles/{aid}").get_json()
    assert detail["event_folder"] == EVENT


def test_several_articles_on_one_event(client, setup):
    ids = []
    for uid in ("333333333333333333", "444444444444444444"):
        _login(client, uid=uid)
        ids.append(_submit(client).get_json()["id"])
    for aid in ids:
        _approve(client, aid)
    listed = client.get(f"/api/events/{EVENT}").get_json()["articles"]
    assert sorted(a["id"] for a in listed) == sorted(ids)


def test_event_is_optional(client, setup):
    _login(client)
    r = _submit(client, event_folder="")
    assert r.status_code == 201
    assert setup.get(r.get_json()["id"])["event_folder"] is None


def test_unknown_event_rejected(client, setup):
    _login(client)
    r = _submit(client, event_folder="Not A Real Event")
    assert r.status_code == 400
    assert "Top 8 page" in r.get_json()["error"]
    r = _submit(client, event_folder="../secrets")
    assert r.status_code == 400


def test_other_categories_never_keep_an_event(client, setup):
    _login(client)
    r = _submit(client, category="Deck Guide")
    assert r.status_code == 201
    assert setup.get(r.get_json()["id"])["event_folder"] is None


def test_edit_can_change_or_clear_event(client, setup):
    _login(client)
    aid = _submit(client).get_json()["id"]
    r = client.post(f"/api/articles/{aid}/edit",
                    data={"title": "My Cold Foil run", "summary": "How the day went.",
                          "category": "Tournament Report", "body": BODY,
                          "body_format": "html", "event_folder": ""},
                    content_type="multipart/form-data")
    assert r.status_code == 200, r.get_json()
    assert setup.get(aid)["event_folder"] is None


def test_unpublished_or_deleted_article_drops_off_event_page(client, setup):
    _login(client)
    aid = _submit(client).get_json()["id"]
    _approve(client, aid)
    assert len(client.get(f"/api/events/{EVENT}").get_json()["articles"]) == 1
    _login(client)
    client.delete(f"/api/articles/{aid}")
    assert client.get(f"/api/events/{EVENT}").get_json()["articles"] == []
