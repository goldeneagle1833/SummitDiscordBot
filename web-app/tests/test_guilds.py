"""Player guilds: create, invite links, 3-guild limit, roles, media review."""

import io

import pytest

import webapp_config
from routes.api.guilds import pilot_open_to_viewer as ORIGINAL_PILOT_CHECK
from tests.conftest import seed_matches


@pytest.fixture(autouse=True)
def _store_outbox(tmp_path, monkeypatch):
    # Guild DMs/alerts go through the store notification outbox; keep it per test
    monkeypatch.setattr("repositories.store.STORE_DB_PATH", tmp_path / "store.db")
    # Never call the real Discord API for guild roles
    monkeypatch.setattr(webapp_config, "DISCORD_BOT_TOKEN", "")
    # Guilds are behind the "guilds" pilot; most tests run with it open (see test_guilds_pilot)
    monkeypatch.setattr("routes.api.guilds.pilot_open_to_viewer", lambda: True)


def _login(client, user_id, name):
    with client.session_transaction() as sess:
        sess.clear()
        sess["user_id"] = user_id
        sess["username"] = name


def _png(w=600, h=300, color=(200, 40, 40)):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


def _create(client, user="111111111111111111", name="Leader", gname="Frog Squad", tag="FROG"):
    _login(client, user, name)
    resp = client.post("/api/community-groups", json={"name": gname, "tag": tag, "description": "We ribbit."})
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["group"]["id"]


def _invite(client, guild_id, **body):
    resp = client.post(f"/api/community-groups/{guild_id}/invites", json=body or {"days": 7})
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["invite"]["code"]


def _outbox(tmp_path):
    import sqlite3
    conn = sqlite3.connect(str(tmp_path / "store.db"))
    try:
        return [dict(zip(("channel", "recipient", "subject", "body"), r)) for r in
                conn.execute("SELECT channel, recipient, subject, body FROM notifications ORDER BY id")]
    finally:
        conn.close()


def test_create_needs_login(client):
    assert client.post("/api/community-groups", json={"name": "Nope", "tag": "NO"}).status_code == 401


def test_create_and_public_page(client):
    gid = _create(client)
    client.get("/api/site-token")
    with client.session_transaction() as sess:
        sess.clear()
    data = client.get(f"/api/community-groups/{gid}").get_json()
    assert data["name"] == "Frog Squad" and data["tag"] == "FROG"
    assert [m["role"] for m in data["members"]] == ["leader"]
    assert data["my_role"] is None
    assert "invites" not in data and "media_review" not in data  # private to the guild staff
    listing = client.get("/api/community-groups").get_json()
    assert [g["name"] for g in listing["groups"]] == ["Frog Squad"]


def test_bad_name_and_duplicate(client):
    _create(client)
    _login(client, "222222222222222222", "Other")
    assert client.post("/api/community-groups", json={"name": "ab", "tag": "AB"}).status_code == 400
    assert client.post("/api/community-groups", json={"name": "Good name", "tag": "TOOLONG"}).status_code == 400
    dup = client.post("/api/community-groups", json={"name": "frog squad", "tag": "ZZ"})
    assert dup.status_code == 400 and "name" in dup.get_json()["error"]
    dup = client.post("/api/community-groups", json={"name": "Toads", "tag": "frog"})
    assert dup.status_code == 400 and "tag" in dup.get_json()["error"]


def test_invite_join_and_three_guild_limit(client, tmp_path):
    codes = []
    for i, tag in enumerate(("AAA", "BBB", "CCC", "DDD")):
        gid = _create(client, user=f"10000000000000000{i}", name=f"L{i}", gname=f"Guild {tag}", tag=tag)
        codes.append(_invite(client, gid))
    _login(client, "999999999999999999", "Joiner")
    for code in codes[:3]:
        assert client.post(f"/api/community-groups/join/{code}").status_code == 200
    resp = client.post(f"/api/community-groups/join/{codes[3]}")
    assert resp.status_code == 400 and "3 groups" in resp.get_json()["error"]
    # Already in, and can't create a 4th either
    assert client.post(f"/api/community-groups/join/{codes[0]}").status_code == 400
    assert client.post("/api/community-groups", json={"name": "Mine", "tag": "MINE"}).status_code == 400
    assert client.get("/api/community-groups").get_json()["can_create"] is False
    # Leader got a DM about the join
    assert any(n["channel"] == "discord_dm" and n["recipient"] == "100000000000000000" for n in _outbox(tmp_path))
    # Leaving frees a slot
    gid = client.get("/api/community-groups/invite/" + codes[0]).get_json()["group"]["id"]
    assert client.post(f"/api/community-groups/{gid}/leave").status_code == 200
    assert client.post(f"/api/community-groups/join/{codes[3]}").status_code == 200


