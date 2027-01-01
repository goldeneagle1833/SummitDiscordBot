"""Configuration settings for the web application."""

import os
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables from discord-bot/.env (shared config)
_env_path = Path(__file__).parent.parent / "discord-bot" / ".env"
load_dotenv(_env_path)

# Base paths
BASE_DIR = Path(__file__).parent
BOT_DIR = BASE_DIR.parent / "discord-bot"
TOP_8_DIR = BASE_DIR / "top-8-decks-by-event"
CARD_IMAGES_DIR = BASE_DIR / "card_images"
AVATAR_IMAGES_DIR = BASE_DIR / "templates" / "avatar_imgs"
ALL_CARDS_PATH = BASE_DIR / "curiosa-io-tools" / "All_Cards_Array.json"

# Database paths
# Can be overridden via environment variables in production
ELO_DB_PATH = Path(os.environ.get("ELO_DB_PATH", BOT_DIR / "elo.db"))
MATCH_RECORDS_DB_PATH = Path(
    os.environ.get("MATCH_RECORDS_DB_PATH", BOT_DIR / "match_records.db")
)
FART_SCORES_DB_PATH = Path(
    os.environ.get("FART_SCORES_DB_PATH", BOT_DIR / "fart_scores.db")
)
COMMUNITY_DB_PATH = Path(os.environ.get("COMMUNITY_DB_PATH", BOT_DIR / "community.db"))
ANALYTICS_DB_PATH = Path(os.environ.get("ANALYTICS_DB_PATH", BASE_DIR / "analytics.db"))
EXPLORER_DB_PATH = Path(os.environ.get("EXPLORER_DB_PATH", BASE_DIR / "explorer.db"))
RUMBLE_DB_PATH = Path(os.environ.get("RUMBLE_DB_PATH", BASE_DIR / "rumble.db"))
# Precomputed Skill matching wait estimates (services/skill_match_estimate.py)
SKILL_WAIT_DB_PATH = Path(os.environ.get("SKILL_WAIT_DB_PATH", BASE_DIR / "skill_wait_estimates.db"))
DECK_BUILDER_DB_PATH = Path(os.environ.get("DECK_BUILDER_DB_PATH", BASE_DIR / "deck_builder.db"))
FEEDBACK_DB_PATH = Path(os.environ.get("FEEDBACK_DB_PATH", BASE_DIR / "feedback.db"))
# Shared secret the "Feedback auto PR" GitHub Action sends to claim new feedback
# and report what it did. Empty = the automation endpoints are switched off.
FEEDBACK_AUTOMATION_KEY = os.environ.get("FEEDBACK_AUTOMATION_KEY", "")

# Open match history API (/api/public/players/...). Paused by Bruce 2026-11-29:
# off unless PUBLIC_MATCH_API_ENABLED=1 is set in the .env. While off, outside
# callers get a 503 "temporarily unavailable"; the site itself and the Summit
# MCP server (site token or API key) still get through.
PUBLIC_MATCH_API_ENABLED = os.environ.get("PUBLIC_MATCH_API_ENABLED", "0").strip().lower() in ("1", "true", "yes", "on")
MONITORING_DB_PATH = Path(os.environ.get("MONITORING_DB_PATH", BASE_DIR / "monitoring.db"))
META_REPORTS_DB_PATH = Path(os.environ.get("META_REPORTS_DB_PATH", BASE_DIR / "meta_reports.db"))
CARD_SNAPSHOTS_DB_PATH = Path(os.environ.get("CARD_SNAPSHOTS_DB_PATH", BASE_DIR / "card_snapshots.db"))
# Player articles (blog): own database; the bot reads its notification queue.
ARTICLES_DB_PATH = Path(os.environ.get("ARTICLES_DB_PATH", BASE_DIR / "articles.db"))
# Sign-in for AI apps (OAuth clients, codes and token hashes for the MCP server)
MCP_AUTH_DB_PATH = Path(os.environ.get("MCP_AUTH_DB_PATH", BASE_DIR / "mcp_auth.db"))
# Saved Year in Review results (services/year_review.py), own file so builds never lock match_records.db
YEAR_REVIEW_DB_PATH = Path(os.environ.get("YEAR_REVIEW_DB_PATH", BASE_DIR / "year_review.db"))
# Player guilds (repositories/guilds.py): guilds, members, invite links, media reviews
GUILDS_DB_PATH = Path(os.environ.get("GUILDS_DB_PATH", BASE_DIR / "guilds.db"))
# OBS stream overlay state (repositories/stream_overlay.py): key + current card/players
STREAM_OVERLAY_DB_PATH = Path(os.environ.get("STREAM_OVERLAY_DB_PATH", BASE_DIR / "stream_overlay.db"))

