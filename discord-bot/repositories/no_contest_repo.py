"""No contest games reported by Play Sorcery Online (match_records.db).

When PSO reports a Summit table as ``no_contest`` the pairing closes with no
winner. Nothing is rated and no match row is written, so before this log the
game left no trace a player or admin could see. One row is kept per pairing
so the website can show it on both players' Match History and admins can
spot players who report no contest and queue again right away to dodge an
opponent.

These rows are never counted as games: ratings, win/loss records, streaks,
the Meta Report, card stats, turn-order balance, decay and new-player game
counts all read the match tables, never this one.

Times are naive server-local ISO strings, like the queue join/wait logs they
are compared with.
"""

import datetime
import logging
import sqlite3

logger = logging.getLogger("discord_bot")

DB_NAME = "match_records.db"

CREATE_TABLE = """
    CREATE TABLE IF NOT EXISTS no_contest_games (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id INTEGER,
        pairing_id INTEGER NOT NULL,
        queue_type TEXT NOT NULL,
        player1_id TEXT NOT NULL,
        player2_id TEXT NOT NULL,
        player1_avatar TEXT,
        player2_avatar TEXT,
        reporter_id TEXT,
        paired_at TEXT,
        reported_at TEXT NOT NULL,
        source TEXT NOT NULL DEFAULT 'pso',
        reason TEXT,
        reason_note TEXT,
        UNIQUE (queue_type, pairing_id)
    )
"""

_CALLBACK_TABLE = "sorcery_online_match_callbacks"


def ensure_table(conn):
    """Create the table; on first creation copy in no contests PSO already reported."""
    existed = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'no_contest_games'"
    ).fetchone()
    conn.execute(CREATE_TABLE)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(no_contest_games)")}
    for col in ("reason", "reason_note"):
        if col not in cols:
            # Tables made before players gave a reason
            conn.execute(f"ALTER TABLE no_contest_games ADD COLUMN {col} TEXT")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_no_contest_p1 ON no_contest_games (player1_id, reported_at)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_no_contest_p2 ON no_contest_games (player2_id, reported_at)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_no_contest_at ON no_contest_games (reported_at)"
    )
    if not existed:
        try:
            _backfill_from_callbacks(conn)
        except sqlite3.Error:
            logger.warning("Could not copy earlier PSO no contest reports", exc_info=True)


def _table_exists(conn, name):
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone() is not None


def _backfill_from_callbacks(conn):
    """Earlier no contests live only in the PSO callback audit log; copy them over.

    The callback row's created_at is SQLite UTC, so it is turned into server
    local time to match the rest of this table.
    """
    if not _table_exists(conn, _CALLBACK_TABLE):
        return
    copied = 0
    if _table_exists(conn, "active_pairings"):
        cols = {r[1] for r in conn.execute("PRAGMA table_info(active_pairings)")}
        avatar_cols = (
            "p.player1_avatar, p.player2_avatar"
            if {"player1_avatar", "player2_avatar"} <= cols else "NULL, NULL"
        )
        cur = conn.execute(
            f"""INSERT OR IGNORE INTO no_contest_games
                   (guild_id, pairing_id, queue_type, player1_id, player2_id,
                    player1_avatar, player2_avatar, reporter_id, paired_at, reported_at, source)
                SELECT c.guild_id, c.pairing_id, c.queue_type,
                       CAST(p.player1_id AS TEXT), CAST(p.player2_id AS TEXT),
                       {avatar_cols},
                       CASE WHEN c.reporter_id IN (p.player1_id, p.player2_id)
                            THEN CAST(c.reporter_id AS TEXT) END,
                       p.created_at, strftime('%Y-%m-%dT%H:%M:%S', c.created_at, 'localtime'), 'pso'
                FROM {_CALLBACK_TABLE} c
                JOIN active_pairings p ON p.pairing_id = c.pairing_id
                WHERE c.outcome = 'no_contest' AND c.queue_type != 'limited'
                ORDER BY c.id"""
        )
        copied += cur.rowcount or 0
    if _table_exists(conn, "limited_active_pairings"):
        cur = conn.execute(
            f"""INSERT OR IGNORE INTO no_contest_games
                   (guild_id, pairing_id, queue_type, player1_id, player2_id,
                    reporter_id, paired_at, reported_at, source)
                SELECT c.guild_id, c.pairing_id, 'limited',
                       CAST(p.player1_id AS TEXT), CAST(p.player2_id AS TEXT),
                       CASE WHEN c.reporter_id IN (p.player1_id, p.player2_id)
                            THEN CAST(c.reporter_id AS TEXT) END,
                       p.created_at, strftime('%Y-%m-%dT%H:%M:%S', c.created_at, 'localtime'), 'pso'
                FROM {_CALLBACK_TABLE} c
                JOIN limited_active_pairings p ON p.pairing_id = c.pairing_id
                WHERE c.outcome = 'no_contest' AND c.queue_type = 'limited'
                ORDER BY c.id"""
        )
        copied += cur.rowcount or 0
    if copied:
        logger.info("Copied %s earlier PSO no contest reports into no_contest_games", copied)


