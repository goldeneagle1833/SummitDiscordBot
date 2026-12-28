"""Ending a season: the top cut and its postseason bracket.

When a season ends, the top cut is the first 32 unique ticket holders on the
season ladder (in an Avatar-mode season each player counts once, at their
best avatar). They become a draft bracket on the website, named after the
season: seeds 1-8 keep their ladder order and seeds 9-32 are drawn at random.
A full 32 fills the bracket, so nobody gets a bye; byes only appear when
fewer qualify, and then they go to the top seeds. The bracket stays a draft until an admin
publishes it on the site.

A Limited season gets its own bracket the same way: its top 8 on the Limited
season ladder, seeded in ladder order, drafted when the Limited season is
ended. No ticket is needed for Limited. When the constructed season ends
(on schedule or by !end_event) the running Limited season ends with it, and
the underdog bracket (best player on each of the 8 weakest avatars, picked
by the web app) is drafted too.

The site's bracket tables live in match_records.db next to the bot's own
tables, so the draft is written directly; the site builds the match tree when
the draft is published.
"""

import datetime
import logging
import random
import re
import sqlite3

from services.avatar_mode import LadderEntry, get_event_ladder, top_cut_eligible, unique_players

logger = logging.getLogger("discord_bot")

TOP_CUT_SIZE = 32
# Seeds kept in ladder order; everyone below them is drawn at random.
TOP_CUT_LADDER_SEEDS = 8
# The Discord role that opens the Top Cut channel. config.TOP_CUT_ROLE_ID
# overrides it; the default is the Summit server's role, so the live config
# file (which isn't in git) needs no change.
DEFAULT_TOP_CUT_ROLE_ID = 1342136670866374706
# Where new bracket pairings are posted. config.TOP_CUT_CHANNEL_ID overrides it.
DEFAULT_TOP_CUT_CHANNEL_ID = 1365487028115996692
BRACKET_NAME_SUFFIX = "Post Season Bracket"
UNDERDOG_NAME_SUFFIX = "Underdog Bracket"

LIMITED_TOP_CUT_SIZE = 8
# Where Limited bracket pairings are posted. config.LIMITED_TOP_CUT_CHANNEL_ID
# overrides it. config.LIMITED_TOP_CUT_ROLE_ID, when set, is handed to the
# Limited top cut the way the Top Cut role is; there is no default role.
DEFAULT_LIMITED_TOP_CUT_CHANNEL_ID = 1512866543648772166

# <t:1794805140:F>, <t:1794805140>, or a bare unix timestamp
_DISCORD_TIMESTAMP = re.compile(r"<t:(\d{9,11})(?::[a-zA-Z])?>")
_BARE_TIMESTAMP = re.compile(r"(?<![\w:])(\d{10})(?!\w)")


class PostseasonError(Exception):
    """The postseason bracket could not be drafted."""


def extract_end_time(text: str) -> tuple[int | None, str]:
    """Pull a Discord timestamp out of command text: (unix_seconds, remaining_text).

    Accepts Discord's ``<t:1794805140:F>`` form (any style letter) or a bare
    10-digit unix time. Returns (None, text) when there isn't one.
    """
    text = text or ""
    match = _DISCORD_TIMESTAMP.search(text) or _BARE_TIMESTAMP.search(text)
    if not match:
        return None, text.strip()
    remaining = (text[: match.start()] + text[match.end():]).strip()
    return int(match.group(1)), re.sub(r"\s{2,}", " ", remaining)


def bracket_name(event_name: str) -> str:
    return f"{event_name} {BRACKET_NAME_SUFFIX}"


def limited_bracket_name(season_name: str) -> str:
    """ "Limited Season 3" -> "Limited Season 3 Top 8"; "Fall" -> "Fall Limited Top 8"."""
    season_name = (season_name or "").strip() or "Limited Season"
    if "limited" in season_name.lower():
        return f"{season_name} Top {LIMITED_TOP_CUT_SIZE}"
    return f"{season_name} Limited Top {LIMITED_TOP_CUT_SIZE}"


