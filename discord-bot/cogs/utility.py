import datetime
import discord
from discord import app_commands
from discord.ext import commands
import logging
import random
import re
from types import SimpleNamespace

from utils.checks import check_is_admin, is_bot_admin

logger = logging.getLogger("discord_bot")

MESSAGE_LINK = re.compile(r"/channels/(\d+)/(\d+)/(\d+)")
MESSAGE_ID = re.compile(r"\d{15,21}")


class GiveawayError(Exception):
    """A giveaway problem to show the person who ran the command."""


class UtilityCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.command(name="help")
    async def show_help(self, ctx):
        """Show all available commands and their descriptions"""
        embed = discord.Embed(
            title="📖 Summit Bot Commands",
            description="Quick reference for all available commands:",
            color=discord.Color.blue(),
        )

        # LFG System
        embed.add_field(
            name="🎮 Looking For Game",
            value=(
                "`!challenge @user` - Challenge a player\n"
                "➡️ Use `!lfg_help` for details"
            ),
            inline=False,
        )

        # Rankings & Stats
        embed.add_field(
            name="📊 Rankings & Stats",
            value=(
                "`!rank` - Check your Elo ranking\n"
                "`!leaderboard` - View top 10 rankings"
            ),
            inline=False,
        )

        # Fun System
        embed.add_field(
            name="💨 Fart Game",
            value=(
                "`!fart` `!fart_gift` `!fartrank`\n"
                "`!fartprediction` `!fart_shop`\n"
                "➡️ Use `!helpfart` for details"
            ),
            inline=False,
        )

        # Shop
        embed.add_field(
            name="🛒 Item Shop",
            value=(
                "`!fart_shop` `!blue_shell` `!red_shell`\n"
                "`!green_shell` `!banana` `!star`"
            ),
            inline=False,
        )

        # Dust Codes
        embed.add_field(
            name="Dust Codes",
            value=(
                "`!donatedust` - Donate a dust code (DM only)\n"
                "Codes drop randomly after matches!"
            ),
            inline=False,
        )

        # Utility
        embed.add_field(
            name="🛠️ Utility",
            value=(
                "`!help` - This message\n"
                "`!list_commands` - Full command list"
            ),
            inline=False,
        )

        # Admin Commands
        embed.add_field(
            name="🔧 Admin Commands",
            value="`!admin_help` - View admin commands (requires administrator, Bot Admin, or Judge role)",
            inline=False,
        )

        embed.set_footer(text="Use !list_commands for the complete detailed list")

        await ctx.send(embed=embed)

    @commands.command()
    async def list_commands(self, ctx):
        """List all available bot commands."""
        embed = discord.Embed(
            title="📋 Summit Discord Bot Commands",
            description="Here's a complete list of all available commands:",
            color=discord.Color.blurple(),
        )

        # LFG System Commands
        embed.add_field(
            name="🎮 Looking For Game (LFG)",
            value=(
                "`!lfg_help` - Learn how to use the LFG system\n"
                "`!check_lfg` - Check who's in queue\n"
                "`!challenge @user` - Challenge specific player"
            ),
            inline=False,
        )

        # Rankings & Stats Commands
        embed.add_field(
            name="📊 Rankings & Statistics",
            value=(
                "`!rank` - Check your Elo ranking\n"
                "`!leaderboard` - View top 10 Elo rankings"
            ),
            inline=False,
        )

        # Dust Code System
        embed.add_field(
            name="Dust Codes",
            value=(
                "`!donatedust 11111 22222 33333 44444` - Donate a dust code (DM only)\n"
                "`!dustcodes` - Check remaining codes (admin only)\n"
                "Dust codes drop randomly after confirmed matches. One per player per season."
            ),
            inline=False,
        )

        # Utility Commands
        embed.add_field(
            name="🛠️ Utility",
            value=(
                "`!help` - Show help message\n"
                "`!list_commands` - Show this command list"
            ),
            inline=False,
        )

        # Fun & Fart System Commands
        embed.add_field(
            name="🎲 Fun System",
            value=(
                "Daily Actions:\n"
                "`!fart` - Roll for daily fart points\n"
                "`!fart_gift @user` - Roll your daily fart for someone else (once/season per player)\n"
                "`!fartprediction` - Predict fart type for 2x points\n"
                "`!bullfart` - Get bonus points (once/week, separate from !fart)\n\n"
                "Shop & Items:\n"
                "`!fart_shop` - View available items\n"
                "`!blue_shell` - Hit leader with 6d20/2 (20 pts, once/day)\n"
                "`!red_shell` - Hit player in front with 3d20/2 (10 pts)\n"
                "`!green_shell` - Hit random front player\n"
                "`!banana` - Hit random player behind\n"
                "`!star` - Get 72h protection (10% pts, once/week)\n\n"
                "Scores & Stats:\n"
                "`!fartrank` - Check your score and ranking\n"
                "`!fartleaderboard` - View top 5 farters\n"
                "`!helpfart` - View detailed fart commands"
            ),
            inline=False,
        )

        # Leader-Only Commands
        embed.add_field(
            name="👑 Leader Commands",
            value=(
                "`!fartlord` - Make grand proclamation\n"
                "`!taxes` - Take 20% from everyone, give to fartlord (once per reign)\n"
                "`!wealth` - Redistribute 50% from top 5 (once per reign)"
            ),
            inline=False,
        )

        # Admin Commands
        embed.add_field(
            name="🔧 Admin Commands",
            value=(
                "`!admin_help` - View all admin commands with details\n"
                "`!admin_report @winner @loser` - Manually report match (Avatar mode: `/admin-report`)\n"
                "`!spot_elo_reset @user [elo] [avatar]` - Set user's ELO (Avatar mode needs the avatar)\n"
                "`!give_ticket @user` - Give this season's ticket role, keep their stats\n"
                "`!correct_match <id>` - Flip outcome & recalculate ELO\n"
                "`!remove_match <id>` - Remove match & revert ELO\n"
                "`!remove_player @user` - Remove player from rankings\n"
                "`!reset_elo` - ⚠️ Reset all ELO & match history"
            ),
            inline=False,
        )

        # Command Usage Notes
        embed.add_field(
            name="📝 Notes",
            value=(
                "• Most commands work in DMs for privacy\n"
                "• `!challenge` must be used in #lfg channel\n"
                "• Fun system commands have daily/weekly limits\n"
                "• Admin commands require administrator, Bot Admin, or Judge role\n"
                "• Use specific help commands (`!lfg_help`, `!helpfart`, `!admin_help`) for details"
            ),
            inline=False,
        )

        embed.set_footer(text="For more details about any command, use !help [command]")

        await ctx.send(embed=embed)
        logger.info(f"Commands list requested by {ctx.author}")

    @commands.command()
    @is_bot_admin()
    async def giveaway(self, ctx, target: str = "24", emoji: str = None):
        """
        Admin-only: Pick a random giveaway winner.
        Usage: !giveaway <message link or ID> [emoji] - from a message's reactions
               !giveaway [hours] - from users who posted in this channel (default 24)
        """
        if MESSAGE_LINK.search(target) or MESSAGE_ID.fullmatch(target):
            try:
                content, embed = await self._draw_from_reactions(
                    ctx.guild, ctx.channel, ctx.author, target, emoji
                )
                await ctx.send(content=content, embed=embed)
            except GiveawayError as e:
                await ctx.send(f"❌ {e}")
            except discord.HTTPException as e:
                logger.error(f"Reaction giveaway by {ctx.author} failed: {e}")
                await ctx.send(f"❌ Discord wouldn't let me do that: {e}")
            return
        try:
            hours = float(target)
        except ValueError:
            await ctx.send(
                "Usage: `!giveaway <message link or ID> [emoji]` to draw from a message's "
                "reactions, or `!giveaway [hours]` to draw from recent posters."
            )
            return

        cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=hours)
        await ctx.send(f"🎉 Searching for participants from the last {hours} hour(s)... This may take a moment.")

        # Dictionary to store unique users with their display names
        participants = {}

        try:
            # Search through channel history within the time window
            async for message in ctx.channel.history(after=cutoff, limit=None):
                # Skip bots
                if message.author.bot:
                    continue
                if message.author.id not in participants:
                    participants[message.author.id] = message.author.display_name

            if not participants:
                await ctx.send(
                    f"❌ No participants found! No one posted in this channel in the last {hours} hour(s)."
                )
                logger.info(f"Giveaway by {ctx.author} found no participants")
                return

            # Convert to list format
            participant_list = [
                {"user_id": user_id, "display_name": display_name}
                for user_id, display_name in participants.items()
            ]

            total_participants = len(participant_list)

            # Randomly pick a winner
            winner = random.choice(participant_list)
            winner_id = winner["user_id"]
            winner_name = winner["display_name"]

            # Create announcement embed
            embed = discord.Embed(
                title="🎉 GIVEAWAY WINNER! 🎉",
                description=f"Congratulations to our winner!",
                color=discord.Color.gold(),
            )

            embed.add_field(name="Winner", value=f"<@{winner_id}>", inline=False)

            embed.add_field(
                name="Total Participants",
                value=f"{total_participants} users",
                inline=False,
            )

            embed.add_field(
                name="Time Window",
                value=f"Last {hours} hour(s)",
                inline=False,
            )

            embed.add_field(
                name="Next Steps",
                value=f"<@{winner_id}>, please message <@{ctx.author.id}> to claim your prize!",
                inline=False,
            )

            embed.set_footer(text=f"Giveaway conducted by {ctx.author.display_name}")

            await ctx.send(embed=embed)
            logger.info(
                f"Giveaway by {ctx.author}: Winner {winner_name} ({winner_id}) "
                f"from {total_participants} participants (last {hours}h)"
            )

        except discord.Forbidden:
            await ctx.send(
                "❌ I don't have permission to read message history in this channel."
            )
            logger.error(f"Giveaway by {ctx.author} failed: Missing permissions")
        except Exception as e:
            await ctx.send(f"❌ An error occurred while running the giveaway: {e}")
            logger.error(f"Giveaway error: {e}")

    @app_commands.command(
        name="giveaway",
        description="🔧 [ADMIN] Pick a random giveaway winner from a message's reactions",
    )
    @app_commands.describe(
        message="Link to the giveaway message (or its ID, if you're in the same channel)",
        emoji="Only count this reaction (leave empty to count them all)",
    )
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def giveaway_slash(
        self, interaction: discord.Interaction, message: str, emoji: str = None
    ):
        # Problems stay private; the winner is a normal channel message, because
        # a mention in the answer to a deferred command doesn't notify anyone.
        await interaction.response.defer(ephemeral=True)
        if not check_is_admin(SimpleNamespace(author=interaction.user)):
            await interaction.followup.send(
                "You need administrator permissions to use this command.", ephemeral=True
            )
            return
        try:
            content, embed = await self._draw_from_reactions(
                interaction.guild, interaction.channel, interaction.user, message, emoji
            )
            await interaction.channel.send(content=content, embed=embed)
        except GiveawayError as e:
            await interaction.followup.send(f"❌ {e}", ephemeral=True)
        except discord.HTTPException as e:
            logger.error(f"Reaction giveaway by {interaction.user} failed: {e}")
            await interaction.followup.send(f"❌ Discord wouldn't let me do that: {e}", ephemeral=True)
        else:
            await interaction.followup.send("✅ Winner picked.", ephemeral=True)

    async def _find_message(self, guild, channel, target):
        """The message behind a link, or behind an ID in `channel`."""
        link = MESSAGE_LINK.search(target)
        if link:
            guild_id, channel_id, message_id = map(int, link.groups())
            if guild_id != guild.id:
                raise GiveawayError("That message is from another server.")
        elif MESSAGE_ID.fullmatch(target.strip()):
            channel_id, message_id = channel.id, int(target)
        else:
            raise GiveawayError("Give me a message link or a message ID.")
        try:
            if channel_id != channel.id:
                channel = guild.get_channel_or_thread(channel_id) or await guild.fetch_channel(channel_id)
            return await channel.fetch_message(message_id)
        except (discord.NotFound, discord.Forbidden, discord.InvalidData, AttributeError):
            if link:
                raise GiveawayError(
                    "I couldn't open that message. Check the link, and that I can see that channel."
                )
            raise GiveawayError(
                "I couldn't find that message in this channel. If it's in another channel, "
                "use its link instead (right-click the message > Copy Message Link)."
            )

    async def _draw_from_reactions(self, guild, channel, runner, target, emoji=None):
        """Pick a winner from the people who reacted; returns (content, embed).

        Each person gets one entry however many reactions they left. Bots,
        whoever posted the giveaway and whoever runs the draw are left out.
        """
        message = await self._find_message(guild, channel, target)
        left_out = {message.author.id, runner.id}
        entrants = set()
        for reaction in message.reactions:
            if emoji and str(reaction.emoji) != emoji.strip():
                continue
            async for user in reaction.users():
                if not user.bot and user.id not in left_out:
                    entrants.add(user.id)

        # Draw in random order, skipping anyone who has left the server.
        winner = None
        for user_id in random.SystemRandom().sample(sorted(entrants), len(entrants)):
            try:
                winner = await guild.fetch_member(user_id)
                break
            except discord.NotFound:
                continue
        if winner is None:
            which = f"{emoji} reactions" if emoji else "reactions"
            raise GiveawayError(f"No one to pick from: I found no {which} from members on that message.")

        embed = discord.Embed(
            title="🎉 GIVEAWAY WINNER! 🎉",
            description=f"Congratulations {winner.mention}!",
            color=discord.Color.gold(),
        )
        embed.add_field(name="Entries", value=str(len(entrants)), inline=True)
        embed.add_field(name="Giveaway", value=f"[Original message]({message.jump_url})", inline=True)
        embed.add_field(
            name="Next Steps",
            value=f"{winner.mention}, please message {runner.mention} to claim your prize!",
            inline=False,
        )
        embed.set_footer(text=f"Giveaway conducted by {runner.display_name}")
        logger.info(
            f"Reaction giveaway by {runner} on message {message.id}: "
            f"winner {winner} ({winner.id}) from {len(entrants)} entrants"
        )
        # Mentions inside an embed don't notify, so name the winner in the text too.
        return winner.mention, embed


async def setup(bot):
    await bot.add_cog(UtilityCog(bot))
