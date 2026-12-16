"""Fun Stats: Peak Activity Hours sends games per UTC hour for the browser to localise."""
import time

import pytest

from routes.api.fun_stats import _compute_activity_hours
from services.activity_hours import utc_hour, utc_hour_counts


@pytest.fixture()
def eastern_server(monkeypatch):
    """Pretend the server clock runs on US Eastern."""
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_empty_rows():
    assert _compute_activity_hours([]) == {"hours": [], "total": 0}


def test_server_local_slot_becomes_utc_hour(eastern_server):
    # Sun Dec 13 2026, 8 PM EST = Mon Dec 14, 01:00 UTC
    assert utc_hour("2026-12-13 20") * 3600 == 1797210000
    # Summer: Mon Oct 12 2026, 9 PM EDT = Tue Oct 13, 01:00 UTC
    assert utc_hour("2026-10-12 21") * 3600 == 1791853200


def test_counts_group_by_hour(eastern_server):
    rows = [
        {"timestamp": "2026-12-13 20:05:00"},
        {"timestamp": "2026-12-13T20:55:00"},  # same hour, ISO form
        {"timestamp": "2026-12-14 09:00:00"},
        {"timestamp": None},
        {"timestamp": "bad"},
    ]
    out = _compute_activity_hours(rows)
    assert out["total"] == 3
    assert out["hours"] == [[1797210000 // 3600, 2], [1797256800 // 3600, 1]]


def test_bad_slots_are_skipped():
    assert utc_hour_counts([("", 3), ("nope", 2)]) == []
