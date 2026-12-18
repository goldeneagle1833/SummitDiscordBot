"""Avatar deck guides: template parsing, submit/feature flow, key card totals."""

import json
import sqlite3

import pytest

import webapp_config
from repositories.articles import ArticleRepository
from services import deck_guides

AVATARS = ["Sparkmage", "Pathfinder", "Geomancer", "Frostmage", "Archimago"]
REVIEWER = "111111111111111111"


@pytest.fixture()
def articles(tmp_path, monkeypatch):
    monkeypatch.setattr(webapp_config, "ARTICLES_DB_PATH", tmp_path / "articles.db")
    monkeypatch.setattr(webapp_config, "ARTICLE_UPLOADS_DIR", tmp_path / "uploads")
    monkeypatch.setattr(webapp_config, "ARTICLE_REVIEWER_IDS", [REVIEWER])
    monkeypatch.setattr(deck_guides, "avatar_names", lambda: list(AVATARS))
    return ArticleRepository()


@pytest.fixture()
def card_art(tmp_path, monkeypatch):
    from routes.api import articles as routes
    from utils import card_images
    folder = tmp_path / "card_images"
    folder.mkdir()
    for f in ("bet-pudge_butcher-b-s.webp", "bet-cave_in-b-s.webp", "alp-sparkmage-b-s.webp",
              "alp-arid_desert-b-s.webp"):
        (folder / f).write_bytes(b"x")
    monkeypatch.setattr(card_images, "CARD_IMAGES_DIR", folder)
    card_images.reset_cache()
    monkeypatch.setattr(routes, "_card_names", ["Arid Desert", "Cave In", "Pudge Butcher", "Pudge Lord", "Sparkmage"])
    yield
    card_images.reset_cache()


def _login(client, uid="333333333333333333", name="Writer"):
    with client.session_transaction() as sess:
        sess["user_id"] = uid
        sess["username"] = name
        sess["auth_provider"] = "discord"


def _guide(**over):
    g = {
        "avatar": "sparkmage",
        "style": "Aggro",
        "sections": {
            "summary": {"note": "Fast burn deck that wins by turn seven. " * 3},
            "avatar": {"note": "Sparkmage pings every turn, so keep the board small."},
            "spells": {"cards": ["pudge butcher", "Pudge Lord", "Cave In", "Cave In"],
                       "note": "Lead with Pudge Butcher."},
            "sites": {"cards": ["Arid Desert"], "note": "Fire first."},
            "early": {"note": "Mulligan for two sites."},
        },
        "strong": ["Pathfinder", "Nobody", "Sparkmage", "Geomancer"],
        "weak": ["Frostmage", "Geomancer"],
    }
    g.update(over)
    return g


def _submit(client, guide=None, **over):
    data = {"title": "Sparkmage Burn", "summary": "Burn them out.", "category": "Deck Guide",
            "tags": "", "body": "ignored", "guide": json.dumps(guide or _guide())}
    data.update(over)
    return client.post("/api/articles", data=data, content_type="multipart/form-data")


def _approve(client, aid):
    _login(client, REVIEWER, "Rev")
    r = client.post(f"/api/articles/{aid}/review", json={"action": "approve"})
    assert r.status_code == 200, r.get_json()


