"""Bracket orchestration: seeding, publishing, and player-reported results.

Drafts are admin-only. Publishing freezes the field into a match tree, after
which the two players in a match settle it between them: one reports, the
other confirms, and the winner moves on. The confirmation window mirrors the
site's existing 48-hour match confirmation flow.
"""

import json
import logging
import os
import random
import re
import threading
import time
from datetime import datetime
from urllib.parse import urlparse

import repositories.limited_repo as limited_repo
from repositories.brackets import BracketRepository
from repositories.elo import EloRepository
from repositories.events import EventRepository
from repositories.matches import MatchRepository
from repositories.user_profiles import UserProfileRepository
from services.bracket_builder import (
    advance_winner,
    bracket_size_for,
    build_matches,
    champion,
    winner_name,
)
from services.curiosa import CuriosaService
from services.leaderboard import LeaderboardService, top_cut_eligible, unique_players
from services.sorcery_online_table import (
    LIMITED_BRACKET_QUEUE_TYPE,
    TableUnavailable,
    provision_match_table,
)
from services.ticket_holders import ticket_holder_ids
from services.underdog_bracket import seasons as underdog_seasons, underdog_field
from utils.card_images import attach_images
from utils.draftsorcery import fetch_draftsorcery_deck, is_draftsorcery_url
from services import deck_store

logger = logging.getLogger(__name__)

# The home page Underdog board reads every game of the season, so it is
# rebuilt at most this often however many people open the page.
UNDERDOG_BOARD_SECONDS = 60

SEED_SOURCES = ("ticket_holders", "overall", "limited", "underdog", "manual")
# The season top cut is constructed; a Limited season gets its own top 8; the
# underdog bracket (best player on each of the season's weakest avatars, see
# services/underdog_bracket.py) is a constructed bracket kept apart from it.
FORMATS = ("constructed", "limited", "underdog")
PUBLIC_SITE_URL = "https://sorcererssummit.com"
# Bracket games are history, not season games, so they are logged here.
ARCHIVE_TABLE = "match_records_archive"
# Limited bracket games are filed with the Limited season they followed.
LIMITED_ARCHIVE_TABLE = "limited_match_records_archive"
# Same K as the Limited queue.
LIMITED_K = 32
# Official brackets are the Summit's own top cuts; community brackets are run
# by approved players for their own events.
KINDS = ("official", "community")
# Community Limited games belong to no season: they move lifetime Limited ELO
# only, so they are filed in the Limited archive under no season at all.
NO_SEASON_EVENT_ID = 0
# What an organizer may set up: a field this big, this many unfinished at once.
COMMUNITY_MAX_SIZE = 64
COMMUNITY_MAX_OPEN = 5


class BracketError(Exception):
    """A bracket action that cannot be carried out."""


def is_limited(bracket: dict | None) -> bool:
    return (bracket or {}).get("format") == "limited"


def is_community(bracket: dict | None) -> bool:
    return (bracket or {}).get("kind") == "community"


def is_underdog(bracket: dict | None) -> bool:
    return (bracket or {}).get("format") == "underdog"


def _limited_elo(player_elo, opponent_elo, did_win, k=LIMITED_K):
    """Standard ELO, as the Limited queue calculates it."""
    expected = 1 / (1 + 10 ** ((opponent_elo - player_elo) / 400))
    return round(player_elo + k * ((1 if did_win else 0) - expected))


def _limited_user_id(user_id):
    """limited_elo keys players by their Discord id as a number."""
    user_id = str(user_id or "")
    return int(user_id) if user_id.isdigit() else user_id


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return slug or "bracket"