def test_invite_limits_and_revoke(client):
    gid = _create(client)
    code = _invite(client, gid, days=1, max_uses=1)
    bad = client.post(f"/api/community-groups/{gid}/invites", json={"days": 3})
    assert bad.status_code == 400
    _login(client, "200000000000000001", "A")
    assert client.post(f"/api/community-groups/join/{code}").status_code == 200
    _login(client, "200000000000000002", "B")
    used = client.post(f"/api/community-groups/join/{code}")
    assert used.status_code == 400 and "used up" in used.get_json()["error"]
    _login(client, "111111111111111111", "Leader")
    code2 = _invite(client, gid)
    assert client.delete(f"/api/community-groups/{gid}/invites/{code2}").status_code == 200
    _login(client, "200000000000000002", "B")
    assert "turned off" in client.post(f"/api/community-groups/join/{code2}").get_json()["error"]
    assert client.get("/api/community-groups/invite/nope").get_json()["problem"]


def test_roles_kick_transfer_and_leave_rules(client):
    gid = _create(client)
    code = _invite(client, gid)
    for uid in ("300000000000000001", "300000000000000002"):
        _login(client, uid, uid[-1])
        client.post(f"/api/community-groups/join/{code}")
    # Members can't manage
    assert client.post(f"/api/community-groups/{gid}/invites", json={"days": 7}).status_code == 403
    assert client.post(f"/api/community-groups/{gid}/members/300000000000000001/kick").status_code == 403
    # Leader makes an officer; officer can invite and kick members, not officers
    _login(client, "111111111111111111", "Leader")
    assert client.post(f"/api/community-groups/{gid}/members/300000000000000001/role", json={"role": "officer"}).status_code == 200
    _login(client, "300000000000000001", "1")
    _invite(client, gid)
    assert client.patch(f"/api/community-groups/{gid}", json={"name": "Hacked"}).status_code == 403
    assert client.post(f"/api/community-groups/{gid}/members/111111111111111111/kick").status_code == 400
    assert client.post(f"/api/community-groups/{gid}/members/300000000000000002/kick").status_code == 200
    # Leader can't leave; hands over, then can
    _login(client, "111111111111111111", "Leader")
    assert client.post(f"/api/community-groups/{gid}/leave").status_code == 400
    assert client.post(f"/api/community-groups/{gid}/transfer", json={"user_id": "300000000000000001"}).status_code == 200
    data = client.get(f"/api/community-groups/{gid}").get_json()
    assert data["leader_id"] == "300000000000000001" and data["my_role"] == "officer"
    assert client.post(f"/api/community-groups/{gid}/leave").status_code == 200


def test_edit_and_disband(client, tmp_path):
    gid = _create(client)
    code = _invite(client, gid)
    _login(client, "400000000000000001", "M")
    client.post(f"/api/community-groups/join/{code}")
    _login(client, "111111111111111111", "Leader")
    resp = client.patch(f"/api/community-groups/{gid}", json={"description": "New words", "tag": "frg"})
    assert resp.status_code == 200 and resp.get_json()["group"]["tag"] == "FRG"
    assert client.delete(f"/api/community-groups/{gid}").status_code == 200
    assert client.get(f"/api/community-groups/{gid}").status_code == 404
    assert client.get("/api/player/400000000000000001/community-groups").get_json()["groups"] == []
    assert any("disbanded" in n["subject"] for n in _outbox(tmp_path))


