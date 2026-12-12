"""Read the bot's no contest game log (no_contest_games in match_records.db).

The bot writes one row when Play Sorcery Online reports a Summit table as a
no contest (discord-bot/repositories/no_contest_repo.py). These games are
never rated and never counted as matches anywhere; they are only listed.

All times are naive server-local ISO strings, like the queue logs.
"""

import sqlite3

import webapp_config

_COLUMNS = (
    "id, pairing_id, queue_type, player1_id, player2_id, player1_avatar, "
    "player2_avatar, reporter_id, paired_at, reported_at, source"
)


def _connect():
    conn = sqlite3.connect(str(webapp_config.MATCH_RECORDS_DB_PATH), timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def for_player(player_id, limit=25, offset=0):
    """(rows, total) for one player's no contest games, newest first."""
    pid = str(player_id)
    conn = _connect()
    try:
        total = conn.execute(
            "SELECT COUNT(*) FROM no_contest_games WHERE player1_id = ? OR player2_id = ?",
            (pid, pid),
        ).fetchone()[0]
        rows = conn.execute(
            f"SELECT {_COLUMNS} FROM no_contest_games"
            " WHERE player1_id = ? OR player2_id = ?"
            " ORDER BY reported_at DESC, id DESC LIMIT ? OFFSET ?",
            (pid, pid, int(limit), int(offset)),
        ).fetchall()
    except sqlite3.OperationalError:
        return [], 0  # the bot has not logged one yet
    finally:
        conn.close()
    return [dict(r) for r in rows], total


def since(since_iso="", limit=500):
    """No contest games reported on or after ``since_iso`` ("" = all), newest first, plus the first log time."""
    conn = _connect()
    try:
        rows = conn.execute(
            f"SELECT {_COLUMNS} FROM no_contest_games WHERE reported_at >= ?"
            " ORDER BY reported_at DESC, id DESC LIMIT ?",
            (since_iso, int(limit)),
        ).fetchall()
        first = conn.execute("SELECT MIN(reported_at) FROM no_contest_games").fetchone()[0]
    except sqlite3.OperationalError:
        return [], None
    finally:
        conn.close()
    return [dict(r) for r in rows], first


def queue_joins_after(user_ids, since_iso):
    """{user_id: [join times]} for queue joins and pairings on or after ``since_iso``.

    Read from the bot's queue logs (queue_waits: when each wait began;
    queue_voice_joins: each join) and new pairings, so a player who queued
    again right after a no contest shows up even while still waiting.
    """
    ids = sorted({str(u) for u in user_ids if u})
    out = {u: [] for u in ids}
    if not ids:
        return out
    conn = _connect()
    try:
        for start in range(0, len(ids), 400):
            chunk = ids[start:start + 400]
            marks = ",".join("?" * len(chunk))
            queries = (
                f"SELECT user_id, joined_at FROM queue_waits WHERE user_id IN ({marks}) AND joined_at >= ?",
                f"SELECT user_id, joined_at FROM queue_voice_joins WHERE user_id IN ({marks}) AND joined_at >= ?",
                f"SELECT CAST(player1_id AS TEXT), created_at FROM active_pairings"
                f" WHERE CAST(player1_id AS TEXT) IN ({marks}) AND created_at >= ?",
                f"SELECT CAST(player2_id AS TEXT), created_at FROM active_pairings"
                f" WHERE CAST(player2_id AS TEXT) IN ({marks}) AND created_at >= ?",
            )
            for sql in queries:
                try:
                    for user_id, at in conn.execute(sql, (*chunk, since_iso)):
                        if at:
                            out.setdefault(str(user_id), []).append(at)
                except sqlite3.OperationalError:
                    continue  # that log does not exist yet
    finally:
        conn.close()
    for times in out.values():
        times.sort()
    return out
