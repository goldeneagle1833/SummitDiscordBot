"""Fun Stats Win Streaks count ranked games only."""

from routes.api.fun_stats import _compute_win_streaks


def _row(w, l, ts, match_type="ranked"):
    return {
        "winner_id": w, "losser_id": l, "timestamp": ts,
        "winner_display_name": f"p{w}", "losser_display_name": f"p{l}",
        "match_type": match_type,
    }


def _active(streaks, pid):
    return next((e["current_streak"] for e in streaks["active"] if e["_pid"] == pid), 0)


def test_unranked_loss_does_not_break_ranked_streak():
    rows = [
        _row(1, 2, "2026-12-10T10:00:00"),
        _row(1, 3, "2026-12-11T10:00:00"),
        _row(4, 1, "2026-12-12T10:00:00", "unranked"),  # lost an Unranked game
        _row(1, 2, "2026-12-17T10:00:00"),
        _row(1, 3, "2026-12-19T10:00:00"),
    ]
    s = _compute_win_streaks(rows)
    assert _active(s, 1) == 4


def test_unranked_wins_do_not_add_to_streak():
    rows = [
        _row(1, 2, "2026-12-10T10:00:00"),
        _row(1, 3, "2026-12-11T10:00:00", "unranked"),
        _row(1, 2, "2026-12-12T10:00:00"),
    ]
    assert _active(_compute_win_streaks(rows), 1) == 2


def test_old_rows_without_match_type_still_count():
    rows = [
        _row(1, 2, "2026-10-10T10:00:00", None),
        _row(1, 3, "2026-10-11T10:00:00", None),
        _row(2, 1, "2026-10-12T10:00:00", None),
        _row(1, 3, "2026-10-13T10:00:00", None),
        _row(1, 2, "2026-10-14T10:00:00", None),
    ]
    s = _compute_win_streaks(rows)
    assert _active(s, 1) == 2
    assert s["best"] == [] or all(e["best_streak"] >= 3 for e in s["best"])
