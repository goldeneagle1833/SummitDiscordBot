import discord
from discord.ext import commands
import os
import logging
from pathlib import Path
from dotenv import load_dotenv

from cogs.lfg import LFGCog
from cogs.elo import EloCog
from cogs.fun import FunCog
from cogs.utility import UtilityCog
from cogs.shop import ShopCog
from cogs.slash_commands import SlashCommandsCog
from cogs.anti_spam import AntiSpamCog
from cogs.purchase_tracking import PurchaseTrackingCog
from cogs.streaming import StreamingCog
from cogs.community import CommunityCog
from cogs.reaction_roles import ReactionRolesCog
from cogs.avatar_chat_sort import AvatarChatSortCog
from cogs.foil_roles import FoilRolesCog
from cogs.match_confirmation_jobs import MatchConfirmationJobs
from cogs.pilots import PilotsCog
from cogs.daily_summary import DailySummaryCog
from cogs.dust import DustCog
from cogs.reddit_bridge import RedditBridgeCog
from cogs.magoo_monitor import MagooMonitorCog
from cogs.store_notifications import StoreNotificationsCog
from cogs.feedback_notifications import FeedbackNotificationsCog
from cogs.feedback_admin_alerts import FeedbackAdminAlertsCog
from cogs.feedback_intake import FeedbackIntakeCog
from cogs.ask_bot import AskBotCog
from cogs.article_notifications import ArticleNotificationsCog
from cogs.article_discussions import ArticleDiscussionsCog
from cogs.card_catalog_sync import CardCatalogSyncCog, ensure_card_catalog_table
from cogs.dynamic_voice import DynamicVoiceCog
from cogs.pso_stream import PsoStreamCog
from cogs.content_monitor import ContentMonitorCog
from cogs.health_monitor import HealthMonitorCog
from cogs.pairing_bans import PairingBanCog
from cogs.precon_ladder import PreconLadderCog
from cogs.ticket_reset import TicketResetCog
from cogs.moderation_alerts import (
    ModerationAlertsCog,
    PersistentCloseChatButton,
    PersistentGroupChatButton,
    PersistentModerationButton,
    PersistentNoteButton,
)
from cogs.rating_decay import RatingDecayCog
from cogs.schedule_poll import SchedulePollCog
from cogs.season_schedule import SeasonScheduleCog
from repositories.moderation_repo import create_moderation_tables
from repositories.pairing_bans_repo import create_pairing_bans_table
from repositories.shadow_bans_repo import create_shadow_bans_table
from repositories.voice_only_repo import create_voice_only_table
from repositories.tag_me_repo import create_tag_me_table
from repositories.skill_match_repo import create_skill_match_table
from repositories.player_reports_repo import create_player_reports_table
from repositories.player_kudos_repo import create_player_kudos_table
from cogs.lfg.player_kudos import PersistentKudosButton
from cogs.lfg.replay_forum import PersistentReplayPostButton
from repositories.replay_posts_repo import create_replay_post_tables
from cogs.lfg.player_report import PersistentReportPlayerButton
from cogs.lfg.persistent_confirm import (
    PersistentConfirmButton,
    PersistentDisputeButton,
    PersistentCorrectionConfirmButton,
    PersistentCorrectionDenyButton,
    PersistentRemovalConfirmButton,
    PersistentRemovalDenyButton,
    PersistentMatchCardReportButton,
    PersistentMatchCardCancelButton,
    PersistentPSOConfirmButton,
    PersistentPSODisputeButton,
    ensure_pending_confirmations_table,
    ensure_pending_corrections_table,
    ensure_pending_removals_table,
    ensure_match_cards_table,
    _migrate_match_cards_columns,
)
from repositories.elo_repo import migrate_to_dual_elo_system
from services.elo_service import backfill_deck_data, deck_index_loop
from services.matchmaking_api import start_matchmaking_api

import config

load_dotenv(Path(__file__).resolve().parent / ".env")
TOKEN = os.getenv("TOKEN")

# Configure logging
logger = logging.getLogger("discord_bot")
logger.setLevel(logging.DEBUG)

handler = logging.FileHandler(filename="bot.log", encoding="utf-8", mode="a")
stream_handler = logging.StreamHandler()
formatter = logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")
handler.setFormatter(formatter)
stream_handler.setFormatter(formatter)
logger.addHandler(handler)
logger.addHandler(stream_handler)

# Bot setup
intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.presences = True  # Required for streaming detection

bot = commands.Bot(command_prefix="!", intents=intents)
bot.remove_command("help")  # Remove default help command