# Upload directories
STATIC_DIR = BASE_DIR / "static"
CURIO_UPLOADS_DIR = STATIC_DIR / "uploads" / "curios"
CURIO_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
BANNER_UPLOADS_DIR = STATIC_DIR / "uploads" / "banners"
BANNER_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
STORE_UPLOADS_DIR = STATIC_DIR / "uploads" / "store"
STORE_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
# Pictures for the Explorer Series site
EXPLORER_UPLOADS_DIR = STATIC_DIR / "uploads" / "explorer"
EXPLORER_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
# Hall maps for the in-person "find a player" page
EVENT_MAP_UPLOADS_DIR = STATIC_DIR / "uploads" / "event-maps"
EVENT_MAP_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
# Players' own profile pictures (uploads and card-art crops), resized on save
PROFILE_PICTURE_UPLOADS_DIR = STATIC_DIR / "uploads" / "profile-pictures"
PROFILE_PICTURE_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
# Guild emblems/banners once a moderator approved them (public)
GUILD_UPLOADS_DIR = STATIC_DIR / "uploads" / "community-groups"
GUILD_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
# Approved pictures saved before the rename (uploads/guilds): copied over once, kept in place
_OLD_GUILD_UPLOADS = STATIC_DIR / "uploads" / "guilds"
if _OLD_GUILD_UPLOADS.is_dir():
    import shutil as _shutil
    for _f in _OLD_GUILD_UPLOADS.glob("*.webp"):
        if not (GUILD_UPLOADS_DIR / _f.name).exists():
            try:
                _shutil.copy2(_f, GUILD_UPLOADS_DIR / _f.name)
            except OSError:
                pass
# Guild pictures waiting for review live OUTSIDE static/: nobody sees them
# until a moderator approves (only Mod Tools can open them, via the API)
GUILD_PENDING_UPLOADS_DIR = Path(
    os.environ.get("GUILD_PENDING_UPLOADS_DIR", BASE_DIR / "private_uploads" / "guilds")
)
# Player article PDFs live OUTSIDE static/ so nothing is served directly:
# every download goes through /api/articles/<id>/pdf, which checks status.
ARTICLE_UPLOADS_DIR = Path(
    os.environ.get("ARTICLE_UPLOADS_DIR", BASE_DIR / "private_uploads" / "articles")
)

# Flask configuration
# SECURITY: SECRET_KEY must be set in production via environment variable
# In development, a random key is generated (sessions won't persist across restarts)
_secret_key_env = os.environ.get("SECRET_KEY")
if _secret_key_env:
    SECRET_KEY = _secret_key_env
elif (
    os.environ.get("FLASK_ENV") == "production" or os.environ.get("FLASK_DEBUG") == "0"
):
    raise ValueError(
        "SECURITY ERROR: SECRET_KEY environment variable must be set in production. "
        'Generate one with: python -c "import secrets; print(secrets.token_hex(32))"'
    )
else:
    # Development only: generate random key (sessions reset on restart)
    import secrets

    SECRET_KEY = secrets.token_hex(32)
    print(
        "WARNING: Using randomly generated SECRET_KEY. Set SECRET_KEY env var for persistent sessions."
    )

# Frontend URL - used for post-login redirects back to the React app
# In dev, set FRONTEND_URL=http://localhost:5173; production defaults to same-origin
FRONTEND_URL = os.environ.get("FRONTEND_URL", "/")

# Discord OAuth configuration
DISCORD_CLIENT_ID = os.environ.get("DISCORD_CLIENT_ID")
DISCORD_CLIENT_SECRET = os.environ.get("DISCORD_CLIENT_SECRET")
# The Discord application whose Activity streams Play Sorcery Online games (the
# Summit bot's application). Defaults to the login application above; set these
# when the bot is a different Discord application from the website login.
DISCORD_ACTIVITY_CLIENT_ID = os.environ.get("DISCORD_ACTIVITY_CLIENT_ID") or DISCORD_CLIENT_ID
DISCORD_ACTIVITY_CLIENT_SECRET = os.environ.get("DISCORD_ACTIVITY_CLIENT_SECRET") or DISCORD_CLIENT_SECRET
DISCORD_REDIRECT_URI = os.environ.get(
    "DISCORD_REDIRECT_URI", "http://localhost:5000/auth/discord/callback"
)
DISCORD_GUILD_ID = os.environ.get("DISCORD_GUILD_ID", "1319120227643949211")
CREATOR_ROLE_ID = os.environ.get("CREATOR_ROLE_ID", "1437891375717945495")

