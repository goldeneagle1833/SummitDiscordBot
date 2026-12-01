"""Tests for !sort_avatar_chats: grouping avatar chats by the role-message sets."""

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

from cogs import avatar_chat_sort as acs  # noqa: E402
from cogs import reaction_roles as rr  # noqa: E402


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(acs, "MOVE_PAUSE_SECONDS", 0)


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = str(tmp_path / "match_records.db")
    monkeypatch.setattr(rr, "DB_PATH", path)
    monkeypatch.setattr(acs.config, "AVATAR_ROLES_CHANNEL_ID", None, raising=False)
    rr._ensure_tables()
    return path


def _msg(path, mid, title, roles, managed=1, channel="100", label=""):
    conn = sqlite3.connect(path)
    conn.execute(
        "INSERT INTO reaction_role_messages (channel_id, message_id, label, title, managed) "
        "VALUES (?, ?, ?, ?, ?)", (channel, mid, label, title, managed))
    for i, r in enumerate(roles):
        conn.execute(
            "INSERT INTO reaction_role_mappings (message_id, emoji, role_id) VALUES (?, ?, ?)",
            (mid, f"e{mid}{i}", str(r)))
    conn.commit()
    conn.close()


def test_group_name_strips_suffix():
    assert acs.group_name("Gothic Avatar Roles") == "Gothic"
    assert acs.group_name("Alpha/Beta Avatar Roles") == "Alpha/Beta"
    assert acs.group_name("Baldassare Travels Avatar Roles") == "Baldassare Travels"
    assert acs.group_name("Clubs") == "Clubs"
    assert acs.category_name("Gothic") == "-----Gothic-----"


def test_load_groups_uses_bot_posts_in_posting_order(db):
    # Old hand-made message in another channel is ignored.
    _msg(db, "50", "", [1, 2, 3], managed=0, channel="999", label="Role Assignment Part 1")
    _msg(db, "300", "Gothic Avatar Roles", [30, 31])
    _msg(db, "200", "Alpha/Beta Avatar Roles", [20, 21, 22])
    _msg(db, "400", "Baldassare Travels Avatar Roles", [40])
    channel, groups = acs.load_groups(db)
    assert channel == 100
    assert [g.name for g in groups] == ["Alpha/Beta", "Gothic", "Baldassare Travels"]
    assert groups[0].role_ids == [20, 21, 22]


def test_load_groups_falls_back_to_hand_made_messages(db):
    _msg(db, "50", "", [1, 2], managed=0, label="Part 1")
    channel, groups = acs.load_groups(db)
    assert channel == 100 and [g.name for g in groups] == ["Part 1"]


def test_load_groups_empty(db):
    assert acs.load_groups(db) == (None, [])


def _chat(cid, name, *roles):
    return acs.ChatInfo(cid, name, set(roles))


def test_plan_orders_by_set_then_role_order():
    groups = [acs.Group("Alpha/Beta", [20, 21]), acs.Group("Gothic", [30, 31]),
              acs.Group("Empty", [99])]
    chats = [
        _chat(1, "avatar-roles"),
        _chat(2, "frosties", 31),
        _chat(3, "sparky", 21, 777),   # 777 = mod role, not in any message
        _chat(4, "waveshaper", 20),
        _chat(5, "and-a-bliss", 30),
        _chat(6, "voice-lobby", 777),
    ]
    plan = acs.plan_layout(groups, chats)
    assert [c.name for c in plan.unmatched] == ["avatar-roles", "voice-lobby"]
    assert [(g.name, [c.name for c in cs]) for g, cs in plan.groups] == [
        ("Alpha/Beta", ["waveshaper", "sparky"]),
        ("Gothic", ["and-a-bliss", "frosties"]),
        ("Empty", []),
    ]
    assert plan.clashes == []


def test_plan_reports_chat_in_two_sets():
    groups = [acs.Group("A", [1]), acs.Group("B", [2])]
    plan = acs.plan_layout(groups, [_chat(9, "both", 1, 2)])
    assert [c.name for c in plan.groups[0][1]] == ["both"]
    assert plan.clashes[0][1] == ["A", "B"]


def test_chat_roles_only_counts_roles_allowed_to_view(monkeypatch):
    class FakeRole:
        def __init__(self, rid, default=False):
            self.id = rid
            self._d = default

        def is_default(self):
            return self._d

    monkeypatch.setattr(acs.discord, "Role", FakeRole)
    allow = SimpleNamespace(view_channel=True)
    deny = SimpleNamespace(view_channel=False)
    unset = SimpleNamespace(view_channel=None)
    channel = SimpleNamespace(overwrites={
        FakeRole(1, default=True): deny,
        FakeRole(20): allow,
        FakeRole(21): unset,
        FakeRole(22): deny,
        object(): allow,  # a member overwrite
    })
    assert acs.chat_roles(channel) == {20}


def test_describe_lists_set_categories():
    groups = [acs.Group("Gothic", [30])]
    plan = acs.plan_layout(groups, [_chat(1, "avatar-roles"), _chat(2, "bliss", 30)])
    text = acs.describe(plan, acs.MODE_SETS, "-----Avatar-Chats-----")
    assert "**-----Gothic-----**\n  #bliss" in text
    assert text.startswith("**-----Avatar-Chats-----**\n  #avatar-roles")


def _cat(cid, name, pos):
    return SimpleNamespace(id=cid, name=name, position=pos, overwrites={"o": 1})


