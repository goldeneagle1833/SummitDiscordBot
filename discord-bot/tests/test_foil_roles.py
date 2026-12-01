"""Tests for !foil_roles: rainbow foil Discord roles driven by the website's badges."""

import sqlite3
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

if "config" not in sys.modules:
    try:
        import config  # noqa: F401
    except ImportError:
        fake_config = ModuleType("config")
        fake_config.GUILD_ID = 1
        sys.modules["config"] = fake_config

from cogs import foil_roles as fr  # noqa: E402


@pytest.fixture()
def avatars(monkeypatch):
    """The avatar list the cog makes roles for (default: none beyond holders)."""
    import utils.avatars as av
    names = []
    monkeypatch.setattr(av, "get_avatar_names", lambda *a, **k: list(names))
    return names


@pytest.fixture()
def db(tmp_path, monkeypatch, avatars):
    path = str(tmp_path / "match_records.db")
    monkeypatch.setattr(fr, "DB_PATH", path)
    monkeypatch.setattr(fr, "EDIT_PAUSE_SECONDS", 0)
    conn = sqlite3.connect(path)
    # same layout the web app makes (services/event_avatar_badges.py)
    conn.execute(
        """CREATE TABLE event_avatar_badges (
               folder TEXT NOT NULL, avatar TEXT NOT NULL, user_id TEXT NOT NULL,
               event_name TEXT, event_date TEXT, place INTEGER, deck_id TEXT,
               wins INTEGER, losses INTEGER, draws INTEGER, avatar_players INTEGER,
               field_size INTEGER, awarded_by TEXT, awarded_at TEXT NOT NULL,
               PRIMARY KEY (folder, avatar, user_id))"""
    )
    conn.commit()
    conn.close()
    return path


def _badge(path, folder, avatar, user_id):
    conn = sqlite3.connect(path)
    conn.execute(
        "INSERT INTO event_avatar_badges (folder, avatar, user_id, awarded_at) VALUES (?, ?, ?, 'x')",
        (folder, avatar, user_id),
    )
    conn.commit()
    conn.close()


def test_load_holders_splits_google_accounts(db):
    _badge(db, "aotr", "Druid", "111")
    _badge(db, "aotr", "Druid", "google_abc")
    _badge(db, "scg", "Druid", "222")
    _badge(db, "scg", "Sparkmage", "111")
    holders, site_only = fr.load_holders()
    assert holders == {"Druid": {111, 222}, "Sparkmage": {111}}
    assert site_only == {"Druid": {"google_abc"}}


def test_load_holders_without_badge_table(tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "DB_PATH", str(tmp_path / "empty.db"))
    assert fr.load_holders() == ({}, {})


def test_plan_creates_adds_removes():
    plan = fr.plan_sync(
        holders={"Druid": {1, 2, 9}, "Seer": {3}},
        site_only={"Druid": {"google_x"}},
        roles={"Seer": 50, "Witch": 60},
        role_members={50: {4}, 60: {5}},
        server_members={1, 2, 3, 4, 5},
    )
    assert plan.create == ["Druid"]
    assert plan.add == {"Druid": [1, 2], "Seer": [3]}
    assert plan.remove == {"Seer": [4], "Witch": [5]}
    assert plan.not_in_server == {"Druid": [9]}
    assert plan.site_only == {"Druid": 1}
    assert plan.stale_roles == ["Witch"]


def test_plan_nothing_to_do():
    plan = fr.plan_sync({"Seer": {3}}, {}, {"Seer": 50}, {50: {3}}, {3})
    assert not (plan.create or plan.add or plan.remove)
    assert "already matches" in fr.describe(plan, fr.ServerStyle(False, False, 0, 0), fr.ICON_ART, {})


def test_avatar_image_matches_like_site(tmp_path):
    for f in ("got-animist-b-f.png", "sparkmage.png", "art-druid-bt-s-r.png", "readme.txt"):
        (tmp_path / f).write_bytes(b"x")
    assert fr.avatar_image_file("Sparkmage", str(tmp_path)).endswith("sparkmage.png")
    assert fr.avatar_image_file("Animist", str(tmp_path)).endswith("got-animist-b-f.png")
    assert fr.avatar_image_file("Druid", str(tmp_path)).endswith("art-druid-bt-s-r.png")
    assert fr.avatar_image_file("Nobody", str(tmp_path)) is None