# Discord role IDs that qualify for free shipping in the store
FREE_SHIPPING_ROLE_IDS = {
    "1455669646370799667",   # Patreon
    "1515002025887268987",   # Season 5 ticket
    "1497681939753209937",   # Summit ticket
    "1445433610609102990",   # Summit ticket
    "1468583538642128947",   # Summit ticket
    "1483153414299979866",   # Summit ticket
}

# Google OAuth configuration
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET")
GOOGLE_REDIRECT_URI = os.environ.get(
    "GOOGLE_REDIRECT_URI", "http://localhost:5000/auth/google/callback"
)

# Discord bot token, shared from discord-bot/.env. Used to sync the ticket-holder
# roster so the bracket seed pool matches the bot's leaderboard message.
DISCORD_BOT_TOKEN = os.environ.get("DISCORD_BOT_TOKEN", os.environ.get("TOKEN", ""))

def _bot_config_set(name: str, path: Path | None = None) -> set[str]:
    """A set of ids written in the bot's config.py, as strings.

    Read with ast, never imported, so nothing in the bot's config runs here.
    Handles literals ({1, 2}, [1, 2], 3), names of other literal settings in
    the same file ({TICKET_ROLE_ID, PATREON_ROLE_ID}), int("...") and
    set()/frozenset() around those. Empty when the file is missing or the
    value is anything else.
    """
    import ast

    path = path or (Path(__file__).parent.parent / "discord-bot" / "config.py")
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return set()

    assigned = {}
    for node in tree.body:
        targets, value = [], None
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        for t in targets:
            if isinstance(t, ast.Name):
                assigned[t.id] = value  # the last assignment wins, as in Python

    def evaluate(node, depth=0):
        if depth > 5:
            raise ValueError("too deep")
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, str)):
            return [node.value]
        if isinstance(node, (ast.Set, ast.List, ast.Tuple)):
            return [v for elt in node.elts for v in evaluate(elt, depth + 1)]
        if isinstance(node, ast.Name) and node.id in assigned:
            return evaluate(assigned[node.id], depth + 1)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in ("int", "str", "set", "frozenset", "list", "tuple")
            and not node.keywords
            and len(node.args) <= 1
        ):
            return [v for arg in node.args for v in evaluate(arg, depth + 1)]
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.BitOr, ast.Add)):
            return evaluate(node.left, depth + 1) + evaluate(node.right, depth + 1)
        raise ValueError("not a plain value")

    if name not in assigned:
        return set()
    try:
        values = evaluate(assigned[name])
    except ValueError:
        return set()
    return {str(v).strip() for v in values if str(v).strip() not in ("", "0")}


# Roles that mark a player as a Summit ticket holder. The bot's Discord
# leaderboard message decides with config.TICKET_HOLDER_ROLE_IDS (which takes
# in Patreon supporters too), so the site reads the same list and adds any set
# in the environment. Everything ranking ticket holders on the site (bracket
# seeding, /standings, the partner leaderboard) then matches the bot.
TICKET_HOLDER_ROLE_IDS = {
    r.strip()
    for r in os.environ.get("TICKET_HOLDER_ROLE_IDS", "").split(",")
    if r.strip() and r.strip() != "0"
} | _bot_config_set("TICKET_HOLDER_ROLE_IDS")

# Roles that count as a ticket every season, on top of the season's own
# ticket role (services/ticket_roles.py): Patreon supporters. The bot's
# config.py can set ALWAYS_TICKET_ROLE_IDS to change it.
ALWAYS_TICKET_ROLE_IDS = _bot_config_set("ALWAYS_TICKET_ROLE_IDS") or {
    "1455669646370799667",   # Patreon
}

# Who may create community brackets: these Discord roles, or when none are
# set, the server role with this name (looked up with the bot token).
BRACKET_ORGANIZER_ROLE_IDS = {
    r.strip()
    for r in os.environ.get("BRACKET_ORGANIZER_ROLE_IDS", "").split(",")
    if r.strip() and r.strip() != "0"
}
BRACKET_ORGANIZER_ROLE_NAME = os.environ.get("BRACKET_ORGANIZER_ROLE_NAME", "Bracket Organizer")