class TestParse:
    def test_cleans_and_limits(self, articles):
        lookup = lambda n: (n.title(), "x.webp") if n.lower() != "pudge lord" else None  # noqa: E731
        g, err = deck_guides.parse_guide(json.dumps(_guide()), lookup)
        assert err is None
        assert g["avatar"] == "Sparkmage" and g["style"] == "Aggro"
        # unknown card dropped, duplicates dropped
        assert [c["name"] for c in g["sections"]["spells"]["cards"]] == ["Pudge Butcher", "Cave In"]
        # unknown Avatar and the guide's own Avatar dropped; weak can't repeat strong
        assert g["strong"] == ["Pathfinder", "Geomancer"]
        assert g["weak"] == ["Frostmage"]
        assert set(g["sections"]) == set(deck_guides.SECTION_KEYS)

    def test_needs_avatar_and_summary(self, articles):
        lookup = lambda n: None  # noqa: E731
        assert deck_guides.parse_guide({"avatar": "Nope"}, lookup)[1] == "Pick the Avatar this guide is for."
        assert "Deck Summary" in deck_guides.parse_guide({"avatar": "Sparkmage"}, lookup)[1]
        assert deck_guides.parse_guide("{not json", lookup)[1]

    def test_markdown_body(self, articles):
        g, _ = deck_guides.parse_guide(_guide(), lambda n: (n.title(), "x.webp"))
        md = deck_guides.guide_markdown(g)
        assert md.startswith("**Avatar:** [[Sparkmage]]")
        assert "## Key Spells" in md and "- [[Pudge Butcher]]" in md
        assert "## Mid Game" not in md  # empty sections are left out
        assert "**Strong against:** [[Pathfinder]], [[Geomancer]]" in md


class TestSubmitAndShow:
    def test_guide_submit_publish_and_list(self, client, articles, card_art):
        _login(client)
        r = _submit(client)
        assert r.status_code == 201, r.get_json()
        aid = r.get_json()["id"]
        stored = articles.get(aid)
        assert stored["guide_avatar"] == "Sparkmage"
        assert "ignored" not in stored["body_md"]
        assert "Key Spells" in stored["body_html"]
        # no header picked: the Avatar's art is used
        assert stored["header_card"] == "Sparkmage"
        data = json.loads(stored["guide_data"])
        assert [c["name"] for c in data["sections"]["spells"]["cards"]] == ["Pudge Butcher", "Cave In"]

        # not public until approved
        assert client.get("/api/articles/guides?avatar=Sparkmage").get_json()["featured"] is None
        _approve(client, aid)
        out = client.get("/api/articles/guides?avatar=sparkmage").get_json()
        assert out["avatar"] == "Sparkmage"
        assert out["featured"]["id"] == aid
        assert out["featured"]["guide"]["style"] == "Aggro"
        assert out["guides"] == []

        art = client.get(f"/api/articles/{aid}").get_json()
        assert art["guide"]["avatar"] == "Sparkmage"

    def test_short_guide_refused(self, client, articles, card_art):
        _login(client)
        g = _guide(sections={"summary": {"note": "Short."}}, strong=[], weak=[])
        r = _submit(client, guide=g)
        assert r.status_code == 400
        assert "200+" in r.get_json()["error"]

    def test_other_categories_ignore_guide(self, client, articles, card_art):
        _login(client)
        body = "A strategy article that is long enough to pass the checks. " * 5
        aid = _submit(client, category="Strategy", body=body).get_json()["id"]
        assert articles.get(aid)["guide_avatar"] is None
        assert articles.get(aid)["body_md"] == body.strip()

    def test_feature_one_per_avatar(self, client, articles, card_art):
        _login(client)
        a1 = _submit(client).get_json()["id"]
        a2 = _submit(client, title="Sparkmage Control").get_json()["id"]
        _approve(client, a1)
        _approve(client, a2)

        _login(client)  # a player can't feature
        assert client.post(f"/api/articles/{a2}/feature-guide", json={}).status_code == 403

        _login(client, REVIEWER, "Rev")
        assert client.post(f"/api/articles/{a2}/feature-guide", json={}).status_code == 200
        out = client.get("/api/articles/guides?avatar=Sparkmage").get_json()
        assert out["featured"]["id"] == a2 and [g["id"] for g in out["guides"]] == [a1]
        assert out["can_feature"] is True

        client.post(f"/api/articles/{a1}/feature-guide", json={})
        assert articles.get(a2)["guide_featured"] == 0
        assert articles.get(a1)["guide_featured"] == 1

    def test_template_endpoint(self, client, articles):
        out = client.get("/api/articles/guide-template").get_json()
        assert out["avatars"] == AVATARS
        assert [s["key"] for s in out["sections"]] == list(deck_guides.SECTION_KEYS)