@pytest.mark.asyncio
async def test_apply_sets_never_syncs_permissions():
    home = _cat(10, "-----Avatar-Chats-----", 1)
    rumble = _cat(11, "-----RUMBLE DOME-----", 2)
    top = _cat(9, "Welcome", 0)
    created = []

    async def create_category(name, overwrites, reason):
        cat = _cat(100 + len(created), name, 99)
        created.append((cat, overwrites))
        guild.categories.append(cat)
        return cat

    http = SimpleNamespace(bulk_channel_update=AsyncMock())
    guild = SimpleNamespace(id=1, categories=[top, home, rumble],
                            create_category=create_category,
                            _state=SimpleNamespace(http=http))
    groups = [acs.Group("Alpha/Beta", [20]), acs.Group("Gothic", [30]), acs.Group("BT", [40])]
    plan = acs.plan_layout(groups, [_chat(1, "avatar-roles"), _chat(2, "wave", 20),
                                    _chat(3, "bliss", 30)])
    cog = acs.AvatarChatSortCog(MagicMock())
    by_id = {1: SimpleNamespace(category_id=10), 2: SimpleNamespace(category_id=10),
             3: SimpleNamespace(category_id=10)}
    moved = await cog._apply(guild, home, plan, acs.MODE_SETS, by_id)
    assert moved == 2
    # Only sets with chats get a category, copying home's category permissions.
    assert [c.name for c, _ in created] == ["-----Alpha/Beta-----", "-----Gothic-----"]
    assert all(ow == home.overwrites for _, ow in created)

    calls = [c.args[1] for c in http.bulk_channel_update.await_args_list]
    assert [p["id"] for p in calls[0]] == [9, 10, 100, 101, 11]
    # Discord allows one parent change per request: each move is its own call.
    moves = [c for c in calls[1:] if any("parent_id" in p for p in c)]
    assert moves == [
        [{"id": 2, "parent_id": 100, "lock_permissions": False}],
        [{"id": 3, "parent_id": 101, "lock_permissions": False}],
    ]
    # #avatar-roles is already home, so it isn't moved; positions go in one request.
    assert calls[-1] == [{"id": 1, "position": 0}, {"id": 2, "position": 0},
                         {"id": 3, "position": 0}]


@pytest.mark.asyncio
async def test_apply_sets_reuses_existing_categories():
    home = _cat(10, "-----Avatar-Chats-----", 1)
    gothic = _cat(50, "-----Gothic-----", 2)
    guild = SimpleNamespace(id=1, categories=[home, gothic],
                            create_category=AsyncMock(),
                            _state=SimpleNamespace(http=SimpleNamespace(bulk_channel_update=AsyncMock())))
    plan = acs.plan_layout([acs.Group("Gothic", [30])], [_chat(3, "bliss", 30)])
    await acs.AvatarChatSortCog(MagicMock())._apply(guild, home, plan, acs.MODE_SETS, {})
    guild.create_category.assert_not_awaited()


@pytest.mark.asyncio
async def test_apply_one_category_keeps_everything_in_home():
    home = _cat(10, "-----Avatar-Chats-----", 1)
    http = SimpleNamespace(bulk_channel_update=AsyncMock())
    guild = SimpleNamespace(id=1, categories=[home], create_category=AsyncMock(),
                            _state=SimpleNamespace(http=http))
    groups = [acs.Group("A", [20]), acs.Group("G", [30])]
    plan = acs.plan_layout(groups, [_chat(3, "bliss", 30), _chat(1, "avatar-roles"),
                                    _chat(2, "wave", 20)])
    by_id = {1: SimpleNamespace(category_id=10), 2: SimpleNamespace(category_id=10),
             3: SimpleNamespace(category_id=77)}  # bliss sits in a set category
    await acs.AvatarChatSortCog(MagicMock())._apply(guild, home, plan, acs.MODE_ONE, by_id)
    guild.create_category.assert_not_awaited()
    calls = [c.args[1] for c in http.bulk_channel_update.await_args_list]
    assert calls == [
        [{"id": 3, "parent_id": 10, "lock_permissions": False}],
        [{"id": 1, "position": 0}, {"id": 2, "position": 1}, {"id": 3, "position": 2}],
    ]


@pytest.mark.asyncio
async def test_rerun_after_partial_move_only_moves_whats_left():
    home = _cat(10, "-----Avatar-Chats-----", 1)
    alpha = _cat(50, "-----Alpha/Beta-----", 2)
    http = SimpleNamespace(bulk_channel_update=AsyncMock())
    guild = SimpleNamespace(id=1, categories=[home, alpha], create_category=AsyncMock(),
                            _state=SimpleNamespace(http=http))
    plan = acs.plan_layout([acs.Group("Alpha/Beta", [20])],
                           [_chat(2, "wave", 20), _chat(4, "sparky", 20)])
    by_id = {2: SimpleNamespace(category_id=50), 4: SimpleNamespace(category_id=10)}
    await acs.AvatarChatSortCog(MagicMock())._apply(guild, home, plan, acs.MODE_SETS, by_id)
    guild.create_category.assert_not_awaited()
    moves = [c.args[1] for c in http.bulk_channel_update.await_args_list
             if any("parent_id" in p for p in c.args[1])]
    assert moves == [[{"id": 4, "parent_id": 50, "lock_permissions": False}]]


@pytest.mark.asyncio
async def test_command_errors_are_reported_in_channel():
    from discord.ext import commands as dcommands
    cog = acs.AvatarChatSortCog(MagicMock())
    ctx = SimpleNamespace(send=AsyncMock())
    err = dcommands.CommandInvokeError(RuntimeError("boom"))
    await cog.sort_avatar_chats_error(ctx, err)
    assert "RuntimeError: boom" in ctx.send.await_args.args[0]

    ctx.send.reset_mock()
    await cog.sort_avatar_chats_error(ctx, dcommands.MissingPermissions(["administrator"]))
    assert "administrator" in ctx.send.await_args.args[0]
