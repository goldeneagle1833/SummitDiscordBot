"""Site-wide search and the 'plays like' deck finder."""

from types import SimpleNamespace

import numpy as np
import pytest

import services.deck_finder as deck_finder
from services.deck_finder import CardFacts, DeckFinder, build_profile
from services.site_search import match_score


def _deck(deck_id, name, avatar, elements, cards, player="P", event="Ev", staff=False):
    details = [{"name": n, "qty": q, "type": "", "threshold": 0} for n, q in cards]
    return SimpleNamespace(
        deck_id=deck_id, deck_name=name, avatar_name=avatar, player_name=player,
        event_name=event, elements=frozenset(elements), is_admin_rec=staff,
        card_details=details, card_quantities_display={n: q for n, q in cards},
        card_names=frozenset(n.casefold() for n, _ in cards),
    )


FACTS = {
    "imp": CardFacts("Imp", "Minion", 1, "Airborne"),
    "bat": CardFacts("Bat", "Minion", 2, "Airborne, Charge"),
    "spark": CardFacts("Spark", "Magic", 1, "Deal 2 damage to target minion."),
    "titan": CardFacts("Titan", "Minion", 8, ""),
    "giant": CardFacts("Giant", "Minion", 7, ""),
    "wall": CardFacts("Wall", "Artifact", 5, "Destroy target minion."),
    "pudge butcher": CardFacts("Pudge Butcher", "Minion", 3, ""),
    "valley": CardFacts("Valley", "Site", None, ""),
}

AGGRO = _deck("a1", "Fast Flyers", "Sorcerer", {"Fire", "Air"},
              [("Imp", 20), ("Bat", 12), ("Spark", 8), ("Valley", 10)], player="Ann")
BIG = _deck("b1", "Big Earth", "Geomancer", {"Earth"},
            [("Titan", 10), ("Giant", 10), ("Wall", 10), ("Pudge Butcher", 4)], player="Bo", staff=True)


def _finder(monkeypatch, tmp_path=None, decks=(AGGRO, BIG), parser=None):
    monkeypatch.setattr(deck_finder.webapp_config, "ANTHROPIC_API_KEY", "", raising=False)
    monkeypatch.setattr(deck_finder.webapp_config, "VOYAGE_API_KEY", "", raising=False)
    monkeypatch.setattr(deck_finder.webapp_config, "OPENAI_API_KEY", "", raising=False)
    return DeckFinder(loader=lambda: list(decks), facts_loader=lambda: dict(FACTS),
                      parser=parser or (lambda q: None))


def test_profile_describes_playstyle():
    p = build_profile(AGGRO, FACTS)
    assert "aggro" in p.styles
    assert p.keywords["Airborne"] == 32
    assert "Valley" not in p.key_cards  # sites are not spells
    assert "Fast, low curve" in p.highlights
    big = build_profile(BIG, FACTS)
    assert "big" in big.styles or "control" in big.styles


def test_keyword_finder_ranks_by_playstyle(monkeypatch, tmp_path):
    f = _finder(monkeypatch, tmp_path)
    res = f.search("aggressive deck with lots of flyers")
    assert res["mode"] == "keywords"
    assert res["decks"][0]["deck_id"] == "a1"
    res = f.search("big slow earth deck")
    assert res["decks"][0]["deck_id"] == "b1"
    assert res["decks"][0]["staff_pick"] is True


def test_named_avatar_and_card_boost(monkeypatch, tmp_path):
    f = _finder(monkeypatch, tmp_path)
    res = f.search("geomancer with pudge butcher")
    top = res["decks"][0]
    assert top["deck_id"] == "b1"
    assert top["matched_cards"] == ["Pudge Butcher"]


def test_short_query_returns_nothing(monkeypatch, tmp_path):
    assert _finder(monkeypatch, tmp_path).search("ab")["decks"] == []


def test_finder_only_loads_event_decks_and_staff_picks(monkeypatch, tmp_path):
    """Ranked match decks must never be suggested: the default loader uses load_seed_decks."""
    calls = []

    class FakeRepo:
        def load_seed_decks(self):
            calls.append("seed")
            return [AGGRO]

        def load_all_decks(self):  # pragma: no cover - would include ranked decks
            raise AssertionError("ranked decks must not be loaded")

        load_corpus = load_all_decks

    import repositories.deck_rec_repo as repo_mod
    monkeypatch.setattr(repo_mod, "DeckRecRepository", FakeRepo)
    monkeypatch.setattr(deck_finder.webapp_config, "VOYAGE_API_KEY", "", raising=False)
    monkeypatch.setattr(deck_finder.webapp_config, "OPENAI_API_KEY", "", raising=False)
    f = DeckFinder(facts_loader=lambda: dict(FACTS), parser=lambda q: None)
    assert f.search("fast flyers")["decks"][0]["deck_id"] == "a1"
    assert calls == ["seed"]


def test_claude_spec_drives_ranking(monkeypatch):
    calls = []

    def parser(q):
        calls.append(q)
        return {"avatars": ["geomancer", "Made Up"], "elements": ["Earth"], "avoid_elements": ["Fire"],
                "styles": ["big"], "keywords": [], "cards": ["pudge butcher", "Not A Card"]}

    f = _finder(monkeypatch, parser=parser)
    res = f.search("something heavy and earthy")
    assert res["mode"] == "claude"
    assert res["decks"][0]["deck_id"] == "b1"
    assert res["understood"]["avatars"] == ["Geomancer"]       # unknown names dropped
    assert res["understood"]["cards"] == ["Pudge Butcher"]
    assert res["decks"][0]["matched_cards"] == ["Pudge Butcher"]
    f.search("Something heavy and earthy ")
    assert len(calls) == 1  # same question answered from the cache


