from utils.match_tables import live_matches
import discord
from discord.ext import commands, tasks
import datetime
import logging
import random
import asyncio
import sqlite3
import time

import config
from repositories.tag_me_repo import send_with_tag_me
from cogs.lfg import state as lfg_state
from cogs.lfg.state import (
    lfg_queue,
    lfg_queue_lock,
    lfg_status_lock,
    pending_match_reports,
    processed_matches,
    active_ladder_challenges,
    ladder_challenge_lock,
    LADDER_CHALLENGE_MAX_JOINERS,
    mark_paired,
    matching_web_users,
)
from cogs.lfg.helpers import limited_id_hint, send_milestone_announcement
from cogs.lfg.queue_waits import log_entry_ended, log_queue_wait
from cogs.lfg.match_reporting import LFGReportButtons, _apply_ladder_elo, LimitedReportView
from cogs.lfg.persistent_confirm import create_match_card_view
from cogs.lfg.challenge import ChallengeInitView, ChallengerDeckModal
from cogs.lfg.ladder import (
    LadderChallengeJoinButton,
    LadderChallengeReportButtons,
    _build_ladder_challenge_embed,
    _resolve_ladder_challenge,
    _ladder_challenge_timeout,
)
from cogs.lfg.queue import (
    ActiveQueueButtons,
    DeckURLModal,
    JoinQueueButtons,
    provision_match_and_publish_results,
)
from cogs.lfg.pairing_messages import (
    PairingPlayer,
    announce_pairing,
    ladder_stakes_note,
    pick_reporter,
    send_pairing_messages,
)
from utils.player_ids import is_summit_player_number
from utils.website_player import website_player
from cogs.lfg.queue_definitions import enabled_queue_definitions, queue_notes_text
from cogs.lfg.voice import (
    DEFAULT_VOICE,
    VOICE,
    willing_voice_choices,
    count_waiting_for_voice,
    voice_waiting_line,
    entry_voice_flexible,
    holding_for_voice,
    normalize_voice_preference,
    resolve_match_voice,
    queue_has_voice_choice,
    voice_preferences_compatible,
)
from utils.database import (
    record_match,
    check_milestone,
    get_top_16_user_ids,
    get_top_8_user_ids,
    get_ladder_challenge_today,
    save_ladder_challenge,
    delete_ladder_challenge,
    complete_ladder_challenge,
    get_user_elo,
    get_user_event_elo,
    update_elo_db_lifetime_only,
    rate_top_cut_lifetime,
    log_admin_action,
    cleanup_old_pairings,
    cancel_pairing,
    save_pairing,
    recalculate_event_elo,
    correct_match_record,
    correct_limited_match_record,
    remove_match_record,
    remove_player_service,
    set_player_event_elo,
    is_blocked_pair,
    create_blocked_users_table,
    get_pairing_ban,
    is_pairing_banned,
    pairing_ban_message,
)
from utils.deck_checker import clean_deck_url
from utils.text import find_best_command_match
from services.avatar_mode import (
    check_join_deck,
    is_avatar_mode,
    ladder_elo,
    lock_match_avatar,
    needs_avatar,
    set_avatar_ladder_stakes,
)
from services.ranked_eligibility import MIN_GAMES_FOR_RANKED, ranked_block_message
from services.postseason import (
    DEFAULT_LIMITED_TOP_CUT_CHANNEL_ID,
    DEFAULT_TOP_CUT_ROLE_ID,
    LIMITED_TOP_CUT_SIZE,
    TOP_CUT_LADDER_SEEDS,
    TOP_CUT_SIZE,
    bracket_name,
    create_draft_bracket,
    create_underdog_draft,
    extract_end_time,
    final_ladder,
    limited_bracket_name,
    limited_top_cut,
    round_one_byes,
    seed_top_cut,
    select_top_cut,
)
from utils.checks import is_bot_admin
from services.glicko2_season import TOP_CUT_MIN_GAMES, is_glicko2
from services import provisional
from services.pilots_service import is_pilot_active
from services.limited_service import limited_winner_report, limited_elo_only_report, get_run_summary, forfeit_arena_run, close_arena_run, start_arena_run
from repositories.limited_repo import get_active_arena_run, get_limited_elo, upsert_limited_elo, get_all_limited_standings, get_limited_wins_count, get_limited_losses_count, runs_already_paired

logger = logging.getLogger("discord_bot")


def _active_limited_run_id(user_id):
    """The player's active Limited run id, or None (never raises)."""
    try:
        run = get_active_arena_run(user_id)
    except Exception as e:
        logger.warning(f"Could not read active Limited run for {user_id}: {e}")
        return None
    return run["run_id"] if run else None


def _side_log(side) -> dict:
    """The Underdog/Limited results, small enough for the audit log."""
    side = side or {}
    underdog = side.get("underdog") or {}
    limited = side.get("limited")
    return {
        "underdog_bracket": underdog.get("bracket"),
        "underdog_error": underdog.get("error"),
        "limited_season": (limited or {}).get("season_name"),
        "limited_bracket": (limited or {}).get("bracket"),
        "limited_error": (limited or {}).get("error"),
    }


def _season_end_text(scheduled_end_at) -> str:
    """How a season's end is described in admin messages."""
    if not scheduled_end_at:
        return "No end time set; the season runs until `!end_event`."
    return (
        f"Ends <t:{scheduled_end_at}:F> (<t:{scheduled_end_at}:R>). The top {TOP_CUT_SIZE} ticket holders "
        "make top cut and the postseason bracket is drafted automatically."
    )


def _top_cut_role_text(result) -> str:
    """Admin summary of the Top Cut role swap."""
    if not result:
        return "Not changed."
    if result.get("error"):
        return f"Not changed: {result['error']}"
    if not (result["added"] or result["removed"] or result["kept"] or result["failed"]):
        return "Not changed (nobody qualified)."
    text = (
        f"Removed from {result['removed']} previous player(s), given to {result['added']} new qualifier(s)"
        + (f", {result['kept']} already had it" if result["kept"] else "")
        + "."
    )
    if result["failed"]:
        text += (
            f"\nCould not update {len(result['failed'])} member(s): "
            + ", ".join(f"<@{uid}>" for uid in result["failed"])
            + ". Check that the bot's role sits above the Top Cut role."
        )
    return text


def _avatar_suffix(avatar):
    return f" — {avatar}" if avatar else ""


def _new_ranks_text(winner_id, winner_name, winner_avatar, winner_event_elo,
                    loser_id, loser_name, loser_avatar, loser_event_elo):
    """The admin report's "New Ranks" block, per avatar in Avatar mode.

    Posted in the channel, so a provisional Glicko-2 rating shows as
    "Provisional (n/8)" instead of its number.
    """
    per_avatar = bool(winner_avatar and loser_avatar and is_avatar_mode())
    if per_avatar:
        winner_event_elo = ladder_elo(winner_id, winner_avatar)
        loser_event_elo = ladder_elo(loser_id, loser_avatar)
    winner_text = provisional.season_rating_text(
        winner_id, winner_event_elo, winner_avatar if per_avatar else None
    )
    loser_text = provisional.season_rating_text(
        loser_id, loser_event_elo, loser_avatar if per_avatar else None
    )
    return (
        f"\n\n**New Ranks:**\n"
        f"{winner_name}{_avatar_suffix(winner_avatar)}: **{winner_text}** event\n"
        f"{loser_name}{_avatar_suffix(loser_avatar)}: **{loser_text}** event"
    )


def _lifetime_result_text(rating, change, games) -> str:
    """"**1612** lifetime (+14)"; ``games`` is the Glicko-2 lifetime count (None on Elo)."""
    glicko2 = games is not None
    shown = provisional.change_text(change, games) if glicko2 else f"{change:+d}"
    return f"**{provisional.rating_text(rating, games, glicko2)}** lifetime" + (f" ({shown})" if shown else "")


def _settled_lifetime(rows):
    """(user_id, name, elo) lifetime rows without provisional Glicko-2 players.

    A provisional lifetime rating isn't shown and can't take a top 16 place.
    """
    if not provisional.lifetime_is_glicko2():
        return rows
    games = provisional.lifetime_games()
    return [row for row in rows if not provisional.is_provisional(games.get(row[0]))]


# Line between ranked rows and provisional (unranked) ones on the leaderboard
PROVISIONAL_SUBHEADING = "*Provisional, not ranked yet (under 8 games):*"


class LFGCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.lfg_channel_id = config.LFG_CHANNEL_ID
        self._season_end_retry_after = None  # set when a scheduled season end fails
        self._last_enabled_queues = None  # queue switches seen by check_expired_queue
        create_blocked_users_table()
        self.check_expired_queue.start()  # Start the background task
        self.cleanup_old_status_messages.start()  # Clean up old messages on startup
        self.cleanup_old_leaderboard_messages.start()  # Clean up old leaderboard on startup
        self.cleanup_old_limited_leaderboard_messages.start()  # Clean up old limited leaderboard on startup
        self.cleanup_database_pairings.start()  # Clean up old pairings periodically
        self.check_scheduled_event_end.start()  # End the season at its scheduled time
        self.release_voice_holds.start()  # Pair voice-first players whose voice hold ran out

    def cog_unload(self):
        """Clean up when cog is unloaded"""
        self.check_expired_queue.cancel()
        self.cleanup_old_status_messages.cancel()
        self.cleanup_old_leaderboard_messages.cancel()
        self.cleanup_old_limited_leaderboard_messages.cancel()
        self.cleanup_database_pairings.cancel()
        self.check_scheduled_event_end.cancel()
        self.release_voice_holds.cancel()

    @tasks.loop(count=1)
    async def cleanup_old_status_messages(self):
        """One-time cleanup of old status messages on bot startup"""
        try:
            lfg_channel = self.bot.get_channel(self.lfg_channel_id)
            if not lfg_channel:
                logger.warning(f"LFG channel {self.lfg_channel_id} not found")
                return

            # Fetch recent messages (limit to last 50 messages to avoid rate limits)
            async for message in lfg_channel.history(limit=50):
                # Check if message is from the bot and has an embed with "LFG Queue" or "Queue Status"
                if (
                    message.author.id == self.bot.user.id
                    and message.embeds
                    and any(
                        "Queue" in str(embed.title) or "LFG" in str(embed.title)
                        for embed in message.embeds
                    )
                ):
                    try:
                        await message.delete()
                        logger.info(f"Deleted old LFG status message: {message.id}")
                    except Exception as e:
                        logger.warning(f"Could not delete old status message: {e}")

            # After cleanup, create a new status message
            await self.update_lfg_status()
            logger.info("Old LFG status messages cleaned up and new one created")

        except Exception as e:
            logger.error(f"Error cleaning up old status messages: {e}")

    @cleanup_old_status_messages.before_loop
    async def before_cleanup_old_status_messages(self):
        """Wait for bot to be ready before cleanup"""
        await self.bot.wait_until_ready()

    @tasks.loop(count=1)
    async def cleanup_old_leaderboard_messages(self):
        """One-time cleanup of old leaderboard messages on bot startup"""
        try:
            leaderboard_channel_id = config.LEADERBOARD_CHANNEL_ID
            leaderboard_channel = self.bot.get_channel(leaderboard_channel_id)

            if not leaderboard_channel:
                logger.warning(
                    f"Leaderboard channel {leaderboard_channel_id} not found"
                )
                return

            # Fetch recent messages (limit to last 50 messages to avoid rate limits)
            async for message in leaderboard_channel.history(limit=50):
                # Check if message is from the bot and has a constructed leaderboard embed
                if (
                    message.author.id == self.bot.user.id
                    and message.embeds
                    and any(
                        "Leaderboard" in str(embed.title)
                        and "Limited Leaderboard" not in str(embed.title)
                        for embed in message.embeds
                    )
                ):
                    try:
                        await message.delete()
                        logger.info(f"Deleted old leaderboard message: {message.id}")
                    except Exception as e:
                        logger.warning(f"Could not delete old leaderboard message: {e}")

            # After cleanup, create a new leaderboard
            await self.update_leaderboard()
            logger.info("Old leaderboard messages cleaned up and new one created")

        except Exception as e:
            logger.error(f"Error cleaning up old leaderboard messages: {e}")

    @cleanup_old_leaderboard_messages.before_loop
    async def before_cleanup_old_leaderboard_messages(self):
        """Wait for bot to be ready before cleanup"""
        await self.bot.wait_until_ready()

    @tasks.loop(count=1)
    async def cleanup_old_limited_leaderboard_messages(self):
        """One-time cleanup of old limited leaderboard messages on bot startup"""
        try:
            channel = self.bot.get_channel(config.LIMITED_LEADERBOARD_CHANNEL_ID)
            if not channel:
                return

            async for message in channel.history(limit=50):
                if (
                    message.author.id == self.bot.user.id
                    and message.embeds
                    and any("Limited Leaderboard" in str(e.title) for e in message.embeds)
                ):
                    try:
                        await message.delete()
                    except Exception:
                        pass

            await self.update_limited_leaderboard()
            logger.info("Old limited leaderboard messages cleaned up and new one created")
        except Exception as e:
            logger.error(f"Error cleaning up old limited leaderboard messages: {e}")

    @cleanup_old_limited_leaderboard_messages.before_loop
    async def before_cleanup_old_limited_leaderboard_messages(self):
        await self.bot.wait_until_ready()

    async def _post_or_edit_board(self, channel, embeds, state_attr, is_board_embed):
        """Show a leaderboard as one message that is edited, not reposted.

        Uses the message id kept in lfg_state, else the newest board message
        this bot already has in the channel (after a restart), and only posts
        a new message when neither exists. Any other copies are deleted.
        """
        def is_board(message):
            return (
                message.author.id == self.bot.user.id
                and message.embeds
                and any(is_board_embed(e) for e in message.embeds)
            )

        message = None
        message_id = getattr(lfg_state, state_attr)
        if message_id:
            try:
                message = await channel.fetch_message(message_id)
            except Exception:
                message = None
        others = []
        try:
            async for m in channel.history(limit=50):
                if not is_board(m):
                    continue
                if message is None:
                    message = m  # newest copy
                elif m.id != message.id:
                    others.append(m)
        except Exception as e:
            logger.warning(f"Could not read leaderboard channel history: {e}")

        if message is not None:
            try:
                await message.edit(embeds=embeds)
            except discord.NotFound:
                message = None
        if message is None:
            message = await channel.send(embeds=embeds)
        setattr(lfg_state, state_attr, message.id)

        for m in others:
            try:
                await m.delete()
                logger.info(f"Cleaned up duplicate leaderboard message: {m.id}")
            except Exception as e:
                logger.warning(f"Could not clean up duplicate leaderboard: {e}")

    async def update_leaderboard(self):
        """Update the leaderboard in the designated channel"""
        import sqlite3
        from repositories.elo_repo import ELO_COUNTING_MATCH_FILTER
        from utils.database import get_active_event

        leaderboard_channel_id = config.LEADERBOARD_CHANNEL_ID
        leaderboard_channel = self.bot.get_channel(leaderboard_channel_id)

        if not leaderboard_channel:
            logger.warning(f"Leaderboard channel {leaderboard_channel_id} not found")
            return

        from repositories.ticket_roles_repo import (
            ticket_holder_role_ids, ticket_holders_heading, ticket_store_link,
        )
        TICKET_HOLDER_ROLE_IDS = ticket_holder_role_ids(config.TICKET_HOLDER_ROLE_IDS)

        try:
            # Get active event info for filtering matches
            active_event = get_active_event()
            event_start_str = None
            event_name = "Current Season"
            if active_event:
                event_start_str = active_event["start_date"].isoformat()
                event_name = active_event["event_name"]

            # Fetch all ranked players from database
            # Use the event ladder when an active event exists, otherwise lifetime elo.
            # In Avatar mode the ladder has one row per player/avatar entry.
            conn_elo = sqlite3.connect("elo.db")
            cursor_elo = conn_elo.cursor()
            ladder_games = {}
            if active_event:
                from services.avatar_mode import get_event_ladder

                ladder = get_event_ladder(active_event)
                all_players = [
                    (entry.user_id, entry.display_name, entry.event_elo, entry.avatar)
                    for entry in ladder
                ]
                ladder_games = {(entry.user_id, entry.avatar): entry.games_played for entry in ladder}
            else:
                cursor_elo.execute("""
                    SELECT user_id, user_display_name, online_elo, NULL
                    FROM overall_standings
                    ORDER BY online_elo DESC
                """)
                all_players = cursor_elo.fetchall()
            conn_elo.close()

            # Connect to match records to get game counts
            conn_matches = sqlite3.connect("match_records.db")
            cursor_matches = conn_matches.cursor()

            # Calculate total games played in current event only
            if event_start_str:
                cursor_matches.execute(
                    f"""
                    SELECT COUNT(*) FROM {live_matches()}
                    WHERE timestamp >= ? AND {ELO_COUNTING_MATCH_FILTER}
                    """,
                    (event_start_str,),
                )
            else:
                cursor_matches.execute(f"SELECT COUNT(*) FROM {live_matches()}")
            total_games_played = cursor_matches.fetchone()[0]

            # Create leaderboard embed with event name and game count
            embed = discord.Embed(
                title=f"{event_name} Leaderboard ({total_games_played} games played)",
                description=None,
                color=discord.Color.gold(),
            )

            if all_players:
                # Get guild for role checking
                guild = self.bot.get_guild(config.GUILD_ID)

                # Build player data with resolved names and game counts
                player_data = []
                for user_id, display_name, elo, avatar in all_players:
                    # Fetch current username from Discord if stored name is None or empty
                    if not display_name or display_name == "None":
                        try:
                            user = await self.bot.fetch_user(user_id)
                            display_name = user.global_name or user.display_name

                            # Update database with correct name
                            conn = sqlite3.connect("elo.db")
                            cursor = conn.cursor()
                            cursor.execute(
                                "UPDATE overall_standings SET user_display_name = ? WHERE user_id = ?",
                                (display_name, user_id),
                            )
                            conn.commit()
                            conn.close()
                        except Exception as e:
                            logger.warning(f"Could not fetch user {user_id}: {e}")
                            display_name = f"User#{user_id}"

                    # Count games played by this user in current event only
                    if (user_id, avatar) in ladder_games:
                        total_games = ladder_games[(user_id, avatar)]
                    elif event_start_str:
                        cursor_matches.execute(
                            f"""
                            SELECT COUNT(*) FROM {live_matches()}
                            WHERE (winner_id = ? OR losser_id = ?)
                              AND timestamp >= ?
                              AND {ELO_COUNTING_MATCH_FILTER}
                            """,
                            (user_id, user_id, event_start_str),
                        )
                        total_games = cursor_matches.fetchone()[0]
                    else:
                        cursor_matches.execute(
                            f"""
                            SELECT COUNT(*) FROM {live_matches()}
                            WHERE winner_id = ? OR losser_id = ?
                            """,
                            (user_id, user_id),
                        )
                        total_games = cursor_matches.fetchone()[0]

                    # Check if user has ticket holder role
                    has_ticket = False
                    if guild:
                        member = guild.get_member(user_id)
                        if member:
                            has_ticket = any(
                                role.id in TICKET_HOLDER_ROLE_IDS
                                for role in member.roles
                            )

                    player_data.append(
                        {
                            "user_id": user_id,
                            "display_name": display_name,
                            "avatar": avatar,
                            "elo": elo,
                            "games": total_games,
                            "has_ticket": has_ticket,
                        }
                    )

                conn_matches.close()

                # Glicko-2 ladders (the season's, or lifetime with no season running):
                # settled entries take the rank numbers, provisional ones follow
                # without a number or rating
                if active_event:
                    glicko2 = is_glicko2(active_event)

                    def rating_games(p):
                        return p["games"]
                else:
                    glicko2 = provisional.lifetime_is_glicko2()
                    life_games = provisional.lifetime_games() if glicko2 else {}

                    def rating_games(p):
                        return life_games.get(p["user_id"], 0)

                def ranked(players, limit):
                    return provisional.settled_first(
                        players, glicko2, rating_games, lambda p: p["display_name"]
                    )[:limit]

                def format_row(rank, p):
                    # rank. **name** *avatar* — elo (games) so each part reads apart
                    name = discord.utils.escape_markdown(str(p["display_name"]))
                    avatar = f" *{discord.utils.escape_markdown(p['avatar'])}*" if p["avatar"] else ""
                    if rank is None:
                        return f"- **{name}**{avatar} — {provisional.provisional_label(rating_games(p))}"
                    return f"{rank}. **{name}**{avatar} — {p['elo']} ({p['games']}g)"

                def section(title, rows, empty):
                    # Discord carries a numbered list on through "- " rows right
                    # under it (provisional players showed as 9., 10., ...), so
                    # a plain line goes before the first provisional row
                    rows = list(rows)
                    first = next(
                        (i for i, r in enumerate(rows) if r.startswith("- ")), None
                    )
                    if first is not None:
                        rows.insert(first, PROVISIONAL_SUBHEADING)
                    return f"**{title}**\n" + ("\n".join(rows) if rows else empty)

                ordered = [p for _, p in ranked(player_data, None)]

                # Overall Rankings (top 8 of all players)
                overall_text = [format_row(rank, p) for rank, p in ranked(ordered, 8)]

                # Ticket Holders section (the top cut: top TOP_CUT_SIZE players with
                # the ticket holder role).
                # Top cut belongs to the player: each player appears once, at their
                # best avatar entry, so a second entry never takes someone's slot.
                from services.avatar_mode import top_cut_eligible, unique_players

                # Glicko-2 seasons: an entry needs enough games to hold a top cut
                # spot, so the section is the top TOP_CUT_SIZE settled ticket
                # holders only. Provisional ticket holders aren't listed here
                # (or in Free Play) until they reach that many games.
                ticket_players = unique_players(
                    top_cut_eligible([p for p in ordered if p["has_ticket"]], active_event or {})
                )
                ticket_text = [format_row(rank, p) for rank, p in ranked(ticket_players, TOP_CUT_SIZE)]

                # Free Play section (top 8 from non-ticket holders)
                free_players = unique_players([p for p in ordered if not p["has_ticket"]])
                free_text = [format_row(rank, p) for rank, p in ranked(free_players, 8)]

                # One description instead of fields: the 4096-char description
                # limit fits all 32 ticket rows without splitting them up.
                embed.description = "\n\n".join([
                    section("Overall Rankings", overall_text, "No players ranked yet."),
                    section(
                        ticket_holders_heading(),
                        [ticket_store_link()]
                        + (ticket_text or ["No ticket holders ranked yet."]),
                        "No ticket holders ranked yet.",
                    ),
                    section("Free Play", free_text, "No free play players ranked yet."),
                ])[:4096]
            else:
                embed.add_field(
                    name="Rankings", value="No players ranked yet.", inline=False
                )

            embed.set_footer(text="Updates automatically after each match")

            # Second card: who the underdog bracket would take right now. Left
            # off when there is no running season or the site can't be reached.
            from services.underdog_standings import underdog_embed

            embeds = [embed]
            try:
                underdog = await underdog_embed(active_event)
            except Exception as e:
                logger.warning(f"Could not build the underdog standings card: {e}")
                underdog = None
            if underdog:
                embeds.append(underdog)

            # Edit the one leaderboard message in place (new posts each match
            # would notify the channel); post only when there isn't one yet
            await self._post_or_edit_board(
                leaderboard_channel, embeds, "leaderboard_message_id",
                lambda e: "Leaderboard" in str(e.title)
                and "Limited Leaderboard" not in str(e.title),
            )

            logger.info("Leaderboard updated successfully")

        except Exception as e:
            logger.error(f"Error updating leaderboard: {e}", exc_info=True)
            try:
                if leaderboard_channel:
                    await leaderboard_channel.send(f"Error updating leaderboard: ```{e}```")
            except Exception:
                pass

    async def update_limited_leaderboard(self):
        """Update the limited leaderboard in the designated channel."""
        channel_id = config.LIMITED_LEADERBOARD_CHANNEL_ID
        channel = self.bot.get_channel(channel_id)

        if not channel:
            logger.warning(f"Limited leaderboard channel {channel_id} not found")
            return

        try:
            standings = get_all_limited_standings()

            # Count total limited matches
            total_matches = 0
            player_data = []
            for s in standings:
                uid = s["user_id"]
                wins = get_limited_wins_count(uid)
                losses = get_limited_losses_count(uid)
                total_matches += wins
                display_name = s["display_name"]

                if not display_name or display_name == "None":
                    try:
                        user = await self.bot.fetch_user(uid)
                        display_name = user.global_name or user.display_name
                    except Exception:
                        display_name = f"User#{uid}"

                games = wins + losses
                if games == 0:
                    continue

                player_data.append({
                    "display_name": display_name,
                    "elo": s["elo"],
                    "lifetime_elo": s.get("lifetime_elo", s["elo"]),
                    "wins": wins,
                    "losses": losses,
                    "games": games,
                })

            embed = discord.Embed(
                title=f"Limited Leaderboard ({total_matches} matches played)",
                color=discord.Color.purple(),
            )

            if player_data:
                # Season Rankings (top 16)
                lines = []
                for idx, p in enumerate(player_data[:16], 1):
                    win_pct = round(p["wins"] / p["games"] * 100) if p["games"] > 0 else 0
                    lines.append(
                        f"{idx}. {p['display_name']} - {p['elo']} | LT: {p['lifetime_elo']} ({p['wins']}W/{p['losses']}L, {win_pct}%)"
                    )
                embed.add_field(
                    name="Rankings (Season | Lifetime)",
                    value="\n".join(lines) if lines else "No players ranked yet.",
                    inline=False,
                )
            else:
                embed.add_field(
                    name="Rankings (Season | Lifetime)",
                    value="No players ranked yet.",
                    inline=False,
                )

            embed.set_footer(text="Season ELO | LT = Lifetime ELO \u2022 Updates after each match")

            # Edit the one Limited leaderboard message in place
            await self._post_or_edit_board(
                channel, [embed], "limited_leaderboard_message_id",
                lambda e: "Limited Leaderboard" in str(e.title),
            )

            logger.info("Limited leaderboard updated successfully")

        except Exception as e:
            logger.error(f"Error updating limited leaderboard: {e}", exc_info=True)

    @tasks.loop(minutes=1)
    async def check_expired_queue(self):
        """Background task to check for expired queue entries every minute"""
        try:
            initial_count = len(lfg_queue)
            self.clean_expired_lfg()
            final_count = len(lfg_queue)

            # A queue switched on or off (e.g. on the website's Admin > Pilots
            # page) changes the join buttons, so the message is redrawn too.
            enabled_now = tuple(d["type"] for d in enabled_queue_definitions())
            queues_changed = (
                self._last_enabled_queues is not None and enabled_now != self._last_enabled_queues
            )
            self._last_enabled_queues = enabled_now

            # If someone was removed, update the status message
            if initial_count != final_count or queues_changed:
                if initial_count != final_count:
                    logger.info(
                        f"Auto-removed {initial_count - final_count} expired queue entries"
                    )
                if queues_changed:
                    logger.info(f"Enabled queues changed to {enabled_now}; refreshing LFG status")
                await self.update_lfg_status()

            # Clean up old processed matches (older than 1 hour)
            self.clean_expired_processed_matches()
        except Exception as e:
            logger.error(f"Error in check_expired_queue task: {e}")

        # Avatar channel alerts: remove the ones whose game is over
        try:
            from cogs.lfg.avatar_alert import refresh_avatar_alerts

            await refresh_avatar_alerts(self.bot)
        except Exception as e:
            logger.error(f"Error refreshing avatar alerts: {e}")

    @tasks.loop(seconds=5)
    async def release_voice_holds(self):
        """Voice-first, no-voice-OK players whose hold ran out pair with a waiting no-voice player."""
        try:
            from cogs.lfg.voice_hold import release_voice_holds
            await release_voice_holds(self.bot)
        except Exception as e:
            logger.error(f"Error releasing voice holds: {e}", exc_info=True)
        try:
            from cogs.lfg.skill_match import release_skill_waits
            await release_skill_waits(self.bot)
        except Exception as e:
            logger.error(f"Error pairing Skill matching players: {e}", exc_info=True)

    @release_voice_holds.before_loop
    async def before_release_voice_holds(self):
        await self.bot.wait_until_ready()

    @check_expired_queue.before_loop
    async def before_check_expired_queue(self):
        """Wait for bot to be ready before starting the loop"""
        await self.bot.wait_until_ready()

    @tasks.loop(minutes=1)
    async def check_scheduled_event_end(self):
        """End the running season once its scheduled end time has passed."""
        from utils.database import get_active_event

        try:
            active_event = get_active_event()
            ends_at = (active_event or {}).get("scheduled_end_at")
            if not ends_at or datetime.datetime.now().timestamp() < ends_at:
                return
            # A failed attempt isn't retried every minute
            if self._season_end_retry_after and datetime.datetime.now() < self._season_end_retry_after:
                return

            logger.info("Scheduled end reached for event '%s'; ending the season", active_event["event_name"])
            side_fields = await self._read_side_fields(active_event)
            summary, seeded, bracket, bracket_error = await self._end_season_with_top_cut(active_event)
            if not summary:
                raise RuntimeError("end_current_event returned no summary")
            self._season_end_retry_after = None

            side = await self._draft_side_brackets(active_event, side_fields)
            await self._announce_season_end(summary, seeded, bracket, bracket_error, side)
            await self.update_leaderboard()
            log_admin_action(
                self.bot.user.id,
                "Scheduled season end",
                "end_event",
                previous_state={
                    "event_name": summary["event_name"],
                    "total_matches": summary["total_matches"],
                    "total_players": summary["total_players"],
                    "scheduled_end_at": ends_at,
                },
                new_state={
                    "result": "event archived",
                    "top_cut": [str(entry.user_id) for entry in seeded],
                    "bracket": bracket,
                    "bracket_error": bracket_error,
                    "top_cut_role": summary.get("top_cut_role"),
                    "side_brackets": _side_log(side),
                },
                details=(
                    f"Season '{summary['event_name']}' ended on schedule; "
                    f"{len(seeded)} ticket holders made top cut"
                ),
            )
        except Exception as e:
            self._season_end_retry_after = datetime.datetime.now() + datetime.timedelta(minutes=10)
            logger.error(f"Scheduled season end failed (retrying in 10 minutes): {e}", exc_info=True)

    @check_scheduled_event_end.before_loop
    async def before_check_scheduled_event_end(self):
        await self.bot.wait_until_ready()

    async def _ticket_holder_ids(self, user_ids) -> set:
        """Which of these players hold a ticket role right now."""
        from repositories.ticket_roles_repo import ticket_holder_role_ids
        guild = self.bot.get_guild(config.GUILD_ID)
        if not guild:
            return set()
        ticket_roles = ticket_holder_role_ids(config.TICKET_HOLDER_ROLE_IDS)
        holders = set()
        for user_id in user_ids:
            member = guild.get_member(user_id)
            if member is None:
                try:
                    member = await guild.fetch_member(user_id)
                except (discord.NotFound, discord.HTTPException):
                    continue
            if any(role.id in ticket_roles for role in member.roles):
                holders.add(user_id)
        return holders

    async def _assign_top_cut_role(self, qualifier_ids, role_id=None, label="Top Cut") -> dict:
        """Hand the Top Cut role to this season's qualifiers.

        ``role_id`` picks another role (the Limited top cut's); by default it
        is the Top Cut role.

        Last season's holders lose the role first, so the Top Cut channel only
        ever holds the current top cut. Returns counts (and any failures) for
        the admin summary. Nothing is touched when nobody qualified.
        """
        result = {"added": 0, "removed": 0, "kept": 0, "failed": [], "role_id": None, "error": None}
        qualifier_ids = {int(uid) for uid in qualifier_ids}
        if not qualifier_ids:
            return result

        role_id = role_id or getattr(config, "TOP_CUT_ROLE_ID", None) or DEFAULT_TOP_CUT_ROLE_ID
        guild = self.bot.get_guild(config.GUILD_ID)
        role = guild.get_role(role_id) if guild else None
        if role is None:
            result["error"] = f"{label} role {role_id} was not found in the server."
            logger.error(result["error"])
            return result
        result["role_id"] = role.id

        reason = f"Season ended: {label} role moved to the new qualifiers"
        holders_before = list(role.members)
        for member in holders_before:
            if member.id in qualifier_ids:
                result["kept"] += 1
                continue
            try:
                await member.remove_roles(role, reason=reason)
                result["removed"] += 1
            except discord.HTTPException as e:
                result["failed"].append(member.id)
                logger.error(f"Could not remove the {label} role from {member.id}: {e}")

        for user_id in qualifier_ids - {member.id for member in holders_before}:
            member = guild.get_member(user_id)
            try:
                if member is None:
                    member = await guild.fetch_member(user_id)
                await member.add_roles(role, reason=reason)
                result["added"] += 1
            except discord.HTTPException as e:
                result["failed"].append(user_id)
                logger.error(f"Could not give the {label} role to {user_id}: {e}")
        return result

    async def _end_season_with_top_cut(self, active_event, created_by=None):
        """End the season, take the top cut and draft its postseason bracket.

        Top cut is the first 32 unique ticket holders on the final ladder.
        Seeds 1-8 keep ladder order; seeds 9-32 are drawn at random. A full
        32 fills the bracket, so byes only appear when fewer qualify. The bracket is left as a draft for an admin to
        publish on the website.

        Returns (summary, seeded_entries, bracket_or_None, bracket_error_or_None).
        """
        from utils.database import end_current_event

        # The ladder has to be read before the event is archived
        ladder = final_ladder(active_event)
        holders = await self._ticket_holder_ids({entry.user_id for entry in ladder})
        qualifiers = select_top_cut(ladder, holders, event=active_event)

        summary = end_current_event()
        if not summary:
            return None, [], None, None

        seeded = seed_top_cut(qualifiers)

        # Top Cut channel access: last season's players out, this season's in
        try:
            summary["top_cut_role"] = await self._assign_top_cut_role(e.user_id for e in seeded)
        except Exception as e:
            summary["top_cut_role"] = {"error": str(e), "added": 0, "removed": 0, "kept": 0, "failed": []}
            logger.error(f"Top Cut role update failed: {e}", exc_info=True)

        bracket = bracket_error = None
        if len(seeded) < 2:
            bracket_error = "Fewer than 2 ticket holders qualified."
        else:
            try:
                bracket = create_draft_bracket(summary["event_name"], seeded, created_by=created_by)
            except Exception as e:
                bracket_error = str(e)
                logger.error(f"Could not draft the postseason bracket: {e}", exc_info=True)
        return summary, seeded, bracket, bracket_error

    async def _draft_limited_bracket(self, season_name, seeded, created_by=None) -> dict:
        """Draft the Limited season's top 8 bracket once its season is archived.

        ``seeded`` is the Limited ladder's top 8, read before archiving.
        Hands out config.LIMITED_TOP_CUT_ROLE_ID when one is set. Returns
        {season_name, seeded, bracket, error, role}.
        """
        out = {"season_name": season_name, "seeded": seeded, "bracket": None, "error": None, "role": None}
        role_id = getattr(config, "LIMITED_TOP_CUT_ROLE_ID", None)
        if role_id and seeded:
            try:
                out["role"] = await self._assign_top_cut_role(
                    (e.user_id for e in seeded), role_id=role_id, label="Limited Top 8"
                )
            except Exception as e:
                out["role"] = {"error": str(e)}
                logger.error(f"Limited Top 8 role update failed: {e}", exc_info=True)

        if len(seeded) < 2:
            out["error"] = "fewer than 2 players played Limited this season"
            return out
        try:
            out["bracket"] = create_draft_bracket(
                season_name, seeded, created_by=created_by, format="limited"
            )
        except Exception as e:
            out["error"] = str(e)
            logger.error(f"Could not draft the Limited bracket: {e}", exc_info=True)
        return out

    @staticmethod
    def _limited_top_cut_text(drafted) -> str:
        """The Limited top 8 and what happened to its bracket, for embeds."""
        seeded = drafted["seeded"]
        if not seeded:
            return "Nobody played Limited this season, so there is no Limited top 8."
        lines = [
            f"`{seed:>2}` <@{entry.user_id}> — {entry.event_elo}"
            for seed, entry in enumerate(seeded, start=1)
        ]
        if drafted["bracket"]:
            lines.append(
                f"\nThe **{drafted['bracket']['name']}** has been drafted. It goes live on the "
                "website once the admins have reviewed and published it."
            )
        else:
            lines.append(
                f"\nThe **{limited_bracket_name(drafted['season_name'])}** could not be drafted "
                f"automatically ({drafted['error']}); an admin can set it up on the website."
            )
        role_id = (drafted.get("role") or {}).get("role_id")
        if role_id:
            lines.append(f"Qualifiers now have the <@&{role_id}> role.")
        return "\n".join(lines)

    async def _announce_limited_top_cut(self, drafted):
        """Post the Limited top 8 in the Limited top 8 channel."""
        if not drafted["seeded"]:
            return
        channel_id = getattr(config, "LIMITED_TOP_CUT_CHANNEL_ID", None) or DEFAULT_LIMITED_TOP_CUT_CHANNEL_ID
        channel = self.bot.get_channel(int(channel_id))
        if not channel:
            logger.warning("Limited top 8 channel %s not found; Limited top cut not posted", channel_id)
            return
        try:
            await channel.send(
                embed=discord.Embed(
                    title=f"🏁 {drafted['season_name']}: Limited Top {LIMITED_TOP_CUT_SIZE}",
                    description=self._limited_top_cut_text(drafted),
                    color=discord.Color.orange(),
                ),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except Exception as e:
            logger.error(f"Could not post the Limited top cut: {e}", exc_info=True)

    async def _read_side_fields(self, active_event) -> dict:
        """Read the Underdog and Limited fields before the season is archived.

        Never raises: whatever can't be read is noted and the season still
        ends. Returns {underdog, underdog_left_out, limited_event, limited_seeded}.
        """
        from services.underdog_standings import fetch_standings, left_out_for

        fields = {"underdog": None, "underdog_left_out": [], "limited_event": None, "limited_seeded": []}
        try:
            fields["underdog_left_out"] = left_out_for(active_event.get("event_name"))
            fields["underdog"] = await fetch_standings(
                active_event["event_id"], fields["underdog_left_out"]
            )
        except Exception as e:
            logger.error(f"Season end: could not read the underdog field: {e}", exc_info=True)
        try:
            from repositories.limited_repo import get_active_limited_event

            limited = get_active_limited_event()
            if limited:
                fields["limited_event"] = limited
                fields["limited_seeded"] = limited_top_cut()
        except Exception as e:
            logger.error(f"Season end: could not read the Limited season: {e}", exc_info=True)
        return fields

    async def _draft_side_brackets(self, active_event, fields, created_by=None) -> dict:
        """Draft the Underdog bracket and end the Limited season with its top 8.

        Runs after the constructed season has ended. Each part is on its own:
        one failing never stops the other or the season end. Returns
        {underdog: {bracket, error}, limited: drafted-dict or {error} or None}.
        """
        from services.underdog_standings import fetch_standings

        event_name = active_event["event_name"]
        side = {"underdog": {"bracket": None, "error": None}, "limited": None}

        standings = fields.get("underdog")
        if not standings:
            # One more try: the season's games keep their event id once archived
            try:
                standings = await fetch_standings(active_event["event_id"], fields.get("underdog_left_out") or [])
            except Exception as e:
                logger.error(f"Season end: underdog field retry failed: {e}", exc_info=True)
        if not standings:
            side["underdog"]["error"] = "the website's underdog standings could not be read"
        else:
            try:
                side["underdog"]["bracket"] = create_underdog_draft(
                    event_name, standings, created_by=created_by
                )
            except Exception as e:
                side["underdog"]["error"] = str(e)
                logger.error(f"Could not draft the underdog bracket: {e}", exc_info=True)

        limited = fields.get("limited_event")
        if limited:
            try:
                from services.limited_service import archive_limited_for_event

                archive_limited_for_event(limited["event_id"], limited["event_name"])
                drafted = await self._draft_limited_bracket(
                    limited["event_name"], fields.get("limited_seeded") or [], created_by=created_by
                )
                side["limited"] = drafted
                await self._announce_limited_top_cut(drafted)
            except Exception as e:
                side["limited"] = {"season_name": limited["event_name"], "error": str(e), "bracket": None, "seeded": []}
                logger.error(f"Season end: Limited season end failed: {e}", exc_info=True)
        return side

    @staticmethod
    def _side_brackets_text(side, admin=False) -> str:
        """One line each for the Underdog and Limited brackets."""
        lines = []
        underdog = (side or {}).get("underdog") or {}
        if underdog.get("bracket"):
            lines.append(
                f"The **{underdog['bracket']['name']}** ({underdog['bracket']['entrant_count']} players) "
                "has been drafted."
            )
        elif underdog.get("error"):
            lines.append(
                f"The underdog bracket could not be drafted automatically ({underdog['error']})"
                + ("; make it in Admin → Brackets." if admin else "; an admin will set it up.")
            )
        limited = (side or {}).get("limited")
        if limited is None:
            lines.append("No Limited season was running, so there is no Limited top 8.")
        elif limited.get("bracket"):
            lines.append(
                f"The Limited season **{limited['season_name']}** has ended and the "
                f"**{limited['bracket']['name']}** has been drafted."
            )
        else:
            lines.append(
                f"The Limited season **{limited.get('season_name')}** "
                f"top 8 bracket could not be drafted ({limited.get('error')})"
                + ("; check `!end_limited_season` and Admin → Brackets." if admin else "; an admin will set it up.")
            )
        if admin and (underdog.get("bracket") or (limited or {}).get("bracket")):
            lines.append("Review and publish drafts in Admin → Brackets.")
        return "\n".join(lines)

    def _season_end_embed(self, summary, seeded, bracket, bracket_error, side=None) -> discord.Embed:
        """The public season-end message: final numbers and the seeded top cut."""

        def line(seed, entry):
            avatar = f" ({entry.avatar})" if entry.avatar else ""
            return f"`{seed:>2}` <@{entry.user_id}>{avatar} — {entry.event_elo}"

        parts = [
            f"**{summary['event_name']}** is over: "
            f"{summary['total_matches']} matches, {summary['total_players']} ranked players."
        ]
        if seeded:
            top = seeded[:TOP_CUT_LADDER_SEEDS]
            rest = seeded[TOP_CUT_LADDER_SEEDS:]
            parts.append(
                f"**Top cut: the top {len(seeded)} ticket holders**\n"
                f"__Seeds 1–{len(top)} (by ladder rank)__\n"
                + "\n".join(line(seed, entry) for seed, entry in enumerate(top, start=1))
            )
            if rest:
                parts.append(
                    f"__Seeds {TOP_CUT_LADDER_SEEDS + 1}–{len(seeded)} (random draw)__\n"
                    + "\n".join(line(seed, entry) for seed, entry in enumerate(rest, start=TOP_CUT_LADDER_SEEDS + 1))
                )
            byes = round_one_byes(len(seeded))
            if byes:
                parts.append(f"Seeds 1–{byes} get a round one bye." if byes > 1 else "Seed 1 gets a round one bye.")
            role_id = (summary.get("top_cut_role") or {}).get("role_id")
            if role_id:
                parts.append(f"Qualifiers now have the <@&{role_id}> role and access to the Top Cut channel.")
        else:
            parts.append("No ticket holders played this season, so there is no top cut.")

        if bracket:
            parts.append(
                f"The **{bracket['name']}** has been drafted. It goes live on the website "
                "once the admins have reviewed and published it."
            )
        elif seeded:
            parts.append(
                f"The **{bracket_name(summary['event_name'])}** could not be drafted automatically; "
                "an admin will set it up on the website."
            )
        if side:
            parts.append(self._side_brackets_text(side))
        return discord.Embed(
            title=f"🏁 {summary['event_name']} has ended",
            description="\n\n".join(parts),
            color=discord.Color.orange(),
        )

    async def _announce_season_end(self, summary, seeded, bracket, bracket_error, side=None):
        """Post the season-end message in the leaderboard channel."""
        channel = self.bot.get_channel(config.LEADERBOARD_CHANNEL_ID)
        if not channel:
            logger.warning("Leaderboard channel not found; season-end message not posted")
            return
        try:
            await channel.send(
                embed=self._season_end_embed(summary, seeded, bracket, bracket_error, side),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except Exception as e:
            logger.error(f"Could not post the season-end message: {e}", exc_info=True)

    @tasks.loop(hours=6)
    async def cleanup_database_pairings(self):
        """Background task to clean up old database pairings every 6 hours"""
        try:
            logger.info("Running periodic database pairing cleanup...")
            cleanup_old_pairings(hours=24)  # Expire pairings older than 24 hours
            logger.info("Database pairing cleanup completed successfully")
        except Exception as e:
            logger.error(f"Error in cleanup_database_pairings task: {e}", exc_info=True)

    @cleanup_database_pairings.before_loop
    async def before_cleanup_database_pairings(self):
        """Wait for bot to be ready before starting the loop"""
        await self.bot.wait_until_ready()

    async def update_lfg_status(self):
        """Update the persistent LFG status message"""
        async with lfg_status_lock:
            await self._update_lfg_status_inner()

    async def _update_lfg_status_inner(self):
        """Inner implementation of update_lfg_status (called under lfg_status_lock)"""
        lfg_channel = self.bot.get_channel(self.lfg_channel_id)
        if not lfg_channel:
            return

        # Clean expired entries first
        self.clean_expired_lfg()

        # Log queue state for debugging
        queue_types = [qt for user_data in lfg_queue.values() for qt in user_data.get("queues", {})]
        logger.debug(f"Updating LFG status: {len(lfg_queue)} players, types={queue_types}")

        # Create embed based on queue status
        if len(lfg_queue) == 0:
            # RED - Empty queue
            embed = discord.Embed(
                title="\U0001f534 LFG Queue Status",
                description="**Queue is empty**\n\nClick a button below to find a match!" + queue_notes_text(),
                color=discord.Color.red(),
            )
            embed.set_footer(text="Status updates automatically")
        else:
            # GREEN - Active queue
            now = datetime.datetime.now()

            embed = discord.Embed(
                title="\U0001f7e2 LFG Queue Status",
                description=f"**{len(lfg_queue)} player(s) looking for a game!!**\n\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500",
                color=discord.Color.green(),
            )

            for definition in enabled_queue_definitions():
                # A count, not a list of players: with voice holds and voice/no-voice
                # choices, someone listed as waiting may not be a match for you yet.
                active_entries = [
                    user_data["queues"][definition["type"]]
                    for user_data in lfg_queue.values()
                    if self._queue_entry_active(user_data.get("queues", {}).get(definition["type"]), now)
                ]
                waiting = len(active_entries)
                details = [f"`{waiting} waiting`"] if waiting else []
                # Say when someone would play on voice, so voice players jump in.
                # No-voice queues are never called out.
                if queue_has_voice_choice(definition["type"]):
                    voice_line = voice_waiting_line(count_waiting_for_voice(active_entries))
                    if voice_line:
                        details.append(voice_line)
                note = f' ({definition["status_note"]})' if definition.get("status_note") else ""
                embed.add_field(
                    name=f'{definition.get("status_emoji", definition["emoji"])} {definition["label"]} Queue{note}',
                    value="\n".join(details) if details else "`Empty`",
                    inline=False,
                )

            embed.set_footer(text="Status updates automatically")

        # Create the appropriate button view based on queue status
        try:
            if len(lfg_queue) == 0:
                view = JoinQueueButtons(self.bot)
            else:
                view = ActiveQueueButtons(self.bot)
        except Exception as e:
            logger.error(f"Error creating queue buttons view: {e}")
            view = None

        # Delete old message and send new one
        try:
            if lfg_state.lfg_status_message_id:
                try:
                    old_message = await lfg_channel.fetch_message(
                        lfg_state.lfg_status_message_id
                    )
                    await old_message.delete()
                except discord.NotFound:
                    # Message was already deleted, no problem
                    pass
                except Exception as e:
                    logger.warning(f"Could not delete old status message: {e}")

            # Send new status message with button
            new_message = await lfg_channel.send(embed=embed, view=view)
            lfg_state.lfg_status_message_id = new_message.id

        except Exception as e:
            logger.error(f"Error updating LFG status message: {e}")

    @commands.Cog.listener()
    async def on_command_error(self, ctx, error):
        """Monitor for invalid commands in LFG channel and suggest corrections"""
        # Only handle CommandNotFound errors
        if not isinstance(error, commands.CommandNotFound):
            return

        # Only respond in the LFG channel
        if ctx.channel.id != self.lfg_channel_id:
            return

        # Extract the failed command from the message
        message_content = ctx.message.content.lower()
        if not message_content.startswith("!"):
            return

        failed_command = message_content.split()[0][1:]  # Remove the !

        # Common LFG-related commands and suggestions
        command_suggestions = {
            # Check LFG variations
            "check": "!check_lfg",
            "status": "!check_lfg",
            "who": "!check_lfg",
            "whoislfg": "!check_lfg",
            "whosinqueue": "!check_lfg",
            "queuestatus": "!check_lfg",
            "checkqueue": "!check_lfg",
            "anyone": "!check_lfg",
            "whosthere": "!check_lfg",
            # Challenge variations
            "challenge": "!challenge",
            "duel": "!challenge",
            "fight": "!challenge",
            "battle": "!challenge",
            "vs": "!challenge",
            "versus": "!challenge",
            "1v1": "!challenge",
            # Ladder challenge variations
            "ladderchallenge": "!issue_challenge",
            "ladder_challenge": "!issue_challenge",
            "ladder": "!issue_challenge",
            "issuechallenge": "!issue_challenge",
            "issue_challenge": "!issue_challenge",
            "top16challenge": "!issue_challenge",
            "challenge_top16": "!issue_challenge",
            # Help variations
            "help": "!lfg_help",
            "commands": "!lfg_help",
            "info": "!lfg_help",
            "?": "!lfg_help",
            "lfghelp": "!lfg_help",
            "howto": "!lfg_help",
            "guide": "!lfg_help",
            "instructions": "!lfg_help",
        }

        actual_commands = {
            "check_lfg": "!check_lfg",
            "checklfg": "!check_lfg",
            "challenge": "!challenge",
            "lfg_help": "!lfg_help",
            "lfghelp": "!lfg_help",
        }

        suggestion = find_best_command_match(
            failed_command, command_suggestions, actual_commands
        )
        if suggestion:
            await ctx.send(
                f"{ctx.author.mention}, did you mean `{suggestion}`? Type `!lfg_help` to see all available commands."
            )
            return

        # Generic suggestion if no match found
        await ctx.send(
            f"{ctx.author.mention}, that command doesn't exist. Use the **Join Queue** button in the LFG channel to find a game, or `!lfg_help` to see all available commands."
        )

    def check_last_match_opponent(self, player1_id, player2_id):
        """Check if two players played each other in their most recent match.
        Returns True if they should NOT be matched (played each other recently).
        """
        conn = sqlite3.connect("match_records.db")
        cur = conn.cursor()

        try:
            # Get player1's last match
            cur.execute(
                f"""SELECT winner_id, losser_id FROM {live_matches()}
                WHERE (winner_id = ? OR losser_id = ?)
                ORDER BY timestamp DESC LIMIT 1""",
                (player1_id, player1_id),
            )
            player1_last_match = cur.fetchone()

            # Get player2's last match
            cur.execute(
                f"""SELECT winner_id, losser_id FROM {live_matches()}
                WHERE (winner_id = ? OR losser_id = ?)
                ORDER BY timestamp DESC LIMIT 1""",
                (player2_id, player2_id),
            )
            player2_last_match = cur.fetchone()

            # If either player has no match history, allow the match
            if not player1_last_match or not player2_last_match:
                return False

            # Check if they played each other in their last match
            p1_opponents = {player1_last_match[0], player1_last_match[1]}
            if player2_id in p1_opponents:
                logger.info(
                    f"Anti-rematch: {player1_id} and {player2_id} played each other in their last match"
                )
                return True

            # Also check if player1 was in player2's last match (bidirectional check)
            p2_opponents = {player2_last_match[0], player2_last_match[1]}
            if player1_id in p2_opponents:
                logger.info(
                    f"Anti-rematch: {player1_id} and {player2_id} played each other in their last match"
                )
                return True

            return False

        finally:
            conn.close()

    @staticmethod
    def are_queue_types_compatible(type_a, type_b):
        """Check if two queue types can match together.
        ranked <-> ranked
        testing <-> testing
        limited <-> limited
        """
        return type_a == type_b

    @staticmethod
    def resolve_match_type(type_a, type_b):
        """Determine the match type when two players are matched.
        Players now only match within the same queue type.
        Note: 'testing' is the internal value for casual matches.
        """
        if type_a == "limited" or type_b == "limited":
            return "limited"
        if type_a == "points" or type_b == "points":
            return "points"
        if type_a == "rumble" or type_b == "rumble":
            return "rumble"
        if type_a == "precon" or type_b == "precon":
            return "precon"
        if type_a == "testing" or type_b == "testing":
            return "testing"
        if type_a == "unranked" or type_b == "unranked":
            return "unranked"
        if type_a == "dragonlord" or type_b == "dragonlord":
            return "dragonlord"
        return "ranked"

    def check_if_someone_is_lfg(
        self, ctx, queue_type="ranked", voice=DEFAULT_VOICE, voice_flexible=False, voice_hold=True,
        joiner_avatar=None, joiner_since=None, joiner_run_id=None,
    ):
        """Find a player in queue compatible with the given queue_type.
        All queue types use FIFO order (oldest first) with anti-rematch for ranked/limited.
        Casual (testing): No pairing restrictions, FIFO order (oldest first).
        Every queue only pairs players who share a voice choice they'd
        play (see cogs/lfg/voice.py). Among those, a partner
        that makes a voice match comes first. A no-voice match is never made for a
        voice-first, no-voice-OK player inside their voice hold: the joiner holds
        unless ``voice_hold`` is False (the hold sweep re-joining them).
        Ranked only: if either player turned on Skill matching, their ratings
        must be within a gap that widens the longer they wait
        (cogs/lfg/skill_match.py). ``joiner_avatar`` / ``joiner_since`` give
        the joiner's avatar and first join time for that check.
        Limited only: two players are never paired again while both are still
        on the same arena runs (same decks); ``joiner_run_id`` is the joiner's
        run (read from their active run when not given).
        Returns user_id if a valid match is found, None otherwise.
        """
        now = datetime.datetime.now()
        if queue_type == "limited" and not joiner_run_id:
            joiner_run_id = _active_limited_run_id(ctx.author.id)
        best_match = None
        best_key = None
        best_skill = None
        joiner_holding = voice_hold and holding_for_voice(voice, voice_flexible, now, now)
        from cogs.lfg.skill_match import build_gate

        skill_gate = build_gate(
            lfg_queue, ctx.author.id, queue_type, now,
            joiner_avatar=joiner_avatar, joiner_since=joiner_since,
        )

        # Casual (testing), rumble, limited, and omens (points) have no pairing restrictions
        # Dragonlord Only is a small pool, so rematches are allowed there too
        is_casual = queue_type in ("testing", "rumble", "limited", "points", "precon", "dragonlord")

        for user_id, user_data in lfg_queue.items():
            if user_id == ctx.author.id:
                continue

            # Check if this user has a compatible queue entry
            entry = user_data.get("queues", {}).get(queue_type)
            if not entry:
                continue

            timestamp = entry["timestamp"]
            timeframe = entry["timeframe"]

            # Check if still within timeframe
            if (now - timestamp).total_seconds() >= timeframe * 60:
                continue

            # Skip if either player has blocked the other
            if is_blocked_pair(ctx.author.id, user_id):
                logger.info(
                    f"Skipping {user_id} - block list conflict with {ctx.author.id}"
                )
                continue

            # Skip players an admin has banned from pairing (safety net if they
            # were already queued when the ban landed)
            if is_pairing_banned(user_id):
                logger.info(f"Skipping {user_id} - pairing ban")
                continue

            makes_voice_match = False
            # For a no-voice game, a partner who would also play voice is
            # picked last so they stay free for a voice game.
            spares_voice_player = True
            if queue_has_voice_choice(queue_type):
                their_flexible = entry_voice_flexible(entry)
                if not voice_preferences_compatible(
                    voice, entry.get("voice"), voice_flexible, their_flexible
                ):
                    continue
                makes_voice_match = resolve_match_voice(
                    voice, entry.get("voice"), voice_flexible, their_flexible
                )
                spares_voice_player = makes_voice_match or VOICE not in willing_voice_choices(
                    entry.get("voice"), their_flexible
                )
                if not makes_voice_match and (
                    joiner_holding
                    or holding_for_voice(entry.get("voice"), their_flexible, timestamp, now)
                ):
                    continue

            # Limited: no rematch while both players are still on the same runs
            if queue_type == "limited" and runs_already_paired(joiner_run_id, entry.get("run_id")):
                logger.info(
                    f"Skipping {user_id} - already played {ctx.author.id} in their current Limited runs"
                )
                continue

            # Precon ladder: same anti-rematch rule as ranked, on precon games
            if queue_type == "precon":
                from services.precon_service import played_last_game_together

                if played_last_game_together(ctx.author.id, user_id):
                    logger.info(
                        f"Skipping {user_id} - played {ctx.author.id} in their last precon game"
                    )
                    continue
            # Ranked/Limited: skip if they played each other in their last match
            elif not is_casual and self.check_last_match_opponent(ctx.author.id, user_id):
                logger.info(
                    f"Skipping {user_id} - played against {ctx.author.id} in last match"
                )
                continue

            skill = None
            if skill_gate is not None:
                ok, gap, allowed = skill_gate.check(user_id, entry)
                if not ok:
                    logger.info(
                        f"Skipping {user_id} - Skill matching: rating gap {gap} > {allowed} "
                        f"with {ctx.author.id}"
                    )
                    continue
                if gap is not None:
                    skill = (gap, allowed)

            # Voice matches first; for a no-voice game, no-voice-only partners
            # before ones who'd also play voice; then FIFO - oldest player
            key = (not makes_voice_match, not spares_voice_player, timestamp)
            if best_key is None or key < best_key:
                best_key = key
                best_match = user_id
                best_skill = skill

        if best_match is not None and best_skill is not None:
            logger.info(
                f"Skill matching pair {ctx.author.id} with {best_match}: "
                f"rating gap {best_skill[0]} (allowed {best_skill[1]})"
            )
        return best_match

    @staticmethod
    def _queue_entry_active(entry, now):
        """Whether a queue entry is still within its queue time."""
        if not entry:
            return False
        return (now - entry["timestamp"]).total_seconds() < entry["timeframe"] * 60

    def add_to_lfg_queue(
        self, ctx, timeframe, deck_url=None, queue_type="ranked", ladder_info=None, run_id=None,
        origin="discord", voice=DEFAULT_VOICE, avatar=None, alert_avatar=False, deck_avatar=None,
        voice_flexible=False, precon=None, queued_since=None, wait_since=None,
    ):
        queue_entry = {
            "timestamp": datetime.datetime.now(),
            "timeframe": int(timeframe),
            "deck_url": deck_url,
            "origin": origin,
            "voice": normalize_voice_preference(voice) or DEFAULT_VOICE,
        }
        if voice_flexible and queue_has_voice_choice(queue_type):
            queue_entry["voice_flexible"] = True
        if avatar:
            # Avatar mode: read from the deck at join; re-read when the match is made
            queue_entry["avatar"] = avatar
        if alert_avatar and deck_url:
            # Post in the avatar's channel when the match is made
            queue_entry["alert_avatar"] = True
            if deck_avatar:
                queue_entry["deck_avatar"] = deck_avatar
        if ladder_info:
            queue_entry["ladder_info"] = ladder_info
        if run_id is not None:
            queue_entry["run_id"] = run_id
        if precon:
            # Precon queue: "lavamancer" or "frostmage"
            queue_entry["precon"] = precon
        if queued_since:
            # Re-joined by a sweep: when they first joined (Skill matching widens from then)
            queue_entry["queued_since"] = queued_since
        if wait_since:
            # Re-joined by the bot: when their wait began (Admin > Queue Wait Times)
            queue_entry["wait_since"] = wait_since

        if ctx.author.id not in lfg_queue:
            lfg_queue[ctx.author.id] = {"queues": {}}
        lfg_queue[ctx.author.id]["queues"][queue_type] = queue_entry

    def pair_players(self, ctx):
        now = datetime.datetime.now()
        for user_id, user_data in lfg_queue.items():
            if user_id == ctx.author.id:
                continue
            # Skip if either player has blocked the other
            if is_blocked_pair(ctx.author.id, user_id):
                continue
            # Check if any queue entry is still valid
            for qt, entry in user_data.get("queues", {}).items():
                if (now - entry["timestamp"]).total_seconds() < entry["timeframe"] * 60:
                    matched_user_id = user_id
                    lfg_queue.pop(matched_user_id, None)
                    lfg_queue.pop(ctx.author.id, None)
                    mark_paired(matched_user_id, ctx.author.id)
                    logger.info(f"Pairing {matched_user_id} with {ctx.author.id}")
                    return matched_user_id
        return None

    def clean_expired_lfg(self):
        now = datetime.datetime.now()
        users_to_remove = []
        for user_id, user_data in lfg_queue.items():
            queues = user_data.get("queues", {})
            expired_types = [
                qt for qt, entry in queues.items()
                if (now - entry["timestamp"]).total_seconds() > entry["timeframe"] * 60
            ]
            for qt in expired_types:
                log_entry_ended(user_id, qt, queues.pop(qt), "expired", now)
            if not queues:
                users_to_remove.append(user_id)
        for user_id in users_to_remove:
            lfg_queue.pop(user_id)

    def clean_expired_processed_matches(self):
        """Remove processed match entries older than 1 hour to prevent memory growth"""
        now = datetime.datetime.now()
        expired = [
            match_key
            for match_key, timestamp in processed_matches.items()
            if (now - timestamp).total_seconds() > 3600  # 1 hour
        ]
        for match_key in expired:
            processed_matches.pop(match_key, None)
        if expired:
            logger.info(f"Cleaned up {len(expired)} old processed match entries")

    @commands.command()
    async def check_lfg(self, ctx):
        """Check if anyone is currently in the LFG queue."""
        async with lfg_queue_lock:
            self.clean_expired_lfg()
            queue_size = len(lfg_queue)

        if queue_size > 0:
            await ctx.send(f"{ctx.author.mention}, yes, someone is in the queue!")
        else:
            await ctx.send(f"{ctx.author.mention}, no one is currently in the queue.")

    @commands.command(aliases=["voiceonly"])
    async def voice_only(self, ctx, setting: str = None):
        """Stop (or start) the "want to play a no-voice game?" DMs.

        Usage: !voice_only (shows your setting), !voice_only on, !voice_only off
        """
        from cogs.lfg.voice_offer import VoiceOnlyToggleView, voice_only_text
        from repositories.voice_only_repo import is_voice_only, set_voice_only

        choice = (setting or "").strip().lower()
        if choice in ("on", "yes", "true"):
            current = await asyncio.to_thread(set_voice_only, ctx.author.id, True, "command")
        elif choice in ("off", "no", "false"):
            current = await asyncio.to_thread(set_voice_only, ctx.author.id, False, "command")
        elif choice:
            await ctx.send("Use `!voice_only on`, `!voice_only off`, or just `!voice_only` to see your setting.")
            return
        else:
            current = await asyncio.to_thread(is_voice_only, ctx.author.id)
        await ctx.send(voice_only_text(current), view=VoiceOnlyToggleView(ctx.author.id, current))

    @commands.command(aliases=["skillmatch"])
    async def skill_match(self, ctx, setting: str = None, start: str = None, top: str = None):
        """Opt in to skill-based matching in the Ranked and Casual queues (test).

        Usage: !skill_match (shows your setting), !skill_match on, !skill_match off,
        !skill_match range <start> <max> (e.g. !skill_match range 100 300)
        """
        from repositories.skill_match_repo import (
            everyone_queues,
            opted_out,
            set_skill_match,
            set_skill_match_range,
            skill_match_range,
            wants_skill_match,
        )

        choice = (setting or "").strip().lower()
        if choice in ("on", "yes", "true"):
            current = await asyncio.to_thread(set_skill_match, ctx.author.id, True, "command")
        elif choice in ("off", "no", "false"):
            current = await asyncio.to_thread(set_skill_match, ctx.author.id, False, "command")
        elif choice == "range":
            try:
                start_gap, max_gap = int(start), int(top)
            except (TypeError, ValueError):
                await ctx.send("Use `!skill_match range <start> <max>`, for example `!skill_match range 100 300`.")
                return
            await asyncio.to_thread(set_skill_match_range, ctx.author.id, start_gap, max_gap, "command")
            current = await asyncio.to_thread(wants_skill_match, ctx.author.id)
        elif choice:
            await ctx.send(
                "Use `!skill_match on`, `!skill_match off`, `!skill_match range <start> <max>`, "
                "or just `!skill_match` to see your setting."
            )
            return
        else:
            current = await asyncio.to_thread(wants_skill_match, ctx.author.id)
        rng = await asyncio.to_thread(skill_match_range, ctx.author.id)
        # On for everyone in some queues (admin switch) unless the player turned it off
        everyone = await asyncio.to_thread(everyone_queues)
        by_everyone = []
        if everyone and not current and not await asyncio.to_thread(opted_out, ctx.author.id):
            by_everyone = sorted(everyone)
        await ctx.send(skill_match_text(current, *rng, everyone=by_everyone))

    @commands.command(aliases=["tagme"])
    async def tag_me(self, ctx, setting: str = None):
        """Choose whether the match announcement pings you.

        Usage: !tag_me (shows your setting), !tag_me on, !tag_me off
        """
        from repositories.tag_me_repo import set_tag_me, wants_tag

        choice = (setting or "").strip().lower()
        if choice in ("on", "yes", "true"):
            current = await asyncio.to_thread(set_tag_me, ctx.author.id, True, "command")
        elif choice in ("off", "no", "false"):
            current = await asyncio.to_thread(set_tag_me, ctx.author.id, False, "command")
        elif choice:
            await ctx.send("Use `!tag_me on`, `!tag_me off`, or just `!tag_me` to see your setting.")
            return
        else:
            current = await asyncio.to_thread(wants_tag, ctx.author.id)
        await ctx.send(tag_me_text(current))

    @commands.command()
    async def challenge(self, ctx, opponent: discord.Member = None):
        """Challenge a specific player to a match

        Usage: !challenge @username
        A modal will open for you to optionally enter your deck URL.
        """
        if opponent is None:
            await ctx.send(
                "Please mention a user to challenge. Example: `!challenge @username`"
            )
            return

        if opponent.id == ctx.author.id:
            await ctx.send("You cannot challenge yourself!")
            return

        if opponent.bot:
            await ctx.send("You cannot challenge a bot!")
            return

        # Admin pairing bans: the challenger can't use the service, and a banned
        # opponent can't be pulled into a match either.
        ban = get_pairing_ban(ctx.author.id)
        if ban:
            await ctx.send(
                f"{ctx.author.mention}, {pairing_ban_message(ban)}", delete_after=60
            )
            return
        if is_pairing_banned(opponent.id):
            await ctx.send(
                f"{opponent.mention} is currently blocked from the pairing service and can't be challenged.",
                delete_after=30,
            )
            return
        # Player blocks apply to challenges too (either direction). Blocks are
        # private, so the message doesn't say who blocked whom.
        if is_blocked_pair(ctx.author.id, opponent.id):
            logger.info(f"Challenge {ctx.author.id} -> {opponent.id} refused - block list conflict")
            await ctx.send(
                f"{ctx.author.mention}, you can't challenge that player.",
                delete_after=30,
            )
            return

        # Direct challenges are ranked games, so brand-new players can't use them yet
        new_player_message = ranked_block_message(ctx.author.id)
        if new_player_message:
            await ctx.send(f"{ctx.author.mention}, {new_player_message}", delete_after=60)
            return
        if ranked_block_message(opponent.id):
            await ctx.send(
                f"{opponent.mention} is new and hasn't played their first "
                f"{MIN_GAMES_FOR_RANKED} games yet, so they can't be challenged to a ranked match. "
                "Play them in the Casual queue first.",
                delete_after=60,
            )
            return

        channel_id = config.LFG_CHANNEL_ID
        lfg_channel = self.bot.get_channel(channel_id)

        # Show modal to get challenger's deck URL
        modal = ChallengerDeckModal(
            challenger=ctx.author,
            opponent=opponent,
            lfg_channel=lfg_channel,
            bot=self.bot,
            guild_id=ctx.guild.id if ctx.guild else None,
        )

        # Create a temporary interaction to send the modal
        # Since this is a prefix command, we need to use a button to trigger the modal
        view = ChallengeInitView(modal)
        await ctx.send(
            f"Click below to enter your deck URL and send the challenge to {opponent.mention}:",
            view=view,
            delete_after=60,
        )

    @commands.command()
    async def issue_challenge(self, ctx, *args):
        """Issue a ladder challenge (Top 16 players or admins, once per day).

        Adds you to the ranked queue. The next person who matches with you will play
        for modified ELO stakes. Can be used in DMs with the bot.
        The challenge only counts against your daily limit when a match is found.
        Disabled during the first week of a new event.
        Pass ``no_voice`` to queue as a no-voice game; voice is the default.
        Pass a deck link to queue with that deck (required in Avatar-mode
        seasons, where the avatar is read from it). Arguments go in any order.

        Stakes:
        - If the non-Top 16 player WINS: 2x ELO gain
        - If the Top 16 player LOSES: 0.5x ELO loss
        - If ELO difference < 100: Normal stakes
        """
        # Delete command message (only works in guild channels)
        if ctx.guild:
            try:
                await ctx.message.delete()
            except Exception:
                pass

        user_id = ctx.author.id
        user_global = ctx.author.global_name or ctx.author.display_name

        voice = DEFAULT_VOICE
        deck_url = None
        for arg in args:
            if not arg:
                continue
            if "://" in arg or arg.lower().startswith(("www.", "sorcerytcg.com", "curiosa.io", "playsorceryonline.com", "playsorcery.online")):
                deck_url = clean_deck_url(arg.strip("<>"))
            else:
                voice = arg

        voice = normalize_voice_preference(voice)
        if voice is None:
            voice_help = "Use `!issue_challenge` for a voice game or `!issue_challenge no_voice` for no voice."
            try:
                await ctx.author.send(voice_help)
            except discord.Forbidden:
                if ctx.guild:
                    await ctx.send(f"{ctx.author.mention}, {voice_help}", delete_after=20)
            return

        # Admin pairing ban
        ban = get_pairing_ban(user_id)
        if ban:
            ban_text = pairing_ban_message(ban)
            try:
                await ctx.author.send(ban_text)
            except discord.Forbidden:
                if ctx.guild:
                    await ctx.send(f"{ctx.author.mention}, {ban_text}", delete_after=60)
            return

        # Check if challenges are disabled during the first week of an event
        from utils.database import get_active_event
        active_event = get_active_event()
        if active_event:
            event_start = active_event["start_date"]
            if datetime.datetime.now() - event_start < datetime.timedelta(days=7):
                days_left = 7 - (datetime.datetime.now() - event_start).days
                try:
                    await ctx.author.send(
                        f"Ladder challenges are disabled during the first week of a new event. "
                        f"Available in {days_left} day(s)!"
                    )
                except discord.Forbidden:
                    if ctx.guild:
                        await ctx.send(
                            f"{ctx.author.mention}, ladder challenges are disabled during the first week of a new event.",
                            delete_after=10,
                        )
                return

        # Resolve guild and member for permission checks (works in DMs too)
        guild_id = ctx.guild.id if ctx.guild else config.GUILD_ID
        guild_obj = ctx.guild or self.bot.get_guild(config.GUILD_ID)
        member = None
        if guild_obj:
            member = guild_obj.get_member(user_id)
            if member is None:
                try:
                    member = await guild_obj.fetch_member(user_id)
                except discord.NotFound:
                    pass

        # Check if user is an admin (admins can always issue challenges)
        is_admin = False
        if member:
            if member.guild_permissions.administrator:
                is_admin = True
            elif any(role.id == config.BOT_ADMIN_ROLE_ID for role in member.roles):
                is_admin = True

        # Check if user is in Top 16 overall (unless they're an admin)
        if not is_admin:
            top_16 = get_top_16_user_ids()
            if user_id not in top_16:
                try:
                    await ctx.author.send(
                        "Only Top 16 players can issue challenges! "
                        "Check `!event_leaderboard` to see the current rankings."
                    )
                except discord.Forbidden:
                    if ctx.guild:
                        await ctx.send(
                            f"{ctx.author.mention}, only Top 16 players can issue challenges!",
                            delete_after=10,
                        )
                return

        # Avatar-mode season: the challenger's deck sets the avatar they play
        join_avatar = None
        if needs_avatar("ranked"):
            join_avatar, deck_error = await check_join_deck(deck_url)
            if deck_error:
                usage = "Usage: `!issue_challenge <deck link>` (add `no_voice` for a no-voice game)."
                try:
                    await ctx.author.send(f"{deck_error}\n{usage}")
                except discord.Forbidden:
                    if ctx.guild:
                        await ctx.send(f"{ctx.author.mention}, {deck_error}\n{usage}", delete_after=30)
                return

        # Check if already used today (only counts matched challenges)
        if get_ladder_challenge_today(user_id):
            try:
                await ctx.author.send(
                    "You've already issued a ladder challenge today that was matched. Try again tomorrow!"
                )
            except discord.Forbidden:
                if ctx.guild:
                    await ctx.send(
                        f"{ctx.author.mention}, you've already issued a ladder challenge today!",
                        delete_after=10,
                    )
            return

        # Check if already in queue + attempt to match
        matched_user_id = None
        matched_user_deck_url = None
        matched_join_avatar = None
        match_type = None
        match_voice = False
        challenge_id = None
        ladder_info = None

        async with lfg_queue_lock:
            # Check if already in the ranked queue specifically
            user_queues = lfg_queue.get(user_id, {}).get("queues", {})
            if "ranked" in user_queues:
                try:
                    await ctx.author.send("You're already in the ranked queue!")
                except discord.Forbidden:
                    if ctx.guild:
                        await ctx.send(
                            f"{ctx.author.mention}, you're already in the ranked queue!",
                            delete_after=10,
                        )
                return

            # Create ladder_info with placeholder multipliers and no challenge_id yet
            # challenge_id will be set only when a match is found
            ladder_info = {
                "challenger_id": user_id,
                "challenge_id": None,
                "elo_multiplier_winner": 2.0,  # Non-Top16 winner gets 2x
                "elo_multiplier_loser": 0.5,  # Top16 loser gets 0.5x
                "guild_id": guild_id,
            }

            # Check for an existing match in the ranked queue
            self.clean_expired_lfg()
            matched_user_id = self.check_if_someone_is_lfg(ctx, "ranked", voice=voice)

            if matched_user_id:
                # Match found - NOW save the challenge to DB (counts against daily limit)
                challenge_id = save_ladder_challenge(user_id)
                ladder_info["challenge_id"] = challenge_id

                try:
                    # Get matched user info before removing from queue
                    matched_entry = lfg_queue.get(matched_user_id, {}).get("queues", {}).get("ranked", {})
                    matched_user_deck_url = matched_entry.get("deck_url")
                    matched_user_origin = matched_entry.get("origin", "discord")
                    matched_join_avatar = matched_entry.get("avatar")
                    matched_queue_type = "ranked"
                    match_voice = resolve_match_voice(
                        voice, matched_entry.get("voice"), False, entry_voice_flexible(matched_entry)
                    )

                    # Adjust ladder multipliers based on ELO difference
                    challenger_elo = get_user_event_elo(user_id)
                    opponent_elo = get_user_event_elo(matched_user_id)
                    elo_diff = abs(challenger_elo - opponent_elo)

                    if elo_diff < 100:
                        ladder_info["elo_multiplier_winner"] = 1.0
                        ladder_info["elo_multiplier_loser"] = 1.0
                        logger.info(
                            f"Ladder challenge match: ELO diff {elo_diff} < 100 - normal stakes"
                        )
                    else:
                        logger.info(
                            f"Ladder challenge match: ELO diff {elo_diff} >= 100 - special stakes (2x/0.5x)"
                        )

                    match_type = self.resolve_match_type("ranked", matched_queue_type)

                    # Remove both players from all queues
                    lfg_queue.pop(matched_user_id, None)
                    lfg_queue.pop(user_id, None)
                    mark_paired(matched_user_id, user_id)
                    matched_at = datetime.datetime.now()
                    log_entry_ended(matched_user_id, "ranked", matched_entry, "matched", matched_at)
                    log_queue_wait(user_id, "ranked", "discord", "matched", matched_at, matched_at)
                    if matched_user_origin == "sorcery_online":
                        matching_web_users[matched_user_id] = "ranked"
                    logger.info(
                        f"Lock acquired: Matching challenger {user_id} with {matched_user_id} (match_type={match_type})"
                    )
                except Exception as e:
                    # Rollback: delete the challenge so daily usage is not consumed
                    logger.error(
                        f"Error processing ladder challenge match for {user_id} vs {matched_user_id}: {e}",
                        exc_info=True,
                    )
                    delete_ladder_challenge(challenge_id)
                    matched_user_id = None
                    challenge_id = None
                    ladder_info["challenge_id"] = None
            else:
                # No match found - add to queue (does NOT count against daily limit)
                self.add_to_lfg_queue(
                    ctx,
                    timeframe=30,
                    deck_url=deck_url,
                    queue_type="ranked",
                    ladder_info=ladder_info,
                    voice=voice,
                    avatar=join_avatar,
                )

        # Ladder challenge picks one voice option: log it for the admin Queue Voice Choices tab
        from cogs.lfg.queue import log_queue_voice_choice

        log_queue_voice_choice(user_id, "ranked", "discord", voice, False)

        # Handle result outside the lock
        if matched_user_id:
            # Match found! Process the match
            try:
                if is_summit_player_number(matched_user_id):
                    # A website-only player queued through Play Sorcery Online
                    matched_user = website_player(matched_user_id)
                    if matched_user is None:
                        raise LookupError("Summit player number not found")
                else:
                    matched_user = await self.bot.fetch_user(matched_user_id)
            except Exception as e:
                logger.error(f"Failed to fetch matched user {matched_user_id}: {e}")
                matching_web_users.pop(matched_user_id, None)
                # Rollback: delete the challenge so daily usage is not consumed
                if challenge_id:
                    delete_ladder_challenge(challenge_id)
                try:
                    await ctx.author.send(
                        "Error: Could not find matched player. Your daily challenge was not consumed — try again!"
                    )
                except discord.Forbidden:
                    pass
                return

            lfg_channel = self.bot.get_channel(self.lfg_channel_id)
            matched_global = matched_user.global_name or matched_user.display_name

            match_start_time = datetime.datetime.now()

            # Save pairing
            if not guild_id:
                logger.error(
                    f"Cannot save pairing: guild_id is None for challenge by {user_id}"
                )
                matching_web_users.pop(matched_user_id, None)
                # Rollback: delete the challenge so daily usage is not consumed
                if challenge_id:
                    delete_ladder_challenge(challenge_id)
                return

            # Avatar-mode season: lock both avatars now and size stakes on them
            challenger_avatar = matched_avatar = None
            if is_avatar_mode():
                challenger_avatar = await lock_match_avatar(deck_url, join_avatar)
                matched_avatar = await lock_match_avatar(matched_user_deck_url, matched_join_avatar)
                try:
                    set_avatar_ladder_stakes(ladder_info, challenger_avatar, matched_user_id, matched_avatar)
                except Exception as e:
                    logger.error(f"Could not size avatar ladder stakes: {e}", exc_info=True)

            try:
                pairing_id = save_pairing(
                    guild_id=guild_id,
                    player1_id=user_id,
                    player2_id=matched_user_id,
                    player1_deck_url=deck_url,
                    player2_deck_url=matched_user_deck_url,
                    match_type=match_type or "ranked",
                    voice=match_voice,
                    player1_avatar=challenger_avatar,
                    player2_avatar=matched_avatar,
                )
                logger.info(
                    f"Saved pairing {pairing_id} in guild {guild_id}: "
                    f"{user_id} ({user_global}) vs {matched_user_id} ({matched_global})"
                )
            except Exception as e:
                logger.error(
                    f"Failed to save pairing for ladder challenge: {e}",
                    exc_info=True,
                )
                matching_web_users.pop(matched_user_id, None)
                # Rollback: delete the challenge so daily usage is not consumed
                if challenge_id:
                    delete_ladder_challenge(challenge_id)
                try:
                    await ctx.author.send(
                        "Error: Could not save match pairing. Your daily challenge was not consumed — try again!"
                    )
                except discord.Forbidden:
                    pass
                return

            provisioned_links = await provision_match_and_publish_results(
                guild_id,
                pairing_id,
                "ranked",
                [
                    {
                        "discord_user_id": user_id,
                        "display_name": user_global,
                        "deck_url": deck_url,
                        "origin": "discord",
                        "opponent_name": matched_global,
                    },
                    {
                        "discord_user_id": matched_user_id,
                        "display_name": matched_global,
                        "deck_url": matched_user_deck_url,
                        "origin": matched_user_origin,
                        "opponent_name": user_global,
                    },
                ],
                voice=match_voice,
            )

            # Randomly select which player gets the report buttons
            players = [
                (user_id, user_global, ctx.author, deck_url, True),
                (
                    matched_user_id,
                    matched_global,
                    matched_user,
                    matched_user_deck_url,
                    False,
                ),
            ]
            avatars = {user_id: challenger_avatar, matched_user_id: matched_avatar}
            reporter_player, other_player = pick_reporter(players)
            (
                reporter_id,
                reporter_global,
                reporter_user,
                reporter_deck_url,
                reporter_is_joiner,
            ) = reporter_player
            other_id, other_global, other_user, other_deck_url, other_is_joiner = (
                other_player
            )

            match_card_view = create_match_card_view(
                bot=self.bot,
                pairing_id=pairing_id,
                player1_id=reporter_id,
                player1_global=reporter_global,
                player2_id=other_id,
                player2_global=other_global,
                player1_deck_url=reporter_deck_url,
                player2_deck_url=other_deck_url,
                match_start_time=match_start_time,
                guild_id=guild_id,
                ladder_info=ladder_info,
                match_type=match_type,
            )

            delivery = await send_pairing_messages(
                self.bot,
                reporter=PairingPlayer(
                    reporter_id, reporter_global, reporter_user, reporter_deck_url,
                    avatar=avatars.get(reporter_id),
                ),
                other=PairingPlayer(
                    other_id, other_global, other_user, other_deck_url,
                    avatar=avatars.get(other_id),
                ),
                match_card_view=match_card_view,
                match_type=match_type,
                provisioned_links=provisioned_links,
                voice=match_voice,
            )

            await announce_pairing(
                lfg_channel,
                player_a=ctx.author,
                player_b=matched_user,
                match_type=match_type,
                note=ladder_stakes_note(
                    ladder_info["challenger_id"], matched_user_id, challenger_avatar, matched_avatar
                ),
                pairing_id=pairing_id,
            )

            if delivery.fell_back_for(user_id):
                logger.info(
                    f"Ladder challenger {user_id} was reached through the "
                    f"DM-disabled channel instead of DMs"
                )

            await self.update_lfg_status()

            logger.info(
                f"Ladder challenge by {user_global} (ID: {user_id}) immediately matched with {matched_global} (ID: {matched_user_id})"
            )
        else:
            # No match - user was added to queue, notify them
            # Challenge is NOT saved to DB yet - doesn't count against daily limit
            try:
                await ctx.author.send(
                    "You've been added to the ranked queue with ladder challenge stakes!\n"
                    "The next player to match with you will play for modified ELO:\n"
                    "**•** If they win: 2x ELO gain\n"
                    "**•** If you lose: 0.5x ELO loss\n"
                    "**•** If ELO difference < 100: Normal stakes\n\n"
                    "⏳ **Note:** This does not count as your daily challenge until a match is found. "
                    "If no one matches before the queue expires, you can use `!issue_challenge` again!\n"
                    "💡 **Tip:** You can use `!issue_challenge` in DMs with the bot anytime!"
                )
            except discord.Forbidden:
                if ctx.guild:
                    await ctx.send(
                        f"{ctx.author.mention}, you've joined the ranked queue with ladder challenge stakes!",
                        delete_after=10,
                    )

            # Update status
            await self.update_lfg_status()

            logger.info(
                f"Ladder challenge issued by {user_global} (ID: {user_id}) - added to ranked queue (not yet counted)"
            )

    @commands.command()
    async def lfg_help(self, ctx):
        """Get detailed help for the Looking For Game (LFG) system."""
        embed = discord.Embed(
            title="Looking For Game (LFG) System",
            description="Find matches, challenge players, and track your games!",
            color=discord.Color.blue(),
        )

        # Queue Commands
        embed.add_field(
            name="Queue Commands",
            value=(
                "`!check_lfg` - See if anyone is currently in queue\n"
                "**When to use:** Before joining, to see if someone is already waiting.\n\n"
                "`!voice_only on` / `!voice_only off` or `/voice-only` - Voice-only players never get "
                "\"want to play a no-voice game?\" DMs\n\n"
                "`!tag_me on` / `!tag_me off` or `/tag-me` - Choose whether the match "
                "announcement in the LFG channel pings you (on by default)\n\n"
                "`!skill_match on` / `!skill_match off` or `/skill-match` - Test skill-based "
                "matching in Ranked and Casual: only get paired with players near your rating (off by default)\n\n"
                "**Tip:** Use the **Join Queue** button in the LFG channel to enter your deck URL and join the matchmaking queue!"
            ),
            inline=False,
        )

        # Challenge System
        embed.add_field(
            name="Challenge System",
            value=(
                "`!challenge @user` - Challenge a specific player to a match\n"
                "**When to use:** When you want to play against a specific person "
                "instead of being matched randomly. They have 5 minutes to accept.\n\n"
                "`!issue_challenge [no_voice]` or `/issue-challenge` - Issue a ladder challenge (Top 16 or admins); voice unless you say `no_voice`\n"
                "**When to use:** Top 16 players or admins can issue once per day (disabled first week of event). "
                "Adds you to the ranked queue - the next player to match with you plays for special stakes. "
                "Non-Top 16 wins = 2x ELO gain, Top 16 loses = 0.5x ELO loss (normal stakes if ELO diff < 100)."
            ),
            inline=False,
        )

        # Admin Commands
        embed.add_field(
            name="Admin Commands",
            value="`!admin_help` - View all admin commands (requires admin permissions)",
            inline=False,
        )

        # Tips
        embed.add_field(
            name="Tips",
            value=(
                "\u2022 Queue time: 5-240 minutes\n"
                "\u2022 Challenges expire after 5 minutes\n"
                "\u2022 Enable DMs to receive match reports"
            ),
            inline=False,
        )

        embed.set_footer(text="Use !help for more commands")

        await ctx.send(embed=embed)

    @commands.command()
    @is_bot_admin()
    async def admin_help(self, ctx):
        """Get detailed help for admin commands (requires administrator, Bot Admin, or Judge role)."""
        embed = discord.Embed(
            title="Admin Commands",
            description="Administrative commands for managing ELO, matches, players, and the server.",
            color=discord.Color.orange(),
        )

        # Match Reporting
        embed.add_field(
            name="Match Reporting",
            value=(
                "`!admin_report @winner @loser` - Manually report a match result (Avatar mode: `/admin-report`)\n"
                "`!admin_challenge_report @winner @loser @top16_player` - Report a ladder challenge match (`@top16_player` = the Top 16 challenger)\n"
                "`!top_cut_report @winner @loser` - Report top cut match (lifetime ELO only)\n"
                "`!reset_challenge @user` - Reset a player's daily ladder challenge\n"
                "`!admin_reset_pairings @user` - Reset active pairings & pending reports (fixes 'table locked' errors)"
            ),
            inline=False,
        )

        # ELO Management
        embed.add_field(
            name="ELO Management",
            value=(
                "`!spot_elo_reset @user [elo] [avatar]` - Set a player's ELO to a custom value (0-5000; Avatar mode needs the avatar)"
            ),
            inline=False,
        )

        # Match Correction & Removal
        embed.add_field(
            name="Match Correction & Removal",
            value=(
                "`!correct_match <match_id>` - Flip winner/loser & recalculate ELO (recommended for wrong reports)\n"
                "`!remove_match <match_id>` - Remove a match & revert ELO changes"
            ),
            inline=False,
        )

        # Player Removal
        embed.add_field(
            name="Timeouts (Summit games)",
            value=(
                "`!ban @user` - Time a player out from Summit games (opens a form: 24h/48h/72h/1 week/lifetime/custom + reasoning; DMs them)\n"
                "`!unban @user` - Lift a timeout early (DMs them)\n"
                "`!bans` - List active timeouts"
            ),
            inline=False,
        )

        embed.add_field(
            name="Player Removal",
            value=(
                "`!remove_player @user` - Remove a player & revert ALL their match ELO changes\n"
                "**Warning:** This affects all opponents' ELO as well!"
            ),
            inline=False,
        )

        # Limited Management
        embed.add_field(
            name="Limited Management",
            value=(
                "`!admin_start_run @player <deck_url>` - Start a limited arena run for a player\n"
                "`!admin_end_run @player` - End a player's active run (no ELO penalty)\n"
                "`!admin_limited_report @winner @loser` - Report a limited match result\n"
                "`!correct_limited_match <match_id>` - Flip winner/loser & recalculate limited ELO\n"
                "`!remove_limited_match <match_id>` - Remove a limited match & revert ELO\n"
                "`!spot_limited_elo @user <elo>` - Set a player's limited ELO\n"
                "`!start_limited_season <name>` - Archive limited data, reset limited ELO & start a new limited season\n"
                "`!end_limited_season` - End & archive the active limited season without starting a new one\n"
                "`!rename_limited_season <new name>` - Change the running limited season's name\n"
                "`!reset_limited_elo` - **DANGER:** Reset ALL limited data"
            ),
            inline=False,
        )

        embed.add_field(
            name="Precon Ladder (Lavamancer vs Frostmage)",
            value=(
                "Easier: Admin page > Precon Ladder does all of this\n"
                "`!start_precon_season <name>` - Start an LM/FM ladder (Glicko-2)\n"
                "`!precon_queue on|off` - Switch the precon queue (shows only while a ladder runs)\n"
                "`!end_precon_season` - End the ladder early & post final standings\n"
                "`!admin_precon_report @winner LM|FM @loser LM|FM` - Report a precon game by hand\n"
                "`!remove_precon_match <precon match id>` - Remove a precon game & re-rate the ladder\n"
                "`!precon [@player]` - Ladder top 10 and a player's standing (anyone can use it)"
            ),
            inline=False,
        )

        # Event Management
        embed.add_field(
            name="Event Management",
            value=(
                "`!start_event [player|avatar] <event_name> [<t:unix:F>]` - Start a new event/season (mode is locked once started; the timestamp ends it automatically)\n"
                "`!set_event_end <t:unix:F>|clear` - Set, change or clear the season's automatic end\n"
                "`!end_event` - End the current event\n"
                "`!event_status` - View current event status\n"
                "`!recalculate_event_elo` - Recalculate all event ELO from match records\n"
                "`!refresh_leaderboard` - Force-refresh the leaderboard message\n"
                "`!reset_elo` - **DANGER:** Reset ALL ELO ratings and match history"
            ),
            inline=False,
        )

        # Activity Monitoring
        embed.add_field(
            name="Activity Monitoring",
            value=(
                "`!game_activity [hours]`\n"
                "View game statistics for the last X hours (default 24, max 8760)."
            ),
            inline=False,
        )

        # Community Management
        embed.add_field(
            name="Community Management",
            value=(
                "`!add_discord Name | invite_url | location | description`\n"
                "`!add_youtube Name | channel_id | channel_url`\n"
                "`!add_website Name | url | description`\n"
                "`!remove_community discord|youtube|website <id>`\n"
                "`!list_community` - List all community entries with IDs\n"
                "`!sort_avatar_chats` - Preview grouping avatar chats by set (add `go` to apply)"
            ),
            inline=False,
        )

        # Streaming
        embed.add_field(
            name="Streaming",
            value=(
                "`!refresh_streamers` - Manually refresh the streamers list\n"
                "`!debug_activities` - Show all members with any activity\n"
                "`!debug_voice` - Show members in voice channels"
            ),
            inline=False,
        )

        # Purchase Tracking
        embed.add_field(
            name="Purchase Tracking",
            value=(
                "`!purchase_history [@user] [limit]` - View purchase history\n"
                "`!purchase_stats` - View purchase statistics\n"
                "`!test_purchase_log` - Log a test purchase"
            ),
            inline=False,
        )

        # Feature Pilots
        embed.add_field(
            name="Feature Pilots",
            value=(
                "`!pilot_on <name>` - Enable a feature pilot\n"
                "`!pilot_off <name>` - Disable a feature pilot\n"
                "`!pilots` - List all pilots and their status"
            ),
            inline=False,
        )

        # Utility
        embed.add_field(
            name="Utility",
            value=(
                "`!giveaway [hours]` - Pick a random winner from recent posters (default 24h)\n"
                "`!giveaway <message link or ID> [emoji]` (or `/giveaway`) - Pick a random winner from a message's reactions"
            ),
            inline=False,
        )

        embed.set_footer(
            text="All admin commands require admin permissions, Bot Admin role, or Judge role"
        )

        await ctx.send(embed=embed)

    @admin_help.error
    async def admin_help_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need administrator permissions to use this command.")
        else:
            logger.error(f"admin_help error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    @is_bot_admin()
    async def reset_elo(self, ctx):
        """Admin command to reset all ELO ratings and match history"""
        import sqlite3

        try:
            # Capture state before reset for audit log
            _audit_conn = sqlite3.connect("elo.db")
            _audit_cur = _audit_conn.cursor()
            _audit_cur.execute("SELECT COUNT(*) FROM overall_standings")
            _total_players = _audit_cur.fetchone()[0]
            _audit_conn.close()
            _audit_conn2 = sqlite3.connect("match_records.db")
            _audit_cur2 = _audit_conn2.cursor()
            _audit_cur2.execute(f"SELECT COUNT(*) FROM {live_matches()}")
            _total_matches = _audit_cur2.fetchone()[0]
            _audit_conn2.close()

            # Drop and recreate elo.db
            conn_elo = sqlite3.connect("elo.db")
            cur_elo = conn_elo.cursor()

            # Drop the table
            cur_elo.execute("DROP TABLE IF EXISTS overall_standings")

            # Recreate the table
            cur_elo.execute("""CREATE TABLE overall_standings
                               (user_id INTEGER PRIMARY KEY,
                                user_display_name TEXT,
                                elo INTEGER DEFAULT 1500
                               )""")

            conn_elo.commit()
            conn_elo.close()

            # Drop and recreate match_records.db
            conn_matches = sqlite3.connect("match_records.db")
            cur_matches = conn_matches.cursor()

            # Drop and recreate match_records table
            cur_matches.execute("DROP TABLE IF EXISTS match_records")
            cur_matches.execute("DROP TABLE IF EXISTS season_match_records")
            cur_matches.execute("""CREATE TABLE match_records
                                   (reporter_id INTEGER,
                                    winner_id INTEGER,
                                    winner_display_name TEXT,
                                    losser_id INTEGER,
                                    losser_display_name TEXT,
                                    did_win BOOLEAN,
                                    timestamp TEXT,
                                    first_player TEXT,
                                    match_time INTEGER,
                                    curiosa_url TEXT,
                                    match_comment TEXT,
                                    json_deck_data TEXT
                                   )""")

            conn_matches.commit()
            conn_matches.close()

            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "reset_elo",
                previous_state={
                    "total_players": _total_players,
                    "total_matches": _total_matches,
                },
                new_state={"result": "all data wiped"},
                details=f"Full database reset: {_total_players} players, {_total_matches} matches deleted",
            )

            success_embed = discord.Embed(
                title="Database Reset Complete",
                description="All databases have been dropped and recreated:\n\u2022 ELO database reset\n\u2022 Match records cleared\n\nAll tables are ready to use.",
                color=discord.Color.green(),
            )
            await ctx.send(embed=success_embed)
            logger.info(
                f"Database reset completed by {ctx.author} (ID: {ctx.author.id})"
            )

        except Exception as e:
            error_embed = discord.Embed(
                title="Database Reset Failed",
                description=f"An error occurred: {str(e)}",
                color=discord.Color.red(),
            )
            await ctx.send(embed=error_embed)
            logger.error(f"Database reset failed: {e}")

    @reset_elo.error
    async def reset_elo_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need administrator permissions to use this command.")
        else:
            logger.error(f"reset_elo error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    @is_bot_admin()
    async def admin_report(
        self, ctx, winner: discord.Member = None, loser: discord.Member = None
    ):
        """Admin command to manually report a match result. Usage: !admin_report @winner @loser

        Avatar-mode seasons need both avatars: use /admin-report, which asks for them.
        """
        if is_avatar_mode():
            await ctx.send(
                "This season rates each avatar separately, so admin reports need both avatars. "
                "Use `/admin-report` (it asks for the avatars)."
            )
            return
        await self.report_match_as_admin(ctx, winner, loser)

    async def report_match_as_admin(
        self, ctx, winner, loser, winner_avatar=None, loser_avatar=None
    ):
        """Record an admin-reported match (shared by !admin_report and /admin-report)."""

        # Validate arguments
        if winner is None or loser is None:
            await ctx.send(
                "Please mention both players. Usage: `!admin_report @winner @loser`"
            )
            return

        if winner.id == loser.id:
            await ctx.send("Winner and loser cannot be the same player!")
            return

        if winner.bot or loser.bot:
            await ctx.send("Cannot report matches for bots!")
            return

        try:
            # Get display names with fallback
            winner_name = winner.global_name or winner.display_name
            loser_name = loser.global_name or loser.display_name

            match_id, _, _, _, _, event_active = await record_match(
                reporter_id=ctx.author.id,
                winner_id=winner.id,
                winner_global=winner_name,
                loser_id=loser.id,
                loser_global=loser_name,
                first_player="n",
                match_time=0,
                match_comment="Match reported by admin",
                winner_deck_url=None,
                loser_deck_url=None,
                winner_went_first=None,
                loser_went_first=None,
                winner_avatar=winner_avatar,
                loser_avatar=loser_avatar,
            )

            # Update leaderboard
            await self.update_leaderboard()

            # Check for milestone and send announcement if needed
            await send_milestone_announcement(self.bot, winner.id, loser.id, match_id)

            # Get new ELOs for both players
            winner_elo = get_user_elo(winner.id)
            winner_event_elo = get_user_event_elo(winner.id)
            loser_elo = get_user_elo(loser.id)
            loser_event_elo = get_user_event_elo(loser.id)

            # Send confirmation
            elo_status = (
                "ELO updated" if event_active else "ELO not affected (no active event)"
            )
            description = (
                f"**Match ID:** #{match_id}\n"
                f"**Winner:** {winner.mention} ({winner_name}){_avatar_suffix(winner_avatar)}\n"
                f"**Loser:** {loser.mention} ({loser_name}){_avatar_suffix(loser_avatar)}\n"
                f"**Status:** {elo_status}"
            )
            if event_active:
                description += _new_ranks_text(
                    winner.id, winner_name, winner_avatar, winner_event_elo,
                    loser.id, loser_name, loser_avatar, loser_event_elo,
                )
            success_embed = discord.Embed(
                title="Match Reported",
                description=description,
                color=discord.Color.green(),
            )
            success_embed.set_footer(text=f"Reported by {ctx.author.display_name}")
            await ctx.send(embed=success_embed)

            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "admin_report",
                target_id=winner.id,
                target_name=winner_name,
                previous_state={"winner_id": winner.id, "loser_id": loser.id},
                new_state={
                    "match_id": match_id, "elo_status": elo_status,
                    "winner_avatar": winner_avatar, "loser_avatar": loser_avatar,
                },
                details=f"Admin reported match #{match_id}: {winner_name} beat {loser_name}",
            )

            logger.info(
                f"Admin {ctx.author} (ID: {ctx.author.id}) reported match: {winner_name} beat {loser_name}"
            )

        except Exception as e:
            error_embed = discord.Embed(
                title="Match Report Failed",
                description=f"An error occurred: {str(e)}",
                color=discord.Color.red(),
            )
            await ctx.send(embed=error_embed)
            logger.error(f"Admin match report failed: {e}")

    @admin_report.error
    async def admin_report_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need administrator permissions to use this command.")
        else:
            logger.error(f"admin_report error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    @is_bot_admin()
    async def top_cut_report(
        self, ctx, winner: discord.Member = None, loser: discord.Member = None
    ):
        """Admin command to report a top cut match. Only affects lifetime ELO. Usage: !top_cut_report @winner @loser"""

        # Validate arguments
        if winner is None or loser is None:
            await ctx.send(
                "Please mention both players. Usage: `!top_cut_report @winner @loser`"
            )
            return

        if winner.id == loser.id:
            await ctx.send("Winner and loser cannot be the same player!")
            return

        if winner.bot or loser.bot:
            await ctx.send("Cannot report matches for bots!")
            return

        try:
            # Get display names with fallback
            winner_name = winner.global_name or winner.display_name
            loser_name = loser.global_name or loser.display_name

            # Record the match (match_type="testing" skips event ELO; lifetime handled below)
            match_id, _, _, _, _, _ = await record_match(
                reporter_id=ctx.author.id,
                winner_id=winner.id,
                winner_global=winner_name,
                loser_id=loser.id,
                loser_global=loser_name,
                first_player="n",
                match_time=0,
                match_comment="Top cut match reported by admin",
                winner_deck_url=None,
                loser_deck_url=None,
                winner_went_first=None,
                loser_went_first=None,
                match_type="testing",
            )

            # Update only lifetime ELO for both players
            new_winner_elo, winner_change, new_loser_elo, loser_change = rate_top_cut_lifetime(
                match_id, winner.id, winner_name, loser.id, loser_name
            )

            # Update leaderboard
            await self.update_leaderboard()

            # Get event ELOs (unchanged) for display; provisional Glicko-2
            # ratings and changes made while provisional aren't shown
            winner_event_elo = provisional.season_rating_text(winner.id, get_user_event_elo(winner.id))
            loser_event_elo = provisional.season_rating_text(loser.id, get_user_event_elo(loser.id))
            life_games = (
                provisional.lifetime_games([winner.id, loser.id])
                if provisional.lifetime_is_glicko2() else {}
            )
            winner_lifetime = _lifetime_result_text(new_winner_elo, winner_change, life_games.get(winner.id))
            loser_lifetime = _lifetime_result_text(new_loser_elo, loser_change, life_games.get(loser.id))

            description = (
                f"**Match ID:** #{match_id}\n"
                f"**Winner:** {winner.mention} ({winner_name})\n"
                f"**Loser:** {loser.mention} ({loser_name})\n"
                f"**Type:** Top Cut (lifetime ELO only)\n\n"
                f"**Updated Ranks:**\n"
                f"{winner_name}: {winner_lifetime} / **{winner_event_elo}** event (unchanged)\n"
                f"{loser_name}: {loser_lifetime} / **{loser_event_elo}** event (unchanged)"
            )
            success_embed = discord.Embed(
                title="Top Cut Match Reported",
                description=description,
                color=discord.Color.gold(),
            )
            success_embed.set_footer(text=f"Reported by {ctx.author.display_name}")
            await ctx.send(embed=success_embed)

            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "top_cut_report",
                target_id=winner.id,
                target_name=winner_name,
                previous_state={"winner_id": winner.id, "loser_id": loser.id},
                new_state={"match_id": match_id, "lifetime_only": True},
                details=f"Top cut match #{match_id}: {winner_name} beat {loser_name} (lifetime ELO only)",
            )

            logger.info(
                f"Admin {ctx.author} reported top cut match: {winner_name} beat {loser_name} (lifetime only)"
            )

        except Exception as e:
            error_embed = discord.Embed(
                title="Top Cut Report Failed",
                description=f"An error occurred: {str(e)}",
                color=discord.Color.red(),
            )
            await ctx.send(embed=error_embed)
            logger.error(f"Top cut report failed: {e}")

    @top_cut_report.error
    async def top_cut_report_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need administrator permissions to use this command.")
        else:
            logger.error(f"top_cut_report error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    async def admin_limited_report(
        self, ctx, winner: discord.Member = None, loser: discord.Member = None
    ):
        """Admin command to manually report a limited match result. Usage: !admin_limited_report @winner @loser"""
        DRAFT_SORCERY_USER_ID = 247563860746305536

        # Permission check: bot admins OR the Draft Sorcery user
        is_admin = False
        if ctx.author.id == DRAFT_SORCERY_USER_ID:
            is_admin = True
        elif ctx.author.guild_permissions.administrator:
            is_admin = True
        elif any(role.id == config.BOT_ADMIN_ROLE_ID for role in ctx.author.roles):
            is_admin = True
        elif any(role.id == config.JUDGE_ROLE_ID for role in ctx.author.roles):
            is_admin = True

        if not is_admin:
            await ctx.send("You don't have permission to use this command.")
            return

        # Validate arguments
        if winner is None or loser is None:
            await ctx.send(
                "Please mention both players. Usage: `!admin_limited_report @winner @loser`"
            )
            return

        if winner.id == loser.id:
            await ctx.send("Winner and loser cannot be the same player!")
            return

        if winner.bot or loser.bot:
            await ctx.send("Cannot report matches for bots!")
            return

        try:
            winner_name = winner.global_name or winner.display_name
            loser_name = loser.global_name or loser.display_name

            # Verify both players have active arena runs
            winner_run = get_active_arena_run(winner.id)
            loser_run = get_active_arena_run(loser.id)

            if not winner_run:
                await ctx.send(f"{winner.mention} ({winner_name}) does not have an active limited arena run.")
                return
            if not loser_run:
                await ctx.send(f"{loser.mention} ({loser_name}) does not have an active limited arena run.")
                return

            # Report the limited match
            match_id, winner_run_complete, loser_run_complete, winner_elo_change, loser_elo_change = limited_winner_report(
                reporter_id=ctx.author.id,
                winner_id=winner.id,
                winner_display_name=winner_name,
                loser_id=loser.id,
                loser_display_name=loser_name,
                first_player="n",
                match_time=0,
                curiosa_url_winner=winner_run["deck_url"],
                curiosa_url_loser=loser_run["deck_url"],
                match_comment="Admin reported limited match",
                winner_went_first="n",
                loser_went_first="n",
                winner_run_id=winner_run["run_id"],
                loser_run_id=loser_run["run_id"],
            )

            # Get updated ELOs and run info
            winner_elo = get_limited_elo(winner.id)
            loser_elo = get_limited_elo(loser.id)
            winner_run_summary = get_run_summary(winner_run["run_id"])
            loser_run_summary = get_run_summary(loser_run["run_id"])

            # Build confirmation embed
            description = (
                f"**Match ID:** #{match_id}\n"
                f"**Winner:** {winner.mention} ({winner_name})\n"
                f"**Loser:** {loser.mention} ({loser_name})\n\n"
                f"**Limited ELO:**\n"
                f"{winner_name}: **{winner_elo}**\n"
                f"{loser_name}: **{loser_elo}**\n\n"
                f"**{winner_name}'s Run:** {'Completed!' if winner_run_complete else 'Still active'}\n"
                f"**{loser_name}'s Run:** {'Completed!' if loser_run_complete else 'Still active'}"
            )

            success_embed = discord.Embed(
                title="Limited Match Reported",
                description=description,
                color=discord.Color.green(),
            )
            success_embed.set_footer(text=f"Reported by {ctx.author.display_name}")
            await ctx.send(embed=success_embed)

            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "admin_limited_report",
                target_id=winner.id,
                target_name=winner_name,
                previous_state={"winner_id": winner.id, "loser_id": loser.id},
                new_state={"match_id": match_id, "winner_run_complete": winner_run_complete, "loser_run_complete": loser_run_complete},
                details=f"Admin reported limited match #{match_id}: {winner_name} beat {loser_name}",
            )

            logger.info(
                f"Admin {ctx.author} (ID: {ctx.author.id}) reported limited match: {winner_name} beat {loser_name}"
            )

            await self.update_limited_leaderboard()

        except Exception as e:
            error_embed = discord.Embed(
                title="Limited Match Report Failed",
                description=f"An error occurred: {str(e)}",
                color=discord.Color.red(),
            )
            await ctx.send(embed=error_embed)
            logger.error(f"Admin limited match report failed: {e}")

    @admin_limited_report.error
    async def admin_limited_report_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You don't have permission to use this command.")
        else:
            logger.error(f"admin_limited_report error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    async def admin_limited_elo_report(
        self, ctx, winner: discord.Member = None, loser: discord.Member = None
    ):
        """Admin command to report a limited match that only affects ELO (no arena runs). Usage: !admin_limited_elo_report @winner @loser"""
        DRAFT_SORCERY_USER_ID = 247563860746305536

        # Permission check: bot admins, judges, or Draft Sorcery user
        is_admin = False
        if ctx.author.id == DRAFT_SORCERY_USER_ID:
            is_admin = True
        elif ctx.author.guild_permissions.administrator:
            is_admin = True
        elif any(role.id == config.BOT_ADMIN_ROLE_ID for role in ctx.author.roles):
            is_admin = True
        elif any(role.id == config.JUDGE_ROLE_ID for role in ctx.author.roles):
            is_admin = True

        if not is_admin:
            await ctx.send("You don't have permission to use this command.")
            return

        if winner is None or loser is None:
            await ctx.send(
                "Please mention both players. Usage: `!admin_limited_elo_report @winner @loser`"
            )
            return

        if winner.id == loser.id:
            await ctx.send("Winner and loser cannot be the same player!")
            return

        if winner.bot or loser.bot:
            await ctx.send("Cannot report matches for bots!")
            return

        try:
            winner_name = winner.global_name or winner.display_name
            loser_name = loser.global_name or loser.display_name

            match_id, winner_new_elo, loser_new_elo = limited_elo_only_report(
                reporter_id=ctx.author.id,
                winner_id=winner.id,
                winner_display_name=winner_name,
                loser_id=loser.id,
                loser_display_name=loser_name,
                match_comment="Admin limited ELO-only report",
            )

            description = (
                f"**Match ID:** #{match_id}\n"
                f"**Winner:** {winner.mention} ({winner_name})\n"
                f"**Loser:** {loser.mention} ({loser_name})\n\n"
                f"**Limited ELO:**\n"
                f"{winner_name}: **{winner_new_elo}**\n"
                f"{loser_name}: **{loser_new_elo}**\n\n"
                f"*This match does not affect arena runs.*"
            )

            success_embed = discord.Embed(
                title="Limited Match Reported (ELO Only)",
                description=description,
                color=discord.Color.green(),
            )
            success_embed.set_footer(text=f"Reported by {ctx.author.display_name}")
            await ctx.send(embed=success_embed)

            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "admin_limited_elo_report",
                target_id=winner.id,
                target_name=winner_name,
                previous_state={"winner_id": winner.id, "loser_id": loser.id},
                new_state={"match_id": match_id},
                details=f"Admin limited ELO-only match #{match_id}: {winner_name} beat {loser_name}",
            )

            logger.info(
                f"Admin {ctx.author} (ID: {ctx.author.id}) reported limited ELO-only match: {winner_name} beat {loser_name}"
            )

            await self.update_limited_leaderboard()

        except Exception as e:
            error_embed = discord.Embed(
                title="Limited Match Report Failed",
                description=f"An error occurred: {str(e)}",
                color=discord.Color.red(),
            )
            await ctx.send(embed=error_embed)
            logger.error(f"Admin limited ELO-only report failed: {e}")

    @admin_limited_elo_report.error
    async def admin_limited_elo_report_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You don't have permission to use this command.")
        else:
            logger.error(f"admin_limited_elo_report error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    async def limited_report(self, ctx, opponent: discord.Member = None):
        """Report a limited match result. Usage: !limited_report @opponent"""
        if opponent is None:
            await ctx.send(
                "Please mention your opponent. Usage: `!limited_report @opponent`"
            )
            return

        if opponent.id == ctx.author.id:
            await ctx.send("You can't report a match against yourself!")
            return

        if opponent.bot:
            await ctx.send("You can't report a match against a bot!")
            return

        reporter_global = ctx.author.global_name or ctx.author.display_name
        opponent_global = opponent.global_name or opponent.display_name

        view = LimitedReportView(
            bot=self.bot,
            reporter_id=ctx.author.id,
            reporter_global=reporter_global,
            opponent_id=opponent.id,
            opponent_global=opponent_global,
            opponent_user=opponent,
            guild_id=ctx.guild.id if ctx.guild else None,
        )

        report_msg = (
            f"**Limited Match Report**\n"
            f"You vs **{opponent_global}**\n\n"
            f"Please select who went first and who won, then click Submit."
        )

        try:
            await ctx.author.send(report_msg, view=view)
            await ctx.send(f"Check your DMs to report your limited match against **{opponent_global}**!")
        except discord.Forbidden:
            await ctx.send(
                f"{ctx.author.mention} I couldn't send you a DM. Please enable DMs from server members and try again."
            )

    @limited_report.error
    async def limited_report_error(self, ctx, error):
        logger.error(f"limited_report error: {error}")
        await ctx.send(f"An error occurred: {error}")

    @commands.command()
    @is_bot_admin()
    async def admin_challenge_report(
        self, ctx, winner: discord.Member = None, loser: discord.Member = None, top16_player: discord.Member = None
    ):
        """Admin command to manually report a ladder challenge result. Usage: !admin_challenge_report @winner @loser @top16_player

        Avatar-mode seasons need both avatars: use /admin-challenge-report.
        """
        if is_avatar_mode():
            await ctx.send(
                "This season rates each avatar separately, so admin reports need both avatars. "
                "Use `/admin-challenge-report` (it asks for the avatars)."
            )
            return
        await self.report_challenge_as_admin(ctx, winner, loser, top16_player)

    async def report_challenge_as_admin(
        self, ctx, winner, loser, top16_player, winner_avatar=None, loser_avatar=None
    ):
        """Record an admin-reported ladder challenge (prefix and slash versions)."""

        # Validate arguments
        if winner is None or loser is None or top16_player is None:
            await ctx.send(
                "Please mention all three players. Usage: `!admin_challenge_report @winner @loser @top16_player`\n"
                "`@top16_player` is the **Top 16 player** who issued the `!issue_challenge` (NOT the non-Top16 challenger)."
            )
            return

        if winner.id == loser.id:
            await ctx.send("Winner and loser cannot be the same player!")
            return

        if winner.bot or loser.bot:
            await ctx.send("Cannot report matches for bots!")
            return

        if top16_player.id != winner.id and top16_player.id != loser.id:
            await ctx.send("The Top 16 player must be either the winner or the loser!")
            return

        try:
            winner_name = winner.global_name or winner.display_name
            loser_name = loser.global_name or loser.display_name

            # Check ELO difference to determine multipliers (the two avatars' entries in Avatar mode)
            avatars = {winner.id: winner_avatar, loser.id: loser_avatar}
            challenger_elo = ladder_elo(top16_player.id, avatars.get(top16_player.id))
            opponent_id = loser.id if top16_player.id == winner.id else winner.id
            opponent_elo = ladder_elo(opponent_id, avatars.get(opponent_id))
            elo_diff = abs(challenger_elo - opponent_elo)

            if elo_diff < 100:
                elo_multiplier_winner = 1.0
                elo_multiplier_loser = 1.0
                stakes_label = "Normal stakes (ELO diff < 100)"
            else:
                elo_multiplier_winner = 2.0
                elo_multiplier_loser = 0.5
                stakes_label = f"Special stakes (ELO diff {elo_diff} >= 100)"
            if any(
                provisional.entry_provisional(uid, avatars.get(uid) if is_avatar_mode() else None)
                for uid in (top16_player.id, opponent_id)
            ):
                # A provisional rating isn't shown, so neither is the gap to it
                stakes_label = stakes_label.split(" (")[0]

            guild_id = ctx.guild.id if ctx.guild else None

            ladder_info = {
                "challenger_id": top16_player.id,
                "challenge_id": None,  # No DB challenge record for admin reports
                "elo_multiplier_winner": elo_multiplier_winner,
                "elo_multiplier_loser": elo_multiplier_loser,
                "guild_id": guild_id,
            }

            # Determine ELO multipliers (non-Top16 wins → stakes apply)
            challenge_elo_mult_winner = 1.0
            challenge_elo_mult_loser = 1.0
            if winner.id != top16_player.id:
                challenge_elo_mult_winner = elo_multiplier_winner
                challenge_elo_mult_loser = elo_multiplier_loser

            match_id, _, _, _, _, event_active = await record_match(
                reporter_id=ctx.author.id,
                winner_id=winner.id,
                winner_global=winner_name,
                loser_id=loser.id,
                loser_global=loser_name,
                first_player="n",
                match_time=0,
                match_comment="Challenge match reported by admin",
                winner_deck_url=None,
                loser_deck_url=None,
                winner_went_first=None,
                loser_went_first=None,
                elo_multiplier_winner=challenge_elo_mult_winner,
                elo_multiplier_loser=challenge_elo_mult_loser,
                winner_avatar=winner_avatar,
                loser_avatar=loser_avatar,
            )

            # Assign role if non-Top16 won; complete challenge record
            stakes_msg = await _apply_ladder_elo(
                self.bot, ladder_info,
                winner.id, winner_name,
                loser.id, loser_name,
                match_id, event_active,
            )

            # Update leaderboard
            await self.update_leaderboard()

            # Check for milestone
            await send_milestone_announcement(self.bot, winner.id, loser.id, match_id)

            # Get new ELOs
            winner_elo = get_user_elo(winner.id)
            winner_event_elo = get_user_event_elo(winner.id)
            loser_elo = get_user_elo(loser.id)
            loser_event_elo = get_user_event_elo(loser.id)

            # Send confirmation
            elo_status = (
                "ELO updated" if event_active else "ELO not affected (no active event)"
            )
            description = (
                f"**Match ID:** #{match_id}\n"
                f"**Winner:** {winner.mention} ({winner_name}){_avatar_suffix(winner_avatar)}\n"
                f"**Loser:** {loser.mention} ({loser_name}){_avatar_suffix(loser_avatar)}\n"
                f"**Top 16 Player:** {top16_player.mention}\n"
                f"**Stakes:** {stakes_label}\n"
                f"**Status:** {elo_status}"
            )
            if event_active:
                description += _new_ranks_text(
                    winner.id, winner_name, winner_avatar, winner_event_elo,
                    loser.id, loser_name, loser_avatar, loser_event_elo,
                )
            if stakes_msg:
                description += stakes_msg

            success_embed = discord.Embed(
                title="Challenge Match Reported",
                description=description,
                color=discord.Color.gold(),
            )
            success_embed.set_footer(text=f"Reported by {ctx.author.display_name}")
            await ctx.send(embed=success_embed)

            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "admin_challenge_report",
                target_id=winner.id,
                target_name=winner_name,
                previous_state={"winner_id": winner.id, "loser_id": loser.id, "top16_player_id": top16_player.id},
                new_state={
                    "match_id": match_id, "elo_status": elo_status, "stakes": stakes_label,
                    "winner_avatar": winner_avatar, "loser_avatar": loser_avatar,
                },
                details=f"Admin reported challenge match #{match_id}: {winner_name} beat {loser_name} (top16_player: {top16_player.display_name})",
            )

            logger.info(
                f"Admin {ctx.author} (ID: {ctx.author.id}) reported challenge match: "
                f"{winner_name} beat {loser_name} (top16_player: {top16_player.display_name}, {stakes_label})"
            )

        except Exception as e:
            error_embed = discord.Embed(
                title="Challenge Match Report Failed",
                description=f"An error occurred: {str(e)}",
                color=discord.Color.red(),
            )
            await ctx.send(embed=error_embed)
            logger.error(f"Admin challenge match report failed: {e}")

    @admin_challenge_report.error
    async def admin_challenge_report_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need administrator permissions to use this command.")
        else:
            logger.error(f"admin_challenge_report error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    @is_bot_admin()
    async def reset_challenge(self, ctx, member: discord.Member = None):
        """Reset a player's daily ladder challenge so they can use !issue_challenge again.
        Usage: !reset_challenge @user
        """
        if member is None:
            await ctx.send("Usage: `!reset_challenge @user`")
            return

        from utils.database import reset_ladder_challenge_today

        deleted = reset_ladder_challenge_today(member.id)

        if deleted > 0:
            user_global = member.global_name or member.display_name
            await ctx.send(
                f"Reset {deleted} ladder challenge(s) for **{user_global}**. They can now use `!issue_challenge` again today."
            )
            log_admin_action(
                admin_id=ctx.author.id,
                admin_name=ctx.author.global_name or ctx.author.display_name,
                action="reset_challenge",
                details=f"Reset {deleted} ladder challenge(s) for {user_global} (ID: {member.id})",
            )
            logger.info(
                f"Admin {ctx.author.id} reset ladder challenge for {member.id} ({user_global}), deleted {deleted} record(s)"
            )
        else:
            await ctx.send(
                f"**{member.global_name or member.display_name}** has no ladder challenges today to reset."
            )

    @commands.command()
    @is_bot_admin()
    async def admin_reset_pairings(self, ctx, member: discord.Member = None):
        """Reset all active pairings for a user, clearing any locked state.
        Usage: !admin_reset_pairings @user
        """
        if member is None:
            await ctx.send("Usage: `!admin_reset_pairings @user`")
            return

        guild_id = ctx.guild.id
        user_global = member.global_name or member.display_name

        # Cancel active DB pairings
        cancelled = cancel_pairing(guild_id, member.id)

        # Clear any in-memory pending match reports involving this user
        cleared_reports = 0
        keys_to_remove = [
            key for key in pending_match_reports
            if member.id in key
        ]
        for key in keys_to_remove:
            del pending_match_reports[key]
            cleared_reports += 1

        # Clear any processed match tracking involving this user
        processed_keys_to_remove = [
            key for key in processed_matches
            if isinstance(key, frozenset) and member.id in key
        ]
        for key in processed_keys_to_remove:
            del processed_matches[key]

        if cancelled or cleared_reports:
            parts = []
            if cancelled:
                parts.append("active DB pairings")
            if cleared_reports:
                parts.append(f"{cleared_reports} pending report(s)")
            await ctx.send(
                f"Reset {', '.join(parts)} for **{user_global}**. They should be able to report matches again."
            )
        else:
            await ctx.send(
                f"**{user_global}** has no active pairings or pending reports to reset."
            )

        log_admin_action(
            admin_id=ctx.author.id,
            admin_name=ctx.author.global_name or ctx.author.display_name,
            action="admin_reset_pairings",
            details=f"Reset pairings for {user_global} (ID: {member.id}). DB cancelled: {cancelled}, reports cleared: {cleared_reports}",
        )
        logger.info(
            f"Admin {ctx.author.id} reset pairings for {member.id} ({user_global}). "
            f"DB cancelled: {cancelled}, reports cleared: {cleared_reports}"
        )

    @admin_reset_pairings.error
    async def admin_reset_pairings_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need administrator permissions to use this command.")
        else:
            logger.error(f"admin_reset_pairings error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    @is_bot_admin()
    async def start_event(self, ctx, *, event_name: str = None):
        """
        Start a new event/season. Archives current event and resets event ELO.
        Usage: !start_event [player|avatar] [elo|glicko2] Event Name Here [<t:unix:F>]

        The first word picks the ELO mode (Player mode when left out):
        - player: one event ELO per player
        - avatar: one event ELO per player and avatar (ranked needs a deck link)
        The next word picks the rating system (Elo when left out):
        - elo: the K-factor Elo used through Season 8
        - glicko2: Glicko-2 (new entries move fast, 8 games to count for top cut)
        Both are locked once the event starts.

        Add a Discord timestamp (e.g. <t:1794805140:F>) to end the season by
        itself at that time. When it ends, the top 32 ticket holders make top
        cut and the postseason bracket is drafted on the website. Change it
        later with !set_event_end.
        """
        from utils.database import (
            start_new_event,
            get_active_event,
            calculate_event_k_value,
        )

        usage = (
            "Usage: `!start_event [player|avatar] [elo|glicko2] Event Name Here [<t:unix:F>]` "
            "(Player mode and Elo when left out; neither can change after the event starts. "
            "The optional Discord timestamp ends the season automatically.)"
        )
        scheduled_end_at, event_name = extract_end_time(event_name or "")
        elo_mode = "player"
        rating_system = "elo"
        # Up to two leading option words, in either order
        for _ in range(2):
            if not event_name:
                break
            first, _, rest = event_name.partition(" ")
            word = first.lower()
            if word in ("player", "avatar"):
                elo_mode = word
            elif word in ("elo", "glicko2", "glicko-2", "glicko"):
                rating_system = "elo" if word == "elo" else "glicko2"
            else:
                break
            event_name = rest.strip()

        if not event_name:
            await ctx.send(f"Please provide an event name. {usage}")
            return

        if scheduled_end_at is not None and scheduled_end_at <= datetime.datetime.now().timestamp():
            await ctx.send(
                f"The end time <t:{scheduled_end_at}:F> is in the past. Nothing was started. {usage}"
            )
            return

        try:
            # Start the new event
            result = start_new_event(
                event_name, elo_mode=elo_mode, scheduled_end_at=scheduled_end_at,
                rating_system=rating_system,
            )

            # The ticket role on sale for this season now counts; last
            # season's stops counting
            from repositories.ticket_roles_repo import activate_on_sale_role
            try:
                ticket_role = activate_on_sale_role(result["event_id"])
            except Exception as e:
                logger.error(f"Could not switch the season ticket role: {e}")
                ticket_role = None

            # Build response embed
            embed = discord.Embed(
                title="New Event Started!",
                description=f"**{result['event_name']}** has begun!",
                color=discord.Color.green(),
            )

            embed.add_field(
                name="Event Details",
                value=(
                    f"**Event ID:** {result['event_id']}\n"
                    f"**Started:** {result['start_date'].strftime('%Y-%m-%d %H:%M')}\n"
                    + (
                        "**Rating:** Glicko-2 (start 1500, new entries move fast; "
                        f"{TOP_CUT_MIN_GAMES} games to count for top cut)\n"
                        if rating_system == "glicko2" else
                        "**K-Value:** each player starts at 16 and gains 2 per game, up to 32\n"
                    )
                    + "**All event ELO reset to:** 1500"
                ),
                inline=False,
            )
            if elo_mode == "avatar":
                mode_text = (
                    "**Avatar mode** — every player/avatar pair has its own event ELO, starting at 1500. "
                    "Ranked joins need a deck link; the avatar is read from it when the match is made. "
                    "Top cut stays one invite per player."
                )
            else:
                mode_text = "**Player mode** — one event ELO per player."
            embed.add_field(
                name="ELO Mode (locked for this event)", value=mode_text, inline=False,
            )
            embed.add_field(name="Season End", value=_season_end_text(scheduled_end_at), inline=False)
            embed.add_field(
                name="Ticket Holders",
                value=(
                    f"<@&{ticket_role['role_id']}> holders are this season's ticket holders."
                    if ticket_role else
                    "No ticket role was on sale (`!ticket_role`), so the ticket roles "
                    "from the bot config still count."
                ),
                inline=False,
            )

            # Add previous event summary if there was one
            if result.get("previous_event"):
                prev = result["previous_event"]
                top_players_str = (
                    "\n".join(
                        [
                            f"  {i + 1}. {name} ({elo} ELO)"
                            for i, (name, elo) in enumerate(prev["top_players"])
                        ]
                    )
                    if prev["top_players"]
                    else "No ranked players"
                )

                embed.add_field(
                    name=f"Previous Event Archived: {prev['event_name']} (Constructed)",
                    value=(
                        f"**Total Matches:** {prev['total_matches']}\n"
                        f"**Ranked Players:** {prev['total_players']}\n"
                        f"**Top 3:**\n{top_players_str}"
                    ),
                    inline=False,
                )

            embed.set_footer(text=f"Started by {ctx.author.display_name}")
            await ctx.send(embed=embed)

            # Update leaderboard
            await self.update_leaderboard()

            _prev_event = result.get("previous_event")
            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "start_event",
                previous_state={
                    "previous_event": _prev_event["event_name"] if _prev_event else None
                },
                new_state={
                    "event_name": event_name, "event_id": result["event_id"],
                    "elo_mode": elo_mode, "scheduled_end_at": scheduled_end_at,
                },
                details=f"Started event '{event_name}' in {elo_mode} mode"
                + (f" (archived '{_prev_event['event_name']}')" if _prev_event else ""),
            )

            logger.info(
                f"Event '{event_name}' started by {ctx.author} (ID: {ctx.author.id})"
            )

        except Exception as e:
            error_embed = discord.Embed(
                title="Failed to Start Event",
                description=f"An error occurred: {str(e)}",
                color=discord.Color.red(),
            )
            await ctx.send(embed=error_embed)
            logger.error(f"Failed to start event: {e}")

    @commands.command()
    @is_bot_admin()
    async def ticket_role(self, ctx, *, name_or_role: str = None):
        """
        Create next season's ticket role and put it on sale.
        Usage: !ticket_role Season 10 Ticket     (the bot creates the role)
               !ticket_role @ExistingRole        (use a role you made)
               !ticket_role now Season 9 Ticket  (counts for the season running now)
               !ticket_role                      (show the ticket roles)

        Summit Store listings set to "current season ticket" give this role
        from now on. It starts counting on the leaderboard and for top cut
        when the next !start_event runs, or straight away with "now".
        """
        from repositories.ticket_roles_repo import (
            activate_role_now, get_role, put_role_on_sale,
        )

        now_mode = False
        if name_or_role:
            first, _, rest = name_or_role.strip().partition(" ")
            if first.lower() == "now":
                now_mode = True
                name_or_role = rest.strip()
                if not name_or_role and not ctx.message.role_mentions:
                    await ctx.send("Usage: `!ticket_role now Season 9 Ticket` or `!ticket_role now @Role`")
                    return

        if not name_or_role:
            active, on_sale = get_role("active"), get_role("on_sale")
            lines = [
                f"**This season:** <@&{active['role_id']}>" if active
                else "**This season:** the ticket roles in the bot config",
                f"**On sale for next season:** <@&{on_sale['role_id']}>" if on_sale
                else "**On sale for next season:** none (use `!ticket_role Season N Ticket`)",
            ]
            await ctx.send("\n".join(lines), allowed_mentions=discord.AllowedMentions.none())
            return

        guild = ctx.guild or self.bot.get_guild(config.GUILD_ID)
        if ctx.message.role_mentions:
            role = ctx.message.role_mentions[0]
            if role >= guild.me.top_role:
                await ctx.send(
                    f"{role.mention} is above the bot's own role, so the bot can't give it out. "
                    "Move the bot's role higher in Server Settings > Roles first.",
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                return
            created = False
        else:
            try:
                role = await guild.create_role(
                    name=name_or_role.strip()[:100],
                    reason=f"Season ticket role, by {ctx.author}",
                )
            except discord.Forbidden:
                await ctx.send("The bot needs the Manage Roles permission to create roles.")
                return
            created = True

        if now_mode:
            from utils.database import get_active_event
            active_event = get_active_event()
            activate_role_now(
                role.id, role.name,
                event_id=active_event.get("event_id") if active_event else None,
                created_by=ctx.author.id,
            )
            await ctx.send(
                f"{'Created' if created else 'Using'} {role.mention} (ID `{role.id}`) as this season's ticket. "
                "It counts for the leaderboard and top cut right away (Patreon still counts too), "
                "and store listings set to \"current season ticket\" give it.",
                allowed_mentions=discord.AllowedMentions.none(),
            )
            log_admin_action(
                ctx.author.id, ctx.author.display_name, "ticket_role",
                new_state={"role_id": str(role.id), "name": role.name,
                           "created": created, "active_now": True},
                details=f"Made {role.name} this season's ticket",
            )
            return

        put_role_on_sale(role.id, role.name, created_by=ctx.author.id)
        await ctx.send(
            f"{'Created' if created else 'Using'} {role.mention} (ID `{role.id}`) as next season's ticket. "
            "Store listings set to \"current season ticket\" now give it. "
            "It counts for the leaderboard and top cut once the next `!start_event` runs.",
            allowed_mentions=discord.AllowedMentions.none(),
        )
        log_admin_action(
            ctx.author.id, ctx.author.display_name, "ticket_role",
            new_state={"role_id": str(role.id), "name": role.name, "created": created},
            details=f"Put {role.name} on sale as next season's ticket",
        )

    @start_event.error
    async def start_event_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need administrator permissions to use this command.")
        else:
            logger.error(f"start_event error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    @is_bot_admin()
    async def set_event_end(self, ctx, *, when: str = None):
        """Set, change or clear when the running season ends by itself.

        Usage: !set_event_end <t:1794805140:F>   (or: !set_event_end clear)
        """
        from utils.database import get_active_event, set_event_scheduled_end

        usage = "Usage: `!set_event_end <t:1794805140:F>` or `!set_event_end clear`"
        active_event = get_active_event()
        if not active_event:
            await ctx.send("There is no active event.")
            return
        if not when:
            await ctx.send(
                f"**{active_event['event_name']}** — "
                f"{_season_end_text(active_event.get('scheduled_end_at'))}\n{usage}"
            )
            return

        previous = active_event.get("scheduled_end_at")
        if when.strip().lower() in ("clear", "none", "off", "cancel"):
            new_end = None
        else:
            new_end, _ = extract_end_time(when)
            if new_end is None:
                await ctx.send(f"I couldn't find a timestamp in that. {usage}")
                return
            if new_end <= datetime.datetime.now().timestamp():
                await ctx.send(f"<t:{new_end}:F> is in the past. Nothing was changed. {usage}")
                return

        set_event_scheduled_end(active_event["event_id"], new_end)
        self._season_end_retry_after = None
        await ctx.send(f"**{active_event['event_name']}** — {_season_end_text(new_end)}")
        log_admin_action(
            ctx.author.id,
            ctx.author.display_name,
            "set_event_end",
            target_name=active_event["event_name"],
            previous_state={"scheduled_end_at": previous},
            new_state={"scheduled_end_at": new_end},
            details=f"Changed the scheduled end of '{active_event['event_name']}' from {previous} to {new_end}",
        )

    @set_event_end.error
    async def set_event_end_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need administrator permissions to use this command.")
        else:
            logger.error(f"set_event_end error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    @is_bot_admin()
    async def end_event(self, ctx):
        """
        End the current event without starting a new one.
        Archives standings and matches, then leaves no active event.

        The top 32 ticket holders make top cut and the postseason bracket is
        drafted on the website, the same as when a season ends on schedule.
        The underdog bracket is drafted too, and a running Limited season
        ends with its top 8 bracket drafted.
        """
        from utils.database import get_active_event

        active_event = get_active_event()
        if not active_event:
            await ctx.send("There is no active event to end.")
            return

        try:
            # The Underdog and Limited fields are read before anything is archived
            side_fields = await self._read_side_fields(active_event)
            # End and archive the current event, take top cut, draft the bracket
            summary, seeded, bracket, bracket_error = await self._end_season_with_top_cut(
                active_event, created_by=ctx.author.id
            )

            if not summary:
                await ctx.send("Failed to end event - no data returned.")
                return

            side = await self._draft_side_brackets(active_event, side_fields, created_by=ctx.author.id)

            # Build response embed
            embed = discord.Embed(
                title="Event Ended",
                description=f"**{summary['event_name']}** has been archived.",
                color=discord.Color.orange(),
            )

            # Top players
            if summary["top_players"]:
                top_players_str = "\n".join(
                    [
                        f"  {i + 1}. {name} ({elo} ELO)"
                        for i, (name, elo) in enumerate(summary["top_players"])
                    ]
                )
            else:
                top_players_str = "No ranked players"

            embed.add_field(
                name="Constructed Final Results",
                value=(
                    f"**Total Matches:** {summary['total_matches']}\n"
                    f"**Ranked Players:** {summary['total_players']}\n"
                    f"**Top 3:**\n{top_players_str}"
                ),
                inline=False,
            )

            embed.add_field(
                name="What's Next?",
                value=(
                    "No event is currently active.\n"
                    "Matches can still be reported but ELO will not be affected.\n"
                    "Use `!start_event <name>` to begin a new event."
                ),
                inline=False,
            )

            if bracket:
                count = bracket["entrant_count"]
                byes = round_one_byes(count)
                bye_text = f"; seeds 1–{byes} get a round-one bye" if byes else ""
                bracket_text = (
                    f"**{bracket['name']}** drafted with {count} ticket holders "
                    f"(seeds 1–{min(TOP_CUT_LADDER_SEEDS, count)} by ladder rank, "
                    f"the rest drawn at random{bye_text}).\nReview and publish it on the website: Admin → Brackets."
                )
            elif seeded:
                bracket_text = (
                    f"{len(seeded)} ticket holders made top cut, but the bracket could not be drafted: "
                    f"{bracket_error}\nCreate it on the website: Admin → Brackets."
                )
            else:
                bracket_text = "No ticket holders played this season, so no bracket was drafted."
            embed.add_field(name="Postseason Bracket", value=bracket_text, inline=False)
            embed.add_field(
                name="Top Cut Role", value=_top_cut_role_text(summary.get("top_cut_role")), inline=False
            )
            embed.add_field(
                name="Underdog and Limited Brackets",
                value=self._side_brackets_text(side, admin=True)[:1024],
                inline=False,
            )

            embed.set_footer(text=f"Ended by {ctx.author.display_name}")
            await ctx.send(embed=embed)

            # Tell the server who made top cut
            await self._announce_season_end(summary, seeded, bracket, bracket_error, side)

            # Update leaderboard
            await self.update_leaderboard()

            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "end_event",
                previous_state={
                    "event_name": summary["event_name"],
                    "total_matches": summary["total_matches"],
                    "total_players": summary["total_players"],
                },
                new_state={
                    "result": "event archived",
                    "top_cut": [str(entry.user_id) for entry in seeded],
                    "bracket": bracket,
                    "bracket_error": bracket_error,
                    "top_cut_role": summary.get("top_cut_role"),
                    "side_brackets": _side_log(side),
                },
                details=f"Ended event '{summary['event_name']}' ({summary['total_matches']} matches, {summary['total_players']} players archived)",
            )

            logger.info(
                f"Event '{summary['event_name']}' ended by {ctx.author} (ID: {ctx.author.id})"
            )

        except Exception as e:
            error_embed = discord.Embed(
                title="Failed to End Event",
                description=f"An error occurred: {str(e)}",
                color=discord.Color.red(),
            )
            await ctx.send(embed=error_embed)
            logger.error(f"Failed to end event: {e}")

    @end_event.error
    async def end_event_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need administrator permissions to use this command.")
        else:
            logger.error(f"end_event error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    async def event_status(self, ctx):
        """View current event status including K-value and days elapsed."""
        from utils.database import get_active_event, calculate_player_event_k, get_user_event_games

        active_event = get_active_event()

        if not active_event:
            embed = discord.Embed(
                title="No Active Event",
                description="There is no event currently running.\nMatches can still be recorded, but ELO will not be affected.",
                color=discord.Color.orange(),
            )
            await ctx.send(embed=embed)
            return

        # Calculate event stats
        start_date = active_event["start_date"]
        days_elapsed = (datetime.datetime.now() - start_date).days
        your_games = get_user_event_games(ctx.author.id)
        your_k = calculate_player_event_k(your_games)

        # Get match count for current event
        import sqlite3

        conn = sqlite3.connect("match_records.db")
        cur = conn.cursor()
        # Glicko-2 seasons keep their matches in match_records after they end,
        # so count only this event's rows plus untagged (Elo-era) rows
        cur.execute(
            f"SELECT COUNT(*) FROM {live_matches()} "
            "WHERE COALESCE(rating_system, 'elo') != 'glicko2' OR event_id = ?",
            (active_event["event_id"],),
        )
        match_count = cur.fetchone()[0]
        conn.close()
        glicko = active_event.get("rating_system") == "glicko2"

        embed = discord.Embed(
            title=f"Current Event: {active_event['event_name']}",
            color=discord.Color.blue(),
        )

        embed.add_field(
            name="Event Details",
            value=(
                f"**Event ID:** {active_event['event_id']}\n"
                f"**Started:** {start_date.strftime('%Y-%m-%d %H:%M')}\n"
                f"**Days Elapsed:** {days_elapsed}\n"
                f"**Matches Played:** {match_count}\n"
                f"**ELO Mode:** {'Avatar (one event ELO per player and avatar)' if active_event.get('elo_mode') == 'avatar' else 'Player'}\n"
                f"**Rating System:** {'Glicko-2' if glicko else 'Elo'}\n"
                f"**Season End:** {_season_end_text(active_event.get('scheduled_end_at'))}"
            ),
            inline=False,
        )

        if glicko:
            need = 0 if active_event.get("elo_mode") == "avatar" else max(TOP_CUT_MIN_GAMES - your_games, 0)
            embed.add_field(
                name="Glicko-2 Info",
                value=(
                    "Ratings start at 1500 and move fastest over your first games, "
                    "then settle but never lock.\n"
                    f"**Top cut:** an entry needs {TOP_CUT_MIN_GAMES} ranked games to count\n"
                    f"**You:** {your_games} ranked game{'s' if your_games != 1 else ''} this season"
                    + (f" ({need} more to count for top cut)" if need else "")
                ),
                inline=False,
            )
            await ctx.send(embed=embed)
            return

        embed.add_field(
            name="K-Value Info",
            value=(
                "**Each player has their own K-value.**\n"
                "**Range:** 16 \u2192 32, +2 after each ranked game this season\n"
                "**In a match:** the lower of the two players' K-values is used\n"
                f"**Your K-value:** {your_k} ({your_games} ranked game{'s' if your_games != 1 else ''} this season)"
            ),
            inline=False,
        )

        # K-value progression
        if your_k < 32:
            games_to_max = (32 - your_k) // 2
            embed.add_field(
                name="K-Value Progression",
                value=f"Your K-value reaches the maximum (32) after {games_to_max} more ranked game(s)",
                inline=False,
            )

        await ctx.send(embed=embed)

    @commands.command()
    @is_bot_admin()
    async def recalculate_event_elo(self, ctx):
        """Recalculate all event ELO from scratch by replaying match records. Usage: !recalculate_event_elo"""
        await ctx.send("\U0001f504 Recalculating event ELO... This may take a moment.")
        try:
            result = recalculate_event_elo()

            embed = discord.Embed(
                title="Event ELO Recalculated",
                description=f"Successfully recalculated ELO for **{result['event_name']}**",
                color=discord.Color.green(),
            )
            embed.add_field(
                name="Summary",
                value=(
                    f"**Players Reset:** {result['players_reset']}\n"
                    f"**Matches Replayed:** {result['matches_replayed']}\n"
                    f"**Players Updated:** {result['players_updated']}"
                ),
                inline=False,
            )
            if result["top_players"]:
                top_str = "\n".join(
                    f"{i + 1}. {name} ({elo})"
                    for i, (name, elo) in enumerate(result["top_players"])
                )
                embed.add_field(name="Top 5 Players", value=top_str, inline=False)

            embed.set_footer(text=f"Recalculated by {ctx.author.display_name}")
            await ctx.send(embed=embed)
            await self.update_leaderboard()

            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "recalculate_event_elo",
                previous_state={"players_reset": result["players_reset"]},
                new_state={
                    "matches_replayed": result["matches_replayed"],
                    "players_updated": result["players_updated"],
                },
                details=f"Recalculated event ELO for '{result['event_name']}': {result['matches_replayed']} matches replayed, {result['players_updated']} players updated",
            )
        except ValueError as e:
            await ctx.send(str(e))
        except Exception as e:
            await ctx.send(f"\u274c Error recalculating ELO: {str(e)}")
            logger.error(f"Failed to recalculate event ELO: {e}")

    @recalculate_event_elo.error
    async def recalculate_event_elo_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need administrator permissions to use this command.")
        else:
            logger.error(f"recalculate_event_elo error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    @is_bot_admin()
    async def refresh_leaderboard(self, ctx):
        """Admin command to force-refresh the leaderboard message. Usage: !refresh_leaderboard"""
        try:
            channel_id = config.LEADERBOARD_CHANNEL_ID
            channel = self.bot.get_channel(channel_id)
            if not channel:
                await ctx.send(f"Leaderboard channel not found! `LEADERBOARD_CHANNEL_ID` = `{channel_id}` — check your config.")
                return
            await ctx.send(f"Refreshing leaderboard in <#{channel_id}>...")
            # Inline the core logic so errors aren't swallowed by update_leaderboard's try/except
            import sqlite3
            from utils.database import get_active_event

            active_event = get_active_event()
            event_start_str = None
            event_name = "Current Season"
            if active_event:
                event_start_str = active_event["start_date"].isoformat()
                event_name = active_event["event_name"]
            await ctx.send(f"Active event: **{event_name}** (start: `{event_start_str}`)")

            conn_elo = sqlite3.connect("elo.db")
            cursor_elo = conn_elo.cursor()
            if active_event:
                from repositories.elo_repo import get_event_participant_ids
                event_participants = get_event_participant_ids(event_start_str)
                cursor_elo.execute("SELECT COUNT(*) FROM overall_standings")
                total_in_db = cursor_elo.fetchone()[0]
                await ctx.send(f"Total players in DB: {total_in_db}, event participants: {len(event_participants)}")
            else:
                cursor_elo.execute("SELECT COUNT(*) FROM overall_standings")
                total_in_db = cursor_elo.fetchone()[0]
                await ctx.send(f"No active event. Total players in DB: {total_in_db}")
            conn_elo.close()

            await self.update_leaderboard()
            await ctx.send("Leaderboard refreshed.")
        except Exception as e:
            logger.error(f"Failed to refresh leaderboard: {e}")
            await ctx.send(f"Error refreshing leaderboard: {e}")

    @refresh_leaderboard.error
    async def refresh_leaderboard_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need administrator permissions to use this command.")
        else:
            logger.error(f"refresh_leaderboard error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    @is_bot_admin()
    async def refresh_limited_leaderboard(self, ctx):
        """Admin command to force-refresh the limited leaderboard. Usage: !refresh_limited_leaderboard"""
        try:
            channel_id = config.LIMITED_LEADERBOARD_CHANNEL_ID
            channel = self.bot.get_channel(channel_id)
            if not channel:
                await ctx.send(f"Limited leaderboard channel not found! `LIMITED_LEADERBOARD_CHANNEL_ID` = `{channel_id}`")
                return
            await ctx.send(f"Refreshing limited leaderboard in <#{channel_id}>...")
            await self.update_limited_leaderboard()
            await ctx.send("Limited leaderboard refreshed.")
        except Exception as e:
            logger.error(f"Failed to refresh limited leaderboard: {e}")
            await ctx.send(f"Error refreshing limited leaderboard: {e}")

    @commands.command()
    @is_bot_admin()
    async def spot_elo_reset(self, ctx, user: discord.Member = None, elo: int = None, *, avatar: str = None):
        """Admin command to set a specific user's event ELO. Usage: !spot_elo_reset @user 1500

        Avatar-mode events set one avatar entry: !spot_elo_reset @user 1500 Avatar Name
        """
        from utils.database import get_active_event

        if user is None:
            await ctx.send("Please mention a user. Usage: `!spot_elo_reset @user 1500`")
            return
        if elo is None:
            await ctx.send("Please specify an ELO value. Usage: `!spot_elo_reset @user 1500`")
            return
        if elo < 0 or elo > 5000:
            await ctx.send("ELO must be between 0 and 5000.")
            return
        if user.bot:
            await ctx.send("Cannot set ELO for bots!")
            return

        active_event = get_active_event()
        if not active_event:
            await ctx.send("No active event. Start an event first before updating ELO.")
            return

        if active_event.get("elo_mode") == "avatar":
            await self._spot_avatar_elo_reset(ctx, user, elo, avatar, active_event)
            return

        try:
            user_name = user.global_name or user.display_name
            old_elo = set_player_event_elo(user.id, user_name, elo)

            await self.update_leaderboard()

            if old_elo is not None:
                success_embed = discord.Embed(
                    title="Event ELO Updated",
                    description=f"**User:** {user.mention} ({user_name})\n**Event:** {active_event['event_name']}\n**Old Event ELO:** {old_elo}\n**New Event ELO:** {elo}",
                    color=discord.Color.blue(),
                )
            else:
                success_embed = discord.Embed(
                    title="Event ELO Set",
                    description=f"**User:** {user.mention} ({user_name})\n**Event:** {active_event['event_name']}\n**Event ELO:** {elo}\n\n*User was not in database, created new entry.*",
                    color=discord.Color.green(),
                )

            success_embed.set_footer(text=f"Updated by {ctx.author.display_name}")
            await ctx.send(embed=success_embed)

            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "spot_elo_reset",
                target_id=user.id,
                target_name=user_name,
                previous_state={"event_elo": old_elo},
                new_state={"event_elo": elo},
                details=f"Set {user_name}'s event ELO from {old_elo} to {elo} during '{active_event['event_name']}'",
            )

        except Exception as e:
            error_embed = discord.Embed(
                title="ELO Update Failed",
                description=f"An error occurred: {str(e)}",
                color=discord.Color.red(),
            )
            await ctx.send(embed=error_embed)
            logger.error(f"Spot ELO reset failed: {e}")

    async def _spot_avatar_elo_reset(self, ctx, user, elo, avatar, active_event):
        """Avatar-mode spot reset: sets one of the player's avatar entries."""
        from repositories.avatar_elo_repo import set_avatar_event_elo
        from utils.avatars import validate_avatar_name

        avatar_name, avatar_error = validate_avatar_name(avatar or "")
        if avatar_error:
            await ctx.send(
                f"{avatar_error}\nThis event rates each avatar separately. "
                "Usage: `!spot_elo_reset @user 1500 Avatar Name`"
            )
            return

        user_name = user.global_name or user.display_name
        try:
            old_elo = set_avatar_event_elo(
                active_event["event_id"], user.id, user_name, avatar_name, elo
            )
            await self.update_leaderboard()
            embed = discord.Embed(
                title="Avatar Event ELO Updated" if old_elo is not None else "Avatar Event ELO Set",
                description=(
                    f"**User:** {user.mention} ({user_name})\n**Avatar:** {avatar_name}\n"
                    f"**Event:** {active_event['event_name']}\n"
                    + (f"**Old Event ELO:** {old_elo}\n" if old_elo is not None else "")
                    + f"**New Event ELO:** {elo}"
                ),
                color=discord.Color.blue(),
            )
            embed.set_footer(text=f"Updated by {ctx.author.display_name}")
            await ctx.send(embed=embed)
            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "spot_elo_reset",
                target_id=user.id,
                target_name=user_name,
                previous_state={"event_elo": old_elo, "avatar": avatar_name},
                new_state={"event_elo": elo, "avatar": avatar_name},
                details=(
                    f"Set {user_name}'s {avatar_name} event ELO from {old_elo} to {elo} "
                    f"during '{active_event['event_name']}'"
                ),
            )
        except Exception as e:
            await ctx.send(embed=discord.Embed(
                title="ELO Update Failed", description=f"An error occurred: {e}", color=discord.Color.red(),
            ))
            logger.error(f"Avatar spot ELO reset failed: {e}")

    @spot_elo_reset.error
    async def spot_elo_reset_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need administrator permissions to use this command.")
        else:
            logger.error(f"spot_elo_reset error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    @is_bot_admin()
    async def spot_limited_elo(self, ctx, user: discord.Member = None, elo: int = None):
        """Admin command to set a specific user's limited ELO. Usage: !spot_limited_elo @user 1587"""
        if user is None:
            await ctx.send("Please mention a user. Usage: `!spot_limited_elo @user 1587`")
            return
        if elo is None:
            await ctx.send("Please specify an ELO value. Usage: `!spot_limited_elo @user 1587`")
            return
        if elo < 0 or elo > 5000:
            await ctx.send("ELO must be between 0 and 5000.")
            return
        if user.bot:
            await ctx.send("Cannot set ELO for bots!")
            return

        try:
            user_name = user.global_name or user.display_name
            old_elo = get_limited_elo(user.id)
            upsert_limited_elo(user.id, user_name, elo)

            success_embed = discord.Embed(
                title="Limited ELO Updated",
                description=f"**User:** {user.mention} ({user_name})\n**Old Limited ELO:** {old_elo}\n**New Limited ELO:** {elo}",
                color=discord.Color.blue(),
            )
            success_embed.set_footer(text=f"Updated by {ctx.author.display_name}")
            await ctx.send(embed=success_embed)

            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "spot_limited_elo",
                target_id=user.id,
                target_name=user_name,
                previous_state={"limited_elo": old_elo},
                new_state={"limited_elo": elo},
                details=f"Set {user_name}'s limited ELO from {old_elo} to {elo}",
            )

        except Exception as e:
            error_embed = discord.Embed(
                title="Limited ELO Update Failed",
                description=f"An error occurred: {str(e)}",
                color=discord.Color.red(),
            )
            await ctx.send(embed=error_embed)
            logger.error(f"Spot limited ELO reset failed: {e}")

    @spot_limited_elo.error
    async def spot_limited_elo_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need administrator permissions to use this command.")
        else:
            logger.error(f"spot_limited_elo error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    async def correct_match(self, ctx, match_id: int = None):
        """Correct a match by flipping outcome and cascade-recalculating ELO. Usage: !correct_match <match_id>"""
        from cogs.lfg.persistent_confirm import send_correction_request

        if match_id is None:
            await ctx.send("Please provide a match ID. Usage: `!correct_match <match_id>`")
            return

        # Check if user is an admin
        is_admin = False
        if ctx.author.guild_permissions.administrator:
            is_admin = True
        elif any(role.id == config.BOT_ADMIN_ROLE_ID for role in ctx.author.roles):
            is_admin = True
        elif any(role.id == config.JUDGE_ROLE_ID for role in ctx.author.roles):
            is_admin = True

        # Admin flow - immediate correction, no participant check
        if is_admin:
            status_msg = await ctx.send("Analyzing match history...")
            try:
                result = correct_match_record(match_id)

                success_embed = discord.Embed(
                    title="Match Corrected",
                    description=(
                        f"**Match ID:** #{match_id}\n\n"
                        f"**Original Result:**\n"
                        f"~~Winner: {result['original_winner_name']}~~\n"
                        f"~~Loser: {result['original_loser_name']}~~\n\n"
                        f"**Corrected Result:**\n"
                        f"Winner: {provisional.corrected_side_text(result, 'winner')}\n"
                        f"Loser: {provisional.corrected_side_text(result, 'loser')}"
                    ),
                    color=discord.Color.green(),
                )
                success_embed.add_field(
                    name="Cascade Recalculation",
                    value=f"Recalculated **{result['recalculated_count']}** subsequent matches\nAffected **{len(result['affected_players'])}** players",
                    inline=False,
                )
                success_embed.set_footer(text=f"Corrected by {ctx.author.display_name}")
                await status_msg.edit(content=None, embed=success_embed)
                await self.update_leaderboard()

                log_admin_action(
                    ctx.author.id,
                    ctx.author.display_name,
                    "correct_match",
                    target_id=match_id,
                    previous_state={
                        "winner_name": result["original_winner_name"],
                        "loser_name": result["original_loser_name"],
                    },
                    new_state={
                        "winner_name": result["new_winner_name"],
                        "loser_name": result["new_loser_name"],
                        "recalculated_matches": result["recalculated_count"],
                    },
                    details=f"Corrected match #{match_id}: winner flipped from {result['original_winner_name']} to {result['new_winner_name']}, {result['recalculated_count']} subsequent matches recalculated",
                )
            except ValueError as e:
                await status_msg.edit(content=f"{e}{limited_id_hint(match_id)}")
            except Exception as e:
                error_embed = discord.Embed(
                    title="Match Correction Failed",
                    description=f"An error occurred: {str(e)}",
                    color=discord.Color.red(),
                )
                await status_msg.edit(content=None, embed=error_embed)
                logger.error(f"Match correction failed: {e}")
            return

        # Non-admin flow - verify participant and send confirmation to other player
        result = await send_correction_request(self.bot, match_id, ctx.author.id, ctx.author.display_name)
        if result["status"] in ("sent", "sent_to_channel"):
            await ctx.send(
                f"A correction request for Match #{match_id} has been sent to **{result['other_player_name']}** for confirmation."
            )
        else:
            message = result.get("message") or "Could not send the correction request."
            if result["status"] in ("not_found", "not_in_match"):
                message += limited_id_hint(match_id)
            await ctx.send(message)

    @correct_match.error
    async def correct_match_error(self, ctx, error):
        if isinstance(error, commands.BadArgument):
            await ctx.send("Invalid match ID. Please provide a valid number.")
        else:
            logger.error(f"correct_match error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    @is_bot_admin()
    async def correct_limited_match(self, ctx, match_id: int = None):
        """Correct a limited match by flipping outcome and recalculating ELO. Usage: !correct_limited_match <match_id>"""
        if match_id is None:
            await ctx.send("Please provide a match ID. Usage: `!correct_limited_match <match_id>`")
            return

        status_msg = await ctx.send("Analyzing limited match history...")
        try:
            result = correct_limited_match_record(match_id)

            success_embed = discord.Embed(
                title="Limited Match Corrected",
                description=(
                    f"**Match ID:** #{match_id}\n\n"
                    f"**Original Result:**\n"
                    f"~~Winner: {result['original_winner_name']}~~\n"
                    f"~~Loser: {result['original_loser_name']}~~\n\n"
                    f"**Corrected Result:**\n"
                    f"Winner: **{result['new_winner_name']}** ({result['new_winner_elo_change']:+d} Limited ELO)\n"
                    f"Loser: **{result['new_loser_name']}** ({result['new_loser_elo_change']:+d} Limited ELO)"
                ),
                color=discord.Color.green(),
            )
            success_embed.set_footer(text=f"Corrected by {ctx.author.display_name}")
            await status_msg.edit(content=None, embed=success_embed)
            await self.update_limited_leaderboard()

            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "correct_limited_match",
                target_id=match_id,
                previous_state={
                    "winner_name": result["original_winner_name"],
                    "loser_name": result["original_loser_name"],
                },
                new_state={
                    "winner_name": result["new_winner_name"],
                    "loser_name": result["new_loser_name"],
                },
                details=f"Corrected limited match #{match_id}: winner flipped from {result['original_winner_name']} to {result['new_winner_name']}",
            )
        except ValueError as e:
            await status_msg.edit(content=str(e))
        except Exception as e:
            error_embed = discord.Embed(
                title="Limited Match Correction Failed",
                description=f"An error occurred: {str(e)}",
                color=discord.Color.red(),
            )
            await status_msg.edit(content=None, embed=error_embed)
            logger.error(f"Limited match correction failed: {e}")

    @correct_limited_match.error
    async def correct_limited_match_error(self, ctx, error):
        if isinstance(error, commands.BadArgument):
            await ctx.send("Invalid match ID. Please provide a valid number.")
        else:
            logger.error(f"correct_limited_match error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    async def remove_match(self, ctx, match_id: int = None):
        """Remove a match report and revert ELO changes. Usage: !remove_match <match_id>"""
        if match_id is None:
            await ctx.send("Please provide a match ID. Usage: `!remove_match <match_id>`")
            return

        # Admins remove immediately; players need the other player to confirm
        is_admin = (
            ctx.author.guild_permissions.administrator
            or any(role.id == config.BOT_ADMIN_ROLE_ID for role in ctx.author.roles)
            or any(role.id == config.JUDGE_ROLE_ID for role in ctx.author.roles)
        ) if ctx.guild else False
        if not is_admin:
            await self._request_match_removal(ctx, match_id)
            return

        try:
            result = remove_match_record(match_id)

            success_embed = discord.Embed(
                title="Match Removed",
                description=(
                    f"**Match ID:** #{match_id}\n"
                    f"**Winner:** {result['winner_name']}\n"
                    f"**Loser:** {result['loser_name']}\n"
                    f"**Date:** {result['timestamp']}\n\n"
                    f"**ELO Reverted:**\n" + "\n".join(result["reverted_info"])
                ),
                color=discord.Color.orange(),
            )
            success_embed.set_footer(text=f"Removed by {ctx.author.display_name}")
            await ctx.send(embed=success_embed)
            await self.update_leaderboard()

            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "remove_match",
                target_id=match_id,
                previous_state={
                    "winner_name": result["winner_name"],
                    "loser_name": result["loser_name"],
                    "timestamp": result["timestamp"],
                },
                new_state={"result": "match deleted"},
                details=f"Removed match #{match_id}: {result['winner_name']} vs {result['loser_name']} ({result['timestamp']})",
            )
        except ValueError as e:
            await ctx.send(str(e))
        except Exception as e:
            error_embed = discord.Embed(
                title="Match Removal Failed",
                description=f"An error occurred: {str(e)}",
                color=discord.Color.red(),
            )
            await ctx.send(embed=error_embed)
            logger.error(f"Match removal failed: {e}")

    async def _request_match_removal(self, ctx, match_id: int):
        """Player flow: DM the other player to confirm removing a match."""
        from cogs.lfg.persistent_confirm import (
            ensure_pending_removals_table,
            save_pending_removal,
            PersistentRemovalConfirmView,
        )
        from utils.database import get_match_players

        try:
            match_info = get_match_players(match_id)
        except ValueError as e:
            await ctx.send(str(e))
            return

        author_id = ctx.author.id
        winner_id = match_info["winner_id"]
        loser_id = match_info["loser_id"]

        if author_id != winner_id and author_id != loser_id:
            await ctx.send("You were not a part of that match.")
            return

        if author_id == winner_id:
            other_player_id = loser_id
            other_player_name = match_info["loser_name"]
        else:
            other_player_id = winner_id
            other_player_name = match_info["winner_name"]

        ensure_pending_removals_table()
        removal_id = save_pending_removal({
            "match_id": match_id,
            "requester_id": author_id,
            "requester_name": ctx.author.display_name,
            "other_player_id": other_player_id,
            "other_player_name": other_player_name,
        })

        confirm_embed = discord.Embed(
            title="Match Removal Request",
            description=(
                f"**{ctx.author.display_name}** is requesting to remove Match #{match_id}.\n\n"
                f"**Current Result:**\n"
                f"Winner: {match_info['winner_name']}\n"
                f"Loser: {match_info['loser_name']}\n\n"
                f"**If removed, the match is deleted and both players' ELO changes from it are reverted.**\n\n"
                f"Do you confirm this removal?"
            ),
            color=discord.Color.orange(),
        )

        view = PersistentRemovalConfirmView(removal_id)
        sent_msg = (
            f"A removal request for Match #{match_id} has been sent to **{other_player_name}** for confirmation."
        )

        try:
            other_user = await self.bot.fetch_user(other_player_id)
            await other_user.send(embed=confirm_embed, view=view)
            await ctx.send(sent_msg)
        except discord.Forbidden:
            match_report_channel = self.bot.get_channel(config.DM_DISABLED_CHANNEL_ID)
            if match_report_channel:
                await send_with_tag_me(
                    match_report_channel,
                    f"<@{other_player_id}>", embed=confirm_embed, view=view
                )
                await ctx.send(sent_msg)
            else:
                await ctx.send(
                    "Could not send the removal request. The other player has DMs disabled and no fallback channel is configured."
                )
        except Exception as e:
            logger.error(f"Failed to send removal request: {e}")
            await ctx.send(f"An error occurred while sending the removal request: {e}")

    @remove_match.error
    async def remove_match_error(self, ctx, error):
        if isinstance(error, commands.BadArgument):
            await ctx.send("Invalid match ID. Please provide a valid number.")
        else:
            logger.error(f"remove_match error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    @is_bot_admin()
    async def remove_limited_match(self, ctx, match_id: int = None):
        """Admin command to remove a limited match report and revert limited ELO changes. Usage: !remove_limited_match <match_id>"""
        if match_id is None:
            await ctx.send(
                "Please provide a match ID. Usage: `!remove_limited_match <match_id>`"
            )
            return

        try:
            match_conn = sqlite3.connect("match_records.db")
            match_cursor = match_conn.cursor()

            match_cursor.execute(
                """SELECT match_id, winner_id, winner_display_name, loser_id, loser_display_name,
                          winner_elo_change, loser_elo_change, timestamp, winner_run_id, loser_run_id
                   FROM limited_match_records WHERE match_id = ?""",
                (match_id,),
            )
            match = match_cursor.fetchone()

            if not match:
                await ctx.send(f"Limited match ID #{match_id} not found.")
                match_conn.close()
                return

            (
                match_id_db, winner_id, winner_name, loser_id, loser_name,
                winner_elo_change, loser_elo_change, timestamp, winner_run_id, loser_run_id,
            ) = match

            # Revert limited ELO
            elo_conn = sqlite3.connect("elo.db")
            elo_cursor = elo_conn.cursor()

            reverted_info = []
            if winner_elo_change:
                elo_cursor.execute(
                    "UPDATE limited_elo SET elo = elo - ? WHERE user_id = ?",
                    (winner_elo_change, winner_id),
                )
                reverted_info.append(f"**{winner_name}**: -{winner_elo_change} Limited ELO")

            if loser_elo_change:
                elo_cursor.execute(
                    "UPDATE limited_elo SET elo = elo - ? WHERE user_id = ?",
                    (loser_elo_change, loser_id),
                )
                reverted_info.append(
                    f"**{loser_name}**: +{-loser_elo_change} Limited ELO"
                )

            elo_conn.commit()
            elo_conn.close()

            # Revert arena run W/L records
            run_revert_info = []
            for run_id, player_name, won in [
                (winner_run_id, winner_name, True),
                (loser_run_id, loser_name, False),
            ]:
                if run_id:
                    match_cursor.execute(
                        "SELECT wins, losses, status FROM limited_arena_runs WHERE run_id = ?",
                        (run_id,),
                    )
                    run_row = match_cursor.fetchone()
                    if run_row:
                        wins, losses, status = run_row
                        if won:
                            new_wins = max(0, wins - 1)
                            match_cursor.execute(
                                "UPDATE limited_arena_runs SET wins = ? WHERE run_id = ?",
                                (new_wins, run_id),
                            )
                            run_revert_info.append(f"**{player_name}** run #{run_id}: wins {wins} → {new_wins}")
                        else:
                            new_losses = max(0, losses - 1)
                            match_cursor.execute(
                                "UPDATE limited_arena_runs SET losses = ? WHERE run_id = ?",
                                (new_losses, run_id),
                            )
                            run_revert_info.append(f"**{player_name}** run #{run_id}: losses {losses} → {new_losses}")

            # Delete the limited match record
            match_cursor.execute(
                "DELETE FROM limited_match_records WHERE match_id = ?", (match_id,)
            )
            match_conn.commit()
            match_conn.close()

            description = (
                f"**Match ID:** #{match_id}\n"
                f"**Winner:** {winner_name}\n"
                f"**Loser:** {loser_name}\n"
                f"**Date:** {timestamp}\n\n"
                f"**Limited ELO Reverted:**\n" + "\n".join(reverted_info)
            )
            if run_revert_info:
                description += "\n\n**Arena Run Records Reverted:**\n" + "\n".join(run_revert_info)

            success_embed = discord.Embed(
                title="Limited Match Removed",
                description=description,
                color=discord.Color.orange(),
            )
            success_embed.set_footer(text=f"Removed by {ctx.author.display_name}")
            await ctx.send(embed=success_embed)

            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "remove_limited_match",
                target_id=match_id,
                previous_state={
                    "match_id": match_id,
                    "winner_id": winner_id,
                    "winner_name": winner_name,
                    "loser_id": loser_id,
                    "loser_name": loser_name,
                    "timestamp": timestamp,
                },
                new_state={"result": "limited match deleted"},
                details=f"Removed limited match #{match_id}: {winner_name} vs {loser_name} ({timestamp})",
            )

            logger.info(
                f"Admin {ctx.author} (ID: {ctx.author.id}) removed limited match #{match_id}: {winner_name} vs {loser_name}"
            )

        except Exception as e:
            error_embed = discord.Embed(
                title="Limited Match Removal Failed",
                description=f"An error occurred: {str(e)}",
                color=discord.Color.red(),
            )
            await ctx.send(embed=error_embed)
            logger.error(f"remove_limited_match failed: {e}")

    @remove_limited_match.error
    async def remove_limited_match_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need administrator permissions to use this command.")
        elif isinstance(error, commands.BadArgument):
            await ctx.send("Invalid match ID. Please provide a valid number.")
        else:
            logger.error(f"remove_limited_match error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    @is_bot_admin()
    async def reset_limited_elo(self, ctx):
        """Admin command to reset all limited ELO ratings, match records, and arena runs."""
        try:
            # Capture counts for audit log
            elo_conn = sqlite3.connect("elo.db")
            elo_cur = elo_conn.cursor()
            elo_cur.execute("SELECT COUNT(*) FROM limited_elo")
            total_players = elo_cur.fetchone()[0]
            elo_conn.close()

            match_conn = sqlite3.connect("match_records.db")
            match_cur = match_conn.cursor()
            match_cur.execute("SELECT COUNT(*) FROM limited_match_records")
            total_matches = match_cur.fetchone()[0]
            match_cur.execute("SELECT COUNT(*) FROM limited_arena_runs")
            total_runs = match_cur.fetchone()[0]
            match_conn.close()

            # Wipe limited ELO
            elo_conn = sqlite3.connect("elo.db")
            elo_conn.execute("DELETE FROM limited_elo")
            elo_conn.commit()
            elo_conn.close()

            # Wipe limited match records and arena runs
            match_conn = sqlite3.connect("match_records.db")
            match_conn.execute("DELETE FROM limited_match_records")
            match_conn.execute("DELETE FROM limited_arena_runs")
            match_conn.execute("DELETE FROM limited_active_pairings")
            match_conn.commit()
            match_conn.close()

            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "reset_limited_elo",
                previous_state={
                    "total_players": total_players,
                    "total_matches": total_matches,
                    "total_runs": total_runs,
                },
                new_state={"result": "all limited data wiped"},
                details=f"Limited reset: {total_players} players, {total_matches} matches, {total_runs} runs deleted",
            )

            success_embed = discord.Embed(
                title="Limited Data Reset Complete",
                description=(
                    f"All limited format data has been cleared:\n"
                    f"• **{total_players}** limited ELO ratings reset\n"
                    f"• **{total_matches}** limited match records deleted\n"
                    f"• **{total_runs}** arena runs deleted\n"
                    f"• Active limited pairings cleared\n\n"
                    f"All limited tables are ready to use."
                ),
                color=discord.Color.green(),
            )
            await ctx.send(embed=success_embed)
            logger.info(
                f"Limited data reset completed by {ctx.author} (ID: {ctx.author.id})"
            )

        except Exception as e:
            error_embed = discord.Embed(
                title="Limited Reset Failed",
                description=f"An error occurred: {str(e)}",
                color=discord.Color.red(),
            )
            await ctx.send(embed=error_embed)
            logger.error(f"reset_limited_elo failed: {e}")

    @reset_limited_elo.error
    async def reset_limited_elo_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need administrator permissions to use this command.")
        else:
            logger.error(f"reset_limited_elo error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    @is_bot_admin()
    async def start_limited_season(self, ctx, *, season_name: str = None):
        """
        Start a new limited season. Archives current limited data and resets limited ELO.
        Does NOT affect the constructed season/event.
        Usage: !start_limited_season [season name]
        If no name is given, a name is required.
        """
        from services.limited_service import archive_limited_for_event, reset_limited_for_new_event
        from repositories.limited_repo import get_active_limited_event

        try:
            if not season_name:
                await ctx.send("Please provide a season name: `!start_limited_season <name>`")
                return

            # Use active limited event ID for archiving, or generate a synthetic one
            active_limited = get_active_limited_event()
            if active_limited:
                event_id = active_limited["event_id"]
            else:
                import time
                event_id = -int(time.time())

            # The ending season's top 8 has to be read before it is archived
            limited_seeded = limited_top_cut() if active_limited else []

            # Archive current limited data (also ends the active limited event)
            # Archive under the ENDING season's own name, not the new one
            archive_name = active_limited["event_name"] if active_limited else "Limited Season"
            limited_summary = archive_limited_for_event(event_id, archive_name)

            drafted = None
            if active_limited:
                drafted = await self._draft_limited_bracket(
                    active_limited["event_name"], limited_seeded, created_by=ctx.author.id
                )

            # Reset limited ELO and start a new limited event
            reset_limited_for_new_event(season_name)

            embed = discord.Embed(
                title="New Limited Season Started!",
                description="Limited data has been archived and ELO ratings reset.",
                color=discord.Color.green(),
            )

            if limited_summary:
                limited_top_str = (
                    "\n".join(
                        [f"  {i+1}. {name} ({elo} ELO)" for i, (name, elo) in enumerate(limited_summary["top_players"])]
                    ) or "No ranked players"
                )
                embed.add_field(
                    name="Archived Limited Season",
                    value=(
                        f"**Total Matches:** {limited_summary['total_matches']}\n"
                        f"**Arena Runs:** {limited_summary['total_runs']}\n"
                        f"**Ranked Players:** {limited_summary['total_players']}\n"
                        f"**Top 3:**\n{limited_top_str}"
                    ),
                    inline=False,
                )

            if drafted:
                embed.add_field(
                    name=f"Limited Top {LIMITED_TOP_CUT_SIZE}: {drafted['season_name']}",
                    value=self._limited_top_cut_text(drafted)[:1024],
                    inline=False,
                )

            embed.add_field(
                name="New Season",
                value="All limited ELO ratings have been reset to 1500.\nConstructed season is unaffected.",
                inline=False,
            )

            embed.set_footer(text=f"Started by {ctx.author.display_name}")
            await ctx.send(embed=embed)
            if drafted:
                await self._announce_limited_top_cut(drafted)

            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "start_limited_season",
                previous_state=limited_summary,
                new_state={"result": "limited season reset, constructed unaffected"},
                details=f"Limited season reset by {ctx.author.display_name}",
            )

            logger.info(f"Limited season started by {ctx.author} (ID: {ctx.author.id})")

        except Exception as e:
            error_embed = discord.Embed(
                title="Limited Season Start Failed",
                description=f"An error occurred: {str(e)}",
                color=discord.Color.red(),
            )
            await ctx.send(embed=error_embed)
            logger.error(f"start_limited_season failed: {e}")

    @start_limited_season.error
    async def start_limited_season_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need administrator permissions to use this command.")
        else:
            logger.error(f"start_limited_season error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    @is_bot_admin()
    async def rename_limited_season(self, ctx, *, new_name: str = None):
        """
        Rename the running limited season (or the latest one if none is running).
        Nothing else changes: ratings, games and runs stay as they are.
        Usage: !rename_limited_season <new name>
        """
        from repositories.limited_repo import (
            get_active_limited_event,
            get_latest_limited_event,
            rename_limited_event,
            sync_limited_archive_names,
        )

        new_name = (new_name or "").strip()
        if not new_name:
            await ctx.send("Please give the new name: `!rename_limited_season <new name>`")
            return
        if len(new_name) > 100:
            await ctx.send("That name is too long. Keep it to 100 characters or fewer.")
            return

        try:
            season = get_active_limited_event()
            running = season is not None
            if not season:
                season = get_latest_limited_event()
            if not season:
                await ctx.send("There is no limited season to rename yet.")
                return

            old_name = season["event_name"]
            rename_limited_event(season["event_id"], new_name)
            fixed = sync_limited_archive_names()

            embed = discord.Embed(
                title="Limited Season Renamed",
                description=f"**{old_name}** is now **{new_name}**.",
                color=discord.Color.green(),
            )
            if not running:
                embed.add_field(
                    name="Note",
                    value="No limited season is running, so the most recent one was renamed.",
                    inline=False,
                )
            if fixed:
                embed.add_field(
                    name="Past seasons",
                    value="Also fixed past seasons that were saved under the wrong name.",
                    inline=False,
                )
            embed.set_footer(text=f"Renamed by {ctx.author.display_name}")
            await ctx.send(embed=embed)

            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "rename_limited_season",
                previous_state={"event_id": season["event_id"], "event_name": old_name},
                new_state={"event_id": season["event_id"], "event_name": new_name},
                details=f"Limited season '{old_name}' renamed to '{new_name}' by {ctx.author.display_name}",
            )
        except Exception as e:
            await ctx.send(f"Couldn't rename the limited season: {e}")
            logger.error(f"rename_limited_season failed: {e}")

    @rename_limited_season.error
    async def rename_limited_season_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need administrator permissions to use this command.")
        else:
            logger.error(f"rename_limited_season error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    @is_bot_admin()
    async def restore_limited_decks(self, ctx):
        """
        Fill in card lists on past Limited seasons' runs from their saved deck
        links, then give those lists to the archived games. Safe to run again:
        runs that already have a list are skipped.
        Usage: !restore_limited_decks
        """
        from repositories.limited_repo import (
            archived_runs_missing_decks,
            copy_archived_run_decks_to_games,
            save_archived_run_deck,
        )
        from utils.deck_checker import scrape_Curosa

        def _has_list(raw):
            return bool(raw) and str(raw).strip() not in ("", "{}", "null")

        def _restore():
            missing = archived_runs_missing_decks()
            fetched, found, failed = {}, 0, 0
            for archive_id, url in missing:
                if url not in fetched:
                    try:
                        fetched[url] = scrape_Curosa(url, "deck_data_test.json")
                    except Exception as e:  # one bad link shouldn't stop the rest
                        logger.warning("restore_limited_decks: %s failed: %s", url, e)
                        fetched[url] = None
                    time.sleep(0.5)  # go easy on the deck sites
                deck = fetched[url]
                if _has_list(deck):
                    save_archived_run_deck(archive_id, deck)
                    found += 1
                else:
                    failed += 1
            return len(missing), found, failed, copy_archived_run_decks_to_games()

        await ctx.send("Restoring card lists on past Limited seasons. This can take a while...")
        try:
            total, found, failed, games = await asyncio.to_thread(_restore)
        except Exception as e:
            logger.error(f"restore_limited_decks failed: {e}")
            await ctx.send(f"Couldn't restore the Limited decks: {e}")
            return
        embed = discord.Embed(
            title="Limited Decks Restored",
            description=(f"Runs missing a card list: **{total}**\n"
                         f"Card lists found: **{found}**\n"
                         f"Links that no longer load: **{failed}**\n"
                         f"Archived game decks filled in: **{games}**"),
            color=discord.Color.green(),
        )
        embed.set_footer(text="The Meta Report's Limited tab shows them within 30 minutes.")
        await ctx.send(embed=embed)

    @restore_limited_decks.error
    async def restore_limited_decks_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need administrator permissions to use this command.")
        else:
            logger.error(f"restore_limited_decks error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    @is_bot_admin()
    async def end_limited_season(self, ctx):
        """
        End the active limited season and archive its data without starting a new one.
        Limited ELO is left as-is; the next !start_limited_season resets it.
        Does NOT affect the constructed season/event.
        Usage: !end_limited_season
        """
        from services.limited_service import archive_limited_for_event
        from repositories.limited_repo import get_active_limited_event

        try:
            active_limited = get_active_limited_event()
            if not active_limited:
                await ctx.send(
                    "No limited season is currently active. Use `!start_limited_season <name>` to begin one."
                )
                return

            event_id = active_limited["event_id"]
            event_name = active_limited["event_name"]
            # The top 8 has to be read before the season is archived
            limited_seeded = limited_top_cut()
            limited_summary = archive_limited_for_event(event_id, event_name)
            drafted = await self._draft_limited_bracket(
                event_name, limited_seeded, created_by=ctx.author.id
            )

            limited_top_str = (
                "\n".join(
                    [f"  {i+1}. {name} ({elo} ELO)" for i, (name, elo) in enumerate(limited_summary["top_players"])]
                ) or "No ranked players"
            )
            embed = discord.Embed(
                title=f"Limited Season Ended: {event_name}",
                description="Limited data has been archived. Constructed season is unaffected.",
                color=discord.Color.blue(),
            )
            embed.add_field(
                name="Final Results",
                value=(
                    f"**Total Matches:** {limited_summary['total_matches']}\n"
                    f"**Arena Runs:** {limited_summary['total_runs']}\n"
                    f"**Ranked Players:** {limited_summary['total_players']}\n"
                    f"**Top 3:**\n{limited_top_str}"
                ),
                inline=False,
            )
            embed.add_field(
                name=f"Limited Top {LIMITED_TOP_CUT_SIZE}",
                value=self._limited_top_cut_text(drafted)[:1024],
                inline=False,
            )
            embed.add_field(
                name="What's Next?",
                value=(
                    "No limited season is currently active.\n"
                    "Use `!start_limited_season <name>` to begin a new one (resets limited ELO to 1500)."
                ),
                inline=False,
            )
            embed.set_footer(text=f"Ended by {ctx.author.display_name}")
            await ctx.send(embed=embed)
            await self._announce_limited_top_cut(drafted)

            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "end_limited_season",
                previous_state={"event_id": event_id, "event_name": event_name},
                new_state=limited_summary,
                details=f"Limited season '{event_name}' ended by {ctx.author.display_name}",
            )
            logger.info(f"Limited season {event_id} ended by {ctx.author} (ID: {ctx.author.id})")

        except Exception as e:
            error_embed = discord.Embed(
                title="Limited Season End Failed",
                description=f"An error occurred: {str(e)}",
                color=discord.Color.red(),
            )
            await ctx.send(embed=error_embed)
            logger.error(f"end_limited_season failed: {e}")

    @end_limited_season.error
    async def end_limited_season_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need administrator permissions to use this command.")
        else:
            logger.error(f"end_limited_season error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    async def admin_start_run(self, ctx, player: discord.Member = None, deck_url: str = None):
        """Admin command to manually start a limited arena run for a player. Usage: !admin_start_run @player <deck_url>"""
        DRAFT_SORCERY_ROLE_ID = 1499801776772354160

        is_admin = False
        if ctx.author.guild_permissions.administrator:
            is_admin = True
        elif any(role.id == config.BOT_ADMIN_ROLE_ID for role in ctx.author.roles):
            is_admin = True
        elif any(role.id == config.JUDGE_ROLE_ID for role in ctx.author.roles):
            is_admin = True
        elif any(role.id == DRAFT_SORCERY_ROLE_ID for role in ctx.author.roles):
            is_admin = True

        if not is_admin:
            await ctx.send("You don't have permission to use this command.")
            return

        if player is None or deck_url is None:
            await ctx.send("Usage: `!admin_start_run @player <deck_url>`")
            return

        if player.bot:
            await ctx.send("Cannot start runs for bots!")
            return

        try:
            display_name = player.global_name or player.display_name
            run = start_arena_run(player.id, display_name, deck_url)

            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "admin_start_run",
                new_state={"run_id": run["run_id"], "player_id": player.id, "deck_url": deck_url},
                details=f"Admin started arena run #{run['run_id']} for {display_name} (ID: {player.id})",
            )

            embed = discord.Embed(
                title="Arena Run Started",
                description=(
                    f"Started a new limited arena run for {player.mention}\n"
                    f"• **Run ID:** {run['run_id']}\n"
                    f"• **Deck:** {deck_url}\n"
                    f"• **Starting ELO:** {run['starting_elo']}"
                ),
                color=discord.Color.green(),
            )
            await ctx.send(embed=embed)
            logger.info(f"Admin {ctx.author} started arena run #{run['run_id']} for {display_name} (ID: {player.id})")

        except ValueError as e:
            await ctx.send(f"Cannot start run: {e}")
        except Exception as e:
            await ctx.send(f"Error starting run: {e}")
            logger.error(f"admin_start_run failed: {e}")

    @admin_start_run.error
    async def admin_start_run_error(self, ctx, error):
        logger.error(f"admin_start_run error: {error}")
        await ctx.send(f"An error occurred: {error}")

    @commands.command()
    async def admin_end_run(self, ctx, player: discord.Member = None):
        """Admin command to end a player's active limited arena run (no ELO penalty). Usage: !admin_end_run @player"""
        DRAFT_SORCERY_USER_ID = 247563860746305536
        DRAFT_SORCERY_ROLE_ID = 1327381365548134470

        is_admin = False
        if ctx.author.id == DRAFT_SORCERY_USER_ID:
            is_admin = True
        elif ctx.author.guild_permissions.administrator:
            is_admin = True
        elif any(role.id == config.BOT_ADMIN_ROLE_ID for role in ctx.author.roles):
            is_admin = True
        elif any(role.id == config.JUDGE_ROLE_ID for role in ctx.author.roles):
            is_admin = True
        elif any(role.id == DRAFT_SORCERY_ROLE_ID for role in ctx.author.roles):
            is_admin = True

        if not is_admin:
            await ctx.send("You don't have permission to use this command.")
            return

        if player is None:
            await ctx.send("Usage: `!admin_end_run @player`")
            return

        if player.bot:
            await ctx.send("Cannot end runs for bots!")
            return

        active_run = get_active_arena_run(player.id)
        if not active_run:
            await ctx.send(f"{player.mention} does not have an active limited arena run.")
            return

        try:
            display_name = player.global_name or player.display_name
            run_summary = close_arena_run(player.id)

            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "admin_end_run",
                target_id=player.id,
                target_name=display_name,
                previous_state={"run_id": active_run["run_id"], "wins": active_run["wins"], "losses": active_run["losses"]},
                new_state={"status": "closed"},
                details=f"Admin ended arena run #{active_run['run_id']} for {display_name} (ID: {player.id})",
            )

            embed = discord.Embed(
                title="Arena Run Ended",
                description=(
                    f"Ended the active limited arena run for {player.mention}\n"
                    f"• **Run ID:** {active_run['run_id']}\n"
                    f"• {run_summary}\n"
                    f"*No ELO penalties applied.*"
                ),
                color=discord.Color.orange(),
            )
            embed.set_footer(text=f"Ended by {ctx.author.display_name}")
            await ctx.send(embed=embed)
            logger.info(f"Admin {ctx.author} ended arena run #{active_run['run_id']} for {display_name} (ID: {player.id})")

            await self.update_limited_leaderboard()

        except ValueError as e:
            await ctx.send(f"Cannot end run: {e}")
        except Exception as e:
            await ctx.send(f"Error ending run: {e}")
            logger.error(f"admin_end_run failed: {e}")

    @admin_end_run.error
    async def admin_end_run_error(self, ctx, error):
        logger.error(f"admin_end_run error: {error}")
        await ctx.send(f"An error occurred: {error}")

    @commands.command()
    async def eligible_for_masters_braket(self, ctx):
        """Show top 16 ELO players who have one of the required roles."""
        import sqlite3

        ROLE_IDS = config.MASTERS_ROLE_IDS

        if ctx.guild is None:
            await ctx.send("This command must be run inside a server (guild).")
            return

        try:
            conn = sqlite3.connect("elo.db")
            cur = conn.cursor()
            cur.execute(
                "SELECT user_id, user_display_name, online_elo FROM overall_standings ORDER BY online_elo DESC"
            )
            rows = _settled_lifetime(cur.fetchall())
            conn.close()

            eligible = []
            for user_id, display_name, elo in rows:
                try:
                    uid = int(user_id)
                except Exception:
                    continue
                member = ctx.guild.get_member(uid)
                if not member:
                    continue
                if any(r.id in ROLE_IDS for r in member.roles):
                    mention = member.mention
                    name = display_name or (member.global_name or member.display_name)
                    eligible.append((elo, mention, name))
                if len(eligible) >= 16:
                    break

            if not eligible:
                await ctx.send("No eligible players found with the required role.")
                return

            lines = [
                f"**{i + 1}.** {mention} \u2014 **{elo}** ELO ({name})"
                for i, (elo, mention, name) in enumerate(eligible)
            ]

            embed = discord.Embed(
                title="Eligible for Masters Bracket \u2014 Top 16 with required role",
                description="\n".join(lines),
                color=discord.Color.purple(),
            )
            embed.set_footer(
                text=f"Role requirement: IDs {', '.join(str(r) for r in config.MASTERS_ROLE_IDS)}"
            )
            await ctx.send(embed=embed)
        except Exception as e:
            logger.error(f"eligible_for_masters_braket error: {e}")
            await ctx.send("Error fetching eligible players. See logs for details.")

    @commands.command(name="top_16_free_entry")
    async def top_16_free_entry(self, ctx):
        """Show top 16 ELO players (no role requirement)."""
        import sqlite3

        try:
            conn = sqlite3.connect("elo.db")
            cur = conn.cursor()
            cur.execute(
                "SELECT user_id, user_display_name, online_elo FROM overall_standings ORDER BY online_elo DESC"
            )
            rows = _settled_lifetime(cur.fetchall())
            conn.close()

            if not rows:
                await ctx.send("No ELO standings available.")
                return

            ROLE_IDS = config.MASTERS_ROLE_IDS

            lines = []
            count = 0
            for user_id, display_name, elo in rows:
                if count >= 16:
                    break

                mention = None
                display = display_name or ""
                try:
                    uid = int(user_id)
                except Exception:
                    uid = None

                # If member exists in this guild and has any excluded role, skip them
                if ctx.guild and uid:
                    member = ctx.guild.get_member(uid)
                    if member:
                        if any(r.id in ROLE_IDS for r in member.roles):
                            continue
                        mention = member.mention
                        display = display_name or (member.display_name or member.name)

                if not mention:
                    # If user not in guild, assume they don't have the excluded roles and include them
                    mention = display or str(user_id)

                count += 1
                lines.append(f"**{count}.** {mention} \u2014 **{elo}** ELO ({display})")

            embed = discord.Embed(
                title="Top 16 \u2014 Eligible (without specified roles)",
                description="\n".join(lines) if lines else "No eligible players found.",
                color=discord.Color.gold(),
            )
            embed.set_footer(text=f"Requested by {ctx.author.display_name}")
            await ctx.send(embed=embed)
        except Exception as e:
            logger.error(f"top16 error: {e}")
            await ctx.send("Error fetching top 16. See logs for details.")

    @commands.command()
    @is_bot_admin()
    async def remove_player(self, ctx, user: discord.Member = None):
        """Remove a player and revert all ELO changes from their matches. Usage: !remove_player @user"""
        if user is None:
            await ctx.send("Please mention a user. Usage: `!remove_player @user`")
            return
        if user.bot:
            await ctx.send("Cannot remove bots!")
            return

        try:
            user_name = user.global_name or user.display_name
            result = remove_player_service(user.id, user_name)

            embed = discord.Embed(
                title="Player Removed",
                description=f"**Player:** {user.mention} ({user_name})",
                color=discord.Color.orange(),
            )
            embed.add_field(
                name="Matches Deleted",
                value=f"{result['matches_deleted']} ranked match(es)",
                inline=False,
            )

            adjustments_made = result["adjustments_made"]
            if adjustments_made:
                adjustments_text = "\n".join(adjustments_made[:10])
                if len(adjustments_made) > 10:
                    adjustments_text += f"\n... and {len(adjustments_made) - 10} more"
                embed.add_field(name="ELO Adjustments", value=adjustments_text, inline=False)
            else:
                embed.add_field(
                    name="ELO Adjustments",
                    value="No ELO data to revert (matches may have been missing ELO change data)",
                    inline=False,
                )

            embed.add_field(
                name="Player ELO Removed",
                value="Yes" if result["player_removed"] else "Player was not in ELO standings",
                inline=False,
            )
            embed.set_footer(text=f"Removed by {ctx.author.display_name}")
            await ctx.send(embed=embed)
            await self.update_leaderboard()

            log_admin_action(
                ctx.author.id,
                ctx.author.display_name,
                "remove_player",
                target_id=user.id,
                target_name=user_name,
                previous_state={
                    "matches": result["matches_deleted"],
                    "opponents_adjusted": len(adjustments_made),
                },
                new_state={"result": "player removed"},
                details=f"Removed player {user_name}: {result['matches_deleted']} matches deleted, {len(adjustments_made)} opponents adjusted",
            )
        except ValueError as e:
            await ctx.send(str(e))
        except Exception as e:
            error_embed = discord.Embed(
                title="Player Removal Failed",
                description=f"An error occurred: {str(e)}",
                color=discord.Color.red(),
            )
            await ctx.send(embed=error_embed)
            logger.error(f"Remove player failed: {e}")

    @remove_player.error
    async def remove_player_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need administrator permissions to use this command.")
        else:
            logger.error(f"remove_player error: {error}")
            await ctx.send(f"An error occurred: {error}")

    @commands.command()
    async def forfeit(self, ctx):
        """Forfeit your active limited arena run. Usage: !forfeit"""
        user_id = ctx.author.id

        # Check if the user has an active arena run
        active_run = get_active_arena_run(user_id)
        if not active_run:
            await ctx.send("You don't have an active limited arena run to forfeit.")
            return

        try:
            forfeit_summary = forfeit_arena_run(user_id)
            await ctx.send(f"💀 **Arena Run Forfeited**\n\n{forfeit_summary}")
            logger.info(f"User {ctx.author} ({user_id}) forfeited their limited arena run")
        except ValueError as e:
            await ctx.send(f"Could not forfeit: {e}")
        except Exception as e:
            await ctx.send("An error occurred while forfeiting your run.")
            logger.error(f"Forfeit command failed for {ctx.author} ({user_id}): {e}")


_SKILL_QUEUE_NAMES = {"ranked": "Ranked", "unranked": "Unranked", "testing": "Casual"}


def skill_match_text(on, start_gap=120, max_gap=400, everyone=()):
    """What the bot says about a player's "Skill matching" setting and range.

    ``everyone``: queues where it is on for this player only because an admin
    turned it on for everyone (they never turned it off themselves).
    """
    if everyone and not on:
        names = " and ".join(_SKILL_QUEUE_NAMES.get(q, q) for q in everyone)
        return (
            f"🎯 Skill matching is **on for everyone in {names}**, so it's on for you there: "
            f"within {start_gap} points at first, widening by 10 every 10 seconds you wait, up to "
            f"{max_gap}. Change your range with `!skill_match range <start> <max>`, or turn it off "
            "for yourself with `!skill_match off`."
        )
    if on:
        return (
            "🎯 Skill matching is **on** (test). In Ranked and Casual you're paired with players near "
            f"your rating: within {start_gap} points at first, widening by 10 every 10 seconds "
            f"you wait, up to {max_gap}. Waits may be a little longer. Change your range with "
            "`!skill_match range <start> <max>` or on your profile Queue Settings (it shows an "
            "estimated wait). Turn it off with `!skill_match off`."
        )
    return (
        "Skill matching is **off**. In Ranked and Casual you're paired with the next player in the "
        f"queue, whatever their rating. Your range when on: {start_gap} up to {max_gap}. "
        "Turn it on with `!skill_match on`."
    )


def tag_me_text(tag_me):
    """What the bot says about a player's "Tag me" setting."""
    if tag_me:
        return (
            "🔔 Tag me is **on**. When you're matched, the announcement in the LFG "
            "channel pings you. Turn it off with `!tag_me off`."
        )
    return (
        "🔕 Tag me is **off**. When you're matched, the LFG channel announcement still "
        "names you but won't ping you. Your match DM still comes as usual. "
        "Turn it back on with `!tag_me on`."
    )