def test_media_waits_for_moderator(client, admin_session, tmp_path):
    gid = _create(client)
    resp = client.post(f"/api/community-groups/{gid}/media/emblem",
                       data={"image": (io.BytesIO(_png()), "e.png")}, content_type="multipart/form-data")
    assert resp.status_code == 201
    resp = client.post(f"/api/community-groups/{gid}/media/video", json={"url": "https://youtu.be/dQw4w9WgXcQ"})
    assert resp.status_code == 201
    assert client.post(f"/api/community-groups/{gid}/media/video", json={"url": "https://evil.example/x"}).status_code == 400
    # Not public yet
    data = client.get(f"/api/community-groups/{gid}").get_json()
    assert data["emblem_url"] is None and data["video_id"] is None
    assert data["media_review"]["emblem"]["pending"] is True
    preview = client.get(data["media_review"]["emblem"]["pending_preview"])
    assert preview.status_code == 200 and preview.mimetype == "image/webp"
    assert not any(webapp_config.GUILD_UPLOADS_DIR.glob("*.webp"))
    # Moderators get an alert, members can't review
    assert any(n["channel"] == "discord_mod" for n in _outbox(tmp_path))
    assert client.get("/api/mod/community-groups").status_code == 403

    _login(client, "admin_user_1", "AdminUser")
    queue = client.get("/api/mod/community-groups").get_json()["pending"]
    assert {q["kind"] for q in queue} == {"emblem", "video"}
    emblem = next(q for q in queue if q["kind"] == "emblem")
    video = next(q for q in queue if q["kind"] == "video")
    assert client.get(emblem["preview"]).status_code == 200
    assert client.post(f"/api/mod/community-groups/media/{emblem['id']}/approve").status_code == 200
    assert client.post(f"/api/mod/community-groups/media/{video['id']}/reject", json={"reason": "Not Sorcery"}).status_code == 200
    assert client.post(f"/api/mod/community-groups/media/{video['id']}/approve").status_code == 400  # already reviewed

    data = client.get(f"/api/community-groups/{gid}").get_json()
    assert data["emblem_url"].startswith("/static/uploads/community-groups/")
    assert data["video_id"] is None
    assert data["media_review"]["video"]["rejected_reason"] == "Not Sorcery"
    assert len(list(webapp_config.GUILD_UPLOADS_DIR.glob("*.webp"))) == 1
    assert not any(webapp_config.GUILD_PENDING_UPLOADS_DIR.glob("*.webp"))
    dms = [n for n in _outbox(tmp_path) if n["recipient"] == "111111111111111111"]
    assert any("approved" in n["subject"] for n in dms) and any("Not Sorcery" in n["body"] for n in dms)

    # Moderator takes the emblem down
    assert client.delete(f"/api/community-groups/{gid}/media/emblem", json={"reason": "Rule 3"}).status_code == 200
    assert client.get(f"/api/community-groups/{gid}").get_json()["emblem_url"] is None
    assert not any(webapp_config.GUILD_UPLOADS_DIR.glob("*.webp"))


def test_newer_upload_replaces_pending_one(client):
    gid = _create(client)
    for color in ((1, 2, 3), (4, 5, 6)):
        client.post(f"/api/community-groups/{gid}/media/banner",
                    data={"image": (io.BytesIO(_png(color=color)), "b.png")}, content_type="multipart/form-data")
    assert len(list(webapp_config.GUILD_PENDING_UPLOADS_DIR.glob("*.webp"))) == 1
    _login(client, "admin_user_1", "AdminUser")
    assert len(client.get("/api/mod/community-groups").get_json()["pending"]) == 1


def test_not_a_picture(client):
    gid = _create(client)
    resp = client.post(f"/api/community-groups/{gid}/media/emblem",
                       data={"image": (io.BytesIO(b"hello"), "x.png")}, content_type="multipart/form-data")
    assert resp.status_code == 400


def test_banner_is_three_to_one():
    from PIL import Image
    from utils import guild_media
    out = guild_media.process("banner", _png(800, 800))
    assert Image.open(io.BytesIO(out)).size == guild_media.BANNER_SIZE
    out = guild_media.process("emblem", _png(1000, 300), {"x": 0.1, "y": 0, "w": 0.3})
    assert Image.open(io.BytesIO(out)).size == (400, 400)


@pytest.mark.parametrize("link", [
    "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "https://youtube.com/watch?feature=share&v=dQw4w9WgXcQ",
    "youtu.be/dQw4w9WgXcQ",
    "https://www.youtube.com/shorts/dQw4w9WgXcQ",
    "dQw4w9WgXcQ",
])
def test_youtube_links(link):
    from utils import guild_media
    assert guild_media.youtube_id(link) == "dQw4w9WgXcQ"


def test_season_record_counts_ranked_only(client, match_db):
    gid = _create(client)
    seed_matches(match_db, [
        {"winner_id": "111111111111111111", "loser_id": "5"},
        {"winner_id": "111111111111111111", "loser_id": "6"},
        {"winner_id": "7", "loser_id": "111111111111111111"},
        {"winner_id": "111111111111111111", "loser_id": "8", "match_type": "casual"},
    ])
    data = client.get(f"/api/community-groups/{gid}").get_json()
    assert data["season"]["wins"] == 2 and data["season"]["losses"] == 1
    assert data["members"][0]["season"] == {"wins": 2, "losses": 1, "games": 3}


def test_profile_chips(client):
    gid = _create(client)
    chips = client.get("/api/player/111111111111111111/community-groups").get_json()["groups"]
    assert chips == [{"id": gid, "name": "Frog Squad", "tag": "FROG", "role": "leader", "is_main": True, "emblem_url": None}]


class _FakeDiscord:
    """Records the bot's Discord REST calls for guild roles."""

    def __init__(self):
        self.calls = []

    def _resp(self, status, body=None):
        class R:
            status_code = status
            text = ""

            def json(self_inner):
                return body or {}
        return R()

    def post(self, url, **kw):
        self.calls.append(("POST", url.split("/api/v10")[1], kw.get("json")))
        return self._resp(200, {"id": "555000000000000001"})

    def put(self, url, **kw):
        self.calls.append(("PUT", url.split("/api/v10")[1], None))
        return self._resp(204)

    def delete(self, url, **kw):
        self.calls.append(("DELETE", url.split("/api/v10")[1], None))
        return self._resp(204)

    def patch(self, url, **kw):
        self.calls.append(("PATCH", url.split("/api/v10")[1], kw.get("json")))
        return self._resp(200)


