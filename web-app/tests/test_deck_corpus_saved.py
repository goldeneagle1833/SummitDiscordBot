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


def test_corpus_lasts_hours_not_minutes(fresh):
    assert rec._CORPUS_CACHE_TTL >= 3600
    rec._load_and_cluster()
    rec._corpus_cache_time -= 30 * 60  # half an hour later
    assert not rec._snapshot_stale()
    rec._load_and_cluster()
    assert len(fresh) == 1


def test_edit_on_another_worker_refreshes_this_one(fresh, monkeypatch):
    import os
    import time

    rec._load_and_cluster()
    built_at = time.time()
    # This worker's snapshot is ten minutes old when another worker edits.
    rec._corpus_cache_time -= 600
    os.utime(rec._corpus_path(), (built_at - 600, built_at - 600))
    stamp = rec._edit_stamp_path()
    stamp.touch()
    rec._discard_saved_corpus()
    assert rec._snapshot_stale()

    started = []
    monkeypatch.setattr(rec, "_refresh_corpus_async", lambda: started.append(1))
    rec._load_and_cluster()
    assert started == [1]

    # The rebuild after the edit is not stale again
    corpus, age = rec._obtain_corpus()
    rec._corpus_cache, rec._corpus_cache_time = corpus, time.monotonic() - age
    assert len(fresh) == 2
    assert not rec._snapshot_stale()


def test_saved_copy_from_before_an_edit_is_not_reused(fresh):
    import os
    import time

    rec._load_and_cluster()
    old = time.time() - 120
    os.utime(rec._corpus_path(), (old, old))
    rec._edit_stamp_path().touch()  # edit after the file was saved
    rec._obtain_corpus()
    assert len(fresh) == 2