# ---------------------------------------------------------------------------
# Key cards (totals from ranked games)

def _deck(avatar, spells, sites):
    return json.dumps({"avatar": [{"name": avatar}],
                       "spellbook": [{"name": n, "quantity": 1} for n in spells],
                       "atlas": [{"name": n, "quantity": 1} for n in sites]})


class TestKeyCards:
    def test_build_counts_games_and_win_rates(self, match_db):
        conn = sqlite3.connect(str(match_db))
        spark = _deck("Sparkmage", ["Pudge Butcher", "Cave In"], ["Arid Desert"])
        spark2 = _deck("Sparkmage", ["Pudge Butcher"], ["Arid Desert", "Spire"])
        geo = _deck("Geomancer", ["Rolling Boulder"], ["Spire"])
        rows = [
            ("m1", spark, geo, "2026-11-20 10:00:00", "ranked"),
            ("m2", geo, spark2, "2026-11-21 10:00:00", "ranked"),
            ("m3", spark, geo, "2026-11-22 10:00:00", "casual"),   # not ranked: skipped
            ("m4", spark, geo, "2025-01-01 10:00:00", "ranked"),   # outside the window
        ]
        conn.executemany(
            """INSERT INTO match_records (match_id, json_deck_data_winner, json_deck_data_loser,
                                          timestamp, match_type) VALUES (?, ?, ?, ?, ?)""", rows)
        conn.commit()
        conn.close()

        out = deck_guides.build_key_cards("2026-11-01", "2026-11-30", db_path=match_db)
        s = out["Sparkmage"]
        assert s["games"] == 2 and s["wins"] == 1
        pudge = next(c for c in s["spells"] if c["name"] == "Pudge Butcher")
        assert pudge["games"] == 2 and pudge["play_rate"] == 100.0 and pudge["win_rate"] == 50.0
        cave = next(c for c in s["spells"] if c["name"] == "Cave In")
        assert cave["play_rate"] == 50.0 and cave["win_rate"] == 100.0
        assert s["spells"][0]["name"] == "Pudge Butcher"  # most played first
        assert {c["name"] for c in s["sites"]} == {"Arid Desert", "Spire"}
        assert out["Geomancer"]["games"] == 2
        # Nothing that identifies a deck or a player comes out
        assert set(s) == {"games", "wins", "win_rate", "spells", "sites"}

    def test_small_samples_hidden(self, monkeypatch):
        monkeypatch.setattr(deck_guides._key_card_cache, "get",
                            lambda key, build: {"Sparkmage": {"games": 3, "wins": 2, "win_rate": 66.7,
                                                              "spells": [{"name": "X"}], "sites": []}})
        out = deck_guides.key_cards("sparkmage")
        assert out["games"] == 3 and out["spells"] == []

    def test_endpoint(self, client, monkeypatch):
        monkeypatch.setattr(deck_guides, "key_cards", lambda name: {"avatar": name, "spells": [], "sites": []})
        r = client.get("/api/avatar/Sparkmage/guide-cards")
        assert r.status_code == 200 and r.get_json()["avatar"] == "Sparkmage"


def test_odd_avatar_shapes_are_read():
    assert deck_guides._avatar_of([{"name": "Sparkmage"}]) == "Sparkmage"
    assert deck_guides._avatar_of({"name": "Sparkmage"}) == "Sparkmage"
    assert deck_guides._avatar_of("Sparkmage") == "Sparkmage"
    assert deck_guides._avatar_of([]) is None and deck_guides._avatar_of({}) is None
    assert deck_guides._side(json.dumps({"avatar": {"name": "Seer"}, "spellbook": {"x": 1}})) is None
