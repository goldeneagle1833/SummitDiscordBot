"""Tests for the Rainbow Foil Winners tab (services/rainbow_foils.py, GET /api/rainbow-foils)."""

import json
import sqlite3

import pytest


def _player(elo_db, user_id, name):
    conn = sqlite3.connect(str(elo_db))
    conn.execute("INSERT INTO overall_standings (user_id, user_display_name) VALUES (?, ?)", (user_id, name))
    conn.commit()
    conn.close()


def _badge(folder, avatar, user_id, event_name):
    from services import event_avatar_badges

    conn = event_avatar_badges._conn()  # real table layout
    conn.execute(
        "INSERT INTO event_avatar_badges (folder, avatar, user_id, event_name, awarded_at) VALUES (?, ?, ?, ?, ?)",
        (folder, avatar, user_id, event_name, "2026-12-01T00:00:00+00:00"),
    )
    conn.commit()
    conn.close()


DATA = {
    "events": [
        {
            "key": "realm-2026",
            "name": "Avatar of the Realm 2026 (Boston)",
            "year": 2026,
            "match": [["avataroftherealm", "2026"]],
            "winners": [
                {"avatar": "Sparkmage", "player": "Redwolf (Daniel H)"},
                {"avatar": "Druid", "player": "Cameron"},
                {"avatar": "Seer", "player": "Will(minorexplosion)19"},
                {"avatar": "Witch", "player": "Nobody Known"},
                {"avatar": "Necromancer", "player": "CJ", "user_id": "77"},
            ],
            "extra_players": [],
        },
        {
            "key": "vegas-2025",
            "name": "SGCCON Las Vegas Crossroads 2025",
            "year": 2025,
            "match": [["vegas", "2025"]],
            "winners": [
                {"avatar": "Battlemage", "player": None},
                {"avatar": "Sorcerer", "player": "Pete"},
            ],
            "extra_players": ["FBB-Beast (Mike V)"],
        },
    ]
}


@pytest.fixture()
def setup(client, elo_db, match_db, tmp_path, monkeypatch):
    import repositories.events
    import repositories.paper_links
    import webapp_config
    from services import paper_finishes, rainbow_foils

    root = tmp_path / "events"
    root.mkdir()
    vegas = root / "SCG Con Vegas 2025 Crossroads"
    vegas.mkdir()
    (vegas / "SCG Con Vegas 2025 Crossroadstop8.json").write_text(
        json.dumps([{"id": "d1", "name": "deck", "username": "x", "avatar": [{"name": "Sorcerer"}]}]),
        encoding="utf-8")
    path = tmp_path / "foils.json"
    path.write_text(json.dumps(DATA), encoding="utf-8")
    monkeypatch.setattr(repositories.events, "TOP_8_DIR", root)
    monkeypatch.setattr(repositories.paper_links, "MATCH_RECORDS_DB_PATH", match_db)
    monkeypatch.setattr(webapp_config, "MATCH_RECORDS_DB_PATH", match_db)
    monkeypatch.setattr(webapp_config, "ELO_DB_PATH", elo_db)
    monkeypatch.setattr(rainbow_foils, "DATA_PATH", path)
    paper_finishes.reset_cache()
    rainbow_foils.reset_cache()
    yield
    paper_finishes.reset_cache()
    rainbow_foils.reset_cache()


def test_name_parts():
    from services.rainbow_foils import name_parts

    assert name_parts("Bev (Tyler L)") == ["Bev (Tyler L)", "Bev"]
    assert name_parts("Will(minorexplosion)19") == ["Will(minorexplosion)19", "Will", "minorexplosion"]
    assert name_parts("Swiftdeathxx (Asbjorn)") == ["Swiftdeathxx (Asbjorn)", "Swiftdeathxx"]
    assert name_parts("Lucy") == ["Lucy"]
    assert name_parts("") == []


def test_links_profiles_by_badge_name_and_hand_set_id(setup, elo_db):
    from services.rainbow_foils import get_winners

    _player(elo_db, "1", "Redwolf")
    _player(elo_db, "2", "minorexplosion")
    _player(elo_db, "3", "CameronX")   # stored foil badge holder for Druid
    _badge("Avatar of the Realm 2026", "Druid", "3", "Avatar of the Realm 2026")

    data = get_winners()
    assert data["total_foils"] == 7
    vegas, realm = data["events"]   # oldest first
    by_avatar = {w["avatar"]: w for w in realm["winners"]}
    assert by_avatar["Sparkmage"]["user_id"] == "1"
    assert by_avatar["Sparkmage"]["matched_by"] == "auto"
    assert by_avatar["Seer"]["user_id"] == "2"
    # Only one Druid winner and one stored Druid badge: the badge holder
    assert by_avatar["Druid"]["user_id"] == "3"
    assert by_avatar["Druid"]["matched_by"] == "foil_badge"
    assert by_avatar["Necromancer"]["user_id"] == "77"
    assert by_avatar["Necromancer"]["matched_by"] == "set"
    assert by_avatar["Witch"]["user_id"] is None

    assert vegas["folder"] == "SCG Con Vegas 2025 Crossroads"
    assert realm["folder"] is None
    assert vegas["winners"][0]["player"] is None
    assert vegas["winners"][1]["user_id"] is None   # 'Pete' is under 4 letters: never auto
    assert vegas["extra_players"][0]["player"] == "FBB-Beast (Mike V)"


def test_foil_badges_from_events_off_the_sheet_are_added(setup, elo_db):
    from services.rainbow_foils import get_winners

    _player(elo_db, "5", "Zelda")
    _badge("manual-foil-abc", "Witch", "5", "Cold Foil Heroes 2026")
    _badge("SCG Con Vegas 2025 Crossroads", "Sorcerer", "5", "SCG Con Vegas 2025 Crossroads")

    data = get_winners()
    assert data["total_foils"] == 8
    extra = [e for e in data["events"] if e["source"] == "badges"]
    assert len(extra) == 1
    assert extra[0]["name"] == "Cold Foil Heroes 2026"
    assert extra[0]["winners"] == [{"avatar": "Witch", "player": "Zelda", "user_id": "5",
                                    "profile_name": "Zelda", "matched_by": "foil_badge"}]
    # The Vegas badge is on the sheet: it links Pete's foil instead of adding one
    vegas = next(e for e in data["events"] if e["key"] == "vegas-2025")
    assert vegas["winners"][1]["user_id"] == "5"


def test_endpoint_is_public(setup, client):
    resp = client.get("/api/rainbow-foils")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["success"] is True
    assert [e["key"] for e in body["events"]] == ["vegas-2025", "realm-2026"]


def test_real_data_file_has_56_foils():
    from services import rainbow_foils

    data = json.loads(rainbow_foils.DATA_PATH.read_text(encoding="utf-8"))
    assert sum(len(e["winners"]) for e in data["events"]) == 56
