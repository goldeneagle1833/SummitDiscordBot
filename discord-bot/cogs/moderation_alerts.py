"""DM the owner when a player blocks or reports someone, with Mute / Ban / Timeout.

Naming: moderators see "Mute" for a Discord timeout (internal action
"timeout") and "Timeout" for a pairing block (internal "pairing_block" /
button "pblock"), matching PSO's mod tools. Internal keys are unchanged so
old alert buttons and stored actions keep working.

Blocks come from the Summit profile page or Play Sorcery Online; reports come
from the Report Player button on match messages or Play Sorcery Online. Both
land in match_records.db, so this cog polls for new rows and DMs each one
once (``moderation_alerts`` remembers what was sent).

Each DM has **Timeout** and **Ban** buttons for the blocked / reported
player. Pressing one never acts straight away: it opens a form (a duration
picker for timeouts, plus a reason) and only **Submit** does it. The reason
is DMed to the player and goes in the Discord audit log; it never names who
reported or blocked them. The buttons are DynamicItems so they still work
after a bot restart.

Timeout and Ban are Discord's own: timeout mutes them in the Summit server,
ban removes them from it. **Pairing Block** is the ``!ban`` pairing-service
block (24/48/72 hours or lifetime); its form is the confirm step, and its
reasoning is DMed to the player. Every action is logged to
``moderation_actions`` (shown on the website's admin panel) and the admin
audit log. Pairing blocks set from the website are followed up here too:
the player is pulled out of the LFG queue and DMed.

The same alert is also posted in the moderator channel
(``MODERATION_ALERT_CHANNEL_ID``). Every alert has a **Group chat** button:
the first press makes a private channel in a private "Mod Chats" category
with the blocked / reported player and whoever pressed it; anyone who presses
it later (on that alert or any other alert about the same player) is added to
the same chat. The player only ever sees a neutral intro, never who reported
or blocked them. A **Close chat** button in the chat removes the player and
renames the channel ``closed-...`` so moderators keep the history. When a
chat opens, the mod channel (never the chat) gets a summary of every report,
block, note and past action against the player. Closing a chat saves the
conversation on the player's record and posts it as a .txt in the mod channel.

**Shadow ban** is silent: no DM, no Discord change. The player can still
queue and looks like they are searching but is never paired (same table as
the website's Mod Tools shadow ban). If they already are, the button offers
**Lift shadow ban** to the presser only.

Also: a **Note** button for private mod notes; a heads-up in the mod channel
when a player gets 3+ reports/blocks in 7 days (MODERATION_REPEAT_THRESHOLD /
MODERATION_REPEAT_DAYS); and a weekly summary every Monday 9 AM Eastern.
"""

import asyncio
import datetime
import io
import logging
from urllib.parse import quote
from zoneinfo import ZoneInfo

import discord
from discord.ext import commands, tasks

import config
from cogs.lfg.player_report import REASON_LABELS
from repositories.audit_repo import log_admin_action
from repositories.moderation_repo import (
    KIND_BLOCK,
    KIND_REPORT,
    add_moderation_note,
    block_key,
    count_recent_complaints,
    finish_match_flip,
    close_group_chat,
    get_group_chat_by_channel,
    get_history_counts,
    get_last_match_between,
    get_last_pairing_between,
    get_new_ban_targets,
    get_open_group_chat,
    get_pending_match_flips,
    get_pending_summary_requests,
    get_pending_web_pairing_blocks,
    get_player_record,
    get_profile_name,
    get_report,
    get_unsent_blocks,
    get_unsent_reports,
    get_unthanked_reports,
    get_weekly_stats,
    is_site_moderator,
    log_moderation_action,
    mark_alerted,
    mark_ban_handled,
    mark_reports_thanked,
    mark_flagged,
    mark_summary_done,
    mark_weekly_sent,
    recently_flagged,
    mark_bot_done,
    save_group_chat,
    weekly_sent,
)
from repositories.elo_repo import get_pairing_replay
from repositories.no_contest_repo import games_between as no_contest_games_between
from services.no_contest_reasons import reason_label as no_contest_reason_label
from repositories.pairing_bans_repo import get_pairing_ban
from repositories.shadow_bans_repo import is_shadow_banned, remove_shadow_ban, set_shadow_ban

logger = logging.getLogger("discord_bot")

MOD_TOOLS_URL = "https://sorcererssummit.com/mod-tools"
PROFILE_URL = "https://sorcererssummit.com/player"


def profile_url(user_id) -> str:
    """The player's public profile on the website."""
    return f"{PROFILE_URL}/{quote(str(user_id), safe='')}"


NO_CONTESTS_URL = f"{MOD_TOOLS_URL}?tab=no_contests"
# Daily no contest report: posted at this Eastern time, covering that day
NO_CONTEST_REPORT_TIME = datetime.time(hour=23, minute=55, tzinfo=ZoneInfo("America/New_York"))
NO_CONTEST_FAST_SECONDS = 120


def _parse_local(value):
    try:
        return datetime.datetime.fromisoformat(str(value).replace(" ", "T").split(".")[0])
    except (TypeError, ValueError):
        return None


def eastern_day_window(day):
    """(start, end) server-local naive ISO strings for one Eastern calendar day."""
    eastern = ZoneInfo("America/New_York")
    start = datetime.datetime.combine(day, datetime.time.min, tzinfo=eastern)
    end = start + datetime.timedelta(days=1)

    def local(dt):
        return dt.astimezone().replace(tzinfo=None).isoformat(timespec="seconds")

    return local(start), local(end)


def mod_page_url(target_id) -> str:
    """The player's page on the website's Mod Tools."""
    return f"{MOD_TOOLS_URL}/player/{target_id}"
MOD_PREFIX = "mod:"

# (minutes, label). Discord caps a timeout at 28 days.
TIMEOUT_CHOICES = [
    (60, "1 hour"),
    (1440, "1 day"),
    (10080, "1 week"),
    (40320, "28 days"),
]
DEFAULT_TIMEOUT_MINUTES = 1440
TIMEOUT_LABELS = dict(TIMEOUT_CHOICES)

SOURCE_LABELS = {"sorcery-online": "Play Sorcery Online"}

# Alerts that aren't about one report or block (website summary, repeat flag)
KIND_PLAYER = "player"

# Bruce's moderator channel; config.MODERATION_ALERT_CHANNEL_ID overrides it
# (set it to 0 to turn the channel copy off).
DEFAULT_ALERT_CHANNEL_ID = 1574423902254530713
# Bruce's private category for group chats; config.MODERATION_CHAT_CATEGORY_ID overrides it.
DEFAULT_CHAT_CATEGORY_ID = 1574425023563825192
CHAT_CATEGORY_NAME = "Mod Chats"
NOTE_PREFIX = "modnote:"
EASTERN = ZoneInfo("America/New_York")
TRANSCRIPT_LIMIT = 2000  # messages saved when a chat closes


def repeat_rule() -> tuple[int, int]:
    """(how many reports + blocks, within how many days) before the mod channel is warned."""
    count = int(getattr(config, "MODERATION_REPEAT_THRESHOLD", 3) or 3)
    days = int(getattr(config, "MODERATION_REPEAT_DAYS", 7) or 7)
    return count, days
CHAT_PREFIX = "modchat:"
CHAT_CLOSE_ID = "modchat-close"


def alert_recipient_ids() -> list[int]:
    """Who gets the DMs: MODERATION_ALERT_USER_IDS, else the owner."""
    ids = getattr(config, "MODERATION_ALERT_USER_IDS", None) or [getattr(config, "OWNER_ID", 0)]
    return [int(i) for i in ids if i]


def alert_channel_id() -> int:
    """The moderator channel that gets a copy of every alert (0 = none)."""
    value = getattr(config, "MODERATION_ALERT_CHANNEL_ID", DEFAULT_ALERT_CHANNEL_ID)
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _guild_id() -> int:
    return int(getattr(config, "SUMMIT_GUILD_ID", 0) or getattr(config, "GUILD_ID", 0) or 0)


def is_discord_id(value) -> bool:
    text = str(value or "")
    return text.isdigit() and 15 <= len(text) <= 25


def can_moderate(client, user) -> bool:
    """The alert recipients, website moderators, and server admins / Bot Admin / Judge."""
    if user.id in alert_recipient_ids():
        return True
    try:
        if is_site_moderator(user.id):
            return True
    except Exception as e:
        logger.warning(f"Moderator list check failed: {e}")
    guild = client.get_guild(_guild_id()) if client else None
    member = guild.get_member(user.id) if guild else None
    if member is None:
        return False
    from cogs.pairing_bans import member_is_admin
    return member_is_admin(member)


def _display(user) -> str:
    return getattr(user, "global_name", None) or getattr(user, "display_name", None) or str(user.id)


def format_duration(minutes) -> str:
    return TIMEOUT_LABELS.get(int(minutes or 0), f"{minutes} minutes")


# ── doing the action ─────────────────────────────────────────────────


