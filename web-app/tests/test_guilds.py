"""Player guilds: create, invite links, 3-guild limit, roles, media review."""

import io

import pytest

import webapp_config
from tests.conftest import seed_matches


@pytest.fixture(autouse=True)
def _store_outbox(tmp_path, monkeypatch):
    # Guild DMs/alerts go through the store notification outbox; keep it per test
    monkeypatch.setattr("repositories.store.STORE_DB_PATH", tmp_path / "store.db")
    # Never call the real Discord API for guild roles
    monkeypatch.setattr(webapp_config, "DISCORD_BOT_TOKEN", "")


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
    resp = client.post("/api/guilds", json={"name": gname, "tag": tag, "description": "We ribbit."})
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["guild"]["id"]


def _invite(client, guild_id, **body):
    resp = client.post(f"/api/guilds/{guild_id}/invites", json=body or {"days": 7})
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
    assert client.post("/api/guilds", json={"name": "Nope", "tag": "NO"}).status_code == 401


def test_create_and_public_page(client):
    gid = _create(client)
    client.get("/api/site-token")
    with client.session_transaction() as sess:
        sess.clear()
    data = client.get(f"/api/guilds/{gid}").get_json()
    assert data["name"] == "Frog Squad" and data["tag"] == "FROG"
    assert [m["role"] for m in data["members"]] == ["leader"]
    assert data["my_role"] is None
    assert "invites" not in data and "media_review" not in data  # private to the guild staff
    listing = client.get("/api/guilds").get_json()
    assert [g["name"] for g in listing["guilds"]] == ["Frog Squad"]


def test_bad_name_and_duplicate(client):
    _create(client)
    _login(client, "222222222222222222", "Other")
    assert client.post("/api/guilds", json={"name": "ab", "tag": "AB"}).status_code == 400
    assert client.post("/api/guilds", json={"name": "Good name", "tag": "TOOLONG"}).status_code == 400
    dup = client.post("/api/guilds", json={"name": "frog squad", "tag": "ZZ"})
    assert dup.status_code == 400 and "name" in dup.get_json()["error"]
    dup = client.post("/api/guilds", json={"name": "Toads", "tag": "frog"})
    assert dup.status_code == 400 and "tag" in dup.get_json()["error"]


def test_invite_join_and_three_guild_limit(client, tmp_path):
    codes = []
    for i, tag in enumerate(("AAA", "BBB", "CCC", "DDD")):
        gid = _create(client, user=f"10000000000000000{i}", name=f"L{i}", gname=f"Guild {tag}", tag=tag)
        codes.append(_invite(client, gid))
    _login(client, "999999999999999999", "Joiner")
    for code in codes[:3]:
        assert client.post(f"/api/guilds/join/{code}").status_code == 200
    resp = client.post(f"/api/guilds/join/{codes[3]}")
    assert resp.status_code == 400 and "3 guilds" in resp.get_json()["error"]
    # Already in, and can't create a 4th either
    assert client.post(f"/api/guilds/join/{codes[0]}").status_code == 400
    assert client.post("/api/guilds", json={"name": "Mine", "tag": "MINE"}).status_code == 400
    assert client.get("/api/guilds").get_json()["can_create"] is False
    # Leader got a DM about the join
    assert any(n["channel"] == "discord_dm" and n["recipient"] == "100000000000000000" for n in _outbox(tmp_path))
    # Leaving frees a slot
    gid = client.get("/api/guilds/invite/" + codes[0]).get_json()["guild"]["id"]
    assert client.post(f"/api/guilds/{gid}/leave").status_code == 200
    assert client.post(f"/api/guilds/join/{codes[3]}").status_code == 200


def test_invite_limits_and_revoke(client):
    gid = _create(client)
    code = _invite(client, gid, days=1, max_uses=1)
    bad = client.post(f"/api/guilds/{gid}/invites", json={"days": 3})
    assert bad.status_code == 400
    _login(client, "200000000000000001", "A")
    assert client.post(f"/api/guilds/join/{code}").status_code == 200
    _login(client, "200000000000000002", "B")
    used = client.post(f"/api/guilds/join/{code}")
    assert used.status_code == 400 and "used up" in used.get_json()["error"]
    _login(client, "111111111111111111", "Leader")
    code2 = _invite(client, gid)
    assert client.delete(f"/api/guilds/{gid}/invites/{code2}").status_code == 200
    _login(client, "200000000000000002", "B")
    assert "turned off" in client.post(f"/api/guilds/join/{code2}").get_json()["error"]
    assert client.get("/api/guilds/invite/nope").get_json()["problem"]


