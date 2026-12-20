"""Casual queue meta deck check (services/meta_deck_check.py + its API route)."""

import datetime

import pytest

from repositories.archetype_decks import ArchetypeDeck, TournamentEntry
from services import deck_archetypes, meta_deck_check

TODAY = datetime.date(2026, 12, 20)
RECENT = (TODAY - datetime.timedelta(days=10)).isoformat()
OLD = (TODAY - datetime.timedelta(days=200)).isoformat()


def _cards(prefix, n=40):
    return [f"{prefix} {i}" for i in range(n)]


def _deck(key, avatar, elements, cards, *, date=RECENT, placement=1, top8=True, event="Cornerstone Milano"):
    entry = TournamentEntry(
        event=event, date=date, player="someone", placement=placement,
        top8=top8, top_cut=top8, event_size=32,
    )
    return ArchetypeDeck(
        key=key, name=f"{avatar} list", url=None, avatar=avatar, elements=elements,
        cards={"spellbook": {c: 1 for c in cards}, "atlas": {}, "collection": {}},
        entries=[entry],
    )


def _snapshot(decks):
    return deck_archetypes.build_snapshot(decks, {"source": "tournament"})


def _filters():
    return meta_deck_check._filters(TODAY)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for name in ("META_DECK_THRESHOLD", "META_DECK_WINDOW_DAYS", "META_DECK_TOP_AVATARS",
                 "META_DECK_ARCHETYPES_PER_AVATAR"):
        monkeypatch.delenv(name, raising=False)
    meta_deck_check.clear_cache()
    yield
    meta_deck_check.clear_cache()


def test_best_avatars_ranked_by_top8_finishes(monkeypatch):
    monkeypatch.setenv("META_DECK_TOP_AVATARS", "2")
    decks = [
        _deck("a1", "Archimago", "Air / Water", _cards("Archi")),
        _deck("a2", "Archimago", "Air / Water", _cards("Archi"), event="Raid on Barcelona"),
        _deck("p1", "Pathfinder", "Fire", _cards("Path")),
        _deck("s1", "Seer", "Water", _cards("Seer"), placement=12, top8=False),  # no Top 8
        _deck("d1", "Druid", "Earth", _cards("Druid"), date=OLD),  # outside the window
    ]
    meta_list = meta_deck_check.build_meta_list(_snapshot(decks), _filters())
    assert [a["avatar"] for a in meta_list.avatars] == ["Archimago", "Pathfinder"]
    assert meta_list.avatars[0]["top8"] == 2
    assert {d.avatar for d in meta_list.decks} == {"Archimago", "Pathfinder"}


def test_only_top_avatars_are_meta(monkeypatch):
    monkeypatch.setenv("META_DECK_TOP_AVATARS", "1")
    decks = [
        _deck("a1", "Archimago", "Air / Water", _cards("Archi")),
        _deck("a2", "Archimago", "Air / Water", _cards("Archi"), event="Raid"),
        _deck("p1", "Pathfinder", "Fire", _cards("Path")),
    ]
    meta_list = meta_deck_check.build_meta_list(_snapshot(decks), _filters())
    assert meta_deck_check.check_deck(_cards("Archi"), meta_list)["meta"] is True
    # A Top 8 deck, but Pathfinder is not one of the best Avatars
    assert meta_deck_check.check_deck(_cards("Path"), meta_list)["meta"] is False


def test_best_archetypes_per_avatar(monkeypatch):
    monkeypatch.setenv("META_DECK_ARCHETYPES_PER_AVATAR", "1")
    decks = [
        _deck("a1", "Archimago", "Air / Water", _cards("AW")),
        _deck("a2", "Archimago", "Air / Water", _cards("AW"), event="Raid"),
        _deck("a3", "Archimago", "Earth / Fire", _cards("EF")),
    ]
    meta_list = meta_deck_check.build_meta_list(_snapshot(decks), _filters())
    assert meta_list.avatars[0]["archetypes"] == ["Archimago · Air / Water"]
    assert meta_deck_check.check_deck(_cards("AW"), meta_list)["meta"] is True
    assert meta_deck_check.check_deck(_cards("EF"), meta_list)["meta"] is False


