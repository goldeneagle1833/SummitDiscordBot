"""OBS stream overlay API (routes/api/stream_overlay.py)."""

import pytest

import services.stream_overlay as overlay_service
from repositories.card_catalog import CardCatalogRepository

CARDS = {"apprentice wizard": "Apprentice Wizard", "pathfinder": "Pathfinder", "east-west dragon": "East-West Dragon"}


@pytest.fixture(autouse=True)
def fake_catalog(monkeypatch):
    def get_card(self, name):
        hit = CARDS.get(str(name).lower())
        return {"name": hit} if hit else None

    monkeypatch.setattr(CardCatalogRepository, "get_card", get_card)
    monkeypatch.setattr(overlay_service, "_last_hover_write", 0.0)


def _key(admin_client):
    resp = admin_client.get("/api/stream-overlay/admin")
    assert resp.status_code == 200
    return resp.get_json()["key"]


class TestAuth:
    def test_admin_view_needs_admin(self, client, user_session):
        assert user_session.get("/api/stream-overlay/admin").status_code in (401, 403)
        assert user_session.post("/api/stream-overlay/admin", json={"hidden": True}).status_code in (401, 403)
        assert user_session.post("/api/stream-overlay/admin/rotate-key").status_code in (401, 403)

    def test_state_needs_key(self, client):
        assert client.get("/api/stream-overlay/state").status_code == 401
        assert client.get("/api/stream-overlay/state?key=nope").status_code == 401

    def test_hover_needs_key(self, client):
        assert client.post("/api/stream-overlay/hover", json={"card": "Pathfinder"}).status_code == 401

    def test_rotated_key_stops_old_one(self, admin_session):
        old = _key(admin_session)
        new = admin_session.post("/api/stream-overlay/admin/rotate-key").get_json()["key"]
        assert new != old
        assert admin_session.get(f"/api/stream-overlay/state?key={old}").status_code == 401
        assert admin_session.get(f"/api/stream-overlay/state?key={new}").status_code == 200


class TestHover:
    def test_hover_shows_card_from_catalog(self, admin_session):
        key = _key(admin_session)
        resp = admin_session.post("/api/stream-overlay/hover", json={"key": key, "card": "apprentice wizard"})
        assert resp.get_json() == {"shown": True, "card": "Apprentice Wizard"}
        state = admin_session.get(f"/api/stream-overlay/state?key={key}").get_json()["state"]
        assert state["card"]["name"] == "Apprentice Wizard"
        assert state["card"]["source"] == "hover"

    def test_pso_label_extras_are_dropped(self, admin_session):
        key = _key(admin_session)
        resp = admin_session.post("/api/stream-overlay/hover", json={"key": key, "card": "Pathfinder, tapped"})
        assert resp.get_json()["card"] == "Pathfinder"

    def test_key_in_header(self, admin_session):
        key = _key(admin_session)
        resp = admin_session.post("/api/stream-overlay/hover", json={"card": "Pathfinder"},
                                  headers={"X-Overlay-Key": key})
        assert resp.get_json()["shown"] is True

    def test_unknown_text_never_reaches_the_stream(self, admin_session):
        key = _key(admin_session)
        for junk in ("Card back", "<script>", "", None, 42, "x" * 500):
            resp = admin_session.post("/api/stream-overlay/hover", json={"key": key, "card": junk})
            assert resp.status_code == 200
            assert resp.get_json()["shown"] is False
        state = admin_session.get(f"/api/stream-overlay/state?key={key}").get_json()["state"]
        assert state["card"] is None

    def test_pso_origin_gets_cors(self, admin_session):
        key = _key(admin_session)
        resp = admin_session.post("/api/stream-overlay/hover", json={"key": key, "card": "Pathfinder"},
                                  headers={"Origin": "https://playsorceryonline.com"})
        assert resp.headers["Access-Control-Allow-Origin"] == "https://playsorceryonline.com"
        other = admin_session.post("/api/stream-overlay/hover", json={"key": key, "card": "Pathfinder"},
                                   headers={"Origin": "https://evil.example"})
        assert "Access-Control-Allow-Origin" not in other.headers

    def test_preflight(self, client):
        resp = client.options("/api/stream-overlay/hover", headers={"Origin": "https://playsorcery.online"})
        assert resp.status_code == 200


