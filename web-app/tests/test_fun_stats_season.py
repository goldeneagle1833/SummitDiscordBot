"""Fun Stats: season snapshot numbers and public card picks (counts only)."""

import json

import pytest

from repositories.user_profiles import UserProfileRepository
from routes.api.fun_stats import _compute_season_snapshot


def _deck(avatar):
    return json.dumps({"avatar": [{"name": avatar}]})


def _row(w, l, ts, wa, la, wf=None, lf=None):
    return {
        "winner_id": w, "losser_id": l, "timestamp": ts,
        "json_deck_data_winner": _deck(wa), "json_deck_data_loser": _deck(la),
        "winner_went_first": wf, "loser_went_first": lf,
    }


def test_snapshot_empty():
    assert _compute_season_snapshot([]) is None


def test_snapshot_numbers():
    rows = [
        _row(1, 2, "2026-11-14T10:00:00", "Seer", "Seer", "y", "n"),       # first won, mirror
        _row(2, 3, "2026-11-14T11:00:00", "Seer", "Sparkmage", "Yes", "No"),  # first won
        _row(3, 1, "2026-11-15T09:00:00", "Pathfinder", "Seer", None, "y"),  # loser went first -> second won
        _row(1, 3, "2026-11-16T09:00:00", "Seer", "Pathfinder"),             # no turn data
    ]
    s = _compute_season_snapshot(rows)
    assert s["games"] == 4 and s["players"] == 3
    assert s["going_first"] == {"games": 3, "wins": 2, "win_rate": 66.7}
    assert s["top_avatar"] == {"name": "Seer", "games": 5}
    assert s["mirror_rate"] == 25.0
    assert s["busiest_day"] == {"date": "2026-11-14", "games": 2}
    assert s["first_date"] == "2026-11-14" and s["last_date"] == "2026-11-16"
    assert s["games_per_day"] == 1.3


@pytest.fixture
def images(monkeypatch):
    import utils.card_images
    monkeypatch.setattr(utils.card_images, "resolve_card_image", lambda name: f"{name.lower()}.png")


def test_card_picks_public_counts_only(client, match_db, images):
    repo = UserProfileRepository(match_db)
    for uid in ("111", "222", "333"):
        repo.upsert_profile(uid, f"Player {uid}")
    card = lambda n: {"name": n, "image": "x.png"}
    repo.set_showcase("111", {"favorite_card": card("Sinkhole"), "least_favorite_card": card("Pudge Butcher"), "bio": "hello"})
    repo.set_showcase("222", {"favorite_card": card("Sinkhole")})
    repo.set_showcase("333", {"favorite_card": card("Abundance")})

    body = client.get("/api/fun-stats/card-picks").get_json()
    # Full list, most picked first, like the admin page
    assert body["favorite"] == [
        {"name": "Sinkhole", "count": 2, "image": "sinkhole.png"},
        {"name": "Abundance", "count": 1, "image": "abundance.png"},
    ]
    assert body["favorite_players"] == 3 and body["favorite_others"] == 0
    assert body["least_favorite"] == [{"name": "Pudge Butcher", "count": 1, "image": "pudge butcher.png"}]
    assert body["least_favorite_players"] == 1 and body["least_favorite_others"] == 0
    # Counts only, never who picked what
    text = str(body)
    assert "111" not in text and "Player" not in text and "hello" not in text


# ── Logged-in player's own spot ─────────────────────────────────────

from routes.api.fun_stats import _with_viewer


def _game(w, l, ts, minutes=20):
    return {
        "winner_id": w, "losser_id": l, "timestamp": ts,
        "winner_display_name": f"P{w}", "losser_display_name": f"P{l}",
        "json_deck_data_winner": _deck("Seer"), "json_deck_data_loser": _deck("Sparkmage"),
        "match_time": minutes, "winner_elo_change": 10, "loser_elo_change": -10,
        "winner_lifetime_elo_change": None, "loser_lifetime_elo_change": None,
    }


def _games():
    rows = []
    # Player 1 wins 12 in a row over 12 days, player 2 wins 3 in a row
    for i in range(12):
        rows.append(_game(1, 9, f"2026-11-{i + 1:02d}T10:00:00"))
    for i in range(3):
        rows.append(_game(2, 9, f"2026-11-{i + 1:02d}T11:00:00", 30))
    rows.append(_game(9, 2, "2026-11-05T12:00:00"))
    return rows


def test_no_viewer_has_no_me_and_no_ids():
    stats = _with_viewer(_games(), None)
    assert "me" not in stats
    assert "_pid" not in str(stats)
    assert stats["win_streaks"]["best"][0]["name"] == "P1"


def test_viewer_gets_own_rank_even_outside_top():
    stats = _with_viewer(_games(), "2")
    me = stats["me"]
    assert me["win_streak_best"]["rank"] == 2 and me["win_streak_best"]["best_streak"] == 3
    assert me["most_active"]["rank"] == 3 and me["most_active"]["games"] == 4
    assert me["rival"] == {"opponent_name": "P9", "encounters": 4, "wins": 3, "losses": 1}
    assert me["match_duration"]["average_minutes"] == 27.5
    assert me["win_streak_active"] is None
    assert "_pid" not in str(stats)


def test_logged_in_response_not_cacheable(client, match_db):
    with client.session_transaction() as sess:
        sess["user_id"] = "111"
    r = client.get("/api/fun-stats?event=all")
    assert r.status_code == 200
    assert "no-store" in r.headers.get("Cache-Control", "")
    assert "me" in r.get_json()["stats"]
