"""Who plays an Avatar or a card a lot, for site search.

Search "Pathfinder" or "Pudge Butcher" and the results include players known
for it. Only things a visitor could already see on that player's profile are
used:

* Avatar games: only players who made their Avatars section public
  ("avatar_performance"), and never an Avatar they hid. Game counts only.
* Card plays: only players who made Card Stats public ("card_stats"),
  counting games after any Fresh Start, same as their profile shows.
* Featured decks the player chose (their Avatar and cards), and the
  favorite card on their profile showcase. Both are public on the profile.

Ranked deck lists are never read or shown; this is aggregate counts only.
Rebuilt every 30 minutes in the search pool.
"""

from __future__ import annotations

import json
import logging
import os
import pickle
import sqlite3
import threading
import time
from collections import defaultdict

import webapp_config

logger = logging.getLogger(__name__)

TTL_SECONDS = 30 * 60
SAVED_VERSION = 1      # bump when the saved shape changes
MIN_AVATAR_GAMES = 10   # same bar as the public Avatar Top Players page
MIN_CARD_GAMES = 5
PER_ITEM = 25           # players kept per Avatar / card
MIN_FINDER_AVATAR_GAMES = 3   # player finder: Avatars with at least this many games
MIN_FINDER_CARD_GAMES = 5     # player finder: playstyle from Card Stats needs this many games


def _bare(uid) -> str:
    return str(uid).removeprefix("google_")


