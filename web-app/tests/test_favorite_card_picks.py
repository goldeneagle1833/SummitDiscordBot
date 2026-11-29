"""Admin Favorite Card Picks: card counts only, never who picked what."""

import pytest

from repositories.user_profiles import UserProfileRepository

URL = "/api/admin/favorite-card-picks"


@pytest.fixture(autouse=True)
def images(monkeypatch):
    import utils.card_images
    monkeypatch.setattr(utils.card_images, "resolve_card_image", lambda name: f"{name.lower()}.png")


def _login(client, uid):
    with client.session_transaction() as sess:
        sess["user_id"] = uid
        sess["username"] = uid


def _card(name):
    return {"name": name, "image": "old.png"}


def test_admin_only(client, match_db):
    assert client.get(URL).status_code in (401, 403)
    _login(client, "someone")
    assert client.get(URL).status_code == 403


def test_counts_each_card_once_per_player(client, match_db):
    repo = UserProfileRepository(match_db)
    for uid in ("111", "222", "333", "google_444"):
        repo.upsert_profile(uid, f"Player {uid}")
    repo.set_showcase("111", {"favorite_card": _card("Sinkhole"), "least_favorite_card": _card("Pudge Butcher")})
    repo.set_showcase("222", {"favorite_card": _card("Sinkhole"), "bio": "hi"})
    repo.set_showcase("333", {"least_favorite_card": _card("Pudge Butcher")})
    repo.set_showcase("444", {"favorite_card": _card("Abundance")})
    _login(client, "admin_user_1")
    body = client.get(URL).get_json()
    assert body["favorite"] == [
        {"name": "Sinkhole", "count": 2, "image": "sinkhole.png"},
        {"name": "Abundance", "count": 1, "image": "abundance.png"},
    ]
    assert body["least_favorite"] == [{"name": "Pudge Butcher", "count": 2, "image": "pudge butcher.png"}]
    assert body["favorite_players"] == 3 and body["least_favorite_players"] == 2
    assert "111" not in str(body) and "Player" not in str(body) and "hi" not in str(body)
