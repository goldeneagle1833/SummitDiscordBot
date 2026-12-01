"""Service for admin operations on players and matches."""

from utils.match_tables import live_matches
import datetime
import logging
import sqlite3

from repositories.elo import EloRepository
from services import glicko2_season
from repositories.matches import MatchRepository
from webapp_config import ELO_DB_PATH, MATCH_RECORDS_DB_PATH, RUMBLE_DB_PATH

logger = logging.getLogger(__name__)


class AdminService:
    """Business logic for admin operations."""

    def __init__(
        self,
        elo_repo: EloRepository | None = None,
        match_repo: MatchRepository | None = None,
    ):
        self._elo_repo = elo_repo or EloRepository()
        self._match_repo = match_repo or MatchRepository()

    def remove_player(self, user_id: str) -> dict:
        """Remove a player from both overall_standings and paper_standings.

        Match records are preserved for historical accuracy.
        """
        # Try bot standings first
        bot_elo = self._elo_repo.get_user_elo(user_id)
        paper_elo = self._elo_repo.get_user_paper_elo(str(user_id))

        if bot_elo is None and paper_elo is None:
            return {"success": False, "error": "Player not found in any standings"}

        removed_from = []
        if bot_elo is not None:
            if self._elo_repo.delete_player(user_id):
                removed_from.append(f"online (ELO {bot_elo})")
        if paper_elo is not None:
            if self._elo_repo.delete_paper_player(str(user_id)):
                removed_from.append(f"paper (ELO {paper_elo})")

        if removed_from:
            logger.info(f"Admin removed player {user_id} from: {', '.join(removed_from)}")
            return {"success": True, "message": f"Player removed from {', '.join(removed_from)}"}
        return {"success": False, "error": "Failed to remove player"}

    def remove_match(self, match_id: str) -> dict:
        """Delete a match and reverse ELO changes. Handles both bot and web matches."""
        is_web = str(match_id).startswith("web_")

        if is_web:
            return self._remove_web_match(match_id)
        else:
            return self._remove_bot_match(match_id)

    def _remove_bot_match(self, match_id: str) -> dict:
        f"""Remove a bot match (from {live_matches()}) and reverse ELO in overall_standings."""
        try:
            numeric_id = int(match_id)
        except (ValueError, TypeError):
            return {"success": False, "error": f"Invalid bot match ID: {match_id}"}

        match = self._match_repo.get_match_full_details(numeric_id)
        if not match:
            return {"success": False, "error": f"Match #{match_id} not found in bot records"}

        winner_id = match["winner_id"]
        loser_id = match["loser_id"]
        winner_elo_change = match["winner_elo_change"]
        loser_elo_change = match["loser_elo_change"]

        active_event = self._elo_repo.get_active_event()
        match_season = self._match_season(numeric_id)
        glicko_row = match_season[1] == glicko2_season.GLICKO2
        if glicko_row and (not active_event or match_season[0] != active_event["event_id"]):
            # Ended Glicko-2 seasons keep their matches in match_records for good
            return {"success": False, "error": f"Match #{match_id} is from an ended season and can't be removed"}

        # Undo every ladder by its own change: lifetime by the lifetime change
        # (very old rows only stored the event change), event by the event
        # change, and in Avatar-mode events the two avatar entries.
        avatar_event_id = (
            active_event["event_id"]
            if active_event and active_event.get("elo_mode") == "avatar"
            else None
        )

        def _lifetime(side):
            value = match.get(f"{side}_lifetime_elo_change")
            return match[f"{side}_elo_change"] if value is None else value

        try:
            self._elo_repo.reverse_match_elo(
                [
                    {
                        "user_id": winner_id,
                        "lifetime": _lifetime("winner"),
                        "event": winner_elo_change,
                        "avatar": match.get("winner_avatar"),
                        "avatar_change": match.get("winner_avatar_elo_change"),
                    },
                    {
                        "user_id": loser_id,
                        "lifetime": _lifetime("loser"),
                        "event": loser_elo_change,
                        "avatar": match.get("loser_avatar"),
                        "avatar_change": match.get("loser_avatar_elo_change"),
                    },
                ],
                avatar_event_id=avatar_event_id,
            )
        except Exception as e:
            logger.warning(f"Could not reverse ELO for match #{match_id}: {e}")

        deleted = self._match_repo.delete_match(numeric_id)
        if deleted:
            # A Glicko-2 result can't be subtracted: replay the Glicko-2 season
            # and lifetime ladders without it
            self._rebuild_glicko2_season(active_event)
        if deleted:
            logger.info(
                f"Admin removed bot match #{match_id}: "
                f"winner={winner_id} (ELO {int(winner_elo_change):+d} reversed), "
                f"loser={loser_id} (ELO {int(loser_elo_change):+d} reversed)"
            )
            return {
                "success": True,
                "message": f"Bot match #{match_id} deleted and ELO reversed",
                "winner_id": str(winner_id),
                "loser_id": str(loser_id),
                "winner_elo_reversed": winner_elo_change,
                "loser_elo_reversed": loser_elo_change,
            }
        return {"success": False, "error": "Failed to delete match record"}

    def _match_season(self, numeric_id: int) -> tuple:
        """(event_id, rating_system) of a bot match; (None, None) before those columns."""
        conn = self._match_repo._get_connection()
        try:
            glicko2_season.ensure_match_schema(conn)
            row = conn.execute(
                f"SELECT event_id, rating_system FROM {live_matches()} WHERE rowid = ?", (numeric_id,)
            ).fetchone()
            return tuple(row) if row else (None, None)
        finally:
            conn.close()

    def _rebuild_glicko2_season(self, active_event) -> dict:
        """Replay what Glicko-2 rates after a fix (same as the bot's): the running
        Glicko-2 season and, once lifetime is Glicko-2, the lifetime ladder."""
        elo_conn = self._elo_repo._get_connection()
        match_conn = self._match_repo._get_connection()
        try:
            result = glicko2_season.rebuild_after_fix(elo_conn, match_conn, active_event)
            elo_conn.commit()
            match_conn.commit()
            return result
        except Exception:
            elo_conn.rollback()
            match_conn.rollback()
            raise
        finally:
            elo_conn.close()
            match_conn.close()

    def _remove_web_match(self, match_id: str) -> dict:
        """Remove a website-only match (match_reports_web).

        These records carry no live rating any more (Paper ELO is gone), so
        there is nothing to reverse.
        """
        match = self._match_repo.get_web_match_full_details(match_id)
        if not match:
            return {"success": False, "error": f"Match {match_id} not found in web records"}

        winner_id = str(match["winner_id"])
        loser_id = str(match["loser_id"])
        if self._match_repo.delete_web_match(match_id):
            logger.info(f"Admin removed web match {match_id}: winner={winner_id}, loser={loser_id}")
            return {
                "success": True,
                "message": f"Web match {match_id} deleted",
                "winner_id": winner_id,
                "loser_id": loser_id,
            }
        return {"success": False, "error": "Failed to delete web match record"}

    def reset_player_elo(self, user_id: str, new_elo: int = 1500) -> dict:
        """Set a player's ranked (bot) rating to a specified value.

        Args:
            user_id: Player ID (str to support google_ prefix)
            new_elo: New ELO value
        """
        current_bot = self._elo_repo.get_user_elo(user_id)
        if current_bot is None or not self._elo_repo.reset_player_elo(user_id, new_elo):
            return {"success": False, "error": "Player not found in standings"}

        msg = f"Rating updated - {current_bot} -> {new_elo}"
        logger.info(f"Admin set ELO for {user_id}: {msg}")
        return {"success": True, "message": msg}

    # --- Rating stats (every rated number an admin may need to tweak) -------

    def rating_stats(self, user_id: str) -> dict:
        """Every rating entry the player has, with the numbers an admin can set.

        Season = the active season (player ladder, plus each avatar in Avatar
        mode); lifetime = the lifetime ladder and its avatar entries. On a
        Glicko-2 ladder each entry has rating, RD (variability, as of now) and
        volatility; on an Elo ladder only the rating.
        """
        g2 = glicko2_season
        now = datetime.datetime.now().isoformat()
        conn = self._elo_repo._get_connection()
        try:
            g2.ensure_elo_schema(conn)
            conn.commit()
            row = conn.execute(
                "SELECT user_display_name, online_event_elo, online_event_games, online_elo, "
                "online_games, legacy_online_elo FROM overall_standings WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if not row:
                return {"success": False, "error": "Player not found in standings"}
            event = g2.get_event(conn)
            season_g2 = g2.is_glicko2(event)
            lifetime_g2 = g2.lifetime_is_glicko2(conn)

            def entry(label, ladder, avatar, r, games, glicko, elo_value=None, decay=None):
                out = {"label": label, "ladder": ladder, "avatar": avatar,
                       "games": games or 0, "system": g2.GLICKO2 if glicko else g2.ELO}
                if glicko:
                    has = r.last_at is not None or (games or 0) > 0
                    out.update({
                        "rating": round(r.rating, 1),
                        "rd": round(g2.rd_at(r, now), 1),
                        "vol": round(r.vol, 4),
                        "set": has,
                    })
                    if decay:
                        out["decay"] = round(decay, 1)
                else:
                    out.update({"rating": elo_value, "rd": None, "vol": None, "set": elo_value is not None})
                return out

            season, lifetime = [], []
            if event:
                season.append(entry("Player ladder", "season", None, g2.load_player(conn, user_id),
                                    row[2], season_g2, row[1]))
                if event.get("elo_mode") == "avatar":
                    decay_col = g2._decay_col(conn)
                    for avatar, games, elo in conn.execute(
                        "SELECT avatar, games_played, event_elo FROM event_avatar_standings "
                        "WHERE event_id = ? AND user_id = ? ORDER BY games_played DESC, avatar",
                        (event["event_id"], user_id),
                    ).fetchall():
                        r = g2.load_avatar(conn, event["event_id"], user_id, avatar)
                        season.append(entry(avatar, "season", avatar, r, games, season_g2, elo, r.decay))
            lifetime.append(entry("Player ladder", "lifetime", None, g2.load_lifetime(conn, user_id),
                                  row[4] if lifetime_g2 else None, lifetime_g2, row[3]))
            if lifetime_g2:
                for avatar, games in conn.execute(
                    "SELECT avatar, games FROM lifetime_avatar_standings WHERE user_id = ? "
                    "ORDER BY games DESC, avatar",
                    (user_id,),
                ).fetchall():
                    lifetime.append(entry(avatar, "lifetime", avatar,
                                          g2.load_lifetime_avatar(conn, user_id, avatar), games, True))
            return {
                "success": True,
                "player_name": row[0],
                "event": {"name": event["event_name"], "mode": event.get("elo_mode"),
                          "system": event["rating_system"]} if event else None,
                "season": season,
                "lifetime": lifetime,
                "legacy_elo": row[5],
                "limits": {"rating": [0, 5000], "rd": [g2.RD_MIN, g2.RD_MAX],
                           "vol": [g2.VOL_MIN, g2.VOL_MAX], "start_rd": g2.START_RD,
                           "start_vol": g2.START_VOL},
            }
        finally:
            conn.close()

    def set_rating_stats(self, user_id: str, ladder: str, avatar: str | None = None,
                         rating=None, rd=None, vol=None) -> dict:
        """Set one rating entry's rating / RD / volatility (any left None stay as they are).

        Glicko-2 sets are stored as adjustments, so a later rebuild (Remove
        Match, Change Result, Recalculate) applies them again at the same
        point. Elo ladders take the rating only. Returns before / after.
        """
        g2 = glicko2_season
        if ladder not in ("season", "lifetime"):
            return {"success": False, "error": "ladder must be season or lifetime"}
        if rating is None and rd is None and vol is None:
            return {"success": False, "error": "Nothing to set"}
        avatar = (avatar or "").strip() or None
        conn = self._elo_repo._get_connection()
        try:
            g2.ensure_elo_schema(conn)
            row = conn.execute(
                "SELECT user_display_name FROM overall_standings WHERE user_id = ?", (user_id,)
            ).fetchone()
            if not row:
                return {"success": False, "error": "Player not found in standings"}
            name = row[0]
            now = datetime.datetime.now().isoformat()

            def snap(r):
                return {"rating": round(r.rating, 1), "rd": round(g2.rd_at(r, now), 1), "vol": round(r.vol, 4)}

            if ladder == "season":
                event = g2.get_event(conn)
                if not event:
                    return {"success": False, "error": "No season is running"}
                if avatar and event.get("elo_mode") != "avatar":
                    return {"success": False, "error": "This season has no avatar ratings"}
                if g2.is_glicko2(event):
                    before = (g2.load_avatar(conn, event["event_id"], user_id, avatar) if avatar
                              else g2.load_player(conn, user_id))
                    after = g2.add_adjustment(conn, event, user_id, name, rating, avatar=avatar,
                                              at=now, rd=rd, vol=vol)
                    conn.commit()
                    return {"success": True, "before": snap(before), "after": snap(after)}
                if rd is not None or vol is not None or rating is None:
                    return {"success": False, "error": "This season uses Elo: only the rating can be set"}
                if avatar:
                    prev = conn.execute(
                        "SELECT event_elo FROM event_avatar_standings WHERE event_id = ? AND user_id = ? AND avatar = ?",
                        (event["event_id"], user_id, avatar),
                    ).fetchone()
                    if not prev:
                        return {"success": False, "error": f"No {avatar} rating this season"}
                    conn.execute(
                        "UPDATE event_avatar_standings SET event_elo = ? WHERE event_id = ? AND user_id = ? AND avatar = ?",
                        (int(round(rating)), event["event_id"], user_id, avatar),
                    )
                else:
                    prev = conn.execute(
                        "SELECT online_event_elo FROM overall_standings WHERE user_id = ?", (user_id,)
                    ).fetchone()
                    conn.execute("UPDATE overall_standings SET online_event_elo = ? WHERE user_id = ?",
                                 (int(round(rating)), user_id))
                conn.commit()
                return {"success": True, "before": {"rating": prev[0]}, "after": {"rating": int(round(rating))}}

            # lifetime
            if g2.lifetime_is_glicko2(conn):
                before = (g2.load_lifetime_avatar(conn, user_id, avatar) if avatar
                          else g2.load_lifetime(conn, user_id))
                after = g2.add_lifetime_adjustment(conn, user_id, name, rating, at=now,
                                                   avatar=avatar, rd=rd, vol=vol)
                conn.commit()
                return {"success": True, "before": snap(before), "after": snap(after)}
            if avatar or rd is not None or vol is not None or rating is None:
                return {"success": False, "error": "Lifetime uses Elo: only the player rating can be set"}
            prev = conn.execute("SELECT online_elo FROM overall_standings WHERE user_id = ?", (user_id,)).fetchone()
            conn.execute("UPDATE overall_standings SET online_elo = ? WHERE user_id = ?", (int(round(rating)), user_id))
            conn.commit()
            return {"success": True, "before": {"rating": prev[0]}, "after": {"rating": int(round(rating))}}
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def recalculate_ratings(self) -> dict:
        """Replay the running Glicko-2 season and the Glicko-2 lifetime ladder from
        their matches and admin sets (what Remove Match does after a removal)."""
        active_event = self._elo_repo.get_active_event()
        conn = self._elo_repo._get_connection()
        try:
            lifetime_g2 = glicko2_season.lifetime_is_glicko2(conn)
        finally:
            conn.close()
        if not glicko2_season.is_glicko2(active_event) and not lifetime_g2:
            return {"success": False, "error": "Nothing here is rated by Glicko-2. Use !recalculate_event_elo in Discord for an Elo season."}
        result = self._rebuild_glicko2_season(active_event)
        season = result.get("season") or {}
        lifetime = result.get("lifetime") or {}
        parts = []
        if season:
            parts.append(f"season: {season['matches']} matches replayed, {len(season.get('moved') or {})} player ratings moved")
        if lifetime:
            parts.append(f"lifetime: {lifetime['matches']} matches replayed")
        return {
            "success": True,
            "message": "Recalculated " + "; ".join(parts),
            "season_matches": season.get("matches"),
            "season_players_moved": len(season.get("moved") or {}),
            "lifetime_matches": lifetime.get("matches"),
        }

    def transfer_history(self, old_user_id: str, new_user_id: str) -> dict:
        """Transfer all history from old_user_id to new_user_id across all tables.

        Updates every table that references a player ID so the new account
        inherits the old account's full history.
        """
        if old_user_id == new_user_id:
            return {"success": False, "error": "Source and destination accounts are the same"}

        updates = {}

        def _update_cols(cur, table, columns, new_id, old_id):
            """Update columns in a table, skipping columns that don't exist."""
            count = 0
            for col in columns:
                try:
                    cur.execute(f"UPDATE {table} SET {col} = ? WHERE {col} = ?", (new_id, old_id))
                    count += cur.rowcount
                except sqlite3.OperationalError:
                    pass  # Column doesn't exist in this schema version
            return count

        # ── match_records.db tables ──
        try:
            conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
            cur = conn.cursor()

            cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = {row[0] for row in cur.fetchall()}

            # match_records + archive: winner_id, losser_id, reporter_id
            for table in ("match_records", "match_records_archive", "season_match_records"):
                if table not in tables:
                    continue
                count = _update_cols(cur, table, ("winner_id", "losser_id", "reporter_id"), new_user_id, old_user_id)
                updates[table] = count

            # match_reports_web: winner_id, losser_id, reporter_id
            if "match_reports_web" in tables:
                count = _update_cols(cur, "match_reports_web", ("winner_id", "losser_id", "reporter_id"), new_user_id, old_user_id)
                updates["match_reports_web"] = count

            # rumble_match_records: winner_id, losser_id, reporter_id
            if "rumble_match_records" in tables:
                count = _update_cols(cur, "rumble_match_records", ("winner_id", "losser_id", "reporter_id"), new_user_id, old_user_id)
                updates["rumble_match_records"] = count

            # match_confirmations: reporter_id, winner_id, loser_id
            if "match_confirmations" in tables:
                count = _update_cols(cur, "match_confirmations", ("reporter_id", "winner_id", "loser_id"), new_user_id, old_user_id)
                updates["match_confirmations"] = count

            # pairings: player_1_id, player_2_id
            if "pairings" in tables:
                count = _update_cols(cur, "pairings", ("player_1_id", "player_2_id"), new_user_id, old_user_id)
                updates["pairings"] = count

            # season_members: user_id (UNIQUE on user_id+season_id)
            if "season_members" in tables:
                try:
                    cur.execute("UPDATE season_members SET user_id = ? WHERE user_id = ?", (new_user_id, old_user_id))
                    updates["season_members"] = cur.rowcount
                except sqlite3.IntegrityError:
                    updates["season_members"] = "skipped (new user already in season)"

            # season_match_elo: reporter_id, winner_id, loser_id
            if "season_match_elo" in tables:
                count = _update_cols(cur, "season_match_elo", ("reporter_id", "winner_id", "loser_id"), new_user_id, old_user_id)
                updates["season_match_elo"] = count

            # creator_access: user_id
            if "creator_access" in tables:
                try:
                    cur.execute("UPDATE creator_access SET user_id = ? WHERE user_id = ?", (new_user_id, old_user_id))
                    updates["creator_access"] = cur.rowcount
                except sqlite3.IntegrityError:
                    cur.execute("DELETE FROM creator_access WHERE user_id = ?", (old_user_id,))
                    updates["creator_access"] = "merged (new user already had access)"

            # curio_entries: user_id
            if "curio_entries" in tables:
                try:
                    cur.execute("UPDATE curio_entries SET user_id = ? WHERE user_id = ?", (new_user_id, old_user_id))
                    updates["curio_entries"] = cur.rowcount
                except sqlite3.OperationalError:
                    pass

            # user_profiles: user_id (PRIMARY KEY)
            if "user_profiles" in tables:
                cur.execute("SELECT 1 FROM user_profiles WHERE user_id = ?", (new_user_id,))
                new_exists = cur.fetchone() is not None
                if new_exists:
                    cur.execute("DELETE FROM user_profiles WHERE user_id = ?", (old_user_id,))
                    updates["user_profiles"] = "old profile removed (new profile kept)"
                else:
                    cur.execute("UPDATE user_profiles SET user_id = ? WHERE user_id = ?", (new_user_id, old_user_id))
                    updates["user_profiles"] = cur.rowcount

            # limited tables in match_records.db
            if "limited_match_records" in tables:
                count = _update_cols(cur, "limited_match_records", ("winner_id", "loser_id", "reporter_id"), new_user_id, old_user_id)
                updates["limited_match_records"] = count

            if "limited_arena_runs" in tables:
                try:
                    cur.execute("UPDATE limited_arena_runs SET user_id = ? WHERE user_id = ?", (new_user_id, old_user_id))
                    updates["limited_arena_runs"] = cur.rowcount
                except sqlite3.OperationalError:
                    pass

            if "limited_active_pairings" in tables:
                count = _update_cols(cur, "limited_active_pairings", ("player_1_id", "player_2_id"), new_user_id, old_user_id)
                updates["limited_active_pairings"] = count

            conn.commit()
            conn.close()
        except Exception as e:
            logger.error(f"Failed to transfer match_records.db: {e}")
            return {"success": False, "error": f"Failed during match records transfer: {e}"}

        # ── elo.db tables ──
        try:
            conn = sqlite3.connect(str(ELO_DB_PATH))
            cur = conn.cursor()

            cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = {row[0] for row in cur.fetchall()}

            # overall_standings: user_id (PRIMARY KEY)
            if "overall_standings" in tables:
                cur.execute("SELECT 1 FROM overall_standings WHERE user_id = ?", (new_user_id,))
                if cur.fetchone():
                    cur.execute("DELETE FROM overall_standings WHERE user_id = ?", (old_user_id,))
                    updates["overall_standings"] = "old removed (new user already has standings)"
                else:
                    cur.execute("UPDATE overall_standings SET user_id = ? WHERE user_id = ?", (new_user_id, old_user_id))
                    updates["overall_standings"] = cur.rowcount

            # paper_standings: user_id (PRIMARY KEY)
            if "paper_standings" in tables:
                cur.execute("SELECT 1 FROM paper_standings WHERE user_id = ?", (new_user_id,))
                if cur.fetchone():
                    cur.execute("DELETE FROM paper_standings WHERE user_id = ?", (old_user_id,))
                    updates["paper_standings"] = "old removed (new user already has standings)"
                else:
                    cur.execute("UPDATE paper_standings SET user_id = ? WHERE user_id = ?", (new_user_id, old_user_id))
                    updates["paper_standings"] = cur.rowcount

            # limited_elo: user_id
            if "limited_elo" in tables:
                cur.execute("SELECT 1 FROM limited_elo WHERE user_id = ?", (new_user_id,))
                if cur.fetchone():
                    cur.execute("DELETE FROM limited_elo WHERE user_id = ?", (old_user_id,))
                    updates["limited_elo"] = "old removed (new user already has limited elo)"
                else:
                    cur.execute("UPDATE limited_elo SET user_id = ? WHERE user_id = ?", (new_user_id, old_user_id))
                    updates["limited_elo"] = cur.rowcount

            # event_standings_archive: user_id
            if "event_standings_archive" in tables:
                cur.execute("UPDATE event_standings_archive SET user_id = ? WHERE user_id = ?", (new_user_id, old_user_id))
                updates["event_standings_archive"] = cur.rowcount

            # event_avatar_standings (Avatar-mode events): an entry the new
            # account already has for the same event and avatar is kept as is
            if "event_avatar_standings" in tables:
                cur.execute(
                    "UPDATE OR IGNORE event_avatar_standings SET user_id = ? WHERE user_id = ?",
                    (new_user_id, old_user_id),
                )
                updates["event_avatar_standings"] = cur.rowcount

            # event_rating_adjustments (Glicko-2 seasons' admin resets)
            if "event_rating_adjustments" in tables:
                cur.execute(
                    "UPDATE event_rating_adjustments SET user_id = ? WHERE user_id = ?",
                    (new_user_id, old_user_id),
                )
                updates["event_rating_adjustments"] = cur.rowcount

            # lifetime_rating_adjustments (Glicko-2 lifetime admin resets)
            if "lifetime_rating_adjustments" in tables:
                cur.execute(
                    "UPDATE lifetime_rating_adjustments SET user_id = ? WHERE user_id = ?",
                    (new_user_id, old_user_id),
                )
                updates["lifetime_rating_adjustments"] = cur.rowcount

            # limited_event_standings_archive
            if "limited_event_standings_archive" in tables:
                cur.execute("UPDATE limited_event_standings_archive SET user_id = ? WHERE user_id = ?", (new_user_id, old_user_id))
                updates["limited_event_standings_archive"] = cur.rowcount

            # limited_match_records_archive
            if "limited_match_records_archive" in tables:
                count = _update_cols(cur, "limited_match_records_archive", ("winner_id", "loser_id"), new_user_id, old_user_id)
                updates["limited_match_records_archive"] = count

            # limited_arena_runs_archive
            if "limited_arena_runs_archive" in tables:
                cur.execute("UPDATE limited_arena_runs_archive SET user_id = ? WHERE user_id = ?", (new_user_id, old_user_id))
                updates["limited_arena_runs_archive"] = cur.rowcount

            conn.commit()
            conn.close()
        except Exception as e:
            logger.error(f"Failed to transfer elo.db: {e}")
            return {"success": False, "error": f"Failed during ELO transfer: {e}"}

        # A Glicko-2 season's ratings follow its matches: replay it so the
        # moved games count as the new account's
        active_event = self._elo_repo.get_active_event()
        try:
            if self._rebuild_glicko2_season(active_event):
                updates["glicko2_season_rebuilt"] = "yes"
        except Exception as e:
            logger.error(f"Transfer done but the Glicko-2 season rebuild failed: {e}")
            updates["glicko2_season_rebuilt"] = f"failed: {e}"

        summary = {k: v for k, v in updates.items() if v}
        total_rows = sum(v for v in updates.values() if isinstance(v, int))

        logger.info(f"Admin transferred history from {old_user_id} to {new_user_id}: {summary}")
        return {
            "success": True,
            "message": f"Transferred history from {old_user_id} to {new_user_id} ({total_rows} rows updated)",
            "details": summary,
        }

    def delete_account(self, user_id: str) -> dict:
        """Delete a player account and all associated data across all databases.

        Removes: ELO standings, match records, profile, season data, limited data,
        rumble data, pairings, confirmations, and creator access.
        """
        deleted = {}

        def _safe_count(label):
            """Decorator-like helper to track deletion counts."""
            deleted[label] = 0
            return label

        def _delete_rows(cur, table, columns, uid):
            """Delete rows matching uid in any of the given columns."""
            count = 0
            for col in columns:
                try:
                    cur.execute(f"DELETE FROM {table} WHERE {col} = ?", (uid,))
                    count += cur.rowcount
                except sqlite3.OperationalError:
                    pass
            return count

        # ── match_records.db ──
        try:
            conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
            cur = conn.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = {row[0] for row in cur.fetchall()}

            for table in ("match_records", "match_records_archive", "season_match_records"):
                if table in tables:
                    deleted[table] = _delete_rows(cur, table, ("winner_id", "losser_id"), user_id)

            if "match_reports_web" in tables:
                deleted["match_reports_web"] = _delete_rows(cur, "match_reports_web", ("winner_id", "losser_id"), user_id)

            if "match_confirmations" in tables:
                deleted["match_confirmations"] = _delete_rows(cur, "match_confirmations", ("reporter_id", "winner_id", "loser_id"), user_id)

            if "pairings" in tables:
                deleted["pairings"] = _delete_rows(cur, "pairings", ("player_1_id", "player_2_id"), user_id)

            if "rumble_match_records" in tables:
                deleted["rumble_match_records"] = _delete_rows(cur, "rumble_match_records", ("winner_id", "losser_id"), user_id)

            if "season_members" in tables:
                cur.execute("DELETE FROM season_members WHERE user_id = ?", (user_id,))
                deleted["season_members"] = cur.rowcount

            if "season_match_elo" in tables:
                deleted["season_match_elo"] = _delete_rows(cur, "season_match_elo", ("winner_id", "loser_id"), user_id)

            if "limited_match_records" in tables:
                deleted["limited_match_records"] = _delete_rows(cur, "limited_match_records", ("winner_id", "loser_id"), user_id)

            if "limited_arena_runs" in tables:
                cur.execute("DELETE FROM limited_arena_runs WHERE user_id = ?", (user_id,))
                deleted["limited_arena_runs"] = cur.rowcount

            if "limited_active_pairings" in tables:
                deleted["limited_active_pairings"] = _delete_rows(cur, "limited_active_pairings", ("player_1_id", "player_2_id"), user_id)

            if "creator_access" in tables:
                cur.execute("DELETE FROM creator_access WHERE user_id = ?", (user_id,))
                deleted["creator_access"] = cur.rowcount

            if "user_profiles" in tables:
                cur.execute("DELETE FROM user_profiles WHERE user_id = ?", (user_id,))
                deleted["user_profiles"] = cur.rowcount

            conn.commit()
            conn.close()
        except Exception as e:
            logger.error(f"Failed to delete from match_records.db: {e}")
            return {"success": False, "error": f"Failed during match records deletion: {e}"}

        # ── elo.db ──
        try:
            conn = sqlite3.connect(str(ELO_DB_PATH))
            cur = conn.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = {row[0] for row in cur.fetchall()}

            for table in ("overall_standings", "paper_standings", "limited_elo"):
                if table in tables:
                    cur.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
                    deleted[table] = cur.rowcount

            if "event_standings_archive" in tables:
                cur.execute("DELETE FROM event_standings_archive WHERE user_id = ?", (user_id,))
                deleted["event_standings_archive"] = cur.rowcount

            if "event_avatar_standings" in tables:
                cur.execute("DELETE FROM event_avatar_standings WHERE user_id = ?", (user_id,))
                deleted["event_avatar_standings"] = cur.rowcount

            if "limited_event_standings_archive" in tables:
                cur.execute("DELETE FROM limited_event_standings_archive WHERE user_id = ?", (user_id,))
                deleted["limited_event_standings_archive"] = cur.rowcount

            if "limited_match_records_archive" in tables:
                deleted["limited_match_records_archive"] = _delete_rows(cur, "limited_match_records_archive", ("winner_id", "loser_id"), user_id)

            if "limited_arena_runs_archive" in tables:
                cur.execute("DELETE FROM limited_arena_runs_archive WHERE user_id = ?", (user_id,))
                deleted["limited_arena_runs_archive"] = cur.rowcount

            conn.commit()
            conn.close()
        except Exception as e:
            logger.error(f"Failed to delete from elo.db: {e}")
            return {"success": False, "error": f"Failed during ELO deletion: {e}"}

        # ── rumble.db ──
        try:
            if RUMBLE_DB_PATH.exists():
                conn = sqlite3.connect(str(RUMBLE_DB_PATH))
                cur = conn.cursor()
                cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
                tables = {row[0] for row in cur.fetchall()}

                if "rumble_bones" in tables:
                    cur.execute("DELETE FROM rumble_bones WHERE discord_user_id = ?", (user_id,))
                    deleted["rumble_bones"] = cur.rowcount

                if "rumble_bone_transactions" in tables:
                    cur.execute("DELETE FROM rumble_bone_transactions WHERE discord_user_id = ?", (user_id,))
                    deleted["rumble_bone_transactions"] = cur.rowcount

                conn.commit()
                conn.close()
        except Exception as e:
            logger.warning(f"Failed to delete from rumble.db (non-critical): {e}")

        summary = {k: v for k, v in deleted.items() if v}
        total_rows = sum(v for v in deleted.values() if isinstance(v, int))
        logger.info(f"Deleted account {user_id}: {total_rows} rows removed across {len(summary)} tables")

        return {
            "success": True,
            "message": f"Account {user_id} deleted ({total_rows} rows removed)",
            "details": summary,
        }

    def rename_player(self, user_id: str, new_name: str) -> dict:
        """Rename a player's display name in all standings and match history."""
        renamed_any = False

        # Rename in bot standings
        bot_elo = self._elo_repo.get_user_elo(user_id)
        if bot_elo is not None:
            if self._elo_repo.rename_player(user_id, new_name):
                renamed_any = True
            bot_matches = self._match_repo.rename_player_in_matches(user_id, new_name)
        else:
            bot_matches = 0

        # Rename in paper standings
        paper_elo = self._elo_repo.get_user_paper_elo(str(user_id))
        if paper_elo is not None:
            if self._elo_repo.rename_paper_player(str(user_id), new_name):
                renamed_any = True

        # Rename in web match records
        web_matches = self._match_repo.rename_player_in_web_matches(str(user_id), new_name)

        if renamed_any:
            logger.info(
                f"Admin renamed player {user_id} to '{new_name}' "
                f"(bot matches: {bot_matches}, web matches: {web_matches})"
            )
            return {"success": True, "message": f"Player renamed to '{new_name}'"}

        if bot_matches + web_matches > 0:
            return {"success": True, "message": f"Player renamed in {bot_matches + web_matches} match records"}

        return {"success": False, "error": "Player not found in any standings"}