def test_discord_role_follows_members(client, monkeypatch):
    import services.guild_roles as gr
    fake = _FakeDiscord()
    monkeypatch.setattr(gr, "requests", fake)
    monkeypatch.setattr(webapp_config, "DISCORD_BOT_TOKEN", "x")
    monkeypatch.setattr(webapp_config, "DISCORD_GUILD_ID", "1")
    role = "555000000000000001"

    gid = _create(client)
    assert fake.calls[0][0] == "POST" and fake.calls[0][2]["name"] == "Frog Squad [FROG]"
    assert ("PUT", f"/guilds/1/members/111111111111111111/roles/{role}", None) in fake.calls
    code = _invite(client, gid)
    client.patch(f"/api/community-groups/{gid}", json={"name": "Toad Squad"})
    assert fake.calls[-1][0] == "PATCH" and fake.calls[-1][2]["name"] == "Toad Squad [FROG]"

    _login(client, "500000000000000001", "Joiner")
    client.post(f"/api/community-groups/join/{code}")
    assert fake.calls[-1] == ("PUT", f"/guilds/1/members/500000000000000001/roles/{role}", None)
    client.post(f"/api/community-groups/{gid}/leave")
    assert fake.calls[-1] == ("DELETE", f"/guilds/1/members/500000000000000001/roles/{role}", None)

    _login(client, "111111111111111111", "Leader")
    client.delete(f"/api/community-groups/{gid}")
    assert fake.calls[-1] == ("DELETE", f"/guilds/1/roles/{role}", None)


def test_no_token_still_works_and_role_made_later(client, monkeypatch):
    import services.guild_roles as gr
    fake = _FakeDiscord()
    monkeypatch.setattr(gr, "requests", fake)
    monkeypatch.setattr(webapp_config, "DISCORD_BOT_TOKEN", "")
    gid = _create(client)
    code = _invite(client, gid)
    assert fake.calls == []
    monkeypatch.setattr(webapp_config, "DISCORD_BOT_TOKEN", "x")
    _login(client, "500000000000000002", "Late")
    assert client.post(f"/api/community-groups/join/{code}").status_code == 200
    # Role made now and given to everyone already in the guild
    puts = [c[1] for c in fake.calls if c[0] == "PUT"]
    assert len(puts) == 2 and any("111111111111111111" in p for p in puts)


def test_achievements_unlock_and_stay(client, match_db, tmp_path):
    gid = _create(client)
    data = client.get(f"/api/community-groups/{gid}").get_json()
    earned = {a["key"] for a in data["achievements"] if a["earned_at"]}
    assert earned == {"founded"}
    party = next(a for a in data["achievements"] if a["key"] == "party")
    assert party["progress"] == 1 and party["target"] == 5

    seed_matches(match_db, [{"winner_id": "111111111111111111", "loser_id": "9"}])
    code = _invite(client, gid)
    for i in range(4):
        _login(client, f"60000000000000000{i}", f"P{i}")
        client.post(f"/api/community-groups/join/{code}")
    data = client.get(f"/api/community-groups/{gid}").get_json()
    earned = {a["key"] for a in data["achievements"] if a["earned_at"]}
    assert {"founded", "party", "first_win"} <= earned
    assert any(n["subject"].endswith("earned an achievement") for n in _outbox(tmp_path))

    # Members leave: Full Party is kept
    for i in range(4):
        _login(client, f"60000000000000000{i}", f"P{i}")
        client.post(f"/api/community-groups/{gid}/leave")
    data = client.get(f"/api/community-groups/{gid}").get_json()
    assert "party" in {a["key"] for a in data["achievements"] if a["earned_at"]}
    card = client.get("/api/community-groups").get_json()["groups"][0]
    assert {"founded", "party", "first_win"} <= {a["key"] for a in card["achievements"]}


# -- Identity Avatars, rivals, partner access ---------------------

def _seed_games(match_db, rows):
    """(winner, loser, timestamp, winner avatar) Ranked games."""
    import json
    import sqlite3
    conn = sqlite3.connect(str(match_db))
    for w, l, ts, av in rows:
        conn.execute(
            """INSERT INTO match_records (winner_id, winner_display_name, winner_elo_change, losser_id,
               losser_display_name, loser_elo_change, timestamp, source, match_type, json_deck_data_winner)
               VALUES (?, 'W', 16, ?, 'L', -16, ?, 'Discord', 'ranked', ?)""",
            (w, l, ts, json.dumps({"avatar": [{"name": av}]}) if av else None),
        )
    conn.commit()
    conn.close()


