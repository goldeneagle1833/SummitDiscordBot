"""Fun Stats: Peak Activity Hours grid (pure compute on match rows)."""

from unittest import mock

from routes.api.fun_stats import _compute_activity_hours
import services.activity_hours as ah


def _eastern(slot):
    # Pretend the server runs on Eastern so slots map straight through
    from datetime import datetime
    d = datetime.strptime(slot, "%Y-%m-%d %H")
    return d.date().isoformat(), (d.weekday() + 1) % 7, d.hour


def test_empty_rows_give_empty_grid():
    out = _compute_activity_hours([])
    assert out["total"] == 0
    assert len(out["grid"]) == 7 and all(len(r) == 24 for r in out["grid"])


def test_counts_by_day_and_hour():
    rows = [
        {"timestamp": "2026-12-13 20:05:00"},  # Sunday 8 pm
        {"timestamp": "2026-12-13T20:55:00"},  # same hour, ISO form
        {"timestamp": "2026-12-14 09:00:00"},  # Monday 9 am
        {"timestamp": None},
        {"timestamp": "bad"},
    ]
    with mock.patch.object(ah, "eastern_slot", _eastern):
        out = _compute_activity_hours(rows)
    assert out["total"] == 3
    assert out["grid"][0][20] == 2
    assert out["grid"][1][9] == 1