def test_near_copy_matches_and_reports_the_deck():
    meta_list = meta_deck_check.build_meta_list(
        _snapshot([_deck("a1", "Archimago", "Air / Water", _cards("Archi"))]), _filters()
    )
    cards = _cards("Archi")[:-3] + ["Spice 1", "Spice 2", "Spice 3"]  # 37/43 = 0.86
    result = meta_deck_check.check_deck([c.upper() for c in cards], meta_list)
    assert result["meta"] is True
    assert result["match"]["percent"] == 86
    assert result["match"]["avatar"] == "Archimago"
    assert result["match"]["archetype"] == "Archimago · Air / Water"
    assert result["match"]["event"] == "Cornerstone Milano"


def test_homebrew_and_tiny_decks_are_not_meta():
    meta_list = meta_deck_check.build_meta_list(
        _snapshot([_deck("a1", "Archimago", "Air / Water", _cards("Archi"))]), _filters()
    )
    brew = _cards("Archi")[:20] + _cards("Brew", 20)
    assert meta_deck_check.check_deck(brew, meta_list) == {"meta": False, "threshold": 0.8, "match": None}
    assert meta_deck_check.check_deck(_cards("Archi", 5), meta_list)["meta"] is False


def test_threshold_from_env(monkeypatch):
    meta_list = meta_deck_check.build_meta_list(
        _snapshot([_deck("a1", "Archimago", "Air / Water", _cards("Archi"))]), _filters()
    )
    cards = _cards("Archi")[:-3] + ["Spice 1", "Spice 2", "Spice 3"]
    monkeypatch.setenv("META_DECK_THRESHOLD", "0.9")
    assert meta_deck_check.check_deck(cards, meta_list)["meta"] is False


def test_no_warning_while_deck_archetypes_builds(monkeypatch):
    monkeypatch.setattr(deck_archetypes, "get_snapshot", lambda source: None)
    assert meta_deck_check.check_deck(_cards("Archi"))["meta"] is False
    assert meta_deck_check.meta_summary()["status"] == "building"


def test_uses_tournament_snapshot_and_caches(monkeypatch):
    snapshot = _snapshot([_deck("a1", "Archimago", "Air / Water", _cards("Archi"),
                                date=datetime.date.today().isoformat())])
    asked = []

    def get_snapshot(source):
        asked.append(source)
        return snapshot

    monkeypatch.setattr(deck_archetypes, "get_snapshot", get_snapshot)
    first = meta_deck_check.current_meta_list()
    assert meta_deck_check.current_meta_list() is first
    assert set(asked) == {"tournament"}
    assert meta_deck_check.check_deck(_cards("Archi"))["meta"] is True
    summary = meta_deck_check.meta_summary()
    assert summary["avatars"][0]["avatar"] == "Archimago" and summary["decks"] == 1


@pytest.fixture
def live_meta(monkeypatch):
    snapshot = _snapshot([_deck("a1", "Archimago", "Air / Water", _cards("Archi"),
                                date=datetime.date.today().isoformat())])
    monkeypatch.setattr(deck_archetypes, "get_snapshot", lambda source: snapshot)


def test_route_needs_api_key(client, live_meta):
    response = client.post("/api/internal/meta-deck-check", json={"cards": _cards("Archi")})
    assert response.status_code == 401


def test_route_answers_with_key(client, live_meta):
    response = client.post(
        "/api/internal/meta-deck-check",
        json={"cards": _cards("Archi")},
        headers={"X-API-Key": "test-api-key-123"},
    )
    assert response.status_code == 200
    body = response.get_json()
    assert body["meta"] is True
    assert body["match"]["percent"] == 100


@pytest.mark.parametrize("payload", [{}, {"cards": "Card 1"}, {"cards": [1, 2]}, {"cards": ["x"] * 201}])
def test_route_rejects_bad_input(client, live_meta, payload):
    response = client.post(
        "/api/internal/meta-deck-check", json=payload, headers={"X-API-Key": "test-api-key-123"}
    )
    assert response.status_code == 400
