"""
Configuration settings for the bot - EXAMPLE FILE

Copy this file to config.py and fill in your own values:
    cp config.example.py config.py

For local testing, use test databases and a test bot token.
"""

import os
from dotenv import load_dotenv
from pathlib import Path

# Load .env from discord-bot directory (where this config file is)
_config_dir = Path(__file__).parent
load_dotenv(_config_dir / ".env")

# Bot Configuration
# Create a test bot at https://discord.com/developers/applications
TOKEN = os.getenv("TOKEN")  # Put your test bot token in .env
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")  # Optional for testing

# Database Paths
# For testing, use test databases (create with: python scripts/create_test_databases.py)
MATCH_RECORDS_DB = "test_data/test_match_records.db"  # Change for production
ELO_DB = "test_data/test_elo.db"  # Change for production
FART_DB = "test_data/test_fart_scores.db"  # Change for production

# Channel IDs
# Replace these with your test Discord server channel IDs
# You can get IDs by enabling Developer Mode in Discord and right-clicking channels
FART_CHANNEL_ID = 000000000000000000  # Replace with your test channel ID
LFG_CHANNEL_ID = 000000000000000000  # Replace with your test channel ID
WELCOME_CHANNEL_ID = 000000000000000000  # Replace with your test channel ID
MILESTONE_CHANNEL_ID = 000000000000000000  # Replace with your test channel ID
LEADERBOARD_CHANNEL_ID = 000000000000000000  # Replace with your test channel ID
DM_DISABLED_CHANNEL_ID = 000000000000000000  # Replace with your test channel ID
DECKLISTS_CHANNEL_ID = 000000000000000000  # Replace with your test channel ID
STORE_ORDERS_CHANNEL_ID = 000000000000000000  # Admin-only channel for paid-order pings
# Optional: category for private Summit Store coaching channels (default: finds or makes "Coaching Sessions")
# COACHING_CATEGORY_ID = 000000000000000000
MATCH_CORRECTION_CHANNEL_ID = 000000000000000000  # Where players run !correct_match
# Private channel per avatar: stream alerts and the LFG "Alert my avatar's channel" option post here.
# Leave empty to hide the LFG option. Example: {"Sorcerer": 000000000000000000}
AVATAR_CHANNEL_MAP = {}

# User/Role IDs
# Replace these with your Discord user ID and test server role IDs
OWNER_ID = 000000000000000000  # Your Discord user ID
GUILD_ID = 000000000000000000  # Your test server (guild) ID
SUMMIT_GUILD_ID = 000000000000000000  # Same as GUILD_ID for testing
# Who gets block/report DMs with Timeout/Ban buttons (defaults to [OWNER_ID])
# MODERATION_ALERT_USER_IDS = [000000000000000000]
# Who gets a DM for each new website feedback (defaults to [OWNER_ID])
# FEEDBACK_ALERT_USER_IDS = [000000000000000000]
# Moderator channel that also gets every block/report alert (0 turns it off;
# defaults to the Summit mod channel)
# MODERATION_ALERT_CHANNEL_ID = 000000000000000000
# Refuse Play Sorcery Online "game not played" reports that have no reason
# (turn on once PSO sends no_contest_reason; see pso-no-contest-reasons.md)
# NO_CONTEST_REASON_REQUIRED = True
# Private category for "Group chat" channels (defaults to the Summit one, else finds/makes "Mod Chats")
# MODERATION_CHAT_CATEGORY_ID = 000000000000000000
# Heads-up in the mod channel at this many reports+blocks within this many days
# MODERATION_REPEAT_THRESHOLD = 3
# MODERATION_REPEAT_DAYS = 7
LEADER_ROLE_ID = 000000000000000000  # Create test roles in your test server
FART_PLAYER_ROLE_ID = 000000000000000000  # Given to anyone who uses a fart game command
DM_DISABLED_ROLE_ID = 000000000000000000
MASTERS_ROLE_IDS = {000000000000000000}  # Set of role IDs
TICKET_HOLDER_ROLE_IDS = {000000000000000000}
# Roles that count as a ticket every season on top of the season's own ticket
# role from !ticket_role (default: the Patreon role)
# ALWAYS_TICKET_ROLE_IDS = {000000000000000000}
TOP_CUT_ROLE_ID = 000000000000000000  # Given to the season's top cut; opens the Top Cut channel
TOP_CUT_CHANNEL_ID = 000000000000000000  # Where new bracket pairings are posted (else a channel named like "top-cut")
LIMITED_TOP_CUT_CHANNEL_ID = 000000000000000000  # Limited top 8: season-end post and Limited bracket pairings
LIMITED_TOP_CUT_ROLE_ID = None  # Optional: a role handed to the Limited top 8 when a Limited season ends
# Forum channel where each published player article gets a discussion thread
# (0 = use the forum named 'player-articles'; the bot creates it if missing)
ARTICLES_FORUM_CHANNEL_ID = 000000000000000000
# Forum channel for the Post Replay button on match messages (0 = the Summit replays forum)
REPLAY_FORUM_CHANNEL_ID = 1578129194263519304
CONTENT_CHANNEL_ID = 000000000000000000  # sorcery-content: shared links become home page banners; new Meta Reports post here
MAGE_ROLE_ID = 000000000000000000
BOT_ADMIN_ROLE_ID = 000000000000000000

# LFG Settings
CHALLENGE_TIMEOUT = 180  # seconds
DEFAULT_TIMEFRAME = 30  # minutes

# Summit Discord invite (for multi-server branding)
SUMMIT_DISCORD_INVITE = "https://discord.gg/sorcererssummit"

# Public website — used for player/leaderboard links in the daily & weekly recaps
WEB_APP_URL = "https://sorcererssummit.com"
# API key the bot sends to the web app (must be one of the web app's API_KEYS).
# Every /api/* call on the web app requires it.
WEB_APP_API_KEY = os.getenv("WEB_APP_API_KEY", "")

# --- Ask the bot (@mention questions) + Discord feedback --------------------
# Claude API key for answering "@Summit Bot how does X work?". Empty = the bot
# ignores questions ("@Summit Bot feedback: ..." still files to the board).
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ASK_BOT_MODEL = "claude-opus-5-5"
ASK_BOT_USER_LIMIT = 5      # questions per player per 10 minutes
ASK_BOT_DAILY_LIMIT = 200   # questions for the whole server per day
ASK_BOT_CHANNEL_IDS = []    # empty = answer in any channel
# Channel whose posts are copied to the website Feedback board
# (0 = find the channel by FEEDBACK_CHANNEL_NAME).
FEEDBACK_CHANNEL_ID = 0
FEEDBACK_CHANNEL_NAME = "summit-website-or-bot-bug-feature-reports"

# File names
DECK_DATA_FILE = "deck_data_test.json"
