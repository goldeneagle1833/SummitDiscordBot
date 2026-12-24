"""
Shared test fixtures for Discord bot tests.

Provides mock Discord objects, database setup, and common test utilities.
"""

import pytest
import asyncio
import sqlite3
import os
import sys
from unittest.mock import MagicMock, AsyncMock, patch
from datetime import datetime, timedelta

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# The bot code opens its databases by relative name ("match_records.db"),
# and some modules create them as soon as they are imported. Run the tests
# from a scratch folder so a test run never touches real databases in
# discord-bot/, and so parallel workers (pytest -n) each get their own copy.
# A memory-backed folder is used when the machine has one.
import shutil
import tempfile

_FAST_TMP = "/dev/shm" if os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK) else None
_scratch = {}


def _enter_scratch_folder():
    if not _scratch:
        _scratch["start"] = os.getcwd()
        _scratch["dir"] = tempfile.mkdtemp(prefix="summit_bot_tests_", dir=_FAST_TMP)
        os.chdir(_scratch["dir"])


# A parallel worker switches right away. A normal run switches just before
# collecting (pytest finds "tests/" from where it was started either way).
# The parallel run's main process never imports the tests, so it stays put.
if os.environ.get("PYTEST_XDIST_WORKER"):
    _enter_scratch_folder()


@pytest.hookimpl(tryfirst=True)
def pytest_collection(session):
    if not hasattr(session.config, "workerinput") and session.config.getoption("numprocesses", None):
        return  # parallel run's main process: workers do the collecting
    _enter_scratch_folder()


def pytest_unconfigure(config):
    if _scratch:
        os.chdir(_scratch["start"])
        shutil.rmtree(_scratch["dir"], ignore_errors=True)
        _scratch.clear()

import repositories.elo_repo as elo_repo

from utils.database import create_db
from repositories.blocked_users_repo import create_blocked_users_table
from repositories.pairing_bans_repo import create_pairing_bans_table


