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


def _columns(conn):
    """Columns to read; reason columns only once the bot has added them."""
    try:
        have = {r[1] for r in conn.execute("PRAGMA table_info(no_contest_games)")}
    except sqlite3.Error:
        have = set()
    extra = ", ".join(
        col if col in have else f"NULL AS {col}" for col in ("reason", "reason_note")
    )
    return f"{_COLUMNS}, {extra}"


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
            f"SELECT {_columns(conn)} FROM no_contest_games"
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
            f"SELECT {_columns(conn)} FROM no_contest_games WHERE reported_at >= ?"
            " ORDER BY reported_at DESC, id DESC LIMIT ?",
            (since_iso, int(limit)),
        ).fetchall()
        first = conn.execute("SELECT MIN(reported_at) FROM no_contest_games").fetchone()[0]
    except sqlite3.OperationalError:
        return [], None
    finally:
        conn.close()
    return [dict(r) for r in rows], first


def replay_links(pairing_ids):
    """{pairing_id: Play Sorcery Online replay link} saved on queue pairings.

    PSO sends the link when the table opens, so a no contest game often has
    one. Limited pairings keep no replay link.
    """
    ids = sorted({int(i) for i in pairing_ids if i is not None})
    out = {}
    if not ids:
        return out
    conn = _connect()
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(active_pairings)")}
        if "replay_url" not in cols:
            return out
        for start in range(0, len(ids), 400):
            chunk = ids[start:start + 400]
            marks = ",".join("?" * len(chunk))
            for pid, url in conn.execute(
                f"SELECT pairing_id, replay_url FROM active_pairings"
                f" WHERE pairing_id IN ({marks}) AND replay_url IS NOT NULL AND replay_url != ''",
                chunk,
            ):
                out[int(pid)] = url
    except sqlite3.OperationalError:
        return {}
    finally:
        conn.close()
    return out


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


# ── winner picked by an admin ─────────────────────────────────────────
# Same table the bot reads (discord-bot/repositories/no_contest_repo.py):
# the website queues a pick, the bot records the game within ~30 seconds
# and writes back the match id or the reason it could not.

_AWARDS_TABLE = """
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


def get_game(no_contest_id):
    conn = _connect()
    try:
        row = conn.execute(
            f"SELECT {_columns(conn)} FROM no_contest_games WHERE id = ?", (int(no_contest_id),)
        ).fetchone()
    except sqlite3.OperationalError:
        return None
    finally:
        conn.close()
    return dict(row) if row else None


def request_award(no_contest_id, winner_id, loser_id, by_id, by_name):
    """Queue a winner pick. Returns (award, created).

    A game that already has a pick waiting or recorded keeps it (created is
    False). A pick that failed can be tried again.
    """
    conn = _connect()
    try:
        conn.execute(_AWARDS_TABLE)
        row = conn.execute(
            "SELECT * FROM no_contest_awards WHERE no_contest_id = ? AND status IN ('pending', 'done')"
            " ORDER BY id LIMIT 1",
            (int(no_contest_id),),
        ).fetchone()
        if row:
            return dict(row), False
        cur = conn.execute(
            "INSERT INTO no_contest_awards"
            " (no_contest_id, winner_id, loser_id, requested_by_id, requested_by_name)"
            " VALUES (?, ?, ?, ?, ?)",
            (int(no_contest_id), str(winner_id), str(loser_id), str(by_id), by_name),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM no_contest_awards WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row), True
    finally:
        conn.close()


def awards_for(no_contest_ids):
    """{no_contest_id: latest pick} for these games (done or pending wins over an older error)."""
    ids = sorted({int(i) for i in no_contest_ids})
    out = {}
    if not ids:
        return out
    conn = _connect()
    try:
        for start in range(0, len(ids), 400):
            chunk = ids[start:start + 400]
            marks = ",".join("?" * len(chunk))
            try:
                rows = conn.execute(
                    "SELECT id, no_contest_id, winner_id, loser_id, requested_by_name, status,"
                    f" match_id, result, created_at, done_at FROM no_contest_awards"
                    f" WHERE no_contest_id IN ({marks}) ORDER BY id",
                    chunk,
                ).fetchall()
            except sqlite3.OperationalError:
                return {}  # nobody has picked a winner yet
            for r in rows:
                r = dict(r)
                prev = out.get(r["no_contest_id"])
                if prev and prev["status"] in ("done", "pending") and r["status"] == "error":
                    continue
                out[r["no_contest_id"]] = r
    finally:
        conn.close()
    return out


def recent_names(user_ids):
    """{user_id: name} from the bot's match cards and the live match table.

    For players with no ladder standing or profile name yet (new players,
    Casual/Unranked only), so lists don't show "Unknown player". Newest wins.
    """
    from utils.match_tables import live_matches

    ids = sorted({str(u) for u in user_ids if u})
    out = {}
    if not ids:
        return out
    conn = _connect()
    try:
        for start in range(0, len(ids), 400):
            chunk = ids[start:start + 400]
            marks = ",".join("?" * len(chunk))
            queries = []
            try:
                table = live_matches(str(webapp_config.MATCH_RECORDS_DB_PATH))
                queries += [
                    f"SELECT CAST(winner_id AS TEXT), winner_display_name FROM {table}"
                    f" WHERE CAST(winner_id AS TEXT) IN ({marks}) ORDER BY timestamp",
                    f"SELECT CAST(losser_id AS TEXT), losser_display_name FROM {table}"
                    f" WHERE CAST(losser_id AS TEXT) IN ({marks}) ORDER BY timestamp",
                ]
            except Exception:
                pass
            queries += [
                f"SELECT CAST(player1_id AS TEXT), player1_global FROM active_match_cards"
                f" WHERE CAST(player1_id AS TEXT) IN ({marks}) ORDER BY id",
                f"SELECT CAST(player2_id AS TEXT), player2_global FROM active_match_cards"
                f" WHERE CAST(player2_id AS TEXT) IN ({marks}) ORDER BY id",
            ]
            for sql in queries:
                try:
                    for uid, name in conn.execute(sql, chunk):
                        if name and str(name).strip() and str(name) != uid:
                            out[uid] = name  # later rows (newer) overwrite
                except sqlite3.OperationalError:
                    continue  # that table does not exist here
    finally:
        conn.close()
    return out