def test_identity_avatar_one_member_each(client, monkeypatch):
    monkeypatch.setattr("services.guild_achievements.avatar_list", lambda: ["Druid", "Sparkmage"])
    _login(client, "111111111111111111", "Leader")
    gid = client.post("/api/community-groups", json={"name": "Frog Squad", "tag": "FROG", "identity_avatar": "druid"}).get_json()["group"]["id"]
    code = _invite(client, gid)
    preview = client.get(f"/api/community-groups/invite/{code}").get_json()
    assert preview["taken_avatars"] == ["Druid"]
    _login(client, "222222222222222222", "Joiner")
    taken = client.post(f"/api/community-groups/join/{code}", json={"identity_avatar": "Druid"})
    assert taken.status_code == 400 and "Druid" in taken.get_json()["error"]
    assert client.post(f"/api/community-groups/join/{code}", json={"identity_avatar": "Nope"}).status_code == 400
    assert client.post(f"/api/community-groups/join/{code}", json={"identity_avatar": "Sparkmage"}).status_code == 200
    data = client.get(f"/api/community-groups/{gid}").get_json()
    assert {m["identity_avatar"] for m in data["members"]} == {"Druid", "Sparkmage"}
    full = next(a for a in data["achievements"] if a["key"] == "full_roster")
    assert full["earned_at"] and full["target"] == 2
    # Switching to a taken Avatar is refused; clearing frees it
    assert client.post(f"/api/community-groups/{gid}/me/avatar", json={"avatar": "Druid"}).status_code == 400
    assert client.post(f"/api/community-groups/{gid}/me/avatar", json={"avatar": ""}).status_code == 200


def test_avatar_win_achievements(client, match_db, monkeypatch):
    monkeypatch.setattr("services.guild_achievements.avatar_list", lambda: ["Druid", "Sparkmage"])
    gid = _create(client)
    rows = [("111111111111111111", "5", "2025-01-15 12:00:00", "Druid")] * 10
    rows += [("111111111111111111", "5", "2025-01-15 12:00:00", "Sparkmage")] * 9
    _seed_games(match_db, rows)
    data = client.get(f"/api/community-groups/{gid}").get_json()
    ach = {a["key"]: a for a in data["achievements"]}
    assert data["avatar_wins"] == {"Druid": 10, "Sparkmage": 9}
    assert ach["avatars_10"]["progress"] == 9 and not ach["avatars_10"]["earned_at"]
    _seed_games(match_db, [("111111111111111111", "5", "2025-01-15 12:00:00", "Sparkmage")])
    ach = {a["key"]: a for a in client.get(f"/api/community-groups/{gid}").get_json()["achievements"]}
    assert ach["avatars_10"]["earned_at"] and not ach["avatars_50"]["earned_at"]


def test_rivals(client, match_db, tmp_path):
    a = _create(client, user="111111111111111111", gname="Frogs", tag="FROG")
    b = _create(client, user="333333333333333333", name="Toad", gname="Toads", tag="TOAD")
    _login(client, "111111111111111111", "Leader")
    assert client.post(f"/api/community-groups/{a}/rivals", json={"rival_id": a}).status_code == 400
    assert client.post(f"/api/community-groups/{a}/rivals", json={"rival_id": b}).status_code == 200
    assert client.post(f"/api/community-groups/{a}/rivals", json={"rival_id": b}).status_code == 400
    _seed_games(match_db, [("111111111111111111", "333333333333333333", "2025-01-15 12:00:00", None)] * 2
                + [("333333333333333333", "111111111111111111", "2025-01-15 12:00:00", None)])
    data = client.get(f"/api/community-groups/{a}").get_json()
    assert data["rivals"][0]["name"] == "Toads"
    assert (data["rivals"][0]["season_wins"], data["rivals"][0]["season_losses"]) == (2, 1)
    assert client.get(f"/api/community-groups/{b}").get_json()["rivaled_by"][0]["name"] == "Frogs"
    assert any(n["recipient"] == "333333333333333333" and "rival" in n["subject"] for n in _outbox(tmp_path))
    # Only the leader/officers pick rivals
    _login(client, "444444444444444444", "Rando")
    assert client.post(f"/api/community-groups/{a}/rivals/{b}", json={}).status_code in (403, 405)
    assert client.delete(f"/api/community-groups/{a}/rivals/{b}").status_code == 403
    _login(client, "111111111111111111", "Leader")
    assert client.delete(f"/api/community-groups/{a}/rivals/{b}").status_code == 200