@bot.event
async def on_ready():
    print(f"Logged in as {bot.user.name}")
    logger.info(f"Bot started as {bot.user.name}")

    # Backfill any missing deck JSON in the background (non-blocking)
    import asyncio
    asyncio.create_task(backfill_deck_data())
    # Give new games from the website etc. their decks.db deck ids (every 10 min)
    asyncio.create_task(deck_index_loop())

    # Sync slash commands
    try:
        # Sync to specific guild (instant) - this makes commands appear immediately in your server
        from config import GUILD_ID

        guild = discord.Object(id=GUILD_ID)
        synced_guild = await bot.tree.sync(guild=guild)
        logger.info(f"Synced {len(synced_guild)} slash commands to guild {GUILD_ID}")
        print(f"✅ Synced {len(synced_guild)} slash commands to guild (instant)")

        # Also sync globally (takes up to 1 hour to propagate) for DMs and other servers
        synced_global = await bot.tree.sync()
        logger.info(f"Synced {len(synced_global)} slash commands globally")
        print(
            f"✅ Synced {len(synced_global)} slash commands globally (may take up to 1 hour)"
        )
    except Exception as e:
        logger.error(f"Failed to sync slash commands: {e}")
        print(f"Failed to sync slash commands: {e}")


@bot.event
async def on_member_join(member):
    channel = bot.get_channel(config.WELCOME_CHANNEL_ID)
    if channel:
        embed = discord.Embed(
            title="Welcome to Sorcerers Summit!",
            description=(
                f"Hey {member.mention}, glad you're here. We run a ranked "
                "community for Sorcery: Contested Realm. Here's how to jump in."
            ),
            color=discord.Color.blue(),
        )

        embed.add_field(
            name="Find a game",
            value=(
                "Go to <#1336912830867439676> and hit **Join Queue**. "
                "Adding a deck link is optional.\n"
                "Or challenge someone with `!challenge @user`. "
                "`!lfg_help` has every command."
            ),
            inline=False,
        )

        embed.add_field(
            name="Get your roles",
            value=(
                "Head to <#1319404888039489607> and pick the Avatars you play. "
                "Each one opens that Avatar's own channel, where you can talk "
                "decks with other players and see when someone's playing it live."
            ),
            inline=False,
        )

        embed.add_field(
            name="The website",
            value=(
                "**[sorcererssummit.com](https://sorcererssummit.com)** has the "
                "leaderboard, your match history, the Meta Report and Top 8 decks. "
                "Log in with Discord, Google or an email code."
            ),
            inline=False,
        )

        embed.add_field(
            name="Got a question?",
            value=(
                (f"Mention {bot.user.mention}" if bot.user else "Mention Summit Bot")
                + " and ask how anything works, or just ask in chat. "
                "`!help` lists the commands."
            ),
            inline=False,
        )

        embed.add_field(
            name="Where we play",
            value=(
                "**[Play Sorcery Online](https://playsorceryonline.com)**\n"
                "Our games are played on Play Sorcery Online, right in your browser."
            ),
            inline=False,
        )

        await channel.send(embed=embed)


async def setup_cogs():
    await bot.add_cog(AntiSpamCog(bot))  # Load anti-spam first to monitor all messages
    await bot.add_cog(LFGCog(bot))
    await bot.add_cog(PreconLadderCog(bot))
    await bot.add_cog(TicketResetCog(bot))
    await bot.add_cog(EloCog(bot))
    await bot.add_cog(FunCog(bot))
    await bot.add_cog(UtilityCog(bot))
    await bot.add_cog(ShopCog(bot))
    await bot.add_cog(SlashCommandsCog(bot))
    await bot.add_cog(PurchaseTrackingCog(bot))
    await bot.add_cog(StoreNotificationsCog(bot))  # Store order DMs + admin pings
    await bot.add_cog(FeedbackNotificationsCog(bot))  # DM users when feedback resolved
    await bot.add_cog(FeedbackAdminAlertsCog(bot))  # DM the owner each new website feedback
    await bot.add_cog(FeedbackIntakeCog(bot))  # Discord bug/feature channel -> website Feedback board
    await bot.add_cog(AskBotCog(bot))  # @mention questions answered from the Summit code
    await bot.add_cog(ArticleNotificationsCog(bot))  # Player article review DMs
    await bot.add_cog(ArticleDiscussionsCog(bot))  # Article forum threads + comment sync
    await bot.add_cog(StreamingCog(bot))  # Streaming detection for website banner
    await bot.add_cog(CommunityCog(bot))  # Community page management
    await bot.add_cog(ReactionRolesCog(bot))  # Reaction-based role assignment
    await bot.add_cog(AvatarChatSortCog(bot))  # !sort_avatar_chats: group avatar chats by set
    await bot.add_cog(FoilRolesCog(bot))  # !foil_roles: rainbow foil roles from website badges
    await bot.add_cog(MatchConfirmationJobs(bot))  # Background jobs for match confirmation reminders & expiration
    await bot.add_cog(PilotsCog(bot))  # Feature flag management
    await bot.add_cog(DailySummaryCog(bot))  # Daily summary at 11:30 PM EST
    await bot.add_cog(DustCog(bot))  # Dust code reward system
    await bot.add_cog(RedditBridgeCog(bot))  # Reddit subreddit -> Discord bridge
    await bot.add_cog(MagooMonitorCog(bot))  # Archimago complaint vibe monitor
    await bot.add_cog(CardCatalogSyncCog(bot))  # Daily card catalog sync from Sorcery TCG API
    await bot.add_cog(DynamicVoiceCog(bot))  # Auto-create temporary voice rooms
    await bot.add_cog(PsoStreamCog(bot))  # LIVE marker on voice channels streaming a PSO game
    await bot.add_cog(ContentMonitorCog(bot))  # Auto-create promo banners from sorcery-content links
    await bot.add_cog(HealthMonitorCog(bot))  # Periodic API health checks, DMs owner on degradation
    await bot.add_cog(PairingBanCog(bot))  # !ban / !unban: block players from the pairing service
    await bot.add_cog(ModerationAlertsCog(bot))  # DM owner on blocks/reports with Timeout/Ban
    await bot.add_cog(RatingDecayCog(bot))  # Glicko-2 Avatar mode: -10/day after a week idle
    await bot.add_cog(SchedulePollCog(bot))  # /schedule: one availability poll instead of a message per time
    await bot.add_cog(SeasonScheduleCog(bot))  # !schedule_season: next season starts by itself