class BracketService:
    def __init__(
        self,
        repo=None,
        leaderboard_service=None,
        curiosa_service=None,
        elo_repo=None,
        match_repo=None,
        profile_repo=None,
        events_repo=None,
        pairing_notifier=None,
    ):
        self._repo = repo or BracketRepository()
        self._leaderboard_override = leaderboard_service
        self._curiosa_override = curiosa_service
        self._elo_repo_override = elo_repo
        self._match_repo_override = match_repo
        self._profile_repo_override = profile_repo
        self._events_repo_override = events_repo
        # Tests swap in a callable to capture pairing announcements.
        self._pairing_notifier = pairing_notifier

    @property
    def _leaderboard(self):
        """Built on demand so database paths resolve at call time."""
        return self._leaderboard_override or LeaderboardService()

    @property
    def _curiosa(self):
        return self._curiosa_override or CuriosaService()

    @property
    def _match_repo(self):
        """The online match log. Built on demand so its path resolves late."""
        return self._match_repo_override or MatchRepository()

    @property
    def _elo_repo(self):
        """The bot ladder. Built on demand so its path resolves at call time."""
        return self._elo_repo_override or EloRepository()

    @property
    def _profile_repo(self):
        """Site profiles, for the names players have chosen for themselves."""
        return self._profile_repo_override or UserProfileRepository()

    @property
    def _events_repo(self):
        """The Top 8 event folders a finished bracket is written into."""
        return self._events_repo_override or EventRepository()

    # -- Seed pool ------------------------------------------------

    def get_seed_pool(self, source: str = "ticket_holders", event=None, exclude=()) -> dict:
        """Ladder standings to seed from, flagged with ticket-holder status.

        Mirrors the bot's leaderboard message: current-event ELO, restricted to
        players who actually played this event, best first. In an Avatar-mode
        event each player is seeded once, at their best avatar entry.

        The "limited" source is the Limited season ladder instead, and
        "underdog" the best player on each of a season's weakest avatars
        (``event`` picks the season, the latest by default; avatars in
        ``exclude`` are left out).
        """
        if source == "limited":
            return self._limited_seed_pool()
        if source == "underdog":
            return self._underdog_seed_pool(event, exclude)

        data = self._leaderboard.get_event_leaderboard()
        standings = data.get("leaderboard") or []
        elo_key = "event_elo"

        if not standings:
            # Same fallback the bot uses: with no event running, rank on
            # lifetime ELO instead of leaving the pool empty.
            standings = self._leaderboard.get_leaderboard()
            elo_key = "elo"

        holders = ticket_holder_ids(self._repo)
        if elo_key == "event_elo":
            # Glicko-2 seasons: an entry needs enough games to be seeded from the ladder
            standings = top_cut_eligible(standings, data.get("event"))

        players = []
        for entry in unique_players(standings):
            user_id = str(entry["id"])
            is_holder = user_id in holders
            if source == "ticket_holders" and holders and not is_holder:
                continue
            players.append(
                {
                    "user_id": user_id,
                    "display_name": entry["name"],
                    "elo": entry.get(elo_key),
                    "games": (entry.get("wins") or 0) + (entry.get("losses") or 0),
                    "is_ticket_holder": is_holder,
                    "avatar": entry.get("avatar"),
                }
            )

        return {
            "event": data.get("event"),
            "players": players,
            "ticket_roster_size": len(holders),
            # Without a synced roster we cannot filter, so say so rather than
            # silently seeding a bracket from the wrong pool.
            "ticket_filter_applied": bool(holders) and source == "ticket_holders",
        }

    def _limited_seed_pool(self) -> dict:
        """The Limited season ladder, best first. No ticket needed."""
        ladder = limited_repo.get_limited_season_ladder()
        names = self._site_names([p["user_id"] for p in ladder["players"]])
        players = [
            {
                "user_id": p["user_id"],
                "display_name": names.get(p["user_id"]) or p["display_name"],
                "elo": p["elo"],
                "games": (p.get("wins") or 0) + (p.get("losses") or 0),
                "is_ticket_holder": False,
                "avatar": None,
            }
            for p in ladder["players"]
        ]
        return {
            "event": {"event_name": ladder["event_name"]} if ladder["event_name"] else None,
            "players": players,
            "ticket_roster_size": 0,
            "ticket_filter_applied": False,
        }

    def underdog_leaderboard(self) -> dict:
        """The home page's Underdog board: the running season's weakest avatars.

        Every avatar of the season, weakest first, with the player each of the
        8 in the field sends (site names, as the leaderboard shows them). The
        same pick the admin's New bracket preview and the Discord card make,
        leaving out the avatars the season leaves out. Built at most once a
        minute: it reads every game of the season.
        """
        now = time.monotonic()
        cached = getattr(self, "_underdog_board", None)
        if cached and now - cached[0] < UNDERDOG_BOARD_SECONDS:
            return cached[1]

        from services.standings_hub import underdog_left_out

        event = self._elo_repo.get_active_event()
        if not event:
            board = {"event": None, "avatars": [], "min_games": 0, "size": 0, "left_out": []}
        else:
            left_out = underdog_left_out(event.get("event_name"))
            field = underdog_field(event.get("event_id"), exclude=left_out)
            names = self._site_names([p["user_id"] for p in field["players"]])
            seeds = {p["avatar"]: i for i, p in enumerate(field["players"], 1)}
            avatars = []
            for a in field["avatars"]:
                player = a.get("player")
                avatars.append({
                    "avatar": a["avatar"],
                    "wins": a["wins"],
                    "losses": a["losses"],
                    "games": a["games"],
                    "avatar_score": a["avatar_score"],
                    "excluded": a["excluded"],
                    "note": a["note"],
                    "player": None if not player else {
                        "user_id": player["user_id"],
                        "display_name": names.get(str(player["user_id"])) or player["display_name"],
                        "wins": player["wins"],
                        "losses": player["losses"],
                        "games": player["games"],
                        "avatar_score": player["avatar_score"],
                        "seed": seeds.get(a["avatar"]),
                    },
                })
            board = {
                "event": field["event"],
                "avatars": avatars,
                "min_games": field["min_games"],
                "size": len(field["players"]),
                "left_out": left_out,
            }
        self._underdog_board = (now, board)
        return board

    def _underdog_seed_pool(self, event=None, exclude=()) -> dict:
        """The season's 8 weakest avatars, each sending its best player."""
        field = underdog_field(event, exclude=exclude)
        names = self._site_names([p["user_id"] for p in field["players"]])
        players = [
            {
                "user_id": p["user_id"],
                "display_name": names.get(p["user_id"]) or p["display_name"],
                "elo": None,
                "games": p["games"],
                "is_ticket_holder": False,
                "avatar": p["avatar"],
                "wins": p["wins"],
                "losses": p["losses"],
                "avatar_score": p["avatar_score"],
            }
            for p in field["players"]
        ]
        return {
            "event": field["event"],
            "players": players,
            "avatars": field["avatars"],
            "min_games": field["min_games"],
            "seasons": [
                {"event_id": e["event_id"], "event_name": e["event_name"], "is_active": e["is_active"]}
                for e in underdog_seasons()
            ],
            "ticket_roster_size": 0,
            "ticket_filter_applied": False,
        }

    # -- Draft management -----------------------------------------

    def create_bracket(
        self,
        name: str,
        size: int,
        source: str = "ticket_holders",
        created_by: str | None = None,
        confirm_hours: int = 48,
        set_name: str | None = None,
        format: str | None = None,
        kind: str = "official",
        event=None,
        exclude=(),
    ) -> dict:
        """Create a draft bracket seeded with the top `size` players.

        Seeding from the Limited ladder makes a Limited bracket, and seeding
        from the underdog avatars an underdog bracket for ``event``. A
        community bracket starts empty: its organizer adds the players.
        """
        name = (name or "").strip()
        if not name:
            raise BracketError("A bracket needs a name")
        if source not in SEED_SOURCES:
            raise BracketError(f"Unknown seed source '{source}'")
        format = format or {"limited": "limited", "underdog": "underdog"}.get(source, "constructed")
        if format not in FORMATS:
            raise BracketError(f"Unknown format '{format}'")
        try:
            size = int(size)
        except (TypeError, ValueError):
            raise BracketError("Size must be a number") from None
        if size < 2 or size > 256:
            raise BracketError("Size must be between 2 and 256")
        kind = kind or "official"
        if kind not in KINDS:
            raise BracketError(f"Unknown kind '{kind}'")
        if kind == "community":
            source = "manual"
            set_name = None
            open_count = len(
                [
                    b
                    for b in self._repo.list_brackets(published_only=False)
                    if is_community(b)
                    and str(b.get("created_by") or "") == str(created_by or "")
                    and b["status"] != "complete"
                ]
            )
            if open_count >= COMMUNITY_MAX_OPEN:
                raise BracketError(
                    f"You already have {open_count} brackets that aren't finished -"
                    " finish or delete one first"
                )

        pool = (
            self.get_seed_pool(source, event, exclude) if source != "manual"
            else {"players": [], "event": None}
        )
        entrants = pool["players"][:size]
        description = None
        if source == "underdog" and entrants:
            # Who carries which avatar, since the bracket is about the avatars.
            description = "Best player on each of the {} weakest avatars by Avatar Score: {}.".format(
                len(entrants),
                "; ".join(f"{i}. {e['display_name']} ({e['avatar']})" for i, e in enumerate(entrants, 1)),
            )
            left_out = [a["avatar"] for a in pool.get("avatars", []) if a.get("excluded")]
            if left_out:
                description += f" Left out: {', '.join(left_out)}."

        slug = self._unique_slug(slugify(name))
        bracket_id = self._repo.create_bracket(
            {
                "slug": slug,
                "name": name,
                "description": description,
                "entrant_count": len(entrants),
                "bracket_size": bracket_size_for(max(len(entrants), 2)),
                "seeded_from": source,
                "elo_event_name": (pool.get("event") or {}).get("event_name"),
                "confirm_hours": confirm_hours,
                "created_by": created_by,
                "set_name": clean_set_name(set_name),
                "format": format,
                "kind": kind,
            }
        )
        if entrants:
            self._repo.replace_entrants(bracket_id, entrants)

        return {
            "bracket_id": bracket_id,
            "slug": slug,
            "entrant_count": len(entrants),
            "requested_size": size,
            "short_by": max(0, size - len(entrants)),
            "ticket_filter_applied": pool.get("ticket_filter_applied", False),
        }

    def _unique_slug(self, base: str) -> str:
        slug = base
        suffix = 2
        while self._repo.get_bracket(slug=slug):
            slug = f"{base}-{suffix}"
            suffix += 1
        return slug

    def set_entrants(self, bracket_id: int, entrants: list[dict]) -> dict:
        """Replace the seeded field. Order in the list is the seeding order."""
        bracket = self._require_draft(bracket_id)

        cleaned = []
        seen = set()
        for entrant in entrants or []:
            display_name = (entrant.get("display_name") or "").strip()
            if not display_name:
                continue
            user_id = entrant.get("user_id")
            user_id = str(user_id) if user_id else None
            # The same account cannot occupy two seeds.
            if user_id and user_id in seen:
                continue
            if user_id:
                seen.add(user_id)
            cleaned.append(
                {
                    "user_id": user_id,
                    "display_name": display_name,
                    "elo": entrant.get("elo"),
                    "games": entrant.get("games"),
                    "is_ticket_holder": entrant.get("is_ticket_holder"),
                }
            )

        if is_community(bracket) and len(cleaned) > COMMUNITY_MAX_SIZE:
            raise BracketError(f"A community bracket can have up to {COMMUNITY_MAX_SIZE} players")

        self._repo.replace_entrants(bracket_id, cleaned)
        self._repo.set_counts(
            bracket["bracket_id"],
            len(cleaned),
            bracket_size_for(len(cleaned)) if len(cleaned) >= 2 else 0,
        )
        return {"entrant_count": len(cleaned)}

    def shuffle_seeds(self, bracket_id: int) -> dict:
        """Randomise the seeding order of the current field."""
        self._require_draft(bracket_id)
        entrants = self._repo.get_entrants(bracket_id)
        random.shuffle(entrants)
        return self.set_entrants(bracket_id, entrants)

    def move_entrant(self, bracket_id: int, seed: int, to_seed: int) -> dict:
        """Move one entrant to a different seed, shifting the rest along."""
        self._require_draft(bracket_id)
        entrants = self._repo.get_entrants(bracket_id)
        if not 1 <= seed <= len(entrants) or not 1 <= to_seed <= len(entrants):
            raise BracketError("Seed out of range")
        entrant = entrants.pop(seed - 1)
        entrants.insert(to_seed - 1, entrant)
        return self.set_entrants(bracket_id, entrants)

    def publish(self, bracket_id: int) -> dict:
        """Freeze the field into a match tree and make the bracket public."""
        bracket = self._require_draft(bracket_id)
        entrants = self._repo.get_entrants(bracket_id)
        if len(entrants) < 2:
            raise BracketError("A bracket needs at least 2 entrants before publishing")

        matches = build_matches(entrants)
        self._repo.replace_matches(bracket_id, matches)
        self._repo.set_counts(bracket_id, len(entrants), bracket_size_for(len(entrants)))
        self._repo.set_status(bracket_id, "published")
        # Round one is paired the moment the bracket goes live - unless the
        # pairings stay hidden until every decklist is in, in which case the
        # last deck to arrive sends them.
        if not self.pairings_hidden(self._repo.get_bracket(bracket_id=bracket_id)):
            self._announce_open_matches(bracket_id)

        return {
            "slug": bracket["slug"],
            "entrant_count": len(entrants),
            "bracket_size": bracket_size_for(len(entrants)),
            "matches": len([m for m in matches if m["state"] != "empty"]),
            "byes": len([m for m in matches if m["state"] == "bye"]),
        }

    def swap_players(self, slug: str, seed_a: int, seed_b: int) -> dict:
        """Admin: trade two players' places in a published bracket.

        Only the slot a player *entered* the bracket through can move - their
        first-round seat, or the round-two seat a bye carried them to - and
        only while neither match has been reported, settled or given a table.
        Each player keeps their seed, so their decklist goes with them.
        """
        bracket = self._repo.get_bracket(slug=slug)
        if not bracket:
            raise BracketError("Bracket not found")
        if bracket["status"] == "draft":
            raise BracketError("Drafts are rearranged from the seeding list")
        if bracket["status"] == "complete":
            raise BracketError("This bracket is finished")

        seed_a, seed_b = int(seed_a), int(seed_b)
        if seed_a == seed_b:
            raise BracketError("Pick two different players")

        matches = {m["match_no"]: m for m in self._repo.get_matches(bracket["bracket_id"])}
        a = _entry_slot(matches, seed_a)
        b = _entry_slot(matches, seed_b)
        if a["match"]["match_no"] == b["match"]["match_no"]:
            raise BracketError("Those two are already playing each other")

        for side in (a, b):
            match, slot = side["match"], side["slot"]
            side["player"] = {
                "seed": match[f"p{slot}_seed"],
                "user_id": match[f"p{slot}_user_id"],
                "name": match[f"p{slot}_name"],
            }

        for side, other in ((a, b), (b, a)):
            incoming = other["player"]
            match, slot = side["match"], side["slot"]
            self._repo.update_match(
                bracket["bracket_id"],
                match["match_no"],
                {
                    f"p{slot}_seed": incoming["seed"],
                    f"p{slot}_user_id": incoming["user_id"],
                    f"p{slot}_name": incoming["name"],
                },
            )
            # A bye is recorded as a won round-one match, so the player who now
            # holds the bye has to be the one it says advanced.
            bye = side["bye"]
            if bye:
                bye_slot = 1 if bye["p1_seed"] == side["player"]["seed"] else 2
                self._repo.update_match(
                    bracket["bracket_id"],
                    bye["match_no"],
                    {
                        f"p{bye_slot}_seed": incoming["seed"],
                        f"p{bye_slot}_user_id": incoming["user_id"],
                        f"p{bye_slot}_name": incoming["name"],
                        "winner_seed": incoming["seed"],
                        "winner_user_id": incoming["user_id"],
                    },
                )

        # Both matches now have a different pairing to tell the players about.
        self._announce_open_matches(
            bracket["bracket_id"], {a["match"]["match_no"], b["match"]["match_no"]}
        )

        return {
            "swapped": [a["player"]["name"], b["player"]["name"]],
            "matches": [a["match"]["match_no"], b["match"]["match_no"]],
        }

    def replace_player(self, slug: str, seed: int, user_id, display_name: str) -> dict:
        """Admin: put a new player in someone's place in a published bracket.

        For a player who drops before their first match. The newcomer takes
        over the seat (and its seed) exactly as it stands, so only a seat that
        :meth:`swap_players` could move can be handed over: nothing played,
        reported or given a table. The old player's decklist leaves with them.
        """
        bracket = self._repo.get_bracket(slug=slug)
        if not bracket:
            raise BracketError("Bracket not found")
        if bracket["status"] == "draft":
            raise BracketError("Drafts are changed from the seeding list")
        if bracket["status"] == "complete":
            raise BracketError("This bracket is finished")

        seed = int(seed)
        user_id = str(user_id).strip() if user_id else ""
        display_name = (display_name or "").strip()
        if not user_id or not display_name:
            raise BracketError("Pick the player to bring in")

        bracket_id = bracket["bracket_id"]
        entrants = self._repo.get_entrants(bracket_id)
        if any(str(e.get("user_id") or "") == user_id for e in entrants):
            raise BracketError(f"{display_name} is already in this bracket")
        outgoing = next((e for e in entrants if e["seed"] == seed), None)
        if not outgoing:
            raise BracketError(f"Seed {seed} is not in this bracket")

        matches = {m["match_no"]: m for m in self._repo.get_matches(bracket_id)}
        side = _entry_slot(matches, seed)
        match, slot, bye = side["match"], side["slot"], side["bye"]

        # Pairings already out stay out: the newcomer has no decklist yet,
        # which would otherwise pull the whole bracket back behind the hold.
        was_hidden = self.pairings_hidden(bracket)

        holders = {str(h["user_id"]) for h in self._repo.get_ticket_holders()}
        self._repo.update_entrant(
            bracket_id,
            seed,
            {
                "user_id": user_id,
                "display_name": display_name,
                "elo": None,
                "games": None,
                "is_ticket_holder": 1 if user_id in holders else 0,
            },
        )
        self._repo.update_match(
            bracket_id,
            match["match_no"],
            {f"p{slot}_user_id": user_id, f"p{slot}_name": display_name},
        )
        if bye:
            bye_slot = 1 if bye["p1_seed"] == seed else 2
            self._repo.update_match(
                bracket_id,
                bye["match_no"],
                {
                    f"p{bye_slot}_user_id": user_id,
                    f"p{bye_slot}_name": display_name,
                    "winner_user_id": user_id,
                },
            )
        deck_removed = self._repo.delete_deck(bracket_id, seed)

        kept_showing = False
        if not was_hidden and self.pairings_hidden(self._repo.get_bracket(bracket_id=bracket_id)):
            self._repo.update_bracket(bracket_id, {"hide_pairings": 0})
            kept_showing = True

        self._announce_open_matches(bracket_id, {match["match_no"]})

        return {
            "replaced": outgoing["display_name"],
            "with": display_name,
            "seed": seed,
            "match": match["match_no"],
            "deck_removed": deck_removed,
            "hold_switched_off": kept_showing,
        }

    def unpublish(self, bracket_id: int) -> bool:
        """Send a bracket back to draft, discarding its match tree."""
        bracket = self._repo.get_bracket(bracket_id=bracket_id)
        if not bracket:
            raise BracketError("Bracket not found")
        self._give_back_community_elo(bracket)
        self._repo.replace_matches(bracket_id, [])
        return self._repo.set_status(bracket_id, "draft")

    def _give_back_community_elo(self, bracket: dict):
        """Before a community bracket's results are thrown away, hand back the
        lifetime Limited ELO they moved, so no rating outlives its game."""
        if not (is_community(bracket) and is_limited(bracket)):
            return
        for match in self._repo.get_matches(bracket["bracket_id"]):
            if match["state"] == "complete":
                self._reverse_elo(bracket, match)

    def _require_draft(self, bracket_id: int) -> dict:
        bracket = self._repo.get_bracket(bracket_id=bracket_id)
        if not bracket:
            raise BracketError("Bracket not found")
        if bracket["status"] != "draft":
            raise BracketError("Seeding can only be changed while the bracket is a draft")
        return bracket

    # -- Reads ----------------------------------------------------

    def get_bracket_by_slug(self, slug: str) -> dict | None:
        return self._repo.get_bracket(slug=slug)

    def update_bracket(self, bracket_id: int, fields: dict) -> bool:
        fields = dict(fields)
        if "set_name" in fields:
            fields["set_name"] = clean_set_name(fields["set_name"])
        if "hide_pairings" in fields:
            fields["hide_pairings"] = 1 if fields["hide_pairings"] else 0
        changed = self._repo.update_bracket(bracket_id, fields)
        if changed and "hide_pairings" in fields:
            # Switching the hold off on a live bracket pairs round one now.
            self._reveal_if_ready(bracket_id)
        return changed

    def pairings_hidden(self, bracket: dict | None) -> bool:
        """True while a live bracket keeps its pairings secret.

        A bracket with "hide pairings" on (the default) shows nobody but its
        admins who plays whom until every entrant has a decklist in.
        """
        if not bracket or bracket.get("status") != "published":
            return False
        if bracket.get("hide_pairings") is not None and not bracket.get("hide_pairings"):
            return False
        return self._decks_missing(bracket["bracket_id"]) > 0

    def _decks_missing(self, bracket_id: int) -> int:
        seeds_with_decks = {d["seed"] for d in self._repo.get_decks(bracket_id)}
        entrants = self._repo.get_entrants(bracket_id)
        return len([e for e in entrants if e["seed"] not in seeds_with_decks])

    def _reveal_if_ready(self, bracket_id: int):
        """Announce the open pairings once nothing is holding them back."""
        bracket = self._repo.get_bracket(bracket_id=bracket_id)
        if bracket and bracket.get("status") == "published" and not self.pairings_hidden(bracket):
            self._announce_open_matches(bracket_id)

    def delete_bracket(self, bracket_id: int) -> bool:
        bracket = self._repo.get_bracket(bracket_id=bracket_id)
        if bracket:
            self._give_back_community_elo(bracket)
        return self._repo.delete_bracket(bracket_id)

    def list_brackets(self, include_drafts: bool = False, organizer_id=None) -> list[dict]:
        """Brackets newest first. With `organizer_id`, only the community
        brackets that player runs."""
        brackets = self._repo.list_brackets(published_only=not include_drafts)
        if organizer_id is not None:
            brackets = [
                b
                for b in brackets
                if is_community(b) and str(b.get("created_by") or "") == str(organizer_id)
            ]
        organizers = self._site_names(
            {b.get("created_by") for b in brackets if is_community(b)}
        )
        for bracket in brackets:
            bracket["kind"] = bracket.get("kind") or "official"
            bracket["organizer_name"] = (
                organizers.get(str(bracket.get("created_by") or "")) if is_community(bracket) else None
            )
            bracket["champion"] = None
            bracket["open_matches"] = 0
            try:
                matches = self._repo.get_matches(bracket["bracket_id"])
                bracket["champion"] = champion(matches) if matches else None
                if bracket["champion"]:
                    self._use_site_names([], [], bracket["champion"])
                bracket["open_matches"] = len(
                    [m for m in matches if m["state"] == "pending" and _is_playable(m)]
                )
            except Exception as e:
                logger.error(
                    "Could not summarise bracket %s: %s", bracket.get("slug"), e, exc_info=True
                )
        return brackets

    def _site_names(self, user_ids) -> dict:
        """What the rest of the site calls these players, by id.

        A bracket records the name a player was seeded under, but a name is
        not a result: someone who has set a display name since should be
        called by it here too, rather than by whatever handle the admin
        search happened to return. A name the player chose themselves wins,
        as it does on their profile; otherwise the ladder's name, as the
        leaderboard shows it.
        """
        ids = [str(u) for u in user_ids if u]
        if not ids:
            return {}

        names = {}
        try:
            names.update(self._elo_repo.get_display_names(ids))
        except Exception as e:
            logger.warning("Bracket name lookup failed, keeping seeded names: %s", e)
        try:
            names.update(self._profile_repo.get_custom_display_names(ids))
        except Exception as e:
            logger.warning("Bracket chosen-name lookup failed: %s", e)
        return names

    def _use_site_names(self, entrants, rounds, champion_row=None):
        ids = [e.get("user_id") for e in entrants]
        ids += [
            match.get(f"p{slot}_user_id")
            for round_data in rounds
            for match in round_data["matches"]
            for slot in (1, 2)
        ]
        if champion_row:
            ids.append(champion_row.get("user_id"))

        names = self._site_names(ids)
        if not names:
            return

        def rename(row, id_key, name_key):
            current = names.get(str(row.get(id_key) or ""))
            if current:
                row[name_key] = current

        for entrant in entrants:
            rename(entrant, "user_id", "display_name")
        for round_data in rounds:
            for match in round_data["matches"]:
                rename(match, "p1_user_id", "p1_name")
                rename(match, "p2_user_id", "p2_name")
        if champion_row:
            rename(champion_row, "user_id", "display_name")

    def get_bracket_detail(
        self,
        slug: str,
        include_drafts: bool = False,
        viewer_id=None,
        is_admin: bool = False,
        can_see_hidden: bool | None = None,
    ) -> dict | None:
        """The bracket page's data. ``can_see_hidden`` (default: ``is_admin``)
        lets whoever runs the bracket see pairings that are still hidden."""
        bracket = self._repo.get_bracket(slug=slug)
        if not bracket:
            return None
        if bracket["status"] == "draft" and not include_drafts:
            return None

        self.auto_confirm_expired()
        bracket = self._repo.get_bracket(slug=slug)

        matches = self._repo.get_matches(bracket["bracket_id"])
        entrants = self._repo.get_entrants(bracket["bracket_id"])
        rounds = rounds_for_display(matches)

        viewer_id = str(viewer_id) if viewer_id else None
        seeds_with_decks = {d["seed"] for d in self._repo.get_decks(bracket["bracket_id"])}
        finished = bracket["status"] == "complete"

        for round_data in rounds:
            for match in round_data["matches"]:
                self._annotate_for_viewer(
                    match,
                    viewer_id=viewer_id,
                    is_admin=is_admin,
                    seeds_with_decks=seeds_with_decks,
                    finished=finished,
                )

        champion_row = champion(matches) if matches else None
        self._use_site_names(entrants, rounds, champion_row)
        bracket["kind"] = bracket.get("kind") or "official"
        bracket["organizer_name"] = (
            self._site_names([bracket.get("created_by")]).get(str(bracket.get("created_by") or ""))
            if is_community(bracket)
            else None
        )

        # The tree stays under wraps until every entrant has a decklist in,
        # so nobody scouts their draw before the field is locked. The count
        # travels with the detail so the page can hold the bracket back
        # without a second request.
        decks_missing = len([e for e in entrants if e["seed"] not in seeds_with_decks])
        hide_on = bracket.get("hide_pairings") is None or bool(bracket.get("hide_pairings"))
        bracket["hide_pairings"] = hide_on
        pairings_hidden = self.pairings_hidden(bracket)
        if can_see_hidden is None:
            can_see_hidden = is_admin
        if pairings_hidden and not can_see_hidden:
            # Not just hidden on the page: the pairings never leave the server.
            rounds = []

        return {
            "bracket": bracket,
            "entrants": entrants,
            "rounds": rounds,
            "champion": champion_row,
            "decks_missing": decks_missing,
            "pairings_hidden": pairings_hidden,
        }

    def _annotate_for_viewer(self, match, *, viewer_id, is_admin, seeds_with_decks, finished):
        """Attach what this viewer may do with, and see of, a match."""
        is_player = viewer_id is not None and viewer_id in (
            str(match.get("p1_user_id") or ""),
            str(match.get("p2_user_id") or ""),
        )
        settled = match["state"] in ("complete", "bye")

        match["viewer_is_player"] = is_player
        match["viewer_can_report"] = (
            is_player and match["state"] == "pending" and match["playable"]
        )
        match["viewer_can_confirm"] = (
            is_player
            and match["state"] == "reported"
            and str(match.get("reported_by") or "") != viewer_id
        )

        # A table seat is the viewer's own; nobody else is handed either link.
        seat = None
        if is_player and match.get("table_provisioned_at"):
            on_p1 = viewer_id == str(match.get("p1_user_id") or "")
            seat = match["table_p1_url"] if on_p1 else match["table_p2_url"]
        match["viewer_table_url"] = seat
        match["has_table"] = bool(match.get("table_provisioned_at")) if is_player else False

        missing = [
            match[f"p{slot}_name"]
            for slot in (1, 2)
            if match.get(f"p{slot}_seed") not in seeds_with_decks
        ]
        match["decks_missing"] = missing if is_player else []
        match["viewer_can_open_table"] = bool(
            is_player and match["playable"] and not settled and not missing
        )

        # Replays follow the decks: public once the bracket is done. The link
        # is kept the moment a table opens, but Play Sorcery Online has nothing to
        # serve until a game is saved, so it is only offered on a played match.
        visible_to = finished or is_admin or is_player
        match["replay_url"] = (
            match.get("replay_url") if visible_to and (settled or is_admin) else None
        )
        match["replay_public"] = bool(match.get("replay_url")) and finished

        for key in ("table_p1_url", "table_p2_url"):
            match.pop(key, None)

    def preview(self, bracket_id: int) -> dict:
        """The tree a draft would produce, without writing anything.

        Lets the admin drag the seeding around and watch the first round change
        before committing to it.
        """
        bracket = self._repo.get_bracket(bracket_id=bracket_id)
        if not bracket:
            raise BracketError("Bracket not found")

        entrants = self._repo.get_entrants(bracket_id)
        if len(entrants) < 2:
            return {"entrants": entrants, "rounds": [], "bracket_size": 0, "byes": 0}

        matches = build_matches(entrants)
        rounds = rounds_for_display(matches)
        self._use_site_names(entrants, rounds)
        return {
            "entrants": entrants,
            "rounds": rounds,
            "bracket_size": bracket_size_for(len(entrants)),
            "byes": len([m for m in matches if m["state"] == "bye"]),
        }

    def get_player_open_matches(self, user_id: str) -> list[dict]:
        """Matches where this player still owes a report or a confirmation."""
        rows = self._repo.get_player_matches(str(user_id))
        open_matches = []
        hidden = {}
        for row in rows:
            if not _is_playable(row):
                continue
            bracket_id = row["bracket_id"]
            if bracket_id not in hidden:
                hidden[bracket_id] = self.pairings_hidden(self._repo.get_bracket(bracket_id=bracket_id))
            if hidden[bracket_id]:
                continue
            needs = None
            if row["state"] == "pending":
                needs = "report"
            elif row["state"] == "reported" and row["reported_by"] != str(user_id):
                needs = "confirm"
            if needs:
                open_matches.append({**row, "needs": needs})
        return open_matches

    # -- Results --------------------------------------------------

    def report_result(self, slug: str, match_no: int, user_id: str, winner_user_id: str) -> dict:
        """One player reports the result; the opponent has to confirm it."""
        bracket, match = self._require_live_match(slug, match_no)
        user_id = str(user_id)
        winner_user_id = str(winner_user_id)

        if user_id not in (match["p1_user_id"], match["p2_user_id"]):
            raise BracketError("Only the two players in this match can report it")
        if match["state"] != "pending":
            raise BracketError("This match has already been reported")
        if winner_user_id not in (match["p1_user_id"], match["p2_user_id"]):
            raise BracketError("The winner has to be one of the two players")

        window = int(bracket["confirm_hours"] or 48) * 3600
        self._repo.update_match(
            bracket["bracket_id"],
            match_no,
            {
                "state": "reported",
                "reported_by": user_id,
                "reported_winner_id": winner_user_id,
                "reported_at": datetime.now().isoformat(),
                "expires_at": int(time.time()) + window,
            },
        )
        return {
            "state": "reported",
            "awaiting": self._opponent(match, user_id),
            "expires_in_hours": bracket["confirm_hours"],
        }

    TABLE_REPORTER = "sorcery-online"

    def record_table_result(self, bracket_id: int, match_no: int, winner_user_id: str) -> str:
        """File the winner Play Sorcery Online reports for a bracket table.

        It goes in as a report the players confirm or dispute, exactly like
        one a player filed, so a wrong result can still be put right. A match
        a player has already reported or that is settled is left alone.
        Returns the match's state afterwards.
        """
        bracket = self._repo.get_bracket(bracket_id=int(bracket_id))
        match = self._repo.get_match(int(bracket_id), int(match_no)) if bracket else None
        if not match:
            raise BracketError("Match not found")
        if bracket["status"] == "draft" or match["state"] != "pending" or not _is_playable(match):
            return match["state"]

        winner_user_id = str(winner_user_id)
        if winner_user_id not in (match["p1_user_id"], match["p2_user_id"]):
            raise BracketError("The winner has to be one of the two players")

        window = int(bracket["confirm_hours"] or 48) * 3600
        self._repo.update_match(
            bracket["bracket_id"],
            int(match_no),
            {
                "state": "reported",
                "reported_by": self.TABLE_REPORTER,
                "reported_winner_id": winner_user_id,
                "reported_at": datetime.now().isoformat(),
                "expires_at": int(time.time()) + window,
            },
        )
        return "reported"

    def confirm_result(self, slug: str, match_no: int, user_id: str, agree: bool = True) -> dict:
        """The opponent confirms a reported result, or disputes it."""
        bracket, match = self._require_live_match(slug, match_no)
        user_id = str(user_id)

        if match["state"] != "reported":
            raise BracketError("There is nothing to confirm on this match")
        if user_id not in (match["p1_user_id"], match["p2_user_id"]):
            raise BracketError("Only the two players in this match can confirm it")
        if user_id == match["reported_by"]:
            raise BracketError("Your opponent has to confirm the result you reported")

        if not agree:
            self._repo.update_match(
                bracket["bracket_id"],
                match_no,
                {
                    "state": "pending",
                    "reported_by": None,
                    "reported_winner_id": None,
                    "reported_at": None,
                    "expires_at": None,
                },
            )
            return {"state": "disputed"}

        self._complete(bracket, match_no, match["reported_winner_id"], resolved_by=user_id)
        return {"state": "complete"}

    def set_result(self, slug: str, match_no: int, winner_user_id, admin_id: str) -> dict:
        """Admin override: settle a match without waiting on the players."""
        bracket, match = self._require_live_match(slug, match_no)
        if match["state"] == "bye":
            raise BracketError("That match is a bye")

        winner_user_id = str(winner_user_id) if winner_user_id else None
        if winner_user_id not in (match["p1_user_id"], match["p2_user_id"]):
            raise BracketError("The winner has to be one of the two players")

        if match["state"] == "complete":
            self._reverse_elo(bracket, match)
            self._clear_from(bracket, match_no)

        self._complete(bracket, match_no, winner_user_id, resolved_by=admin_id)
        return {"state": "complete"}

    def reset_match(self, slug: str, match_no: int) -> dict:
        """Admin: wipe a result and everything it decided downstream."""
        bracket, match = self._require_live_match(slug, match_no)
        self._reverse_elo(bracket, match)
        self._clear_from(bracket, match_no)
        self._repo.update_match(
            bracket["bracket_id"],
            match_no,
            {
                "state": "pending",
                "winner_user_id": None,
                "winner_seed": None,
                "reported_by": None,
                "reported_winner_id": None,
                "reported_at": None,
                "expires_at": None,
                "resolved_by": None,
                "resolved_at": None,
            },
        )
        if bracket["status"] == "complete":
            self._repo.set_status(bracket["bracket_id"], "published")
        return {"state": "pending"}

    def auto_confirm_expired(self) -> list[dict]:
        """Advance reported results whose confirmation window has lapsed."""
        confirmed = []
        for row in self._repo.get_expired_reports(int(time.time())):
            bracket = self._repo.get_bracket(bracket_id=row["bracket_id"])
            if not bracket:
                continue
            try:
                self._complete(
                    bracket, row["match_no"], row["reported_winner_id"], resolved_by="auto"
                )
                confirmed.append({"slug": bracket["slug"], "match_no": row["match_no"]})
            except Exception as e:
                logger.error(
                    "Auto-confirm failed for %s match %s: %s",
                    bracket["slug"],
                    row["match_no"],
                    e,
                )
        return confirmed

    # -- Decklists ------------------------------------------------

    def eliminated_seeds(self, bracket_id: int) -> set:
        """Seeds that have lost a match, so their deck is safe to show."""
        eliminated = set()
        for match in self._repo.get_matches(bracket_id):
            if match["state"] != "complete" or match["winner_seed"] is None:
                continue
            for slot in (1, 2):
                seed = match[f"p{slot}_seed"]
                if seed is not None and seed != match["winner_seed"]:
                    eliminated.add(seed)
        return eliminated

    def submit_deck(
        self,
        slug: str,
        deck_url: str,
        actor_id: str,
        seed: int | None = None,
        is_admin: bool = False,
    ) -> dict:
        """Attach a decklist to an entrant.

        A player may only submit their own; an admin submits for any seat by
        passing the seed.
        """
        bracket = self._repo.get_bracket(slug=slug)
        if not bracket:
            raise BracketError("Bracket not found")
        if bracket["status"] == "draft":
            raise BracketError("Decks can be submitted once the bracket is published")

        entrants = self._repo.get_entrants(bracket["bracket_id"])
        if is_admin and seed is not None:
            entrant = next((e for e in entrants if e["seed"] == int(seed)), None)
        else:
            entrant = next(
                (e for e in entrants if str(e.get("user_id") or "") == str(actor_id)), None
            )
        if not entrant:
            raise BracketError("You are not in this bracket")

        deck_url = (deck_url or "").strip()
        if not deck_url:
            raise BracketError("A deck link is required")

        if is_draftsorcery_url(deck_url):
            # Limited players draft on DraftSorcery; its decks have no name.
            deck = fetch_draftsorcery_deck(deck_url) or {}
            if deck:
                deck["name"] = "DraftSorcery deck"
        else:
            raw = self._curiosa.fetch_deck_data(deck_url)
            try:
                deck = deck_store.loads(raw)
            except (TypeError, ValueError):
                deck = {}
        if not deck:
            raise BracketError("Could not read that deck - check the link is a public deck")

        avatar_list = deck.get("avatar") or []
        avatar_name = avatar_list[0].get("name") if avatar_list else None

        self._repo.upsert_deck(
            bracket["bracket_id"],
            entrant["seed"],
            {
                "user_id": entrant.get("user_id"),
                "deck_url": deck_url,
                "deck_name": deck.get("name"),
                "avatar_name": avatar_name,
                "deck_json": json.dumps(deck),
                "submitted_by": str(actor_id),
            },
        )
        # The last decklist in reveals the pairings and sends them out.
        try:
            self._reveal_if_ready(bracket["bracket_id"])
        except Exception as e:
            logger.error("Bracket %s: could not reveal pairings: %s", slug, e)

        return {
            "seed": entrant["seed"],
            "display_name": entrant["display_name"],
            "deck_name": deck.get("name"),
            "avatar_name": avatar_name,
        }

    def get_deck_roster(self, slug: str, viewer_id=None, is_admin: bool = False) -> dict | None:
        """Every entrant, whether they have submitted, and who can see it.

        A deck stays hidden until its owner is knocked out or the bracket is
        over - other than to the player themselves and to admins.
        """
        bracket = self._repo.get_bracket(slug=slug)
        if not bracket:
            return None
        if bracket["status"] == "draft" and not is_admin:
            return None

        entrants = self._repo.get_entrants(bracket["bracket_id"])
        decks = {d["seed"]: d for d in self._repo.get_decks(bracket["bracket_id"])}
        eliminated = self.eliminated_seeds(bracket["bracket_id"])
        finished = bracket["status"] == "complete"
        viewer_id = str(viewer_id) if viewer_id else None

        players = []
        for entrant in entrants:
            deck = decks.get(entrant["seed"])
            is_out = entrant["seed"] in eliminated
            is_owner = viewer_id is not None and str(entrant.get("user_id") or "") == viewer_id
            visible = bool(deck) and (is_admin or is_owner or is_out or finished)

            # Say *why* a deck can be seen, not just that it can. A player
            # looking at their own row would otherwise read "revealed" and
            # think the whole server could see it.
            if not deck:
                visibility = "none"
            elif is_out or finished:
                visibility = "public"
            elif is_owner:
                visibility = "owner"
            elif is_admin:
                visibility = "admin"
            else:
                visibility = "hidden"

            players.append(
                {
                    "seed": entrant["seed"],
                    "user_id": entrant.get("user_id"),
                    "display_name": entrant["display_name"],
                    "avatar": entrant.get("avatar"),
                    "provider": entrant.get("provider"),
                    "picture_url": entrant.get("picture_url"),
                    "eliminated": is_out,
                    "has_deck": bool(deck),
                    "deck_visible": visible,
                    "visibility": visibility,
                    "deck_url": deck["deck_url"] if (deck and visible) else None,
                    "deck_name": deck["deck_name"] if (deck and visible) else None,
                    "avatar_name": deck["avatar_name"] if (deck and visible) else None,
                    "submitted_at": deck["submitted_at"] if deck else None,
                    "can_submit": is_owner and bracket["status"] == "published",
                }
            )

        self._use_site_names(players, [])

        return {
            "bracket": {
                "slug": bracket["slug"],
                "name": bracket["name"],
                "status": bracket["status"],
            },
            "players": players,
            "submitted": len([p for p in players if p["has_deck"]]),
            "missing": len([p for p in players if not p["has_deck"]]),
        }

    def get_deck(self, slug: str, seed: int, viewer_id=None, is_admin: bool = False) -> dict:
        """One entrant's decklist, if the viewer is allowed to see it."""
        roster = self.get_deck_roster(slug, viewer_id=viewer_id, is_admin=is_admin)
        if roster is None:
            raise BracketError("Bracket not found")

        player = next((p for p in roster["players"] if p["seed"] == int(seed)), None)
        if not player:
            raise BracketError("Not in this bracket")
        if not player["has_deck"]:
            raise BracketError("No deck submitted")
        if not player["deck_visible"]:
            raise BracketError("This deck stays hidden until the player is knocked out")

        bracket = self._repo.get_bracket(slug=slug)
        stored = self._repo.get_deck(bracket["bracket_id"], int(seed))
        try:
            deck = deck_store.loads(stored["deck_json"] or "{}")
        except (TypeError, ValueError):
            deck = {}

        # Curiosa stores absolute CDN urls, which /card-images cannot serve.
        # Resolve every card against the site's own image set instead.
        for section in ("avatar", "spellbook", "atlas", "sideboard"):
            attach_images(deck.get(section))

        return {"player": player, "deck": deck}

    def delete_deck(self, slug: str, seed: int) -> bool:
        bracket = self._repo.get_bracket(slug=slug)
        if not bracket:
            raise BracketError("Bracket not found")
        return self._repo.delete_deck(bracket["bracket_id"], int(seed))

    # -- Finishes -------------------------------------------------

    # A placement is the position a single-elimination finish is worth: losing
    # the final is 2nd, the semis 3rd, the quarters 5th, and so on.
    FINISH_LABELS = ((1, "Champion"), (2, "Finalist"), (4, "Top 4"), (8, "Top 8"))

    @staticmethod
    def finish_label(placement: int | None, format: str | None = None) -> str | None:
        """What a placement is called. Anything deeper simply made the cut.

        Limited and underdog finishes say so: "Limited Champion",
        "Underdog Top 4".
        """
        if not placement:
            return None
        label = "Top cut"
        for limit, name in BracketService.FINISH_LABELS:
            if placement <= limit:
                label = name
                break
        if format == "limited":
            return f"Limited {label[0].upper()}{label[1:]}"
        if format == "underdog":
            return f"Underdog {label[0].upper()}{label[1:]}"
        return label

    def placements(self, bracket_id: int) -> dict:
        """{seed: placement} for everyone whose run has ended.

        Players still alive have no placement yet, so they are left out.
        """
        matches = self._repo.get_matches(bracket_id)
        rounds = [m["round"] for m in matches if m["state"] != "empty"]
        if not rounds:
            return {}
        last_round = max(rounds)

        placements = {}
        for match in matches:
            if match["state"] != "complete" or match["winner_seed"] is None:
                continue
            for slot in (1, 2):
                seed = match[f"p{slot}_seed"]
                if seed is None or seed == match["winner_seed"]:
                    continue
                # Knocked out in round r of an R-round bracket.
                placements[seed] = 2 ** (last_round - match["round"]) + 1

            if match["round"] == last_round:
                placements[match["winner_seed"]] = 1

        return placements

    def _deck_avatars(self, bracket_id) -> dict:
        """{seed: Avatar name} from the decks entered in a bracket."""
        try:
            return self._repo.get_deck_avatars(bracket_id)
        except Exception:  # an older database without bracket_decks
            logger.debug("bracket decks unavailable for %s", bracket_id, exc_info=True)
            return {}

    def get_player_marks(self) -> dict:
        """Postseason honours per player, for showing beside their name.

        Only finished brackets count - a run that is still going has not been
        placed yet. The name colour and yurts (wins, best) come from the
        constructed top cut; Limited finishes are counted separately under
        limited_wins / limited_best, and underdog finishes under
        underdog_wins / underdog_best. Every finish of either kind is in
        entries, with "finish" naming it without the Limited prefix.
        """
        marks = {}
        for bracket in self._repo.list_brackets(published_only=True):
            # Community brackets are players' own events, not Summit honours.
            if bracket["status"] != "complete" or is_community(bracket):
                continue

            # The underdog bracket keeps its own count too, so the name colour
            # and yurts stay the season top cut's.
            wins_key, best_key = (
                ("limited_wins", "limited_best") if is_limited(bracket)
                else ("underdog_wins", "underdog_best") if is_underdog(bracket)
                else ("wins", "best")
            )
            placements = self.placements(bracket["bracket_id"])
            # The Avatar each entrant played (finished brackets only), for
            # the profile trophy shelf's background art
            deck_avatars = self._deck_avatars(bracket["bracket_id"])
            entrants = self._repo.get_entrants(bracket["bracket_id"])
            for entrant in entrants:
                user_id = str(entrant.get("user_id") or "")
                placement = placements.get(entrant["seed"])
                if not user_id or not placement:
                    continue

                entry = marks.setdefault(
                    user_id,
                    {
                        "wins": 0, "best": None, "limited_wins": 0, "limited_best": None,
                        "underdog_wins": 0, "underdog_best": None, "entries": [],
                    },
                )
                if placement == 1:
                    entry[wins_key] += 1
                if entry[best_key] is None or placement < entry[best_key]:
                    entry[best_key] = placement
                entry["entries"].append(
                    {
                        "slug": bracket["slug"],
                        "name": bracket["name"],
                        "format": bracket.get("format") or "constructed",
                        "placement": placement,
                        "label": self.finish_label(placement, bracket.get("format")),
                        "finish": self.finish_label(placement),
                        # How many played, so the trophy shelf can say "5th-8th of 16"
                        "size": len(entrants),
                        "avatar": deck_avatars.get(entrant["seed"]),
                    }
                )

        for entry in marks.values():
            entry["best_label"] = self.finish_label(entry["best"])
            entry["limited_best_label"] = self.finish_label(entry["limited_best"], "limited")
            entry["underdog_best_label"] = self.finish_label(entry["underdog_best"], "underdog")
        return marks

    def get_player_postseason(self, user_id) -> list[dict]:
        """Every bracket this player has been in, newest first."""
        user_id = str(user_id)
        out = []

        for bracket in self._repo.list_brackets(published_only=True):
            if is_community(bracket):
                continue  # The Postseason tab is the Summit's own top cuts
            entrants = self._repo.get_entrants(bracket["bracket_id"])
            entrant = next(
                (e for e in entrants if str(e.get("user_id") or "") == user_id), None
            )
            if not entrant:
                continue

            placement = self.placements(bracket["bracket_id"]).get(entrant["seed"])
            matches = self._repo.get_matches(bracket["bracket_id"])
            wins = len(
                [m for m in matches if m["state"] == "complete" and str(m["winner_user_id"] or "") == user_id]
            )
            losses = len(
                [
                    m
                    for m in matches
                    if m["state"] == "complete"
                    and m["winner_user_id"]
                    and str(m["winner_user_id"]) != user_id
                    and user_id in (str(m["p1_user_id"] or ""), str(m["p2_user_id"] or ""))
                ]
            )

            decks = {d["seed"]: d for d in self._repo.get_decks(bracket["bracket_id"])}
            own_deck = decks.get(entrant["seed"]) or {}

            out.append(
                {
                    "slug": bracket["slug"],
                    "name": bracket["name"],
                    "format": bracket.get("format") or "constructed",
                    "status": bracket["status"],
                    "entrants": bracket["entrant_count"],
                    "seed": entrant["seed"],
                    "placement": placement,
                    "label": self.finish_label(placement, bracket.get("format")) or "Still in",
                    "finish": self.finish_label(placement),
                    "wins": wins,
                    "losses": losses,
                    "played_at": bracket["published_at"] or bracket["created_at"],
                    "avatar": own_deck.get("avatar_name"),
                    "run": [] if self.pairings_hidden(bracket) else self._player_run(matches, entrant["seed"], decks),
                }
            )

        return out

    @staticmethod
    def _player_run(matches: list[dict], seed: int, decks: dict) -> list[dict]:
        """One player's games in a bracket, round by round: who, on what, and how it went."""
        run = []
        for m in sorted(matches, key=lambda m: (m["round"], m["position"])):
            if seed not in (m["p1_seed"], m["p2_seed"]):
                continue
            mine = 1 if m["p1_seed"] == seed else 2
            opp_seed = m["p2_seed"] if mine == 1 else m["p1_seed"]
            if m["state"] == "bye" or opp_seed is None:
                result = "bye" if m["state"] in ("bye", "complete") else "waiting"
            elif m["state"] == "complete":
                result = "win" if m["winner_seed"] == seed else "loss"
            else:
                result = "pending"
            run.append(
                {
                    "match_no": m["match_no"],
                    "round": m["round"],
                    "round_title": m["round_title"] or f"Round {m['round']}",
                    "result": result,
                    "opponent_seed": opp_seed,
                    "opponent_name": (m["p2_name"] if mine == 1 else m["p1_name"]) if opp_seed else None,
                    "opponent_user_id": (m["p2_user_id"] if mine == 1 else m["p1_user_id"]) if opp_seed else None,
                    "opponent_avatar": (decks.get(opp_seed) or {}).get("avatar_name") if opp_seed else None,
                }
            )
        return run

    # -- Top 8 page ----------------------------------------------

    TOP8_PHASE = "SingleElimination"

    def publish_to_top8(self, bracket_id: int) -> dict:
        """Write a finished bracket out as an event on the Top 8 page.

        Decklists go in finishing order - champion, finalist, the two semifinal
        losers, then the quarterfinal losers, ties broken by seed - with the
        first eight as the top 8 and anyone further down as the rest of the
        field. The bracket games become the event's match history.

        Running it again rewrites the same event, so a corrected result
        carries through without losing the rating or description an admin has
        given the event since.
        """
        bracket = self._repo.get_bracket(bracket_id=bracket_id)
        if not bracket:
            raise BracketError("Bracket not found")
        if bracket["status"] != "complete":
            raise BracketError("Only a finished bracket can go on the Top 8 page")
        if is_limited(bracket):
            # The Top 8 page (and Deck Archetypes from it) is constructed only.
            raise BracketError("Limited brackets don't go on the Top 8 page")
        if is_community(bracket):
            raise BracketError("Community brackets don't go on the Top 8 page")
        if is_underdog(bracket):
            # A field picked by avatar, not by results, would skew the meta.
            raise BracketError("The underdog bracket doesn't go on the Top 8 page")

        entrants = self._repo.get_entrants(bracket_id)
        stored_decks = {d["seed"]: d for d in self._repo.get_decks(bracket_id)}
        placements = self.placements(bracket_id)
        names = self._site_names([e.get("user_id") for e in entrants])

        def name_of(entrant):
            return names.get(str(entrant.get("user_id") or "")) or entrant["display_name"]

        decks = {}
        for entrant in entrants:
            stored = stored_decks.get(entrant["seed"])
            try:
                deck = deck_store.loads(stored["deck_json"] or "{}") if stored else {}
            except (TypeError, ValueError):
                deck = {}
            if deck:
                # The page lists decks by player, and the Curiosa username is
                # whoever built the list - so use the name the site knows them by.
                deck["username"] = name_of(entrant)
                decks[entrant["seed"]] = deck

        if not decks:
            raise BracketError("Nobody in this bracket has a decklist to show")

        unplaced = len(entrants) + 1
        ranked = sorted(
            (e for e in entrants if e["seed"] in decks),
            key=lambda e: (placements.get(e["seed"], unplaced), e["seed"]),
        )
        lists = [decks[e["seed"]] for e in ranked]
        top8, rest = lists[:8], lists[8:]

        events = self._events_repo
        folder = bracket.get("event_folder")
        existing = events._validate_event_folder(folder) if folder else None
        if existing is not None and existing.exists():
            result = events.update_event_decks(folder, "top8", top8, "replace")
            if result.get("success") and rest:
                result = events.update_event_decks(folder, "all", rest, "replace")
        else:
            folder = self._top8_folder_name(bracket, events)
            result = events.create_event(folder, top8, rest or None)
        if not result.get("success"):
            raise BracketError(result.get("error") or "Could not write the Top 8 event")

        finished = (bracket.get("completed_at") or datetime.now().isoformat())[:10]
        events.update_event_metadata(folder, name=bracket["name"], event_date=finished)
        events.save_match_history(
            folder, self._top8_match_history(bracket, entrants, decks, name_of)
        )
        self._repo.set_event_folder(bracket_id, folder)

        return {"folder": folder, "top8": len(top8), "rest": len(rest)}

    def _add_to_top8(self, bracket_id: int):
        """Publish to the Top 8 page as the final settles, without risking it."""
        bracket = self._repo.get_bracket(bracket_id=bracket_id)
        if is_limited(bracket) or is_underdog(bracket) or is_community(bracket):
            return
        try:
            self.publish_to_top8(bracket_id)
        except Exception as e:
            logger.error(
                "Bracket %s finished but could not go on the Top 8 page: %s",
                bracket_id, e, exc_info=True,
            )

    @staticmethod
    def _top8_folder_name(bracket: dict, events) -> str:
        """A folder name the events page accepts, dated the way the others are."""
        base = re.sub(r"[^a-zA-Z0-9 _\-']+", " ", bracket["name"] or "")
        base = re.sub(r"\s+", " ", base).strip() or f"Bracket {bracket['bracket_id']}"
        finished = datetime.fromisoformat(
            bracket.get("completed_at") or datetime.now().isoformat()
        )
        base = f"{base} {finished.month}-{finished.day}-{finished.year}"

        folder, suffix = base, 2
        while (events._events_dir / folder).exists():
            folder = f"{base} {suffix}"
            suffix += 1
        return folder

    def _top8_match_history(self, bracket, entrants, decks, name_of) -> dict:
        """The bracket games, shaped like an imported sorcerytcg.com history."""
        by_seed = {e["seed"]: e for e in entrants}

        def person(seed):
            entrant = by_seed.get(seed)
            return {
                "display_name": name_of(entrant) if entrant else "Unknown",
                "username": "",
                "deck_id": (decks.get(seed) or {}).get("id", ""),
                "profile_image": "",
            }

        players = {}
        for match in self._repo.get_matches(bracket["bracket_id"]):
            if match["state"] != "complete" or match["winner_seed"] is None:
                continue
            for slot, other in ((1, 2), (2, 1)):
                seed = match[f"p{slot}_seed"]
                entry = players.setdefault(
                    seed, {**person(seed), "wins": 0, "losses": 0, "draws": 0, "matches": []}
                )
                won = seed == match["winner_seed"]
                entry["wins" if won else "losses"] += 1
                entry["matches"].append(
                    {
                        "round": match["round"],
                        "phase": self.TOP8_PHASE,
                        "result": "Win" if won else "Loss",
                        "is_bye": False,
                        "opponent": person(match[f"p{other}_seed"]),
                    }
                )

        for entry in players.values():
            entry["matches"].sort(key=lambda m: m["round"], reverse=True)

        return {
            "event_id": f"bracket-{bracket['bracket_id']}",
            "event_url": "",
            "event_title": bracket["name"],
            "bracket_slug": bracket["slug"],
            "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "players": list(players.values()),
            "errors": [],
        }

    # -- Play Sorcery Online tables ------------------------------------

    def open_table(self, slug: str, match_no: int, user_id: str) -> dict:
        """Open (or re-open) the Play Sorcery Online table for a pairing.

        Both decks are preloaded, so both players must have submitted one. The
        table is provisioned once and each player is handed only their own seat.
        """
        bracket, match = self._require_live_match(slug, match_no)
        user_id = str(user_id)

        if user_id not in (str(match["p1_user_id"] or ""), str(match["p2_user_id"] or "")):
            raise BracketError("Only the two players in this match can open the table")
        if match["state"] in ("complete", "bye"):
            raise BracketError("This match is already settled")

        on_p1 = user_id == str(match["p1_user_id"] or "")

        # Already provisioned: hand back this player's seat rather than asking
        # Play Sorcery Online for a second table.
        if match["table_provisioned_at"]:
            seat = match["table_p1_url"] if on_p1 else match["table_p2_url"]
            if seat:
                return {"game_url": seat, "reused": True}

        decks = {d["seed"]: d for d in self._repo.get_decks(bracket["bracket_id"])}
        missing = [
            match[f"p{slot}_name"] for slot in (1, 2) if match[f"p{slot}_seed"] not in decks
        ]
        if missing:
            raise BracketError(
                f"{' and '.join(missing)} still need to submit a decklist before the table opens"
            )

        names = self._site_names([match[f"p{slot}_user_id"] for slot in (1, 2)])
        players = [
            {
                "user_id": match[f"p{slot}_user_id"],
                "display_name": names.get(str(match[f"p{slot}_user_id"] or ""))
                or match[f"p{slot}_name"],
                "deck_url": decks[match[f"p{slot}_seed"]]["deck_url"],
            }
            for slot in (1, 2)
        ]
        if not all(p["user_id"] for p in players):
            raise BracketError("Both players need a site account to open a table")

        try:
            pairing_id = f"bracket-{bracket['bracket_id']}-m{match_no}"
            if is_limited(bracket):
                table = provision_match_table(
                    pairing_id, players, queue_type=LIMITED_BRACKET_QUEUE_TYPE
                )
            else:
                table = provision_match_table(pairing_id, players)
        except TableUnavailable as e:
            raise BracketError(str(e)) from e

        seats = table.get("seats") or {}
        fields = {
            "table_provisioned_at": datetime.now().isoformat(),
            "table_p1_url": seats.get(str(match["p1_user_id"])),
            "table_p2_url": seats.get(str(match["p2_user_id"])),
        }

        # Play Sorcery Online hands back the replay url with the table. It only
        # serves a recording once a game has been saved, but the link itself is
        # stable, so keep it now and let the usual rule decide when to show it.
        # An admin who has already filed one keeps theirs.
        replay_url = table.get("replay_url")
        if replay_url and not match.get("replay_url"):
            fields["replay_url"] = replay_url
            fields["replay_added_by"] = "sorcery-online"
            fields["replay_added_at"] = datetime.now().isoformat()

        self._repo.update_match(bracket["bracket_id"], match_no, fields)

        return {
            "game_url": seats.get(str(user_id)),
            "reused": False,
        }

    # -- Replays --------------------------------------------------

    REPLAY_HOSTS = ("playsorceryonline.com", "playsorcery.online")

    def set_replay(self, slug: str, match_no: int, replay_url: str, admin_id: str) -> dict:
        """Attach a Play Sorcery Online replay to a match. Public when the bracket ends."""
        bracket, match = self._require_live_match(slug, match_no)

        replay_url = (replay_url or "").strip()
        if not replay_url:
            raise BracketError("A replay link is required")

        host = (urlparse(replay_url).hostname or "").lower().removeprefix("www.")
        if host not in self.REPLAY_HOSTS:
            raise BracketError("Replay links have to be Play Sorcery Online links")

        self._repo.update_match(
            bracket["bracket_id"],
            match_no,
            {
                "replay_url": replay_url,
                "replay_added_by": str(admin_id),
                "replay_added_at": datetime.now().isoformat(),
            },
        )
        return {"replay_url": replay_url, "public": bracket["status"] == "complete"}

    def clear_replay(self, slug: str, match_no: int) -> bool:
        bracket, match = self._require_live_match(slug, match_no)
        if not match["replay_url"]:
            return False
        self._repo.update_match(
            bracket["bracket_id"],
            match_no,
            {"replay_url": None, "replay_added_by": None, "replay_added_at": None},
        )
        return True

    # -- Internals ------------------------------------------------

    def _require_live_match(self, slug: str, match_no: int):
        bracket = self._repo.get_bracket(slug=slug)
        if not bracket:
            raise BracketError("Bracket not found")
        if bracket["status"] == "draft":
            raise BracketError("This bracket has not been published yet")

        match = self._repo.get_match(bracket["bracket_id"], int(match_no))
        if not match:
            raise BracketError("Match not found")
        if not _is_playable(match) and match["state"] != "complete":
            raise BracketError("Both players are not decided yet")
        return bracket, match

    def _complete(self, bracket: dict, match_no: int, winner_user_id: str, resolved_by: str):
        """Record a winner and push them into the next round."""
        bracket_id = bracket["bracket_id"]
        matches = {m["match_no"]: m for m in self._repo.get_matches(bracket_id)}
        match = matches[match_no]

        winner_user_id = str(winner_user_id)
        if winner_user_id == str(match["p1_user_id"]):
            winner_seed = match["p1_seed"]
        elif winner_user_id == str(match["p2_user_id"]):
            winner_seed = match["p2_seed"]
        else:
            raise BracketError("The winner has to be one of the two players")

        match.update(
            {
                "state": "complete",
                "winner_user_id": winner_user_id,
                "winner_seed": winner_seed,
            }
        )
        self._repo.update_match(
            bracket_id,
            match_no,
            {
                "state": "complete",
                "winner_user_id": winner_user_id,
                "winner_seed": winner_seed,
                "resolved_by": resolved_by,
                "resolved_at": datetime.now().isoformat(),
                "expires_at": None,
            },
        )

        if is_limited(bracket):
            # Limited bracket games count toward Limited lifetime ELO.
            self._record_limited_match(bracket, match)
        elif not is_community(bracket):
            # Top cut games are history only: no ELO moves, on any ladder.
            # A community constructed game stays on its bracket page only.
            self._record_match(bracket, match)

        parent = advance_winner(match, matches)
        if parent:
            self._repo.update_match(
                bracket_id,
                parent["match_no"],
                {
                    f"p{match['next_slot']}_seed": winner_seed,
                    f"p{match['next_slot']}_user_id": winner_user_id,
                    f"p{match['next_slot']}_name": winner_name(match),
                },
            )
            if parent["p1_user_id"] and parent["p2_user_id"]:
                self._announce_pairing(bracket, parent)
        else:
            # No next match means that was the final.
            self._repo.set_status(bracket_id, "complete")
            self._add_to_top8(bracket_id)

    def _announce_pairing(self, bracket: dict, match: dict):
        """Announce one newly filled match."""
        if self.pairings_hidden(self._repo.get_bracket(bracket_id=bracket["bracket_id"])):
            return  # Sent with the rest once the last decklist is in
        self._send_pairings(bracket, [self._claim_pairing(bracket, match)])

    def _announce_open_matches(self, bracket_id: int, match_nos=None):
        """Announce every match (or just `match_nos`) waiting to be played, together."""
        try:
            bracket = self._repo.get_bracket(bracket_id=bracket_id)
            if self.pairings_hidden(bracket):
                return  # Sent with the rest once the last decklist is in
            claimed = [
                self._claim_pairing(bracket, match)
                for match in self._repo.get_matches(bracket_id)
                if (match_nos is None or match["match_no"] in match_nos)
                and match["state"] not in ("bye", "complete", "empty")
                and match["p1_user_id"] and match["p2_user_id"]
            ]
            self._send_pairings(bracket, claimed)
        except Exception as e:
            logger.error("Bracket %s: could not announce pairings: %s", bracket_id, e)

    def _claim_pairing(self, bracket: dict, match: dict) -> dict | None:
        """The message for a pairing not yet announced, or None.

        Each pairing is announced once: an admin re-entering the same result
        clears and refills the seat, but the same two players are not told
        again.
        """
        try:
            pairing = "|".join(sorted((str(match["p1_user_id"]), str(match["p2_user_id"]))))
            if not self._repo.claim_pairing_announcement(
                bracket["bracket_id"], match["match_no"], pairing
            ):
                return None
            return self._pairing_payload(bracket, match)
        except Exception as e:
            logger.error(
                "Bracket %s match %s: could not announce the pairing: %s",
                bracket.get("slug"), match.get("match_no"), e,
            )
            return None

    def _send_pairings(self, bracket: dict, pairings: list):
        """Hand new pairings to the bot: it DMs the players and posts them in
        the Top Cut channel. Sent from a background thread, and never allowed
        to fail the result or publish that produced them."""
        pairings = [p for p in pairings if p]
        if not pairings:
            return
        batch = {
            "bracket_name": bracket["name"],
            "format": bracket.get("format") or "constructed",
            # The bot DMs a community bracket's players but keeps it out of
            # the Top Cut channels.
            "community": is_community(bracket),
            "bracket_url": pairings[0]["bracket_url"],
            "pairings": pairings,
        }
        try:
            if self._pairing_notifier:
                self._pairing_notifier(batch)
                return
            threading.Thread(target=_send_pairing_to_bot, args=(batch,), daemon=True).start()
        except Exception as e:
            logger.error("Bracket %s: could not send pairings: %s", bracket.get("slug"), e)

    def _pairing_payload(self, bracket: dict, match: dict) -> dict:
        ids = [str(match["p1_user_id"]), str(match["p2_user_id"])]
        names = self._site_names(ids)
        decks = {d["seed"]: d for d in self._repo.get_decks(bracket["bracket_id"])}
        seats = [
            {
                "user_id": ids[0],
                "name": names.get(ids[0]) or match["p1_name"],
                "seed": match["p1_seed"],
                "deck_submitted": bool((decks.get(match["p1_seed"]) or {}).get("deck_url")),
            },
            {
                "user_id": ids[1],
                "name": names.get(ids[1]) or match["p2_name"],
                "seed": match["p2_seed"],
                "deck_submitted": bool((decks.get(match["p2_seed"]) or {}).get("deck_url")),
            },
        ]
        site = (os.environ.get("PUBLIC_SITE_URL") or PUBLIC_SITE_URL).rstrip("/")
        return {
            "bracket_name": bracket["name"],
            "format": bracket.get("format") or "constructed",
            "community": is_community(bracket),
            "round_title": match["round_title"],
            "match_no": match["match_no"],
            "first_round": match.get("round") == 1,
            "bracket_url": f"{site}/brackets/{bracket['slug']}",
            "players": [
                {**seat, "opponent": other}
                for seat, other in ((seats[0], seats[1]), (seats[1], seats[0]))
            ],
        }

    def _reverse_elo(self, bracket: dict, match: dict):
        try:
            if is_limited(bracket):
                self._reverse_limited_match(bracket, match)
                return
            self._withdraw_match(bracket, match)
            self._refund_elo(bracket, match)
        except Exception as e:
            logger.error(
                "Bracket %s match %s: rating reversal failed: %s",
                bracket.get("slug"), match.get("match_no"), e,
            )

    def _lifetime_is_glicko2(self) -> bool:
        from services import glicko2_season

        conn = self._elo_repo._get_connection()
        try:
            return glicko2_season.lifetime_is_glicko2(conn)
        finally:
            conn.close()

    def _refund_elo(self, bracket: dict, match: dict) -> bool:
        """Give back the lifetime ELO a result moved before top cut stopped counting.

        Bracket games used to be rated; those matches still carry the stored
        change. The flag is cleared first, in one conditional update, so two
        workers running this at once can only refund a match once.
        """
        if not match.get("elo_applied_at"):
            return False

        winner_id = str(match["winner_user_id"] or "")
        if not winner_id:
            return False
        on_p1 = winner_id == str(match["p1_user_id"] or "")
        loser_id = str((match["p2_user_id"] if on_p1 else match["p1_user_id"]) or "")

        if not self._repo.claim_elo_refund(bracket["bracket_id"], match["match_no"]):
            return False
        if self._lifetime_is_glicko2():
            # The Elo lifetime these games moved is frozen as Legacy ELO
            # (Seasons 1-8) and is never recalculated
            self._repo.update_match(
                bracket["bracket_id"], match["match_no"],
                {"winner_elo_change": None, "loser_elo_change": None},
            )
            return True

        elo_repo = self._elo_repo
        for user_id, change in (
            (winner_id, match.get("winner_elo_change") or 0),
            (loser_id, match.get("loser_elo_change") or 0),
        ):
            try:
                current = elo_repo.get_user_elo(user_id)
                if current is None or not change:
                    continue
                elo_repo.set_user_elo(user_id, current - change)
            except Exception as e:
                logger.error("Bracket ELO refund failed for %s: %s", user_id, e)

        self._repo.update_match(
            bracket["bracket_id"],
            match["match_no"],
            {"winner_elo_change": None, "loser_elo_change": None},
        )
        return True

    def refund_applied_elo(self) -> int:
        """Undo the ELO every already-played bracket game moved.

        Runs at startup. Each refunded game's history row is relabelled as a
        top cut game with no rating change. Returns how many were refunded.
        """
        refunded = 0
        for bracket in self._repo.list_brackets(published_only=False):
            if is_limited(bracket):
                continue  # Limited bracket games are meant to be rated
            for match in self._repo.get_matches(bracket["bracket_id"]):
                if not self._refund_elo(bracket, match):
                    continue
                refunded += 1
                row_id = match.get("match_record_id")
                if row_id:
                    self._match_repo.update_match_row(
                        row_id,
                        {
                            "match_comment": self._match_comment(bracket, match),
                            "winner_elo_change": 0,
                            "loser_elo_change": 0,
                            "winner_lifetime_elo_after": None,
                            "loser_lifetime_elo_after": None,
                        },
                        table=self._record_table(match),
                    )
        if refunded:
            logger.info("Refunded ELO for %d bracket matches", refunded)
        return refunded

    def archive_existing_records(self) -> int:
        """Move bracket games logged in the running season into the archive.

        Runs at startup. Bracket games used to be logged to match_records,
        where the running season counts them. Returns how many were moved.
        """
        moved = 0
        for bracket in self._repo.list_brackets(published_only=False):
            if is_limited(bracket):
                continue  # Filed in the Limited archive from the start
            for match in self._repo.get_matches(bracket["bracket_id"]):
                row_id = match.get("match_record_id")
                if not row_id or self._record_table(match) == ARCHIVE_TABLE:
                    continue
                try:
                    new_id = self._match_repo.move_to_archive(
                        row_id, self._archive_fields(bracket)
                    )
                except Exception as e:
                    logger.error(
                        "Bracket %s match %s: could not archive its match: %s",
                        bracket.get("slug"), match.get("match_no"), e,
                    )
                    continue
                if new_id is None:
                    continue  # Already moved, or the row is gone
                self._repo.update_match(
                    bracket["bracket_id"],
                    match["match_no"],
                    {"match_record_id": new_id, "match_record_table": ARCHIVE_TABLE},
                )
                moved += 1
        if moved:
            logger.info("Moved %d bracket matches into the match archive", moved)
        return moved

    @staticmethod
    def _record_table(match: dict) -> str:
        """Where a bracket match's history row lives; older ones are in match_records."""
        return match.get("match_record_table") or "match_records"

    def _archive_event_id(self, bracket: dict) -> int:
        """The season a bracket's games are filed under in the archive.

        A postseason bracket belongs to the season that just ended: the event
        it was seeded from when that has ended, otherwise the most recent
        ended event. Only with no ended event at all does it fall back to the
        seeding event or the running one.
        """
        try:
            events = self._elo_repo.get_all_events()
        except Exception as e:
            logger.warning("Bracket archive: could not read events: %s", e)
            events = []
        named = next(
            (e for e in events if e["event_name"] == bracket.get("elo_event_name")), None
        )
        if named and not named["is_active"]:
            return named["event_id"]
        ended = [e for e in events if not e["is_active"]]
        if ended:
            return max(ended, key=lambda e: (e["end_date"] or "", e["event_id"]))["event_id"]
        if named:
            return named["event_id"]
        return events[0]["event_id"] if events else 0

    def _archive_fields(self, bracket: dict) -> dict:
        return {
            "event_id": self._archive_event_id(bracket),
            "archived_at": datetime.now().isoformat(),
            "source": self.MATCH_SOURCE,
        }

    @staticmethod
    def _match_comment(bracket: dict, match: dict) -> str:
        if is_community(bracket):
            kind = "Limited bracket game" if is_limited(bracket) else "Bracket game"
        else:
            kind = (
                "Limited top cut game" if is_limited(bracket)
                else "Underdog bracket game" if is_underdog(bracket)
                else "Top cut game"
            )
        return f"{kind} - {bracket['name']} - {match['round_title']}"

    MATCH_SOURCE = "Bracket"

    def _record_match(self, bracket: dict, match: dict):
        """Log a settled bracket game as a played match.

        It counts toward the players' history and record, but is a top cut
        game: no ELO moves, and the match notes say so. It is filed straight
        into the match archive under the season the bracket followed, so the
        running season never counts it. The decks are the ones submitted to
        the bracket.
        """
        try:
            if match.get("match_record_id"):
                return

            stored = self._repo.get_match(bracket["bracket_id"], match["match_no"])
            winner_id = str(stored["winner_user_id"] or "")
            if not winner_id:
                return
            on_p1 = winner_id == str(stored["p1_user_id"] or "")
            loser_id = str((stored["p2_user_id"] if on_p1 else stored["p1_user_id"]) or "")
            if not loser_id:
                return

            decks = {d["seed"]: d for d in self._repo.get_decks(bracket["bracket_id"])}
            winner_deck = decks.get(stored["p1_seed"] if on_p1 else stored["p2_seed"]) or {}
            loser_deck = decks.get(stored["p2_seed"] if on_p1 else stored["p1_seed"]) or {}

            elo_repo = self._elo_repo
            # Under the name the player goes by now, not the one the bracket
            # was seeded with.
            names = self._site_names([winner_id, loser_id])
            row_id = self._match_repo.insert_match(
                {
                    "reporter_id": stored.get("resolved_by"),
                    "winner_id": winner_id,
                    "winner_display_name": names.get(winner_id)
                    or (stored["p1_name"] if on_p1 else stored["p2_name"]),
                    "losser_id": loser_id,
                    "losser_display_name": names.get(loser_id)
                    or (stored["p2_name"] if on_p1 else stored["p1_name"]),
                    "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "match_comment": self._match_comment(bracket, stored),
                    "curiosa_url_winner": winner_deck.get("deck_url"),
                    "curiosa_url_loser": loser_deck.get("deck_url"),
                    "json_deck_data_winner": winner_deck.get("deck_json"),
                    "json_deck_data_loser": loser_deck.get("deck_json"),
                    "winner_elo_change": 0,
                    "loser_elo_change": 0,
                    "winner_lifetime_elo_after": elo_repo.get_user_elo(winner_id),
                    "loser_lifetime_elo_after": elo_repo.get_user_elo(loser_id),
                    "match_type": "ranked",
                    **self._archive_fields(bracket),
                },
                table=ARCHIVE_TABLE,
            )
            self._repo.update_match(
                bracket["bracket_id"],
                match["match_no"],
                {"match_record_id": row_id, "match_record_table": ARCHIVE_TABLE},
            )
        except Exception as e:
            logger.error(
                "Bracket %s match %s: could not log the match, result still stands: %s",
                bracket.get("slug"), match.get("match_no"), e,
            )

    def _limited_event_id(self, bracket: dict) -> int:
        """The Limited season a Limited bracket's games are filed under.

        Same rule as the constructed archive: the season it was seeded from
        once that has ended, otherwise the latest ended Limited season. A
        community bracket belongs to no season, so no season's standings
        count its games; lifetime records still do.
        """
        if is_community(bracket):
            return NO_SEASON_EVENT_ID
        try:
            events = limited_repo.get_limited_events()
        except Exception as e:
            logger.warning("Limited bracket archive: could not read seasons: %s", e)
            events = []
        named = next(
            (e for e in events if e["event_name"] == bracket.get("elo_event_name")), None
        )
        if named and not named["is_active"]:
            return named["event_id"]
        ended = [e for e in events if not e["is_active"]]
        if ended:
            return max(ended, key=lambda e: (e["end_date"] or "", e["event_id"]))["event_id"]
        if named:
            return named["event_id"]
        return events[0]["event_id"] if events else 0

    def _record_limited_match(self, bracket: dict, match: dict):
        """Rate a settled Limited bracket game and log it to Limited history.

        Both players' lifetime Limited ELO moves, worked out from their
        lifetime ratings with the Limited queue's K. Season Limited ELO is
        left alone: the season is over. The game is filed in the Limited
        archive under the season the bracket followed, with the change, so
        undoing the result can give the points back.
        """
        try:
            stored = self._repo.get_match(bracket["bracket_id"], match["match_no"])
            winner_id = str(stored["winner_user_id"] or "")
            if not winner_id:
                return
            on_p1 = winner_id == str(stored["p1_user_id"] or "")
            loser_id = str((stored["p2_user_id"] if on_p1 else stored["p1_user_id"]) or "")
            if not loser_id:
                return
            # Claimed first, so a result confirmed twice is only rated once.
            if not self._repo.claim_elo_apply(bracket["bracket_id"], match["match_no"]):
                return

            names = self._site_names([winner_id, loser_id])
            winner_name = names.get(winner_id) or (stored["p1_name"] if on_p1 else stored["p2_name"])
            loser_name = names.get(loser_id) or (stored["p2_name"] if on_p1 else stored["p1_name"])

            winner_key, loser_key = _limited_user_id(winner_id), _limited_user_id(loser_id)
            winner_elo = limited_repo.get_limited_lifetime_elo(winner_key)
            loser_elo = limited_repo.get_limited_lifetime_elo(loser_key)
            winner_change = _limited_elo(winner_elo, loser_elo, True) - winner_elo
            loser_change = _limited_elo(loser_elo, winner_elo, False) - loser_elo
            limited_repo.adjust_limited_lifetime_elo(winner_key, winner_name, winner_change)
            limited_repo.adjust_limited_lifetime_elo(loser_key, loser_name, loser_change)
            self._repo.update_match(
                bracket["bracket_id"],
                match["match_no"],
                {"winner_elo_change": winner_change, "loser_elo_change": loser_change},
            )

            decks = {d["seed"]: d for d in self._repo.get_decks(bracket["bracket_id"])}
            winner_deck = decks.get(stored["p1_seed"] if on_p1 else stored["p2_seed"]) or {}
            loser_deck = decks.get(stored["p2_seed"] if on_p1 else stored["p1_seed"]) or {}
            row_id = limited_repo.insert_limited_archive_match(
                self._limited_event_id(bracket),
                {
                    "reporter_id": stored.get("resolved_by"),
                    "winner_id": winner_key,
                    "winner_display_name": winner_name,
                    "loser_id": loser_key,
                    "loser_display_name": loser_name,
                    "did_win": 1,
                    "timestamp": datetime.now().isoformat(),
                    "match_comment": self._match_comment(bracket, stored),
                    "curiosa_url_winner": winner_deck.get("deck_url"),
                    "curiosa_url_loser": loser_deck.get("deck_url"),
                    "json_deck_data_winner": winner_deck.get("deck_json"),
                    "json_deck_data_loser": loser_deck.get("deck_json"),
                    "winner_elo_change": winner_change,
                    "loser_elo_change": loser_change,
                },
            )
            self._repo.update_match(
                bracket["bracket_id"],
                match["match_no"],
                {"match_record_id": row_id, "match_record_table": LIMITED_ARCHIVE_TABLE},
            )
        except Exception as e:
            logger.error(
                "Limited bracket %s match %s: could not rate or log the match, result still stands: %s",
                bracket.get("slug"), match.get("match_no"), e, exc_info=True,
            )

    def _reverse_limited_match(self, bracket: dict, match: dict):
        """Undo a Limited bracket result: its history row and its ELO."""
        stored = self._repo.get_match(bracket["bracket_id"], match["match_no"]) or match
        row_id = stored.get("match_record_id")
        if row_id:
            limited_repo.delete_limited_archive_match(row_id)
            self._repo.update_match(
                bracket["bracket_id"],
                match["match_no"],
                {"match_record_id": None, "match_record_table": None},
            )

        winner_id = str(stored.get("winner_user_id") or "")
        if not winner_id or not self._repo.claim_elo_refund(bracket["bracket_id"], match["match_no"]):
            return
        on_p1 = winner_id == str(stored["p1_user_id"] or "")
        loser_id = str((stored["p2_user_id"] if on_p1 else stored["p1_user_id"]) or "")
        for user_id, change in (
            (winner_id, stored.get("winner_elo_change") or 0),
            (loser_id, stored.get("loser_elo_change") or 0),
        ):
            if user_id and change:
                limited_repo.adjust_limited_lifetime_elo(_limited_user_id(user_id), None, -change)
        self._repo.update_match(
            bracket["bracket_id"],
            match["match_no"],
            {"winner_elo_change": None, "loser_elo_change": None},
        )

    def _withdraw_match(self, bracket: dict, match: dict):
        """Take the logged match back when its result is undone."""
        row_id = match.get("match_record_id")
        if not row_id:
            return
        self._match_repo.delete_match_row(row_id, table=self._record_table(match))
        self._repo.update_match(
            bracket["bracket_id"],
            match["match_no"],
            {"match_record_id": None, "match_record_table": None},
        )

    def _clear_from(self, bracket: dict, match_no: int):
        """Remove a winner from every later round they were carried into."""
        bracket_id = bracket["bracket_id"]
        matches = {m["match_no"]: m for m in self._repo.get_matches(bracket_id)}
        match = matches.get(match_no)

        while match and match["next_match_no"]:
            slot = match["next_slot"]
            parent = matches[match["next_match_no"]]
            # The parent's own result is being wiped, so its rating change goes
            # back too - otherwise a reset leaves points behind for a game that
            # no longer exists.
            self._reverse_elo(bracket, parent)
            self._repo.update_match(
                bracket_id,
                parent["match_no"],
                {
                    f"p{slot}_seed": None,
                    f"p{slot}_user_id": None,
                    f"p{slot}_name": None,
                    "state": "pending",
                    "winner_user_id": None,
                    "winner_seed": None,
                    "reported_by": None,
                    "reported_winner_id": None,
                    "reported_at": None,
                    "expires_at": None,
                    "resolved_by": None,
                    "resolved_at": None,
                },
            )
            match = parent

    @staticmethod
    def _opponent(match: dict, user_id: str) -> str | None:
        if str(match["p1_user_id"]) == str(user_id):
            return match["p2_name"]
        return match["p1_name"]