class PlayerAffinity:
    def __init__(self):
        self._lock = threading.Lock()
        self._at = 0.0
        # {casefolded name: [entry]}; entry = {user_id, display_name, reason, weight}
        self.by_avatar: dict[str, list[dict]] = {}
        self.by_card: dict[str, list[dict]] = {}
        # {bare id: {name, avatars: {avatar: games}, cards: {card: games},
        #  card_games: int}} for "find a player who plays like ...". Same
        # public-only sources as above.
        self.players: dict[str, dict] = {}

    def _locked_build(self):
        try:
            self._build()
            self._save()
        except Exception:
            logger.warning("player affinity build failed", exc_info=True)
        self._at = time.time()

    # -- saved copy ---------------------------------------------------------- #
    # The search worker restarts after each deploy and every few thousand
    # requests, and each start rebuilt this from scratch while searches
    # waited. The last build is saved next to the other shared caches, so a
    # new worker loads it at once and refreshes it in the background when
    # it is older than TTL_SECONDS.

    @staticmethod
    def _saved_path():
        from services import shared_stats_cache
        return shared_stats_cache.CACHE_DIR / f"player-affinity-v{SAVED_VERSION}.pickle"

    def _save(self):
        try:
            path = self._saved_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(f".{os.getpid()}.tmp")
            with open(tmp, "wb") as f:
                pickle.dump({"by_avatar": self.by_avatar, "by_card": self.by_card,
                             "players": self.players, "at": time.time()}, f)
            os.replace(tmp, path)
        except Exception:
            logger.warning("player affinity: could not save a copy", exc_info=True)

    def _load_saved(self) -> bool:
        """Load the last saved build; its age decides when it is refreshed."""
        try:
            with open(self._saved_path(), "rb") as f:
                saved = pickle.load(f)
            by_avatar, by_card, players = saved["by_avatar"], saved["by_card"], saved["players"]
            at = float(saved["at"])
        except FileNotFoundError:
            return False
        except Exception:
            logger.warning("player affinity: saved copy unreadable, rebuilding", exc_info=True)
            return False
        self.by_avatar, self.by_card, self.players = by_avatar, by_card, players
        self._at = min(at, time.time())
        return True

    def ensure(self):
        """Build on first use; later refreshes run in the background so a
        search never waits for one (the previous data is used meanwhile).
        A new worker starts from the saved copy when there is one."""
        if self._at and time.time() - self._at < TTL_SECONDS:
            return
        if not self._at:
            with self._lock:
                if not self._at:
                    self._load_saved()
            if self._at and time.time() - self._at < TTL_SECONDS:
                return
        if self._at:
            if self._lock.acquire(blocking=False):
                def run():
                    try:
                        self._locked_build()
                    finally:
                        self._lock.release()
                threading.Thread(target=run, name="player-affinity-refresh", daemon=True).start()
            return
        with self._lock:
            if self._at:
                return
            self._locked_build()

    # -- build --------------------------------------------------------------- #

    def _profiles(self):
        """(rows, names): every profile row and a display name per bare id."""
        from repositories.user_profiles import UserProfileRepository
        repo = UserProfileRepository()
        conn = repo._get_connection()
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                "SELECT user_id, COALESCE(NULLIF(custom_display_name, ''), display_name) AS display_name, profile_public_sections, hidden_avatars,"
                " profile_showcase, featured_deck_url, featured_deck_json, featured_deck_source,"
                " profile_reset_at"
                " FROM user_profiles"
                " ORDER BY CASE WHEN user_id LIKE 'google_%' THEN 1 ELSE 0 END"
            ).fetchall()
        except sqlite3.OperationalError:
            # Older databases may miss some columns; fall back to what exists.
            cols = {r[1] for r in conn.execute("PRAGMA table_info(user_profiles)")}
            want = ["user_id", "display_name", "profile_public_sections", "hidden_avatars",
                    "profile_showcase", "featured_deck_url", "featured_deck_json",
                    "featured_deck_source", "profile_reset_at"]
            sel = ", ".join(c if c in cols else f"NULL AS {c}" for c in want)
            rows = conn.execute(f"SELECT {sel} FROM user_profiles").fetchall()
        finally:
            conn.close()
        out = {}
        for r in rows:
            out.setdefault(_bare(r["user_id"]), dict(r))
        return out

    @staticmethod
    def _sections(row) -> dict:
        try:
            raw = json.loads(row.get("profile_public_sections") or "{}")
            return raw if isinstance(raw, dict) else {}
        except (json.JSONDecodeError, TypeError):
            return {}

    @staticmethod
    def _hidden(row) -> set[str]:
        try:
            raw = json.loads(row.get("hidden_avatars") or "[]")
            return {str(a).casefold() for a in raw} if isinstance(raw, list) else set()
        except (json.JSONDecodeError, TypeError):
            return set()

    def _build(self):
        profiles = self._profiles()
        by_avatar: dict[str, dict[str, dict]] = defaultdict(dict)
        by_card: dict[str, dict[str, dict]] = defaultdict(dict)
        players: dict[str, dict] = {}

        def player(uid, name):
            return players.setdefault(uid, {"user_id": uid, "display_name": name, "avatars": {},
                                            "cards": {}, "card_games": 0, "featured_avatar": None})

        def add(index, key, uid, name, reason, weight):
            slot = index[key.casefold()]
            cur = slot.get(uid)
            if cur is None or weight > cur["weight"]:
                slot[uid] = {"user_id": uid, "display_name": name, "reason": reason, "weight": weight}

        # 1. Featured decks and favorite cards (public on the profile)
        for uid, row in profiles.items():
            name = row.get("display_name") or f"Player {uid}"
            if (row.get("featured_deck_source") or "manual") == "manual" and row.get("featured_deck_url"):
                try:
                    deck = json.loads(row.get("featured_deck_json") or "{}")
                except (json.JSONDecodeError, TypeError):
                    deck = {}
                if isinstance(deck, dict):
                    avatar = ((deck.get("avatar") or [{}])[0] or {}).get("name")
                    if avatar and avatar.casefold() not in self._hidden(row):
                        add(by_avatar, avatar, uid, name, "Featured deck", 5)
                        player(uid, name)["featured_avatar"] = avatar
                    for card in deck.get("spellbook") or []:
                        cname = (card or {}).get("name") if isinstance(card, dict) else None
                        if cname:
                            add(by_card, cname, uid, name, "In their featured deck", 5)
            try:
                showcase = json.loads(row.get("profile_showcase") or "{}")
            except (json.JSONDecodeError, TypeError):
                showcase = {}
            fav = ((showcase or {}).get("favorite_card") or {}).get("name") if isinstance(showcase, dict) else None
            if fav:
                add(by_card, fav, uid, name, "Favorite card", 6)

        # 2. Avatar game counts, public Avatars sections only
        public_avatar = {uid for uid, r in profiles.items() if self._sections(r).get("avatar_performance")}
        if public_avatar:
            for (uid, avatar), (games, pname) in self._avatar_games().items():
                if uid not in public_avatar or games < MIN_FINDER_AVATAR_GAMES:
                    continue
                row = profiles[uid]
                if avatar.casefold() in self._hidden(row):
                    continue
                player(uid, row.get("display_name") or pname)["avatars"][avatar] = games
                if games < MIN_AVATAR_GAMES:
                    continue
                add(by_avatar, avatar, uid, row.get("display_name") or pname,
                    f"{games} games as {avatar}", 10 + games)

        # 3. Card plays, public Card Stats only
        public_cards = [uid for uid, r in profiles.items() if self._sections(r).get("card_stats")]
        if public_cards:
            from services.player_card_stats import load_player_games, summarize
            for uid in public_cards:
                row = profiles[uid]
                try:
                    stats = summarize(load_player_games(
                        webapp_config.MATCH_RECORDS_DB_PATH, uid, row.get("profile_reset_at") or None))
                except Exception:
                    logger.debug("player affinity: card stats failed for %s", uid, exc_info=True)
                    continue
                if stats["games"] >= MIN_FINDER_CARD_GAMES:
                    pl = player(uid, row.get("display_name") or f"Player {uid}")
                    pl["card_games"] = stats["games"]
                    pl["cards"] = {c["name"]: c["games"] for c in stats["cards"] if c["games"] >= 2}
                for card in stats["cards"][:40]:
                    if card["games"] < MIN_CARD_GAMES:
                        break
                    add(by_card, card["name"], uid, row.get("display_name") or f"Player {uid}",
                        f"Played in {card['games']} games", 10 + card["games"])

        def finish(index):
            return {
                k: sorted(v.values(), key=lambda e: -e["weight"])[:PER_ITEM]
                for k, v in index.items()
            }

        self.by_avatar = finish(by_avatar)
        self.by_card = finish(by_card)
        self.players = players
        logger.info("player affinity: %d avatars, %d cards", len(self.by_avatar), len(self.by_card))

    @staticmethod
    def _avatar_games() -> dict[tuple[str, str], tuple[int, str]]:
        """{(bare player id, avatar): (games, name)} from Discord/PSO-reported games.

        Uses the Avatars page's trimmed rows (each deck cut down to its Avatar
        in SQLite), never full deck lists.
        """
        from routes.api.avatars import _collect_discord_rows_with_players, _extract_avatar_from_deck
        out: dict[tuple[str, str], list] = {}
        conn = sqlite3.connect(str(webapp_config.MATCH_RECORDS_DB_PATH))
        try:
            rows, use_new = _collect_discord_rows_with_players(conn.cursor(), "all")
        finally:
            conn.close()
        if not use_new:
            return {}
        for row in rows:
            for deck, pid, pname in ((row[0], row[2], row[3]), (row[1], row[4], row[5])):
                if not pid:
                    continue
                avatar = _extract_avatar_from_deck(deck)
                if not avatar:
                    continue
                key = (_bare(pid), avatar)
                slot = out.setdefault(key, [0, pname or f"Player {pid}"])
                slot[0] += 1
        return {k: (v[0], v[1]) for k, v in out.items()}

    # -- lookup -------------------------------------------------------------- #

    def players_for(self, avatars: list[str], cards: list[str], limit: int = 5) -> list[dict]:
        """Players known for any of these Avatars or cards, best first."""
        self.ensure()
        seen: dict[str, dict] = {}
        for name in avatars:
            for e in self.by_avatar.get(name.casefold(), []):
                seen.setdefault(e["user_id"], {**e, "for": name})
        for name in cards:
            for e in self.by_card.get(name.casefold(), []):
                seen.setdefault(e["user_id"], {**e, "for": name})
        ranked = sorted(seen.values(), key=lambda e: -e["weight"])[:limit]
        return [{k: v for k, v in e.items() if k != "weight"} for e in ranked]


_affinity: PlayerAffinity | None = None
_affinity_lock = threading.Lock()


def get_affinity() -> PlayerAffinity:
    global _affinity
    if _affinity is None:
        with _affinity_lock:
            if _affinity is None:
                _affinity = PlayerAffinity()
    return _affinity
