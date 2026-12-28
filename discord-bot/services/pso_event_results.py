"""Results of Play Sorcery Online event tables, recorded as Limited Elo games.

PSO creates event tables itself, so they have no Summit pairing. PSO reports
them to /api/report-external-match with a ``pairing_id`` starting
``pso-event-``; the website hands them here.

Each one is recorded the same way as ``!admin_limited_elo_report`` (the
Draft Sorcery command): season and lifetime Limited Elo move, a Limited match
record is saved, and no league (arena) run is touched. A repeat of the same
pairing id answers with the match it already created.
"""

import asyncio
import datetime
import logging
import sqlite3

from services.limited_service import limited_elo_only_report

logger = logging.getLogger("discord_bot")

EVENT_PAIRING_PREFIX = "pso-event-"
MATCH_RECORDS_DB = "match_records.db"
EVENT_TABLE = "pso_event_results"

_event_lock = asyncio.Lock()


def is_event_pairing(pairing_id) -> bool:
    return isinstance(pairing_id, str) and pairing_id.startswith(EVENT_PAIRING_PREFIX)


def _connect():
    return sqlite3.connect(MATCH_RECORDS_DB, timeout=10)


def ensure_event_table():
    conn = _connect()
    try:
        conn.execute(f"""
            CREATE TABLE IF NOT EXISTS {EVENT_TABLE} (
                pairing_id TEXT PRIMARY KEY,
                match_id INTEGER,
                winner_id INTEGER NOT NULL,
                loser_id INTEGER NOT NULL,
                replay_url TEXT,
                created_at TEXT NOT NULL
            )
        """)
        conn.commit()
    finally:
        conn.close()


def get_event_result(pairing_id: str) -> dict | None:
    """The recorded result for this event pairing, or None."""
    ensure_event_table()
    conn = _connect()
    try:
        row = conn.execute(
            f"SELECT pairing_id, match_id, winner_id, loser_id FROM {EVENT_TABLE} WHERE pairing_id = ?",
            (pairing_id,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return {"pairing_id": row[0], "match_id": row[1], "winner_id": row[2], "loser_id": row[3]}


def _claim(pairing_id, winner_id, loser_id, replay_url) -> bool:
    """Reserve the pairing id before recording. False if it is already taken."""
    ensure_event_table()
    conn = _connect()
    try:
        conn.execute(
            f"""INSERT INTO {EVENT_TABLE} (pairing_id, match_id, winner_id, loser_id, replay_url, created_at)
                VALUES (?, NULL, ?, ?, ?, ?)""",
            (pairing_id, winner_id, loser_id, replay_url or None, datetime.datetime.now().isoformat()),
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        conn.close()


def _set_match(pairing_id, match_id):
    conn = _connect()
    try:
        conn.execute(f"UPDATE {EVENT_TABLE} SET match_id = ? WHERE pairing_id = ?", (match_id, pairing_id))
        conn.commit()
    finally:
        conn.close()


def _release(pairing_id):
    conn = _connect()
    try:
        conn.execute(f"DELETE FROM {EVENT_TABLE} WHERE pairing_id = ? AND match_id IS NULL", (pairing_id,))
        conn.commit()
    finally:
        conn.close()


def _duplicate(existing: dict) -> dict:
    return {
        "recorded": False,
        "duplicate": True,
        "match_id": existing["match_id"],
        "winner_id": str(existing["winner_id"]),
        "loser_id": str(existing["loser_id"]),
    }


async def _display_name(bot, user_id: int, given: str | None) -> str:
    if given:
        return given[:100]
    if bot is not None:
        try:
            user = await bot.fetch_user(user_id)
            return user.global_name or user.display_name
        except Exception:
            pass
    return str(user_id)


async def record_event_result(
    bot,
    *,
    pairing_id: str,
    winner_id,
    loser_id,
    winner_name: str | None = None,
    loser_name: str | None = None,
    winner_deck_url: str | None = None,
    loser_deck_url: str | None = None,
    winner_went_first: bool | None = None,
    match_time: int = 0,
    replay_url: str | None = None,
) -> dict:
    """Record one PSO event game as a Limited Elo game (no league run)."""
    if not is_event_pairing(pairing_id):
        raise ValueError(f"pairing_id must start with {EVENT_PAIRING_PREFIX}")
    winner_id = int(winner_id)
    loser_id = int(loser_id)
    if winner_id == loser_id:
        raise ValueError("winner_id and loser_id must be different")

    async with _event_lock:
        existing = get_event_result(pairing_id)
        if existing is not None and existing["match_id"] is not None:
            return _duplicate(existing)
        if existing is not None:
            # A claim with no match: an earlier try failed part-way. Start over.
            _release(pairing_id)
        if not _claim(pairing_id, winner_id, loser_id, replay_url):
            return _duplicate(get_event_result(pairing_id))

        try:
            winner_global = await _display_name(bot, winner_id, winner_name)
            loser_global = await _display_name(bot, loser_id, loser_name)
            # Same values as a Discord Limited report with the winner reporting
            if winner_went_first is None:
                first_player, w_first, l_first = "unknown", "unknown", "unknown"
            else:
                first_player = "y" if winner_went_first else "n"
                w_first = "y" if winner_went_first else "n"
                l_first = "n" if winner_went_first else "y"
            match_id, winner_elo, loser_elo = limited_elo_only_report(
                reporter_id=0,
                winner_id=winner_id,
                winner_display_name=winner_global,
                loser_id=loser_id,
                loser_display_name=loser_global,
                first_player=first_player,
                match_time=int(match_time or 0),
                curiosa_url_winner=winner_deck_url or "",
                curiosa_url_loser=loser_deck_url or "",
                match_comment=f"Play Sorcery Online event game ({pairing_id})",
                winner_went_first=w_first,
                loser_went_first=l_first,
            )
        except Exception:
            _release(pairing_id)
            raise
        _set_match(pairing_id, match_id)

    logger.info(
        "PSO event result %s recorded as Limited match #%s: %s beat %s",
        pairing_id, match_id, winner_id, loser_id,
    )
    _refresh_limited_leaderboard(bot)
    return {
        "recorded": True,
        "duplicate": False,
        "match_id": match_id,
        "winner_id": str(winner_id),
        "loser_id": str(loser_id),
        "winner_limited_elo": winner_elo,
        "loser_limited_elo": loser_elo,
    }


_background_tasks: set = set()


def _refresh_limited_leaderboard(bot):
    """Update the Discord Limited leaderboard, as the admin command does."""
    cog = bot.get_cog("LFGCog") if bot is not None else None
    refresh = getattr(cog, "update_limited_leaderboard", None)
    if refresh is None:
        return

    async def _run():
        try:
            await refresh()
        except Exception as exc:  # noqa: BLE001 - the game is saved either way
            logger.warning("Limited leaderboard refresh after PSO event result failed: %s", exc)

    task = asyncio.create_task(_run())
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
