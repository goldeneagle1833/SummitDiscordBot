"""Evenly matched win rate tally (services/rating_parity.py)."""

from services import rating_parity as rp


def test_buckets_use_the_actual_rating_gap_not_brackets():
    t = rp.new_tally()
    rp.add_game(t, 1599, 1600, True)   # different 100-point brackets, 1 apart: even
    rp.add_game(t, 1500, 1600, False)  # exactly 100 apart: still even
    rp.add_game(t, 1600, 1499, True)   # 101 below: vs lower rated
    rp.add_game(t, 1400, 1501, False)  # 101 above: vs higher rated
    s = rp.summarize(t)
    assert (s["even"]["wins"], s["even"]["losses"]) == (1, 1)
    assert (s["lower"]["wins"], s["lower"]["losses"]) == (1, 0)
    assert (s["higher"]["wins"], s["higher"]["losses"]) == (0, 1)
    assert s["overall"]["total"] == 4
    assert s["even"]["share"] == 50.0
    assert s["gap_boost"] == 0.0


def test_gap_boost_and_sample_labels():
    t = rp.new_tally()
    for _ in range(60):
        rp.add_game(t, 1700, 1400, True)
    for i in range(100):
        rp.add_game(t, 1600, 1600, i < 50)
    s = rp.summarize(t)
    assert s["even"]["win_rate"] == 50.0
    assert s["overall"]["win_rate"] == 68.8
    assert s["gap_boost"] == 18.8
    assert s["sample"] == "rough"
    assert s["margin"] == 10
    assert rp.sample_label(79) == "thin"
    assert rp.sample_label(200) == "solid"


def test_empty_tally_has_no_rates():
    s = rp.summarize(rp.new_tally())
    assert s["even"]["win_rate"] is None
    assert s["gap_boost"] is None
    assert s["margin"] is None
    assert s["sample"] == "thin"