def player_dm_embed(action: str, *, reason: str, minutes: int | None = None, server: str | None = None):
    """The DM a player gets when they are muted (Discord timeout) or banned.

    Only the reason the admin typed; never who reported or blocked them.
    """
    server = server or "the Sorcerers Summit Discord"
    if action == "timeout":
        until = discord.utils.utcnow() + datetime.timedelta(minutes=int(minutes or DEFAULT_TIMEOUT_MINUTES))
        embed = discord.Embed(
            title=f"You've been muted in {server}",
            description="You can't chat, react or join voice in the server until it ends.",
            color=discord.Color.orange(),
        )
        embed.add_field(name="Length", value=format_duration(minutes), inline=True)
        unix = int(until.timestamp())
        embed.add_field(name="Ends", value=f"<t:{unix}:f> (<t:{unix}:R>)", inline=True)
    else:
        embed = discord.Embed(
            title=f"You've been banned from {server}",
            color=discord.Color.red(),
        )
    embed.add_field(name="Reason", value=(reason or "-")[:1024], inline=False)
    embed.set_footer(text="If you think this is a mistake, please contact a server admin.")
    return embed


def audit_log_reason(reason: str | None, source_kind: str | None, source_ref: str | None, by: str) -> str:
    """Reason shown in Discord's audit log: the admin's reason, the report number, who did it."""
    text = (reason or "Summit block/report alert").strip()
    tag = f"report #{source_ref}" if source_kind == KIND_REPORT and str(source_ref or "").isdigit() else None
    suffix = f" ({tag}, by {by})" if tag else f" (by {by})"
    return text[: 500 - len(suffix)] + suffix


async def _dm_player(client, target_id: int, embed):
    """DM the player. Returns the message, or None if their DMs are closed."""
    try:
        user = client.get_user(int(target_id)) or await client.fetch_user(int(target_id))
        return await user.send(embed=embed)
    except (discord.Forbidden, discord.HTTPException, discord.NotFound) as e:
        logger.warning(f"Could not DM moderation notice to {target_id}: {e}")
        return None


async def perform_moderation(
    client,
    *,
    action: str,
    target_id: int,
    moderator,
    minutes: int | None = None,
    reason: str | None = None,
    source_kind: str | None = None,
    source_ref: str | None = None,
    target_name: str | None = None,
    notify_player: bool = True,
) -> tuple[bool, str]:
    """Time out or ban ``target_id`` in the Summit server. Returns (ok, message).

    With ``notify_player`` the player is DMed the action and ``reason``. A ban
    DM goes first (once banned they share no server with the bot, so a DM
    would fail) and is deleted again if Discord refuses the ban.
    """
    guild = client.get_guild(_guild_id())
    if guild is None:
        return False, "I can't find the Summit server right now. Try again in a minute."

    by = _display(moderator)
    audit_reason = audit_log_reason(reason, source_kind, source_ref, by)
    server = getattr(guild, "name", None)
    server = server if isinstance(server, str) and server else None
    dm = None
    try:
        if action == "timeout":
            minutes = int(minutes or DEFAULT_TIMEOUT_MINUTES)
            member = guild.get_member(int(target_id))
            if member is None:
                member = await guild.fetch_member(int(target_id))
            await member.timeout(datetime.timedelta(minutes=minutes), reason=audit_reason)
            target_name = target_name or _display(member)
            done = f"Muted **{target_name}** for {format_duration(minutes)}."
            if notify_player:
                dm = await _dm_player(
                    client, target_id,
                    player_dm_embed("timeout", reason=reason, minutes=minutes, server=server),
                )
        elif action == "ban":
            if notify_player:
                dm = await _dm_player(client, target_id, player_dm_embed("ban", reason=reason, server=server))
            try:
                await guild.ban(
                    discord.Object(id=int(target_id)),
                    reason=audit_reason,
                    delete_message_seconds=0,
                )
            except discord.HTTPException:
                if dm is not None:
                    try:
                        await dm.delete()
                    except discord.HTTPException:
                        pass
                raise
            done = f"Banned **{target_name or target_id}** from the server."
        else:
            return False, "Unknown action."
    except discord.NotFound:
        return False, "They are not in the Summit server any more, so there is nobody to mute."
    except discord.Forbidden:
        return False, (
            "Discord refused. The bot needs Moderate Members (mute) or Ban Members, "
            "and its role must be above theirs. Server admins can't be muted."
        )
    except discord.HTTPException as e:
        return False, f"Discord returned an error: {e}"

    if notify_player:
        done += " They were DMed the reason." if dm is not None else " I couldn't DM them (their DMs are closed)."

    try:
        log_moderation_action(
            target_id=target_id,
            target_name=target_name,
            action=action,
            duration_minutes=minutes if action == "timeout" else None,
            reason=reason,
            source_kind=source_kind,
            source_ref=source_ref,
            by_id=moderator.id,
            by_name=by,
            via="discord",
        )
        log_admin_action(
            moderator.id, by, f"discord_{action}",
            target_id=target_id, target_name=target_name,
            new_state={"minutes": minutes} if action == "timeout" else None,
            details=reason,
        )
    except Exception as e:
        logger.error(f"Moderation action done but not logged: {e}", exc_info=True)

    logger.info("Moderation: %s %s %s (%s)", by, action, target_id, minutes)
    return True, done


# ── reason form (the confirm step) ───────────────────────────────────


class ModerationReasonModal(discord.ui.Modal):
    """Timeout / Ban form: duration (timeouts) and a reason, then Submit.

    Discord supplies Cancel and Submit, so Submit is the confirm step. The
    reason is DMed to the player and goes in the audit log.
    """

    def __init__(self, *, action, target_id, target_name, source_kind, source_ref, default_reason=""):
        verb = "Mute" if action == "timeout" else "Ban"
        super().__init__(title=f"{verb} {target_name}"[:45], timeout=600)
        self.action = action
        self.target_id = int(target_id)
        self.target_name = target_name
        self.source_kind = source_kind
        self.source_ref = source_ref

        self.duration = None
        if action == "timeout":
            self.duration = discord.ui.Select(
                placeholder="How long?",
                min_values=1,
                max_values=1,
                required=True,
                options=[
                    discord.SelectOption(label=label, value=str(m), default=m == DEFAULT_TIMEOUT_MINUTES)
                    for m, label in TIMEOUT_CHOICES
                ],
            )
            self.add_item(discord.ui.Label(
                text="How long",
                description="They can't chat, react or join voice until it ends.",
                component=self.duration,
            ))

        self.reason = discord.ui.TextInput(
            label="Reason (sent to the player)",
            style=discord.TextStyle.paragraph,
            placeholder=(
                "Why are they being muted? They get this in a DM."
                if action == "timeout"
                else "Why are they being banned? They get this in a DM before the ban."
            ),
            default=(default_reason or "")[:1000] or None,
            required=True,
            min_length=3,
            max_length=1000,
        )
        self.add_item(self.reason)

    @property
    def minutes(self) -> int:
        if self.duration is not None and self.duration.values:
            return int(self.duration.values[0])
        return DEFAULT_TIMEOUT_MINUTES

    async def on_submit(self, interaction: discord.Interaction):
        if not can_use_mod_buttons(interaction.client, interaction):
            await interaction.response.send_message("Only admins and moderators can do this.", ephemeral=True)
            return
        await interaction.response.defer()
        ok, message = await perform_moderation(
            interaction.client,
            action=self.action,
            target_id=self.target_id,
            moderator=interaction.user,
            minutes=self.minutes,
            reason=self.reason.value.strip(),
            source_kind=self.source_kind,
            source_ref=self.source_ref,
            target_name=self.target_name,
        )
        text = message if ok else f"Not done: {message}"
        if ok:
            text += f"\nReason: {self.reason.value.strip()[:1500]}"
        await interaction.followup.send(text)

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        logger.error(f"ModerationReasonModal error: {error}", exc_info=True)
        msg = f"Something went wrong: {error}"
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)


# ── pairing block form ───────────────────────────────────────────────


def _pairing_modal_class():
    from cogs.pairing_bans import PairingBanModal
    return PairingBanModal


class AlertPairingBlockModal:
    """Builds the ``!ban`` form for an alert, prefilled, and logs the result.

    The form (duration + reasoning, then Submit) is the confirm step.
    """

    @staticmethod
    def build(bot, target, admin, *, default_reason, source_kind, source_ref):
        base = _pairing_modal_class()

        class _Modal(base):
            async def on_submit(self, interaction: discord.Interaction):
                await super().on_submit(interaction)
                if not self.applied_label:
                    return
                try:
                    log_moderation_action(
                        target_id=target.id,
                        target_name=_display(target),
                        action="pairing_block",
                        duration_label=self.applied_label,
                        reason=self.reason.value.strip(),
                        source_kind=source_kind,
                        source_ref=source_ref,
                        by_id=admin.id,
                        by_name=_display(admin),
                        via="discord",
                    )
                except Exception as e:
                    logger.error(f"Pairing block done but not logged: {e}", exc_info=True)

        modal = _Modal(bot, target, admin)
        modal.reason.default = (default_reason or "")[:1000]
        return modal


# ── shadow ban form ──────────────────────────────────────────────────