def test_partner_acts_for_a_player(client, monkeypatch):
    monkeypatch.setattr(webapp_config, "FOUR_CORES_API_KEY", "four-cores-key")
    for key in ("test-api-key-123", "four-cores-key"):
        with client.session_transaction() as sess:
            sess.clear()
        player = "555555555555555555" if key.startswith("test") else "666666666666666666"
        headers = {"X-API-Key": key, "X-Summit-User-Id": player, "X-Summit-User-Name": "Via Partner"}
        made = client.post("/api/community-groups", json={"name": f"Partner {key[:4]}", "tag": key[:4].upper()}, headers=headers)
        assert made.status_code == 201, made.get_json()
        gid = made.get_json()["group"]["id"]
        detail = client.get(f"/api/community-groups/{gid}", headers=headers).get_json()
        assert detail["my_role"] == "leader" and detail["members"][0]["name"] == "Via Partner"
        assert detail["is_moderator"] is False  # a partner key never makes the player a moderator
        assert client.post(f"/api/community-groups/{gid}/invites", json={"days": 7}, headers=headers).status_code == 201
    # A key with no player is told what to send
    resp = client.post("/api/community-groups", json={"name": "Nobody", "tag": "NOB"}, headers={"X-API-Key": "four-cores-key"})
    assert resp.status_code == 400 and "X-Summit-User-Id" in resp.get_json()["error"]
    # Partners can't manage a guild they aren't staff of
    other = {"X-API-Key": "four-cores-key", "X-Summit-User-Id": "777777777777777777"}
    assert client.patch(f"/api/community-groups/{gid}", json={"description": "hi"}, headers=other).status_code == 403


def test_partner_sync_feed(client, monkeypatch):
    monkeypatch.setattr(webapp_config, "FOUR_CORES_API_KEY", "four-cores-key")
    gid = _create(client)
    code = _invite(client, gid)
    _login(client, "222222222222222222", "Joiner")
    client.post(f"/api/community-groups/join/{code}")
    with client.session_transaction() as sess:
        sess.clear()
    assert client.get("/api/partner/community-groups/changes").status_code == 401
    feed = client.get("/api/partner/community-groups/changes?after=0", headers={"X-API-Key": "four-cores-key"}).get_json()
    actions = [c["action"] for c in feed["changes"]]
    assert actions[0] == "create" and "join" in actions
    assert "invite_create" not in actions  # invite codes stay private
    again = client.get(f"/api/partner/community-groups/changes?after={feed['last_id']}", headers={"X-API-Key": "four-cores-key"}).get_json()
    assert again["changes"] == []
    export = client.get("/api/partner/community-groups/export", headers={"X-API-Key": "four-cores-key"}).get_json()
    assert export["last_id"] == feed["last_id"]
    assert {m["summit_user_id"] for m in export["groups"][0]["members"]} == {"111111111111111111", "222222222222222222"}


def test_guild_tag_beside_name(client):
    a = _create(client, user="111111111111111111", gname="Frogs", tag="FROG")
    b = _create(client, user="333333333333333333", name="Toad", gname="Toads", tag="TOAD")
    code = _invite(client, b)
    _login(client, "111111111111111111", "Leader")
    client.post(f"/api/community-groups/join/{code}")
    tags = client.get("/api/community-groups/tags").get_json()["tags"]
    assert tags["111111111111111111"]["tag"] == "FROG"  # first guild by default
    assert client.post(f"/api/community-groups/{b}/me/main").status_code == 200
    assert client.get("/api/community-groups/tags").get_json()["tags"]["111111111111111111"]["tag"] == "TOAD"
    chips = client.get("/api/player/111111111111111111/community-groups").get_json()["groups"]
    assert chips[0]["tag"] == "TOAD" and chips[0]["is_main"]
    _login(client, "444444444444444444", "Rando")
    assert client.post(f"/api/community-groups/{a}/me/main").status_code == 400




# -- Activity feed ---------------------------------------------------------

def test_activity_never_shows_invite_codes(client):
    gid = _create(client)
    code = _invite(client, gid)
    _login(client, "222222222222222222", "Joiner")
    client.post(f"/api/community-groups/join/{code}")
    with client.session_transaction() as sess:
        sess.clear()
    activity = client.get(f"/api/community-groups/{gid}").get_json()["activity"]
    assert any(i.get("action") == "join" for i in activity)
    assert code not in str(activity)


def test_activity_shows_streaks_milestones_and_rival_games(client, match_db):
    a = _create(client, user="111111111111111111", gname="Frogs", tag="FROG")
    b = _create(client, user="333333333333333333", name="Toad", gname="Toads", tag="TOAD")
    _login(client, "111111111111111111", "Leader")
    assert client.post(f"/api/community-groups/{a}/rivals", json={"rival_id": b}).status_code == 200
    # One loss, then 10 wins in a row (the last against a rival member)
    rows = [("5", "111111111111111111", "2025-01-15 10:00:00", None)]
    rows += [("111111111111111111", "5", f"2025-01-15 11:{m:02d}:00", None) for m in range(9)]
    rows += [("111111111111111111", "333333333333333333", "2025-01-15 12:00:00", None)]
    _seed_games(match_db, rows)
    activity = client.get(f"/api/community-groups/{a}").get_json()["activity"]
    streak = [i for i in activity if i.get("action") == "streak"]
    assert len(streak) == 1 and streak[0]["detail"] == "10" and streak[0]["user_id"] == "111111111111111111"
    milestone = [i for i in activity if i.get("action") == "wins"]
    assert [m["detail"] for m in milestone] == ["10"] and milestone[0]["at"] == "2025-01-15 12:00:00"
    games = [i for i in activity if i["kind"] == "game"]
    assert games[0]["rival"] is True and games[0]["won"] is True
    assert all(g["rival"] is False for g in games[1:])


