"""Shared fixtures for web-app tests."""

import atexit
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path

import pytest

# Test databases go in a memory-backed folder when the machine has one
# (/dev/shm on Linux, including GitHub Actions). SQLite writes and the
# tmp_path cleanup were most of the run time on a real disk.
_FAST_TMP = "/dev/shm"
_USE_FAST_TMP = (
    os.environ.get("SUMMIT_TESTS_ON_DISK") != "1"
    and os.path.isdir(_FAST_TMP)
    and os.access(_FAST_TMP, os.W_OK)
)

# Override database paths BEFORE any app code runs
_tmp_dir = tempfile.mkdtemp(
    prefix="summit_test_", dir=_FAST_TMP if _USE_FAST_TMP else None
)
atexit.register(shutil.rmtree, _tmp_dir, True)

os.environ["ELO_DB_PATH"] = str(Path(_tmp_dir) / "elo.db")
os.environ["MATCH_RECORDS_DB_PATH"] = str(Path(_tmp_dir) / "match_records.db")
os.environ["FART_SCORES_DB_PATH"] = str(Path(_tmp_dir) / "fart_scores.db")
os.environ["COMMUNITY_DB_PATH"] = str(Path(_tmp_dir) / "community.db")
os.environ["ANALYTICS_DB_PATH"] = str(Path(_tmp_dir) / "analytics.db")
os.environ["MONITORING_DB_PATH"] = str(Path(_tmp_dir) / "monitoring.db")
os.environ["EXPLORER_DB_PATH"] = str(Path(_tmp_dir) / "explorer.db")
os.environ["META_REPORTS_DB_PATH"] = str(Path(_tmp_dir) / "meta_reports.db")
os.environ["CARD_SNAPSHOTS_DB_PATH"] = str(Path(_tmp_dir) / "card_snapshots.db")
os.environ["ARTICLES_DB_PATH"] = str(Path(_tmp_dir) / "articles.db")
os.environ["ARTICLE_UPLOADS_DIR"] = str(Path(_tmp_dir) / "article_uploads")
os.environ["SECRET_KEY"] = "test-secret-key-for-pytest"
os.environ["API_KEYS"] = "test-api-key-123"
os.environ["ADMIN_IDS"] = "admin_user_1"

# -- Faster app creation ----------------------------------------------
# Most tests build a fresh Flask app, and each one registers ~600 routes.
# Werkzeug compiles a small URL-builder function for every route with
# ast + compile(), which was most of the per-test setup time. The builder
# depends only on the rule text and its defaults, so compile each one once
# per test run and reuse it.
from werkzeug.routing.rules import Rule as _WzRule

_wz_compile_builder = _WzRule._compile_builder
_wz_builder_cache = {}


def _cached_compile_builder(self, append_unknown=True):
    defaults = self.defaults or {}
    try:
        key = (
            self.rule,
            tuple(self._trace),
            tuple(sorted((k, repr(v)) for k, v in defaults.items())),
            tuple(sorted((k, type(c).__name__, repr(vars(c)))
                         for k, c in self._converters.items() if k in defaults)),
            append_unknown,
        )
    except Exception:
        return _wz_compile_builder(self, append_unknown)
    fn = _wz_builder_cache.get(key)
    if fn is None:
        fn = _wz_builder_cache[key] = _wz_compile_builder(self, append_unknown)
    return fn


_WzRule._compile_builder = _cached_compile_builder

# Force reload webapp_config to pick up env overrides
import importlib
import webapp_config
importlib.reload(webapp_config)

from repositories.matches import MatchRepository
# Reset the class-level flag so columns get ensured with fresh DBs
MatchRepository._columns_ensured = False


