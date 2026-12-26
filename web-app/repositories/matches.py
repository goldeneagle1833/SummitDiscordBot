"""Repository for match records database access."""

from utils.match_tables import live_matches
import sqlite3
from pathlib import Path

from webapp_config import MATCH_RECORDS_DB_PATH, ELO_DB_PATH


class MatchRepository:
    """Data access for match_records.db."""

    _columns_ensured = False

    def __init__(self, db_path: Path | str | None = None):
        self._db_path = str(db_path or MATCH_RECORDS_DB_PATH)
        self._elo_db_path = str(ELO_DB_PATH)
        if not MatchRepository._columns_ensured:
            self._ensure_columns()
            MatchRepository._columns_ensured = True

    def _get_connection(self) -> sqlite3.Connection:
        return sqlite3.connect(self._db_path)

    # Postseason bracket games count toward lifetime ELO and a player's overall
    # record, but they are not season games: a bracket played today must not
    # add wins, losses or players to the season standings.
    NON_SEASON_SOURCES = ("Bracket",)
    _NOT_SEASON = " AND (source IS NULL OR source NOT IN ('Bracket')) "

    def _ensure_columns(self):
        """Add source and match_type columns if they don't exist yet."""
        conn = self._get_connection()
        cur = conn.cursor()
        # Check if match_records table exists at all
        cur.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='match_records'"
        )
        if not cur.fetchone():
            conn.close()
            return
        for col, default in [("source", "Discord"), ("match_type", "ranked")]:
            try:
                cur.execute(
                    f"ALTER TABLE match_records ADD COLUMN {col} TEXT DEFAULT '{default}'"
                )
            except sqlite3.OperationalError:
                pass  # Column already exists
            cur.execute(
                f"UPDATE {live_matches(self._db_path)} SET {col} = '{default}' WHERE {col} IS NULL"
            )
        try:
            cur.execute("ALTER TABLE match_records ADD COLUMN voice INTEGER NOT NULL DEFAULT 0")
        except sqlite3.OperationalError:
            pass  # Column already exists
        try:
            cur.execute("ALTER TABLE match_records ADD COLUMN replay_url TEXT")
        except sqlite3.OperationalError:
            pass  # Column already exists
        # Ensure match_records_archive also has match_type column
        cur.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='match_records_archive'"
        )
        if cur.fetchone():
            try:
                cur.execute(
                    "ALTER TABLE match_records_archive ADD COLUMN match_type TEXT DEFAULT 'ranked'"
                )
            except sqlite3.OperationalError:
                pass  # Column already exists
            # Bracket games are filed straight into the archive and tagged so,
            # keeping them out of that season's archived standings. Season games
            # the bot archives leave it NULL.
            try:
                cur.execute("ALTER TABLE match_records_archive ADD COLUMN source TEXT")
            except sqlite3.OperationalError:
                pass  # Column already exists
        conn.commit()
        conn.close()

    def get_available_dates(self) -> list[str]:
        """Get all unique dates that have match data."""
        conn = self._get_connection()
        cur = conn.cursor()
        cur.execute(f"""
            SELECT DISTINCT date(timestamp) as match_date
            FROM {live_matches(self._db_path)}
            WHERE timestamp IS NOT NULL
            ORDER BY match_date DESC
        """)
        dates = [row[0] for row in cur.fetchall()]
        conn.close()
        return dates

    def get_recap(self, kind: str, date: str) -> dict | None:
        """Get the recap the Discord bot posted for a day (or week ending that day)."""
        import json

        conn = self._get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='daily_summaries'"
            )
            if not cur.fetchone():
                return None
            cur.execute(
                "SELECT payload FROM daily_summaries WHERE kind = ? AND date = ?",
                (kind, date),
            )
            row = cur.fetchone()
        finally:
            conn.close()
        return json.loads(row[0]) if row else None

    @staticmethod
    def _event_games_select(cur, table) -> str:
        """Each side's season game count after the match (Glicko-2 rows), NULL when absent."""
        from services.provisional import event_games_select

        return event_games_select(cur, table)

    @staticmethod
    def _shown_change_select(cur, table) -> tuple[str, str, str]:
        """(winner change, loser change, games) SELECT fragments for the Match History page.

        Avatar-mode games rate each side's avatar entry, so they show that
        entry's change and its game count (hidden while that avatar is
        provisional), as the profile does. Other games show the season ladder's.
        """
        from services.provisional import event_games_select

        columns = {row[1] for row in cur.execute(f"PRAGMA table_info({table})").fetchall()}
        games = event_games_select(cur, table)
        if not {"winner_avatar_elo_change", "loser_avatar_elo_change"} <= columns:
            return "winner_elo_change", "loser_elo_change", games
        if {"winner_avatar_games", "loser_avatar_games"} <= columns:
            w_games, l_games = (part.strip() for part in games.split(","))
            games = (
                f"CASE WHEN winner_avatar_elo_change IS NOT NULL THEN winner_avatar_games ELSE {w_games} END, "
                f"CASE WHEN loser_avatar_elo_change IS NOT NULL THEN loser_avatar_games ELSE {l_games} END"
            )
        return (
            "COALESCE(winner_avatar_elo_change, winner_elo_change)",
            "COALESCE(loser_avatar_elo_change, loser_elo_change)",
            games,
        )

    @staticmethod
    def _mask_changes(d: dict, winner_games, loser_games) -> dict:
        """Hide a change made while that side was provisional (see services/provisional.py)."""
        from services.provisional import mask_pair

        return mask_pair(d, winner_games, loser_games)

    def get_matches_by_date(self, date: str) -> list[dict]:
        """Get matches for a specific date."""
        conn = self._get_connection()
        cur = conn.cursor()
        table = live_matches(self._db_path)
        w_change, l_change, games = self._shown_change_select(cur, table)
        cur.execute(
            f"""
            SELECT
                rowid as match_id,
                winner_display_name,
                {w_change},
                losser_display_name,
                {l_change},
                match_time,
                timestamp,
                winner_id,
                losser_id,
                replay_url,
                {games}
            FROM {table}
            WHERE date(timestamp) = ?
            ORDER BY rowid DESC
        """,
            (date,),
        )
        rows = cur.fetchall()
        conn.close()
        return self._rows_to_match_dicts(rows)

    _DATE_RANGE_COLS_NEW = """
                rowid as match_id,
                winner_display_name,
                winner_elo_change,
                losser_display_name,
                loser_elo_change,
                match_time,
                timestamp,
                winner_id,
                losser_id,
                json_deck_data_winner,
                json_deck_data_loser
    """

    _DATE_RANGE_COLS_OLD = """
                rowid as match_id,
                winner_display_name,
                winner_elo_change,
                losser_display_name,
                loser_elo_change,
                match_time,
                timestamp,
                winner_id,
                losser_id,
                json_deck_data
    """

    def _rows_to_match_dicts_with_decks(self, rows, has_new_columns: bool) -> list[dict]:
        """Convert rows that include deck JSON columns to dicts."""
        import json as _json
        results = []
        for row in rows:
            d = {
                "match_id": row[0],
                "winner": row[1] or "Unknown",
                "winner_elo_change": row[2] or 0,
                "loser": row[3] or "Unknown",
                "loser_elo_change": row[4] or 0,
                "match_time": row[5] or 0,
                "timestamp": row[6],
                "winner_id": str(row[7]),
                "loser_id": str(row[8]),
            }
            games = row[11:13] if has_new_columns else row[10:12]
            self._mask_changes(d, *(games if len(games) == 2 else (None, None)))
            if has_new_columns:
                raw_w = row[9]
                raw_l = row[10]
            else:
                # Old schema: single json_deck_data column (no way to know
                # which player it belongs to, so include it as-is for both)
                raw_w = row[9]
                raw_l = row[9]

            for key, raw in [("winner_deck", raw_w), ("loser_deck", raw_l)]:
                if raw and raw != "{}":
                    try:
                        d[key] = _load_deck(raw)
                    except (ValueError, TypeError):
                        d[key] = None
                else:
                    d[key] = None
            results.append(d)
        return results

    def get_matches_by_date_range(self, start_date: str, end_date: str) -> list[dict]:
        """Get matches between two dates (inclusive). Dates should be YYYY-MM-DD.

        Queries both match_records (current season) and match_records_archive
        (previous seasons) to return all historical matches in the range.
        Includes deck JSON data for each player when available.
        """
        conn = self._get_connection()
        cur = conn.cursor()
        results: list[dict] = []

        # --- Current season ---
        for table in ("match_records", "match_records_archive", "season_match_records"):
            games = self._event_games_select(cur, table)
            try:
                cur.execute(
                    f"SELECT {self._DATE_RANGE_COLS_NEW}, {games} FROM {table}"
                    " WHERE date(timestamp) >= ? AND date(timestamp) <= ?"
                    " ORDER BY rowid DESC",
                    (start_date, end_date),
                )
                results.extend(self._rows_to_match_dicts_with_decks(cur.fetchall(), True))
            except sqlite3.OperationalError:
                # New columns don't exist — try old schema
                try:
                    cur.execute(
                        f"SELECT {self._DATE_RANGE_COLS_OLD}, {games} FROM {table}"
                        " WHERE date(timestamp) >= ? AND date(timestamp) <= ?"
                        " ORDER BY rowid DESC",
                        (start_date, end_date),
                    )
                    results.extend(self._rows_to_match_dicts_with_decks(cur.fetchall(), False))
                except sqlite3.OperationalError:
                    pass  # Table doesn't exist

        conn.close()
        results.sort(key=lambda m: m["timestamp"] or "", reverse=True)
        return results

    def get_recent_matches(self, hours: int = 24) -> list[dict]:
        """Get matches from the last N hours."""
        # Validate hours is a positive integer to prevent injection
        if not isinstance(hours, int) or hours < 1:
            hours = 24
        if hours > 8760:  # Cap at 1 year
            hours = 8760

        conn = self._get_connection()
        cur = conn.cursor()
        # Use parameterized query - SQLite datetime modifier needs string concatenation
        # but we've validated hours is a safe integer above
        hours_modifier = f"-{hours} hours"
        table = live_matches(self._db_path)
        w_change, l_change, games = self._shown_change_select(cur, table)
        cur.execute(
            f"""
            SELECT
                rowid as match_id,
                winner_display_name,
                {w_change},
                losser_display_name,
                {l_change},
                match_time,
                timestamp,
                winner_id,
                losser_id,
                replay_url,
                {games}
            FROM {table}
            WHERE timestamp >= datetime('now', ?)
            ORDER BY rowid DESC
        """,
            (hours_modifier,),
        )
        rows = cur.fetchall()
        conn.close()
        return self._rows_to_match_dicts(rows)

    def _rows_to_match_dicts(self, rows) -> list[dict]:
        """Convert database rows to match dictionaries.

        Rows may end with each side's season game count (index 10/11), which
        hides changes made while provisional.
        """
        return [
            self._mask_changes({
                "match_id": row[0],
                "winner": row[1] or "Unknown",
                "winner_elo_change": row[2] or 0,
                "loser": row[3] or "Unknown",
                "loser_elo_change": row[4] or 0,
                "match_time": row[5] or 0,
                "timestamp": row[6],
                "winner_id": str(row[7]),
                "loser_id": str(row[8]),
                "replay_url": row[9] if len(row) > 9 else None,
            }, *(row[10:12] if len(row) > 11 else (None, None)))
            for row in rows
        ]

    def get_wins_count(self, user_id: int | str) -> int:
        """Get number of wins for a user (includes archived matches for lifetime stats). Accepts int or str."""
        conn = self._get_connection()
        cur = conn.cursor()

        # Count from current match_records
        cur.execute(
            f"SELECT COUNT(*) FROM {live_matches(self._db_path)} WHERE winner_id = ?", (user_id,)
        )
        current_count = cur.fetchone()[0]

        # Also count from archive if it exists (for lifetime stats)
        archive_count = 0
        try:
            cur.execute(
                "SELECT COUNT(*) FROM match_records_archive WHERE winner_id = ?",
                (user_id,),
            )
            archive_count = cur.fetchone()[0]
        except Exception:
            pass  # Archive table may not exist

        conn.close()
        return current_count + archive_count

    def get_losses_count(self, user_id: int | str) -> int:
        """Get number of losses for a user (includes archived matches for lifetime stats). Accepts int or str."""
        conn = self._get_connection()
        cur = conn.cursor()

        # Count from current match_records
        cur.execute(
            f"SELECT COUNT(*) FROM {live_matches(self._db_path)} WHERE losser_id = ?", (user_id,)
        )
        current_count = cur.fetchone()[0]

        # Also count from archive if it exists (for lifetime stats)
        archive_count = 0
        try:
            cur.execute(
                "SELECT COUNT(*) FROM match_records_archive WHERE losser_id = ?",
                (user_id,),
            )
            archive_count = cur.fetchone()[0]
        except Exception:
            pass  # Archive table may not exist

        conn.close()
        return current_count + archive_count

    def get_season_wins_count(self, user_id: int, event_start: str) -> int:
        """Get number of wins for a user since the event started."""
        conn = self._get_connection()
        cur = conn.cursor()
        cur.execute(
            f"SELECT COUNT(*) FROM {live_matches(self._db_path)} WHERE winner_id = ? AND timestamp >= ?"
            + self._NOT_SEASON,
            (user_id, event_start),
        )
        count = cur.fetchone()[0]
        conn.close()
        return count

    def get_season_losses_count(self, user_id: int, event_start: str) -> int:
        """Get number of losses for a user since the event started."""
        conn = self._get_connection()
        cur = conn.cursor()
        cur.execute(
            f"SELECT COUNT(*) FROM {live_matches(self._db_path)} WHERE losser_id = ? AND timestamp >= ?"
            + self._NOT_SEASON,
            (user_id, event_start),
        )
        count = cur.fetchone()[0]
        conn.close()
        return count

    def get_season_records(self, event_start: str) -> dict[str, dict[str, int]]:
        """Get every player's win/loss record since the event started."""
        conn = self._get_connection()
        cur = conn.cursor()
        cur.execute(
            f"""
            SELECT user_id, SUM(wins), SUM(losses)
            FROM (
                SELECT winner_id AS user_id, COUNT(*) AS wins, 0 AS losses
                FROM {live_matches(self._db_path)}
                WHERE timestamp >= ? AND winner_id IS NOT NULL {self._NOT_SEASON}
                GROUP BY winner_id
                UNION ALL
                SELECT losser_id AS user_id, 0 AS wins, COUNT(*) AS losses
                FROM {live_matches(self._db_path)}
                WHERE timestamp >= ? AND losser_id IS NOT NULL {self._NOT_SEASON}
                GROUP BY losser_id
            )
            GROUP BY user_id
            """,
            (event_start, event_start),
        )
        records = {
            str(row[0]): {"wins": int(row[1]), "losses": int(row[2])}
            for row in cur.fetchall()
        }
        conn.close()
        return records

    def get_event_archive_records(self, event_id: int) -> dict[str, dict[str, int]]:
        """Every player's win/loss record in an ended event.

        Ending an event moves its matches to match_records_archive, tagged
        with the event id. Returns {} when the table is missing or holds
        nothing for the event.
        """
        conn = self._get_connection()
        try:
            cur = conn.cursor()
            cur.execute("PRAGMA table_info(match_records_archive)")
            columns = {row[1] for row in cur.fetchall()}
            if not {"event_id", "winner_id", "losser_id"} <= columns:
                return {}
            # The bot's archive copy carries no source column, so bracket
            # games can only be left out where one exists
            not_season = self._NOT_SEASON if "source" in columns else ""
            cur.execute(
                f"""
                SELECT user_id, SUM(wins), SUM(losses)
                FROM (
                    SELECT winner_id AS user_id, COUNT(*) AS wins, 0 AS losses
                    FROM match_records_archive
                    WHERE event_id = ? AND winner_id IS NOT NULL {not_season}
                    GROUP BY winner_id
                    UNION ALL
                    SELECT losser_id AS user_id, 0 AS wins, COUNT(*) AS losses
                    FROM match_records_archive
                    WHERE event_id = ? AND losser_id IS NOT NULL {not_season}
                    GROUP BY losser_id
                )
                GROUP BY user_id
                """,
                (event_id, event_id),
            )
            return {
                str(row[0]): {"wins": int(row[1]), "losses": int(row[2])}
                for row in cur.fetchall()
            }
        finally:
            conn.close()

    def get_archive_match_counts(self) -> dict[int, int]:
        """Matches archived per ended event: {event_id: count}."""
        conn = self._get_connection()
        try:
            cur = conn.cursor()
            cur.execute("PRAGMA table_info(match_records_archive)")
            columns = {row[1] for row in cur.fetchall()}
            if not {"event_id", "winner_id"} <= columns:
                return {}
            not_season = self._NOT_SEASON if "source" in columns else ""
            cur.execute(
                f"""
                SELECT event_id, COUNT(*)
                FROM match_records_archive
                WHERE winner_id IS NOT NULL {not_season}
                GROUP BY event_id
                """
            )
            return {row[0]: int(row[1]) for row in cur.fetchall()}
        finally:
            conn.close()

    def count_season_games(self, event_start: str, avatar_only: bool = False) -> int:
        """Ranked games since the event started (bracket and testing games excluded).

        ``avatar_only`` counts only games that carry avatars, i.e. the games
        rated on an Avatar-mode ladder.
        """
        conn = self._get_connection()
        try:
            cur = conn.cursor()
            cur.execute(f"PRAGMA table_info({live_matches(self._db_path)})")
            columns = {row[1] for row in cur.fetchall()}
            if not columns:
                return 0
            if avatar_only and "winner_avatar" not in columns:
                return 0
            filters = " AND winner_avatar IS NOT NULL " if avatar_only else ""
            if "match_type" in columns:
                # Testing-queue games sit in the same table but are not ranked
                filters += " AND (match_type IS NULL OR match_type = 'ranked') "
            cur.execute(
                f"SELECT COUNT(*) FROM {live_matches(self._db_path)} WHERE timestamp >= ? {filters} {self._NOT_SEASON}",
                (event_start,),
            )
            return int(cur.fetchone()[0])
        finally:
            conn.close()

    def get_season_avatar_records(self, event_start: str) -> dict[tuple[str, str], dict[str, int]]:
        """Win/loss per (player, avatar) since the event started (Avatar-mode events).

        Only matches that carry avatars count, i.e. games rated on the avatar ladder.
        """
        conn = self._get_connection()
        try:
            cur = conn.cursor()
            cur.execute(f"PRAGMA table_info({live_matches(self._db_path)})")
            if "winner_avatar" not in {row[1] for row in cur.fetchall()}:
                return {}
            cur.execute(
                f"""
                SELECT user_id, avatar, SUM(wins), SUM(losses)
                FROM (
                    SELECT winner_id AS user_id, winner_avatar AS avatar, 1 AS wins, 0 AS losses
                    FROM {live_matches(self._db_path)}
                    WHERE timestamp >= ? AND winner_avatar IS NOT NULL {self._NOT_SEASON}
                    UNION ALL
                    SELECT losser_id AS user_id, loser_avatar AS avatar, 0 AS wins, 1 AS losses
                    FROM {live_matches(self._db_path)}
                    WHERE timestamp >= ? AND loser_avatar IS NOT NULL {self._NOT_SEASON}
                )
                GROUP BY user_id, avatar
                """,
                (event_start, event_start),
            )
            return {
                (str(row[0]), row[1]): {"wins": int(row[2]), "losses": int(row[3])}
                for row in cur.fetchall()
            }
        finally:
            conn.close()

    VOICE_QUEUE_TYPES = ("ranked", "testing", "limited")

    def get_voice_match_stats(self) -> dict:
        """Voice vs no-voice queue games, per queue type, in the current season.

        Returns season totals per queue plus the same split per day, oldest day first:
        ``{"queues": {"ranked": {"voice", "no_voice"}, "testing": {...}, ...},
           "days": [{"date": "YYYY-MM-DD", "ranked": {...}, "testing": {...}, ...}]}``

        Each queue split also carries ``voice_elo_sum``/``voice_elo_players`` (and the
        ``no_voice_`` pair): the summed pre-match lifetime ELO of the players in those
        games and how many player ratings went into it, so any range or queue mix can
        be averaged. Pre-match is the stored after-rating minus the change; players
        missing either are left out of the average.

        Only matches that came from a queue pairing are counted (pairing_id is set),
        so games recorded before voice tracking started aren't miscounted as no-voice.
        """
        def split():
            return {"voice": 0, "no_voice": 0,
                    "voice_elo_sum": 0, "voice_elo_players": 0,
                    "no_voice_elo_sum": 0, "no_voice_elo_players": 0}

        def empty():
            return {queue: split() for queue in self.VOICE_QUEUE_TYPES}

        totals = empty()
        days = {}
        conn = self._get_connection()
        try:
            cur = conn.cursor()
            cur.execute(f"PRAGMA table_info({live_matches(self._db_path)})")
            columns = {row[1] for row in cur.fetchall()}
            if not {"voice", "pairing_id"} <= columns:
                return {"queues": totals, "days": []}
            rating_cols = {f"{side}_lifetime_elo_{part}"
                           for side in ("winner", "loser") for part in ("after", "change")}
            if rating_cols <= columns:
                winner_pre = ("CASE WHEN winner_lifetime_elo_after IS NOT NULL AND winner_lifetime_elo_change IS NOT NULL"
                              " THEN winner_lifetime_elo_after - winner_lifetime_elo_change END")
                loser_pre = ("CASE WHEN loser_lifetime_elo_after IS NOT NULL AND loser_lifetime_elo_change IS NOT NULL"
                             " THEN loser_lifetime_elo_after - loser_lifetime_elo_change END")
                elo_select = (f"COALESCE(SUM({winner_pre}), 0) + COALESCE(SUM({loser_pre}), 0),"
                              f" COUNT({winner_pre}) + COUNT({loser_pre})")
            else:
                elo_select = "0, 0"
            placeholders = ", ".join("?" for _ in self.VOICE_QUEUE_TYPES)
            cur.execute(
                f"""
                SELECT date(timestamp) AS day, match_type, voice, COUNT(*), {elo_select}
                FROM {live_matches(self._db_path)}
                WHERE pairing_id IS NOT NULL AND match_type IN ({placeholders}) {self._NOT_SEASON}
                GROUP BY day, match_type, voice
                ORDER BY day
                """,
                self.VOICE_QUEUE_TYPES,
            )
            for day, match_type, voice, count, elo_sum, elo_players in cur.fetchall():
                key = "voice" if voice else "no_voice"
                for bucket in (totals[match_type], days.setdefault(day, empty())[match_type]):
                    bucket[key] += int(count)
                    bucket[f"{key}_elo_sum"] += int(elo_sum or 0)
                    bucket[f"{key}_elo_players"] += int(elo_players or 0)
        finally:
            conn.close()
        return {
            "queues": totals,
            "days": [{"date": day, **counts} for day, counts in days.items()],
        }

    def get_season_voice_games(self, event_start: str) -> dict[str, int]:
        """Count each player's ranked games played as voice matches since the event started."""
        conn = self._get_connection()
        cur = conn.cursor()
        cur.execute(f"PRAGMA table_info({live_matches(self._db_path)})")
        if "voice" not in {row[1] for row in cur.fetchall()}:
            conn.close()
            return {}
        cur.execute(
            f"""
            SELECT user_id, COUNT(*)
            FROM (
                SELECT winner_id AS user_id FROM {live_matches(self._db_path)}
                WHERE timestamp >= ? AND voice = 1 AND match_type = 'ranked' {self._NOT_SEASON}
                UNION ALL
                SELECT losser_id AS user_id FROM {live_matches(self._db_path)}
                WHERE timestamp >= ? AND voice = 1 AND match_type = 'ranked' {self._NOT_SEASON}
            )
            WHERE user_id IS NOT NULL
            GROUP BY user_id
            """,
            (event_start, event_start),
        )
        counts = {str(row[0]): int(row[1]) for row in cur.fetchall()}
        conn.close()
        return counts

    def get_season_players(self, event_start: str) -> list[int]:
        """Get all player IDs who have played since the event started."""
        conn = self._get_connection()
        cur = conn.cursor()
        cur.execute(
            f"""
            SELECT DISTINCT user_id FROM (
                SELECT winner_id as user_id FROM {live_matches(self._db_path)}
                 WHERE timestamp >= ? {self._NOT_SEASON}
                UNION
                SELECT losser_id as user_id FROM {live_matches(self._db_path)}
                 WHERE timestamp >= ? {self._NOT_SEASON}
            )
        """,
            (event_start, event_start),
        )
        players = [row[0] for row in cur.fetchall()]
        conn.close()
        return players

    def get_web_season_players(self, event_start: str) -> list[str]:
        """Get all player IDs who have played web (paper) matches since event start."""
        conn = self._get_connection()
        cur = conn.cursor()
        try:
            cur.execute(
                """
                SELECT DISTINCT user_id FROM (
                    SELECT winner_id as user_id FROM match_reports_web WHERE timestamp >= ?
                    UNION
                    SELECT losser_id as user_id FROM match_reports_web WHERE timestamp >= ?
                )
            """,
                (event_start, event_start),
            )
            players = [row[0] for row in cur.fetchall()]
        except sqlite3.OperationalError:
            players = []  # Table doesn't exist yet
        conn.close()
        return players

    _ARCHIVE_ID_OFFSET = 1_000_000_000

    def get_match_by_id(self, match_id: int) -> dict | None:
        """Get a single match by its ID.

        IDs >= 1_000_000_000 are archive rows: subtract the offset to get the
        rowid in match_records_archive.  All other IDs are rowids in
        match_records.
        """
        conn = self._get_connection()
        cur = conn.cursor()
        row = None
        has_new_columns = True

        if match_id >= self._ARCHIVE_ID_OFFSET:
            archive_rowid = match_id - self._ARCHIVE_ID_OFFSET
            try:
                cur.execute(
                    """
                    SELECT
                        winner_id,
                        losser_id,
                        winner_display_name,
                        losser_display_name,
                        timestamp,
                        json_deck_data,
                        json_deck_data_winner,
                        json_deck_data_loser
                    FROM match_records_archive
                    WHERE rowid = ?
                """,
                    (archive_rowid,),
                )
                row = cur.fetchone()
            except sqlite3.OperationalError:
                try:
                    cur.execute(
                        """
                        SELECT
                            winner_id,
                            losser_id,
                            winner_display_name,
                            losser_display_name,
                            timestamp,
                            json_deck_data
                        FROM match_records_archive
                        WHERE rowid = ?
                    """,
                        (archive_rowid,),
                    )
                    row = cur.fetchone()
                    has_new_columns = False
                except sqlite3.OperationalError:
                    row = None
        else:
            try:
                cur.execute(
                    f"""
                    SELECT
                        winner_id,
                        losser_id,
                        winner_display_name,
                        losser_display_name,
                        timestamp,
                        json_deck_data,
                        json_deck_data_winner,
                        json_deck_data_loser
                    FROM {live_matches(self._db_path)}
                    WHERE rowid = ?
                """,
                    (match_id,),
                )
                row = cur.fetchone()
            except sqlite3.OperationalError:
                cur.execute(
                    f"""
                    SELECT
                        winner_id,
                        losser_id,
                        winner_display_name,
                        losser_display_name,
                        timestamp,
                        json_deck_data
                    FROM {live_matches(self._db_path)}
                    WHERE rowid = ?
                """,
                    (match_id,),
                )
                row = cur.fetchone()
                has_new_columns = False

        conn.close()

        if not row:
            return None

        result = {
            "winner_id": str(row[0]),
            "loser_id": str(row[1]),
            "winner_name": row[2],
            "loser_name": row[3],
            "timestamp": row[4],
            "old_json_deck": row[5] if len(row) > 5 else None,
        }

        if has_new_columns and len(row) > 6:
            result["winner_json"] = row[6]
            result["loser_json"] = row[7]

        return result

    def get_match_elo_changes(self, match_id: str) -> tuple[int, int]:
        """Get ELO changes for a match."""
        conn = self._get_connection()
        cur = conn.cursor()
        cur.execute(
            f"SELECT winner_elo_change, loser_elo_change FROM {live_matches(self._db_path)} WHERE rowid = ?",
            (match_id,),
        )
        row = cur.fetchone()
        conn.close()
        return (row[0] if row else 0, row[1] if row else 0)

    def get_matches_with_deck_data(self) -> list[dict]:
        """Get all matches that have deck data for avatar/card analysis.

        Includes both current event matches and archived matches for lifetime stats.
        """
        conn = self._get_connection()
        cur = conn.cursor()
        all_results = []

        # Query current match_records
        try:
            cur.execute(f"""
                SELECT
                    winner_id,
                    winner_display_name,
                    losser_id,
                    losser_display_name,
                    timestamp,
                    winner_elo_change,
                    loser_elo_change,
                    first_player,
                    match_time,
                    json_deck_data_winner,
                    json_deck_data_loser,
                    curiosa_url_winner,
                    curiosa_url_loser,
                    rowid as match_id
                FROM {live_matches(self._db_path)}
                WHERE json_deck_data_winner IS NOT NULL OR json_deck_data_loser IS NOT NULL
                ORDER BY timestamp DESC
            """)
            rows = cur.fetchall()
            for row in rows:
                all_results.append({"row": row, "use_new_columns": True})
        except sqlite3.OperationalError:
            cur.execute(f"""
                SELECT
                    winner_id,
                    winner_display_name,
                    losser_id,
                    losser_display_name,
                    timestamp,
                    winner_elo_change,
                    loser_elo_change,
                    first_player,
                    match_time,
                    json_deck_data,
                    curiosa_url,
                    rowid as match_id
                FROM {live_matches(self._db_path)}
                WHERE json_deck_data IS NOT NULL
                ORDER BY timestamp DESC
            """)
            rows = cur.fetchall()
            for row in rows:
                all_results.append({"row": row, "use_new_columns": False})

        # Also query match_records_archive for lifetime stats
        try:
            cur.execute("""
                SELECT
                    winner_id,
                    winner_display_name,
                    losser_id,
                    losser_display_name,
                    timestamp,
                    winner_elo_change,
                    loser_elo_change,
                    first_player,
                    match_time,
                    json_deck_data_winner,
                    json_deck_data_loser,
                    curiosa_url_winner,
                    curiosa_url_loser,
                    rowid as match_id
                FROM match_records_archive
                WHERE json_deck_data_winner IS NOT NULL OR json_deck_data_loser IS NOT NULL
                ORDER BY timestamp DESC
            """)
            archive_rows = cur.fetchall()
            for row in archive_rows:
                all_results.append({"row": row, "use_new_columns": True})
        except sqlite3.OperationalError:
            # Archive table may not exist or have old schema
            try:
                cur.execute("""
                    SELECT
                        winner_id,
                        winner_display_name,
                        losser_id,
                        losser_display_name,
                        timestamp,
                        winner_elo_change,
                        loser_elo_change,
                        first_player,
                        match_time,
                        json_deck_data,
                        curiosa_url,
                        rowid as match_id
                    FROM match_records_archive
                    WHERE json_deck_data IS NOT NULL
                    ORDER BY timestamp DESC
                """)
                archive_rows = cur.fetchall()
                for row in archive_rows:
                    all_results.append({"row": row, "use_new_columns": False})
            except sqlite3.OperationalError:
                pass  # Archive table doesn't exist yet

        conn.close()
        return all_results

    def get_player_matches(self, player_id: str, limit: int = 100) -> list[dict]:
        """Get matches for a specific player."""
        conn = self._get_connection()
        cur = conn.cursor()

        try:
            cur.execute(
                f"""
                SELECT
                    rowid as match_id,
                    winner_id,
                    winner_display_name,
                    losser_id,
                    losser_display_name,
                    timestamp,
                    winner_elo_change,
                    loser_elo_change,
                    first_player,
                    match_time,
                    json_deck_data_winner,
                    json_deck_data_loser,
                    curiosa_url_winner,
                    curiosa_url_loser
                FROM {live_matches(self._db_path)}
                WHERE winner_id = ? OR losser_id = ?
                ORDER BY timestamp DESC
                LIMIT ?
            """,
                (player_id, player_id, limit),
            )
        except sqlite3.OperationalError:
            cur.execute(
                f"""
                SELECT
                    rowid as match_id,
                    winner_id,
                    winner_display_name,
                    losser_id,
                    losser_display_name,
                    timestamp,
                    winner_elo_change,
                    loser_elo_change,
                    first_player,
                    match_time,
                    json_deck_data,
                    curiosa_url
                FROM {live_matches(self._db_path)}
                WHERE winner_id = ? OR losser_id = ?
                ORDER BY timestamp DESC
                LIMIT ?
            """,
                (player_id, player_id, limit),
            )

        rows = cur.fetchall()
        conn.close()
        return rows

    def get_match_full_details(self, match_id: int) -> dict | None:
        """Get full match details including ELO changes for admin operations.

        ``*_elo_change`` is the event ladder's change, ``*_lifetime_elo_change``
        the lifetime ladder's (None on very old rows), and in Avatar-mode
        events ``*_avatar`` / ``*_avatar_elo_change`` the avatar entries'.
        """
        conn = self._get_connection()
        cur = conn.cursor()
        cur.execute(f"PRAGMA table_info({live_matches(self._db_path)})")
        available = {row[1] for row in cur.fetchall()}
        optional = [
            col for col in (
                "winner_lifetime_elo_change", "loser_lifetime_elo_change",
                "winner_avatar", "loser_avatar",
                "winner_avatar_elo_change", "loser_avatar_elo_change",
            )
            if col in available
        ]
        extra = "".join(f", {col}" for col in optional)
        cur.execute(
            f"""SELECT rowid, winner_id, losser_id, winner_display_name,
                      losser_display_name, winner_elo_change, loser_elo_change, timestamp{extra}
               FROM {live_matches(self._db_path)} WHERE rowid = ?""",
            (match_id,),
        )
        row = cur.fetchone()
        conn.close()
        if not row:
            return None
        details = {
            "match_id": row[0],
            "winner_id": row[1],
            "loser_id": row[2],
            "winner_name": row[3],
            "loser_name": row[4],
            "winner_elo_change": row[5] or 0,
            "loser_elo_change": row[6] or 0,
            "timestamp": row[7],
        }
        details.update({col: None for col in (
            "winner_lifetime_elo_change", "loser_lifetime_elo_change",
            "winner_avatar", "loser_avatar",
            "winner_avatar_elo_change", "loser_avatar_elo_change",
        )})
        details.update(zip(optional, row[8:]))
        return details

    # Tables a site-settled match (a bracket game) can be written to.
    MATCH_TABLES = ("match_records", "match_records_archive", "season_match_records")

    # The bot's match_records_archive schema, for a database the bot has not
    # archived a season into yet.
    _ARCHIVE_SCHEMA = """CREATE TABLE IF NOT EXISTS match_records_archive (
        archive_id INTEGER PRIMARY KEY AUTOINCREMENT,
        event_id INTEGER NOT NULL,
        original_match_id INTEGER,
        reporter_id INTEGER,
        winner_id INTEGER,
        winner_display_name TEXT,
        losser_id INTEGER,
        losser_display_name TEXT,
        did_win BOOLEAN,
        timestamp TEXT,
        first_player TEXT,
        match_time INTEGER,
        curiosa_url TEXT,
        curiosa_url_winner TEXT,
        curiosa_url_loser TEXT,
        match_comment TEXT,
        json_deck_data TEXT,
        json_deck_data_winner TEXT,
        json_deck_data_loser TEXT,
        winner_elo_change INTEGER,
        loser_elo_change INTEGER,
        winner_lifetime_elo_change INTEGER,
        loser_lifetime_elo_change INTEGER,
        archived_at TEXT,
        winner_went_first TEXT,
        loser_went_first TEXT,
        winner_lifetime_elo_after INTEGER,
        loser_lifetime_elo_after INTEGER,
        match_type TEXT DEFAULT 'ranked',
        source TEXT
    )"""

    def _table(self, table: str) -> str:
        if table not in self.MATCH_TABLES:
            raise ValueError(f"Unknown match table {table!r}")
        if table == "match_records":
            # The current match table (season_match_records from Season 9)
            return live_matches(self._db_path)
        return table

    def _columns_of(self, cur, table: str) -> set:
        if table == "match_records_archive":
            cur.execute(self._ARCHIVE_SCHEMA)
            try:
                cur.execute("ALTER TABLE match_records_archive ADD COLUMN source TEXT")
            except sqlite3.OperationalError:
                pass  # Column already exists
        cur.execute(f"PRAGMA table_info({table})")
        return {row[1] for row in cur.fetchall()}

    def insert_match(self, data: dict, table: str = "match_records") -> int:
        """Record a played match and return its row id.

        Used for games the site settles itself - bracket results, which go
        to the archive so they stay out of the running season. Only columns
        the table actually has are written, because these tables have grown
        over time and older databases carry fewer of them.
        """
        table = self._table(table)
        conn = self._get_connection()
        cur = conn.cursor()
        available = self._columns_of(cur, table)

        row = {"did_win": 1, **data}
        columns = [c for c in row if c in available]
        if not columns:
            conn.close()
            raise ValueError(f"{table} has none of the expected columns")

        placeholders = ", ".join("?" for _ in columns)
        cur.execute(
            f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})",
            [row[c] for c in columns],
        )
        row_id = cur.lastrowid
        conn.commit()
        conn.close()
        return row_id

    def update_match_row(self, row_id: int, fields: dict, table: str = "match_records") -> bool:
        """Set columns on one match by row id, skipping any the table lacks."""
        table = self._table(table)
        conn = self._get_connection()
        cur = conn.cursor()
        cur.execute(f"PRAGMA table_info({table})")
        available = {row[1] for row in cur.fetchall()}
        columns = [c for c in fields if c in available]
        if not columns:
            conn.close()
            return False
        cur.execute(
            f"UPDATE {table} SET {', '.join(f'{c} = ?' for c in columns)} WHERE rowid = ?",
            [*(fields[c] for c in columns), row_id],
        )
        changed = cur.rowcount > 0
        conn.commit()
        conn.close()
        return changed

    def delete_match_row(self, row_id: int, table: str = "match_records") -> bool:
        """Remove a match by row id. Bracket rows carry no match_id."""
        table = self._table(table)
        conn = self._get_connection()
        cur = conn.cursor()
        try:
            cur.execute(f"DELETE FROM {table} WHERE rowid = ?", (row_id,))
        except sqlite3.OperationalError:
            conn.close()
            return False  # The table was never created
        deleted = cur.rowcount > 0
        conn.commit()
        conn.close()
        return deleted

    def move_to_archive(self, row_id: int, extra: dict) -> int | None:
        """Move one match_records row into the archive, returning its new id.

        `extra` adds archive-only fields (event_id, archived_at, source). The
        copy and delete share one write transaction, so two workers moving the
        same row at once cannot both copy it: the second finds it gone and
        gets None.
        """
        conn = self._get_connection()
        conn.isolation_level = None
        cur = conn.cursor()
        try:
            archive_columns = self._columns_of(cur, "match_records_archive")
            cur.execute("BEGIN IMMEDIATE")
            cur.execute(f"SELECT * FROM {live_matches(self._db_path)} WHERE rowid = ?", (row_id,))
            found = cur.fetchone()
            if found is None:
                cur.execute("ROLLBACK")
                return None
            names = [d[0] for d in cur.description]
            row = dict(zip(names, found))
            row["original_match_id"] = row.get("match_id")
            row.update(extra)
            columns = [c for c in row if c in archive_columns and c != "archive_id"]
            cur.execute(
                f"INSERT INTO match_records_archive ({', '.join(columns)})"
                f" VALUES ({', '.join('?' for _ in columns)})",
                [row[c] for c in columns],
            )
            new_id = cur.lastrowid
            cur.execute(f"DELETE FROM {live_matches(self._db_path)} WHERE rowid = ?", (row_id,))
            cur.execute("COMMIT")
            return new_id
        except Exception:
            try:
                cur.execute("ROLLBACK")
            except sqlite3.OperationalError:
                pass
            raise
        finally:
            conn.close()

    def delete_match(self, match_id: int) -> bool:
        """Delete a match record by rowid. Returns True if deleted."""
        conn = self._get_connection()
        cur = conn.cursor()
        cur.execute(f"DELETE FROM {live_matches(self._db_path)} WHERE rowid = ?", (match_id,))
        deleted = cur.rowcount > 0
        conn.commit()
        conn.close()
        return deleted

    def rename_player_in_matches(self, user_id: int, new_name: str) -> int:
        """Update a player's display name in all match records. Returns rows updated."""
        conn = self._get_connection()
        cur = conn.cursor()
        cur.execute(
            f"UPDATE {live_matches(self._db_path)} SET winner_display_name = ? WHERE winner_id = ?",
            (new_name, user_id),
        )
        winner_rows = cur.rowcount
        cur.execute(
            f"UPDATE {live_matches(self._db_path)} SET losser_display_name = ? WHERE losser_id = ?",
            (new_name, user_id),
        )
        loser_rows = cur.rowcount
        conn.commit()
        conn.close()
        return winner_rows + loser_rows

    def get_distinct_sources(self) -> list[str]:
        f"""Get all distinct source names from {live_matches(self._db_path)}."""
        conn = self._get_connection()
        cur = conn.cursor()
        cur.execute(
            f"SELECT DISTINCT source FROM {live_matches(self._db_path)} WHERE source IS NOT NULL ORDER BY source"
        )
        sources = [row[0] for row in cur.fetchall()]
        conn.close()
        return sources

    def get_source_win_loss(self, user_id: str, source: str) -> dict:
        """Get win/loss counts for a user from a specific source."""
        conn = self._get_connection()
        cur = conn.cursor()
        cur.execute(
            f"SELECT COUNT(*) FROM {live_matches(self._db_path)} WHERE winner_id = ? AND source = ?",
            (user_id, source),
        )
        wins = cur.fetchone()[0]
        cur.execute(
            f"SELECT COUNT(*) FROM {live_matches(self._db_path)} WHERE losser_id = ? AND source = ?",
            (user_id, source),
        )
        losses = cur.fetchone()[0]
        conn.close()
        return {"wins": wins, "losses": losses}

    def get_player_source_breakdown(self, player_id: str) -> list[dict]:
        """Get win/loss breakdown by source for a player."""
        conn = self._get_connection()
        cur = conn.cursor()
        cur.execute(
            f"""SELECT source,
                      SUM(CASE WHEN winner_id = ? THEN 1 ELSE 0 END) as wins,
                      SUM(CASE WHEN losser_id = ? THEN 1 ELSE 0 END) as losses
               FROM {live_matches(self._db_path)}
               WHERE (winner_id = ? OR losser_id = ?) AND source IS NOT NULL
               GROUP BY source""",
            (player_id, player_id, player_id, player_id),
        )
        rows = cur.fetchall()
        conn.close()
        return [
            {"source": row[0], "wins": row[1], "losses": row[2]}
            for row in rows
        ]

    # --- Web match (match_reports_web) win/loss counting ---

    def get_web_wins_count(self, user_id: str) -> int:
        """Get number of wins for a user from match_reports_web (web-reported matches)."""
        conn = self._get_connection()
        cur = conn.cursor()
        try:
            cur.execute(
                "SELECT COUNT(*) FROM match_reports_web WHERE winner_id = ?", (str(user_id),)
            )
            count = cur.fetchone()[0]
        except sqlite3.OperationalError:
            count = 0  # Table doesn't exist yet
        conn.close()
        return count

    def get_web_losses_count(self, user_id: str) -> int:
        """Get number of losses for a user from match_reports_web (web-reported matches)."""
        conn = self._get_connection()
        cur = conn.cursor()
        try:
            cur.execute(
                "SELECT COUNT(*) FROM match_reports_web WHERE losser_id = ?", (str(user_id),)
            )
            count = cur.fetchone()[0]
        except sqlite3.OperationalError:
            count = 0  # Table doesn't exist yet
        conn.close()
        return count

    # --- Web match (match_reports_web) admin operations ---

    def get_web_match_full_details(self, match_id: str) -> dict | None:
        """Get full details of a web match by match_id (e.g. 'web_42')."""
        conn = self._get_connection()
        cur = conn.cursor()
        try:
            cur.execute(
                """SELECT match_id, winner_id, losser_id, winner_display_name,
                          losser_display_name, winner_elo_change, loser_elo_change, timestamp
                   FROM match_reports_web WHERE match_id = ?""",
                (match_id,),
            )
            row = cur.fetchone()
        except sqlite3.OperationalError:
            row = None
        conn.close()
        if not row:
            return None
        return {
            "match_id": row[0],
            "winner_id": row[1],
            "loser_id": row[2],
            "winner_name": row[3],
            "loser_name": row[4],
            "winner_elo_change": row[5] or 0,
            "loser_elo_change": row[6] or 0,
            "timestamp": row[7],
        }

    def delete_web_match(self, match_id: str) -> bool:
        """Delete a web match record by match_id. Returns True if deleted."""
        conn = self._get_connection()
        cur = conn.cursor()
        try:
            cur.execute("DELETE FROM match_reports_web WHERE match_id = ?", (match_id,))
            deleted = cur.rowcount > 0
            conn.commit()
        except sqlite3.OperationalError:
            deleted = False
        conn.close()
        return deleted

    def rename_player_in_web_matches(self, user_id: str, new_name: str) -> int:
        """Update a player's display name in web match records. Returns rows updated."""
        conn = self._get_connection()
        cur = conn.cursor()
        total = 0
        try:
            cur.execute(
                "UPDATE match_reports_web SET winner_display_name = ? WHERE winner_id = ?",
                (new_name, str(user_id)),
            )
            total += cur.rowcount
            cur.execute(
                "UPDATE match_reports_web SET losser_display_name = ? WHERE losser_id = ?",
                (new_name, str(user_id)),
            )
            total += cur.rowcount
            conn.commit()
        except sqlite3.OperationalError:
            pass  # Table may not exist
        conn.close()
        return total

    def get_source_player_stats(self, source: str) -> list[dict]:
        """Get all players and their win/loss for a given source."""
        conn = self._get_connection()
        cur = conn.cursor()
        cur.execute(
            f"""SELECT player_id, display_name,
                      SUM(wins) as wins, SUM(losses) as losses
               FROM (
                   SELECT winner_id as player_id,
                          winner_display_name as display_name,
                          1 as wins, 0 as losses
                   FROM {live_matches(self._db_path)} WHERE source = ?
                   UNION ALL
                   SELECT losser_id as player_id,
                          losser_display_name as display_name,
                          0 as wins, 1 as losses
                   FROM {live_matches(self._db_path)} WHERE source = ?
               )
               GROUP BY player_id
               ORDER BY wins DESC""",
            (source, source),
        )
        rows = cur.fetchall()
        conn.close()
        return [
            {"user_id": str(row[0]), "display_name": row[1], "wins": row[2], "losses": row[3]}
            for row in rows
        ]

    def get_last_opponent(self, user_id: str) -> str | None:
        """
        Get the last opponent a player faced.

        Checks both match_records and match_reports_web tables.

        Args:
            user_id: User ID to check (supports Discord numeric IDs and google_ prefixed IDs)

        Returns:
            str: Last opponent's user ID, or None if no matches found
        """
        conn = self._get_connection()
        cur = conn.cursor()

        # Query both tables and get the most recent match across both
        # Check match_reports_web first (web-confirmed matches)
        try:
            cur.execute(
                """SELECT
                    CASE
                        WHEN winner_id = ? THEN losser_id
                        ELSE winner_id
                    END as opponent_id,
                    timestamp
                FROM match_reports_web
                WHERE winner_id = ? OR losser_id = ?
                ORDER BY timestamp DESC
                LIMIT 1""",
                (str(user_id), str(user_id), str(user_id))
            )
            web_row = cur.fetchone()
        except sqlite3.OperationalError:
            web_row = None  # Table doesn't exist

        # Check match_records (Discord bot matches)
        cur.execute(
            f"""SELECT
                CASE
                    WHEN winner_id = ? THEN losser_id
                    ELSE winner_id
                END as opponent_id,
                timestamp
            FROM {live_matches(self._db_path)}
            WHERE winner_id = ? OR losser_id = ?
            ORDER BY timestamp DESC
            LIMIT 1""",
            (str(user_id), str(user_id), str(user_id))
        )
        discord_row = cur.fetchone()

        conn.close()

        # Compare timestamps and return the most recent opponent
        if web_row and discord_row:
            # Compare timestamps (both are ISO format strings, lexicographically comparable)
            if web_row[1] > discord_row[1]:
                return str(web_row[0]) if web_row[0] else None
            else:
                return str(discord_row[0]) if discord_row[0] else None
        elif web_row:
            return str(web_row[0]) if web_row[0] else None
        elif discord_row:
            return str(discord_row[0]) if discord_row[0] else None
        else:
            return None

    # --- Rumble matches ---

    def get_rumble_standings(self) -> list[dict]:
        """Get player win/loss records for rumble matches."""
        conn = self._get_connection()
        cur = conn.cursor()
        try:
            cur.execute("""
                SELECT player_id, display_name,
                       SUM(wins) as wins, SUM(losses) as losses
                FROM (
                    SELECT winner_id as player_id,
                           winner_display_name as display_name,
                           1 as wins, 0 as losses
                    FROM rumble_match_records
                    UNION ALL
                    SELECT losser_id as player_id,
                           losser_display_name as display_name,
                           0 as wins, 1 as losses
                    FROM rumble_match_records
                )
                GROUP BY player_id
                ORDER BY wins DESC, losses ASC
            """)
            rows = cur.fetchall()
        except sqlite3.OperationalError:
            rows = []
        conn.close()
        return [
            {"user_id": str(row[0]), "display_name": row[1], "wins": row[2], "losses": row[3]}
            for row in rows
        ]

    def get_rumble_matches(self, limit: int = 50) -> list[dict]:
        """Get recent rumble match history."""
        if not isinstance(limit, int) or limit < 1:
            limit = 50
        if limit > 200:
            limit = 200
        conn = self._get_connection()
        cur = conn.cursor()
        try:
            cur.execute("""
                SELECT
                    rowid as match_id,
                    winner_display_name,
                    losser_display_name,
                    match_time,
                    timestamp,
                    winner_id,
                    losser_id
                FROM rumble_match_records
                ORDER BY rowid DESC
                LIMIT ?
            """, (limit,))
            rows = cur.fetchall()
        except sqlite3.OperationalError:
            rows = []
        conn.close()
        return [
            {
                "match_id": row[0],
                "winner": row[1] or "Unknown",
                "loser": row[2] or "Unknown",
                "match_time": row[3] or 0,
                "timestamp": row[4],
                "winner_id": str(row[5]),
                "loser_id": str(row[6]),
            }
            for row in rows
        ]

    def update_rumble_player(self, user_id: str, display_name: str | None = None,
                              wins: int | None = None, losses: int | None = None) -> bool:
        """Update a rumble player's display name and/or win/loss counts.

        Display name is updated across all match records for this player.
        Wins/losses are adjusted by adding or removing records as needed.
        """
        conn = self._get_connection()
        cur = conn.cursor()
        try:
            # Update display name across all records for this player
            if display_name is not None:
                cur.execute(
                    "UPDATE rumble_match_records SET winner_display_name = ? WHERE winner_id = ?",
                    (display_name, user_id),
                )
                cur.execute(
                    "UPDATE rumble_match_records SET losser_display_name = ? WHERE losser_id = ?",
                    (display_name, user_id),
                )

            # Adjust wins if specified
            if wins is not None:
                cur.execute(
                    "SELECT COUNT(*) FROM rumble_match_records WHERE winner_id = ?", (user_id,)
                )
                current_wins = cur.fetchone()[0]
                delta = wins - current_wins
                name = display_name or "Unknown"
                if delta > 0:
                    for _ in range(delta):
                        cur.execute(
                            "INSERT INTO rumble_match_records "
                            "(reporter_id, winner_id, winner_display_name, losser_id, losser_display_name, "
                            "did_win, timestamp, first_player, match_time, curiosa_url_winner, curiosa_url_loser, "
                            "match_comment, json_deck_data_winner, json_deck_data_loser, winner_went_first, loser_went_first) "
                            "VALUES (?, ?, ?, 0, 'Admin Adjustment', 1, datetime('now'), '', 0, '', '', "
                            "'Admin adjustment', '{}', '{}', '', '')",
                            (user_id, user_id, name),
                        )
                elif delta < 0:
                    cur.execute(
                        "SELECT match_id FROM rumble_match_records WHERE winner_id = ? "
                        "ORDER BY match_id DESC LIMIT ?",
                        (user_id, abs(delta)),
                    )
                    ids = [r[0] for r in cur.fetchall()]
                    if ids:
                        placeholders = ",".join("?" * len(ids))
                        cur.execute(
                            f"DELETE FROM rumble_match_records WHERE match_id IN ({placeholders})",
                            ids,
                        )

            # Adjust losses if specified
            if losses is not None:
                cur.execute(
                    "SELECT COUNT(*) FROM rumble_match_records WHERE losser_id = ?", (user_id,)
                )
                current_losses = cur.fetchone()[0]
                delta = losses - current_losses
                name = display_name or "Unknown"
                if delta > 0:
                    for _ in range(delta):
                        cur.execute(
                            "INSERT INTO rumble_match_records "
                            "(reporter_id, winner_id, winner_display_name, losser_id, losser_display_name, "
                            "did_win, timestamp, first_player, match_time, curiosa_url_winner, curiosa_url_loser, "
                            "match_comment, json_deck_data_winner, json_deck_data_loser, winner_went_first, loser_went_first) "
                            "VALUES (0, 0, 'Admin Adjustment', ?, ?, 1, datetime('now'), '', 0, '', '', "
                            "'Admin adjustment', '{}', '{}', '', '')",
                            (user_id, name),
                        )
                elif delta < 0:
                    cur.execute(
                        "SELECT match_id FROM rumble_match_records WHERE losser_id = ? "
                        "ORDER BY match_id DESC LIMIT ?",
                        (user_id, abs(delta)),
                    )
                    ids = [r[0] for r in cur.fetchall()]
                    if ids:
                        placeholders = ",".join("?" * len(ids))
                        cur.execute(
                            f"DELETE FROM rumble_match_records WHERE match_id IN ({placeholders})",
                            ids,
                        )

            conn.commit()
            return True
        except sqlite3.OperationalError:
            return False
        finally:
            conn.close()

    def delete_rumble_player(self, user_id: str) -> bool:
        """Delete all rumble match records for a player (both wins and losses)."""
        conn = self._get_connection()
        cur = conn.cursor()
        try:
            cur.execute(
                "DELETE FROM rumble_match_records WHERE winner_id = ? OR losser_id = ?",
                (user_id, user_id),
            )
            deleted = cur.rowcount > 0
            conn.commit()
            return deleted
        except sqlite3.OperationalError:
            return False
        finally:
            conn.close()

    # --- Limited Arena (limited_match_records, limited_arena_runs, limited_elo) ---

    def get_limited_matches_for_player(self, player_id: str, limit: int = 20) -> list[dict]:
        """Get limited match history for a player."""
        conn = self._get_connection()
        cur = conn.cursor()
        try:
            cur.execute(
                """
                SELECT
                    match_id,
                    winner_id,
                    winner_display_name,
                    loser_id,
                    loser_display_name,
                    timestamp,
                    winner_elo_change,
                    loser_elo_change,
                    match_time,
                    winner_run_id,
                    loser_run_id
                FROM limited_match_records
                WHERE winner_id = ? OR loser_id = ?
                ORDER BY timestamp DESC
                LIMIT ?
                """,
                (player_id, player_id, limit),
            )
            rows = cur.fetchall()
        except sqlite3.OperationalError:
            rows = []  # Table doesn't exist yet
        conn.close()
        return [
            {
                "match_id": row[0],
                "winner_id": str(row[1]),
                "winner_name": row[2] or "Unknown",
                "loser_id": str(row[3]),
                "loser_name": row[4] or "Unknown",
                "timestamp": row[5],
                "winner_elo_change": row[6] or 0,
                "loser_elo_change": row[7] or 0,
                "match_time": row[8] or 0,
                "winner_run_id": row[9],
                "loser_run_id": row[10],
            }
            for row in rows
        ]

    def get_limited_arena_runs(self, player_id: str) -> list[dict]:
        """Get all arena runs for a player, newest first."""
        conn = self._get_connection()
        cur = conn.cursor()
        try:
            cur.execute(
                """
                SELECT
                    run_id,
                    wins,
                    losses,
                    deck_url,
                    status,
                    starting_elo,
                    created_at,
                    completed_at
                FROM limited_arena_runs
                WHERE user_id = ?
                ORDER BY created_at DESC
                """,
                (player_id,),
            )
            rows = cur.fetchall()
        except sqlite3.OperationalError:
            rows = []  # Table doesn't exist yet
        conn.close()
        return [
            {
                "run_id": row[0],
                "wins": row[1],
                "losses": row[2],
                "deck_url": row[3],
                "status": row[4],
                "starting_elo": row[5],
                "created_at": row[6],
                "completed_at": row[7],
            }
            for row in rows
        ]

    def get_limited_elo(self, player_id: str) -> int:
        """Get limited ELO for a player. Returns 1500 if not found."""
        conn = sqlite3.connect(str(self._elo_db_path))
        cur = conn.cursor()
        try:
            cur.execute(
                "SELECT elo FROM limited_elo WHERE user_id = ?",
                (player_id,),
            )
            row = cur.fetchone()
        except sqlite3.OperationalError:
            row = None  # Table doesn't exist yet
        conn.close()
        return row[0] if row else 1500


def _load_deck(text):
    """json.loads for a game's deck column, stubs filled in from decks.db.

    Imported here, not at the top: importing the services package from a
    repository module would be circular.
    """
    from services import deck_store
    return deck_store.loads(text)
