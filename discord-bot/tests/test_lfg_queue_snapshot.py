"""LFG queue saved on stop and loaded on start (cogs/lfg/queue_snapshot.py)."""

import datetime

from cogs.lfg import queue_snapshot


def _queue():
    joined = datetime.datetime(2026, 12, 24, 18, 0, 0)
    return {
        111: {"queues": {
            "ranked": {"timestamp": joined, "timeframe": 30, "deck_url": "https://x/1",
                       "origin": "discord", "voice": "either", "voice_flexible": True,
                       "queued_since": joined - datetime.timedelta(minutes=3)},
            "unranked": {"timestamp": joined, "timeframe": 60, "deck_url": None,
                         "origin": "pso", "voice": "no_voice"},
        }},
        222: {"queues": {
            "limited": {"timestamp": joined, "timeframe": 45, "deck_url": "d", "run_id": 7,
                        "ladder_info": {"challenge_id": "c1", "guild_id": 5}},
        }},
    }


def test_round_trip_keeps_every_field(tmp_path):
    db = tmp_path / "match_records.db"
    q = _queue()
    assert queue_snapshot.save(db, q, now=1000.0) == 2
    loaded = queue_snapshot.load(db, now=1060.0)
    assert loaded == q
    assert isinstance(loaded[111]["queues"]["ranked"]["timestamp"], datetime.datetime)


def test_snapshot_is_used_once(tmp_path):
    db = tmp_path / "match_records.db"
    queue_snapshot.save(db, _queue(), now=1000.0)
    assert queue_snapshot.load(db, now=1001.0)
    assert queue_snapshot.load(db, now=1002.0) == {}


def test_old_snapshot_is_ignored(tmp_path):
    db = tmp_path / "match_records.db"
    queue_snapshot.save(db, _queue(), now=1000.0)
    assert queue_snapshot.load(db, now=1000.0 + queue_snapshot.MAX_AGE_SECONDS + 1) == {}


def test_no_snapshot_gives_empty_queue(tmp_path):
    assert queue_snapshot.load(tmp_path / "match_records.db") == {}


def test_entry_that_cannot_be_saved_is_skipped_not_fatal(tmp_path):
    db = tmp_path / "match_records.db"
    q = _queue()
    q[333] = {"queues": {"ranked": {"timestamp": datetime.datetime.now(), "timeframe": 5,
                                    "thing": object()}}}
    assert queue_snapshot.save(db, q) == 2
    assert 333 not in queue_snapshot.load(db)


def test_restore_keeps_a_newer_entry():
    live = {111: {"queues": {"casual": {"timestamp": datetime.datetime.now(), "timeframe": 10}}}}
    restored = queue_snapshot.restore_into(live, _queue())
    assert restored == 1
    assert list(live[111]["queues"]) == ["casual"]   # re-queued already: untouched
    assert "limited" in live[222]["queues"]


def test_restored_entries_expire_normally():
    """An entry whose time ran out while the bot was down is dropped by the usual check."""
    from cogs.lfg.cog import LFGCog
    old = datetime.datetime.now() - datetime.timedelta(minutes=31)
    assert not LFGCog._queue_entry_active({"timestamp": old, "timeframe": 30}, datetime.datetime.now())
