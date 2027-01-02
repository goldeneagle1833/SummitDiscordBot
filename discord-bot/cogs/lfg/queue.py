import asyncio
import discord
import random
import datetime
import hashlib
import logging
import sqlite3
import time

import config
from repositories.tag_me_repo import send_with_tag_me
from cogs.lfg.state import (
    lfg_queue,
    lfg_queue_lock,
    REPAIR_COOLDOWN_SECONDS,
    forget_paired,
    note_open_table,
    close_open_table,
    open_table_for,
    seconds_left_on_hold,
    mark_paired,
    seconds_until_can_pair_again,
    matching_web_users,
    paired_since,
    pending_web_matches,
)
from cogs.lfg.voice_offer import offer_no_voice_game
from cogs.lfg.queue_definitions import queue_definition, queue_is_enabled
from cogs.lfg.helpers import correction_tip, match_type_presentation, queue_display_name
from cogs.lfg.voice import (
    DEFAULT_VOICE,
    VOICE,
    VOICE_LABELS,
    NO_VOICE,
    WILL_PLAY_NO_VOICE,
    WILL_PLAY_VOICE,
    VOICE_HOLD_SECONDS,
    entry_voice_flexible,
    is_legacy_either,
    normalize_voice_preference,
    queue_has_voice_choice,
    resolve_match_voice,
    voice_choice_from_checkboxes,
    voice_choice_label,
)
from cogs.lfg.persistent_confirm import create_match_card_view, update_match_card_message_ref
from cogs.lfg.pairing_messages import (
    WEB_MATCH_TTL_SECONDS,
    PairingPlayer,
    announce_pairing,
    ladder_stakes_note,
    match_delivery_extras,  # re-exported: tests import it from here
    pick_reporter,
    send_pairing_messages,
)
from utils.player_ids import is_summit_player_number
from utils.website_player import website_player
from utils.constants import SORCERY_NICKNAMES
from cogs.lfg.avatar_alert import add_avatar_alert_checkbox, alert_ticked, send_avatar_alert
from utils.database import save_pairing, set_pairing_avatars, get_pairing_ban, pairing_ban_message
from repositories.recent_decks_repo import get_recent_decks, recent_deck_summary
from repositories.queue_voice_log_repo import record_queue_voice_choice
from cogs.lfg.queue_waits import log_entry_ended, log_queue_wait, log_user_left
from repositories.voice_answers_repo import get_voice_answers, save_voice_answers
from repositories.elo_repo import set_pairing_replay, set_pairing_table
from repositories.limited_repo import save_limited_pairing, get_active_arena_run
from services.card_points_service import validate_deck_points
from services.limited_service import auto_start_arena_run
from services.sorcery_online_matchmaking import provision_sorcery_online_match
from services.meta_deck_warning import casual_meta_matches, pso_meta_deck, warning_text_for
from services.avatar_mode import (
    check_join_deck,
    AVATAR_QUEUE_TYPES,
    keeps_pairing_avatars,
    required_avatar,
    is_avatar_mode,
    lock_match_avatar,
    needs_avatar,
    set_avatar_ladder_stakes,
)
from services.ranked_eligibility import ranked_block_message
from services.precon_ladder import precon_label
from utils.deck_checker import clean_deck_url

logger = logging.getLogger("discord_bot")


def _clear_matching_web_users(*user_ids):
    for user_id in user_ids:
        matching_web_users.pop(user_id, None)


# Strong references so pending background tasks aren't garbage-collected mid-run
_background_tasks = set()


def run_in_background(coro, label):
    """Run follow-up work after a pairing/queue join without making the caller wait."""
    async def runner():
        try:
            await coro
        except Exception:
            logger.exception("Background task failed: %s", label)

    task = asyncio.create_task(runner())
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


async def provision_match_and_publish_results(guild_id, pairing_id, queue_type, players, voice=False):
    """Provision seats and publish stable results for website-origin players."""
    # Limited pairings have their own ids, so only queue pairings keep a replay
    on_replay_url = on_table_url = None
    if queue_type != "limited":
        def on_replay_url(url):
            return set_pairing_replay(pairing_id, url)

        def on_table_url(url):
            set_pairing_table(pairing_id, url)

    provisioned_links = await provision_sorcery_online_match(
        guild_id, pairing_id, queue_type, players, voice=voice,
        on_replay_url=on_replay_url, on_table_url=on_table_url,
    ) or {}
    result_id_base = f"{guild_id}:{pairing_id}"
    matched_at = int(time.time() * 1000)
    if provisioned_links:
        # A table is open: neither player can queue again until PSO reports it
        note_open_table(guild_id, pairing_id, queue_type, [p["discord_user_id"] for p in players])
    for player in players:
        user_id = player["discord_user_id"]
        if player.get("origin") == "sorcery_online":
            pending_web_matches.pop(user_id, None)
            game_url = provisioned_links.get(user_id)
            if game_url:
                result_id = hashlib.sha256(f"{result_id_base}:{user_id}".encode()).hexdigest()
                pending_web_matches[user_id] = {
                    "id": result_id,
                    "queue_type": queue_type,
                    "opponent_name": player["opponent_name"],
                    "matched_at": matched_at,
                    "game_url": game_url,
                    "voice": bool(voice),
                    # Casual meta deck warning for this player (None when there is none)
                    "meta_warning": player.get("meta_warning") or None,
                    "expires_at": time.time() + WEB_MATCH_TTL_SECONDS,
                }
        matching_web_users.pop(user_id, None)
    return provisioned_links


LIMITED_RUN_REQUIRED_MESSAGE = (
    "You don't have an active Limited run. "
    "Paste your DraftSorcery draft URL (e.g. `https://draftsorcery.com/?deck=...`) "
    "in the **DraftSorcery Draft URL** field and we'll start your run automatically."
)


def parse_queue_timeframe(raw_value):
    """Parse and clamp queue timeframe values."""

    try:
        timeframe_value = int(raw_value) if raw_value else 30
        if timeframe_value < 5:
            timeframe_value = 5
        elif timeframe_value > 240:
            timeframe_value = 240
    except ValueError:
        timeframe_value = 30

    return timeframe_value


