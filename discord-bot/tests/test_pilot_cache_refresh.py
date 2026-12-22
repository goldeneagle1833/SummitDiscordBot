"""Bot pilots follow the website's Admin > Pilots switch (Bruce 2026-12-22:
DragonlordQueue on in admin, but the LFG message never showed it)."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import services.pilots_service as ps


@pytest.fixture(autouse=True)
def _fresh_cache(monkeypatch):
    monkeypatch.setattr(ps, "_cache", {})
    monkeypatch.setattr(ps, "_cache_loaded", False)
    monkeypatch.setattr(ps, "_cache_loaded_at", 0.0)


def test_switch_made_elsewhere_is_seen_after_cache_window(monkeypatch):
    rows = [{"name": "DragonlordQueue", "enabled": False}]
    monkeypatch.setattr(ps, "get_all_pilots", lambda: [dict(r) for r in rows])
    clock = [1000.0]
    monkeypatch.setattr(ps.time, "monotonic", lambda: clock[0])

    assert ps.is_pilot_active("DragonlordQueue") is False
    rows[0]["enabled"] = True  # the website writes the table
    clock[0] += ps.CACHE_SECONDS - 1
    assert ps.is_pilot_active("DragonlordQueue") is False  # still cached
    clock[0] += 2
    assert ps.is_pilot_active("DragonlordQueue") is True


def test_db_error_keeps_last_known_values(monkeypatch):
    monkeypatch.setattr(ps, "get_all_pilots", lambda: [{"name": "X", "enabled": True}])
    clock = [0.0]
    monkeypatch.setattr(ps.time, "monotonic", lambda: clock[0])
    assert ps.is_pilot_active("X") is True

    def boom():
        raise RuntimeError("database is locked")

    monkeypatch.setattr(ps, "get_all_pilots", boom)
    clock[0] += ps.CACHE_SECONDS + 1
    assert ps.is_pilot_active("X") is True


def test_db_error_before_first_load_means_off(monkeypatch):
    def boom():
        raise RuntimeError("database is locked")

    monkeypatch.setattr(ps, "get_all_pilots", boom)
    assert ps.is_pilot_active("X") is False


@pytest.mark.asyncio
async def test_lfg_message_redrawn_when_enabled_queues_change():
    from cogs.lfg.cog import LFGCog

    cog = MagicMock()
    cog._last_enabled_queues = ("ranked",)
    cog.clean_expired_lfg = MagicMock()
    cog.clean_expired_processed_matches = MagicMock()
    cog.update_lfg_status = AsyncMock()
    defs = [{"type": "ranked"}, {"type": "dragonlord"}]
    with patch("cogs.lfg.cog.enabled_queue_definitions", return_value=defs), \
         patch("cogs.lfg.avatar_alert.refresh_avatar_alerts", new=AsyncMock()):
        await LFGCog.check_expired_queue.coro(cog)
        cog.update_lfg_status.assert_awaited_once()
        assert cog._last_enabled_queues == ("ranked", "dragonlord")
        cog.update_lfg_status.reset_mock()
        await LFGCog.check_expired_queue.coro(cog)  # no change: no redraw
        cog.update_lfg_status.assert_not_awaited()


@pytest.mark.asyncio
async def test_pilot_command_refreshes_lfg_message():
    from cogs.pilots import PilotsCog

    lfg = MagicMock(update_lfg_status=AsyncMock())
    bot = MagicMock()
    bot.get_cog.return_value = lfg
    cog = PilotsCog(bot)
    ctx = MagicMock(send=AsyncMock())
    with patch("cogs.pilots.enable_pilot"):
        await PilotsCog.pilot_on.callback(cog, ctx, "DragonlordQueue")
    lfg.update_lfg_status.assert_awaited_once()