def test_icon_bytes_square_png(tmp_path):
    from PIL import Image
    p = tmp_path / "a.png"
    Image.new("RGB", (380, 531), "red").save(p)
    data = fr.icon_bytes(str(p))
    assert data and data[:4] == b"\x89PNG"
    import io
    assert Image.open(io.BytesIO(data)).size == (fr.ICON_SIZE, fr.ICON_SIZE)


def test_style_holographic_with_icons(tmp_path, monkeypatch):
    from PIL import Image
    Image.new("RGB", (40, 60), "blue").save(tmp_path / "seer.png")
    monkeypatch.setattr(fr, "AVATAR_IMAGES_DIR", str(tmp_path))
    style = fr.server_style(SimpleNamespace(features=["ROLE_ICONS", "ENHANCED_ROLE_COLORS"], premium_tier=2,
                                            premium_subscription_count=8))
    kw, look = fr.style_kwargs("Seer", style, fr.ICON_ART)
    assert (kw["colour"], kw["secondary_colour"], kw["tertiary_colour"]) == fr.HOLOGRAPHIC
    assert isinstance(kw["display_icon"], bytes)
    assert look == "holographic + avatar icon"
    kw, _ = fr.style_kwargs("No Art", style, fr.ICON_ART)
    assert kw["display_icon"] == fr.RAINBOW_EMOJI


def test_style_fallback_unboosted():
    style = fr.server_style(SimpleNamespace(features=[], premium_tier=0, premium_subscription_count=0))
    kw, look = fr.style_kwargs("Seer", style, fr.ICON_ART)
    assert kw == {"colour": fr.FOIL_PURPLE}
    assert look == "foil purple"


def test_parse_colour():
    assert fr.parse_colour("#a77bff") == 0xA77BFF
    assert fr.parse_colour("holo") == fr.HOLOGRAPHIC
    assert fr.parse_colour("🌈") is None


def test_auto_sync_setting(db):
    assert not fr.auto_sync_on()
    fr.set_auto_sync(True)
    assert fr.auto_sync_on()
    fr.set_auto_sync(False)
    assert not fr.auto_sync_on()


def _guild(members, roles):
    role_objs = {}

    def get_role(rid):
        return role_objs.get(rid)

    guild = MagicMock()
    guild.features = []
    guild.premium_tier = 0
    guild.premium_subscription_count = 0
    guild.members = members
    guild.get_member = lambda mid: next((m for m in members if m.id == mid), None)
    guild.get_role = get_role
    next_id = [500]

    async def create_role(**kw):
        next_id[0] += 1
        role = SimpleNamespace(id=next_id[0], name=kw["name"], members=[], kw=kw)
        role_objs[role.id] = role
        return role

    guild.create_role = AsyncMock(side_effect=create_role)
    for r in roles:
        role_objs[r.id] = r
    return guild


def _member(mid, roles=None):
    m = SimpleNamespace(id=mid, display_name=f"P{mid}", roles=list(roles or []))

    async def add_roles(*rs, reason=None):
        for r in rs:
            m.roles.append(r)
            r.members.append(m)

    async def remove_roles(*rs, reason=None):
        for r in rs:
            m.roles.remove(r)
            r.members.remove(m)

    m.add_roles = add_roles
    m.remove_roles = remove_roles
    return m


@pytest.mark.asyncio
async def test_sync_creates_role_and_gives_it(db):
    _badge(db, "aotr", "Druid", "1")
    _badge(db, "aotr", "Druid", "google_z")
    a, b = _member(1), _member(2)
    guild = _guild([a, b], [])
    cog = fr.FoilRolesCog.__new__(fr.FoilRolesCog)
    import asyncio
    cog._lock = asyncio.Lock()
    _, (made, added, removed) = await cog.sync(guild)
    assert (made, added, removed) == (1, 1, 0)
    role = guild.create_role.call_args.kwargs
    assert role["name"] == "🌈 Rainbow Foil Druid"
    assert role["permissions"].value == 0
    assert [r.name for r in a.roles] == ["🌈 Rainbow Foil Druid"]
    assert b.roles == []
    assert fr.tracked_roles() == {"Druid": 501}

    # award undone on the site -> role taken away, role itself kept
    conn = sqlite3.connect(db)
    conn.execute("DELETE FROM event_avatar_badges")
    conn.commit()
    conn.close()
    _, (made, added, removed) = await cog.sync(guild)
    assert (made, added, removed) == (0, 0, 1)
    assert a.roles == []
    assert fr.tracked_roles() == {"Druid": 501}