def test_props_and_replies_on_activity(client, tmp_path):
    gid = _create(client)
    code = _invite(client, gid)
    _login(client, "222222222222222222", "Joiner")
    assert client.post(f"/api/community-groups/join/{code}").status_code == 200
    item = next(i for i in client.get(f"/api/community-groups/{gid}").get_json()["activity"] if i.get("action") == "join")
    key, who = item["key"], item["user_id"]
    assert who == "222222222222222222" and item["props"] == 0 and item["replies"] == []
    # You can't Props yourself; the leader can, and taking them back works
    assert client.post(f"/api/community-groups/{gid}/activity/props", json={"key": key, "user_id": who}).status_code == 400
    _login(client, "111111111111111111", "Leader")
    r = client.post(f"/api/community-groups/{gid}/activity/props", json={"key": key, "user_id": who}).get_json()
    assert r["given"] is True and r["props"] == 1
    r = client.post(f"/api/community-groups/{gid}/activity/props", json={"key": key, "user_id": who}).get_json()
    assert r["given"] is False and r["props"] == 0
    client.post(f"/api/community-groups/{gid}/activity/props", json={"key": key, "user_id": who})
    # Replies: short, members only
    assert client.post(f"/api/community-groups/{gid}/activity/replies", json={"key": key, "user_id": who, "body": "x" * 141}).status_code == 400
    assert client.post(f"/api/community-groups/{gid}/activity/replies", json={"key": key, "user_id": who, "body": "  "}).status_code == 400
    rid = client.post(f"/api/community-groups/{gid}/activity/replies",
                      json={"key": key, "user_id": who, "body": "Welcome aboard!"}).get_json()["reply"]["id"]
    assert client.post(f"/api/community-groups/{gid}/activity/replies", json={"key": "nope", "body": "hi"}).status_code == 400
    item = next(i for i in client.get(f"/api/community-groups/{gid}").get_json()["activity"] if i.get("key") == key)
    assert item["props"] == 1 and item["props_mine"] and item["props_names"] == ["Leader"]
    assert [r["body"] for r in item["replies"]] == ["Welcome aboard!"]
    # One Discord message a day for the receiver, however many reactions
    dms = [n for n in _outbox(tmp_path) if n["recipient"] == who and "Props" in n["subject"] + n["body"]]
    assert len(dms) == 1
    # Outsiders can't react and don't see replies; Props totals show on the profile
    _login(client, "444444444444444444", "Rando")
    assert client.post(f"/api/community-groups/{gid}/activity/props", json={"key": key, "user_id": who}).status_code == 403
    item = next(i for i in client.get(f"/api/community-groups/{gid}").get_json()["activity"] if i.get("key") == key)
    assert item["props"] == 1 and item["replies"] is None
    assert client.get(f"/api/player/{who}/community-groups").get_json()["props_received"] == 1
    # Only the author, leader/officers or a moderator remove a reply
    assert client.delete(f"/api/community-groups/{gid}/activity/replies/{rid}").status_code == 403
    _login(client, "111111111111111111", "Leader")
    assert client.delete(f"/api/community-groups/{gid}/activity/replies/{rid}").status_code == 200
    item = next(i for i in client.get(f"/api/community-groups/{gid}").get_json()["activity"] if i.get("key") == key)
    assert item["replies"] == []


def test_guild_list_tiles(client, match_db):
    gid = _create(client)
    rows = [("111111111111111111", "5", f"2025-01-15 1{h}:00:00", "Druid") for h in range(4)]
    rows += [("111111111111111111", "5", "2025-01-14 09:00:00", "Sparkmage")]
    _seed_games(match_db, rows)
    from services import guild_stats
    guild_stats._SUMMARY_CACHE.clear()
    tile = next(g for g in client.get("/api/community-groups").get_json()["groups"] if g["id"] == gid)
    assert tile["top_avatar"] == "Druid" and tile["top_avatar_games"] == 4
    assert "5 win run" in tile["hot"]
    # The newest thing wins: an achievement unlocked today beats older games
    assert tile["news"]["text"].startswith("unlocked") and tile["news"]["name"] == "Frog Squad"
    assert tile["season"]["win_rate"] == 100.0