def limited_top_cut(size: int = LIMITED_TOP_CUT_SIZE, elo_db: str = "elo.db",
                    match_db: str = "match_records.db") -> list:
    """The Limited season's top ``size``, best first, read before it is archived.

    The Limited season ladder: season Limited ELO of everyone with a Limited
    game this season, as the site's Limited leaderboard shows it.
    """
    conn = sqlite3.connect(match_db)
    try:
        games = {}
        for winner_id, loser_id in conn.execute(
            "SELECT winner_id, loser_id FROM limited_match_records"
        ):
            games[int(winner_id)] = games.get(int(winner_id), 0) + 1
            games[int(loser_id)] = games.get(int(loser_id), 0) + 1
    except sqlite3.OperationalError:
        games = {}
    finally:
        conn.close()

    conn = sqlite3.connect(elo_db)
    try:
        rows = conn.execute(
            "SELECT user_id, user_display_name, elo FROM limited_elo ORDER BY elo DESC, user_id"
        ).fetchall()
    except sqlite3.OperationalError:
        rows = []
    finally:
        conn.close()

    ladder = [
        LadderEntry(int(user_id), name, elo, games[int(user_id)], None)
        for user_id, name, elo in rows
        if games.get(int(user_id))
    ]
    return ladder[:size]


def select_top_cut(ladder, ticket_holder_ids, size: int = TOP_CUT_SIZE, event=None) -> list:
    """The first ``size`` unique ticket holders on the ladder, best first.

    In a Glicko-2 season (``event``) only entries with enough games count.
    """
    holders = {int(uid) for uid in ticket_holder_ids}
    if event is not None:
        ladder = top_cut_eligible(ladder, event)
    return [entry for entry in unique_players(ladder) if int(entry.user_id) in holders][:size]


def seed_top_cut(qualifiers, ladder_seeds: int = TOP_CUT_LADDER_SEEDS, rng=random) -> list:
    """Seeding order: the top ``ladder_seeds`` in ladder order, the rest shuffled.

    Seeds 1-8 keep their ladder order, so seed 1 and seed 2 can't meet
    before the final; seeds 9-32 are a random draw.
    """
    top, rest = list(qualifiers[:ladder_seeds]), list(qualifiers[ladder_seeds:])
    rng.shuffle(rest)
    return top + rest


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return slug or "bracket"


def _bracket_size_for(entrant_count: int) -> int:
    size = 2
    while size < entrant_count:
        size *= 2
    return size


def round_one_byes(entrant_count: int) -> int:
    """How many top seeds sit out round one: the bracket's empty spots."""
    return _bracket_size_for(entrant_count) - entrant_count if entrant_count >= 2 else 0


def create_draft_bracket(event_name: str, seeded, created_by=None, db_path: str = "match_records.db",
                         format: str = "constructed") -> dict:
    """Write the seeded top cut as a draft bracket for the website.

    ``seeded`` is the ladder entries in seeding order. ``format`` "limited"
    drafts the Limited season's bracket instead. Returns
    {bracket_id, slug, name, entrant_count}. Raises PostseasonError when the
    site's bracket tables don't exist or fewer than two players qualified.
    """
    limited = format == "limited"
    if len(seeded) < 2:
        raise PostseasonError(
            "A bracket needs at least 2 players on the Limited ladder." if limited
            else "A bracket needs at least 2 qualified ticket holders."
        )

    if limited:
        name = limited_bracket_name(event_name)
        description = f"Top {len(seeded)} of the {event_name} Limited ladder, seeded by ladder rank."
        seeded_from = "limited"
    else:
        name = bracket_name(event_name)
        description = (
            f"Top {len(seeded)} ticket holders of {event_name}. "
            f"Seeds 1-{min(TOP_CUT_LADDER_SEEDS, len(seeded))} by ladder rank; the rest drawn at random."
        )
        seeded_from = "ticket_holders"
    rows = [
        (
            str(entry.user_id), entry.display_name or f"User#{entry.user_id}",
            entry.event_elo, entry.games_played, 0 if limited else 1,
        )
        for entry in seeded
    ]
    return _write_draft(
        name, description, seeded_from, format, event_name, rows, created_by, db_path
    )


