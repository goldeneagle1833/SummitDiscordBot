"""The Deck Rec corpus is built once, saved, and loaded by other/new workers."""
from array import array

import pytest

import routes.api.deck_recommendations as rec
from repositories.deck_rec_repo import DeckRecord, MatchOutcomeIndex


def _deck(i, seed=False):
    return DeckRecord(
        deck_id=f"d{i}", deck_name=f"Deck {i}", avatar_name="Sparkmage", player_name="p",
        event_name="e", is_seed=seed, card_names=frozenset({"a", "b", f"c{i}"}), card_count=3,
        curiosa_url="",
    )


def _corpus():
    seeds, community = [_deck(1, True)], [_deck(2), _deck(3)]
    return rec.DeckCorpus(
        repo=None, seeds=seeds, community=community, clusters={"d1": community},
        community_index={"a": array("i", [0, 1])}, community_lengths=array("i", [3, 3]),
        outcomes=MatchOutcomeIndex(),
    )


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    import services.shared_stats_cache as ssc
    monkeypatch.setattr(ssc, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(rec, "_corpus_cache", None)
    monkeypatch.setattr(rec, "_corpus_cache_time", 0.0)
    monkeypatch.setattr(rec, "_corpus_refreshing", False)
    builds = []

    def build():
        builds.append(1)
        return _corpus()

    monkeypatch.setattr(rec, "_build_corpus", build)
    return builds


def test_first_worker_builds_and_saves_then_new_worker_loads_file(fresh):
    first = rec._load_and_cluster()
    assert len(fresh) == 1
    assert rec._corpus_path().exists()
    assert [d.deck_id for d in first.community] == ["d2", "d3"]

    rec._corpus_cache = None  # a new worker: nothing in memory
    second = rec._load_and_cluster()
    assert len(fresh) == 1  # no rebuild
    assert second.repo is not None
    assert [d.deck_id for d in second.clusters["d1"]] == ["d2", "d3"]
    assert second.clusters["d1"][0] is second.community[0]


def test_refresh_uses_fresh_file_from_another_worker(fresh):
    rec._load_and_cluster()
    corpus, age = rec._obtain_corpus()
    assert len(fresh) == 1 and age < rec._CORPUS_CACHE_TTL


def test_invalidate_discards_saved_copy(fresh):
    rec._load_and_cluster()
    rec._invalidate_cluster_cache()
    assert not rec._corpus_path().exists()
    rec._load_and_cluster()
    assert len(fresh) == 2


def test_unreadable_file_is_rebuilt(fresh):
    path = rec._corpus_path()
    path.parent.mkdir(parents=True)
    path.write_bytes(b"not a pickle")
    rec._load_and_cluster()
    assert len(fresh) == 1
