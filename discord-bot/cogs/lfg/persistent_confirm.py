"""Persistent match confirmation views that survive bot restarts.

Uses discord.py DynamicItem so Confirm/Dispute buttons keep working
even after a deploy or crash.  Confirmation data is stored in SQLite
(pending_confirmations table) and looked up by row-id encoded in the
button's custom_id.
"""

import asyncio
import discord
import datetime
import json
import logging
import sqlite3

import config
from repositories.tag_me_repo import send_with_tag_me, tag_me_mentions_for
from cogs.lfg.state import pending_match_reports, processed_matches, processed_matches_lock
from cogs.lfg.helpers import (
    MATCH_CORRECTION_CHANNEL_ID,
    correction_tip,
    match_type_presentation,
    scrub_urls,
    send_milestone_announcement,
    generate_ladder_challenge_announcement,
)
from utils.database import (
    record_match,
    mark_pairing_reported,
    get_active_event,
)
from repositories.elo_repo import NON_ELO_MATCH_TYPES, get_pairing_avatars, get_pairing_by_id
from services.dust_service import try_dust_drop, try_alter_card_drop
from repositories.dust_repo import get_available_code_count
from repositories.limited_repo import (
    get_limited_pairing_by_id,
    mark_limited_pairing_reported,
)
from services.limited_service import limited_winner_report, get_run_summary
from services import provisional
from utils.deck_checker import clean_deck_url
from utils.player_ids import is_summit_player_number
from cogs.lfg.player_kudos import kudos_button
from cogs.lfg.replay_forum import replay_post_button
from cogs.lfg.player_report import is_player_feedback_item, report_player_button, report_player_only_view

logger = logging.getLogger("discord_bot")

DB_PATH = "match_records.db"


# ──────────────────────────────────────────────
#  Validation helpers
# ──────────────────────────────────────────────

def _is_valid_discord_id(value) -> bool:
    """Check if a value is a valid Discord snowflake (numeric string or int).

    Returns False for Google OAuth IDs like 'google_110599992080215394616'.
    """
    try:
        int(value)
        return True
    except (ValueError, TypeError):
        return False


# ──────────────────────────────────────────────
#  Database helpers
# ──────────────────────────────────────────────

def ensure_pending_confirmations_table():
    """Create the pending_confirmations table if it doesn't exist."""
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS pending_confirmations (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            reporter_id       INTEGER NOT NULL,
            opponent_id       INTEGER NOT NULL,
            winner_id         INTEGER NOT NULL,
            winner_global     TEXT    NOT NULL,
            loser_id          INTEGER NOT NULL,
            loser_global      TEXT    NOT NULL,
            is_winner         INTEGER NOT NULL,
            reporter_global   TEXT,
            opponent_global   TEXT,
            match_start_time  TEXT,
            first_player      TEXT    DEFAULT 'n',
            match_time        INTEGER DEFAULT 0,
            match_comment     TEXT    DEFAULT '',
            winner_deck_url   TEXT,
            loser_deck_url    TEXT,
            ladder_info_json  TEXT,
            match_type        TEXT    DEFAULT 'ranked',
            guild_id          INTEGER,
            winner_run_id     INTEGER,
            loser_run_id      INTEGER,
            confirmer_comment TEXT    DEFAULT '',
            created_at        TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    # Migrate: add columns if missing (table may predate these columns)
    cursor = conn.execute("PRAGMA table_info(pending_confirmations)")
    columns = {row[1] for row in cursor.fetchall()}
    if "confirmer_comment" not in columns:
        conn.execute("ALTER TABLE pending_confirmations ADD COLUMN confirmer_comment TEXT DEFAULT ''")
    if "pairing_id" not in columns:
        conn.execute("ALTER TABLE pending_confirmations ADD COLUMN pairing_id INTEGER")
    # Avatar-mode events: the avatars the opponent is confirming (from the pairing lock)
    for col in ("winner_avatar", "loser_avatar"):
        if col not in columns:
            conn.execute(f"ALTER TABLE pending_confirmations ADD COLUMN {col} TEXT")

    conn.commit()
    conn.close()


def save_pending_confirmation(data: dict) -> int:
    """Persist confirmation data and return the new row id."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    match_start = None
    ms = data.get("match_start_time")
    if ms:
        match_start = ms.isoformat() if isinstance(ms, datetime.datetime) else str(ms)

    cursor.execute(
        """
        INSERT INTO pending_confirmations (
            reporter_id, opponent_id, winner_id, winner_global,
            loser_id, loser_global, is_winner, reporter_global,
            opponent_global, match_start_time, first_player,
            match_time, match_comment, winner_deck_url, loser_deck_url,
            ladder_info_json, match_type, guild_id,
            winner_run_id, loser_run_id, pairing_id,
            winner_avatar, loser_avatar
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            data["reporter_id"],
            data["opponent_id"],
            data["winner_id"],
            data["winner_global"],
            data["loser_id"],
            data["loser_global"],
            1 if data.get("is_winner") else 0,
            data.get("reporter_global"),
            data.get("opponent_global"),
            match_start,
            data.get("first_player", "n"),
            data.get("match_time", 0),
            data.get("match_comment", ""),
            data.get("winner_deck_url"),
            data.get("loser_deck_url"),
            json.dumps(data.get("ladder_info")) if data.get("ladder_info") else None,
            data.get("match_type", "ranked"),
            data.get("guild_id"),
            data.get("winner_run_id"),
            data.get("loser_run_id"),
            data.get("pairing_id"),
            data.get("winner_avatar"),
            data.get("loser_avatar"),
        ),
    )
    confirmation_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return confirmation_id