# Admin Discord IDs - full access to all features in production
# Set via ADMIN_IDS env var as comma-separated list
ADMINS = [id.strip() for id in os.environ.get("ADMIN_IDS", "").split(",") if id.strip()]

# Player article reviewers: Discord user IDs that can approve articles on the
# site and get a bot DM when one is submitted. When empty, the admins with
# Discord IDs are the reviewers. Example: ARTICLE_REVIEWER_IDS=<Bruce>,<ofncj>
ARTICLE_REVIEWER_IDS = [
    i.strip() for i in os.environ.get("ARTICLE_REVIEWER_IDS", "").split(",") if i.strip()
]

# Curio Tracking editors - can add/edit/delete curio entries (no other admin access)
# Set via CURIO_EDITOR_IDS env var as comma-separated list
CURIO_EDITORS = [id.strip() for id in os.environ.get("CURIO_EDITOR_IDS", "").split(",") if id.strip()]

# API Key configuration for external integrations
API_KEYS_ENV = os.environ.get("API_KEYS", os.environ.get("API_KEY", ""))
VALID_API_KEYS = [key.strip() for key in API_KEYS_ENV.split(",") if key.strip()]

# Draft Sorcery API key for server-to-server limited arena endpoints
DRAFT_SORCERY_API_KEY = os.environ.get("DRAFT_SORCERY_API_KEY", os.environ.get("REALMSDRAFT_API_KEY", ""))

# Four Cores (deck builder partner) reports games with its own key, so its
# calls are told apart from Play Sorcery Online's and the key can be turned
# off alone (empty = Four Cores can't call anything). It only opens
# POST /api/report-external-match, POST /api/partner/summit-account and
# GET /api/partner/season-badges and GET /api/partner/player-rating;
# every other partner endpoint stays PSO-only.
FOUR_CORES_API_KEY = os.environ.get("FOUR_CORES_API_KEY", "").strip()

# Players link their Four Cores account to their Summit profile (OAuth-style,
# Four Cores' approve screen) so Summit can load their decks. These are the
# credentials Four Cores gave SUMMIT to call THEM; FOUR_CORES_API_KEY above is
# the reverse direction. Linking stays off until both secret and key are set.
FOUR_CORES_CLIENT_ID = os.environ.get("FOUR_CORES_CLIENT_ID", "summit").strip()
FOUR_CORES_CLIENT_SECRET = os.environ.get("FOUR_CORES_CLIENT_SECRET", "").strip()
FOUR_CORES_PARTNER_KEY = os.environ.get("FOUR_CORES_PARTNER_KEY", "").strip()
FOUR_CORES_API_BASE = os.environ.get("FOUR_CORES_API_BASE", "https://fourcores.gg/api").rstrip("/")
FOUR_CORES_LINK_URL = os.environ.get("FOUR_CORES_LINK_URL", "https://fourcores.gg/link/summit")
# Must sit under the prefix registered with Four Cores (bare domain, no www)
FOUR_CORES_REDIRECT_URI = os.environ.get(
    "FOUR_CORES_REDIRECT_URI", "https://sorcererssummit.com/auth/fourcores/callback")

# API gate (utils/site_gate.py): every /api/* request needs an API key or a
# same-site token issued to the React front end. SITE_GATE_ENABLED=0 only for
# local debugging. SITE_HOSTS lists extra hostnames allowed to receive a site
# token (the request's own host is always allowed).
IS_PRODUCTION = os.environ.get("FLASK_ENV") == "production" or os.environ.get("FLASK_DEBUG") == "0"
SITE_GATE_ENABLED = os.environ.get("SITE_GATE_ENABLED", "1") != "0"
SITE_TOKEN_MAX_AGE = int(os.environ.get("SITE_TOKEN_MAX_AGE", str(12 * 60 * 60)))  # seconds
SITE_HOSTS = {
    h.strip().lower()
    for h in os.environ.get("SITE_HOSTS", "sorcererssummit.com,www.sorcererssummit.com").split(",")
    if h.strip()
}

# OpenAI API key (shared from discord-bot/.env) — used for spotlight descriptions
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")

# Anthropic key (shared from discord-bot/.env, same one the bot uses) - the
# deck finder sends each typed question to Claude to read it.
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
DECK_FINDER_MODEL = os.environ.get("DECK_FINDER_MODEL", "")
# Voyage AI key for the deck finder's vector search (falls back to OPENAI_API_KEY).
VOYAGE_API_KEY = os.environ.get("VOYAGE_API_KEY", "")
# Optional: force the Voyage host (api.voyageai.com or ai.mongodb.com); tried in turn otherwise.
VOYAGE_API_URL = os.environ.get("VOYAGE_API_URL", "")

