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