def load_pending_confirmation(confirmation_id: int):
    """Return confirmation dict or None."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM pending_confirmations WHERE id = ?", (confirmation_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None

    data = dict(row)
    data["is_winner"] = bool(data["is_winner"])

    if data.get("ladder_info_json"):
        data["ladder_info"] = json.loads(data["ladder_info_json"])
    else:
        data["ladder_info"] = None

    if data.get("match_start_time"):
        try:
            data["match_start_time"] = datetime.datetime.fromisoformat(data["match_start_time"])
        except (ValueError, TypeError):
            data["match_start_time"] = None
    else:
        data["match_start_time"] = None

    return data


def delete_pending_confirmation(confirmation_id: int):
    conn = sqlite3.connect(DB_PATH)
    conn.execute("DELETE FROM pending_confirmations WHERE id = ?", (confirmation_id,))
    conn.commit()
    conn.close()


def update_confirmation_deck_url(confirmation_id: int, is_winner_deck: bool, deck_url: str):
    col = "winner_deck_url" if is_winner_deck else "loser_deck_url"
    conn = sqlite3.connect(DB_PATH)
    conn.execute(f"UPDATE pending_confirmations SET {col} = ? WHERE id = ?", (deck_url, confirmation_id))
    conn.commit()
    conn.close()


def update_confirmation_confirmer_comment(confirmation_id: int, comment: str):
    conn = sqlite3.connect(DB_PATH)
    conn.execute("UPDATE pending_confirmations SET confirmer_comment = ? WHERE id = ?", (comment, confirmation_id))
    conn.commit()
    conn.close()


# ──────────────────────────────────────────────
#  Shared confirmation / dispute logic
# ──────────────────────────────────────────────

# Discord work that follows a saved game (leaderboard refresh, DMs, prize
# drops) takes 3-7 s. Play Sorcery Online and the website don't need to wait
# for it, so their reports run it in the background: one game at a time, in
# the order the games were saved, so leaderboard edits never overlap.
_followup_locks: dict = {}  # one lock per event loop (the bot has one; tests make many)
_followup_tasks: set = set()


def _followup_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    for old in [l for l in _followup_locks if l is not loop and l.is_closed()]:
        _followup_locks.pop(old, None)
    if loop not in _followup_locks:
        _followup_locks[loop] = asyncio.Lock()
    return _followup_locks[loop]


def run_followups_in_background(make_coro, label: str):
    """Run ``make_coro()`` after earlier follow-ups finish; errors are logged."""
    lock = _followup_lock()

    async def runner():
        async with lock:
            try:
                await make_coro()
            except Exception:
                logger.error("Follow-up Discord work for %s failed", label, exc_info=True)

    task = asyncio.create_task(runner())
    _followup_tasks.add(task)  # keep a reference so the task isn't dropped
    task.add_done_callback(_followup_tasks.discard)
    return task


async def wait_for_followups():
    """Wait until every background follow-up on this loop has finished (tests use this)."""
    loop = asyncio.get_running_loop()
    while True:
        pending = [t for t in _followup_tasks if t.get_loop() is loop and not t.done()]
        if not pending:
            return
        await asyncio.gather(*pending, return_exceptions=True)


async def _execute_match_confirmation(
    interaction: discord.Interaction,
    confirmation_id: int,
    data: dict,
    *,
    interaction_valid: bool = True,
    background_followups: bool = False,
):
    """Run the full confirm-and-record flow (called after defer).

    If interaction_valid is False, skips all interaction.followup/message.edit
    calls since the webhook is dead (expired interaction).

    The game is saved and its pairing closed before this returns. With
    background_followups the Discord-only work after that (match cards,
    leaderboard, DMs, prize drops) runs as a background task, so callers
    that reply to another system (Play Sorcery Online, the website) answer
    as soon as the game is saved.
    """
    # Lazy import to avoid circular dependency
    from cogs.lfg.match_reporting import _apply_ladder_elo

    bot = interaction.client

    # ── duplicate guard (atomic check-and-set under lock) ──
    # Use pairing_id as key when available for precise dedup; fall back to player pair
    pairing_id = data.get("pairing_id")
    match_key = data.get("dedupe_key") or (
        f"pairing:{data.get('match_type', 'ranked')}:{pairing_id}"
        if pairing_id
        else frozenset({data["winner_id"], data["loser_id"]})
    )
    now = datetime.datetime.now()
    async with processed_matches_lock:
        if match_key in processed_matches:
            last_report_time = processed_matches[match_key]
            if (now - last_report_time).total_seconds() < 300:
                if interaction_valid:
                    try:
                        await interaction.followup.send(
                            "This match has already been recorded. Duplicate report prevented.",
                            ephemeral=True,
                        )
                    except Exception:
                        pass
                    try:
                        await interaction.message.edit(
                            content="Match already recorded (duplicate prevented).", view=None
                        )
                    except Exception:
                        pass
                delete_pending_confirmation(confirmation_id)
                return None

        processed_matches[match_key] = now

    # ── match time ──
    match_time = data.get("match_time", 0)
    if match_time == 0 and data.get("match_start_time"):
        time_diff = datetime.datetime.now() - data["match_start_time"]
        match_time = int(time_diff.total_seconds() / 60)

    # ── deck URLs ──
    winner_deck = data.get("winner_deck_url") or "No URL provided"
    loser_deck = data.get("loser_deck_url") or "No URL provided"
    combined_comment = f"Winner deck: {winner_deck} | Loser deck: {loser_deck}"

    # Merge reporter + confirmer comments
    reporter_comment = (data.get("match_comment") or "").strip()
    confirmer_comment = (data.get("confirmer_comment") or "").strip()
    if reporter_comment and confirmer_comment:
        combined_comment = f"{reporter_comment} | Opponent: {confirmer_comment} | {combined_comment}"
    elif reporter_comment:
        combined_comment = f"{reporter_comment} | {combined_comment}"
    elif confirmer_comment:
        combined_comment = f"Opponent: {confirmer_comment} | {combined_comment}"

    # ── first player ──
    first_player = data.get("first_player")
    first_player_known = str(first_player).lower() in ("y", "yes", "n", "no")
    reporter_went_first = first_player_known and "y" in str(first_player).lower()
    reporter_is_winner = data["reporter_id"] == data["winner_id"]
    if not first_player_known:
        winner_went_first = "unknown"
        loser_went_first = "unknown"
    elif reporter_is_winner:
        winner_went_first = "y" if reporter_went_first else "n"
        loser_went_first = "n" if reporter_went_first else "y"
    else:
        winner_went_first = "n" if reporter_went_first else "y"
        loser_went_first = "y" if reporter_went_first else "n"

    # ── record the match ──
    logger.info(
        f"Recording match confirmation: {data['winner_global']} (ID: {data['winner_id']}) "
        f"vs {data['loser_global']} (ID: {data['loser_id']}), Type: {data.get('match_type', 'ranked')}"
    )

    winner_run_complete = False
    loser_run_complete = False
    stakes_msg = ""
    elo_msg = ""

    if data["match_type"] == "limited":
        try:
            match_id, winner_run_complete, loser_run_complete, winner_elo_change, loser_elo_change = limited_winner_report(
                reporter_id=data["reporter_id"],
                winner_id=data["winner_id"],
                winner_display_name=data["winner_global"],
                loser_id=data["loser_id"],
                loser_display_name=data["loser_global"],
                first_player=first_player or "unknown",
                match_time=match_time,
                curiosa_url_winner=winner_deck,
                curiosa_url_loser=loser_deck,
                match_comment=combined_comment,
                winner_went_first=winner_went_first,
                loser_went_first=loser_went_first,
                winner_run_id=data.get("winner_run_id"),
                loser_run_id=data.get("loser_run_id"),
            )
        except Exception as e:
            logger.error(f"Failed to report limited match: {e}", exc_info=True)
            processed_matches.pop(match_key, None)
            await interaction.followup.send(
                f"An error occurred while recording the match. Please try again or contact an admin.\nError: {e}",
                ephemeral=True,
            )
            return
        elo_msg = " *(🎲 Limited match - Limited ELO updated)*"
    elif data["match_type"] == "precon":
        # Precon ladder games have their own table and Glicko-2 ladder
        from services import precon_service
        from repositories.elo_repo import get_pairing_replay

        locked = get_pairing_avatars(pairing_id) if pairing_id else {}
        locked = {int(k): v for k, v in locked.items()}
        try:
            precon_result = precon_service.record_match(
                winner_id=data["winner_id"],
                loser_id=data["loser_id"],
                winner_name=data["winner_global"],
                loser_name=data["loser_global"],
                winner_precon=data.get("winner_precon") or locked.get(int(data["winner_id"])),
                loser_precon=data.get("loser_precon") or locked.get(int(data["loser_id"])),
                pairing_id=pairing_id,
                reporter_id=data["reporter_id"],
                source="pso" if str(data.get("match_comment", "")).startswith("Automatically reported by") else "discord",
                first_player=first_player or "unknown",
                winner_went_first=winner_went_first,
                loser_went_first=loser_went_first,
                match_time=match_time,
                match_comment=combined_comment,
                # PSO's replay link, saved on the pairing from the table reply or the result
                replay_url=get_pairing_replay(pairing_id) if pairing_id else None,
            )
        except Exception as e:
            logger.error(f"Failed to record precon match: {e}", exc_info=True)
            processed_matches.pop(match_key, None)
            if interaction_valid:
                await interaction.followup.send(
                    "An error occurred while recording the match. Please try again or contact an admin.",
                    ephemeral=True,
                )
            return None
        match_id = precon_result["match_id"]
        elo_msg = precon_service.rating_change_text(
            precon_result, data["winner_global"], data["loser_global"]
        )
    else:
        # Determine ELO multipliers upfront for ladder matches
        elo_multiplier_winner = 1.0
        elo_multiplier_loser = 1.0
        ladder_info = data.get("ladder_info")
        if ladder_info and data.get("match_type") not in (*NON_ELO_MATCH_TYPES, "limited"):
            challenger_id = ladder_info["challenger_id"]
            if data["winner_id"] != challenger_id:
                # Non-Top16 player won — apply stakes multipliers
                elo_multiplier_winner = ladder_info.get("elo_multiplier_winner", 1.0)
                elo_multiplier_loser = ladder_info.get("elo_multiplier_loser", 1.0)

        match_id, _, _, _, _, event_active = await record_match(
            reporter_id=data["reporter_id"],
            winner_id=data["winner_id"],
            winner_global=data["winner_global"],
            loser_id=data["loser_id"],
            loser_global=data["loser_global"],
            first_player=first_player or "unknown",
            match_time=match_time,
            match_comment=combined_comment,
            winner_deck_url=data.get("winner_deck_url"),
            loser_deck_url=data.get("loser_deck_url"),
            winner_went_first=winner_went_first,
            loser_went_first=loser_went_first,
            match_type=data.get("match_type", "ranked"),
            elo_multiplier_winner=elo_multiplier_winner,
            elo_multiplier_loser=elo_multiplier_loser,
            pairing_id=data.get("pairing_id"),
            winner_avatar=data.get("winner_avatar"),
            loser_avatar=data.get("loser_avatar"),
        )

        if ladder_info and data["match_type"] not in NON_ELO_MATCH_TYPES:
            stakes_msg = await _apply_ladder_elo(
                bot,
                ladder_info,
                data["winner_id"],
                data["winner_global"],
                data["loser_id"],
                data["loser_global"],
                match_id,
                event_active,
            )

        if data["match_type"] in ("rumble", "points"):
            from utils.rumble_bones import award_match_bones
            label = "Rumble (Omens)" if data["match_type"] == "points" else "Rumble"
            win_bones, loss_bones = award_match_bones(
                data["winner_id"], data["winner_global"],
                data["loser_id"], data["loser_global"],
                reason_prefix=label,
            )
            if win_bones or loss_bones:
                elo_msg = f" *({label} - {data['winner_global']} +{win_bones} bones, {data['loser_global']} +{loss_bones} bones)*"
            else:
                elo_msg = f" *({label} match - ELO not affected)*"
        elif data["match_type"] in ("testing",):
            elo_msg = " *(Casual match - ELO not affected)*"
        elif data["match_type"] == "dragonlord":
            elo_msg = " *(Dragonlord Only - counts for the Dragonlord ladder, season rating not affected)*"
        elif data["match_type"] == "unranked":
            elo_msg = " *(Competitive Unranked - rating not affected)*"
        elif not event_active:
            elo_msg = " *(No active event - ELO not affected)*"

    # Log successful match save
    logger.info(
        f"Match #{match_id} successfully saved: {data['winner_global']} defeated {data['loser_global']}"
    )

    # ── cleanup in-memory + DB ──
    guild_id = data.get("guild_id")
    pending_match_reports.pop((data["reporter_id"], data["opponent_id"]), None)
    delete_pending_confirmation(confirmation_id)

    # ── mark pairing reported ──
    if data["match_type"] == "limited":
        if guild_id:
            mark_limited_pairing_reported(
                guild_id,
                data["winner_id"],
                data["loser_id"],
                pairing_id=data.get("pairing_id"),
            )
    elif guild_id:
        mark_pairing_reported(guild_id, data["winner_id"], data["loser_id"], pairing_id=data.get("pairing_id"))

    async def _followups():
        """Discord-only work after the save: announcements, DMs, leaderboard, prizes."""
        # ── add the match id to the LFG channel announcement ──
        if pairing_id:
            # Lazy import: pairing_messages imports this module.
            from cogs.lfg.pairing_messages import announce_match_id

            try:
                await announce_match_id(bot, pairing_id, data.get("match_type", "ranked"), match_id)
            except Exception as e:
                logger.warning(f"Could not add match id to announcement for pairing {pairing_id}: {e}")

        # ── update confirmation message ──
        if interaction_valid:
            try:
                await interaction.message.edit(
                    content=(
                        f"Match confirmed! **Match ID: #{match_id}** - "
                        f"{data['winner_global']} won against {data['loser_global']}.{elo_msg}{stakes_msg}"
                    ),
                    view=None,
                )
            except Exception as e:
                logger.warning(f"Could not edit confirmation message: {e}")

            # ── feedback to confirmer ──
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(
                        f"Match report confirmed and submitted! **Match ID: #{match_id}**\n"
                        f"**Winner:** {data['winner_global']}\n**Loser:** {data['loser_global']}{elo_msg}{stakes_msg}",
                        ephemeral=True,
                    )
            except discord.errors.NotFound as e:
                logger.warning(f"Could not send confirmation followup (interaction expired): {e}")
            except Exception as e:
                logger.warning(f"Could not send confirmation followup: {e}")
        else:
            logger.info(f"Interaction expired for confirmation {confirmation_id} — match #{match_id} saved successfully, skipping UI updates")
            # Edit the original match card DM(s) to show the result
            if pairing_id:
                result_text = (
                    f"✅ **Match Recorded** — **Match ID: #{match_id}**\n"
                    f"{data['winner_global']} defeated {data['loser_global']}.{elo_msg}{stakes_msg}"
                )
                if data.get("match_comment", "").startswith("Automatically reported by"):
                    result_text += "\n*(Reported via Play Sorcery Online)*"
                try:
                    await edit_match_card_messages(bot, pairing_id, data.get("match_type", "ranked"), result_text)
                except Exception as e:
                    logger.warning(f"Could not edit match card messages for pairing {pairing_id}: {e}")

        # ── notify reporter ──
        correct_match_tip = f"\n\n{correction_tip(match_id, data.get('match_type'))}"
        if data.get("notify_reporter", True):
            try:
                reporter = await bot.fetch_user(data["reporter_id"])
                await reporter.send(
                    f"{data['opponent_global']} has confirmed your match report! Match has been recorded.{stakes_msg}{correct_match_tip}"
                )
            except discord.Forbidden:
                match_report_channel = bot.get_channel(config.DM_DISABLED_CHANNEL_ID)
                if match_report_channel:
                    await send_with_tag_me(
                        match_report_channel,
                        scrub_urls(
                            f"<@{data['reporter_id']}> {data['opponent_global']} has confirmed your match report! "
                            f"Match has been recorded.{stakes_msg}{correct_match_tip}"
                        )
                    )
            except Exception:
                pass

        # ── match cards are done with once edited ──
        if pairing_id:
            delete_match_cards_for_pairing(pairing_id, data.get("match_type", "ranked"))

        # ── limited run status DMs ──
        if data["match_type"] == "limited":
            for player_id, run_id, run_complete, match_elo_change in [
                (data["winner_id"], data.get("winner_run_id"), winner_run_complete, winner_elo_change),
                (data["loser_id"], data.get("loser_run_id"), loser_run_complete, loser_elo_change),
            ]:
                if not run_id:
                    continue
                try:
                    user = await bot.fetch_user(player_id)
                    summary = get_run_summary(run_id, last_match_elo_change=match_elo_change)
                    if run_complete:
                        await user.send(f"🏁 **Arena Run Complete!**\n\n{summary}")
                    else:
                        await user.send(
                            f"🎲 **Limited Match Recorded**\n\n{summary}\n\n"
                            f"If you would like to forfeit the run, use `!forfeit`."
                        )
                except discord.Forbidden:
                    logger.warning("Could not DM limited run status to user %s", player_id)
                except Exception as e:
                    logger.error("Error sending limited run status to %s: %s", player_id, e)

        # ── leaderboard ──
        lfg_cog = bot.get_cog("LFGCog")
        if lfg_cog:
            try:
                await lfg_cog.update_leaderboard()
            except Exception as e:
                logger.error(f"Failed to update leaderboard: {e}")

            if data["match_type"] == "limited":
                try:
                    await lfg_cog.update_limited_leaderboard()
                except Exception as e:
                    logger.error(f"Failed to update limited leaderboard: {e}")

        # ── ladder announcement ──
        if data.get("ladder_info") and lfg_cog:
            try:
                lfg_channel = bot.get_channel(lfg_cog.lfg_channel_id)
                if lfg_channel:
                    challenger_id = data["ladder_info"].get("challenger_id")
                    underdog_won = data["winner_id"] != challenger_id
                    winner_mult = data["ladder_info"].get("elo_multiplier_winner", 1.0)
                    loser_mult = data["ladder_info"].get("elo_multiplier_loser", 1.0)
                    stakes_text = (
                        f"{winner_mult}x/{loser_mult}x"
                        if winner_mult != 1.0 or loser_mult != 1.0
                        else "Normal"
                    )
                    announcement = generate_ladder_challenge_announcement(
                        underdog_won=underdog_won,
                        winner_name=data["winner_global"],
                        loser_name=data["loser_global"],
                        stakes_multiplier=stakes_text,
                    )
                    announcement = announcement.replace("WINNER", f"<@{data['winner_id']}>")
                    announcement = announcement.replace("LOSER", f"<@{data['loser_id']}>")
                    embed = discord.Embed(
                        title="Ladder Challenge Result",
                        description=announcement,
                        color=discord.Color.orange(),
                    )
                    embed.add_field(
                        name="ELO Stakes", value=stakes_text, inline=True,
                    )
                    embed.set_footer(text="Top 16: use !issue_challenge for special stakes!")
                    await lfg_channel.send(embed=embed)
            except Exception as e:
                logger.error(f"Failed to send ladder challenge announcement: {e}", exc_info=True)

        # ── milestone ──
        try:
            await send_milestone_announcement(bot, data["winner_id"], data["loser_id"], match_id)
        except Exception as e:
            logger.error(f"Failed to send milestone announcement: {e}", exc_info=True)

        # Website-only players (Google logins) have no Discord account, so the
        # Discord prize drops below can't reach them: skip those for their games.
        website_only_player = any(
            is_summit_player_number(pid) for pid in (data["winner_id"], data["loser_id"])
        )

        # ── dust code drop ──
        try:
            event = get_active_event()
            season_name = event["event_name"] if event else "no_season"
            result = None if website_only_player else try_dust_drop(
                data["winner_id"], data["winner_global"],
                data["loser_id"], data["loser_global"],
                season_name,
            )
            if result:
                winner_id, winner_name, code = result
                # DM the winner
                dm_sent = False
                try:
                    winner_user = await bot.fetch_user(winner_id)
                    await winner_user.send(
                        f"**You won a Dust Code!**\n\n"
                        f"Here is your code: `{code}`\n\n"
                        f"Redeem it for 100 Dust reward points. Enjoy!"
                    )
                    dm_sent = True
                except discord.Forbidden:
                    logger.warning(f"Could not DM dust code to {winner_name} ({winner_id})")
                except Exception as e:
                    logger.error(f"Error DMing dust code to {winner_name}: {e}")

                # Announce in LFG channel
                lfg_channel = bot.get_channel(config.LFG_CHANNEL_ID)
                if lfg_channel:
                    embed = discord.Embed(
                        title="Dust Code Drop!",
                        color=discord.Color.green(),
                    )
                    if dm_sent:
                        embed.description = (
                            f"<@{winner_id}> just won a **Dust Code**!\n\n"
                            f"DM the bot with `!donatedust 11111 22222 33333 44444` "
                            f"if you'd like to donate a code."
                        )
                    else:
                        embed.description = (
                            f"<@{winner_id}> just won a **Dust Code**!\n"
                            f"Please contact an admin to receive your code.\n\n"
                            f"DM the bot with `!donatedust 11111 22222 33333 44444` "
                            f"if you'd like to donate a code."
                        )
                    embed.set_footer(text="Sorcery: Contested Realm")
                    await lfg_channel.send(embed=embed)

                # Check if codes ran out
                if get_available_code_count() == 0:
                    try:
                        owner = await bot.fetch_user(config.OWNER_ID)
                        await owner.send(
                            "**Dust Code Alert:** All dust codes have been claimed or given out. "
                            "No more codes are available for drops."
                        )
                    except Exception:
                        pass
        except Exception as e:
            logger.error(f"Error in dust code drop: {e}", exc_info=True)

        # ── alter card drop ──
        try:
            alter_result = None if website_only_player else try_alter_card_drop(
                data["winner_id"], data["winner_global"],
                data["loser_id"], data["loser_global"],
            )
            if alter_result:
                alter_winner_id, alter_winner_name, alter_description = alter_result

                # DM the owner
                try:
                    owner = await bot.fetch_user(config.OWNER_ID)
                    await owner.send(
                        f"**Alter Card Won!**\n\n"
                        f"**Winner:** {alter_winner_name} (<@{alter_winner_id}>)\n"
                        f"**Prize:** {alter_description}"
                    )
                except Exception as e:
                    logger.error(f"Could not DM owner about alter card win: {e}")

                # Announce in LFG channel
                lfg_channel = bot.get_channel(config.LFG_CHANNEL_ID)
                if lfg_channel:
                    embed = discord.Embed(
                        title="Alter Card Won!",
                        description=(
                            f"<@{alter_winner_id}> just won an **Alter Card**!\n\n"
                            f"Congratulations! Contact an admin to claim your prize."
                        ),
                        color=discord.Color.purple(),
                    )
                    embed.set_footer(text="Sorcery: Contested Realm")
                    await lfg_channel.send(embed=embed)
        except Exception as e:
            logger.error(f"Error in alter card drop: {e}", exc_info=True)


    if background_followups:
        # Play Sorcery Online and the website wait on this reply; the game is
        # saved and the pairing closed, so the Discord work can follow.
        run_followups_in_background(_followups, f"match #{match_id}")
    else:
        await _followups()
    return match_id


def claim_pending_confirmation(confirmation_id: int) -> bool:
    """Delete a pending confirmation, returning True only for the caller that removed it.

    Lets a double-clicked Dispute run its reset once.
    """
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.execute("DELETE FROM pending_confirmations WHERE id = ?", (confirmation_id,))
    conn.commit()
    claimed = cursor.rowcount > 0
    conn.close()
    return claimed


def _active_pairing_for_dispute(data: dict):
    """The pairing a disputed report belongs to, if it is still open for reporting."""
    pairing_id = data.get("pairing_id")
    guild_id = data.get("guild_id")
    if not pairing_id or not guild_id:
        return None
    try:
        if data.get("match_type") == "limited":
            pairing = get_limited_pairing_by_id(guild_id, pairing_id)
        else:
            pairing = get_pairing_by_id(guild_id, pairing_id)
    except Exception as e:
        logger.error(f"Could not load pairing {pairing_id} for dispute reset: {e}")
        return None
    if not pairing or pairing.get("status") != "active":
        return None
    return pairing


def _dispute_reset_card_details(data: dict, pairing: dict, card: dict | None):
    """Per-player deck URL and run id for the fresh match cards.

    Prefers the original match card, then the pairing, then the disputed report.
    """
    details = {}
    for player_id in (data["reporter_id"], data["opponent_id"]):
        deck_url = None
        run_id = 0
        if card:
            if player_id == card.get("player1_id"):
                deck_url, run_id = card.get("player1_deck_url"), card.get("player1_run_id") or 0
            elif player_id == card.get("player2_id"):
                deck_url, run_id = card.get("player2_deck_url"), card.get("player2_run_id") or 0
        if not deck_url and pairing:
            if player_id == pairing.get("player1_id"):
                deck_url = pairing.get("player1_deck_url")
            elif player_id == pairing.get("player2_id"):
                deck_url = pairing.get("player2_deck_url")
        is_winner = player_id == data["winner_id"]
        if not deck_url:
            deck_url = data.get("winner_deck_url") if is_winner else data.get("loser_deck_url")
        if not run_id:
            run_id = (data.get("winner_run_id") if is_winner else data.get("loser_run_id")) or 0
        details[player_id] = (deck_url, run_id)
    return details


def _dispute_reset_message(*, is_disputer, other_name, other_mention, deck_url, match_type, in_public_channel, self_mention=None):
    emoji, label = match_type_presentation(match_type)
    if is_disputer:
        why = (
            f"You disputed **{other_name}**'s report, so nothing was recorded and no ELO changed."
        )
    else:
        why = (
            f"**{other_name}** disputed your report, so nothing was recorded and no ELO changed."
        )
    lines = [f"{emoji} **{label} Match: Report Again**", ""]
    if in_public_channel and self_mention:
        lines[0] = f"{self_mention} {lines[0]}"
    lines.append(why)
    lines.append(
        "The match is open again. Agree on the result with your opponent, then either of you can use "
        "**Report Result** below and the other confirms."
    )
    lines.append("")
    lines.append(f"**Opponent:** {other_mention}")
    if deck_url and not in_public_channel:
        lines.append(f"**Your Deck:** <{deck_url}>")
    lines.append("")
    lines.append(correction_tip(match_type=match_type))
    return "\n".join(lines)


async def reset_report_after_dispute(bot, data: dict) -> bool:
    """Put a disputed match back to unreported and hand both players fresh report buttons.

    Nothing is recorded and no ELO moves: the pairing simply stays active.
    The old match card messages lose their Report Result / Cancel buttons
    (Report Player stays) and each player gets a new match card.

    Returns False when there is no open pairing to reset (e.g. ladder
    challenges or a pairing that expired), so the caller can fall back to
    the older "start a new report" guidance.
    """
    pairing = _active_pairing_for_dispute(data)
    if not pairing:
        return False

    pairing_id = data["pairing_id"]
    match_type = data.get("match_type") or "ranked"
    guild_id = data.get("guild_id")

    old_card = None
    try:
        old_card = load_match_card_for_pairing(pairing_id, match_type)
    except Exception as e:
        logger.warning(f"Could not load match card for pairing {pairing_id}: {e}")

    details = _dispute_reset_card_details(data, pairing, old_card)

    # Retire the old match card messages so only the fresh buttons work.
    try:
        await edit_match_card_messages(
            bot, pairing_id, match_type,
            "**Report disputed.** Fresh report buttons were sent for this match.",
        )
    except Exception as e:
        logger.warning(f"Could not edit old match cards for pairing {pairing_id}: {e}")
    delete_match_cards_for_pairing(pairing_id, match_type)

    ladder_info = (old_card or {}).get("ladder_info") or data.get("ladder_info")
    match_start_time = (old_card or {}).get("match_start_time") or data.get("match_start_time")

    names = {
        data["reporter_id"]: data.get("reporter_global") or "Your opponent",
        data["opponent_id"]: data.get("opponent_global") or "Your opponent",
    }

    sent_any = False
    for player_id in (data["reporter_id"], data["opponent_id"]):
        other_id = data["opponent_id"] if player_id == data["reporter_id"] else data["reporter_id"]
        deck_url, run_id = details[player_id]
        other_deck_url, other_run_id = details[other_id]
        is_disputer = player_id == data["opponent_id"]

        view = create_match_card_view(
            bot=bot,
            pairing_id=pairing_id,
            player1_id=player_id,
            player1_global=names[player_id],
            player2_id=other_id,
            player2_global=names[other_id],
            player1_deck_url=deck_url,
            player2_deck_url=other_deck_url,
            match_start_time=match_start_time,
            guild_id=guild_id,
            ladder_info=ladder_info,
            match_type=match_type,
            player1_run_id=run_id,
            player2_run_id=other_run_id,
        )
        view.add_item(report_player_button(player_id, other_id, pairing_id, match_type))
        view.add_item(kudos_button(player_id, other_id, pairing_id))
        view.add_item(replay_post_button(player_id, other_id, pairing_id))

        message_kwargs = dict(
            is_disputer=is_disputer,
            other_name=names[other_id],
            other_mention=f"<@{other_id}>",
            deck_url=deck_url,
            match_type=match_type,
        )
        try:
            user = await bot.fetch_user(player_id)
        except Exception as e:
            logger.error(f"Could not fetch user {player_id} for dispute reset: {e}")
            continue

        try:
            msg = await user.send(
                _dispute_reset_message(in_public_channel=False, **message_kwargs), view=view
            )
            update_match_card_message_ref(view.card_id, msg.id, msg.channel.id)
            sent_any = True
            continue
        except discord.HTTPException:
            pass
        except Exception as e:
            logger.error(f"Error sending dispute reset card to {player_id}: {e}")

        try:
            channel = bot.get_channel(config.DM_DISABLED_CHANNEL_ID)
            if channel:
                msg = await send_with_tag_me(
                    channel,
                    scrub_urls(
                        _dispute_reset_message(
                            in_public_channel=True, self_mention=user.mention, **message_kwargs
                        )
                    ),
                    view=view,
                )
                update_match_card_message_ref(view.card_id, msg.id, msg.channel.id)
                sent_any = True
        except Exception as e:
            logger.error(f"Could not post dispute reset card for {player_id} in fallback channel: {e}")

    logger.info(
        f"Dispute reset pairing {pairing_id} ({match_type}) for "
        f"{data['reporter_id']} vs {data['opponent_id']}; cards sent: {sent_any}"
    )
    return sent_any


async def _execute_match_dispute(interaction: discord.Interaction, confirmation_id: int, data: dict):
    """Process a dispute: nothing is recorded, and the match goes back to unreported."""
    bot = interaction.client

    if not claim_pending_confirmation(confirmation_id):
        await interaction.response.send_message(
            "This match confirmation has expired or was already processed.",
            ephemeral=True,
        )
        return

    try:
        await interaction.response.defer(ephemeral=True)
    except discord.errors.NotFound:
        pass

    try:
        await interaction.message.edit(
            content=(
                f"Match report disputed by {data['opponent_global']}. No entry was logged."
            ),
            view=None,
        )
    except Exception:
        pass

    pending_match_reports.pop((data["reporter_id"], data["opponent_id"]), None)

    reset = False
    try:
        reset = await reset_report_after_dispute(bot, data)
    except Exception as e:
        logger.error(f"Dispute reset failed for confirmation {confirmation_id}: {e}", exc_info=True)

    if reset:
        try:
            await interaction.followup.send(
                "You disputed the match report. Nothing was recorded and no ELO changed.\n\n"
                f"The match is open again: you and {data['reporter_global']} both have fresh "
                "**Report Result** buttons. Agree on the result, then either of you reports it.",
                ephemeral=True,
            )
        except Exception:
            pass
        return

    # No open pairing to reset (ladder challenge, expired pairing): original guidance.
    try:
        await interaction.followup.send(
            f"You have disputed the match report. This dispute will not log an entry.\n\n"
            f"To submit a corrected report, use `!challenge @{data['reporter_global']}` to trigger a new report.",
            ephemeral=True,
        )
    except Exception:
        pass

    # notify reporter
    try:
        reporter = await bot.fetch_user(data["reporter_id"])
        await reporter.send(
            f"{data['opponent_global']} has disputed your match report. The dispute did not log an entry.\n\n"
            f"To submit a corrected report, use `!challenge @{data['opponent_global']}` to trigger a new report."
        )
    except discord.Forbidden:
        match_report_channel = bot.get_channel(config.DM_DISABLED_CHANNEL_ID)
        if match_report_channel:
            await send_with_tag_me(
                match_report_channel,
                scrub_urls(
                    f"<@{data['reporter_id']}> {data['opponent_global']} has disputed your match report. "
                    f"The dispute did not log an entry.\n\n"
                    f"To submit a corrected report, use `!challenge @{data['opponent_global']}` to trigger a new report."
                )
            )
    except Exception:
        pass


# ──────────────────────────────────────────────
#  DynamicItem buttons  (survive bot restarts)
# ──────────────────────────────────────────────

class PersistentConfirmButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"pconfirm:(?P<id>\d+)",
):
    def __init__(self, confirmation_id: int):
        super().__init__(
            discord.ui.Button(
                label="Confirm",
                style=discord.ButtonStyle.success,
                custom_id=f"pconfirm:{confirmation_id}",
            )
        )
        self.confirmation_id = confirmation_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(confirmation_id=int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        try:
            data = load_pending_confirmation(self.confirmation_id)
            if not data:
                try:
                    await interaction.response.send_message(
                        "This match confirmation has expired or was already processed.",
                        ephemeral=True,
                    )
                except discord.errors.NotFound:
                    pass
                return

            # If confirmer still needs a deck URL, show the deck+comment modal
            confirmer_deck_url = data["winner_deck_url"] if data["is_winner"] else data["loser_deck_url"]
            if not confirmer_deck_url and data.get("match_type") not in ("testing", "rumble", "limited", "precon"):
                modal = PersistentConfirmDeckModal(self.confirmation_id, data["is_winner"])
                try:
                    await interaction.response.send_modal(modal)
                except discord.errors.NotFound:
                    pass
                return

            # Confirmer already has a deck URL — show comment-only modal
            if data.get("match_type") not in ("testing", "rumble", "limited", "precon"):
                modal = PersistentConfirmCommentModal(self.confirmation_id)
                try:
                    await interaction.response.send_modal(modal)
                except discord.errors.NotFound:
                    pass
                return

            # Try to defer, but handle expired interactions gracefully
            interaction_valid = True
            try:
                await interaction.response.defer()
            except discord.errors.NotFound:
                # Interaction expired (>15 minutes old) - still process the confirmation
                logger.warning(f"Interaction expired for confirmation {self.confirmation_id}, processing match without UI feedback")
                interaction_valid = False

            # Disable buttons (only if interaction is valid)
            if interaction_valid and self.view:
                for child in self.view.children:
                    child.disabled = True
                try:
                    await interaction.message.edit(view=self.view)
                except Exception:
                    pass

            # Execute the confirmation (this saves the match and updates ELO)
            await _execute_match_confirmation(interaction, self.confirmation_id, data, interaction_valid=interaction_valid)
        except Exception as e:
            logger.error(f"Error in PersistentConfirmButton: {e}", exc_info=True)
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(
                        "An error occurred while confirming. Please try again or contact an admin.",
                        ephemeral=True,
                    )
                else:
                    await interaction.response.send_message(
                        "An error occurred while confirming. Please try again or contact an admin.",
                        ephemeral=True,
                    )
            except Exception:
                pass


class PersistentDisputeButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"pdispute:(?P<id>\d+)",
):
    def __init__(self, confirmation_id: int):
        super().__init__(
            discord.ui.Button(
                label="Dispute",
                style=discord.ButtonStyle.danger,
                custom_id=f"pdispute:{confirmation_id}",
            )
        )
        self.confirmation_id = confirmation_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(confirmation_id=int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        try:
            data = load_pending_confirmation(self.confirmation_id)
            if not data:
                await interaction.response.send_message(
                    "This match confirmation has expired or was already processed.",
                    ephemeral=True,
                )
                return

            await _execute_match_dispute(interaction, self.confirmation_id, data)

        except Exception as e:
            logger.error(f"Error in PersistentDisputeButton: {e}", exc_info=True)
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(
                        "An error occurred while disputing. Please try again or contact an admin.",
                        ephemeral=True,
                    )
                else:
                    await interaction.response.send_message(
                        "An error occurred while disputing. Please try again or contact an admin.",
                        ephemeral=True,
                    )
            except Exception:
                pass


# ──────────────────────────────────────────────
#  Modal for deck URL during confirm
# ──────────────────────────────────────────────

class PersistentConfirmDeckModal(discord.ui.Modal, title="Enter Your Deck"):
    deck_url = discord.ui.TextInput(
        label="Deck URL",
        placeholder="https://sorcerytcg.com/decks/...",
        required=True,
    )

    match_comment = discord.ui.TextInput(
        label="Match Comments",
        placeholder="Any notes about the match? (optional)",
        style=discord.TextStyle.paragraph,
        required=False,
    )

    def __init__(self, confirmation_id: int, is_winner: bool):
        super().__init__()
        self.confirmation_id = confirmation_id
        self.is_winner = is_winner

    async def on_submit(self, interaction: discord.Interaction):
        try:
            logger.info(f"Processing deck URL modal submission for confirmation {self.confirmation_id}")

            deck_url = clean_deck_url(self.deck_url.value.strip()) if self.deck_url.value else None

            if deck_url:
                update_confirmation_deck_url(self.confirmation_id, self.is_winner, deck_url)
                logger.info(f"Updated deck URL for confirmation {self.confirmation_id}")

            comment = self.match_comment.value.strip() if self.match_comment.value else ""
            if comment:
                update_confirmation_confirmer_comment(self.confirmation_id, comment)
                logger.info(f"Updated confirmer comment for confirmation {self.confirmation_id}")

            data = load_pending_confirmation(self.confirmation_id)
            if not data:
                await interaction.response.send_message(
                    "This match confirmation has expired or was already processed.",
                    ephemeral=True,
                )
                return

            await interaction.response.defer()

            # Try to disable buttons on the original message
            try:
                if interaction.message:
                    await interaction.message.edit(view=None)
            except Exception as edit_error:
                logger.warning(f"Could not edit message to disable buttons: {edit_error}")

            await _execute_match_confirmation(interaction, self.confirmation_id, data)

        except Exception as e:
            logger.error(f"Unexpected error in PersistentConfirmDeckModal: {e}", exc_info=True)
            error_detail = str(e) if str(e) else type(e).__name__
            try:
                msg = f"An error occurred while processing your confirmation: {error_detail}\nPlease try again or contact an admin."
                if interaction.response.is_done():
                    await interaction.followup.send(msg, ephemeral=True)
                else:
                    await interaction.response.send_message(msg, ephemeral=True)
            except Exception:
                logger.error("Failed to send error message to user")


class PersistentConfirmCommentModal(discord.ui.Modal, title="Confirm Match"):
    """Comment-only modal shown when the confirmer already has a deck URL."""

    match_comment = discord.ui.TextInput(
        label="Match Comments (optional)",
        placeholder="Any notes about the match?",
        style=discord.TextStyle.paragraph,
        required=False,
    )

    def __init__(self, confirmation_id: int):
        super().__init__()
        self.confirmation_id = confirmation_id

    async def on_submit(self, interaction: discord.Interaction):
        try:
            comment = self.match_comment.value.strip() if self.match_comment.value else ""
            if comment:
                update_confirmation_confirmer_comment(self.confirmation_id, comment)
                logger.info(f"Updated confirmer comment for confirmation {self.confirmation_id}")

            data = load_pending_confirmation(self.confirmation_id)
            if not data:
                await interaction.response.send_message(
                    "This match confirmation has expired or was already processed.",
                    ephemeral=True,
                )
                return

            await interaction.response.defer()

            # Try to disable buttons on the original message
            try:
                if interaction.message:
                    await interaction.message.edit(view=None)
            except Exception as edit_error:
                logger.warning(f"Could not edit message to disable buttons: {edit_error}")

            await _execute_match_confirmation(interaction, self.confirmation_id, data)

        except Exception as e:
            logger.error(f"Unexpected error in PersistentConfirmCommentModal: {e}", exc_info=True)
            error_detail = str(e) if str(e) else type(e).__name__
            try:
                msg = f"An error occurred while processing your confirmation: {error_detail}\nPlease try again or contact an admin."
                if interaction.response.is_done():
                    await interaction.followup.send(msg, ephemeral=True)
                else:
                    await interaction.response.send_message(msg, ephemeral=True)
            except Exception:
                logger.error("Failed to send error message to user")


# ──────────────────────────────────────────────
#  View  +  helper to create one
# ──────────────────────────────────────────────

class PersistentMatchConfirmView(discord.ui.View):
    """Confirm / Dispute view whose buttons survive bot restarts."""

    def __init__(self, confirmation_id: int, avatar_note: str = ""):
        super().__init__(timeout=None)
        self.confirmation_id = confirmation_id
        # Appended to the opponent's confirmation message in Avatar-mode events
        self.avatar_note = avatar_note
        self.add_item(PersistentConfirmButton(confirmation_id))
        self.add_item(PersistentDisputeButton(confirmation_id))


def avatar_confirmation_note(winner_global, winner_avatar, loser_global, loser_avatar) -> str:
    """The avatar lines an opponent confirms along with the result."""
    if not (winner_avatar or loser_avatar):
        return ""
    return (
        f"\n\n**Avatars:** {winner_global} — {winner_avatar or 'unknown'} · "
        f"{loser_global} — {loser_avatar or 'unknown'}\n"
        "If an avatar is wrong, **Dispute** instead of confirming."
    )


def create_confirmation_view(
    *,
    reporter_id,
    reporter_global,
    opponent_id,
    opponent_global,
    winner_id,
    winner_global,
    loser_id,
    loser_global,
    is_winner,
    match_start_time=None,
    first_player="n",
    match_time=0,
    match_comment="",
    winner_deck_url=None,
    loser_deck_url=None,
    ladder_info=None,
    match_type="ranked",
    guild_id=None,
    winner_run_id=None,
    loser_run_id=None,
    pairing_id=None,
) -> PersistentMatchConfirmView:
    """Persist confirmation data and return a view that works across restarts."""
    # Validate that reporter_id and opponent_id are valid Discord snowflakes
    # This prevents Google OAuth IDs from causing crashes in background jobs
    if not _is_valid_discord_id(reporter_id):
        logger.warning(
            f"create_confirmation_view called with invalid reporter_id '{reporter_id}' "
            f"(reporter: {reporter_global}, opponent: {opponent_global}). "
            f"This likely indicates a web app user without a linked Discord account."
        )
        # Still create the view, but background jobs will skip invalid IDs

    if not _is_valid_discord_id(opponent_id):
        logger.warning(
            f"create_confirmation_view called with invalid opponent_id '{opponent_id}' "
            f"(reporter: {reporter_global}, opponent: {opponent_global}). "
            f"This likely indicates a web app user without a linked Discord account."
        )
        # Still create the view, but background jobs will skip invalid IDs

    data = {
        "reporter_id": reporter_id,
        "opponent_id": opponent_id,
        "winner_id": winner_id,
        "winner_global": winner_global,
        "loser_id": loser_id,
        "loser_global": loser_global,
        "is_winner": is_winner,
        "reporter_global": reporter_global,
        "opponent_global": opponent_global,
        "match_start_time": match_start_time,
        "first_player": first_player,
        "match_time": match_time,
        "match_comment": match_comment,
        "winner_deck_url": winner_deck_url,
        "loser_deck_url": loser_deck_url,
        "ladder_info": ladder_info,
        "match_type": match_type,
        "guild_id": guild_id,
        "winner_run_id": winner_run_id,
        "loser_run_id": loser_run_id,
        "pairing_id": pairing_id,
    }
    # Avatar-mode events: the avatars locked when the match was made ride along
    avatar_note = ""
    # (Competitive Unranked keeps its avatars too: no rating, but the data pages use them)
    keeps_avatars = match_type in ("unranked", "dragonlord") or match_type not in ("limited", *NON_ELO_MATCH_TYPES)
    locked = get_pairing_avatars(pairing_id) if keeps_avatars else {}
    if locked:
        data["winner_avatar"] = locked.get(winner_id)
        data["loser_avatar"] = locked.get(loser_id)
        avatar_note = avatar_confirmation_note(
            winner_global, data["winner_avatar"], loser_global, data["loser_avatar"]
        )
    confirmation_id = save_pending_confirmation(data)
    return PersistentMatchConfirmView(confirmation_id, avatar_note=avatar_note)


# ──────────────────────────────────────────────
#  Persistent Match Card (Report/Cancel survive restarts)
# ──────────────────────────────────────────────

def _migrate_match_cards_columns():
    """Add message_id/channel_id columns if missing (existing installs)."""
    conn = sqlite3.connect(DB_PATH)
    try:
        existing = {row[1] for row in conn.execute("PRAGMA table_info(active_match_cards)")}
        for col in ("message_id", "channel_id"):
            if col not in existing:
                conn.execute(f"ALTER TABLE active_match_cards ADD COLUMN {col} INTEGER")
        conn.commit()
    except sqlite3.OperationalError:
        pass
    finally:
        conn.close()


def ensure_match_cards_table():
    """Create the active_match_cards table if it doesn't exist."""
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS active_match_cards (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            pairing_id        INTEGER NOT NULL,
            player1_id        INTEGER NOT NULL,
            player1_global    TEXT    NOT NULL,
            player2_id        INTEGER NOT NULL,
            player2_global    TEXT    NOT NULL,
            player1_deck_url  TEXT,
            player2_deck_url  TEXT,
            match_start_time  TEXT,
            guild_id          INTEGER,
            ladder_info_json  TEXT,
            match_type        TEXT    DEFAULT 'ranked',
            player1_run_id    INTEGER DEFAULT 0,
            player2_run_id    INTEGER DEFAULT 0,
            message_id        INTEGER,
            channel_id        INTEGER,
            created_at        TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()
    conn.close()


def save_match_card(data: dict) -> int:
    """Persist match card data and return the new row id."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    match_start = None
    ms = data.get("match_start_time")
    if ms:
        match_start = ms.isoformat() if isinstance(ms, datetime.datetime) else str(ms)

    cursor.execute(
        """
        INSERT INTO active_match_cards (
            pairing_id, player1_id, player1_global, player2_id, player2_global,
            player1_deck_url, player2_deck_url, match_start_time,
            guild_id, ladder_info_json, match_type,
            player1_run_id, player2_run_id
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            data["pairing_id"],
            data["player1_id"],
            data["player1_global"],
            data["player2_id"],
            data["player2_global"],
            data.get("player1_deck_url"),
            data.get("player2_deck_url"),
            match_start,
            data.get("guild_id"),
            json.dumps(data.get("ladder_info")) if data.get("ladder_info") else None,
            data.get("match_type", "ranked"),
            data.get("player1_run_id", 0),
            data.get("player2_run_id", 0),
        ),
    )
    card_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return card_id


