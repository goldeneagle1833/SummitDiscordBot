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
    assert body["favorite"] == [{"name": "Sinkhole", "count": 2, "image": "sinkhole.png"}]
    assert body["favorite_players"] == 3 and body["favorite_others"] == 1
    # A card only one player picked is grouped, not listed
    assert body["least_favorite"] == []
    assert body["least_favorite_players"] == 1 and body["least_favorite_others"] == 1
    text = str(body)
    assert "111" not in text and "Player" not in text and "hello" not in text and "Abundance" not in text
