"""Home "New Top 8" promo slide uses the winning deck's Avatar art."""

import json
import time

from repositories.events import EventRepository


def _write_event(root, folder, decks):
    d = root / folder
    d.mkdir(parents=True)
    (d / f"{folder}top8.json").write_text(json.dumps(decks), encoding="utf-8")
    (root / "latest_event.json").write_text(json.dumps({
        "folder": folder,
        "added_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }), encoding="utf-8")


def _repo(root):
    repo = EventRepository()
    repo._events_dir = root
    return repo


def test_recent_event_has_winner_avatar(tmp_path):
    _write_event(tmp_path, "Raid On Barcelona 2026 12 13", [
        {"username": "a", "avatar": [{"name": "Archimago"}]},
        {"username": "b", "avatar": [{"name": "Pathfinder"}]},
    ])
    event = _repo(tmp_path).get_recent_event(hours=48)
    assert event["winner_avatar"] == "Archimago"


def test_recent_event_without_top8_file_has_no_avatar(tmp_path):
    (tmp_path / "Empty Event").mkdir()
    (tmp_path / "latest_event.json").write_text(json.dumps({
        "folder": "Empty Event", "added_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }), encoding="utf-8")
    event = _repo(tmp_path).get_recent_event(hours=48)
    assert event["winner_avatar"] is None


def test_recent_event_route_adds_image(client, monkeypatch, tmp_path):
    import repositories.events as events_mod
    import services.spotlight as spotlight
    _write_event(tmp_path, "Raid On Barcelona 2026 12 13", [
        {"username": "a", "avatar": [{"name": "Archimago"}]},
    ])
    orig_init = events_mod.EventRepository.__init__

    def init(self, *a, **kw):
        orig_init(self, *a, **kw)
        self._events_dir = tmp_path

    monkeypatch.setattr(events_mod.EventRepository, "__init__", init)
    monkeypatch.setattr(spotlight, "_find_avatar_image",
                        lambda name: f"/avatar-images/{name}.png" if name else None)
    data = client.get("/api/recent-event").get_json()
    assert data["event"]["image_url"] == "/avatar-images/Archimago.png"