def get_last_unreported_pairing(user_id: int, guild_id: int):
    """Get the most recent unreported pairing for a user.

    Returns:
        dict with keys: pairing_id, player1_id, player2_id, player1_deck_url, player2_deck_url, match_type
        or None if no unreported pairing found
    """
    conn = sqlite3.connect("match_records.db")
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    # Check regular pairings first
    cursor.execute(
        """
        SELECT * FROM active_pairings
        WHERE guild_id = ?
          AND (player1_id = ? OR player2_id = ?)
          AND status = 'active'
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (guild_id, user_id, user_id)
    )

    row = cursor.fetchone()
    conn.close()

    if row:
        return dict(row)

    # Check limited pairings if no regular pairing found
    conn = sqlite3.connect("match_records.db")
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT * FROM limited_active_pairings
        WHERE guild_id = ?
          AND (player1_id = ? OR player2_id = ?)
          AND status = 'active'
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (guild_id, user_id, user_id)
    )

    row = cursor.fetchone()
    conn.close()

    if row:
        pairing_dict = dict(row)
        pairing_dict['match_type'] = 'limited'
        return pairing_dict

    return None


# Join-modal voice answers: (value, label). Players tick every kind of game they're willing to play.
VOICE_CHECKBOX_OPTIONS = (
    (WILL_PLAY_VOICE, "Are you willing to play this match with voice on Discord?"),
    (WILL_PLAY_NO_VOICE, "Are you willing to play this match without voice?"),
)


def build_voice_select(last_answers=None):
    """Voice checkboxes for every queue's join modal: tick each kind of game you're willing to play.

    At least one must be ticked, so every player answers. Both ticked is Either:
    voice first, then no voice after the voice hold. ``last_answers`` (willing
    with voice, willing without voice) from the player's last join are ticked.
    """
    defaults = dict(zip((WILL_PLAY_VOICE, WILL_PLAY_NO_VOICE), last_answers or (False, False)))
    return discord.ui.CheckboxGroup(
        required=True,
        min_values=1,
        max_values=2,
        options=[
            discord.CheckboxGroupOption(label=label, value=value, default=bool(defaults.get(value)))
            for value, label in VOICE_CHECKBOX_OPTIONS
        ],
    )


def load_voice_answers(user_id):
    """The player's last voice answers, or None (first join, or unavailable)."""
    if not user_id:
        return None
    try:
        return get_voice_answers(user_id)
    except Exception as e:
        logger.warning("Could not load voice answers for %s: %s", user_id, e)
        return None


def remember_voice_answers(user_id, voice, voice_flexible):
    """Store what the player said they're willing to play, for their next join modal."""
    try:
        save_voice_answers(user_id, voice == VOICE or voice_flexible, voice == NO_VOICE or voice_flexible)
    except Exception as e:
        logger.warning("Could not save voice answers for %s: %s", user_id, e)


def log_queue_voice_choice(user_id, queue_type, origin, voice, voice_flexible):
    """Log one join's ticked boxes for the admin tab; never blocks the join."""
    try:
        record_queue_voice_choice(
            user_id, queue_type, origin,
            voice == VOICE or voice_flexible, voice == NO_VOICE or voice_flexible,
        )
    except Exception as e:
        logger.warning("Could not log queue voice choice for %s: %s", user_id, e)


def add_voice_select(modal, last_answers=None):
    """Put the voice checkboxes just above the modal's duration field and return them."""
    select = build_voice_select(last_answers)
    modal.remove_item(modal.timeframe)
    modal.add_item(discord.ui.Label(
        text="Voice chat (tick at least one)",
        component=select,
    ))
    modal.add_item(modal.timeframe)
    return select


# Season rules shown under the title of the Ranked/Casual join modal.
SEASON_RULES_NOTICE = "For Gothic Season 9 **(Seer/Scry is back. LM and FM are legal)**"
SEASON_RULES_QUEUES = ("ranked", "unranked", "dragonlord", "testing")


def add_season_rules_notice(modal):
    """Put the season rules text at the top of the modal, under the title."""
    items = list(modal.children)
    modal.clear_items()
    modal.add_item(discord.ui.TextDisplay(SEASON_RULES_NOTICE))
    for item in items:
        modal.add_item(item)


def selected_voice(select):
    """(first choice, also OK with the other) from the voice checkboxes, defaulting to voice only."""
    return voice_choice_from_checkboxes(select.values if select is not None else None)


# Discord allows at most five rows in a modal.
MODAL_MAX_ROWS = 5
RECENT_DECKS_DESCRIPTION = "Or paste a different deck link below."


def load_recent_decks(user_id):
    """The player's recent decks for the join modal ([] when unavailable)."""
    if not user_id:
        return []
    try:
        return get_recent_decks(user_id)
    except Exception as e:
        logger.warning("Could not load recent decks for %s: %s", user_id, e)
        return []


def recent_deck_option_label(deck):
    return (deck.get("deck_name") or deck.get("avatar") or "Unnamed deck")[:100]


def add_recent_decks_select(modal, recent_decks, before):
    """Put a "Recent decks" dropdown just above ``before`` and return it (None when no decks).

    Only the player sees their own modal, so their deck names are fine here.
    If the modal is full, the season rules line moves from the top of the modal
    into this dropdown's description so the dropdown still fits.
    """
    if not recent_decks:
        return None
    description = RECENT_DECKS_DESCRIPTION
    items = list(modal.children)
    if len(items) >= MODAL_MAX_ROWS:
        notice = next((item for item in items if isinstance(item, discord.ui.TextDisplay)), None)
        if notice is None:
            return None
        items.remove(notice)
        description = f"{SEASON_RULES_NOTICE.replace('**', '')}. {description}"
    select = discord.ui.Select(
        placeholder="Pick a deck you've played recently",
        required=False,
        min_values=0,
        max_values=1,
        options=[
            discord.SelectOption(
                label=recent_deck_option_label(deck),
                value=str(index),
                description=recent_deck_summary(deck)[:100],
            )
            for index, deck in enumerate(recent_decks[:25])
        ],
    )
    label = discord.ui.Label(text="Recent decks", description=description[:100], component=select)
    position = items.index(before)
    items.insert(position, label)
    modal.clear_items()
    for item in items:
        modal.add_item(item)
    return select


def add_join_extras(modal, recent_decks, deck_field):
    """Recent decks dropdown above the deck link, avatar alert checkbox at the bottom.

    Room for the alert is kept first, since the deck link field still lets a
    player use any deck. Returns (recent_decks_select, alert_checkbox).
    """
    alert = add_avatar_alert_checkbox(modal)
    select = add_recent_decks_select(modal, recent_decks, deck_field)
    return select, alert


def chosen_deck(typed_url, select, recent_decks):
    """(deck_url, known_avatar): a pasted link wins over the dropdown pick."""
    if typed_url:
        return clean_deck_url(typed_url.strip()), None
    if select is not None and select.values:
        try:
            deck = recent_decks[int(select.values[0])]
        except (ValueError, IndexError):
            return None, None
        return deck["url"], deck.get("avatar")
    return None, None


class DeckURLModal(discord.ui.Modal, title="Join LFG Queue"):
    """Modal for entering a deck URL when joining the LFG queue"""

    deck_url = discord.ui.TextInput(
        label="Deck URL",
        placeholder="https://sorcerytcg.com/decks/... (optional)",
        required=False,
        max_length=200,
    )

    timeframe = discord.ui.TextInput(
        label="Queue Duration (minutes)",
        placeholder="30",
        required=False,
        default="30",
        max_length=3,
    )

    def __init__(self, bot, is_button_join=True, queue_type="ranked", recent_decks=None, voice_answers=None):
        super().__init__()
        self.bot = bot
        self.is_button_join = (
            is_button_join  # True if from button, False if from !lfg command
        )
        self.queue_type = queue_type
        self.recent_decks = [] if queue_type == "limited" else list(recent_decks or [])
        only_avatar = required_avatar(queue_type)
        if only_avatar:
            # One-Avatar queue: only offer recent decks known to use that Avatar
            self.recent_decks = [
                deck for deck in self.recent_decks
                if (deck.get("avatar") or "").lower() == only_avatar.lower()
            ]
        if only_avatar:
            self.deck_url.label = f"{only_avatar} deck URL (required)"
            self.deck_url.placeholder = f"Curiosa or Play Sorcery Online {only_avatar} deck link"
            self.deck_url.required = not self.recent_decks
        elif needs_avatar(queue_type):
            # Avatar-mode season: the deck link is how the avatar is known
            self.deck_url.label = "Deck URL (required: sets your avatar)"
            self.deck_url.placeholder = "Curiosa or Play Sorcery Online deck link"
            # A recent deck pick counts as the deck, so the link is only
            # required when there's nothing to pick from (checked on submit).
            self.deck_url.required = not self.recent_decks
        # Keep the voice choice next to the deck URL, above the duration.
        self.voice_select = add_voice_select(self, voice_answers)
        if queue_type in SEASON_RULES_QUEUES:
            add_season_rules_notice(self)
        if queue_type == "limited":
            self.recent_decks_select = self.alert_checkbox = None
        else:
            self.recent_decks_select, self.alert_checkbox = add_join_extras(
                self, self.recent_decks, self.deck_url
            )

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        timeframe_value = parse_queue_timeframe(self.timeframe.value)
        voice, voice_flexible = selected_voice(self.voice_select)
        remember_voice_answers(interaction.user.id, voice, voice_flexible)

        deck_url, deck_avatar = chosen_deck(
            self.deck_url.value, self.recent_decks_select, self.recent_decks
        )

        # For limited queue, player must have an active arena run.
        # If none exists, attempt to auto-create one from the provided DraftSorcery URL.
        run_id = None
        if self.queue_type == "limited":
            active_run = get_active_arena_run(interaction.user.id)
            if active_run and active_run["status"] == "active" and active_run["wins"] < 4 and active_run["losses"] < 2:
                run_id = active_run["run_id"]
                deck_url = active_run["deck_url"]
            elif deck_url and "draftsorcery.com" in deck_url.lower():
                try:
                    display_name = interaction.user.global_name or interaction.user.display_name
                    active_run = await interaction.client.loop.run_in_executor(
                        None, auto_start_arena_run, interaction.user.id, display_name, deck_url
                    )
                    run_id = active_run["run_id"]
                    deck_url = active_run["deck_url"]
                except ValueError as e:
                    await interaction.followup.send(str(e), ephemeral=True)
                    return
                except Exception as e:
                    logger.error("Failed to auto-start arena run for %s: %s", interaction.user.id, e)
                    await interaction.followup.send(
                        "Failed to start your Limited run. Please check the URL or contact an admin.",
                        ephemeral=True,
                    )
                    return
            else:
                await interaction.followup.send(
                    LIMITED_RUN_REQUIRED_MESSAGE,
                    ephemeral=True,
                )
                return

        await _process_queue_join(
            self.bot,
            interaction,
            self.queue_type,
            timeframe_value,
            deck_url,
            run_id,
            voice=voice,
            voice_flexible=voice_flexible,
            alert_avatar=alert_ticked(self.alert_checkbox),
            deck_avatar=deck_avatar,
            record_voice_choice=True,
        )


class LimitedQueueModal(discord.ui.Modal, title="Join Limited Queue"):
    """Modal for joining the Limited queue.

    If the player has no active run in the DB, they can paste their DraftSorcery
    draft URL and we'll validate it via the SorceryDraft API and auto-create the run.
    """

    timeframe = discord.ui.TextInput(
        label="Queue Duration (minutes)",
        placeholder="30",
        required=False,
        default="30",
        max_length=3,
    )

    draft_url = discord.ui.TextInput(
        label="DraftSorcery Draft URL (if no active run)",
        placeholder="https://draftsorcery.com/?deck=...",
        required=False,
        max_length=200,
    )

    def __init__(self, bot, voice_answers=None):
        super().__init__()
        self.bot = bot
        # Voice choice under the draft link; the duration field stays last.
        self.voice_select = add_voice_select(self, voice_answers)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        timeframe_value = parse_queue_timeframe(self.timeframe.value)
        voice, voice_flexible = selected_voice(self.voice_select)
        remember_voice_answers(interaction.user.id, voice, voice_flexible)

        active_run = get_active_arena_run(interaction.user.id)
        if active_run and active_run["status"] == "active" and active_run["wins"] < 4 and active_run["losses"] < 2:
            run_id = int(active_run["run_id"])
            deck_url = active_run["deck_url"]
        else:
            # No active run — try to auto-create one from the provided DraftSorcery URL
            url_value = self.draft_url.value.strip() if self.draft_url.value else ""
            if not url_value or "draftsorcery.com" not in url_value.lower():
                await interaction.followup.send(LIMITED_RUN_REQUIRED_MESSAGE, ephemeral=True)
                return
            try:
                display_name = interaction.user.global_name or interaction.user.display_name
                active_run = await interaction.client.loop.run_in_executor(
                    None, auto_start_arena_run, interaction.user.id, display_name, url_value
                )
                run_id = int(active_run["run_id"])
                deck_url = active_run["deck_url"]
            except ValueError as e:
                await interaction.followup.send(str(e), ephemeral=True)
                return
            except Exception as e:
                logger.error("Failed to auto-start arena run for %s: %s", interaction.user.id, e)
                await interaction.followup.send(
                    "Failed to start your Limited run. Please check the URL or contact an admin.",
                    ephemeral=True,
                )
                return

        await _process_queue_join(
            self.bot,
            interaction,
            "limited",
            timeframe_value,
            deck_url,
            run_id,
            voice=voice,
            voice_flexible=voice_flexible,
            record_voice_choice=True,
        )


class PointsQueueModal(discord.ui.Modal, title="Join Rumble (Omens) Queue"):
    """Modal for joining the Rumble (Omens) queue — requires a Curiosa or DraftSorcery deck URL."""

    deck_url = discord.ui.TextInput(
        label="Deck URL (required)",
        placeholder="Curiosa, Play Sorcery Online, or DraftSorcery deck link",
        required=True,
        max_length=200,
    )

    timeframe = discord.ui.TextInput(
        label="Queue Duration (minutes)",
        placeholder="30",
        required=False,
        default="30",
        max_length=3,
    )

    def __init__(self, bot, recent_decks=None, voice_answers=None):
        super().__init__()
        self.bot = bot
        self.recent_decks = list(recent_decks or [])
        # A recent deck pick counts as the deck (checked on submit)
        self.deck_url.required = not self.recent_decks
        if self.recent_decks:
            self.deck_url.label = "Deck URL"
        self.voice_select = add_voice_select(self, voice_answers)
        self.recent_decks_select, self.alert_checkbox = add_join_extras(
            self, self.recent_decks, self.deck_url
        )

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        voice, voice_flexible = selected_voice(self.voice_select)
        remember_voice_answers(interaction.user.id, voice, voice_flexible)
        deck_url, deck_avatar = chosen_deck(
            self.deck_url.value, self.recent_decks_select, self.recent_decks
        )
        if not deck_url or not any(host in deck_url.lower() for host in (
            "curiosa.io", "sorcerytcg.com", "draftsorcery.com", "playsorceryonline.com",
            "playsorcery.online", "sorcererssummit.com",
        )):
            await interaction.followup.send(
                "Please provide a valid deck URL (Curiosa, Play Sorcery Online, DraftSorcery, or a Sorcerers Summit deck).",
                ephemeral=True,
            )
            return

        timeframe_value = parse_queue_timeframe(self.timeframe.value)

        # Validate deck against point budget
        is_valid, message, total_points, max_budget = await validate_deck_points(deck_url)
        if not is_valid:
            await interaction.followup.send(
                f"**Deck not allowed in Rumble (Omens) queue.**\n{message}",
                ephemeral=True,
            )
            return

        await _process_queue_join(
            self.bot,
            interaction,
            "points",
            timeframe_value,
            deck_url,
            voice=voice,
            voice_flexible=voice_flexible,
            alert_avatar=alert_ticked(self.alert_checkbox),
            deck_avatar=deck_avatar,
            record_voice_choice=True,
        )


PRECON_RANDOM_NOTE = "Your precon (Lavamancer or Frostmage) is picked at random when you're paired."


class PreconQueueModal(discord.ui.Modal, title="Join Precon (LM/FM) Queue"):
    """Modal for the precon ladder queue: no deck link and no pick; the precon is
    assigned at random when the pair is made."""

    timeframe = discord.ui.TextInput(
        label="Queue Duration (minutes)",
        placeholder="30",
        required=False,
        default="30",
        max_length=3,
    )

    def __init__(self, bot, voice_answers=None):
        super().__init__()
        self.bot = bot
        self.voice_select = add_voice_select(self, voice_answers)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        voice, voice_flexible = selected_voice(self.voice_select)
        remember_voice_answers(interaction.user.id, voice, voice_flexible)
        await _process_queue_join(
            self.bot,
            interaction,
            "precon",
            parse_queue_timeframe(self.timeframe.value),
            None,
            voice=voice,
            voice_flexible=voice_flexible,
            record_voice_choice=True,
        )


OPEN_TABLE_MESSAGE = (
    "You still have a Play Sorcery Online game open from your last pairing, so you "
    "weren't queued again. Finish that game first: you can queue again as soon as "
    "its result is in."
)


def no_contest_hold_message(seconds):
    """Why a player who reported "game not played" too early can't queue yet."""
    minutes, secs = divmod(max(1, int(seconds)), 60)
    left = f"{minutes}:{secs:02d}"
    return (
        "Your opponent gets 2 minutes after pairing to join the game, so \"game not "
        f"played\" can't be reported yet and you weren't queued again. Try again in {left}."
    )


def _pairing_still_active(table):
    """Whether the saved pairing behind an open table is still unreported (True if unknown)."""
    if table["queue_type"] == "limited":
        from repositories.limited_repo import get_limited_pairing_by_id as lookup
    else:
        from repositories.elo_repo import get_pairing_by_id as lookup
    try:
        pairing = lookup(table["guild_id"], int(table["pairing_id"]))
    except Exception as e:
        # Can't tell: don't hold the player up over a database hiccup
        logger.warning(f"Could not check pairing {table['pairing_id']} for an open table: {e}")
        return False
    return bool(pairing) and pairing.get("status") == "active"


async def _still_in_open_table(user_id):
    """True while the player's last PSO table is open and its pairing unreported."""
    table = open_table_for(user_id)
    if table is None:
        return False
    if await asyncio.to_thread(_pairing_still_active, table):
        return True
    # Reported some other way (Discord buttons, an admin): the table is done
    close_open_table(table["pairing_id"])
    return False


async def _process_queue_join(
    bot, interaction, queue_type, timeframe_value, deck_url, run_id=None, origin="discord",
    voice=DEFAULT_VOICE, alert_avatar=False, deck_avatar=None, voice_flexible=False, voice_hold=True,
    precon=None, queued_since=None, record_voice_choice=False, wait_since=None,
    requested_at=None,
):
    """Handle queue join flow after modal validation.

    ``requested_at``: time.monotonic() when this join was asked for (when a
    bot sweep took the player out of the queue, for its re-joins). If the
    player was paired after that, the join is dropped: it was already on its
    way before that pairing, and going ahead would put them in a second game.

    ``record_voice_choice``: a player's own join (Discord menu or Play Sorcery
    Online), so the boxes they ticked are logged for the admin Queue Voice
    Choices tab. The bot's re-joins (voice hold, Skill matching, no-voice
    offers) leave it off so a join isn't counted twice.

    ``queued_since``: when a sweep re-joins a waiting player, the time they
    first joined, so Skill matching keeps widening their range from then.

    ``wait_since``: when the player's wait began, for Admin > Queue Wait
    Times, when the bot re-joins them (defaults to ``queued_since``). Kept
    apart from ``queued_since`` so a no-voice offer doesn't change Skill
    matching.

    ``alert_avatar``: the player ticked "Alert my avatar's channel"; when the
    match is made the bot posts in that avatar's channel. ``deck_avatar`` is
    the avatar already known for the deck (a recent-deck pick), so it needn't
    be read again.
    """
    if requested_at is None:
        requested_at = time.monotonic()
    # Limited decks come from a draft run and precons are fixed, so neither has an avatar alert
    alert_avatar = bool(alert_avatar) and queue_type not in ("limited", "precon")
    # Precons are assigned at random when the pair is made; any pick sent is ignored
    precon = None
    # An old "either" answer means both boxes ticked: voice first, no voice OK
    voice_flexible = bool(voice_flexible) or is_legacy_either(voice)
    voice = normalize_voice_preference(voice) or DEFAULT_VOICE
    # "Also OK with the other" only means something where players choose voice
    voice_flexible = bool(voice_flexible) and queue_has_voice_choice(queue_type)

    class FakeContext:
        def __init__(self, bot, interaction):
            self.bot = bot
            self.author = interaction.user
            self.guild = interaction.guild
            self.channel = interaction.channel
            self.message = None

        async def send(self, *args, **kwargs):
            pass

    ctx = FakeContext(bot, interaction)
    lfg_cog = bot.get_cog("LFGCog")

    if not lfg_cog:
        await interaction.followup.send(
            "LFG system is not available.", ephemeral=True
        )
        return

    # Admin pairing ban (covers modals opened before the ban landed, and the website)
    ban = get_pairing_ban(interaction.user.id)
    if ban:
        await interaction.followup.send(pairing_ban_message(ban), ephemeral=True)
        return

    # Brand-new players play a couple of games elsewhere before Ranked.
    # Only Ranked has this gate: Unranked, Limited and the rest are open
    # to everyone (Bruce, 2026-12-08).
    if queue_type == "ranked":
        new_player_message = ranked_block_message(interaction.user.id)
        if new_player_message:
            await interaction.followup.send(new_player_message, ephemeral=True)
            return

    # Avatar-mode season: the deck must be readable before the player is
    # queued, so a bad link fails now instead of after they're paired.
    join_avatar = None
    if needs_avatar(queue_type):
        join_avatar, deck_error = await check_join_deck(deck_url, queue_type)
        if deck_error:
            await interaction.followup.send(deck_error, ephemeral=True)
            return

    # Still has a Play Sorcery Online game open from an earlier pairing: no second game
    if await _still_in_open_table(interaction.user.id):
        hold_seconds = seconds_left_on_hold(interaction.user.id)
        logger.warning(
            f"LFG join {interaction.user.id} for {queue_type} via {origin} dropped: "
            f"Play Sorcery Online table still open"
            + (f" (early 'game not played' hold, {hold_seconds}s left)" if hold_seconds else "")
        )
        await interaction.followup.send(
            no_contest_hold_message(hold_seconds) if hold_seconds else OPEN_TABLE_MESSAGE,
            ephemeral=True,
        )
        return

    async with lfg_queue_lock:
        # Paired while this join was on its way (a doubled join request, or a bot
        # re-join racing the player's own join): don't queue them for a second game.
        if paired_since(interaction.user.id, requested_at):
            logger.warning(
                f"LFG join {interaction.user.id} for {queue_type} via {origin} dropped: "
                f"already paired while the join was on its way"
            )
            await interaction.followup.send(
                "You were just paired for a game, so you weren't queued again. Check your match!",
                ephemeral=True,
            )
            return

        # Paired moments ago: no game ends that fast, so this join is a leftover
        # (a resent Play Sorcery Online join, or Queue tapped again while the match
        # was being set up). Queuing it paired them into a second game at once.
        wait_seconds = seconds_until_can_pair_again(interaction.user.id)
        if wait_seconds:
            logger.warning(
                f"LFG join {interaction.user.id} for {queue_type} via {origin} dropped: "
                f"paired under {REPAIR_COOLDOWN_SECONDS}s ago ({wait_seconds}s left)"
            )
            await interaction.followup.send(
                "You were just paired for a game, so you weren't queued again. Check your match! "
                f"If that game is over, you can join again in {wait_seconds} seconds.",
                ephemeral=True,
            )
            return

        # Check if already in this specific queue type
        user_queues = lfg_queue.get(interaction.user.id, {}).get("queues", {})
        if queue_type in user_queues:
            await interaction.followup.send(
                f"You're already in the {queue_display_name(queue_type)} queue!", ephemeral=True
            )
            return

        lfg_cog.clean_expired_lfg()
        matched_user_id = lfg_cog.check_if_someone_is_lfg(
            ctx, queue_type, voice=voice, voice_flexible=voice_flexible, voice_hold=voice_hold,
            joiner_avatar=join_avatar, joiner_since=queued_since, joiner_run_id=run_id,
        )

        wait_ended = None
        if matched_user_id and matched_user_id != interaction.user.id:
            matched_entry = lfg_queue.get(matched_user_id, {}).get("queues", {}).get(queue_type, {})
            wait_ended = (matched_entry, datetime.datetime.now())
            matched_user_deck_url = matched_entry.get("deck_url")
            matched_queue_type = queue_type
            matched_ladder_info = matched_entry.get("ladder_info")
            matched_run_id = int(matched_entry.get("run_id") or 0)
            matched_user_origin = matched_entry.get("origin", "discord")
            matched_join_avatar = matched_entry.get("avatar")
            matched_alert_avatar = bool(matched_entry.get("alert_avatar"))
            matched_deck_avatar = matched_entry.get("deck_avatar")
            matched_precon = matched_entry.get("precon")
            match_type = lfg_cog.resolve_match_type(queue_type, matched_queue_type)
            # A queue with no voice choice has a match-found DM that says neither voice nor no voice.
            match_voice = (
                resolve_match_voice(
                    voice, matched_entry.get("voice"), voice_flexible, entry_voice_flexible(matched_entry)
                )
                if queue_has_voice_choice(queue_type) else None
            )

            if matched_ladder_info:
                from utils.database import get_user_event_elo, save_ladder_challenge, delete_ladder_challenge

                if not matched_ladder_info.get("challenge_id"):
                    challenge_id = save_ladder_challenge(matched_ladder_info["challenger_id"])
                    matched_ladder_info["challenge_id"] = challenge_id
                    logger.info(
                        f"Ladder challenge saved on match for challenger {matched_ladder_info['challenger_id']}, challenge_id: {challenge_id}"
                    )

                try:
                    challenger_elo = get_user_event_elo(
                        matched_ladder_info["challenger_id"]
                    )
                    opponent_elo = get_user_event_elo(interaction.user.id)
                    elo_diff = abs(challenger_elo - opponent_elo)

                    if elo_diff < 100:
                        matched_ladder_info["elo_multiplier_winner"] = 1.0
                        matched_ladder_info["elo_multiplier_loser"] = 1.0
                        logger.info(
                            f"Ladder challenge match: ELO diff {elo_diff} < 100 - using normal stakes"
                        )
                    else:
                        logger.info(
                            f"Ladder challenge match: ELO diff {elo_diff} >= 100 - using special stakes (2x/0.5x)"
                        )
                except Exception as e:
                    # Rollback: delete the challenge so daily usage is not consumed
                    logger.error(
                        f"Error processing ladder ELO for challenge {matched_ladder_info.get('challenge_id')}: {e}",
                        exc_info=True,
                    )
                    if matched_ladder_info.get("challenge_id"):
                        delete_ladder_challenge(matched_ladder_info["challenge_id"])
                    matched_ladder_info = None

            lfg_queue.pop(matched_user_id, None)
            # Also remove the joiner from any other queues they may be in
            lfg_queue.pop(interaction.user.id, None)
            mark_paired(interaction.user.id, matched_user_id)
            if origin == "sorcery_online":
                matching_web_users[interaction.user.id] = queue_type
            if matched_user_origin == "sorcery_online":
                matching_web_users[matched_user_id] = queue_type
            logger.info(
                f"Lock acquired: Matching {interaction.user.id} with {matched_user_id} (match_type={match_type})"
            )
        else:
            matched_user_id = None
            matched_user_deck_url = None
            matched_ladder_info = None
            matched_run_id = None
            matched_user_origin = None
            matched_join_avatar = None
            matched_alert_avatar = False
            matched_deck_avatar = None
            matched_precon = None
            match_type = None
            match_voice = False
            lfg_cog.add_to_lfg_queue(
                ctx,
                timeframe_value,
                deck_url,
                queue_type,
                run_id=run_id,
                origin=origin,
                voice=voice,
                avatar=join_avatar,
                alert_avatar=alert_avatar,
                deck_avatar=deck_avatar,
                voice_flexible=voice_flexible,
                precon=precon,
                queued_since=queued_since,
                wait_since=wait_since,
            )
            # Who's waiting with which voice answer, so a "we didn't pair" report can be checked
            logger.info(
                f"LFG join {interaction.user.id} queued for {queue_type} via {origin}: "
                f"voice={voice} voice_flexible={voice_flexible} voice_hold={voice_hold}"
            )

    # Paired from the queue: log both players' waits for Admin > Queue Wait Times
    # (the joiner's wait is 0 unless the bot re-joined them after a hold)
    if matched_user_id and wait_ended:
        waited_entry, ended = wait_ended
        log_entry_ended(matched_user_id, queue_type, waited_entry, "matched", ended)
        log_queue_wait(
            interaction.user.id, queue_type, origin, "matched", wait_since or queued_since or ended, ended,
        )

    # The player is now paired or queued: log which voice boxes they ticked
    if record_voice_choice and queue_has_voice_choice(queue_type):
        log_queue_voice_choice(interaction.user.id, queue_type, origin, voice, voice_flexible)

    if matched_user_id:
        match_type_emoji, match_type_label = match_type_presentation(match_type)

        try:
            # Website-origin joins still represent Summit Discord members. Use
            # the guild cache first so a transient Discord API lookup failure
            # cannot prevent the Summit Bot match messages from being sent.
            if is_summit_player_number(matched_user_id):
                # A website-only player queued through Play Sorcery Online
                matched_user = website_player(matched_user_id)
                if matched_user is None:
                    raise LookupError("Summit player number not found")
            else:
                matched_user = (
                    interaction.guild.get_member(matched_user_id)
                    if interaction.guild
                    else None
                )
                if matched_user is None:
                    matched_user = await bot.fetch_user(matched_user_id)
        except Exception as e:
            logger.error(f"Failed to fetch matched user {matched_user_id}: {e}")
            _clear_matching_web_users(interaction.user.id, matched_user_id)
            # The pairing didn't happen: let both players join again straight away
            forget_paired(interaction.user.id, matched_user_id)
            # Rollback ladder challenge so daily usage is not consumed
            if matched_ladder_info and matched_ladder_info.get("challenge_id"):
                delete_ladder_challenge(matched_ladder_info["challenge_id"])
            await interaction.followup.send(
                "Error: Could not find matched player. Please try again.",
                ephemeral=True,
            )
            return

        lfg_channel = bot.get_channel(lfg_cog.lfg_channel_id)
        joiner_global = interaction.user.global_name or interaction.user.display_name
        matched_global = matched_user.global_name or matched_user.display_name
        match_start_time = datetime.datetime.now()

        if not interaction.guild or not interaction.guild.id:
            logger.error(
                f"Cannot save pairing: guild_id is None for users {interaction.user.id} and {matched_user_id}"
            )
            _clear_matching_web_users(interaction.user.id, matched_user_id)
            # The pairing didn't happen: let both players join again straight away
            forget_paired(interaction.user.id, matched_user_id)
            # Rollback ladder challenge so daily usage is not consumed
            if matched_ladder_info and matched_ladder_info.get("challenge_id"):
                delete_ladder_challenge(matched_ladder_info["challenge_id"])
            await interaction.followup.send(
                "Error: Could not save match pairing. Please try using !lfg command instead.",
                ephemeral=True,
            )
            return

        # Avatar-mode season: pair on the avatars read at join time; finish_pairing
        # re-reads both decks afterwards and updates the pairing if they changed.
        joiner_avatar = matched_avatar = None
        if keeps_pairing_avatars(match_type):
            joiner_avatar, matched_avatar = join_avatar, matched_join_avatar
        elif match_type == "precon":
            # Coin flip: one player gets Lavamancer, the other Frostmage. The
            # precons ride on the pairing's avatar columns, so the match messages
            # show them and the result knows who played what.
            from services.precon_service import random_precons

            precon, matched_precon = random_precons()
            joiner_avatar, matched_avatar = precon_label(precon), precon_label(matched_precon)

        try:
            if match_type == "limited":
                pairing_id = save_limited_pairing(
                    guild_id=interaction.guild.id,
                    player1_id=interaction.user.id,
                    player2_id=matched_user_id,
                    player1_deck_url=deck_url or "",
                    player2_deck_url=matched_user_deck_url or "",
                    player1_run_id=run_id or 0,
                    player2_run_id=matched_run_id or 0,
                )
            else:
                pairing_id = save_pairing(
                    guild_id=interaction.guild.id,
                    player1_id=interaction.user.id,
                    player2_id=matched_user_id,
                    player1_deck_url=deck_url or "",
                    player2_deck_url=matched_user_deck_url or "",
                    match_type=match_type or "ranked",
                    voice=match_voice,
                    player1_avatar=joiner_avatar,
                    player2_avatar=matched_avatar,
                )
            logger.info(
                f"Saved {'limited ' if match_type == 'limited' else ''}pairing {pairing_id} in guild {interaction.guild.id}: "
                f"{interaction.user.id} ({joiner_global}) vs {matched_user_id} ({matched_global})"
            )
        except Exception as e:
            logger.error(
                f"Failed to save pairing for users {interaction.user.id} and {matched_user_id}: {e}",
                exc_info=True,
            )
            _clear_matching_web_users(interaction.user.id, matched_user_id)
            # The pairing didn't happen: let both players join again straight away
            forget_paired(interaction.user.id, matched_user_id)
            # Rollback ladder challenge so daily usage is not consumed
            if matched_ladder_info and matched_ladder_info.get("challenge_id"):
                delete_ladder_challenge(matched_ladder_info["challenge_id"])
            await interaction.followup.send(
                "Error: Could not save match pairing to database. Please contact an admin.",
                ephemeral=True,
            )
            return

        # The pairing is saved: answer now, then do the slow Discord/Play Sorcery Online
        # work (deck re-reads, seats, DMs, roles, announcements) in the background.
        async def finish_pairing():
            nonlocal joiner_avatar, matched_avatar
            # Casual: warn when either deck is a near copy of a recent Top 8 deck
            meta_matches = await casual_meta_matches(
                match_type,
                {interaction.user.id: deck_url, matched_user_id: matched_user_deck_url},
            )

            def meta_fields(user_id, opponent_id):
                if not meta_matches:
                    return {}
                text = warning_text_for(user_id, opponent_id, meta_matches)
                return {
                    "meta_deck": pso_meta_deck(user_id, opponent_id, meta_matches),
                    "meta_warning": text.replace("**", "") or None,
                }

            # Play Sorcery Online seats first: the DMs and website result carry their links
            provisioned_links = await provision_match_and_publish_results(
                interaction.guild.id,
                pairing_id,
                queue_type,
                [
                    {
                        "discord_user_id": interaction.user.id,
                        "display_name": joiner_global,
                        "deck_url": deck_url,
                        "origin": origin,
                        "opponent_name": matched_global,
                        "precon": precon,
                        **meta_fields(interaction.user.id, matched_user_id),
                    },
                    {
                        "discord_user_id": matched_user_id,
                        "display_name": matched_global,
                        "deck_url": matched_user_deck_url,
                        "origin": matched_user_origin,
                        "opponent_name": joiner_global,
                        "precon": matched_precon,
                        **meta_fields(matched_user_id, interaction.user.id),
                    },
                ],
                voice=bool(match_voice),
            )

            if keeps_pairing_avatars(match_type):
                locked = await asyncio.gather(
                    lock_match_avatar(deck_url, join_avatar),
                    lock_match_avatar(matched_user_deck_url, matched_join_avatar),
                )
                if locked != [joiner_avatar, matched_avatar]:
                    joiner_avatar, matched_avatar = locked
                    set_pairing_avatars(pairing_id, joiner_avatar, matched_avatar)
                if matched_ladder_info:
                    try:
                        challenger_is_joiner = matched_ladder_info["challenger_id"] == interaction.user.id
                        set_avatar_ladder_stakes(
                            matched_ladder_info,
                            joiner_avatar if challenger_is_joiner else matched_avatar,
                            matched_user_id if challenger_is_joiner else interaction.user.id,
                            matched_avatar if challenger_is_joiner else joiner_avatar,
                        )
                    except Exception as e:
                        logger.error(f"Could not size avatar ladder stakes: {e}", exc_info=True)

            players = [
                (interaction.user.id, joiner_global, interaction.user, deck_url, True),
                (matched_user_id, matched_global, matched_user, matched_user_deck_url, False),
            ]
            avatars = {interaction.user.id: joiner_avatar, matched_user_id: matched_avatar}
            reporter_player, other_player = pick_reporter(players)
            reporter_id, reporter_global, reporter_user, reporter_deck_url, reporter_is_joiner = reporter_player
            other_id, other_global, other_user, other_deck_url, _ = other_player

            if match_type == "limited":
                if reporter_is_joiner:
                    reporter_run_id = int(run_id or 0)
                    other_run_id = int(matched_run_id or 0)
                else:
                    reporter_run_id = int(matched_run_id or 0)
                    other_run_id = int(run_id or 0)
            else:
                reporter_run_id = int(0)
                other_run_id = int(0)

            match_card_view = create_match_card_view(
                bot=bot,
                pairing_id=pairing_id,
                player1_id=reporter_id,
                player1_global=reporter_global,
                player2_id=other_id,
                player2_global=other_global,
                player1_deck_url=reporter_deck_url,
                player2_deck_url=other_deck_url,
                match_start_time=match_start_time,
                guild_id=interaction.guild.id,
                ladder_info=matched_ladder_info or {},
                match_type=match_type or "ranked",
                player1_run_id=reporter_run_id,
                player2_run_id=other_run_id,
            )

            delivery = await send_pairing_messages(
                bot,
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
                meta_matches=meta_matches,
            )

            ladder_note = ""
            if matched_ladder_info:
                challenger_id = matched_ladder_info["challenger_id"]
                opponent_id = interaction.user.id if challenger_id != interaction.user.id else matched_user_id
                ladder_note = ladder_stakes_note(
                    challenger_id, opponent_id, avatars.get(challenger_id), avatars.get(opponent_id)
                )
            await announce_pairing(
                lfg_channel,
                player_a=interaction.user,
                player_b=matched_user,
                match_type=match_type,
                note=ladder_note,
                pairing_id=pairing_id,
            )

            # Players who ticked "Alert my avatar's channel"
            for alert_player in (
                {
                    "player_id": interaction.user.id, "player_name": joiner_global,
                    "opponent_id": matched_user_id, "opponent_name": matched_global,
                    "avatar": joiner_avatar or join_avatar or deck_avatar, "deck_url": deck_url,
                    "wanted": alert_avatar,
                },
                {
                    "player_id": matched_user_id, "player_name": matched_global,
                    "opponent_id": interaction.user.id, "opponent_name": joiner_global,
                    "avatar": matched_avatar or matched_join_avatar or matched_deck_avatar,
                    "deck_url": matched_user_deck_url,
                    "wanted": matched_alert_avatar,
                },
            ):
                if alert_player.pop("wanted") and match_type != "limited":
                    run_in_background(
                        send_avatar_alert(
                            bot, pairing_id=pairing_id, match_type=match_type, **alert_player
                        ),
                        f"avatar alert for {alert_player['player_id']}",
                    )

            await lfg_cog.update_lfg_status()

            where = (
                f"<#{config.DM_DISABLED_CHANNEL_ID}>"
                if delivery.fell_back_for(interaction.user.id)
                else "your DMs"
            )
            await interaction.followup.send(
                f"{match_type_emoji} {match_type_label} match found! "
                f"You've been paired with {matched_global}. Check {where}!",
                ephemeral=True,
            )

            try:
                guild = bot.get_guild(config.GUILD_ID)
                if guild:
                    active_role = guild.get_role(config.ACTIVE_PLAYER_ROLE_ID)
                    if active_role:
                        for player_id in (interaction.user.id, matched_user_id):
                            member = guild.get_member(player_id)
                            if member and active_role not in member.roles:
                                await member.add_roles(active_role)
                                logger.info(f"Added active player role to {member.display_name} ({player_id})")
            except Exception as e:
                logger.error(f"Failed to assign active player role: {e}")
        run_in_background(finish_pairing(), f"finish pairing {pairing_id}")
    else:
        queue_label = queue_display_name(queue_type)
        deck_msg = f"\n**Deck:** {deck_url}" if deck_url else ""
        if queue_type == "precon":
            deck_msg += f"\n**Precon:** {PRECON_RANDOM_NOTE}"
        if join_avatar:
            deck_msg += f"\n**Avatar:** {join_avatar} (locked when your match is made)"
        if queue_has_voice_choice(queue_type):
            deck_msg += f"\n**Voice:** {voice_choice_label(voice, voice_flexible)}"
            if voice_flexible and voice == VOICE:
                if VOICE_HOLD_SECONDS > 0:
                    deck_msg += (
                        f"\n-# Waiting {VOICE_HOLD_SECONDS} seconds for a voice player first, "
                        "then a no-voice player can be paired with you."
                    )
                else:
                    deck_msg += "\n-# A voice player is picked first whenever one is waiting."
        if alert_avatar:
            deck_msg += (
                "\n**Avatar channel alert:** on" if deck_url
                else "\n**Avatar channel alert:** needs a deck link, so it's off this time"
            )
        await interaction.followup.send(
            f"You've joined the **{queue_label}** queue for {timeframe_value} minutes!{deck_msg}",
            ephemeral=True,
        )

        # The player is queued: the DM, status board, no-voice offers and Limited ping can follow.
        async def finish_queue_join():
            try:
                await interaction.user.send(
                    f"You have been added to the **{queue_label}** queue for {timeframe_value} minutes.{deck_msg}"
                )
            except Exception:
                pass

            try:
                await lfg_cog.update_lfg_status()
            except Exception as e:
                logger.error(f"Failed to update LFG status after queue join: {e}")

            # A no-voice player with no match: ask waiting voice players if they'd play without voice
            if voice == NO_VOICE and not voice_flexible and queue_has_voice_choice(queue_type):
                try:
                    await offer_no_voice_game(bot, queue_type, interaction.user.id)
                except Exception as e:
                    logger.error(f"Failed to send no-voice offers: {e}")

            # Notify limited ping channel when someone is waiting
            if queue_type == "limited":
                try:
                    limited_channel = bot.get_channel(config.LIMITED_PING_CHANNEL_ID)
                    if not limited_channel:
                        limited_channel = await bot.fetch_channel(config.LIMITED_PING_CHANNEL_ID)
                    if limited_channel:
                        await limited_channel.send(
                            f"<@&{config.LIMITED_PING_ROLE_ID}> There is a brave soul looking for a Limited game! "
                            f"Join the queue!"
                        )
                    else:
                        logger.error(f"Limited ping channel {config.LIMITED_PING_CHANNEL_ID} not found")
                except Exception as e:
                    logger.error(f"Failed to send limited queue notification: {e}")

        run_in_background(finish_queue_join(), f"finish queue join for {interaction.user.id}")


class JoinQueueButtons(discord.ui.View):
    """Buttons for joining the LFG queue (Ranked, Testing, or Both) - for empty queue"""

    def __init__(self, bot):
        super().__init__(timeout=None)
        self.bot = bot
        buttons = {
            "points": self.join_points_button,
            "ranked": self.join_ranked_button,
            "unranked": self.join_unranked_button,
            "dragonlord": self.join_dragonlord_button,
            "testing": self.join_testing_button,
            "limited": self.join_limited_button,
            "rumble": self.join_rumble_button,
            "precon": self.join_precon_button,
        }
        for queue_type, button in buttons.items():
            definition = queue_definition(queue_type)
            if definition:
                button.label = f'{definition["emoji"]} Join {definition["label"]}'
            if not queue_is_enabled(queue_type):
                self.remove_item(button)

    async def _handle_join(self, interaction: discord.Interaction, queue_type: str):
        """Shared handler for all join buttons"""
        # Admin pairing ban: tell them why and how long is left, don't open the modal
        ban = get_pairing_ban(interaction.user.id)
        if ban:
            await interaction.response.send_message(pairing_ban_message(ban), ephemeral=True)
            return
        # Check if already in this specific queue type
        user_queues = lfg_queue.get(interaction.user.id, {}).get("queues", {})
        if queue_type in user_queues:
            await interaction.response.send_message(
                f"You're already in the {queue_display_name(queue_type)} queue!", ephemeral=True
            )
            return
        if queue_type == "ranked":  # new-player gate is Ranked only
            new_player_message = ranked_block_message(interaction.user.id)
            if new_player_message:
                await interaction.response.send_message(new_player_message, ephemeral=True)
                return
        if queue_type == "limited":
            modal = LimitedQueueModal(self.bot, voice_answers=load_voice_answers(interaction.user.id))
        elif queue_type == "precon":
            modal = PreconQueueModal(self.bot, voice_answers=load_voice_answers(interaction.user.id))
        elif queue_type == "points":
            modal = PointsQueueModal(
                self.bot, recent_decks=load_recent_decks(interaction.user.id),
                voice_answers=load_voice_answers(interaction.user.id),
            )
        else:
            modal = DeckURLModal(
                self.bot, is_button_join=True, queue_type=queue_type,
                recent_decks=load_recent_decks(interaction.user.id),
                voice_answers=load_voice_answers(interaction.user.id),
            )
        await interaction.response.send_modal(modal)

    @discord.ui.button(
        label="📊 Join Rumble (Omens)",
        style=discord.ButtonStyle.primary,
        custom_id="join_lfg_points",
    )
    async def join_points_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not queue_is_enabled("points"):
            await interaction.response.send_message(
                "Rumble (Omens) queue is not currently available.", ephemeral=True
            )
            return
        await self._handle_join(interaction, "points")

    @discord.ui.button(
        label="⚔️ Join Ranked",
        style=discord.ButtonStyle.primary,
        custom_id="join_lfg_ranked",
    )
    async def join_ranked_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not queue_is_enabled("ranked"):
            await interaction.response.send_message(
                "Ranked queue is not currently available.", ephemeral=True
            )
            return
        await self._handle_join(interaction, "ranked")

    @discord.ui.button(
        label="🎯 Join Competitive Unranked",
        style=discord.ButtonStyle.primary,
        custom_id="join_lfg_unranked",
    )
    async def join_unranked_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not queue_is_enabled("unranked"):
            await interaction.response.send_message(
                "Competitive Unranked queue is not currently available.", ephemeral=True
            )
            return
        await self._handle_join(interaction, "unranked")

    @discord.ui.button(
        label="🐉 Join Dragonlord Only",
        style=discord.ButtonStyle.primary,
        custom_id="join_lfg_dragonlord",
    )
    async def join_dragonlord_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not queue_is_enabled("dragonlord"):
            await interaction.response.send_message(
                "Dragonlord Only queue is not currently available.", ephemeral=True
            )
            return
        await self._handle_join(interaction, "dragonlord")

    @discord.ui.button(
        label="⭐ Join Casual",
        style=discord.ButtonStyle.primary,
        custom_id="join_lfg_testing",
    )
    async def join_testing_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not queue_is_enabled("testing"):
            await interaction.response.send_message(
                "Casual queue is not currently available.", ephemeral=True
            )
            return
        await self._handle_join(interaction, "testing")

    @discord.ui.button(
        label="🎲 Join Limited",
        style=discord.ButtonStyle.primary,
        custom_id="join_lfg_limited",
    )
    async def join_limited_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not queue_is_enabled("limited"):
            await interaction.response.send_message(
                "Limited queue is not currently available.", ephemeral=True
            )
            return
        await self._handle_join(interaction, "limited")

    @discord.ui.button(
        label="💥 Join Rumble",
        style=discord.ButtonStyle.primary,
        custom_id="join_lfg_rumble",
    )
    async def join_rumble_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not queue_is_enabled("rumble"):
            await interaction.response.send_message(
                "Rumble queue is not currently available.", ephemeral=True
            )
            return
        await self._handle_join(interaction, "rumble")

    @discord.ui.button(
        label="🧙 Join Precon (LM/FM)",
        style=discord.ButtonStyle.primary,
        custom_id="join_lfg_precon",
    )
    async def join_precon_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not queue_is_enabled("precon"):
            await interaction.response.send_message(
                "The precon queue is only open while a Lavamancer vs Frostmage ladder is running.",
                ephemeral=True,
            )
            return
        await self._handle_join(interaction, "precon")

    @discord.ui.button(
        label="📋 Report Last Match",
        style=discord.ButtonStyle.secondary,
        custom_id="report_last_match",
        row=1,
    )
    async def report_last_match_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        """Report the user's most recent unreported match (generates fresh reporting buttons)"""
        try:
            await interaction.response.defer(ephemeral=True)

            # Get guild ID from interaction
            if not interaction.guild:
                await interaction.followup.send(
                    "This command can only be used in a server.",
                    ephemeral=True,
                )
                return

            guild_id = interaction.guild.id
            logger.info(f"Report Last Match: User {interaction.user.id} ({interaction.user.global_name}) in guild {guild_id}")

            # Get the last unreported pairing
            try:
                pairing = get_last_unreported_pairing(interaction.user.id, guild_id)
                logger.info(f"Report Last Match: Found pairing: {pairing is not None}")
            except Exception as e:
                logger.error(f"Report Last Match: Database error getting pairing: {e}", exc_info=True)
                await interaction.followup.send(
                    "❌ Database error occurred. Please contact an admin.",
                    ephemeral=True,
                )
                return

            if not pairing:
                await interaction.followup.send(
                    "❌ No unreported matches found.\n\n**Tip:** Join the queue and play a match first!",
                    ephemeral=True,
                )
                return

            # Determine opponent
            if pairing['player1_id'] == interaction.user.id:
                opponent_id = pairing['player2_id']
                reporter_deck_url = pairing.get('player1_deck_url')
                opponent_deck_url = pairing.get('player2_deck_url')
            else:
                opponent_id = pairing['player1_id']
                reporter_deck_url = pairing.get('player2_deck_url')
                opponent_deck_url = pairing.get('player1_deck_url')

            # Fetch opponent user
            try:
                opponent_user = await self.bot.fetch_user(opponent_id)
            except Exception as e:
                logger.error(f"Failed to fetch opponent user {opponent_id}: {e}")
                await interaction.followup.send(
                    "Failed to fetch opponent information. Please try again.",
                    ephemeral=True,
                )
                return

            # Determine match type
            match_type = pairing.get('match_type', 'ranked')

            # Get run IDs for limited matches
            reporter_run_id = 0
            opponent_run_id = 0
            if match_type == 'limited':
                reporter_run = get_active_arena_run(interaction.user.id)
                opponent_run = get_active_arena_run(opponent_id)
                reporter_run_id = int(reporter_run['run_id']) if reporter_run else 0
                opponent_run_id = int(opponent_run['run_id']) if opponent_run else 0

            reporter_deck_text = f"\n**Your Deck:** {reporter_deck_url}" if reporter_deck_url else ""
            match_type_emoji, match_type_label = match_type_presentation(match_type)

            pairing_id = pairing.get('pairing_id', 0)
            match_card_view = create_match_card_view(
                bot=self.bot,
                pairing_id=pairing_id,
                player1_id=interaction.user.id,
                player1_global=interaction.user.global_name or interaction.user.display_name,
                player2_id=opponent_id,
                player2_global=opponent_user.global_name or opponent_user.display_name,
                player1_deck_url=reporter_deck_url,
                player2_deck_url=opponent_deck_url,
                match_start_time=datetime.datetime.now(),
                guild_id=guild_id,
                match_type=match_type,
                player1_run_id=reporter_run_id,
                player2_run_id=opponent_run_id,
            )

            # Try to send to DM first
            try:
                dm_msg = await interaction.user.send(
                    f"{match_type_emoji} **{match_type_label} Match Report**\n\n"
                    f"**Opponent:** {opponent_user.mention}{reporter_deck_text}\n\n"
                    f"Use the button below to report the result.\n\n"
                    f"{correction_tip(match_type=match_type)}",
                    view=match_card_view,
                )
                try:
                    update_match_card_message_ref(match_card_view.card_id, dm_msg.id, dm_msg.channel.id)
                except Exception:
                    logger.warning("Could not save match card message ref for card %s", match_card_view.card_id)
                await interaction.followup.send(
                    "✅ Match reporting buttons sent! Check your DMs.",
                    ephemeral=True,
                )
            except discord.Forbidden:
                # DM failed, fall back to DM-disabled channel
                dm_channel = self.bot.get_channel(config.DM_DISABLED_CHANNEL_ID)
                if dm_channel:
                    try:
                        # Grant permissions
                        guild = self.bot.get_guild(guild_id)
                        if guild:
                            member = guild.get_member(interaction.user.id)
                            if member:
                                await dm_channel.set_permissions(
                                    member, read_messages=True, send_messages=True
                                )

                        # No deck line here: this channel is public.
                        fb_msg = await send_with_tag_me(
                            dm_channel,
                            f"{interaction.user.mention} {match_type_emoji} **{match_type_label} Match Report**\n\n"
                            f"**Opponent:** {opponent_user.mention}\n\n"
                            f"Use the button below to report the result.\n\n"
                            f"{correction_tip(match_type=match_type)}",
                            view=match_card_view,
                        )
                        try:
                            update_match_card_message_ref(match_card_view.card_id, fb_msg.id, fb_msg.channel.id)
                        except Exception:
                            logger.warning("Could not save match card message ref for card %s", match_card_view.card_id)
                        await interaction.followup.send(
                            f"✅ Match reporting buttons sent to <#{config.DM_DISABLED_CHANNEL_ID}>!",
                            ephemeral=True,
                        )
                    except Exception as e:
                        logger.error(f"Failed to send to DM-disabled channel: {e}")
                        await interaction.followup.send(
                            "❌ Failed to send match reporting buttons. Please try again.",
                            ephemeral=True,
                        )
                else:
                    await interaction.followup.send(
                        "❌ Could not send DM and fallback channel not found. Please contact an admin.",
                        ephemeral=True,
                    )

        except Exception as e:
            # Catch-all for any unexpected errors
            logger.error(f"Report Last Match: Unexpected error for user {interaction.user.id}: {e}", exc_info=True)
            try:
                await interaction.followup.send(
                    f"❌ An unexpected error occurred: {str(e)}\nPlease contact an admin.",
                    ephemeral=True,
                )
            except Exception:
                # If even the followup fails, at least we logged it
                pass


class ActiveQueueButtons(JoinQueueButtons):
    """Buttons for active queue (includes Leave Queue button)"""

    @discord.ui.button(
        label="Leave Queue",
        style=discord.ButtonStyle.danger,
        custom_id="leave_lfg_queue",
    )
    async def leave_queue_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        """Remove user from the LFG queue (reuses !cancel logic)"""
        async with lfg_queue_lock:
            was_in_queue = interaction.user.id in lfg_queue
            if was_in_queue:
                log_user_left(interaction.user.id, lfg_queue.pop(interaction.user.id))

        if was_in_queue:
            # Send ephemeral confirmation
            await interaction.response.send_message(
                "You have been removed from the LFG queue.", ephemeral=True
            )

            # Update status message after leaving queue (same as !cancel)
            cog = self.bot.get_cog("LFGCog")
            if cog:
                await cog.update_lfg_status()
        else:
            # User not in queue
            await interaction.response.send_message(
                "You are not currently in the LFG queue.", ephemeral=True
            )