def _fake_embed(calls):
    def fake(texts, kind="document"):
        calls.append((kind, len(texts)))
        out = []
        for t in texts:
            v = np.zeros(deck_finder.EMBED_DIMS, dtype=np.float32)
            v[0 if ("Airborne" in t or "flyers" in t or "sky" in t) else 1] = 1.0
            out.append(v)
        return np.vstack(out)
    return fake


def test_vectors_add_to_claude_filters(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(deck_finder.webapp_config, "VOYAGE_API_KEY", "v", raising=False)
    monkeypatch.setattr(deck_finder, "_embed", _fake_embed(calls))
    empty = {"avatars": [], "elements": [], "avoid_elements": [], "styles": [], "keywords": [], "cards": []}
    cache = deck_finder._EmbeddingCache(tmp_path / "emb.db")
    f = DeckFinder(loader=lambda: [AGGRO, BIG], facts_loader=lambda: dict(FACTS),
                   parser=lambda q: dict(empty), cache=cache)
    f._ensure_index()
    f._fill_thread.join(5)  # deck vectors are filled in the background
    res = f.search("something that rules the sky")  # no filter words: vectors decide
    assert res["vectors"] is True and res["mode"] == "claude" and res["vector_status"] == "on"
    assert res["decks"][0]["deck_id"] == "a1"
    assert calls == [("document", 2), ("query", 1)]
    f.search("something that rules the sky")
    assert calls == [("document", 2), ("query", 1)]  # question vector cached
    f2 = DeckFinder(loader=lambda: [AGGRO, BIG], facts_loader=lambda: dict(FACTS),
                    parser=lambda q: dict(empty), cache=cache)
    f2.search("ground pounders")
    assert calls[-1] == ("query", 1) and ("document", 2) not in calls[2:]  # decks read from disk


def test_vector_failure_is_skipped(monkeypatch, tmp_path):
    monkeypatch.setattr(deck_finder.webapp_config, "VOYAGE_API_KEY", "v", raising=False)
    monkeypatch.setattr(deck_finder, "_embed", lambda texts, kind="document": None)
    f = DeckFinder(loader=lambda: [AGGRO, BIG], facts_loader=lambda: dict(FACTS),
                   parser=lambda q: None, cache=deck_finder._EmbeddingCache(tmp_path / "e.db"))
    res = f.search("aggressive flyers")
    assert res["vectors"] is False and res["decks"][0]["deck_id"] == "a1"


def test_embed_provider_prefers_voyage(monkeypatch):
    monkeypatch.setattr(deck_finder.webapp_config, "VOYAGE_API_KEY", "v", raising=False)
    monkeypatch.setattr(deck_finder.webapp_config, "OPENAI_API_KEY", "o", raising=False)
    assert deck_finder._embed_provider()[:2] == ("voyage", "voyage-4-lite")
    monkeypatch.setattr(deck_finder.webapp_config, "VOYAGE_API_KEY", "", raising=False)
    assert deck_finder._embed_provider()[0] == "openai"


def test_voyage_request_shape(monkeypatch):
    sent = {}

    class R:
        status_code = 200

        @staticmethod
        def json():
            return {"data": [{"index": 0, "embedding": [1.0] + [0.0] * (deck_finder.EMBED_DIMS - 1)}]}

    def post(url, headers, json, timeout):
        sent.update(url=url, body=json, auth=headers["Authorization"])
        return R()

    monkeypatch.setattr(deck_finder.webapp_config, "VOYAGE_API_KEY", "v", raising=False)
    monkeypatch.setattr(deck_finder.webapp_config, "VOYAGE_API_URL", "", raising=False)
    monkeypatch.setattr(deck_finder, "_voyage_url", None)
    monkeypatch.setattr(deck_finder.requests, "post", post)
    v = deck_finder._embed(["fast fire"], "query")
    assert v.shape == (1, deck_finder.EMBED_DIMS)
    assert sent["url"] == "https://api.voyageai.com/v1/embeddings"
    assert sent["body"]["input_type"] == "query" and sent["body"]["output_dimension"] == 512
    assert sent["auth"] == "Bearer v"


def test_claude_failure_falls_back_to_keywords(monkeypatch):
    f = _finder(monkeypatch, parser=lambda q: None)
    res = f.search("aggressive flyers")
    assert res["mode"] == "keywords"
    assert res["decks"][0]["deck_id"] == "a1"


def test_parse_query_without_key_is_none(monkeypatch):
    monkeypatch.setattr(deck_finder.webapp_config, "ANTHROPIC_API_KEY", "", raising=False)
    assert deck_finder.parse_query("fast fire") is None


def test_parse_query_request_shape(monkeypatch):
    """One small strict-schema request; the deck list is never sent."""
    sent = {}

    class Resp:
        stop_reason = "end_turn"
        content = [SimpleNamespace(type="text", text=_json.dumps(
            {"avatars": [], "elements": ["Fire"], "avoid_elements": [], "styles": ["aggro"],
             "keywords": ["Airborne"], "cards": []}))]
        usage = SimpleNamespace(input_tokens=300, output_tokens=40)

    class Beta:
        class messages:
            @staticmethod
            def create(**kw):
                sent.update(kw)
                return Resp()

    monkeypatch.setattr(deck_finder.webapp_config, "ANTHROPIC_API_KEY", "k", raising=False)
    monkeypatch.setattr(deck_finder.webapp_config, "DECK_FINDER_MODEL", "", raising=False)
    monkeypatch.setattr(deck_finder, "_client", SimpleNamespace(beta=Beta))
    spec = deck_finder.parse_query("fast fire flyers")
    assert spec["styles"] == ["aggro"] and spec["keywords"] == ["Airborne"]
    assert sent["model"] == "claude-opus-5-5"
    assert sent["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert sent["output_config"]["effort"] == "low"
    assert sent["messages"] == [{"role": "user", "content": "fast fire flyers"}]
    assert sent["fallbacks"] == "default"


def test_parse_query_refusal_is_none(monkeypatch):
    class Resp:
        stop_reason = "refusal"
        content = []

    class Beta:
        class messages:
            create = staticmethod(lambda **kw: Resp())

    monkeypatch.setattr(deck_finder.webapp_config, "ANTHROPIC_API_KEY", "k", raising=False)
    monkeypatch.setattr(deck_finder, "_client", SimpleNamespace(beta=Beta))
    assert deck_finder.parse_query("x y z") is None


def test_match_score_order():
    assert match_score("fire", "Fire") > match_score("fire", "Fireball")
    assert match_score("fire", "Fireball") > match_score("fire", "Wildfire")
    assert match_score("ball", "Fireball") > 0
    assert match_score("zzz", "Fireball") == 0


def test_player_search_still_works(client, monkeypatch):
    """The old players-only endpoint keeps its response shape."""
    import routes.api.players as players
    monkeypatch.setattr(players, "find_players", lambda q, limit=8: [{"user_id": "1", "display_name": "Bruce"}])
    r = client.get("/api/players/search?q=br")
    assert r.status_code == 200
    assert r.get_json() == {"players": [{"user_id": "1", "display_name": "Bruce"}]}
    assert client.get("/api/players/search?q=b").get_json() == {"players": []}


def test_site_search_endpoint_groups(client, monkeypatch, tmp_path):
    import routes.api.players as players
    import services.site_search as site_search
    monkeypatch.setattr(players, "find_players", lambda q, limit=8: [{"user_id": "7", "display_name": "Firey"}])
    site_search._names.cards = [{"name": "Fireball", "type": "Magic", "elements": "Fire"}]
    site_search._names.avatars = ["Flamecaller"]
    site_search._names.events = [{"folder": "Fire Fest 2025", "name": "Fire Fest", "date": None, "tag": None, "players": 20}]
    site_search._names._at = 10**12  # treat as fresh
    finder = _finder(monkeypatch, tmp_path)
    monkeypatch.setattr("services.deck_finder.get_finder", lambda: finder)
    r = client.get("/api/search?q=fire&types=players,cards,events,decks,avatars")
    assert r.status_code == 200
    g = r.get_json()["groups"]
    assert g["players"][0]["display_name"] == "Firey"
    assert g["cards"][0]["name"] == "Fireball"
    assert g["events"][0]["folder"] == "Fire Fest 2025"
    assert g["avatars"] == []
    assert [d["deck_id"] for d in g["decks"]] == []  # deck names don't contain "fire"
    r = client.get("/api/search?q=flyers&types=decks")
    assert r.get_json()["groups"]["decks"][0]["deck_id"] == "a1"
    site_search._names._at = 0


def test_deck_finder_endpoint(client, monkeypatch, tmp_path):
    import routes.api.site_search as route
    finder = _finder(monkeypatch, tmp_path)
    monkeypatch.setattr(route, "get_finder", lambda: finder)
    route._hits.clear()
    r = client.get("/api/search/decks?q=aggressive%20flyers")
    assert r.status_code == 200
    body = r.get_json()
    assert body["decks"][0]["deck_id"] == "a1"
    assert body["decks"][0]["page"] == "/deck-rec/a1"
    monkeypatch.setattr(route, "DECK_FINDER_PER_MINUTE", 1)
    route._hits.clear()
    assert client.get("/api/search/decks?q=flyers").status_code == 200
    assert client.get("/api/search/decks?q=flyers").status_code == 429
    route._hits.clear()


# --------------------------------------------------------------------------- #
# Featured decks and "players known for it"                                    #
# --------------------------------------------------------------------------- #

import json as _json
import sqlite3 as _sqlite3


def _profiles_db(path, rows):
    conn = _sqlite3.connect(str(path))
    conn.execute(
        "CREATE TABLE user_profiles (user_id TEXT, display_name TEXT, custom_display_name TEXT,"
        " profile_public_sections TEXT, hidden_avatars TEXT, profile_showcase TEXT,"
        " featured_deck_url TEXT, featured_deck_json TEXT, featured_deck_source TEXT,"
        " profile_reset_at TEXT)"
    )
    for r in rows:
        cols = ",".join(r)
        conn.execute(f"INSERT INTO user_profiles ({cols}) VALUES ({','.join('?' * len(r))})", list(r.values()))
    conn.commit()
    conn.close()


FEATURED = {"avatar": [{"name": "Pathfinder"}],
            "spellbook": [{"name": "Imp", "type": "Minion"}] * 20 + [{"name": "Bat", "type": "Minion"}] * 10,
            "atlas": []}


class _Repo:
    def __init__(self, path):
        self._path = path

    def _get_connection(self):
        return _sqlite3.connect(str(self._path))


def test_featured_decks_only_manual(monkeypatch, tmp_path):
    db = tmp_path / "p.db"
    _profiles_db(db, [
        {"user_id": "11", "display_name": "Ann", "featured_deck_url": "u", "featured_deck_json": _json.dumps(FEATURED), "featured_deck_source": "manual"},
        {"user_id": "12", "display_name": "Old", "featured_deck_url": "u", "featured_deck_json": _json.dumps(FEATURED), "featured_deck_source": "auto"},
    ])
    import repositories.user_profiles as up
    monkeypatch.setattr(up, "UserProfileRepository", lambda: _Repo(db))
    decks = deck_finder.load_featured_decks()
    assert [d.owner_id for d in decks] == ["11"]
    p = build_profile(decks[0], FACTS)
    assert p.page == "/player/11"
    assert p.avatar == "Pathfinder"


def test_affinity_respects_privacy(monkeypatch, tmp_path):
    from services.player_affinity import PlayerAffinity
    db = tmp_path / "p.db"
    _profiles_db(db, [
        # public Avatars section, but hid Druid
        {"user_id": "1", "display_name": "Pub", "profile_public_sections": _json.dumps({"avatar_performance": True}),
         "hidden_avatars": _json.dumps(["Druid"])},
        # private profile: never listed from game counts
        {"user_id": "2", "display_name": "Priv"},
        # featured deck + favorite card are public on the profile
        {"user_id": "3", "display_name": "Feat", "featured_deck_url": "u",
         "featured_deck_json": _json.dumps(FEATURED), "featured_deck_source": "manual",
         "profile_showcase": _json.dumps({"favorite_card": {"name": "Spark"}})},
    ])
    import repositories.user_profiles as up
    monkeypatch.setattr(up, "UserProfileRepository", lambda: _Repo(db))
    monkeypatch.setattr(PlayerAffinity, "_avatar_games", staticmethod(lambda: {
        ("1", "Pathfinder"): (40, "Pub"), ("1", "Druid"): (90, "Pub"),
        ("2", "Pathfinder"): (200, "Priv"), ("1", "Witch"): (3, "Pub"),
    }))
    a = PlayerAffinity()
    path = a.players_for(["Pathfinder"], [])
    assert [e["user_id"] for e in path] == ["1", "3"]
    assert path[0]["reason"] == "40 games as Pathfinder"
    assert a.players_for(["Druid"], []) == []      # hidden by the player
    assert a.players_for(["Witch"], []) == []      # under 10 games
    assert [e["user_id"] for e in a.players_for([], ["Imp"])] == ["3"]
    assert a.players_for([], ["Spark"])[0]["reason"] == "Favorite card"


def test_email_usernames_never_shown():
    from services.deck_finder import safe_player_name
    assert safe_player_name("someone@yahoo.com") == "Unknown player"
    assert safe_player_name("discord") == "Unknown player"
    assert safe_player_name("Ghost42") == "Ghost42"
    deck = _deck("e1", "X", "Witch", {"Fire"}, [("Imp", 30)], player="a.b@gmail.com")
    assert build_profile(deck, FACTS).player == "Unknown player"


# --------------------------------------------------------------------------- #
# Saved searches                                                               #
# --------------------------------------------------------------------------- #

import services.search_history as search_history


@pytest.fixture(autouse=True)
def _tmp_history(monkeypatch, tmp_path):
    """Never write the real data/search_history.db from tests."""
    monkeypatch.setattr(search_history, "_history", search_history.SearchHistory(tmp_path / "history.db"))
    import services.style_definitions as style_definitions
    monkeypatch.setattr(style_definitions, "PATH", tmp_path / "styles.db")
    monkeypatch.setattr(style_definitions, "_cache", None)


def test_claude_reading_saved_for_good(monkeypatch, tmp_path):
    calls = []

    def parser(q):
        calls.append(q)
        return {"avatars": ["Geomancer"], "elements": ["Earth"], "avoid_elements": [],
                "styles": ["big"], "keywords": [], "cards": []}

    hist = search_history.SearchHistory(tmp_path / "h.db")
    _finder(monkeypatch)  # clears keys
    f1 = DeckFinder(loader=lambda: [AGGRO, BIG], facts_loader=lambda: dict(FACTS), parser=parser, history=hist)
    assert f1.search("big earth stuff")["decks"][0]["deck_id"] == "b1"
    # A new process (restart / deploy) reads the saved reading, no new Claude call.
    f2 = DeckFinder(loader=lambda: [AGGRO, BIG], facts_loader=lambda: dict(FACTS), parser=parser, history=hist)
    res = f2.search("  Big   EARTH stuff")
    assert calls == ["big earth stuff"]
    assert res["mode"] == "claude" and res["understood"]["avatars"] == ["Geomancer"]


def test_history_summary(tmp_path):
    h = search_history.SearchHistory(tmp_path / "h.db")
    for q, n in [("Pathfinder", 3), ("pathfinder ", 5), ("zzz", 0), ("aggro fire", 4)]:
        h.record("site", q, n)
    h.record("decks", "aggro fire", 0, "claude")
    h.record("site", "x", 1)          # too short, skipped
    h.record("bogus", "pathfinder", 1)  # unknown kind, skipped
    s = h.summary(days=30)
    assert s["total"] == 5
    assert (s["top"][0]["norm"], s["top"][0]["times"], s["top"][0]["avg_results"]) == ("pathfinder", 2, 4.0)
    assert {(r["kind"], r["norm"]) for r in s["no_results"]} == {("site", "zzz"), ("decks", "aggro fire")}
    assert h.summary(days=30, kind="decks")["total"] == 1
    assert set(s["recent"][0]) == {"kind", "query", "results", "mode", "at"}  # no visitor details


def test_endpoints_save_searches(client, monkeypatch, tmp_path, admin_session):
    import routes.api.site_search as route
    finder = _finder(monkeypatch, tmp_path)
    monkeypatch.setattr(route, "get_finder", lambda: finder)
    monkeypatch.setattr("services.deck_finder.get_finder", lambda: finder)
    route._hits.clear()
    client.get("/api/search?q=flyers&types=decks")            # typing in the home box: not saved
    client.get("/api/search?q=flyers&types=decks&save=1")     # search page: saved
    client.get("/api/search/decks?q=aggressive%20flyers")
    s = search_history.get_history().summary()
    assert sorted((r["kind"], r["query"], r["results"]) for r in s["recent"]) == [
        ("decks", "aggressive flyers", 2), ("site", "flyers", 1)]
    body = client.get("/api/admin/searches?days=7").get_json()
    assert body["total"] == 2
    route._hits.clear()


def test_admin_searches_needs_admin(client):
    assert client.get("/api/admin/searches").status_code in (401, 403)


# --------------------------------------------------------------------------- #
# Find a player who plays like ...                                             #
# --------------------------------------------------------------------------- #

from services.player_finder import PlayerFinder


class _Aff:
    def __init__(self, players):
        self.players = players

    def ensure(self):
        pass


PLAYERS = {
    "1": {"user_id": "1", "display_name": "Ann", "avatars": {"Pathfinder": 30}, "featured_avatar": None,
          "cards": {"Imp": 20, "Bat": 15, "Spark": 12}, "card_games": 25},
    "2": {"user_id": "2", "display_name": "Bo", "avatars": {"Geomancer": 12}, "featured_avatar": None,
          "cards": {"Titan": 20, "Giant": 20, "Wall": 15, "Pudge Butcher": 10}, "card_games": 25},
    "3": {"user_id": "3", "display_name": "cy@example.com", "avatars": {}, "featured_avatar": "Pathfinder",
          "cards": {}, "card_games": 0},
}


def _player_finder(monkeypatch, spec):
    facts = {**FACTS, "pathfinder": CardFacts("Pathfinder", "Avatar")}
    monkeypatch.setattr(deck_finder.webapp_config, "ANTHROPIC_API_KEY", "", raising=False)
    monkeypatch.setattr(deck_finder.webapp_config, "VOYAGE_API_KEY", "", raising=False)
    monkeypatch.setattr(deck_finder.webapp_config, "OPENAI_API_KEY", "", raising=False)
    base = {"avatars": [], "elements": [], "avoid_elements": [], "styles": [], "keywords": [], "cards": []}
    f = DeckFinder(loader=lambda: [AGGRO, BIG], facts_loader=lambda: dict(facts),
                   parser=lambda q: {**base, **spec} if spec is not None else None)
    return PlayerFinder(finder=f, affinity=_Aff(PLAYERS))


def test_player_finder_by_style(monkeypatch):
    res = _player_finder(monkeypatch, {"styles": ["aggro"]}).search("a player who plays aggressive decks")
    assert [p["user_id"] for p in res["players"]] == ["1"]
    assert "Fast, low curve" in res["players"][0]["reasons"]


def test_player_finder_by_avatar(monkeypatch):
    res = _player_finder(monkeypatch, {"avatars": ["Pathfinder"]}).search("someone who plays Pathfinder")
    ids = [p["user_id"] for p in res["players"]]
    assert ids == ["1", "3"]  # games first, then featured deck only
    assert res["players"][0]["reasons"][0] == "30 games as Pathfinder"
    assert res["players"][1]["display_name"] == "Unknown player"  # email names never shown


def test_player_finder_by_card_and_keywords_fallback(monkeypatch):
    res = _player_finder(monkeypatch, {"cards": ["Pudge Butcher"]}).search("who plays pudge butcher")
    assert [p["user_id"] for p in res["players"]] == ["2"]
    assert "Played Pudge Butcher in 10 games" in res["players"][0]["reasons"]
    res = _player_finder(monkeypatch, None).search("player with titan giant")  # no Claude
    assert res["mode"] == "keywords" and res["players"][0]["user_id"] == "2"


def test_player_finder_endpoint(client, monkeypatch):
    import routes.api.site_search as route
    import services.player_finder as pf
    finder = _player_finder(monkeypatch, {"styles": ["big"]})
    monkeypatch.setattr(pf, "get_player_finder", lambda: finder)
    route._hits.clear()
    body = client.get("/api/search/players?q=big%20late%20game%20players").get_json()
    assert body["players"][0]["page"] == "/player/2"
    assert search_history.get_history().summary()["recent"][0]["kind"] == "players"
    route._hits.clear()


# --------------------------------------------------------------------------- #
# Caches refresh in the background                                             #
# --------------------------------------------------------------------------- #

import threading as _threading
import time as _time


def test_stale_index_refreshes_in_background(monkeypatch):
    decks = [AGGRO]
    f = _finder(monkeypatch, decks=decks)
    f._loader = lambda: list(decks)
    f._ensure_index()
    assert [p.deck_id for p in f._profiles] == ["a1"]
    gate = _threading.Event()
    real_build = f._build

    def slow_build():
        gate.wait(5)
        real_build()
    f._build = slow_build
    decks.append(BIG)
    f._built_at = 0  # stale
    started = _time.time()
    res = f.search("aggressive flyers")  # served from the old index, no waiting
    assert _time.time() - started < 1
    assert [d["deck_id"] for d in res["decks"]] == ["a1"]
    gate.set()
    for _ in range(50):
        if len(f._profiles) == 2:
            break
        _time.sleep(0.05)
    assert sorted(p.deck_id for p in f._profiles) == ["a1", "b1"]


def test_warm_search_caches_runs_each_step(monkeypatch):
    import services.search_warm as warm
    import services.site_search as site_search
    calls = []
    monkeypatch.setattr(site_search._names, "ensure", lambda: calls.append("names"))
    fake_finder = SimpleNamespace(_ensure_index=lambda: calls.append("index"))
    monkeypatch.setattr("services.deck_finder.get_finder", lambda: fake_finder)
    monkeypatch.setattr("services.player_affinity.get_affinity",
                        lambda: SimpleNamespace(ensure=lambda: (_ for _ in ()).throw(RuntimeError("boom"))))
    monkeypatch.setattr("services.player_finder.get_player_finder",
                        lambda: SimpleNamespace(_card_profiles=lambda f, a: calls.append("profiles")))
    warm.warm_search_caches()  # one failing step doesn't stop the rest
    assert calls == ["names", "index", "profiles"]


# --------------------------------------------------------------------------- #
# Searches that used to find nothing                                           #
# --------------------------------------------------------------------------- #

def _names_fixture(site_search):
    site_search._names.cards = [{"name": "Pudge Butcher", "type": "Minion", "elements": "Earth"}]
    site_search._names.avatars = ["Pathfinder", "Druid", "Geomancer"]
    site_search._names.events = []
    site_search._names._at = 10**12


def test_sentence_queries_find_names(monkeypatch):
    import services.site_search as site_search
    _names_fixture(site_search)
    try:
        g = site_search.search_site("I went to search for Pathfinder players", {"avatars", "cards"})["groups"]
        assert g["avatars"][0]["name"] == "Pathfinder"
        g = site_search.search_site("Steam druid 2026", {"avatars"})["groups"]
        assert [a["name"] for a in g["avatars"]] == ["Druid"]
        g = site_search.search_site("i want to find pudge butcher", {"cards"})["groups"]
        assert g["cards"][0]["name"] == "Pudge Butcher"
        assert site_search.core_words("i want to find agro cards") == "agro"
    finally:
        site_search._names._at = 0


def test_sentence_players_use_core_words(monkeypatch):
    import routes.api.players as players
    import services.site_search as site_search
    seen = []

    def fake(q, limit=8):
        seen.append(q)
        return [{"user_id": "9", "display_name": "tunkio."}] if q == "tunkio" else []
    monkeypatch.setattr(players, "find_players", fake)
    g = site_search.search_site("looking for player tunkio", {"players"})["groups"]
    assert g["players"][0]["display_name"] == "tunkio." and seen == ["looking for player tunkio", "tunkio"]


def test_misspelled_style_in_keyword_mode(monkeypatch):
    res = _finder(monkeypatch).search("i want to find agro cards")
    assert res["mode"] == "keywords" and res["decks"][0]["deck_id"] == "a1"


def test_player_finder_ranks_styles_without_labels(monkeypatch):
    # Neither player carries the yes/no "control" label, but Bo leans that way.
    f = _player_finder(monkeypatch, {"styles": ["control"]})
    res = f.search("i want to find a player who plays control")
    assert res["players"] and res["players"][0]["user_id"] == "2"
    assert "Control" in res["players"][0]["reasons"]


def test_player_finder_name_lookup(monkeypatch):
    f = _player_finder(monkeypatch, {})
    f._name_lookup = lambda q, limit: [{"user_id": "77", "display_name": "tunkio."}] if q == "tunkio" else []
    res = f.search("tunkio")
    assert res["players"][0]["display_name"] == "tunkio." and res["players"][0]["reasons"] == ["Name matches"]
    f._name_lookup = lambda q, limit: []
    res = f.search("craziest players")
    assert res["players"] == [] and "Describe how they play" in res["hint"]


def test_everything_logs_one_entry(client, monkeypatch):
    import routes.api.site_search as route
    route._hits.clear()
    finder = _player_finder(monkeypatch, {"styles": ["big"]})
    import services.player_finder as pf
    monkeypatch.setattr(pf, "get_player_finder", lambda: finder)
    client.get("/api/search/players?q=big%20players&save=0")  # Everything's finder call: not saved
    client.get("/api/search/log?q=big%20players&results=7")
    recent = search_history.get_history().summary()["recent"]
    assert [(r["kind"], r["results"], r["mode"]) for r in recent] == [("site", 7, "everything")]
    route._hits.clear()


def test_vector_fill_waits_out_rate_limits(monkeypatch, tmp_path):
    monkeypatch.setattr(deck_finder.webapp_config, "VOYAGE_API_KEY", "v", raising=False)
    monkeypatch.setattr(deck_finder, "EMBED_RETRY_SECONDS", 0.01)
    monkeypatch.setattr(deck_finder, "EMBED_BATCH", 1)
    calls = []
    ok = _fake_embed(calls)
    state = {"n": 0}

    def flaky(texts, kind="document"):
        state["n"] += 1
        if state["n"] == 1:
            deck_finder.last_embed_status = "rate_limited"
            return None
        return ok(texts, kind)
    monkeypatch.setattr(deck_finder, "_embed", flaky)
    f = DeckFinder(loader=lambda: [AGGRO, BIG], facts_loader=lambda: dict(FACTS),
                   parser=lambda q: None, cache=deck_finder._EmbeddingCache(tmp_path / "e.db"))
    started = _time.time()
    f._ensure_index()
    assert _time.time() - started < 1  # the build never waits for embeddings
    f._fill_thread.join(5)
    assert f.vector_status == "on" and f._matrix is not None and len(f._matrix) == 2
    assert calls == [("document", 1), ("document", 1)]  # one deck per call after the 429


def test_voyage_tries_mongodb_host_on_auth_error(monkeypatch):
    monkeypatch.setattr(deck_finder.webapp_config, "VOYAGE_API_KEY", "al-key", raising=False)
    monkeypatch.setattr(deck_finder.webapp_config, "VOYAGE_API_URL", "", raising=False)
    monkeypatch.setattr(deck_finder, "_voyage_url", None)
    hosts = []

    class R:
        def __init__(self, code, n=1):
            self.status_code = code
            self._n = n

        def json(self):
            return {"data": [{"index": i, "embedding": [1.0] + [0.0] * (deck_finder.EMBED_DIMS - 1)}
                             for i in range(self._n)]}

    def post(url, key, body):
        hosts.append(url)
        return R(401) if "voyageai" in url else R(200, len(body["input"]))
    monkeypatch.setattr(deck_finder, "_post_embeddings", post)
    assert deck_finder._embed(["a"], "query") is not None
    assert hosts == list(deck_finder._VOYAGE_URLS)
    hosts.clear()
    deck_finder._embed(["b"], "query")
    assert hosts == ["https://ai.mongodb.com/v1/embeddings"]  # remembered


def test_vector_status_reports_auth_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(deck_finder.webapp_config, "VOYAGE_API_KEY", "v", raising=False)

    def bad(texts, kind="document"):
        deck_finder.last_embed_status = "auth"
        return None
    monkeypatch.setattr(deck_finder, "_embed", bad)
    f = DeckFinder(loader=lambda: [AGGRO, BIG], facts_loader=lambda: dict(FACTS),
                   parser=lambda q: None, cache=deck_finder._EmbeddingCache(tmp_path / "e.db"))
    f._ensure_index()
    f._fill_thread.join(5)
    assert f.search("flyers")["vector_status"].startswith("off (embedding auth")


# --------------------------------------------------------------------------- #
# Find a card + editable style meanings                                        #
# --------------------------------------------------------------------------- #

CARD_FACTS = {
    **FACTS,
    "raider": CardFacts("Raider", "Minion", 2, "Charge", elements="Fire", attack=3),
    "ember": CardFacts("Ember", "Magic", 1, "Deal 3 damage to target unit.", elements="Fire"),
    "tide": CardFacts("Tide", "Minion", 2, "", elements="Water", attack=2),
    "dragon": CardFacts("Dragon", "Minion", 7, "Airborne", elements="Fire", attack=7),
    "sorcerer": CardFacts("Sorcerer", "Avatar", 0, ""),
}


def _card_finder(monkeypatch, spec):
    from services.card_finder import CardFinder
    _finder(monkeypatch)
    full = {k: [] for k in ("avatars", "elements", "avoid_elements", "styles", "keywords", "cards")}
    full.update(spec)
    f = DeckFinder(loader=lambda: [AGGRO, BIG], facts_loader=lambda: dict(CARD_FACTS), parser=lambda q: full)
    return CardFinder(finder=f)


def test_card_finder_aggro_fire(monkeypatch):
    res = _card_finder(monkeypatch, {"styles": ["aggro"], "elements": ["Fire"]}).search("i want to find agro cards in fire")
    names = [c["name"] for c in res["cards"]]
    # Cards played in public decks come first, then unplayed ones by fit
    assert res["cards"][0]["decks"] >= 1
    assert names.index("Raider") < names.index("Ember")  # cheap, hits hard, Charge
    assert "Dragon" not in names and "Tide" not in names and "Sorcerer" not in names
    raider = res["cards"][names.index("Raider")]
    assert raider["page"] == "/card/Raider" and raider["type"] == "Minion" and raider["elements"] == ["Fire"]
    assert any("Aggro" in r for r in raider["reasons"])


def test_card_finder_popular_cards_first(monkeypatch):
    many = [_deck(f"d{i}", "Spark deck", "Sorcerer", {"Fire"}, [("Spark", 3), ("Ember", 3)], player=f"P{i}") for i in range(5)]
    from services.card_finder import CardFinder
    _finder(monkeypatch)
    spec = {"avatars": [], "elements": ["Fire"], "avoid_elements": [], "styles": ["aggro"], "keywords": [], "cards": []}
    f = DeckFinder(loader=lambda: [AGGRO, BIG, *many], facts_loader=lambda: dict(CARD_FACTS), parser=lambda q: spec)
    names = [c["name"] for c in CardFinder(finder=f).search("aggro fire cards")["cards"]]
    assert names.index("Ember") < names.index("Raider")  # played in 5 decks beats a better fit nobody plays


def test_card_finder_keywords_and_popularity(monkeypatch):
    res = _card_finder(monkeypatch, {"keywords": ["Airborne"]}).search("flyers")
    names = [c["name"] for c in res["cards"]]
    assert set(names) == {"Imp", "Bat", "Dragon"}
    assert res["cards"][0]["decks"] >= 1  # played in public decks breaks the tie


def test_card_finder_avoid_and_hint(monkeypatch):
    res = _card_finder(monkeypatch, {"styles": ["big"], "avoid_elements": ["Fire"]}).search("big cards no fire")
    assert "Dragon" not in [c["name"] for c in res["cards"]]
    empty = _card_finder(monkeypatch, {}).search("qqqq zzzz")
    assert empty["cards"] == [] and empty["hint"]


def test_style_definitions_edit_changes_card_results(monkeypatch):
    import services.style_definitions as sd
    finder = _card_finder(monkeypatch, {"styles": ["aggro"]})
    assert "Dragon" not in [c["name"] for c in finder.search("aggro cards")["cards"]]
    sd.save_definition("aggro", {"max_cost": "8", "keywords": "Airborne, Bogus", "description": "Hit hard"}, "Bruce")
    d = sd.get_definitions()["aggro"]
    assert d["edited"] and d["max_cost"] == 8 and d["keywords"] == ["Airborne"] and d["updated_by"] == "Bruce"
    assert "Dragon" in [c["name"] for c in finder.search("aggro cards")["cards"]]
    assert "aggro = Hit hard" in deck_finder.system_prompt()
    sd.reset_definition("aggro")
    assert sd.get_definitions()["aggro"]["max_cost"] == 3 and not sd.get_definitions()["aggro"]["edited"]


def test_card_finder_endpoint_and_admin_styles(client, monkeypatch, admin_session):
    import routes.api.site_search as route
    import services.card_finder as cf
    finder = _card_finder(monkeypatch, {"styles": ["aggro"], "elements": ["Fire"]})
    monkeypatch.setattr(cf, "get_card_finder", lambda: finder)
    route._hits.clear()
    body = client.get("/api/search/cards?q=aggro%20fire%20cards").get_json()
    assert "Raider" in [c["name"] for c in body["cards"]]
    assert search_history.get_history().summary()["recent"][0]["kind"] == "cards"
    styles = client.get("/api/admin/search-styles").get_json()
    assert "aggro" in styles["styles"] and "Charge" in styles["keywords"]
    r = client.put("/api/admin/search-styles/aggro", json={"max_cost": 2})
    assert r.status_code == 200 and r.get_json()["definition"]["max_cost"] == 2
    assert client.delete("/api/admin/search-styles/aggro").get_json()["definition"]["max_cost"] == 3
    assert client.put("/api/admin/search-styles/nope", json={}).status_code == 404
    route._hits.clear()


def test_admin_styles_need_admin(client):
    assert client.get("/api/admin/search-styles").status_code in (401, 403)
    assert client.put("/api/admin/search-styles/aggro", json={}).status_code in (401, 403)


def test_style_meaning_change_forgets_saved_readings(monkeypatch, tmp_path):
    calls = []

    def parser(q):
        calls.append(q)
        return {"avatars": [], "elements": [], "avoid_elements": [], "styles": ["aggro"], "keywords": [], "cards": []}

    _finder(monkeypatch)
    hist = search_history.SearchHistory(tmp_path / "h.db")
    f = DeckFinder(loader=lambda: [AGGRO, BIG], facts_loader=lambda: dict(FACTS), parser=parser, history=hist)
    f.search("fast decks")
    f.search("fast decks")
    assert calls == ["fast decks"]
    f.forget_readings("control")  # other style: kept
    f.search("fast decks")
    assert calls == ["fast decks"]
    f.forget_readings("aggro")
    f.search("fast decks")
    assert calls == ["fast decks", "fast decks"]


def test_show_more_pages_never_repeat(client, monkeypatch):
    import routes.api.site_search as route
    import services.card_finder as cf
    finder = _card_finder(monkeypatch, {"styles": ["aggro"]})
    monkeypatch.setattr(cf, "get_card_finder", lambda: finder)
    route._hits.clear()
    everything = [c["name"] for c in client.get("/api/search/cards?q=aggro%20cards&limit=30").get_json()["cards"]]
    first = client.get("/api/search/cards?q=aggro%20cards&limit=2").get_json()
    second = client.get("/api/search/cards?q=aggro%20cards&limit=2&offset=2").get_json()
    assert first["more"] is True and first["offset"] == 0
    names = [c["name"] for c in first["cards"] + second["cards"]]
    assert names == everything[:4] and len(set(names)) == 4
    last = client.get(f"/api/search/cards?q=aggro%20cards&limit=2&offset={len(everything) - 1}").get_json()
    assert last["more"] is False and len(last["cards"]) == 1
    # a "Show more" page is not saved as a new search
    kinds = [r["query"] for r in search_history.get_history().summary()["recent"]]
    assert kinds.count("aggro cards") == 2  # the two first-page calls only
    route._hits.clear()


# --------------------------------------------------------------------------- #
# Visitors never wait minutes (performance review, 2026-12-18)                 #
# --------------------------------------------------------------------------- #

def test_slow_finder_answers_still_loading(client, monkeypatch):
    import routes.api.site_search as route
    import services.player_finder as pf
    from services import search_history
    gate = _threading.Event()

    def slow_search(q, limit):
        gate.wait(5)
        return {"query": q, "mode": "keywords", "players": []}

    monkeypatch.setattr(pf, "get_player_finder", lambda: SimpleNamespace(search=slow_search))
    monkeypatch.setattr(route, "SEARCH_TIME_LIMIT", 0.2)
    route._hits.clear()
    started = _time.time()
    body = client.get("/api/search/players?q=big%20late%20game%20players").get_json()
    gate.set()
    assert _time.time() - started < 2
    assert body["mode"] == "loading" and body["players"] == []
    assert body["hint"] == route.STILL_LOADING_HINT
    assert not search_history.get_history().summary()["recent"]  # not logged as a search
    route._hits.clear()


def test_slow_site_search_answers_still_loading(client, monkeypatch):
    import routes.api.site_search as route
    gate = _threading.Event()

    def slow(q, types, limit):
        gate.wait(5)
        return {"query": q, "groups": {}}

    monkeypatch.setattr(route, "search_site", slow)
    monkeypatch.setattr(route, "SEARCH_TIME_LIMIT", 0.2)
    body = client.get("/api/search?q=pathfinder").get_json()
    gate.set()
    assert body["mode"] == "loading" and body["groups"] == {}


def _affinity_with(players):
    import services.player_affinity as pa
    aff = pa.PlayerAffinity()

    def build():
        aff.players = dict(players)
        aff.by_avatar = {"pathfinder": [{"user_id": "1"}]}
        aff.by_card = {}
    aff._build = build
    return aff


def test_player_data_is_saved_and_a_new_worker_loads_it(monkeypatch):
    first = _affinity_with(PLAYERS)
    first.ensure()  # builds and saves
    second = _affinity_with({})
    second._build = lambda: (_ for _ in ()).throw(AssertionError("should load the saved copy"))
    second.ensure()
    assert second.players == PLAYERS
    assert second.by_avatar == {"pathfinder": [{"user_id": "1"}]}


def test_stale_saved_player_data_is_served_while_it_refreshes(monkeypatch):
    import pickle

    import services.player_affinity as pa
    first = _affinity_with(PLAYERS)
    first.ensure()
    path = pa.PlayerAffinity._saved_path()
    saved = pickle.loads(path.read_bytes())
    saved["at"] -= pa.TTL_SECONDS + 60  # saved over 30 minutes ago
    path.write_bytes(pickle.dumps(saved))

    gate = _threading.Event()
    rebuilt = _threading.Event()
    second = _affinity_with({})

    def slow_build():
        gate.wait(5)
        second.players = {"9": {"user_id": "9"}}
        rebuilt.set()
    second._build = slow_build
    started = _time.time()
    second.ensure()  # the old copy now, the refresh in the background
    assert _time.time() - started < 1
    assert second.players == PLAYERS
    gate.set()
    assert rebuilt.wait(5)
    for _ in range(50):
        if not second._lock.locked():
            break
        _time.sleep(0.05)


def test_player_profiles_refresh_in_background(monkeypatch):
    f = _player_finder(monkeypatch, {"styles": ["aggro"]})
    finder, aff = f._sources()
    old = f._card_profiles(finder, aff)
    assert set(old) == set(PLAYERS)
    gate = _threading.Event()
    real = f._rebuild

    def slow(*args):
        gate.wait(5)
        real(*args)
    f._rebuild = slow
    aff.players = {**PLAYERS, "4": {**PLAYERS["1"], "user_id": "4"}}  # affinity rebuilt
    started = _time.time()
    assert f._card_profiles(finder, aff) is old  # no waiting
    assert _time.time() - started < 1
    gate.set()
    for _ in range(50):
        if "4" in f._profiles:
            break
        _time.sleep(0.05)
    assert "4" in f._profiles