def underdog_bracket_name(event_name: str) -> str:
    return f"{event_name} {UNDERDOG_NAME_SUFFIX}"


def create_underdog_draft(event_name: str, standings: dict, created_by=None,
                          db_path: str = "match_records.db") -> dict:
    """Write the season's underdog bracket as a draft for the website.

    ``standings`` is the web app's underdog pick (GET
    /api/brackets/underdog-standings): the best player on each of the
    season's weakest avatars, in seeding order. The draft matches what
    Admin > Brackets makes from the "underdog" seed source.
    """
    players = list((standings or {}).get("players") or [])
    if len(players) < 2:
        raise PostseasonError("Fewer than 2 avatars have a player with enough games.")
    description = "Best player on each of the {} weakest avatars by Avatar Score: {}.".format(
        len(players),
        "; ".join(f"{i}. {p['display_name']} ({p['avatar']})" for i, p in enumerate(players, 1)),
    )
    left_out = [a["avatar"] for a in (standings.get("avatars") or []) if a.get("excluded")]
    if left_out:
        description += f" Left out: {', '.join(left_out)}."
    rows = [
        (str(p["user_id"]), p.get("display_name") or f"User#{p['user_id']}", None, p.get("games"), 0)
        for p in players
    ]
    return _write_draft(
        underdog_bracket_name(event_name), description, "underdog", "underdog",
        event_name, rows, created_by, db_path,
    )


def _write_draft(name, description, seeded_from, format, event_name, rows, created_by, db_path) -> dict:
    """Insert a draft bracket and its seeded entrants (rows in seed order)."""
    now = datetime.datetime.now().isoformat()
    conn = sqlite3.connect(db_path)
    try:
        tables = {
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name IN ('brackets', 'bracket_entrants')"
            )
        }
        if tables != {"brackets", "bracket_entrants"}:
            raise PostseasonError(
                "The website's bracket tables don't exist yet (they are created when the site starts)."
            )

        base = slug = _slugify(name)
        suffix = 2
        while conn.execute("SELECT 1 FROM brackets WHERE slug = ?", (slug,)).fetchone():
            slug = f"{base}-{suffix}"
            suffix += 1

        cur = conn.execute(
            """INSERT INTO brackets (
                   slug, name, description, entrant_count, bracket_size, status,
                   seeded_from, elo_event_name, confirm_hours, created_by, created_at, updated_at
               ) VALUES (?, ?, ?, ?, ?, 'draft', ?, ?, 48, ?, ?, ?)""",
            (
                slug, name, description,
                len(rows), _bracket_size_for(len(rows)), seeded_from, event_name,
                str(created_by) if created_by else None, now, now,
            ),
        )
        bracket_id = cur.lastrowid
        if format != "constructed":
            # The site adds this column on startup; add it here too in case
            # the bot gets there first.
            columns = {row[1] for row in conn.execute("PRAGMA table_info(brackets)")}
            if "format" not in columns:
                conn.execute(
                    "ALTER TABLE brackets ADD COLUMN format TEXT NOT NULL DEFAULT 'constructed'"
                )
            conn.execute("UPDATE brackets SET format = ? WHERE bracket_id = ?", (format, bracket_id))
        conn.executemany(
            """INSERT INTO bracket_entrants
                   (bracket_id, seed, user_id, display_name, elo, games, is_ticket_holder)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            [(bracket_id, seed, *row) for seed, row in enumerate(rows, start=1)],
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    logger.info("Drafted %s bracket %s (%s) with %d entrants", format, bracket_id, slug, len(rows))
    return {"bracket_id": bracket_id, "slug": slug, "name": name, "entrant_count": len(rows)}


def final_ladder(event) -> list:
    """The season's ladder, read before the event is ended and archived."""
    return get_event_ladder(event)