def apply_shadow_ban(*, target_id, target_name, moderator, reason, source_kind=None, source_ref=None,
                     lift=False) -> tuple[bool, str]:
    """Shadow ban (or lift) silently: no DM, no Discord change. Returns (ok, message).

    Same table and log as the website's Mod Tools shadow ban; matchmaking
    applies it through is_blocked_pair.
    """
    by = _display(moderator)
    action = "lift_shadow_ban" if lift else "shadow_ban"
    if lift:
        if not remove_shadow_ban(target_id):
            return False, f"**{target_name}** isn't shadow banned."
        done = f"Lifted the shadow ban on **{target_name}**. They can be paired again. They were not told."
    else:
        set_shadow_ban(target_id, user_name=target_name, by_id=moderator.id, by_name=by, reason=reason)
        done = (
            f"Shadow banned **{target_name}**. They can still queue and look like they are searching, "
            "but they will never be paired. They were not told. Lift it from this button or Mod Tools."
        )
    try:
        log_moderation_action(
            target_id=target_id, target_name=target_name, action=action,
            duration_label=None if lift else "Until lifted", reason=reason,
            source_kind=source_kind, source_ref=source_ref,
            by_id=moderator.id, by_name=by, via="discord",
        )
        log_admin_action(
            moderator.id, by, f"discord_{action}",
            target_id=target_id, target_name=target_name, details=reason,
        )
    except Exception as e:
        logger.error(f"Shadow ban done but not logged: {e}", exc_info=True)
    logger.info("Moderation: %s %s %s", by, action, target_id)
    return True, done


class ShadowBanModal(discord.ui.Modal):
    """Shadow ban form: a reason only mods see, then Submit (the confirm step)."""

    def __init__(self, *, target_id, target_name, source_kind, source_ref):
        super().__init__(title=f"Shadow ban {target_name}"[:45], timeout=600)
        self.target_id = int(target_id)
        self.target_name = target_name
        self.source_kind = source_kind
        self.source_ref = source_ref
        self.reason = discord.ui.TextInput(
            label="Reason (only mods see this)",
            style=discord.TextStyle.paragraph,
            placeholder="They can still queue but are never paired, and they are not told. Lasts until lifted.",
            required=True,
            min_length=3,
            max_length=1000,
        )
        self.add_item(self.reason)

    async def on_submit(self, interaction: discord.Interaction):
        if not can_use_mod_buttons(interaction.client, interaction):
            await interaction.response.send_message("Only admins and moderators can do this.", ephemeral=True)
            return
        reason = self.reason.value.strip()
        ok, message = apply_shadow_ban(
            target_id=self.target_id, target_name=self.target_name, moderator=interaction.user,
            reason=reason, source_kind=self.source_kind, source_ref=self.source_ref,
        )
        text = message if ok else f"Not done: {message}"
        if ok:
            text += f"\nReason: {reason[:1500]}"
        await interaction.response.send_message(text)