def test_guild_banner_behind_rows_and_profile(client, admin_session):
    gid = _create(client)
    assert client.post(f"/api/community-groups/{gid}/media/banner", data={"image": (io.BytesIO(_png(1500, 500)), "b.png")},
                       content_type="multipart/form-data").status_code == 201
    # Not shown until a moderator approves it
    assert client.get("/api/community-groups/tags").get_json()["tags"]["111111111111111111"]["banner_url"] is None
    _login(client, "admin_user_1", "AdminUser")
    banner = next(q for q in client.get("/api/mod/community-groups").get_json()["pending"] if q["kind"] == "banner")
    assert client.post(f"/api/mod/community-groups/media/{banner['id']}/approve").status_code == 200
    tag = client.get("/api/community-groups/tags").get_json()["tags"]["111111111111111111"]
    assert tag["banner_url"].startswith("/static/uploads/community-groups/")
    assert client.get("/api/player/111111111111111111/community-groups").get_json()["show_banner"] is True
    # The player can turn it off (row and profile both)
    _login(client, "111111111111111111", "Leader")
    assert client.post("/api/community-groups/me/banner", json={"show": False}).status_code == 200
    assert client.get("/api/community-groups/tags").get_json()["tags"]["111111111111111111"]["banner_url"] is None
    assert client.get("/api/player/111111111111111111/community-groups").get_json()["show_banner"] is False
    with client.session_transaction() as sess:
        sess.clear()
    assert client.post("/api/community-groups/me/banner", json={"show": True}).status_code == 401


def test_guilds_pilot(client, monkeypatch, tmp_path):
    """Off for everyone: only admins and players added to the pilot see guilds."""
    import routes.api.guilds as guilds_routes
    from services import pilots

    monkeypatch.setattr(webapp_config, "ELO_DB_PATH", tmp_path / "elo.db")
    monkeypatch.setattr(guilds_routes, "pilot_open_to_viewer", ORIGINAL_PILOT_CHECK)
    # A partner key with no player can read and sync during the pilot
    monkeypatch.setattr(guilds_routes, "partner_for_key", lambda key: "pso" if key == "pk" else None)
    assert client.get("/api/partner/community-groups/export", headers={"X-API-Key": "pk"}).status_code == 200
    assert client.get("/api/community-groups", headers={"X-API-Key": "pk", "X-Summit-User-Id": "333333333333333333"}).status_code == 404
    # Logged out / not in the pilot: no guild pages, no tags, empty profile chips
    assert client.get("/api/community-groups").status_code == 404
    assert client.get("/api/community-groups/tags").get_json() == {"tags": {}}
    assert client.get("/api/player/111111111111111111/community-groups").get_json()["groups"] == []
    _login(client, "111111111111111111", "Leader")
    assert client.post("/api/community-groups", json={"name": "Frog Squad", "tag": "FROG"}).status_code == 404
    # Added to the pilot on Admin > Pilots
    pilots.add_user("community_groups", "111111111111111111", "Leader")
    gid = _create(client)
    assert client.get(f"/api/community-groups/{gid}").status_code == 200
    assert client.get("/api/community-groups/tags").headers["Cache-Control"].startswith("private")
    # Another player still can't see it
    _login(client, "222222222222222222", "Other")
    assert client.get(f"/api/community-groups/{gid}").status_code == 404
    assert client.get("/api/community-groups/tags").get_json() == {"tags": {}}
    # Admins always can
    _login(client, "admin_user_1", "AdminUser")
    assert client.get(f"/api/community-groups/{gid}").status_code == 200
    # On for everyone
    pilots.set_pilot("community_groups", True)
    with client.session_transaction() as sess:
        sess.clear()
    assert client.get(f"/api/community-groups/{gid}").status_code == 200
    assert client.get("/api/community-groups/tags").headers["Cache-Control"].startswith("public")


def test_guild_link_previews(client):
    gid = _create(client)
    code = _invite(client, gid)
    bot = {"User-Agent": "Discordbot/2.0"}
    page = client.get(f"/groups/{gid}", headers=bot).get_data(as_text=True)
    assert "Frog Squad [FROG]" in page and f"/img/og/page/group/{gid}.png" in page
    invite = client.get(f"/groups/join/{code}", headers=bot).get_data(as_text=True)
    assert "Join Frog Squad" in client.get(f"/guilds/join/{code}", headers=bot).get_data(as_text=True)  # old links
    assert "Join Frog Squad" in invite and f"/img/og/page/group-invite/{code}.png" in invite
    img = client.get(f"/img/og/page/group/{gid}.png")
    assert img.status_code == 200 and img.mimetype == "image/png"
    # Unknown guild / dead invite: the plain Guilds card, no image for it
    assert "Frog" not in client.get("/groups/join/nope", headers=bot).get_data(as_text=True)
    assert client.get("/img/og/page/group/999.png").status_code == 404