def _patch_db_paths(elo_db, match_db, tmp_path):
    """Patch database paths in webapp_config AND all repository modules
    that import the paths at module level."""
    import repositories.elo
    import repositories.matches
    import repositories.user_profiles
    import repositories.match_confirmation
    import repositories.audit
    import repositories.blocked_users_repo
    import repositories.voice_only_repo
    import repositories.tag_me_repo
    import repositories.skill_match_repo
    import repositories.player_reports_repo
    import repositories.player_kudos_repo
    import repositories.explorer
    import migrations.create_explorer_tables

    webapp_config.ELO_DB_PATH = elo_db
    webapp_config.MATCH_RECORDS_DB_PATH = match_db
    webapp_config.FART_SCORES_DB_PATH = tmp_path / "fart_scores.db"
    webapp_config.COMMUNITY_DB_PATH = tmp_path / "community.db"
    webapp_config.ANALYTICS_DB_PATH = tmp_path / "analytics.db"
    webapp_config.EXPLORER_DB_PATH = tmp_path / "explorer.db"
    webapp_config.YEAR_REVIEW_DB_PATH = tmp_path / "year_review.db"
    webapp_config.SKILL_WAIT_DB_PATH = tmp_path / "skill_wait_estimates.db"
    webapp_config.GUILDS_DB_PATH = tmp_path / "guilds.db"
    webapp_config.STREAM_OVERLAY_DB_PATH = tmp_path / "stream_overlay.db"
    webapp_config.GUILD_UPLOADS_DIR = tmp_path / "guild-uploads"
    webapp_config.GUILD_PENDING_UPLOADS_DIR = tmp_path / "guild-pending"

    # Patch the module-level bindings that repos captured via `from webapp_config import ...`
    repositories.elo.ELO_DB_PATH = elo_db
    repositories.matches.MATCH_RECORDS_DB_PATH = match_db
    repositories.matches.ELO_DB_PATH = elo_db
    repositories.user_profiles.MATCH_RECORDS_DB_PATH = match_db
    repositories.match_confirmation.MATCH_RECORDS_DB_PATH = match_db
    repositories.audit.MATCH_RECORDS_DB_PATH = match_db
    repositories.blocked_users_repo.MATCH_RECORDS_DB_PATH = match_db
    repositories.voice_only_repo.MATCH_RECORDS_DB_PATH = match_db
    repositories.tag_me_repo.MATCH_RECORDS_DB_PATH = match_db
    repositories.skill_match_repo.MATCH_RECORDS_DB_PATH = match_db
    repositories.player_reports_repo.MATCH_RECORDS_DB_PATH = match_db
    repositories.player_kudos_repo.MATCH_RECORDS_DB_PATH = match_db
    import services.spotlight
    services.spotlight.MATCH_RECORDS_DB_PATH = match_db
    services.spotlight.ELO_DB_PATH = elo_db
    services.spotlight.clear_spotlight_cache()
    # Card stats caches write shared files; keep each test's apart.
    import services.shared_stats_cache
    services.shared_stats_cache.CACHE_DIR = tmp_path / "stats-cache"
    services.shared_stats_cache.clear_all()
    import repositories.moderation_repo
    repositories.moderation_repo.MATCH_RECORDS_DB_PATH = match_db
    import repositories.pso_game_lookups
    repositories.pso_game_lookups.MATCH_RECORDS_DB_PATH = match_db
    # The player routes open the match DB directly, so without this a second
    # test in the same run keeps reading the first test's database.
    import routes.api.players
    routes.api.players.MATCH_RECORDS_DB_PATH = match_db
    routes.api.players.ELO_DB_PATH = elo_db
    # The season-filter leaderboard opens the match DB directly too.
    import routes.api.leaderboard
    routes.api.leaderboard.MATCH_RECORDS_DB_PATH = match_db
    # Explorer code reads this at module level; repoint it so tests never
    # touch the real explorer.db.
    repositories.explorer.EXPLORER_DB_PATH = webapp_config.EXPLORER_DB_PATH
    migrations.create_explorer_tables.EXPLORER_DB_PATH = webapp_config.EXPLORER_DB_PATH

    # Patch auth module-level bindings
    import utils.auth
    utils.auth.ADMINS = webapp_config.ADMINS
    utils.auth.VALID_API_KEYS = webapp_config.VALID_API_KEYS
    utils.auth.CURIO_EDITORS = webapp_config.CURIO_EDITORS