@pytest.mark.asyncio
async def test_sync_never_touches_untracked_roles(db):
    other = SimpleNamespace(id=77, name="Rainbow Foil Druid", members=[])
    a = _member(1, [other])
    other.members.append(a)
    guild = _guild([a], [other])
    cog = fr.FoilRolesCog.__new__(fr.FoilRolesCog)
    import asyncio
    cog._lock = asyncio.Lock()
    await cog.sync(guild)
    assert a.roles == [other]


def test_emoji_name():
    assert fr.emoji_name("Sparkmage") == "Sparkmage"
    assert fr.emoji_name("Avatar of Air") == "Avatar_of_Air"
    assert fr.emoji_name("Realm-Eater") == "Realm_Eater"
    assert fr.emoji_name("!") == ""


def test_plan_emojis(tmp_path):
    for f in ("sparkmage.png", "seer.png", "druid.png", "witch.png"):
        (tmp_path / f).write_bytes(b"x")
    plan = fr.plan_emojis(["Sparkmage", "Seer", "Templar", "Druid", "Witch"], {"seer"}, 2, str(tmp_path))
    assert [n for _, n, _ in plan.upload] == ["Sparkmage", "Druid"]
    assert plan.existing == ["Seer"]
    assert plan.no_picture == ["Templar"]
    assert plan.over_limit == ["Witch"]


@pytest.mark.asyncio
async def test_avatar_emojis_preview_then_go(tmp_path, monkeypatch):
    from PIL import Image
    Image.new("RGB", (60, 80), "red").save(tmp_path / "sparkmage.png")
    monkeypatch.setattr(fr, "AVATAR_IMAGES_DIR", str(tmp_path))
    monkeypatch.setattr(fr, "EDIT_PAUSE_SECONDS", 0)
    import utils.avatars as av
    monkeypatch.setattr(av, "get_avatar_names", lambda *a, **k: ["Sparkmage", "Seer"])
    guild = MagicMock()
    guild.emojis = []
    guild.emoji_limit = 50
    guild.me.guild_permissions = SimpleNamespace(create_expressions=True, manage_emojis=False)
    guild.create_custom_emoji = AsyncMock(return_value="<:Sparkmage:1>")
    ctx = SimpleNamespace(guild=guild, send=AsyncMock())
    cog = fr.FoilRolesCog.__new__(fr.FoilRolesCog)
    cog.bot = MagicMock()
    await fr.FoilRolesCog.avatar_emojis.callback(cog, ctx)
    guild.create_custom_emoji.assert_not_called()
    assert "Preview" in ctx.send.call_args_list[0].args[0]
    await fr.FoilRolesCog.avatar_emojis.callback(cog, ctx, "go")
    kw = guild.create_custom_emoji.call_args.kwargs
    assert kw["name"] == "Sparkmage" and kw["image"][:4] == b"\x89PNG"
    assert "Uploaded 1" in ctx.send.call_args_list[-1].args[0]


def test_plan_makes_every_avatar_role_and_merges_spellings():
    plan = fr.plan_sync({"Frost Mage": {1}}, {}, {"Seer": 50}, {50: set()}, {1},
                        all_avatars=["Frostmage", "Seer", "Witch"])
    assert plan.create == ["Frostmage", "Witch"]
    assert plan.add == {"Frostmage": [1]}
    assert plan.stale_roles == []
    assert set(plan.empty) == {"Seer", "Witch"}
    text = fr.describe(plan, fr.ServerStyle(False, True, 2, 9), fr.ICON_ART, {})
    assert "1 of the new roles have no holder yet" in text


@pytest.mark.asyncio
async def test_sync_creates_roles_without_holders(db, avatars):
    avatars.extend(["Druid", "Witch"])
    _badge(db, "aotr", "Druid", "1")
    a = _member(1)
    guild = _guild([a], [])
    cog = fr.FoilRolesCog.__new__(fr.FoilRolesCog)
    import asyncio
    cog._lock = asyncio.Lock()
    _, (made, added, removed) = await cog.sync(guild)
    assert (made, added, removed) == (2, 1, 0)
    assert set(fr.tracked_roles()) == {"Druid", "Witch"}
    assert [r.name for r in a.roles] == ["🌈 Rainbow Foil Druid"]