def record_no_contest(pairing, queue_type, reporter_id=None, guild_id=None,
                      source="pso", reported_at=None, reason=None, reason_note=None):
    """Save one no contest game for a pairing. Returns True when a new row was written.

    ``reporter_id`` is kept only when it is one of the two players. A repeat
    report for the same pairing (PSO retries) is ignored.
    """
    p1 = str(pairing["player1_id"])
    p2 = str(pairing["player2_id"])
    reporter = str(reporter_id) if reporter_id not in (None, "") else None
    if reporter not in (p1, p2):
        reporter = None
    reported_at = reported_at or datetime.datetime.now()
    conn = sqlite3.connect(DB_NAME, timeout=10)
    try:
        ensure_table(conn)
        cur = conn.execute(
            """INSERT OR IGNORE INTO no_contest_games
                   (guild_id, pairing_id, queue_type, player1_id, player2_id,
                    player1_avatar, player2_avatar, reporter_id, paired_at, reported_at, source,
                    reason, reason_note)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                guild_id if guild_id is not None else pairing.get("guild_id"),
                int(pairing["pairing_id"]),
                "limited" if queue_type == "limited" else str(queue_type or "ranked"),
                p1, p2,
                pairing.get("player1_avatar"), pairing.get("player2_avatar"),
                reporter,
                pairing.get("created_at"),
                reported_at.isoformat(timespec="seconds"),
                source,
                reason, reason_note,
            ),
        )
        conn.commit()
        return (cur.rowcount or 0) > 0
    finally:
        conn.close()


def games_between(start_iso, end_iso):
    """No contest games reported in [start_iso, end_iso) (server-local ISO), oldest first."""
    conn = sqlite3.connect(DB_NAME, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        if not _table_exists(conn, "no_contest_games"):
            return []
        ensure_table(conn)
        conn.commit()
        rows = conn.execute(
            """SELECT id, pairing_id, queue_type, player1_id, player2_id, reporter_id,
                      paired_at, reported_at, reason, reason_note
               FROM no_contest_games
               WHERE reported_at >= ? AND reported_at < ?
               ORDER BY reported_at, id""",
            (start_iso, end_iso),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# ── winner picked by an admin (website Mod Tools) ─────────────────────
# The website queues a pick in no_contest_awards; the moderation alerts loop
# (every 30 s) records the game through the normal match pipeline and writes
# back the match id. Only then does the game count anywhere.

CREATE_AWARDS_TABLE = """
    CREATE TABLE IF NOT EXISTS no_contest_awards (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        no_contest_id INTEGER NOT NULL,
        winner_id TEXT NOT NULL,
        loser_id TEXT NOT NULL,
        requested_by_id TEXT,
        requested_by_name TEXT,
        status TEXT NOT NULL DEFAULT 'pending',
        match_id INTEGER,
        result TEXT,
        created_at TEXT NOT NULL DEFAULT (datetime('now')),
        done_at TEXT
    )
"""


def ensure_awards_table(conn):
    conn.execute(CREATE_AWARDS_TABLE)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_no_contest_awards_nc ON no_contest_awards (no_contest_id)"
    )


def get_pending_awards(limit=10):
    """Winner picks waiting for the bot, oldest first, each with its no contest game."""
    conn = sqlite3.connect(DB_NAME, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        if not _table_exists(conn, "no_contest_awards") or not _table_exists(conn, "no_contest_games"):
            return []
        rows = conn.execute(
            """SELECT a.id, a.no_contest_id, a.winner_id, a.loser_id,
                      a.requested_by_id, a.requested_by_name,
                      g.guild_id, g.pairing_id, g.queue_type, g.player1_id, g.player2_id,
                      g.player1_avatar, g.player2_avatar, g.paired_at, g.reported_at
               FROM no_contest_awards a
               JOIN no_contest_games g ON g.id = a.no_contest_id
               WHERE a.status = 'pending'
               ORDER BY a.id LIMIT ?""",
            (int(limit),),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def award_already_done(no_contest_id):
    """Match id of an earlier finished pick for this no contest game, if any."""
    conn = sqlite3.connect(DB_NAME, timeout=10)
    try:
        if not _table_exists(conn, "no_contest_awards"):
            return None
        row = conn.execute(
            "SELECT match_id FROM no_contest_awards WHERE no_contest_id = ? AND status = 'done'"
            " ORDER BY id LIMIT 1",
            (int(no_contest_id),),
        ).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def finish_award(award_id, status, result, match_id=None):
    conn = sqlite3.connect(DB_NAME, timeout=10)
    try:
        ensure_awards_table(conn)
        conn.execute(
            "UPDATE no_contest_awards SET status = ?, result = ?, match_id = ?,"
            " done_at = datetime('now') WHERE id = ?",
            (status, result, match_id, int(award_id)),
        )
        conn.commit()
    finally:
        conn.close()