def load_match_card(card_id: int):
    """Return match card dict or None."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM active_match_cards WHERE id = ?", (card_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None

    data = dict(row)
    if data.get("ladder_info_json"):
        data["ladder_info"] = json.loads(data["ladder_info_json"])
    else:
        data["ladder_info"] = {}

    if data.get("match_start_time"):
        try:
            data["match_start_time"] = datetime.datetime.fromisoformat(data["match_start_time"])
        except (ValueError, TypeError):
            data["match_start_time"] = None
    else:
        data["match_start_time"] = None

    return data


def delete_match_card(card_id: int):
    """Remove a match card row."""
    conn = sqlite3.connect(DB_PATH)
    conn.execute("DELETE FROM active_match_cards WHERE id = ?", (card_id,))
    conn.commit()
    conn.close()


def delete_match_cards_for_pairing(pairing_id: int, match_type: str = None):
    """Remove all match card rows for a given pairing."""
    conn = sqlite3.connect(DB_PATH)
    if match_type:
        conn.execute(
            "DELETE FROM active_match_cards WHERE pairing_id = ? AND match_type = ?",
            (pairing_id, match_type),
        )
    else:
        conn.execute("DELETE FROM active_match_cards WHERE pairing_id = ?", (pairing_id,))
    conn.commit()
    conn.close()


def load_match_card_for_pairing(pairing_id: int, match_type: str):
    """Load the newest Discord match card for an exact pairing and queue type."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        """SELECT id FROM active_match_cards
           WHERE pairing_id = ? AND match_type = ?
           ORDER BY created_at DESC, id DESC LIMIT 1""",
        (pairing_id, match_type),
    ).fetchone()
    conn.close()
    return load_match_card(row["id"]) if row else None


def update_match_card_message_ref(card_id: int, message_id: int, channel_id: int):
    """Store the Discord message/channel IDs for a match card DM."""
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        "UPDATE active_match_cards SET message_id = ?, channel_id = ? WHERE id = ?",
        (message_id, channel_id, card_id),
    )
    conn.commit()
    conn.close()


def _load_match_cards_for_pairing_all(pairing_id: int, match_type: str = None):
    """Load ALL match card rows for a pairing (not just the newest)."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    if match_type:
        rows = conn.execute(
            "SELECT * FROM active_match_cards WHERE pairing_id = ? AND match_type = ?",
            (pairing_id, match_type),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM active_match_cards WHERE pairing_id = ?",
            (pairing_id,),
        ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def with_opponent_mention(text: str, opponent_id) -> str:
    """Keep the opponent as a clickable mention when a match card is edited."""
    if not opponent_id:
        return text
    return f"{text}\n**Opponent:** <@{opponent_id}>"


async def edit_match_card_messages(bot, pairing_id: int, match_type: str, result_text: str):
    """Edit the original match card DM messages to show the result and remove buttons.

    The Report Player button is the exception: it stays on the message.
    The opponent mention stays too, so players can still click through to DM.

    Called when a match is recorded via an external source (e.g. Play Sorcery Online)
    where there is no live interaction to update.
    """
    cards = _load_match_cards_for_pairing_all(pairing_id, match_type)
    for card in cards:
        msg_id = card.get("message_id")
        ch_id = card.get("channel_id")
        if not msg_id or not ch_id:
            continue
        try:
            channel = bot.get_channel(ch_id) or await bot.fetch_channel(ch_id)
            message = await channel.fetch_message(msg_id)
            # Keep Report Player on the card; drop Report Result / Cancel.
            content = with_opponent_mention(result_text, card.get("player2_id"))
            await message.edit(
                content=content,
                view=report_player_only_view(message),
                allowed_mentions=tag_me_mentions_for(content),
            )
        except Exception as e:
            logger.warning("Could not edit match card message %s in channel %s: %s", msg_id, ch_id, e)


class PersistentMatchCardReportButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"pmcr:(?P<id>\d+)",
):
    """Report Result button that survives bot restarts."""

    def __init__(self, card_id: int):
        super().__init__(
            discord.ui.Button(
                label="Report Result",
                style=discord.ButtonStyle.primary,
                custom_id=f"pmcr:{card_id}",
            )
        )
        self.card_id = card_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(card_id=int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        try:
            data = load_match_card(self.card_id)
            if not data:
                try:
                    await interaction.response.send_message(
                        "This match card has expired or was already processed.",
                        ephemeral=True,
                    )
                except discord.errors.NotFound:
                    pass
                return

            reporter_id = interaction.user.id
            player1_id = data["player1_id"]
            player2_id = data["player2_id"]

            if reporter_id not in (player1_id, player2_id):
                await interaction.response.send_message(
                    "You're not part of this match.", ephemeral=True
                )
                return

            if data.get("guild_id") and data.get("pairing_id"):
                pairing = (
                    get_limited_pairing_by_id(data["guild_id"], data["pairing_id"])
                    if data["match_type"] == "limited"
                    else get_pairing_by_id(data["guild_id"], data["pairing_id"])
                )
                if not pairing or pairing.get("status") != "active":
                    status = pairing.get("status") if pairing else "missing"
                    if status == "reported":
                        msg = "This match has already been recorded. Duplicate report prevented."
                    elif status == "expired":
                        msg = "This pairing has expired. Please re-queue to start a new match."
                    elif status == "cancelled":
                        msg = "This pairing was cancelled."
                    else:
                        msg = "This pairing is no longer active."
                    delete_match_card(self.card_id)
                    await interaction.response.send_message(msg, ephemeral=True)
                    return

            opponent_id = player2_id if reporter_id == player1_id else player1_id
            if is_summit_player_number(opponent_id):
                # A website-only opponent can't get a Discord confirmation
                await interaction.response.send_message(
                    WEBSITE_OPPONENT_REPORT_MESSAGE, ephemeral=True
                )
                return
            if (reporter_id, opponent_id) in pending_match_reports or (opponent_id, reporter_id) in pending_match_reports:
                await interaction.response.send_message(
                    "A report for this match is already pending confirmation.",
                    ephemeral=True,
                )
                return

            await interaction.response.defer(ephemeral=True)

            reporter_global = interaction.user.global_name or interaction.user.display_name
            opponent_global = data["player2_global"] if reporter_id == player1_id else data["player1_global"]
            reporter_deck_url = data["player1_deck_url"] if reporter_id == player1_id else data["player2_deck_url"]
            opponent_deck_url = data["player2_deck_url"] if reporter_id == player1_id else data["player1_deck_url"]
            reporter_run_id = data["player1_run_id"] if reporter_id == player1_id else data["player2_run_id"]
            opponent_run_id = data["player2_run_id"] if reporter_id == player1_id else data["player1_run_id"]

            # Disable buttons while reporter fills in the dropdowns
            # (Report Player and Give Kudos stay usable)
            if self.view:
                for item in self.view.children:
                    if not is_player_feedback_item(item):
                        item.disabled = True
                try:
                    await interaction.message.edit(view=self.view)
                except Exception:
                    pass

            # Notify opponent that reporting has started
            bot = interaction.client
            try:
                opponent_user = await bot.fetch_user(opponent_id)
                try:
                    await opponent_user.send(
                        f"**{reporter_global}** is reporting the result for your match. "
                        f"You'll receive a confirmation request shortly."
                    )
                except discord.Forbidden:
                    pass
            except Exception:
                pass

            # Import here to avoid circular dependency
            from cogs.lfg.match_reporting import ReportResultSelectView

            view = ReportResultSelectView(
                bot=bot,
                reporter_id=reporter_id,
                reporter_global=reporter_global,
                reporter_deck_url=reporter_deck_url,
                opponent_id=opponent_id,
                opponent_global=opponent_global,
                opponent_deck_url=opponent_deck_url,
                player1_id=player1_id,
                player1_global=data["player1_global"],
                player2_id=player2_id,
                player2_global=data["player2_global"],
                match_start_time=data["match_start_time"],
                guild_id=data["guild_id"],
                ladder_info=data["ladder_info"],
                match_type=data["match_type"],
                reporter_run_id=reporter_run_id,
                opponent_run_id=opponent_run_id,
                pairing_id=data["pairing_id"],
            )

            msg = "**Report Match Result:**\nSelect who went first, then who won, then click **Submit Report**."
            if not reporter_deck_url and data["match_type"] not in ("testing", "rumble", "precon"):
                msg += "\nYou'll be asked for your deck URL after selecting."

            await interaction.followup.send(msg, view=view, ephemeral=True)

        except Exception as e:
            logger.error(f"Error in PersistentMatchCardReportButton: {e}", exc_info=True)
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(
                        "An error occurred. Please try again or contact an admin.",
                        ephemeral=True,
                    )
                else:
                    await interaction.response.send_message(
                        "An error occurred. Please try again or contact an admin.",
                        ephemeral=True,
                    )
            except Exception:
                pass


WEBSITE_OPPONENT_REPORT_MESSAGE = (
    "Your opponent plays on Play Sorcery Online without Discord, so Play Sorcery Online "
    "reports this game's result automatically when it ends, so there's nothing to do here. "
    f"If the result looks wrong afterwards, ask an admin in <#{MATCH_CORRECTION_CHANNEL_ID}>."
)


class PersistentMatchCardCancelButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"pmcc:(?P<id>\d+)",
):
    """Cancel Match button that survives bot restarts."""

    def __init__(self, card_id: int):
        super().__init__(
            discord.ui.Button(
                label="Cancel Match",
                style=discord.ButtonStyle.danger,
                custom_id=f"pmcc:{card_id}",
            )
        )
        self.card_id = card_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(card_id=int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        try:
            data = load_match_card(self.card_id)
            if not data:
                try:
                    await interaction.response.send_message(
                        "This match card has expired or was already processed.",
                        ephemeral=True,
                    )
                except discord.errors.NotFound:
                    pass
                return

            player1_id = data["player1_id"]
            player2_id = data["player2_id"]

            if interaction.user.id not in (player1_id, player2_id):
                await interaction.response.send_message(
                    "You're not part of this match.", ephemeral=True
                )
                return

            await interaction.response.defer(ephemeral=True)

            canceler_global = interaction.user.global_name or interaction.user.display_name
            other_id = player2_id if interaction.user.id == player1_id else player1_id

            if self.view:
                for item in self.view.children:
                    if not is_player_feedback_item(item):
                        item.disabled = True
                try:
                    await interaction.message.edit(
                        content=with_opponent_mention("**Match Cancelled**", other_id),
                        view=self.view,
                    )
                except Exception:
                    pass

            # If this was a ladder challenge, delete the DB record
            ladder_info = data.get("ladder_info") or {}
            if ladder_info.get("challenge_id"):
                try:
                    from utils.database import delete_ladder_challenge
                    delete_ladder_challenge(ladder_info["challenge_id"])
                    logger.info(
                        f"Deleted ladder challenge {ladder_info['challenge_id']} due to match cancellation"
                    )
                except Exception as e:
                    logger.error(f"Failed to delete ladder challenge on cancel: {e}")

            bot = interaction.client
            try:
                other_user = await bot.fetch_user(other_id)
                try:
                    await other_user.send(
                        f"Your match against **{canceler_global}** has been cancelled.\n"
                        f"If this was a mistake, use the **Report Last Match** button in the LFG channel."
                    )
                except discord.Forbidden:
                    pass
            except Exception:
                pass

            await interaction.followup.send(
                "Match cancelled. If this was a mistake, use **Report Last Match** in the LFG channel.",
                ephemeral=True,
            )

            delete_match_card(self.card_id)

        except Exception as e:
            logger.error(f"Error in PersistentMatchCardCancelButton: {e}", exc_info=True)
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(
                        "An error occurred. Please try again or contact an admin.",
                        ephemeral=True,
                    )
                else:
                    await interaction.response.send_message(
                        "An error occurred. Please try again or contact an admin.",
                        ephemeral=True,
                    )
            except Exception:
                pass


class PersistentMatchCardView(discord.ui.View):
    """Match card view whose Report/Cancel buttons survive bot restarts."""

    def __init__(self, card_id: int):
        super().__init__(timeout=None)
        self.card_id = card_id
        self.add_item(PersistentMatchCardReportButton(card_id))
        self.add_item(PersistentMatchCardCancelButton(card_id))


def create_match_card_view(
    *,
    bot,
    pairing_id: int,
    player1_id: int,
    player1_global: str,
    player2_id: int,
    player2_global: str,
    player1_deck_url: str = None,
    player2_deck_url: str = None,
    match_start_time=None,
    guild_id: int = None,
    ladder_info: dict = None,
    match_type: str = "ranked",
    player1_run_id: int = 0,
    player2_run_id: int = 0,
) -> PersistentMatchCardView:
    """Persist match card data and return a view that works across restarts."""
    data = {
        "pairing_id": pairing_id,
        "player1_id": player1_id,
        "player1_global": player1_global,
        "player2_id": player2_id,
        "player2_global": player2_global,
        "player1_deck_url": player1_deck_url,
        "player2_deck_url": player2_deck_url,
        "match_start_time": match_start_time,
        "guild_id": guild_id,
        "ladder_info": ladder_info,
        "match_type": match_type,
        "player1_run_id": player1_run_id,
        "player2_run_id": player2_run_id,
    }
    card_id = save_match_card(data)
    view = PersistentMatchCardView(card_id)
    # send_pairing_messages reads these to build each player's Report Player button
    view.pairing_id = pairing_id
    view.match_type = match_type
    return view


# ──────────────────────────────────────────────
#  Match Correction Confirmation (non-admin flow)
# ──────────────────────────────────────────────

def ensure_pending_corrections_table():
    """Create the pending_corrections table if it doesn't exist."""
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS pending_corrections (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id        INTEGER NOT NULL,
            requester_id    INTEGER NOT NULL,
            requester_name  TEXT    NOT NULL,
            other_player_id INTEGER NOT NULL,
            other_player_name TEXT  NOT NULL,
            created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()
    conn.close()


def save_pending_correction(data: dict) -> int:
    """Persist correction request and return the new row id."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO pending_corrections (
            match_id, requester_id, requester_name,
            other_player_id, other_player_name
        ) VALUES (?,?,?,?,?)
        """,
        (
            data["match_id"],
            data["requester_id"],
            data["requester_name"],
            data["other_player_id"],
            data["other_player_name"],
        ),
    )
    correction_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return correction_id


def load_pending_correction(correction_id: int):
    """Return correction dict or None."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM pending_corrections WHERE id = ?", (correction_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    return dict(row)


def delete_pending_correction(correction_id: int):
    conn = sqlite3.connect(DB_PATH)
    conn.execute("DELETE FROM pending_corrections WHERE id = ?", (correction_id,))
    conn.commit()
    conn.close()


def pending_correction_for_match(match_id: int):
    """The waiting correction request for this match, or None."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT * FROM pending_corrections WHERE match_id = ? ORDER BY id LIMIT 1", (int(match_id),)
        ).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