@pytest.fixture(scope="session")
def event_loop():
    """Create an event loop for async tests."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(autouse=True)
def setup_test_databases():
    """Setup and cleanup test databases before each test."""
    elo_repo._dual_elo_migrated = False

    # Remove any existing test databases
    for db_path in ["match_records.db", "elo.db"]:
        if os.path.exists(db_path):
            try:
                os.remove(db_path)
            except PermissionError:
                pass

    # Create fresh test database
    create_db()
    create_blocked_users_table()
    create_pairing_bans_table()

    # Create ELO database
    conn = sqlite3.connect("elo.db")
    cur = conn.cursor()
    cur.execute(
        """CREATE TABLE IF NOT EXISTS overall_standings
           (user_id INTEGER PRIMARY KEY,
            user_display_name TEXT,
            online_elo INTEGER DEFAULT 1500,
            online_event_elo INTEGER DEFAULT 1500,
            paper_elo INTEGER DEFAULT 1500,
            paper_event_elo INTEGER DEFAULT 1500)"""
    )
    cur.execute(
        """CREATE TABLE IF NOT EXISTS events (
           event_id INTEGER PRIMARY KEY AUTOINCREMENT,
           event_name TEXT NOT NULL,
           start_date TEXT NOT NULL,
           end_date TEXT,
           is_active BOOLEAN DEFAULT 1)"""
    )
    conn.commit()
    conn.close()

    conn = sqlite3.connect("match_records.db")
    cur = conn.cursor()
    cur.execute(
        """CREATE TABLE IF NOT EXISTS ladder_challenges (
           challenge_id INTEGER PRIMARY KEY AUTOINCREMENT,
           challenger_id INTEGER NOT NULL,
           challenged_id INTEGER NOT NULL,
           challenger_rank INTEGER,
           challenged_rank INTEGER,
           stakes_multiplier TEXT DEFAULT 'Normal',
           status TEXT DEFAULT 'pending',
           created_at TEXT NOT NULL,
           expires_at TEXT NOT NULL,
           responded_at TEXT,
           accepted_at TEXT,
           completed_at TEXT,
           winner_id INTEGER,
           match_id INTEGER,
           guild_id INTEGER)"""
    )
    conn.commit()
    conn.close()

    yield  # Run the test

    # Teardown: Clean up test databases
    for db_path in ["match_records.db", "elo.db"]:
        if os.path.exists(db_path):
            try:
                os.remove(db_path)
            except PermissionError:
                pass


@pytest.fixture
def mock_user():
    """Create a mock Discord User."""
    user = MagicMock()
    user.id = 123456789
    user.global_name = "TestUser"
    user.display_name = "TestUser"
    user.mention = "<@123456789>"
    return user


@pytest.fixture
def mock_user_2():
    """Create a second mock Discord User."""
    user = MagicMock()
    user.id = 987654321
    user.global_name = "OtherUser"
    user.display_name = "OtherUser"
    user.mention = "<@987654321>"
    return user


@pytest.fixture
def mock_guild():
    """Create a mock Discord Guild."""
    guild = MagicMock()
    guild.id = 111111111
    guild.name = "TestGuild"
    return guild


@pytest.fixture
def mock_channel():
    """Create a mock Discord Channel."""
    channel = MagicMock()
    channel.id = 222222222
    channel.name = "test-channel"
    channel.send = AsyncMock()
    return channel


@pytest.fixture
def mock_interaction(mock_user, mock_guild, mock_channel):
    """Create a mock Discord Interaction."""
    interaction = MagicMock()
    interaction.user = mock_user
    interaction.guild = mock_guild
    interaction.channel = mock_channel
    interaction.response.defer = AsyncMock()
    interaction.response.edit_message = AsyncMock()
    interaction.response.send_message = AsyncMock()
    interaction.response.send_modal = AsyncMock()
    interaction.followup.send = AsyncMock()
    interaction.edit_original_response = AsyncMock()
    return interaction


@pytest.fixture
def mock_bot(mock_user):
    """Create a mock Discord Bot."""
    bot = MagicMock()
    bot.user = mock_user
    bot.user.id = 111222333
    bot.fetch_user = AsyncMock()
    bot.get_cog = MagicMock()
    bot.get_channel = MagicMock()
    bot.get_guild = MagicMock()
    bot.get_context = AsyncMock()
    return bot


@pytest.fixture
def mock_ctx(mock_user, mock_guild, mock_channel, mock_bot):
    """Create a mock Discord Context."""
    ctx = MagicMock()
    ctx.bot = mock_bot
    ctx.author = mock_user
    ctx.guild = mock_guild
    ctx.channel = mock_channel
    ctx.send = AsyncMock()
    ctx.message = MagicMock()
    ctx.message.created_at = datetime.now()
    return ctx


@pytest.fixture
def mock_config():
    """Create mock config values."""
    with patch("config.LFG_CHANNEL_ID", 222222222), patch(
        "config.GUILD_ID", 111111111
    ), patch("config.DM_DISABLED_CHANNEL_ID", 333333333), patch(
        "config.MILESTONE_CHANNEL_ID", 444444444
    ):
        yield


@pytest.fixture(autouse=True)
def _no_meta_deck_lookups(monkeypatch, request):
    """Casual pairings look decks up online (services/meta_deck_warning.py).

    Tests never reach the network: every deck reads as "not a meta deck"
    unless a test is marked ``real_meta_deck_check``.
    """
    if request.node.get_closest_marker("real_meta_deck_check"):
        return
    import services.meta_deck_warning as meta_deck_warning

    async def _not_meta(_deck_url):
        return None

    monkeypatch.setattr(meta_deck_warning, "check_deck_url", _not_meta)


@pytest.fixture(autouse=True)
def _forget_pairings():
    """Each test starts with nobody just paired.

    A player paired moments ago can't join again for a couple of minutes
    (cogs/lfg/state.py REPAIR_COOLDOWN_SECONDS), and many tests reuse the same
    user ids, so one test's pairing must not refuse the next test's join.
    """
    from cogs.lfg.state import last_paired_at, open_tables

    last_paired_at.clear()
    open_tables.clear()
    yield
    last_paired_at.clear()
    open_tables.clear()