class TestStatePolling:
    def test_unchanged_version_is_short(self, admin_session):
        key = _key(admin_session)
        first = admin_session.get(f"/api/stream-overlay/state?key={key}").get_json()
        assert "state" in first
        again = admin_session.get(f"/api/stream-overlay/state?key={key}&v={first['version']}").get_json()
        assert again["unchanged"] is True and "state" not in again
        admin_session.post("/api/stream-overlay/admin", json={"hidden": True})
        changed = admin_session.get(f"/api/stream-overlay/state?key={key}&v={first['version']}").get_json()
        assert changed["state"]["hidden"] is True

    def test_defaults(self, admin_session):
        key = _key(admin_session)
        state = admin_session.get(f"/api/stream-overlay/state?key={key}").get_json()["state"]
        assert state["players"] == [None, None]
        assert state["settings"]["hold_seconds"] == 8
        assert state["period"] == "lifetime"


class TestAdminUpdate:
    def test_manual_card_players_settings(self, admin_session):
        resp = admin_session.post("/api/stream-overlay/admin", json={
            "card": "east-west dragon",
            "players": [{"id": "123", "name": "Yellow Knight", "avatar": "Pathfinder"},
                        {"id": "456", "name": "Sirmurrmurr", "avatar": "Druid"}],
            "period": "8",
            "title": "Season 8 Finals",
            "settings": {"hold_seconds": 500, "show_stats": False},
        })
        assert resp.status_code == 200
        state = resp.get_json()["state"]
        assert state["card"]["name"] == "East-West Dragon"
        assert state["card"]["source"] == "manual"
        assert state["players"][0]["name"] == "Yellow Knight"
        assert state["players"][1]["avatar"] == "Druid"
        assert state["period"] == "8"
        assert state["settings"]["hold_seconds"] == overlay_service.HOLD_MAX
        assert state["settings"]["show_stats"] is False

    def test_clear_card(self, admin_session):
        admin_session.post("/api/stream-overlay/admin", json={"card": "Pathfinder"})
        state = admin_session.post("/api/stream-overlay/admin", json={"card": None}).get_json()["state"]
        assert state["card"] is None

    @pytest.mark.parametrize("body", [
        {"card": "Not A Card"},
        {"players": "nope"},
        {"players": [{}, {}, {}]},
        {"period": "8; DROP"},
        {"settings": {"hold_seconds": "soon"}},
        ["not", "an", "object"],
    ])
    def test_bad_input(self, admin_session, body):
        assert admin_session.post("/api/stream-overlay/admin", json=body).status_code == 400

    def test_bad_player_ids_are_dropped(self, admin_session):
        state = admin_session.post("/api/stream-overlay/admin", json={
            "players": [{"id": "../etc", "name": "x"}, {"id": "google_99", "name": "G"}],
        }).get_json()["state"]
        assert state["players"][0] is None
        assert state["players"][1]["id"] == "google_99"


class TestMatchScore:
    def test_defaults_and_update(self, admin_session):
        key = _key(admin_session)
        state = admin_session.get(f"/api/stream-overlay/state?key={key}").get_json()["state"]
        assert state["match"] == {"game": 1, "best_of": 3, "score": [0, 0]}
        state = admin_session.post("/api/stream-overlay/admin", json={"match": {"game": 2, "score": [1, 0]}}).get_json()["state"]
        assert state["match"] == {"game": 2, "best_of": 3, "score": [1, 0]}

    def test_clamped(self, admin_session):
        state = admin_session.post("/api/stream-overlay/admin", json={"match": {"game": 9, "score": [5, -2]}}).get_json()["state"]
        assert state["match"]["game"] == 3
        assert state["match"]["score"] == [2, 0]

    @pytest.mark.parametrize("match", [{"best_of": 4}, {"score": [1]}, {"game": "two"}, "x"])
    def test_bad(self, admin_session, match):
        assert admin_session.post("/api/stream-overlay/admin", json={"match": match}).status_code == 400


class TestClickMode:
    def test_click_mode_ignores_hovers(self, admin_session):
        key = _key(admin_session)
        admin_session.post("/api/stream-overlay/admin", json={"settings": {"trigger": "click"}})
        hover = admin_session.post("/api/stream-overlay/hover", json={"key": key, "card": "Pathfinder"}).get_json()
        assert hover == {"shown": False, "reason": "click mode"}
        click = admin_session.post("/api/stream-overlay/hover", json={"key": key, "card": "Pathfinder", "via": "click"}).get_json()
        assert click["shown"] is True
        state = admin_session.get(f"/api/stream-overlay/state?key={key}").get_json()["state"]
        assert state["card"]["source"] == "click"

    def test_hover_mode_takes_clicks_too(self, admin_session):
        key = _key(admin_session)
        resp = admin_session.post("/api/stream-overlay/hover", json={"key": key, "card": "Pathfinder", "via": "click"})
        assert resp.get_json()["shown"] is True

    def test_bad_trigger(self, admin_session):
        assert admin_session.post("/api/stream-overlay/admin", json={"settings": {"trigger": "wiggle"}}).status_code == 400