async def send_correction_request(bot, match_id: int, requester_id: int, requester_name: str,
                                  *, from_website: bool = False) -> dict:
    """A player asks to flip a match they played; the other player confirms by DM.

    Used by ``!correct_match`` (non-admins) and the Correct button on the
    website's match history. Returns ``{"status": ...}``: ``sent`` (DM),
    ``sent_to_channel`` (their DMs are off, posted in the fallback channel),
    ``not_found``, ``not_in_match``, ``already_pending``, ``cannot_dm`` or
    ``error``, plus ``other_player_name`` / ``message`` where useful.
    """
    from utils.database import get_match_players

    try:
        match_info = get_match_players(match_id)
    except ValueError as e:
        return {"status": "not_found", "message": str(e)}

    winner_id, loser_id = match_info["winner_id"], match_info["loser_id"]
    if str(requester_id) not in (str(winner_id), str(loser_id)):
        return {"status": "not_in_match", "message": "You were not a part of that match."}

    if str(requester_id) == str(winner_id):
        other_player_id, other_player_name = loser_id, match_info["loser_name"]
    else:
        other_player_id, other_player_name = winner_id, match_info["winner_name"]

    ensure_pending_corrections_table()
    waiting = pending_correction_for_match(match_id)
    if waiting:
        return {
            "status": "already_pending",
            "other_player_name": waiting["other_player_name"],
            "message": f"A correction request for Match #{match_id} is already waiting for "
                       f"{waiting['other_player_name']} to answer.",
        }

    try:
        other_player_int = int(other_player_id)
    except (TypeError, ValueError):
        return {"status": "cannot_dm", "other_player_name": other_player_name,
                "message": f"{other_player_name} has no Discord account we can message. Ask an admin."}

    correction_id = save_pending_correction({
        "match_id": match_id,
        "requester_id": int(requester_id),
        "requester_name": requester_name,
        "other_player_id": other_player_int,
        "other_player_name": other_player_name,
    })

    where = " from the Summit website" if from_website else ""
    confirm_embed = discord.Embed(
        title="Match Correction Request",
        description=(
            f"**{requester_name}** is requesting to correct Match #{match_id}{where}.\n\n"
            f"**Current Result:**\n"
            f"Winner: {match_info['winner_name']}\n"
            f"Loser: {match_info['loser_name']}\n\n"
            f"**If corrected, the result will be flipped:**\n"
            f"Winner: {match_info['loser_name']}\n"
            f"Loser: {match_info['winner_name']}\n\n"
            f"Do you confirm this correction?"
        ),
        color=discord.Color.orange(),
    )
    view = PersistentCorrectionConfirmView(correction_id)

    try:
        other_user = await bot.fetch_user(other_player_int)
        await other_user.send(embed=confirm_embed, view=view)
        return {"status": "sent", "other_player_name": other_player_name, "correction_id": correction_id}
    except discord.Forbidden:
        channel = bot.get_channel(config.DM_DISABLED_CHANNEL_ID)
        if channel:
            await send_with_tag_me(channel, f"<@{other_player_int}>", embed=confirm_embed, view=view)
            return {"status": "sent_to_channel", "other_player_name": other_player_name,
                    "correction_id": correction_id}
        delete_pending_correction(correction_id)
        return {"status": "cannot_dm", "other_player_name": other_player_name,
                "message": "Could not send the correction request. The other player has DMs disabled "
                           "and no fallback channel is configured."}
    except Exception as e:
        logger.error(f"Failed to send correction request: {e}", exc_info=True)
        delete_pending_correction(correction_id)
        return {"status": "error", "message": f"An error occurred while sending the correction request: {e}"}


class PersistentCorrectionConfirmButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"pcorrect_confirm:(?P<id>\d+)",
):
    def __init__(self, correction_id: int):
        super().__init__(
            discord.ui.Button(
                label="Confirm Correction",
                style=discord.ButtonStyle.success,
                custom_id=f"pcorrect_confirm:{correction_id}",
            )
        )
        self.correction_id = correction_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(correction_id=int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        from utils.database import correct_match_record, log_admin_action

        try:
            data = load_pending_correction(self.correction_id)
            if not data:
                await interaction.response.send_message(
                    "This correction request has expired or was already processed.",
                    ephemeral=True,
                )
                return

            # Only the other player can confirm
            if interaction.user.id != data["other_player_id"]:
                await interaction.response.send_message(
                    "Only the other player in this match can confirm this correction.",
                    ephemeral=True,
                )
                return

            await interaction.response.defer()

            # Execute the correction
            result = correct_match_record(data["match_id"])

            success_embed = discord.Embed(
                title="Match Corrected",
                description=(
                    f"**Match ID:** #{data['match_id']}\n\n"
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
            success_embed.set_footer(
                text=f"Requested by {data['requester_name']} | Confirmed by {interaction.user.display_name}"
            )

            await interaction.message.edit(embed=success_embed, view=None)

            log_admin_action(
                data["requester_id"],
                data["requester_name"],
                "correct_match",
                target_id=data["match_id"],
                previous_state={
                    "winner_name": result["original_winner_name"],
                    "loser_name": result["original_loser_name"],
                },
                new_state={
                    "winner_name": result["new_winner_name"],
                    "loser_name": result["new_loser_name"],
                    "recalculated_matches": result["recalculated_count"],
                },
                details=f"Corrected match #{data['match_id']} (player request confirmed by {interaction.user.display_name}): winner flipped from {result['original_winner_name']} to {result['new_winner_name']}, {result['recalculated_count']} subsequent matches recalculated",
            )

            # Notify requester
            try:
                requester = await interaction.client.fetch_user(data["requester_id"])
                await requester.send(
                    f"{data['other_player_name']} has confirmed your match correction request for Match #{data['match_id']}. "
                    f"The match has been corrected."
                )
            except Exception:
                pass

            # Update leaderboard
            lfg_cog = interaction.client.get_cog("LFGCog")
            if lfg_cog:
                try:
                    await lfg_cog.update_leaderboard()
                except Exception as e:
                    logger.error(f"Failed to update leaderboard after correction: {e}")

            delete_pending_correction(self.correction_id)

        except ValueError as e:
            await interaction.followup.send(str(e), ephemeral=True)
        except Exception as e:
            logger.error(f"Error in PersistentCorrectionConfirmButton: {e}", exc_info=True)
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(
                        "An error occurred while processing the correction. Please try again or contact an admin.",
                        ephemeral=True,
                    )
                else:
                    await interaction.response.send_message(
                        "An error occurred while processing the correction. Please try again or contact an admin.",
                        ephemeral=True,
                    )
            except Exception:
                pass


class PersistentCorrectionDenyButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"pcorrect_deny:(?P<id>\d+)",
):
    def __init__(self, correction_id: int):
        super().__init__(
            discord.ui.Button(
                label="Deny Correction",
                style=discord.ButtonStyle.danger,
                custom_id=f"pcorrect_deny:{correction_id}",
            )
        )
        self.correction_id = correction_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(correction_id=int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        try:
            data = load_pending_correction(self.correction_id)
            if not data:
                await interaction.response.send_message(
                    "This correction request has expired or was already processed.",
                    ephemeral=True,
                )
                return

            # Only the other player can deny
            if interaction.user.id != data["other_player_id"]:
                await interaction.response.send_message(
                    "Only the other player in this match can respond to this correction request.",
                    ephemeral=True,
                )
                return

            await interaction.response.send_message(
                "You have denied the match correction request.", ephemeral=True
            )

            await interaction.message.edit(
                content=f"Match correction for Match #{data['match_id']} was denied by {data['other_player_name']}.",
                embed=None,
                view=None,
            )

            # Notify requester
            try:
                requester = await interaction.client.fetch_user(data["requester_id"])
                await requester.send(
                    f"{data['other_player_name']} has denied your match correction request for Match #{data['match_id']}. "
                    f"If you believe this is an error, please contact an admin."
                )
            except Exception:
                pass

            delete_pending_correction(self.correction_id)

        except Exception as e:
            logger.error(f"Error in PersistentCorrectionDenyButton: {e}", exc_info=True)
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(
                        "An error occurred. Please try again or contact an admin.",
                        ephemeral=True,
                    )
                else:
                    await interaction.response.send_message(
                        "An error occurred. Please try again or contact an admin.",
                        ephemeral=True,
                    )
            except Exception:
                pass


class PersistentCorrectionConfirmView(discord.ui.View):
    """Confirm / Deny correction view whose buttons survive bot restarts."""

    def __init__(self, correction_id: int):
        super().__init__(timeout=None)
        self.add_item(PersistentCorrectionConfirmButton(correction_id))
        self.add_item(PersistentCorrectionDenyButton(correction_id))


# ──────────────────────────────────────────────
#  Match Removal Confirmation (non-admin flow)
# ──────────────────────────────────────────────

def ensure_pending_removals_table():
    """Create the pending_removals table if it doesn't exist."""
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS pending_removals (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id        INTEGER NOT NULL,
            requester_id    INTEGER NOT NULL,
            requester_name  TEXT    NOT NULL,
            other_player_id INTEGER NOT NULL,
            other_player_name TEXT  NOT NULL,
            created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()
    conn.close()


def save_pending_removal(data: dict) -> int:
    """Persist removal request and return the new row id."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO pending_removals (
            match_id, requester_id, requester_name,
            other_player_id, other_player_name
        ) VALUES (?,?,?,?,?)
        """,
        (
            data["match_id"],
            data["requester_id"],
            data["requester_name"],
            data["other_player_id"],
            data["other_player_name"],
        ),
    )
    removal_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return removal_id


def load_pending_removal(removal_id: int):
    """Return removal dict or None."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM pending_removals WHERE id = ?", (removal_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    return dict(row)


def delete_pending_removal(removal_id: int):
    conn = sqlite3.connect(DB_PATH)
    conn.execute("DELETE FROM pending_removals WHERE id = ?", (removal_id,))
    conn.commit()
    conn.close()


class PersistentRemovalConfirmButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"premove_confirm:(?P<id>\d+)",
):
    def __init__(self, removal_id: int):
        super().__init__(
            discord.ui.Button(
                label="Confirm Removal",
                style=discord.ButtonStyle.success,
                custom_id=f"premove_confirm:{removal_id}",
            )
        )
        self.removal_id = removal_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(removal_id=int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        from utils.database import remove_match_record, log_admin_action

        try:
            data = load_pending_removal(self.removal_id)
            if not data:
                await interaction.response.send_message(
                    "This removal request has expired or was already processed.",
                    ephemeral=True,
                )
                return

            # Only the other player can confirm
            if interaction.user.id != data["other_player_id"]:
                await interaction.response.send_message(
                    "Only the other player in this match can confirm this removal.",
                    ephemeral=True,
                )
                return

            await interaction.response.defer()

            # Claim the request first so a double click cannot remove twice
            delete_pending_removal(self.removal_id)

            result = remove_match_record(data["match_id"])

            success_embed = discord.Embed(
                title="Match Removed",
                description=(
                    f"**Match ID:** #{data['match_id']}\n"
                    f"**Winner:** {result['winner_name']}\n"
                    f"**Loser:** {result['loser_name']}\n"
                    f"**Date:** {result['timestamp']}\n\n"
                    f"**ELO Reverted:**\n" + ("\n".join(result["reverted_info"]) or "No ELO changes")
                ),
                color=discord.Color.orange(),
            )
            success_embed.set_footer(
                text=f"Requested by {data['requester_name']} | Confirmed by {interaction.user.display_name}"
            )

            await interaction.message.edit(embed=success_embed, view=None)

            log_admin_action(
                data["requester_id"],
                data["requester_name"],
                "remove_match",
                target_id=data["match_id"],
                previous_state={
                    "winner_name": result["winner_name"],
                    "loser_name": result["loser_name"],
                    "timestamp": result["timestamp"],
                },
                new_state={"result": "match deleted"},
                details=f"Removed match #{data['match_id']} (player request confirmed by {interaction.user.display_name}): {result['winner_name']} vs {result['loser_name']} ({result['timestamp']})",
            )

            # Notify requester
            try:
                requester = await interaction.client.fetch_user(data["requester_id"])
                await requester.send(
                    f"{data['other_player_name']} has confirmed your request to remove Match #{data['match_id']}. "
                    f"The match has been removed and ELO reverted."
                )
            except Exception:
                pass

            lfg_cog = interaction.client.get_cog("LFGCog")
            if lfg_cog:
                try:
                    await lfg_cog.update_leaderboard()
                except Exception as e:
                    logger.error(f"Failed to update leaderboard after removal: {e}")

        except ValueError as e:
            await interaction.followup.send(str(e), ephemeral=True)
        except Exception as e:
            logger.error(f"Error in PersistentRemovalConfirmButton: {e}", exc_info=True)
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(
                        "An error occurred while removing the match. Please try again or contact an admin.",
                        ephemeral=True,
                    )
                else:
                    await interaction.response.send_message(
                        "An error occurred while removing the match. Please try again or contact an admin.",
                        ephemeral=True,
                    )
            except Exception:
                pass


class PersistentRemovalDenyButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"premove_deny:(?P<id>\d+)",
):
    def __init__(self, removal_id: int):
        super().__init__(
            discord.ui.Button(
                label="Deny Removal",
                style=discord.ButtonStyle.danger,
                custom_id=f"premove_deny:{removal_id}",
            )
        )
        self.removal_id = removal_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(removal_id=int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        try:
            data = load_pending_removal(self.removal_id)
            if not data:
                await interaction.response.send_message(
                    "This removal request has expired or was already processed.",
                    ephemeral=True,
                )
                return

            if interaction.user.id != data["other_player_id"]:
                await interaction.response.send_message(
                    "Only the other player in this match can respond to this removal request.",
                    ephemeral=True,
                )
                return

            await interaction.response.send_message(
                "You have denied the match removal request.", ephemeral=True
            )

            await interaction.message.edit(
                content=f"Removal of Match #{data['match_id']} was denied by {data['other_player_name']}.",
                embed=None,
                view=None,
            )

            try:
                requester = await interaction.client.fetch_user(data["requester_id"])
                await requester.send(
                    f"{data['other_player_name']} has denied your request to remove Match #{data['match_id']}. "
                    f"If you believe this is an error, please contact an admin."
                )
            except Exception:
                pass

            delete_pending_removal(self.removal_id)

        except Exception as e:
            logger.error(f"Error in PersistentRemovalDenyButton: {e}", exc_info=True)
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(
                        "An error occurred. Please try again or contact an admin.",
                        ephemeral=True,
                    )
                else:
                    await interaction.response.send_message(
                        "An error occurred. Please try again or contact an admin.",
                        ephemeral=True,
                    )
            except Exception:
                pass


class PersistentRemovalConfirmView(discord.ui.View):
    """Confirm / Deny removal view whose buttons survive bot restarts."""

    def __init__(self, removal_id: int):
        super().__init__(timeout=None)
        self.add_item(PersistentRemovalConfirmButton(removal_id))
        self.add_item(PersistentRemovalDenyButton(removal_id))


# ──────────────────────────────────────────────
#  PSO Ranked  —  Confirm / Dispute via web API
# ──────────────────────────────────────────────

async def _pso_call_web_api(endpoint: str, confirmation_id: int, user_id: str, extra: dict | None = None) -> dict:
    """Call the web app's match-report API on behalf of a Discord user."""
    import aiohttp

    from services.local_web import local_web_session

    session, base_url = local_web_session()
    url = f"{base_url}/api/match-report/{endpoint}/{confirmation_id}"
    headers = {"Content-Type": "application/json"}
    try:
        api_key = config.WEB_APP_API_KEY
        headers["X-API-Key"] = api_key
    except AttributeError:
        pass

    body = {"user_id": user_id}
    if extra:
        body.update(extra)

    try:
        async with session:
            async with session.post(url, json=body, headers=headers, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                data = await resp.json()
                data["_status"] = resp.status
                return data
    except Exception as e:
        logger.error(f"PSO web API call failed ({endpoint}/{confirmation_id}): {e}")
        return {"success": False, "error": str(e), "_status": 500}


class PersistentPSOConfirmButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"pso_confirm:(?P<id>\d+)",
):
    def __init__(self, confirmation_id: int):
        super().__init__(
            discord.ui.Button(
                label="Confirm",
                style=discord.ButtonStyle.success,
                custom_id=f"pso_confirm:{confirmation_id}",
            )
        )
        self.confirmation_id = confirmation_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(confirmation_id=int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        try:
            await interaction.response.defer()

            result = await _pso_call_web_api(
                "confirm", self.confirmation_id, str(interaction.user.id),
            )

            if result.get("success"):
                # Disable buttons
                if self.view:
                    for child in self.view.children:
                        child.disabled = True
                    try:
                        await interaction.message.edit(view=self.view)
                    except Exception:
                        pass
                await interaction.followup.send(
                    "Match confirmed! ELO ratings have been updated.", ephemeral=True,
                )
            else:
                error = result.get("error", {})
                msg = error.get("message", str(error)) if isinstance(error, dict) else str(error)
                await interaction.followup.send(f"Could not confirm: {msg}", ephemeral=True)

        except Exception as e:
            logger.error(f"Error in PersistentPSOConfirmButton: {e}", exc_info=True)
            try:
                await interaction.followup.send(
                    "An error occurred. Please try again or dispute on the website.",
                    ephemeral=True,
                )
            except Exception:
                pass


class PersistentPSODisputeButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"pso_dispute:(?P<id>\d+)",
):
    def __init__(self, confirmation_id: int):
        super().__init__(
            discord.ui.Button(
                label="Dispute",
                style=discord.ButtonStyle.danger,
                custom_id=f"pso_dispute:{confirmation_id}",
            )
        )
        self.confirmation_id = confirmation_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(confirmation_id=int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        try:
            await interaction.response.defer()

            result = await _pso_call_web_api(
                "deny", self.confirmation_id, str(interaction.user.id),
                extra={"reason": "Disputed via Discord DM"},
            )

            if result.get("success"):
                # Disable buttons
                if self.view:
                    for child in self.view.children:
                        child.disabled = True
                    try:
                        await interaction.message.edit(view=self.view)
                    except Exception:
                        pass
                await interaction.followup.send(
                    "Match disputed. No rating changes have been made.", ephemeral=True,
                )
            else:
                error = result.get("error", {})
                msg = error.get("message", str(error)) if isinstance(error, dict) else str(error)
                await interaction.followup.send(f"Could not dispute: {msg}", ephemeral=True)

        except Exception as e:
            logger.error(f"Error in PersistentPSODisputeButton: {e}", exc_info=True)
            try:
                await interaction.followup.send(
                    "An error occurred. Please try again or dispute on the website.",
                    ephemeral=True,
                )
            except Exception:
                pass


class PersistentPSOMatchView(discord.ui.View):
    """Confirm / Dispute view for PSO ranked matches (survives bot restarts)."""

    def __init__(self, confirmation_id: int):
        super().__init__(timeout=None)
        self.add_item(PersistentPSOConfirmButton(confirmation_id))
        self.add_item(PersistentPSODisputeButton(confirmation_id))