def _send_pairing_to_bot(payload: dict):
    """Ask the bot to DM the players and post the pairings in Top Cut."""
    from routes.api.matchmaking import relay_to_bot

    try:
        body, status = relay_to_bot(
            "POST",
            "/bracket-match-notify",
            payload,
            unavailable_body={"sent": 0, "reason": "bot_unavailable"},
        )
        logger.info(
            "Bracket pairings for %s (%s): status=%s %s",
            payload.get("bracket_name"), len(payload.get("pairings") or []), status, body,
        )
    except Exception as e:
        logger.error("Bracket pairing DM failed: %s", e)


def _is_playable(match: dict) -> bool:
    """Both seats filled by real players, so the match can actually happen."""
    return bool(match.get("p1_seed")) and bool(match.get("p2_seed"))


def _entry_slot(matches: dict, seed: int) -> dict:
    """Where a seed joined the tree, provided that seat can still be changed.

    Returns ``{"match", "slot", "bye"}``: the first real match the player sits
    in, which side of it, and the round-one bye that put them there (if any).
    """
    rows = sorted(matches.values(), key=lambda m: (m["round"], m["position"]))
    match = next(
        (
            m
            for m in rows
            if m["state"] != "bye" and seed in (m["p1_seed"], m["p2_seed"])
        ),
        None,
    )
    if match is None:
        raise BracketError(f"Seed {seed} is not in this bracket")

    slot = 1 if match["p1_seed"] == seed else 2
    bye = None
    if match["round"] > 1:
        bye = next(
            (
                m
                for m in rows
                if m["next_match_no"] == match["match_no"] and m["next_slot"] == slot
            ),
            None,
        )
        if not bye or bye["state"] != "bye":
            # Carried here by a win, so this seat is a result, not a pairing.
            raise BracketError(f"{match[f'p{slot}_name']} has already played")

    name = match[f"p{slot}_name"]
    if match["state"] == "complete":
        raise BracketError(f"{name}'s match has already been played")
    if match["state"] == "reported":
        raise BracketError(f"{name}'s match has a result waiting to be confirmed")
    if match.get("table_provisioned_at"):
        # The Play Sorcery Online table is keyed to this pairing and preloaded with
        # both decks, so it cannot be handed to somebody else.
        raise BracketError(f"{name}'s match already has a Play Sorcery Online table open")
    return {"match": match, "slot": slot, "bye": bye}