def test_roles_kick_transfer_and_leave_rules(client):
    gid = _create(client)
    code = _invite(client, gid)
    for uid in ("300000000000000001", "300000000000000002"):
        _login(client, uid, uid[-1])
        client.post(f"/api/guilds/join/{code}")
    # Members can't manage
    assert client.post(f"/api/guilds/{gid}/invites", json={"days": 7}).status_code == 403
    assert client.post(f"/api/guilds/{gid}/members/300000000000000001/kick").status_code == 403
    # Leader makes an officer; officer can invite and kick members, not officers
    _login(client, "111111111111111111", "Leader")
    assert client.post(f"/api/guilds/{gid}/members/300000000000000001/role", json={"role": "officer"}).status_code == 200
    _login(client, "300000000000000001", "1")
    _invite(client, gid)
    assert client.patch(f"/api/guilds/{gid}", json={"name": "Hacked"}).status_code == 403
    assert client.post(f"/api/guilds/{gid}/members/111111111111111111/kick").status_code == 400
    assert client.post(f"/api/guilds/{gid}/members/300000000000000002/kick").status_code == 200
    # Leader can't leave; hands over, then can
    _login(client, "111111111111111111", "Leader")
    assert client.post(f"/api/guilds/{gid}/leave").status_code == 400
    assert client.post(f"/api/guilds/{gid}/transfer", json={"user_id": "300000000000000001"}).status_code == 200
    data = client.get(f"/api/guilds/{gid}").get_json()
    assert data["leader_id"] == "300000000000000001" and data["my_role"] == "officer"
    assert client.post(f"/api/guilds/{gid}/leave").status_code == 200


def test_edit_and_disband(client, tmp_path):
    gid = _create(client)
    code = _invite(client, gid)
    _login(client, "400000000000000001", "M")
    client.post(f"/api/guilds/join/{code}")
    _login(client, "111111111111111111", "Leader")
    resp = client.patch(f"/api/guilds/{gid}", json={"description": "New words", "tag": "frg"})
    assert resp.status_code == 200 and resp.get_json()["guild"]["tag"] == "FRG"
    assert client.delete(f"/api/guilds/{gid}").status_code == 200
    assert client.get(f"/api/guilds/{gid}").status_code == 404
    assert client.get("/api/player/400000000000000001/guilds").get_json()["guilds"] == []
    assert any("disbanded" in n["subject"] for n in _outbox(tmp_path))


def test_media_waits_for_moderator(client, admin_session, tmp_path):
    gid = _create(client)
    resp = client.post(f"/api/guilds/{gid}/media/emblem",
                       data={"image": (io.BytesIO(_png()), "e.png")}, content_type="multipart/form-data")
    assert resp.status_code == 201
    resp = client.post(f"/api/guilds/{gid}/media/video", json={"url": "https://youtu.be/dQw4w9WgXcQ"})
    assert resp.status_code == 201
    assert client.post(f"/api/guilds/{gid}/media/video", json={"url": "https://evil.example/x"}).status_code == 400
    # Not public yet
    data = client.get(f"/api/guilds/{gid}").get_json()
    assert data["emblem_url"] is None and data["video_id"] is None
    assert data["media_review"]["emblem"]["pending"] is True
    preview = client.get(data["media_review"]["emblem"]["pending_preview"])
    assert preview.status_code == 200 and preview.mimetype == "image/webp"
    assert not any(webapp_config.GUILD_UPLOADS_DIR.glob("*.webp"))
    # Moderators get an alert, members can't review
    assert any(n["channel"] == "discord_mod" for n in _outbox(tmp_path))
    assert client.get("/api/mod/guilds").status_code == 403

    _login(client, "admin_user_1", "AdminUser")
    queue = client.get("/api/mod/guilds").get_json()["pending"]
    assert {q["kind"] for q in queue} == {"emblem", "video"}
    emblem = next(q for q in queue if q["kind"] == "emblem")
    video = next(q for q in queue if q["kind"] == "video")
    assert client.get(emblem["preview"]).status_code == 200
    assert client.post(f"/api/mod/guilds/media/{emblem['id']}/approve").status_code == 200
    assert client.post(f"/api/mod/guilds/media/{video['id']}/reject", json={"reason": "Not Sorcery"}).status_code == 200
    assert client.post(f"/api/mod/guilds/media/{video['id']}/approve").status_code == 400  # already reviewed

    data = client.get(f"/api/guilds/{gid}").get_json()
    assert data["emblem_url"].startswith("/static/uploads/guilds/")
    assert data["video_id"] is None
    assert data["media_review"]["video"]["rejected_reason"] == "Not Sorcery"
    assert len(list(webapp_config.GUILD_UPLOADS_DIR.glob("*.webp"))) == 1
    assert not any(webapp_config.GUILD_PENDING_UPLOADS_DIR.glob("*.webp"))
    dms = [n for n in _outbox(tmp_path) if n["recipient"] == "111111111111111111"]
    assert any("approved" in n["subject"] for n in dms) and any("Not Sorcery" in n["body"] for n in dms)

    # Moderator takes the emblem down
    assert client.delete(f"/api/guilds/{gid}/media/emblem", json={"reason": "Rule 3"}).status_code == 200
    assert client.get(f"/api/guilds/{gid}").get_json()["emblem_url"] is None
    assert not any(webapp_config.GUILD_UPLOADS_DIR.glob("*.webp"))


