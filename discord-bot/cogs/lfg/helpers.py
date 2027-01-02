"""Utility functions for the LFG system."""

import re
import logging

import discord

import config
from utils.database import check_milestone

logger = logging.getLogger("discord_bot")

# URL pattern for scrubbing URLs from public fallback channel messages
_URL_PATTERN = re.compile(r"<?https?://[^\s>]+>?")

# Channel where a player asks for a mis-reported result to be fixed.  The live
# config file predates this setting, so fall back to the Summit server channel.
MATCH_CORRECTION_CHANNEL_ID = getattr(
    config, "MATCH_CORRECTION_CHANNEL_ID", 1456299008023728302
)


def scrub_urls(text: str) -> str:
    """Remove URLs from a message to avoid leaking deck links in public channels."""
    return _URL_PATTERN.sub("[link removed]", text)


def correction_tip(match_id=None, match_type=None) -> str:
    """The one place that tells players how to fix a wrongly reported result.

    Pass ``match_id`` wherever the match is already recorded so the command
    can be copied as-is; before that there is no id yet to name.
    Precon and Limited games have their own ids, so they get their own (admin)
    commands: ``!correct_match`` on a Limited id finds an unrelated Constructed
    game with the same number.
    """
    match_ref = match_id if match_id else "<match id>"
    if match_type == "precon":
        return (
            f"🛠️ **Wrong result reported?** Ask an admin in <#{MATCH_CORRECTION_CHANNEL_ID}> to run "
            f"`!remove_precon_match {match_ref}` — the game comes off the LM/FM ladder and "
            f"everyone's ratings are recalculated."
        )
    if match_type == "limited":
        return (
            f"🛠️ **Wrong result reported?** Ask an admin in <#{MATCH_CORRECTION_CHANNEL_ID}> to run "
            f"`!correct_limited_match {match_ref}` (Limited games have their own ids, so "
            f"`!correct_match` can't find them) — Limited ELO is recalculated.\n"
            f"🗑️ **Match shouldn't count?** Ask them for `!remove_limited_match {match_ref}` instead."
        )
    return (
        f"🛠️ **Wrong result reported?** Run `!correct_match {match_ref}` in "
        f"<#{MATCH_CORRECTION_CHANNEL_ID}> — the other player confirms the fix "
        f"and ELO is recalculated.\n"
        f"🗑️ **Match shouldn't count?** Run `!remove_match {match_ref}` there "
        f"instead — the other player confirms and the match is removed."
    )


def limited_id_hint(match_id) -> str:
    """Added when ``!correct_match`` refuses an id: it may be a Limited game's."""
    return (
        f"\nIf #{match_id} is a Limited game, an admin needs "
        f"`!correct_limited_match {match_id}` instead (Limited games have their own ids)."
    )


def outstanding_match_tip() -> str:
    """Tip for a message about a match that is already recorded.

    "Report Last Match" only ever hands back buttons for a pairing that is
    still active, so it cannot reopen the match this message is about - it is
    there for a different match the player has yet to report.
    """
    return (
        f"💡 **Another match still unreported?** Click "
        f"**📋 Report Last Match** in <#{config.LFG_CHANNEL_ID}> for its buttons."
    )


_MATCH_TYPE_PRESENTATION = {
    "limited": ("🎲", "Limited"),
    "ranked": ("⚔️", "Ranked"),
    "unranked": ("🎯", "Competitive Unranked"),
    "dragonlord": ("🐉", "Dragonlord Only"),
    "rumble": ("💥", "Rumble"),
    "points": ("📊", "Rumble (Omens)"),
    "precon": ("🧙", "Precon (LM/FM)"),
}
_CASUAL_PRESENTATION = ("⭐", "Casual")


def match_type_presentation(match_type):
    """Return the (emoji, label) pair every message for this match type uses."""
    return _MATCH_TYPE_PRESENTATION.get(match_type or "ranked", _CASUAL_PRESENTATION)


# Queues whose name reads better from the presentation label than from the
# capitalized internal type ("Dragonlord Only", not "Dragonlord").
_PRESENTATION_NAMED_QUEUES = ("points", "precon", "unranked", "dragonlord")


def queue_display_name(queue_type):
    """The queue's name in "You're already in the ... queue!" style messages."""
    if queue_type in _PRESENTATION_NAMED_QUEUES:
        return match_type_presentation(queue_type)[1]
    return (queue_type or "ranked").capitalize()


def deck_text_if_private(interaction, deck_text: str) -> str:
    """Keep a deck line only where it stays private, i.e. in a bot DM.

    A match card normally lives in the player's DMs, but for players who
    block DMs it lives in the public fallback channel instead - and a reply
    there is visible to everyone, so the deck list has to be left out.
    """
    return deck_text if interaction.guild is None else ""


def generate_milestone_message(count: int) -> str:
    """Milestone announcement text with PLAYER1/PLAYER2 placeholders for mentions."""
    return (
        f"From the nothingness between worlds, I carve the rune of {count} into the void itself. "
        f"PLAYER1 and PLAYER2, your deeds echo even here, in the nothing."
    )


def generate_ladder_challenge_announcement(underdog_won: bool, winner_name: str, loser_name: str, stakes_multiplier: str) -> str:
    """Ladder challenge announcement text with WINNER/LOSER placeholders for mentions."""
    if underdog_won:
        return f"Nice one! WINNER takes down Top 16 player LOSER in the Ladder Challenge! {stakes_multiplier} ELO stakes applied."
    return f"WINNER holds strong against LOSER in the Ladder Challenge! {stakes_multiplier} ELO stakes applied."


async def send_milestone_announcement(
    bot, winner_id: int, loser_id: int, match_id: int
):
    """
    Check if we hit a milestone and send an announcement if so.

    Args:
        bot: The Discord bot instance
        winner_id: The ID of the winning player
        loser_id: The ID of the losing player
        match_id: The match ID that was just recorded
    """
    milestone = check_milestone(match_id)
    if milestone:
        try:
            channel = bot.get_channel(config.MILESTONE_CHANNEL_ID)
            if channel:
                # Replace placeholders with actual mentions
                message = generate_milestone_message(milestone)
                # Website-only players (Google logins) have nobody to mention
                from utils.player_ids import player_mention
                message = message.replace("PLAYER1", player_mention(winner_id, "a Summit website player"))
                message = message.replace("PLAYER2", player_mention(loser_id, "a Summit website player"))
                embed = discord.Embed(
                    title=f"Match Milestone: {milestone} Games!",
                    description=message,
                    color=discord.Color.gold(),
                )
                embed.set_footer(text="Sorcery: Contested Realm")
                await channel.send(embed=embed)
                logger.info(f"Sent milestone announcement for {milestone} matches!")
            else:
                logger.warning(
                    f"Could not find milestone channel {config.MILESTONE_CHANNEL_ID}"
                )
        except Exception as e:
            logger.error(f"Error sending milestone announcement: {e}")