# Event star ratings (1-3 stars)
# Event types an admin can tag a Top 8 event with (shown as a badge and used
# by the Type filter on /top-8). Order here is the order shown in the UI.
EVENT_TAGS = ["Grand Contest", "Cornerstone", "Local"]

EVENT_RATINGS = {
    "ColumbusExplor2025": 1,
    "CortCup2024Stats": 2,
    "EU Crossroads 2025": 3,
    "Explorer96": 1,
    "GenCon2023Stats": 3,
    "GenCon2024Stats": 3,
    "Gencon2025": 3,
    "Houston SCGcon 2025 Crossroads": 3,
    "King of the Realm Cornerstone in NYC - 2025": 1,
    "OchoaDecklists": 1,
    "SCG CON Baltimore 2025 Crossroads": 3,
    "SCG Con Alanta 2026": 1,
    "SCG Con Portland 2026": 1,
    "SCG Con Vegas 2025 Crossroads": 3,
    "SORCERY CON": 3,
    "Sorcery Con 2024": 3,
    "SorceryCon 2024 stats": 3,
    "Sorcery Con Constructed 2026": 3,
    "Sorcery Con Limited 2026": 3,
    "Every one at Sorcery Con Constructed 2026": 3,
    "Top 32 Sorcery Con Constructed 2026": 3,
    "Top 64 Sorcery Con Constructed 2026": 3,
    "SS2": 1,
    "Season6TTSLeage": 1,
    "SorcerersSummit": 2,
    "SorceryFest2025": 2,
    "Sydney Cornerstone Top 4 2025": 1,
    "TTSLeague2023champions": 1,
    "TTSLeagueS3": 1,
    "TTSLeagueS7topCut": 1,
    "UnlandCup25": 1,
    "Sorcerers Summit 'Bottom' 5 avatars": 1,
    "Summit Gothic Season 1 2026": 3,
}

# Event name display mappings
EVENT_NAME_MAPPINGS = {
    "ColumbusExplor2025": "Columbus Explorer 2025",
    "CortCup2024Stats": "Cort Cup 2024",
    "Explorer96": "Explorer 9.6",
    "GenCon2023Stats": "Gen Con 2023",
    "GenCon2024Stats": "Gen Con 2024",
    "Gencon2025": "Gen Con 2025",
    "OchoaDecklists": "Ochoa Decklists",
    "SCGCON2025": "SCG CON 2025",
    "Season6TTSLeage": "Season 6 TTS League",
    "SorcerersSummit": "Sorcerers Summit",
    "SORCERY CON": "Sorcery Con",
    "SorceryCon 2024 stats": "Sorcery Con 2024",
    "SorceryFest2025": "Sorcery Fest 2025",
    "SS2": "Sorcerers Summit 2",
    "TTSLeague2023champions": "TTS League 2023 Champions",
    "TTSLeagueS3": "TTS League Season 3",
    "TTSLeagueS7topCut": "TTS League Season 7 Top Cut",
    "UnlandCup25": "Unland Cup 2025",
}

# Season date-range filters for match data filtering
# These appear in event filter dropdowns alongside database events
# Top-cut voice requirement: ranked games queued with voice that a player needs
# this season to qualify for top cut. Shown on the leaderboard either way;
# only enforced (announced as a hard rule) once the flag is on.
TOP_CUT_MIN_VOICE_GAMES = int(os.environ.get("TOP_CUT_MIN_VOICE_GAMES", "5"))
TOP_CUT_VOICE_REQUIREMENT_ENFORCED = os.environ.get(
    "TOP_CUT_VOICE_REQUIREMENT_ENFORCED", ""
).strip().lower() in ("1", "true", "yes")

# When the bot started flagging voice matches (the voice queue preference
# deploy, server time). Every Discord match before this was played in voice,
# so match history shows those as Voice even though their flag is 0.
VOICE_TRACKING_STARTED = os.environ.get("VOICE_TRACKING_STARTED", "2026-09-21T14:22:34")

SEASON_FILTERS = [
    {
        "id": "season_gothic_1",
        "name": "Gothic Season 1",
        "start_date": "2026-01-03",
        "end_date": "2026-02-03",
    },
]