def _movable(match: dict, slot: int, from_bye: bool) -> bool:
    """Whether an admin may drag this seat to re-pair it."""
    return bool(
        match.get(f"p{slot}_seed")
        and (match["round"] == 1 or from_bye)
        and match["state"] == "pending"
        and not match.get("table_provisioned_at")
    )


def clean_set_name(value) -> str | None:
    """Tidy a set name for grouping: trimmed, single-spaced, blank as None."""
    if value is None:
        return None
    cleaned = " ".join(str(value).split())[:40]
    return cleaned or None


def rounds_for_display(matches: list[dict]) -> list[dict]:
    """Group matches into rounds for the bracket view.

    Byes are not drawn. A player with a first-round bye has no match to show -
    they simply appear in round two, tagged as having had one. So a 24-player
    field reads as eight first-round pairs, with the top eight seeds waiting in
    round two, rather than sixteen cards half of which are placeholders.
    """
    from_bye = {}
    for match in matches:
        if match["state"] == "bye" and match.get("next_match_no"):
            from_bye[(match["next_match_no"], match["next_slot"])] = True

    rounds = {}
    for match in matches:
        if match["state"] in ("empty", "bye"):
            continue
        bucket = rounds.setdefault(
            match["round"],
            {"round": match["round"], "title": match["round_title"], "matches": []},
        )
        p1_bye = from_bye.get((match["match_no"], 1), False)
        p2_bye = from_bye.get((match["match_no"], 2), False)
        bucket["matches"].append(
            {
                **match,
                "playable": _is_playable(match),
                "p1_from_bye": p1_bye,
                "p2_from_bye": p2_bye,
                "p1_movable": _movable(match, 1, p1_bye),
                "p2_movable": _movable(match, 2, p2_bye),
            }
        )

    return [rounds[key] for key in sorted(rounds) if rounds[key]["matches"]]