def test_newer_upload_replaces_pending_one(client):
    gid = _create(client)
    for color in ((1, 2, 3), (4, 5, 6)):
        client.post(f"/api/guilds/{gid}/media/banner",
                    data={"image": (io.BytesIO(_png(color=color)), "b.png")}, content_type="multipart/form-data")
    assert len(list(webapp_config.GUILD_PENDING_UPLOADS_DIR.glob("*.webp"))) == 1
    _login(client, "admin_user_1", "AdminUser")
    assert len(client.get("/api/mod/guilds").get_json()["pending"]) == 1


def test_not_a_picture(client):
    gid = _create(client)
    resp = client.post(f"/api/guilds/{gid}/media/emblem",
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
    data = client.get(f"/api/guilds/{gid}").get_json()
    assert data["season"]["wins"] == 2 and data["season"]["losses"] == 1
    assert data["members"][0]["season"] == {"wins": 2, "losses": 1, "games": 3}


def test_profile_chips(client):
    gid = _create(client)
    chips = client.get("/api/player/111111111111111111/guilds").get_json()["guilds"]
    assert chips == [{"id": gid, "name": "Frog Squad", "tag": "FROG", "role": "leader", "emblem_url": None}]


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
    client.patch(f"/api/guilds/{gid}", json={"name": "Toad Squad"})
    assert fake.calls[-1][0] == "PATCH" and fake.calls[-1][2]["name"] == "Toad Squad [FROG]"

    _login(client, "500000000000000001", "Joiner")
    client.post(f"/api/guilds/join/{code}")
    assert fake.calls[-1] == ("PUT", f"/guilds/1/members/500000000000000001/roles/{role}", None)
    client.post(f"/api/guilds/{gid}/leave")
    assert fake.calls[-1] == ("DELETE", f"/guilds/1/members/500000000000000001/roles/{role}", None)

    _login(client, "111111111111111111", "Leader")
    client.delete(f"/api/guilds/{gid}")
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
    assert client.post(f"/api/guilds/join/{code}").status_code == 200
    # Role made now and given to everyone already in the guild
    puts = [c[1] for c in fake.calls if c[0] == "PUT"]
    assert len(puts) == 2 and any("111111111111111111" in p for p in puts)


def test_achievements_unlock_and_stay(client, match_db, tmp_path):
    gid = _create(client)
    data = client.get(f"/api/guilds/{gid}").get_json()
    earned = {a["key"] for a in data["achievements"] if a["earned_at"]}
    assert earned == {"founded"}
    party = next(a for a in data["achievements"] if a["key"] == "party")
    assert party["progress"] == 1 and party["target"] == 5

    seed_matches(match_db, [{"winner_id": "111111111111111111", "loser_id": "9"}])
    code = _invite(client, gid)
    for i in range(4):
        _login(client, f"60000000000000000{i}", f"P{i}")
        client.post(f"/api/guilds/join/{code}")
    data = client.get(f"/api/guilds/{gid}").get_json()
    earned = {a["key"] for a in data["achievements"] if a["earned_at"]}
    assert {"founded", "party", "first_win"} <= earned
    assert any(n["subject"].endswith("earned an achievement") for n in _outbox(tmp_path))

    # Members leave: Full Party is kept
    for i in range(4):
        _login(client, f"60000000000000000{i}", f"P{i}")
        client.post(f"/api/guilds/{gid}/leave")
    data = client.get(f"/api/guilds/{gid}").get_json()
    assert "party" in {a["key"] for a in data["achievements"] if a["earned_at"]}
    card = client.get("/api/guilds").get_json()["guilds"][0]
    assert {"founded", "party", "first_win"} <= {a["key"] for a in card["achievements"]}