@pytest.fixture()
def elo_db(tmp_path):
    """Create a temporary ELO database with test schema."""
    db_path = tmp_path / "elo.db"
    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE overall_standings (
            user_id TEXT PRIMARY KEY,
            user_display_name TEXT,
            online_elo INTEGER DEFAULT 1500,
            online_event_elo INTEGER DEFAULT 1500,
            paper_elo INTEGER DEFAULT 1500,
            paper_event_elo INTEGER DEFAULT 1500
        )
    """)
    cur.execute("""
        CREATE TABLE events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_name TEXT,
            start_date TEXT,
            end_date TEXT,
            is_active INTEGER DEFAULT 0
        )
    """)
    cur.execute("""
        CREATE TABLE paper_standings (
            user_id TEXT PRIMARY KEY,
            user_display_name TEXT,
            paper_elo INTEGER DEFAULT 1500,
            paper_event_elo INTEGER DEFAULT 1500
        )
    """)
    cur.execute("""
        CREATE TABLE event_standings_archive (
            user_id TEXT,
            event_id INTEGER,
            final_event_elo INTEGER DEFAULT 1500,
            final_rank INTEGER,
            user_display_name TEXT,
            PRIMARY KEY (user_id, event_id)
        )
    """)
    conn.commit()
    conn.close()
    return db_path


@pytest.fixture()
def match_db(tmp_path):
    """Create a temporary match records database with test schema."""
    db_path = tmp_path / "match_records.db"
    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE match_records (
            match_id TEXT,
            reporter_id TEXT,
            winner_id TEXT,
            winner_display_name TEXT,
            winner_elo_change REAL,
            losser_id TEXT,
            losser_display_name TEXT,
            loser_elo_change REAL,
            did_win INTEGER,
            match_time INTEGER,
            timestamp TEXT,
            first_player TEXT,
            match_comment TEXT,
            old_json_deck TEXT,
            winner_json TEXT,
            loser_json TEXT,
            curiosa_url TEXT,
            curiosa_url_winner TEXT,
            curiosa_url_loser TEXT,
            json_deck_data TEXT,
            json_deck_data_winner TEXT,
            json_deck_data_loser TEXT,
            winner_went_first TEXT,
            loser_went_first TEXT,
            winner_lifetime_elo_after INTEGER,
            loser_lifetime_elo_after INTEGER,
            source TEXT DEFAULT 'Discord',
            match_type TEXT DEFAULT 'ranked'
        )
    """)
    cur.execute("""
        CREATE TABLE user_profiles (
            user_id TEXT NOT NULL,
            provider TEXT NOT NULL DEFAULT 'discord',
            display_name TEXT NOT NULL,
            custom_display_name TEXT,
            avatar TEXT,
            email TEXT,
            email_verified INTEGER,
            first_login_at TEXT NOT NULL,
            last_login_at TEXT NOT NULL,
            discriminator TEXT,
            flags INTEGER,
            public_flags INTEGER,
            given_name TEXT,
            family_name TEXT,
            locale TEXT,
            raw_oauth_data TEXT,
            PRIMARY KEY (user_id, provider)
        )
    """)
    cur.execute("""
        CREATE TABLE match_reports_web (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            submitter_user_id TEXT,
            submitter_display_name TEXT,
            opponent_user_id TEXT,
            opponent_display_name TEXT,
            winner_user_id TEXT,
            status TEXT DEFAULT 'pending',
            created_at TEXT,
            confirmed_at TEXT,
            deck_url TEXT,
            opponent_deck_url TEXT,
            season_id TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE solo_match_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT,
            opponent_name TEXT,
            result TEXT,
            deck_url TEXT,
            notes TEXT,
            created_at TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            admin_id TEXT,
            admin_name TEXT,
            action TEXT,
            target_id TEXT,
            details TEXT,
            timestamp TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    conn.close()
    return db_path


@pytest.fixture()
def app(elo_db, match_db, tmp_path):
    """Create a test Flask app with temporary databases."""
    _patch_db_paths(elo_db, match_db, tmp_path)
    webapp_config.ADMINS = ["admin_user_1"]
    webapp_config.VALID_API_KEYS = ["test-api-key-123"]
    webapp_config.CURIO_EDITORS = ["editor_1"]

    # Reset class-level flags
    MatchRepository._columns_ensured = False

    from services import card_snapshots
    card_snapshots.reset()

    from app import create_app
    test_app = create_app()
    test_app.config["TESTING"] = True
    # Existing endpoint tests exercise per-route auth without a site token.
    # The gate itself is covered by tests/test_site_gate.py, which turns it on.
    test_app.config["SITE_GATE_ENABLED"] = False
    yield test_app


@pytest.fixture()
def client(app):
    """Create a test client."""
    return app.test_client()


@pytest.fixture()
def admin_session(client):
    """Return a client with an active admin session."""
    with client.session_transaction() as sess:
        sess["user_id"] = "admin_user_1"
        sess["username"] = "AdminUser"
    return client


@pytest.fixture()
def explorer_admin_session(client, app):
    """A non-global-admin user listed in the explorer_admins table."""
    from repositories.explorer import ExplorerRepository
    ExplorerRepository().add_explorer_admin("explorer_admin_1", "ExplorerAdmin")
    with client.session_transaction() as sess:
        sess["user_id"] = "explorer_admin_1"
        sess["username"] = "ExplorerAdmin"
        sess["auth_provider"] = "discord"
    return client


@pytest.fixture()
def user_session(client):
    """Return a client with an active non-admin session."""
    with client.session_transaction() as sess:
        sess["user_id"] = "regular_user_1"
        sess["username"] = "RegularUser"
    return client


def seed_elo_data(db_path, players):
    """Helper to insert player standings into the ELO database."""
    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()
    for p in players:
        cur.execute("""
            INSERT OR REPLACE INTO overall_standings
            (user_id, user_display_name, online_elo, online_event_elo, paper_elo, paper_event_elo)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            p["user_id"], p["name"],
            p.get("online_elo", 1500), p.get("online_event_elo", 1500),
            p.get("paper_elo", 1500), p.get("paper_event_elo", 1500),
        ))
    conn.commit()
    conn.close()