async def main():
    async with bot:
        # One idle connection per shared db so SQLite never runs the long,
        # exclusive last-close WAL checkpoint (see utils/db_keepalive.py).
        from utils.db_keepalive import hold_open
        hold_open(getattr(config, "MATCH_RECORDS_DB", "match_records.db"),
                  getattr(config, "ELO_DB", "elo.db"))
        # Deck stubs on game rows are filled in from decks.db (services/deck_store.py)
        from services import deck_store
        deck_store.configure(lambda: deck_store.decks_db_path(
            getattr(config, "MATCH_RECORDS_DB", "match_records.db")))
        # Run DB schema migrations before handling any interactions
        migrate_to_dual_elo_system()
        ensure_pending_confirmations_table()
        ensure_pending_corrections_table()
        ensure_pending_removals_table()
        ensure_match_cards_table()
        _migrate_match_cards_columns()
        ensure_card_catalog_table()
        create_pairing_bans_table()
        create_shadow_bans_table()
        create_voice_only_table()
        create_tag_me_table()
        create_skill_match_table()
        create_player_reports_table()
        create_player_kudos_table()
        create_replay_post_tables()
        create_moderation_tables()
        # Register DynamicItem buttons so Confirm/Dispute survive bot restarts
        bot.add_dynamic_items(
            PersistentConfirmButton, PersistentDisputeButton,
            PersistentCorrectionConfirmButton, PersistentCorrectionDenyButton,
            PersistentRemovalConfirmButton, PersistentRemovalDenyButton,
            PersistentMatchCardReportButton, PersistentMatchCardCancelButton,
            PersistentPSOConfirmButton, PersistentPSODisputeButton,
            PersistentReportPlayerButton, PersistentModerationButton,
            PersistentGroupChatButton, PersistentCloseChatButton, PersistentNoteButton,
            PersistentKudosButton, PersistentReplayPostButton,
        )
        _restore_lfg_queue()
        await setup_cogs()
        matchmaking_runner = await start_matchmaking_api(bot)
        # A stop (deploy, systemctl/docker stop) sends SIGTERM. Close the bot
        # cleanly instead of dying on the spot, so the queue below gets saved.
        import asyncio
        import signal
        loop = asyncio.get_running_loop()
        try:
            loop.add_signal_handler(signal.SIGTERM, lambda: asyncio.ensure_future(bot.close()))
        except (NotImplementedError, RuntimeError):  # Windows dev machines
            pass
        try:
            await bot.start(TOKEN)
        finally:
            _save_lfg_queue()
            if matchmaking_runner:
                await matchmaking_runner.cleanup()


def _lfg_snapshot_db():
    return getattr(config, "MATCH_RECORDS_DB", "match_records.db")


def _restore_lfg_queue():
    """Put players queued before the last restart back in the queue."""
    try:
        from cogs.lfg import queue_snapshot
        from cogs.lfg.state import lfg_queue
        restored = queue_snapshot.restore_into(lfg_queue, queue_snapshot.load(_lfg_snapshot_db()))
        if restored:
            logger.info(f"LFG queue: {restored} player(s) restored from before the restart")
    except Exception:
        logger.exception("LFG queue restore failed; starting with an empty queue")


def _save_lfg_queue():
    """Save the LFG queue so the next start can put the players back."""
    try:
        from cogs.lfg import queue_snapshot
        from cogs.lfg.state import lfg_queue
        saved = queue_snapshot.save(_lfg_snapshot_db(), lfg_queue)
        logger.info(f"LFG queue: saved {saved} player(s) for the next start")
    except Exception:
        logger.exception("LFG queue save failed")


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