class LiftShadowBanView(discord.ui.View):
    """Shown (only to the presser) when the player is already shadow banned."""

    def __init__(self, *, target_id, target_name, source_kind, source_ref):
        super().__init__(timeout=300)
        self.target_id = int(target_id)
        self.target_name = target_name
        self.source_kind = source_kind
        self.source_ref = source_ref

    @discord.ui.button(label="Lift shadow ban", style=discord.ButtonStyle.primary)
    async def lift(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not can_use_mod_buttons(interaction.client, interaction):
            await interaction.response.send_message("Only admins and moderators can do this.", ephemeral=True)
            return
        ok, message = apply_shadow_ban(
            target_id=self.target_id, target_name=self.target_name, moderator=interaction.user,
            reason=None, source_kind=self.source_kind, source_ref=self.source_ref, lift=True,
        )
        button.disabled = True
        await interaction.response.edit_message(content=message if ok else f"Not done: {message}", view=self)


# ── buttons on the alert ─────────────────────────────────────────────


BUTTON_LABELS = {"timeout": "Mute", "ban": "Ban", "pblock": "Timeout", "shadow": "Shadow ban"}


class PersistentModerationButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"mod:(?P<action>timeout|ban|pblock|shadow):(?P<target>\d+):(?P<kind>block|report|player):(?P<ref>[\w-]*)",
):
    """Timeout / Ban button on a block or report DM.

    ``ref`` is the report id, or the blocker's id for a block.
    """

    def __init__(self, action: str, target_id: int, kind: str, ref: str = ""):
        self.action = action
        self.target_id = int(target_id)
        self.kind = kind
        self.ref = str(ref or "")
        super().__init__(
            discord.ui.Button(
                label=BUTTON_LABELS[action],
                style=discord.ButtonStyle.danger if action == "ban" else discord.ButtonStyle.secondary,
                custom_id=f"{MOD_PREFIX}{action}:{self.target_id}:{kind}:{self.ref}",
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["action"], int(match["target"]), match["kind"], match["ref"])

    async def callback(self, interaction: discord.Interaction):
        if not can_use_mod_buttons(interaction.client, interaction):
            await interaction.response.send_message(
                "Only admins and moderators can use these buttons.", ephemeral=True
            )
            return
        if self.action == "shadow":
            target_name = await resolve_name(interaction.client, self.target_id)
            if is_shadow_banned(self.target_id):
                await interaction.response.send_message(
                    f"**{target_name}** is already shadow banned (never paired, not told).",
                    view=LiftShadowBanView(
                        target_id=self.target_id, target_name=target_name,
                        source_kind=self.kind, source_ref=self.ref,
                    ),
                    ephemeral=True,
                )
                return
            await interaction.response.send_modal(ShadowBanModal(
                target_id=self.target_id, target_name=target_name,
                source_kind=self.kind, source_ref=self.ref,
            ))
            return
        if self.action == "pblock":
            if interaction.client.get_cog("PairingBanCog") is None:
                await interaction.response.send_message("Timeouts (pairing blocks) are not available.", ephemeral=True)
                return
            try:
                target = interaction.client.get_user(self.target_id) or await interaction.client.fetch_user(
                    self.target_id
                )
            except discord.HTTPException:
                await interaction.response.send_message("I can't find that Discord account.", ephemeral=True)
                return
            modal = AlertPairingBlockModal.build(
                interaction.client, target, interaction.user,
                default_reason=self._player_reason(),
                source_kind=self.kind, source_ref=self.ref,
            )
            await interaction.response.send_modal(modal)
            return
        target_name = await resolve_name(interaction.client, self.target_id)
        modal = ModerationReasonModal(
            action=self.action,
            target_id=self.target_id,
            target_name=target_name,
            source_kind=self.kind,
            source_ref=self.ref,
            default_reason=self._player_reason(),
        )
        await interaction.response.send_modal(modal)

    def _player_reason(self) -> str:
        """Starting text for the reason box, which the player sees.

        Never names who reported or blocked them.
        """
        if self.kind == KIND_REPORT and self.ref.isdigit():
            report = get_report(int(self.ref))
            if report and report["reasons"]:
                labels = [REASON_LABELS.get(r, r).replace("Opponent ", "") for r in report["reasons"]]
                return "Reported after a match: " + "; ".join(labels)
            return "Reported after a match"
        if self.kind == KIND_PLAYER:
            return ""
        return "Blocked by other players"


# ── group chat ───────────────────────────────────────────────────────


CHAT_MEMBER_PERMS = dict(
    view_channel=True, send_messages=True, read_message_history=True,
    attach_files=True, embed_links=True, add_reactions=True,
)


def can_use_mod_buttons(client, interaction) -> bool:
    """Anyone pressing a button in the moderator channel (only mods can see
    it), plus admins, website moderators and the DM recipients anywhere."""
    channel_id = alert_channel_id()
    if channel_id and getattr(interaction, "channel_id", None) == channel_id:
        return True
    return can_moderate(client, interaction.user)


def chat_channel_name(player_name: str) -> str:
    slug = "".join(c if c.isalnum() else "-" for c in str(player_name).lower())
    slug = "-".join(part for part in slug.split("-") if part)[:80] or "player"
    return f"mod-chat-{slug}"


def chat_intro_embed(player_name: str, kind: str) -> discord.Embed:
    """What the player sees when the chat opens. Never names who reported or blocked them."""
    about = (
        "a player report from one of your recent matches"
        if kind == KIND_REPORT
        else "some of your recent games"
    )
    embed = discord.Embed(
        title="A Summit moderator would like to talk with you",
        description=(
            f"Hi {player_name}, a moderator from the Sorcerers Summit would like to chat about {about}.\n\n"
            "This channel is private: only you and the Summit moderators in it can see it. "
            "Please reply here when you get a chance."
        ),
        color=discord.Color.blurple(),
    )
    embed.set_footer(text="Moderators: press Close chat when you're done.")
    return embed


async def _chat_category(guild):
    """The private category for group chats: config id, else "Mod Chats", made if missing."""
    cat_id = int(getattr(config, "MODERATION_CHAT_CATEGORY_ID", DEFAULT_CHAT_CATEGORY_ID) or 0)
    if cat_id:
        category = guild.get_channel(cat_id)
        if category is not None:
            return category
    for category in getattr(guild, "categories", []) or []:
        if str(category.name).lower() == CHAT_CATEGORY_NAME.lower():
            return category
    return await guild.create_category(
        CHAT_CATEGORY_NAME,
        overwrites={
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            guild.me: discord.PermissionOverwrite(view_channel=True, manage_channels=True),
        },
        reason="Private category for moderator group chats",
    )


async def _member(guild, user_id):
    member = guild.get_member(int(user_id))
    if member is None:
        member = await guild.fetch_member(int(user_id))
    return member


def _short_date(value) -> str:
    return str(value or "")[:10] or "?"


def _clip(text, n=120) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


async def build_player_summary_embed(client, target_id, player_name: str, chat_channel=None, *, title=None) -> discord.Embed:
    """Everything on record about the player, for the mod channel only.

    It names reporters and blockers, so it is never posted in the chat itself.
    """
    record = get_player_record(target_id)
    embed = discord.Embed(
        title=title or f"Player summary: {player_name}",
        description=(
            (f"Group chat: {chat_channel.mention}\n" if chat_channel is not None else "")
            + f"{record['report_total']} report(s) and {record['block_total']} block(s) against them in total."
        ),
        color=discord.Color.orange(),
    )
    reasons = {}
    for report in record["reports"]:
        for r in report["reasons"]:
            label = REASON_LABELS.get(r, r)
            reasons[label] = reasons.get(label, 0) + 1
    if reasons:
        common = sorted(reasons.items(), key=lambda kv: -kv[1])
        embed.add_field(
            name="Most reported for",
            value="\n".join(f"- {label} ({n})" for label, n in common[:6])[:1024],
            inline=False,
        )
    if record["reports"]:
        lines = []
        for report in record["reports"]:
            who = report.get("reporter_name") or report["reporter_id"]
            what = ", ".join(REASON_LABELS.get(r, r) for r in report["reasons"]) or "-"
            line = f"**#{report['id']}** {_short_date(report['created_at'])} by {who}: {what}"
            if report.get("details"):
                line += f" · \"{_clip(report['details'], 80)}\""
            lines.append(line)
        more = record["report_total"] - len(record["reports"])
        if more > 0:
            lines.append(f"…and {more} older")
        embed.add_field(name="Reports (newest first)", value=_join_lines(lines), inline=False)
    if record["blocks"]:
        lines = []
        for block in record["blocks"]:
            who = await resolve_name(client, block["user_id"])
            lines.append(f"{_short_date(block['created_at'])} by {who}: {_clip(block.get('reason') or '-', 80)}")
        more = record["block_total"] - len(record["blocks"])
        if more > 0:
            lines.append(f"…and {more} older")
        embed.add_field(name="Blocks (newest first)", value=_join_lines(lines), inline=False)
    if record["actions"]:
        lines = []
        for action in record["actions"]:
            name = {"timeout": "Mute", "ban": "Ban", "pairing_block": "Timeout"}.get(
                action["action"], str(action["action"]).replace("_", " ").capitalize()
            )
            length = action.get("duration_label") or (
                format_duration(action["duration_minutes"]) if action.get("duration_minutes") else ""
            )
            bits = f"{_short_date(action['created_at'])} {name}"
            if length:
                bits += f" ({length})"
            if action.get("by_name"):
                bits += f" by {action['by_name']}"
            if action.get("reason"):
                bits += f": {_clip(action['reason'], 60)}"
            lines.append(bits)
        embed.add_field(name="Past actions", value=_join_lines(lines), inline=False)
    if record.get("notes"):
        lines = [
            f"{_short_date(n['created_at'])} {n.get('by_name') or '?'}: {_clip(n['note'], 150)}"
            for n in record["notes"]
        ]
        embed.add_field(name="Mod notes", value=_join_lines(lines), inline=False)
    if record.get("chats"):
        lines = []
        for chat in record["chats"]:
            line = f"{_short_date(chat['created_at'])} opened by {chat.get('opened_by_name') or '?'}"
            line += f", closed by {chat.get('closed_by_name') or '?'}"
            if chat.get("message_count") is not None:
                line += f" ({chat['message_count']} messages saved)"
            lines.append(line)
        embed.add_field(name="Past group chats", value=_join_lines(lines), inline=False)
    if not (record["reports"] or record["blocks"] or record["actions"] or record.get("notes")):
        embed.add_field(name="Record", value="Nothing on record yet.", inline=False)
    embed.set_footer(text="Mod channel only. The player can't see this.")
    return embed


def _join_lines(lines) -> str:
    """Join lines into one embed field (1024 max), dropping the tail if needed."""
    out = []
    for line in lines:
        if len("\n".join(out + [line])) > 1000:
            out.append("…")
            break
        out.append(line)
    return "\n".join(out) or "-"


async def _post_to_mod_channel(client, text: str, embed=None, file=None, view=None):
    channel_id = alert_channel_id()
    if not channel_id:
        return
    try:
        channel = client.get_channel(channel_id) or await client.fetch_channel(channel_id)
        kwargs = {"embed": embed, "allowed_mentions": discord.AllowedMentions.none()}
        if file is not None:
            kwargs["file"] = file
        if view is not None:
            kwargs["view"] = view
        await channel.send(text, **kwargs)
    except Exception as e:
        logger.warning(f"Moderation: could not post to mod channel: {e}")


async def open_or_join_group_chat(client, *, target_id, kind, ref, moderator) -> tuple[bool, str]:
    """Make the player's private chat (or reuse the open one) and add ``moderator``.

    Returns (ok, message for the moderator).
    """
    guild = client.get_guild(_guild_id())
    if guild is None:
        return False, "I can't find the Summit server right now. Try again in a minute."
    if int(target_id) == int(moderator.id):
        return False, "You can't open a group chat with yourself."
    try:
        player = await _member(guild, target_id)
    except discord.NotFound:
        return False, "They're not in the Summit server any more, so I can't add them to a chat."
    except discord.HTTPException as e:
        return False, f"Discord returned an error: {e}"
    try:
        mod_member = await _member(guild, moderator.id)
    except discord.HTTPException:
        return False, "You need to be in the Summit server to join the chat."

    player_name = await resolve_name(client, target_id, _display(player))
    by = _display(moderator)
    tag = {KIND_REPORT: f"report #{ref}", KIND_BLOCK: "block"}.get(kind, "from a player summary")

    try:
        existing = get_open_group_chat(target_id)
        channel = guild.get_channel(int(existing["channel_id"])) if existing else None
        if existing and channel is None:
            # Someone deleted the channel by hand; start a fresh one.
            close_group_chat(existing["channel_id"], "channel deleted")
            existing = None

        if channel is not None:
            overwrite = channel.overwrites_for(mod_member)
            if overwrite.view_channel:
                return True, f"You're already in the chat with {player_name}: {channel.mention}"
            await channel.set_permissions(
                mod_member, overwrite=discord.PermissionOverwrite(**CHAT_MEMBER_PERMS),
                reason=f"Moderator joined group chat ({tag})",
            )
            await channel.send(f"{mod_member.mention} joined the chat.")
            await _post_to_mod_channel(
                client, f"**{by}** joined the group chat with **{player_name}** ({tag}): {channel.mention}"
            )
            return True, f"Added you to the chat with {player_name}: {channel.mention}"

        category = await _chat_category(guild)
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            guild.me: discord.PermissionOverwrite(manage_channels=True, **CHAT_MEMBER_PERMS),
            player: discord.PermissionOverwrite(**CHAT_MEMBER_PERMS),
            mod_member: discord.PermissionOverwrite(**CHAT_MEMBER_PERMS),
        }
        channel = await guild.create_text_channel(
            chat_channel_name(player_name),
            category=category,
            overwrites=overwrites,
            reason=f"Moderator group chat with {player_name} ({tag}, opened by {by})",
        )
        save_group_chat(
            target_id=target_id, channel_id=channel.id, source_kind=kind, source_ref=ref,
            opened_by_id=moderator.id, opened_by_name=by,
        )
        view = discord.ui.View(timeout=None)
        view.add_item(PersistentCloseChatButton())
        await channel.send(
            content=f"{player.mention} {mod_member.mention}",
            embed=chat_intro_embed(player_name, kind),
            view=view,
        )
    except discord.Forbidden:
        return False, (
            "Discord refused. The bot needs the Manage Channels and Manage Roles permissions "
            "to make the private chat."
        )
    except discord.HTTPException as e:
        return False, f"Discord returned an error: {e}"

    try:
        log_admin_action(
            moderator.id, by, "moderation_group_chat",
            target_id=target_id, target_name=player_name, details=f"{tag}, channel {channel.id}",
        )
    except Exception as e:
        logger.error(f"Group chat opened but not logged: {e}", exc_info=True)
    try:
        summary = await build_player_summary_embed(client, target_id, player_name, channel)
    except Exception as e:
        logger.error(f"Group chat summary failed: {e}", exc_info=True)
        summary = None
    await _post_to_mod_channel(
        client, f"**{by}** opened a group chat with **{player_name}** ({tag}): {channel.mention}", embed=summary
    )
    return True, f"Opened a private chat with {player_name}: {channel.mention}"


class PersistentGroupChatButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"modchat:(?P<target>\d+):(?P<kind>block|report|player):(?P<ref>[\w-]*)",
):
    """Group chat button on a block / report alert."""

    def __init__(self, target_id: int, kind: str, ref: str = ""):
        self.target_id = int(target_id)
        self.kind = kind
        self.ref = str(ref or "")
        super().__init__(
            discord.ui.Button(
                label="Group chat",
                style=discord.ButtonStyle.primary,
                custom_id=f"{CHAT_PREFIX}{self.target_id}:{kind}:{self.ref}",
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["target"]), match["kind"], match["ref"])

    async def callback(self, interaction: discord.Interaction):
        if not can_use_mod_buttons(interaction.client, interaction):
            await interaction.response.send_message("Only moderators can use this button.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        ok, message = await open_or_join_group_chat(
            interaction.client, target_id=self.target_id, kind=self.kind, ref=self.ref,
            moderator=interaction.user,
        )
        await interaction.followup.send(message if ok else f"Not done: {message}", ephemeral=True)


class PersistentCloseChatButton(discord.ui.DynamicItem[discord.ui.Button], template=r"modchat-close"):
    """Close chat button inside a group chat. Any moderator in the chat can press it."""

    def __init__(self):
        super().__init__(
            discord.ui.Button(label="Close chat", style=discord.ButtonStyle.secondary, custom_id=CHAT_CLOSE_ID)
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        channel = interaction.channel
        chat = get_group_chat_by_channel(getattr(channel, "id", 0))
        if chat is None or chat.get("closed_at"):
            await interaction.response.send_message("This chat is already closed.", ephemeral=True)
            return
        if str(interaction.user.id) == str(chat["target_id"]):
            await interaction.response.send_message("Only a moderator can close this chat.", ephemeral=True)
            return
        # Show "Summit Bot is thinking..." so the press visibly does something
        # while the transcript is read (a plain defer shows nothing at all).
        await interaction.response.defer(thinking=True)
        try:
            await _close_chat(interaction, channel, chat)
        except Exception as e:
            logger.error(f"Close chat failed in channel {getattr(channel, 'id', '?')}: {e}", exc_info=True)
            try:
                await interaction.followup.send(f"Not done: something went wrong closing the chat ({e}).")
            except Exception:
                pass


RENAME_TIMEOUT = 10  # seconds; Discord allows only 2 channel renames per 10 minutes


async def _close_chat(interaction, channel, chat) -> None:
    by = _display(interaction.user)
    transcript, message_count = await build_transcript(channel)
    guild = channel.guild
    player = guild.get_member(int(chat["target_id"])) or discord.Object(id=int(chat["target_id"]))
    try:
        await channel.set_permissions(player, overwrite=None, reason=f"Group chat closed by {by}")
    except discord.Forbidden:
        await interaction.followup.send(
            "Not done: Discord refused to remove the player. The bot needs the **Manage Roles** "
            "permission (Server Settings > Roles > Summit Bot) to change who can see this channel."
        )
        return
    except discord.HTTPException as e:
        await interaction.followup.send(f"Not done: Discord returned an error removing the player: {e}")
        return

    # The player is out, so the chat counts as closed from here on, even if the
    # rename below fails or Discord's rename limit makes it wait.
    close_group_chat(channel.id, by, transcript=transcript, message_count=message_count)
    renamed = True
    name = str(channel.name)
    if not name.startswith("closed-"):
        try:
            await asyncio.wait_for(
                channel.edit(name=f"closed-{name}"[:100], reason=f"Group chat closed by {by}"),
                timeout=RENAME_TIMEOUT,
            )
        except (asyncio.TimeoutError, discord.HTTPException) as e:
            logger.warning(f"Closed group chat {channel.id} but could not rename it: {e}")
            renamed = False

    note = "" if renamed else " (Discord wouldn't let me rename the channel right now, but the chat is closed.)"
    await interaction.followup.send(
        f"Chat closed by **{by}**. The player can't see this channel any more. "
        "The conversation is saved on their record (and posted in the mod channel), "
        f"so you can delete this channel whenever you like.{note}"
    )
    player_name = await resolve_name(interaction.client, chat["target_id"])
    file = None
    if transcript:
        file = discord.File(
            io.BytesIO(transcript.encode("utf-8")),
            filename=f"{name.removeprefix('closed-')}-{datetime.date.today()}.txt",
        )
    await _post_to_mod_channel(
        interaction.client,
        f"**{by}** closed the group chat with **{player_name}** ({message_count} messages saved).",
        file=file,
    )


async def build_transcript(channel) -> tuple[str, int]:
    """The chat as plain text, oldest first, for the player's record."""
    lines = []
    try:
        async for message in channel.history(limit=TRANSCRIPT_LIMIT, oldest_first=True):
            when = message.created_at.astimezone(EASTERN).strftime("%Y-%m-%d %I:%M %p")
            who = _display(message.author)
            parts = [message.content] if message.content else []
            for embed in message.embeds or []:
                parts.append(f"[{embed.title or 'embed'}]")
            for attachment in message.attachments or []:
                parts.append(f"[attachment: {attachment.url}]")
            lines.append(f"[{when}] {who}: {' '.join(parts) or '-'}")
    except Exception as e:
        logger.warning(f"Could not read group chat history for transcript: {e}")
    return "\n".join(lines), len(lines)


class ModNoteModal(discord.ui.Modal):
    """Private mod note on a player. Never shown to the player."""

    def __init__(self, target_id: int, target_name: str):
        super().__init__(title=f"Note on {target_name}"[:45], timeout=600)
        self.target_id = str(target_id)
        self.target_name = target_name
        self.note = discord.ui.TextInput(
            label="Note (only moderators see this)",
            style=discord.TextStyle.paragraph,
            placeholder="e.g. Talked to them in group chat, they apologised.",
            required=True,
            min_length=3,
            max_length=1000,
        )
        self.add_item(self.note)

    async def on_submit(self, interaction: discord.Interaction):
        text = self.note.value.strip()
        by = _display(interaction.user)
        add_moderation_note(self.target_id, text, interaction.user.id, by)
        await interaction.response.send_message(f"Note saved on {self.target_name}.", ephemeral=True)
        await _post_to_mod_channel(
            interaction.client, f"**{by}** added a note on **{self.target_name}**: {_clip(text, 300)}"
        )


class PersistentNoteButton(discord.ui.DynamicItem[discord.ui.Button], template=r"modnote:(?P<target>[\w-]+)"):
    """Note button on alerts: adds a private mod note to the player's record."""

    def __init__(self, target_id):
        self.target_id = str(target_id)
        super().__init__(
            discord.ui.Button(
                label="Note", style=discord.ButtonStyle.secondary, custom_id=f"{NOTE_PREFIX}{self.target_id}"
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["target"])

    async def callback(self, interaction: discord.Interaction):
        if not can_use_mod_buttons(interaction.client, interaction):
            await interaction.response.send_message("Only moderators can use this button.", ephemeral=True)
            return
        name = await resolve_name(interaction.client, self.target_id)
        await interaction.response.send_modal(ModNoteModal(self.target_id, name))


def moderation_view(target_id, kind: str, ref) -> discord.ui.View:
    """Buttons for one alert. A non-Discord account gets only Note and the Mod Tools link."""
    view = discord.ui.View(timeout=None)
    if is_discord_id(target_id):
        view.add_item(PersistentModerationButton("timeout", int(target_id), kind, str(ref or "")))
        view.add_item(PersistentModerationButton("ban", int(target_id), kind, str(ref or "")))
        view.add_item(PersistentModerationButton("pblock", int(target_id), kind, str(ref or "")))
        view.add_item(PersistentModerationButton("shadow", int(target_id), kind, str(ref or "")))
        view.add_item(PersistentGroupChatButton(int(target_id), kind, str(ref or "")))
    if len(f"{NOTE_PREFIX}{target_id}") <= 100:
        view.add_item(PersistentNoteButton(target_id))
    view.add_item(discord.ui.Button(label="Mod Tools", style=discord.ButtonStyle.link, url=mod_page_url(target_id)))
    return view


# ── building the DM ──────────────────────────────────────────────────


async def resolve_name(client, user_id, fallback=None) -> str:
    name = get_profile_name(user_id)
    if name:
        return name
    if is_discord_id(user_id) and client is not None:
        try:
            user = client.get_user(int(user_id)) or await client.fetch_user(int(user_id))
            return _display(user)
        except Exception:
            pass
    return fallback or str(user_id)


def _who(name, user_id) -> str:
    link = f"[View profile]({profile_url(user_id)})"
    if is_discord_id(user_id):
        return f"{name} (<@{user_id}>)\n`{user_id}`\n{link}"
    return f"{name}\n`{user_id}` (no Discord account)\n{link}"


def _history_line(target_id) -> str:
    counts = get_history_counts(target_id)
    return f"{counts['reports']} report(s) and {counts['blocks']} block(s) against them in total"


_KIND_LABELS = {"testing": "Casual", "casual": "Casual", "precon": "Precon ladder"}

_PAIRING_STATUS = {
    "active": "Paired, no result reported yet",
    "reported": "Result reported",
    "cancelled": "Cancelled",
    "expired": "Expired with no result",
}


def _kind(value) -> str:
    value = str(value or "ranked").lower()
    return _KIND_LABELS.get(value, value.capitalize())


def _short_time(value) -> str:
    """'2026-12-29 07:51' from an ISO timestamp (date only if no time)."""
    text = str(value or "").replace("T", " ")
    return text[:16] if len(text) >= 16 else (text[:10] or "?")


def _pairing_lines(pairing: dict) -> list[str]:
    lines = [f"**Pairing #{pairing['pairing_id']}** · {_kind(pairing.get('match_type'))} · "
             f"{_short_time(pairing.get('created_at'))}"]
    if pairing.get("no_contest"):
        reason = no_contest_reason_label(pairing.get("no_contest_reason"))
        lines.append("Reported as no contest" + (f" ({reason})" if reason else ""))
    else:
        status = str(pairing.get("status") or "").lower()
        lines.append(_PAIRING_STATUS.get(status, status.capitalize() or "Status unknown"))
    if pairing.get("replay_url"):
        lines.append(f"[▶ Watch replay]({pairing['replay_url']})")
    elif pairing.get("table_url") and str(pairing.get("status") or "").lower() == "active":
        lines.append(f"[Open game table]({pairing['table_url']})")
    return lines


def last_match_field(player_a, player_b, names: dict, *, report_pairing_id=None, report_match_type=None) -> str:
    """The newest game two players played together: its id and replay link.

    Recorded results come from every game table (season, past seasons,
    Limited, precon). A queue pairing newer than that result (a game still
    going, never reported, or a no contest) is shown too, so a block or
    report sent during or right after a game still names that game.
    When the report came from a queue pairing whose result isn't recorded
    yet (or is a different game), that pairing's replay is shown too.
    """
    lines = []
    match = pairing = None
    try:
        match = get_last_match_between(player_a, player_b)
    except Exception as e:
        logger.warning(f"Last-match lookup failed for {player_a}/{player_b}: {e}")
    try:
        pairing = get_last_pairing_between(player_a, player_b)
    except Exception as e:
        logger.warning(f"Last-pairing lookup failed for {player_a}/{player_b}: {e}")
    if match:
        winner_id = str(match.get("winner_id"))
        winner = names.get(winner_id) or match.get("winner_display_name") or winner_id
        lines.append(f"**Match #{match['match_id']}** · {_kind(match.get('match_type'))} · "
                     f"{_short_date(match.get('timestamp'))}")
        lines.append(f"Winner: {winner}")
        if match.get("replay_url"):
            lines.append(f"[▶ Watch replay]({match['replay_url']})")
        else:
            lines.append("No replay saved for this game.")

    # A pairing newer than the recorded result: that game has no result row
    newer_pairing = bool(pairing) and (
        not match
        or (str(match.get("pairing_id") or "") != str(pairing["pairing_id"])
            and str(pairing.get("created_at") or "").replace("T", " ")
            > str(match.get("timestamp") or "").replace("T", " "))
    )
    if newer_pairing:
        if lines:
            lines.append("Newer pairing with no recorded result:")
        lines.extend(_pairing_lines(pairing))
    if not lines:
        lines.append("No recorded games or pairings between these two.")

    pairing_id = report_pairing_id
    if (pairing_id and str(report_match_type or "ranked").lower() != "limited"
            and not (match and str(match.get("pairing_id") or "") == str(pairing_id))
            and not (newer_pairing and str(pairing["pairing_id"]) == str(pairing_id))):
        try:
            replay = get_pairing_replay(int(pairing_id))
        except Exception:
            replay = None
        if replay and not (match and match.get("replay_url") == replay):
            lines.append(f"Reported game (pairing {pairing_id}): [▶ Watch replay]({replay})")
    return "\n".join(lines)[:1024]


async def build_report_embed(client, report: dict) -> discord.Embed:
    reported = await resolve_name(client, report["reported_id"], report.get("reported_name"))
    reporter = await resolve_name(client, report["reporter_id"], report.get("reporter_name"))
    embed = discord.Embed(
        title=f"Player report #{report['id']}",
        color=discord.Color.orange(),
    )
    embed.add_field(name="Reported player", value=_who(reported, report["reported_id"]), inline=True)
    embed.add_field(name="Reported by", value=_who(reporter, report["reporter_id"]), inline=True)
    reasons = [f"- {REASON_LABELS.get(r, r)}" for r in report.get("reasons") or []]
    embed.add_field(name="What happened", value="\n".join(reasons) or "-", inline=False)
    if report.get("details"):
        embed.add_field(name="Feedback", value=report["details"][:1024], inline=False)
    match_bits = []
    if report.get("match_type"):
        match_bits.append(f"{str(report['match_type']).capitalize()} match")
    if report.get("pairing_id"):
        match_bits.append(f"pairing {report['pairing_id']}")
    match_bits.append(f"via {SOURCE_LABELS.get(report.get('source'), 'Discord')}")
    embed.add_field(name="Match", value=", ".join(match_bits), inline=False)
    embed.add_field(
        name="Last match together",
        value=last_match_field(
            report["reporter_id"], report["reported_id"],
            {str(report["reported_id"]): reported, str(report["reporter_id"]): reporter},
            report_pairing_id=report.get("pairing_id"), report_match_type=report.get("match_type"),
        ),
        inline=False,
    )
    embed.add_field(name="History", value=_history_line(report["reported_id"]), inline=False)
    embed.set_footer(text=f"Filed {report.get('created_at') or ''} UTC")
    return embed


async def build_block_embed(client, block: dict) -> discord.Embed:
    blocked = await resolve_name(client, block["blocked_user_id"])
    blocker = await resolve_name(client, block["user_id"])
    embed = discord.Embed(title="Player blocked", color=discord.Color.dark_red())
    embed.add_field(name="Blocked player", value=_who(blocked, block["blocked_user_id"]), inline=True)
    embed.add_field(name="Blocked by", value=_who(blocker, block["user_id"]), inline=True)
    embed.add_field(name="Reason", value=(block.get("reason") or "-")[:1024], inline=False)
    embed.add_field(
        name="Last match together",
        value=last_match_field(
            block["user_id"], block["blocked_user_id"],
            {str(block["blocked_user_id"]): blocked, str(block["user_id"]): blocker},
        ),
        inline=False,
    )
    embed.add_field(name="History", value=_history_line(block["blocked_user_id"]), inline=False)
    embed.set_footer(text=f"Blocked {block.get('created_at') or ''} UTC")
    return embed


class ModerationAlertsCog(commands.Cog):
    """Polls for new blocks and reports and DMs them to the owner."""

    def __init__(self, bot):
        self.bot = bot
        self.send_alerts.start()
        self.weekly_summary.start()
        self.no_contest_report.start()
        logger.info("ModerationAlertsCog initialized")

    def cog_unload(self):
        self.send_alerts.cancel()
        self.weekly_summary.cancel()
        self.no_contest_report.cancel()

    async def _recipients(self):
        users = []
        for user_id in alert_recipient_ids():
            try:
                users.append(self.bot.get_user(user_id) or await self.bot.fetch_user(user_id))
            except Exception as e:
                logger.warning(f"Moderation alerts: can't find recipient {user_id}: {e}")
        return users

    async def _mod_channel(self):
        channel_id = alert_channel_id()
        if not channel_id:
            return None
        try:
            return self.bot.get_channel(channel_id) or await self.bot.fetch_channel(channel_id)
        except Exception as e:
            logger.warning(f"Moderation alerts: can't find mod channel {channel_id}: {e}")
            return None

    async def _deliver(self, recipients, embed, view, channel=None) -> bool:
        sent = False
        if channel is not None:
            try:
                await channel.send(embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none())
                sent = True
            except Exception as e:
                logger.warning(f"Moderation alerts: post to mod channel failed: {e}")
        for user in recipients:
            try:
                await user.send(embed=embed, view=view)
                sent = True
            except discord.Forbidden:
                logger.warning(f"Moderation alerts: DMs closed for {user.id}")
            except Exception as e:
                logger.warning(f"Moderation alerts: DM to {user.id} failed: {e}")
        return sent

    async def follow_up_web_pairing_blocks(self) -> int:
        """Pull website-blocked players out of the queue and DM them."""
        pending = get_pending_web_pairing_blocks()
        if not pending:
            return 0
        cog = self.bot.get_cog("PairingBanCog")
        if cog is None:
            return 0
        from cogs.pairing_bans import _ban_dm_embed, _try_dm

        for row in pending:
            try:
                user_id = int(row["target_id"])
                await cog._remove_from_queue(user_id)
                ban = get_pairing_ban(user_id)
                if ban:
                    user = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
                    await _try_dm(user, _ban_dm_embed(ban))
            except Exception as e:
                logger.warning(f"Web pairing block follow-up {row['id']} failed: {e}")
            mark_bot_done(row["id"])
        return len(pending)

    async def run_once(self) -> int:
        """Send every unsent block and report. Returns how many were sent."""
        await self.follow_up_web_pairing_blocks()
        await self.post_requested_summaries()
        await self.run_match_flips()
        await self.run_no_contest_awards()
        await self.thank_reporters_for_new_bans()
        reports = get_unsent_reports()
        blocks = get_unsent_blocks()
        if not reports and not blocks:
            return 0
        recipients = await self._recipients()
        channel = await self._mod_channel()
        if not recipients and channel is None:
            return 0

        count = 0
        for report in reports:
            embed = await build_report_embed(self.bot, report)
            view = moderation_view(report["reported_id"], KIND_REPORT, report["id"])
            # Mark as sent even if every DM failed, so one closed DM box
            # doesn't make the bot retry the same alert forever.
            await self._deliver(recipients, embed, view, channel)
            mark_alerted(KIND_REPORT, str(report["id"]))
            count += 1
        for block in blocks:
            embed = await build_block_embed(self.bot, block)
            view = moderation_view(block["blocked_user_id"], KIND_BLOCK, block["user_id"])
            await self._deliver(recipients, embed, view, channel)
            mark_alerted(KIND_BLOCK, block_key(block))
            count += 1

        targets = [r["reported_id"] for r in reports] + [b["blocked_user_id"] for b in blocks]
        for target_id in dict.fromkeys(str(t) for t in targets):
            try:
                await self.check_repeat_offender(target_id, recipients, channel)
            except Exception as e:
                logger.warning(f"Repeat-offender check failed for {target_id}: {e}")
        return count

    async def thank_reporters_for_new_bans(self) -> int:
        """After a ban or pairing block, thank everyone who reported that player."""
        done = 0
        for key, target_id in get_new_ban_targets():
            try:
                done += await self.thank_reporters(target_id)
            except Exception as e:
                logger.warning(f"Thanking reporters of {target_id} failed: {e}")
            mark_ban_handled(key)
        return done

    async def thank_reporters(self, target_id) -> int:
        """DM each reporter once: thanks, action has been taken. Never says what,
        and never names the player.

        Each report is thanked once, so a later ban only thanks newer reports.
        People who only blocked the player get nothing (blocks are private).
        Returns how many reporters were DMed.
        """
        reports = get_unthanked_reports(target_id)
        if not reports:
            return 0
        name = await resolve_name(self.bot, target_id, reports[-1].get("reported_name"))
        reporters = dict.fromkeys(
            str(r["reporter_id"]) for r in reports
            if is_discord_id(r["reporter_id"]) and str(r["reporter_id"]) != str(target_id)
        )
        sent = 0
        for reporter_id in reporters:
            embed = discord.Embed(
                title="Thank you for your report",
                description=(
                    "Thank you for your recent player report. Our moderators have looked into it "
                    "and action has been taken.\n\nReports like yours help keep the Summit a good "
                    "place to play."
                ),
                color=discord.Color.green(),
            )
            embed.set_footer(text="Sorcerers Summit moderators")
            if await _dm_player(self.bot, int(reporter_id), embed) is not None:
                sent += 1
        mark_reports_thanked([r["id"] for r in reports])
        if reporters:
            await _post_to_mod_channel(
                self.bot,
                f"Thanked {sent} of {len(reporters)} reporter(s) of **{name}** by DM "
                f"(action taken){'' if sent == len(reporters) else '; the rest have DMs closed'}.",
            )
        return sent

    @commands.Cog.listener()
    async def on_member_ban(self, guild, user):
        """A ban done straight in Discord (not through the bot) thanks reporters too."""
        if getattr(guild, "id", None) != _guild_id():
            return
        try:
            await self.thank_reporters(user.id)
        except Exception as e:
            logger.warning(f"Thanking reporters after Discord ban of {user.id} failed: {e}")

    async def post_requested_summaries(self) -> int:
        """Player summaries a moderator asked for from the website's Mod Tools page."""
        pending = get_pending_summary_requests()
        if not pending:
            return 0
        channel = await self._mod_channel()
        for row in pending:
            try:
                if channel is not None:
                    name = await resolve_name(self.bot, row["target_id"])
                    embed = await build_player_summary_embed(self.bot, row["target_id"], name)
                    who = row.get("requested_by_name") or "A moderator"
                    await channel.send(
                        f"**{who}** sent this from the website's Mod Tools page.",
                        embed=embed,
                        view=moderation_view(row["target_id"], KIND_PLAYER, "web"),
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
            except Exception as e:
                logger.warning(f"Summary request {row['id']} failed: {e}")
            mark_summary_done(row["id"])
        return len(pending)

    async def run_match_flips(self) -> int:
        """Match results an admin flipped from the website's Mod Tools page.

        Same as ``!correct_match``: the winner and loser swap and every later
        rated game of both players is recalculated.
        """
        pending = get_pending_match_flips()
        if not pending:
            return 0
        from utils.database import correct_match_record

        done: dict[tuple, list[str]] = {}
        for row in pending:
            by = row.get("requested_by_name") or "an admin"
            lines = done.setdefault((row["target_id"], by), [])
            try:
                result = correct_match_record(int(row["match_id"]))
            except ValueError as e:
                finish_match_flip(row["id"], "error", str(e))
                lines.append(f"#{row['match_id']}: not changed ({e})")
                continue
            except Exception as e:
                logger.error(f"Match flip #{row['match_id']} failed: {e}", exc_info=True)
                finish_match_flip(row["id"], "error", f"Something went wrong: {e}")
                lines.append(f"#{row['match_id']}: not changed (error)")
                continue
            text = (
                f"Winner is now {result['new_winner_name']} (was {result['original_winner_name']}); "
                f"{result['recalculated_count']} later games recalculated"
            )
            finish_match_flip(row["id"], "done", text)
            lines.append(f"#{row['match_id']}: {text}")
            try:
                log_admin_action(
                    row.get("requested_by_id") or 0, by, "correct_match",
                    target_id=row["match_id"],
                    previous_state={"winner_name": result["original_winner_name"],
                                    "loser_name": result["original_loser_name"]},
                    new_state={"winner_name": result["new_winner_name"],
                               "loser_name": result["new_loser_name"],
                               "recalculated_matches": result["recalculated_count"]},
                    details=(
                        f"Flipped match #{row['match_id']} at Play Sorcery Online's request"
                        if row.get("requested_by_id") == "sorcery-online"
                        else f"Flipped match #{row['match_id']} from the Mod Tools page"
                    ),
                )
            except Exception as e:
                logger.error(f"Match flip done but not logged: {e}", exc_info=True)
        lfg = self.bot.get_cog("LFGCog")
        if lfg is not None and hasattr(lfg, "update_leaderboard"):
            try:
                await lfg.update_leaderboard()
            except Exception as e:
                logger.warning(f"Leaderboard refresh after match flips failed: {e}")
        for (target_id, by), lines in done.items():
            name = await resolve_name(self.bot, target_id)
            await _post_to_mod_channel(
                self.bot,
                (f"**{by}** corrected a match result (winner is now **{name}**):\n"
                 if by == "Play Sorcery Online"
                 else f"**{by}** flipped match results for **{name}** from the website:\n") + _join_lines(lines),
            )
        return len(pending)

    async def run_no_contest_awards(self) -> int:
        """No contest games an admin picked a winner for on the website's Mod Tools page.

        The game is recorded like a normal result for that queue (rated and
        counted), both players are told by DM, and the mod channel gets a line.
        """
        from repositories.no_contest_repo import finish_award, get_pending_awards
        from services.summit_result_reporting import record_no_contest_winner

        pending = get_pending_awards()
        if not pending:
            return 0
        lines = []
        recorded = 0
        for award in pending:
            by = award.get("requested_by_name") or "an admin"
            try:
                result = await record_no_contest_winner(self.bot, award)
            except ValueError as e:
                finish_award(award["id"], "error", str(e))
                lines.append(f"No contest #{award['no_contest_id']}: not recorded ({e})")
                continue
            except Exception as e:
                logger.error(f"No contest winner pick {award['id']} failed: {e}", exc_info=True)
                finish_award(award["id"], "error", f"Something went wrong: {e}")
                lines.append(f"No contest #{award['no_contest_id']}: not recorded (error)")
                continue
            recorded += 1
            text = f"{result['winner_name']} beat {result['loser_name']}, match #{result['match_id']}"
            finish_award(award["id"], "done", text, match_id=result["match_id"])
            lines.append(f"**{by}** picked a winner for a no contest game: {text}")
            try:
                log_admin_action(
                    award.get("requested_by_id") or 0, by, "no_contest_winner",
                    target_id=result["match_id"],
                    new_state={"no_contest_id": award["no_contest_id"],
                               "winner_id": str(award["winner_id"]),
                               "loser_id": str(award["loser_id"])},
                    details=f"Recorded no contest game #{award['no_contest_id']} as match "
                            f"#{result['match_id']} from the Mod Tools page",
                )
            except Exception as e:
                logger.error(f"No contest winner recorded but not logged: {e}", exc_info=True)
        if recorded:
            lfg = self.bot.get_cog("LFGCog")
            if lfg is not None and hasattr(lfg, "update_leaderboard"):
                try:
                    await lfg.update_leaderboard()
                except Exception as e:
                    logger.warning(f"Leaderboard refresh after no contest winners failed: {e}")
        if lines:
            await _post_to_mod_channel(self.bot, _join_lines(lines))
        return len(pending)

    async def check_repeat_offender(self, target_id, recipients=None, channel=None) -> bool:
        """Warn the mod channel when a player passes the reports+blocks threshold.

        At most once per window per player. Falls back to the DM recipients
        when the mod channel is off.
        """
        threshold, days = repeat_rule()
        n = count_recent_complaints(target_id, days)
        if n < threshold or recently_flagged(target_id, days):
            return False
        name = await resolve_name(self.bot, target_id)
        embed = await build_player_summary_embed(
            self.bot, target_id, name,
            title=f"Heads-up: {name} has {n} reports/blocks in the last {days} days",
        )
        embed.color = discord.Color.red()
        view = moderation_view(target_id, KIND_PLAYER, "repeat")
        if channel is not None:
            await self._deliver([], embed, view, channel)
        else:
            await self._deliver(recipients or await self._recipients(), embed, view)
        mark_flagged(target_id)
        return True

    async def build_weekly_embed(self, days: int = 7) -> discord.Embed:
        stats = get_weekly_stats(days)
        end = datetime.datetime.now(EASTERN).date()
        start = end - datetime.timedelta(days=days)
        embed = discord.Embed(
            title=f"Weekly mod summary: {start:%b %d} to {end:%b %d}",
            color=discord.Color.blurple(),
        )
        embed.add_field(name="Reports", value=str(stats["reports"]), inline=True)
        embed.add_field(name="Blocks", value=str(stats["blocks"]), inline=True)
        embed.add_field(name="Repeat flags", value=str(stats["flagged"]), inline=True)
        labels = {"timeout": "Mutes", "ban": "Bans", "pairing_block": "Timeouts",
                  "remove_timeout": "Mutes lifted", "unban": "Unbans", "lift_pairing_block": "Timeouts lifted",
                  "shadow_ban": "Shadow bans", "lift_shadow_ban": "Shadow bans lifted"}
        actions = [f"{labels.get(a['action'], a['action'])}: {a['n']}" for a in stats["actions"]]
        embed.add_field(name="Actions taken", value="\n".join(actions) or "None", inline=False)
        embed.add_field(
            name="Group chats",
            value=f"{stats['chats_opened']} opened, {stats['chats_closed']} closed, {len(stats['open_chats'])} still open",
            inline=False,
        )
        if stats["open_chats"]:
            lines = []
            for chat in stats["open_chats"]:
                who = await resolve_name(self.bot, chat["target_id"])
                lines.append(f"<#{chat['channel_id']}> with {who} (since {_short_date(chat['created_at'])})")
            embed.add_field(name="Still open", value=_join_lines(lines), inline=False)
        if stats["top_players"]:
            lines = []
            for row in stats["top_players"]:
                who = await resolve_name(self.bot, row["target_id"])
                lines.append(f"{who}: {row['n']} report(s)/block(s)")
            embed.add_field(name="Most reported this week", value=_join_lines(lines), inline=False)
        embed.set_footer(text="Posted every Monday at 9 AM Eastern.")
        return embed

    async def post_weekly_summary(self, today=None) -> bool:
        """Post the summary once per Monday (Eastern)."""
        today = today or datetime.datetime.now(EASTERN).date()
        if today.weekday() != 0 or weekly_sent(today.isoformat()):
            return False
        channel = await self._mod_channel()
        if channel is None:
            return False
        await channel.send(embed=await self.build_weekly_embed(), allowed_mentions=discord.AllowedMentions.none())
        mark_weekly_sent(today.isoformat())
        return True

    async def build_no_contest_embed(self, day) -> discord.Embed:
        """The day's Ranked no contest games (Eastern day) for the mod channel.

        Other queues (Casual, Unranked, Limited, ...) are left out; they are
        still on the Mod Tools No contests page.
        """
        start, end = eastern_day_window(day)
        all_games = no_contest_games_between(start, end)
        games = [g for g in all_games if g.get("queue_type") == "ranked"]
        others = len(all_games) - len(games)
        embed = discord.Embed(
            title=f"Ranked no contests today: {day:%a %b %d}",
            url=NO_CONTESTS_URL,
            color=discord.Color.dark_gold(),
        )
        if not games:
            embed.description = "No Ranked games were reported as not played today."
            if others:
                embed.description += f" ({others} in other queues, on the No contests page.)"
            embed.set_footer(text="Posted every night at 11:55 PM Eastern.")
            return embed
        ids = {g["player1_id"] for g in games} | {g["player2_id"] for g in games}
        names = {pid: await resolve_name(self.bot, pid) for pid in ids}

        def seconds(g):
            a, b = _parse_local(g["paired_at"]), _parse_local(g["reported_at"])
            return (b - a).total_seconds() if a and b and b >= a else None

        fast = sum(1 for g in games if (seconds(g) is not None and seconds(g) < NO_CONTEST_FAST_SECONDS))
        embed.add_field(name="Games", value=str(len(games)), inline=True)
        embed.add_field(name="Within 2 min of pairing", value=str(fast), inline=True)
        embed.add_field(
            name="Reporter known",
            value=f"{sum(1 for g in games if g['reporter_id'])} of {len(games)}",
            inline=True,
        )
        reasons = {}
        for g in games:
            label = no_contest_reason_label(g.get("reason")) or "No reason given"
            reasons[label] = reasons.get(label, 0) + 1
        embed.add_field(
            name="Reasons",
            value=_join_lines(f"{label}: {n}" for label, n in sorted(reasons.items(), key=lambda x: -x[1])),
            inline=False,
        )
        reporters = {}
        for g in games:
            if g["reporter_id"]:
                reporters[g["reporter_id"]] = reporters.get(g["reporter_id"], 0) + 1
        repeat = sorted(((n, pid) for pid, n in reporters.items() if n >= 2), reverse=True)
        if repeat:
            embed.add_field(
                name="Reported 2 or more today",
                value=_join_lines(f"{names.get(pid, pid)}: {n}" for n, pid in repeat[:10]),
                inline=False,
            )
        lines = []
        for g in games:
            when = _parse_local(g["reported_at"])
            t = ""
            if when:
                t = when.astimezone(EASTERN).strftime("%I:%M %p").lstrip("0")  # naive = server local
            p1, p2 = names.get(g["player1_id"]), names.get(g["player2_id"])
            secs = seconds(g)
            parts = [t, f"{p1} vs {p2}"]
            if g["reporter_id"]:
                parts.append(f"reported by {names.get(g['reporter_id'])}")
            if secs is not None:
                parts.append(f"{int(secs // 60)}m {int(secs % 60)}s after pairing")
            reason = no_contest_reason_label(g.get("reason"))
            if reason:
                note = f" ({_clip(g.get('reason_note'), 60)})" if g.get("reason_note") else ""
                parts.append(f"{reason}{note}")
            lines.append(" · ".join(p for p in parts if p))
        embed.add_field(name="Games today", value=_join_lines(lines), inline=False)
        if others:
            embed.add_field(
                name="Other queues",
                value=f"{others} no contest(s) in Casual/Unranked/other queues, not listed here.",
                inline=False,
            )
        embed.set_footer(text="Posted every night at 11:55 PM Eastern. Pick a winner on the No contests page.")
        return embed

    async def post_no_contest_report(self, day=None) -> bool:
        """Post the day's no contest report once per Eastern day."""
        day = day or datetime.datetime.now(EASTERN).date()
        ref = f"no-contest-daily:{day.isoformat()}"
        if weekly_sent(ref):
            return False
        channel = await self._mod_channel()
        if channel is None:
            return False
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label="Manage no contests", url=NO_CONTESTS_URL))
        await channel.send(
            embed=await self.build_no_contest_embed(day),
            view=view,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        mark_weekly_sent(ref)
        return True

    @tasks.loop(time=NO_CONTEST_REPORT_TIME)
    async def no_contest_report(self):
        try:
            await self.post_no_contest_report()
        except Exception as e:
            logger.error(f"Daily no contest report failed: {e}", exc_info=True)

    @no_contest_report.before_loop
    async def before_no_contest_report(self):
        await self.bot.wait_until_ready()

    @tasks.loop(time=datetime.time(hour=9, minute=0, tzinfo=EASTERN))
    async def weekly_summary(self):
        try:
            await self.post_weekly_summary()
        except Exception as e:
            logger.error(f"Weekly mod summary failed: {e}", exc_info=True)

    @weekly_summary.before_loop
    async def before_weekly_summary(self):
        await self.bot.wait_until_ready()

    @tasks.loop(seconds=30)
    async def send_alerts(self):
        try:
            await self.run_once()
        except Exception as e:
            logger.error(f"Moderation alerts loop failed: {e}", exc_info=True)

    @send_alerts.before_loop
    async def before_send_alerts(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(ModerationAlertsCog(bot))