def seed_matches(db_path, matches):
    """Helper to insert match records."""
    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()
    for m in matches:
        cur.execute("""
            INSERT INTO match_records
            (winner_id, winner_display_name, winner_elo_change,
             losser_id, losser_display_name, loser_elo_change,
             match_time, timestamp, source, match_type)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            m["winner_id"], m.get("winner_name", "Winner"),
            m.get("winner_elo_change", 16),
            m["loser_id"], m.get("loser_name", "Loser"),
            m.get("loser_elo_change", -16),
            m.get("match_time"), m.get("timestamp", "2025-01-15 12:00:00"),
            m.get("source", "Discord"), m.get("match_type", "ranked"),
        ))
    conn.commit()
    conn.close()


# -- Bracket pairing hold ---------------------------------------------
# Brackets hide their pairings until every decklist is in. Most bracket
# tests are about reporting, tables and results, not that hold, so it is
# lifted for them; tests marked ``pairing_hold`` keep the real behaviour.

@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    # tmp_path folders live under basetemp; keep them in memory too unless
    # the run picked its own folder. xdist workers get their own subfolder.
    if _USE_FAST_TMP and not config.option.basetemp and not hasattr(config, "workerinput"):
        config.option.basetemp = tempfile.mkdtemp(prefix="summit_pytest_", dir=_FAST_TMP)
        # Memory is not freed until the folder is gone, so remove it at exit.
        atexit.register(shutil.rmtree, config.option.basetemp, True)
    config.addinivalue_line(
        "markers", "pairing_hold: keep the hide-pairings-until-decks-are-in hold active"
    )


@pytest.fixture(autouse=True)
def _lift_bracket_pairing_hold(request, monkeypatch):
    if request.node.get_closest_marker("pairing_hold"):
        return
    try:
        from services.brackets import BracketService
    except Exception:
        return
    monkeypatch.setattr(BracketService, "pairings_hidden", lambda self, bracket: False)


@pytest.fixture(autouse=True)
def _fresh_recent_elements():
    """Each test reads its own match database, so drop the ten-minute cache."""
    try:
        from services import recent_elements
    except Exception:
        yield
        return
    recent_elements.clear_cache()
    yield
    recent_elements.clear_cache()


@pytest.fixture(autouse=True)
def predictable_player_numbers(monkeypatch):
    """Hand out Summit player numbers 1000000000000001, 0002, ... in tests.

    Real numbers are random (services/summit_player_numbers.random_player_number);
    tests that expect a specific number get them in order instead.
    """
    from services import summit_player_numbers

    counter = iter(range(1_000_000_000_000_001, 1_000_000_000_001_000))
    monkeypatch.setattr(summit_player_numbers, "_pick_number", lambda: next(counter))


@pytest.fixture(autouse=True)
def _private_shared_cache_dir(tmp_path, monkeypatch):
    """Saved caches (search player data, card stats) go to this test's own
    folder, never the real /tmp/summit-web-cache or another test's."""
    from services import shared_stats_cache

    monkeypatch.setattr(shared_stats_cache, "CACHE_DIR", tmp_path / "stats-cache")
