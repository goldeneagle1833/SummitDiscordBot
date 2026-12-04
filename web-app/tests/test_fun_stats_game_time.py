"""Fun Stats: average game time for each day (pure compute on match rows)."""

from routes.api.fun_stats import _compute_match_time_by_day


def _r(ts, minutes):
    return {"timestamp": ts, "match_time": minutes}


def test_empty_and_no_times():
    assert _compute_match_time_by_day([]) == []
    assert _compute_match_time_by_day([_r("2026-11-01T10:00:00", 0), _r(None, 20)]) == []


def test_daily_average_skips_out_of_range_times():
    rows = [
        _r("2026-11-01T10:00:00", 20),
        _r("2026-11-01T22:00:00", 30),
        _r("2026-11-01T23:00:00", 2),    # too short, ignored like the tile
        _r("2026-11-01T23:30:00", 500),  # left open, ignored
        _r("2026-11-02 09:00:00", 40),
    ]
    out = _compute_match_time_by_day(rows)
    assert [d["date"] for d in out] == ["2026-11-01", "2026-11-02"]
    assert out[0]["average_minutes"] == 25.0 and out[0]["games"] == 2
    assert out[1]["average_minutes"] == 40.0 and out[1]["games"] == 1
    # 7-day line weights by games: (20 + 30 + 40) / 3
    assert out[1]["rolling_average_minutes"] == 30.0


def test_rolling_window_is_seven_calendar_days():
    rows = [_r("2026-11-01T10:00:00", 10), _r("2026-11-07T10:00:00", 20), _r("2026-11-08T10:00:00", 30)]
    out = {d["date"]: d for d in _compute_match_time_by_day(rows)}
    assert out["2026-11-07"]["rolling_average_minutes"] == 15.0  # Nov 1-7
    assert out["2026-11-08"]["rolling_average_minutes"] == 25.0  # Nov 2-8, Nov 1 dropped
