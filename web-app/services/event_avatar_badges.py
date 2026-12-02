"""Top avatar badges for one paper event on the Top 8 page.

An admin presses "Award top avatar badges" on an event's Top 8 page. For each
avatar played anywhere in the event (the whole field, not only the top cut),
the best-finishing player on that avatar earns "Top <avatar>" at that event,
e.g. "Top Sparkmage · Avatar of the Realm 2026".

Where the order of finish comes from:
- The top cut keeps its order on the Top 8 page (the order admins can fix by
  dragging), so a Top 8 deck finishes at its position there.
- Everyone else finishes by their standing in the imported match history
  (sorcerytcg.com). An event without match history only knows its top cut,
  so only those decks count; the preview says so.

Players are matched to Summit accounts exactly like the paper finish badges
(services/paper_finishes.py): admin links and per-result picks first, then
an exact name match. Only a Summit account can hold a badge: when an avatar's
best finisher has none, nobody gets that avatar's badge (the next player on
it did not top it). The admin can link that player and award again.

Unlike the paper finishes, these are stored when awarded (table
event_avatar_badges in match_records.db), so they stay as the admin saw them
in the preview; awarding again replaces the event's badges, and Undo removes
them.

Events had different prize rules (older ones gave the prize to the whole
Top 4), so the admin ticks who gets a badge: the best player per avatar
starts ticked, and the rest of the top cut is listed unticked.

Winning record rule: a badge (the rainbow foil prize) needs a winning record
at the event, more wins than losses (draws do not count either way). When an
avatar's best finisher misses it, nobody gets that avatar's badge: the next
player on it finished lower, so they did not top it. A player whose record
was never imported (top cut only events) is not held back. ``failing_awards``
lists badges saved before this rule that miss it, for an admin to review.
"""

import datetime
import json
import logging
import re
import sqlite3
import threading
import uuid

import webapp_config
from repositories.events import EventRepository
from services import paper_finishes as pf

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_lock_migrate = threading.Lock()


# Whether an even record (e.g. 4-4-1) counts as winning. Bruce to confirm.
EVEN_RECORD_EARNS = False


def winning_record(wins, losses) -> bool | None:
    """True for a winning record, False if not, None when the record is unknown."""
    if wins is None or losses is None:
        return None
    try:
        wins, losses = int(wins), int(losses)
    except (TypeError, ValueError):
        return None
    return wins > losses or (EVEN_RECORD_EARNS and wins == losses)


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _conn():
    conn = sqlite3.connect(str(webapp_config.MATCH_RECORDS_DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute(
        """CREATE TABLE IF NOT EXISTS event_avatar_badges (
               folder TEXT NOT NULL,
               avatar TEXT NOT NULL,
               user_id TEXT NOT NULL,
               event_name TEXT,
               event_date TEXT,
               place INTEGER,
               deck_id TEXT,
               wins INTEGER,
               losses INTEGER,
               draws INTEGER,
               avatar_players INTEGER,
               field_size INTEGER,
               awarded_by TEXT,
               awarded_at TEXT NOT NULL,
               PRIMARY KEY (folder, avatar, user_id)
           )"""
    )
    _widen_key(conn)
    _add_event_folder(conn)
    return conn


def _add_event_folder(conn) -> None:
    """Hand-given foils can point at a Top 8 event (event_folder); older tables lack the column."""
    if any(r["name"] == "event_folder" for r in conn.execute("PRAGMA table_info(event_avatar_badges)")):
        return
    with _lock_migrate:
        if any(r["name"] == "event_folder" for r in conn.execute("PRAGMA table_info(event_avatar_badges)")):
            return
        conn.execute("ALTER TABLE event_avatar_badges ADD COLUMN event_folder TEXT")
        conn.commit()


def _widen_key(conn) -> None:
    """Tables made before extra Top 8 picks keyed on (folder, avatar) only,
    which allowed one badge per avatar per event. Rebuild them keyed on the
    player too so several players on one avatar can each hold it."""
    def keyed_on_player():
        return any(r["pk"] and r["name"] == "user_id"
                   for r in conn.execute("PRAGMA table_info(event_avatar_badges)"))

    if keyed_on_player():
        return
    with _lock_migrate:
        if keyed_on_player():
            return
        conn.executescript(
            """ALTER TABLE event_avatar_badges RENAME TO event_avatar_badges_old;
               CREATE TABLE event_avatar_badges (
                   folder TEXT NOT NULL,
                   avatar TEXT NOT NULL,
                   user_id TEXT NOT NULL,
                   event_name TEXT,
                   event_date TEXT,
                   place INTEGER,
                   deck_id TEXT,
                   wins INTEGER,
                   losses INTEGER,
                   draws INTEGER,
                   avatar_players INTEGER,
                   field_size INTEGER,
                   awarded_by TEXT,
                   awarded_at TEXT NOT NULL,
                   PRIMARY KEY (folder, avatar, user_id)
               );
               INSERT INTO event_avatar_badges SELECT * FROM event_avatar_badges_old;
               DROP TABLE event_avatar_badges_old;"""
        )


def _find_event(repo: EventRepository, folder: str) -> dict | None:
    for event in repo.get_all_events():
        if event["folder"] == folder:
            return event
    return None


def _field(repo: EventRepository, folder: str) -> tuple[list[dict], str]:
    """Every deck in the event with its finish, best first, and where the order came from.

    Each row: place, deck_id, avatar, names, shared_uploader, wins/losses/draws.
    """
    decks = repo._load_all_decks(folder) or []
    avatar_of = {d.get("id"): pf._avatar(d) for d in decks if isinstance(d, dict) and d.get("id")}

    files = repo._find_json_files(folder) or {}
    top8 = []
    if files.get("top8"):
        try:
            with open(files["top8"], "r", encoding="utf-8") as f:
                loaded = json.load(f)
            top8 = [d for d in loaded if isinstance(d, dict)] if isinstance(loaded, list) else []
        except Exception as e:
            logger.warning("Could not read top cut for %s: %s", folder, e)

    history = repo._load_match_history(folder) or {}
    registered = {p.get("deck_id"): p for p in history.get("players", []) if p.get("deck_id")}

    owners = {}
    for deck in top8:
        key = pf.name_key(deck.get("username"))
        if key:
            owners[key] = owners.get(key, 0) + 1

    def names_of(reg, owner):
        if reg:
            return [n for n in (reg.get("display_name"), reg.get("username")) if n and n != "Unknown"]
        return [owner] if owner else []

    rows, seen = [], set()
    for deck in top8:
        deck_id = deck.get("id") or ""
        if deck_id and deck_id in seen:
            continue  # a top cut file listing the same deck twice
        if deck_id:
            seen.add(deck_id)
        place = len(rows) + 1
        owner = (deck.get("username") or "").strip()
        reg = registered.get(deck_id)
        rows.append({
            "place": place,
            "top_cut": True,
            "deck_id": deck_id,
            "avatar": pf._avatar(deck) or avatar_of.get(deck_id, ""),
            "names": names_of(reg, owner),
            "shared_uploader": not reg and owners.get(pf.name_key(owner), 0) > 1,
            "wins": reg.get("wins") if reg else None,
            "losses": reg.get("losses") if reg else None,
            "draws": reg.get("draws") if reg else None,
        })

    if not registered:
        return rows, "top_cut"

    rest = [p for p in registered.values() if p.get("deck_id") not in seen]
    rest.sort(key=lambda p: (p.get("standing") or 99999, (p.get("display_name") or "").casefold()))
    for offset, reg in enumerate(rest, start=len(rows) + 1):
        rows.append({
            "place": offset,
            "top_cut": False,
            "deck_id": reg["deck_id"],
            "avatar": avatar_of.get(reg["deck_id"], ""),
            "names": names_of(reg, ""),
            "shared_uploader": False,
            "wins": reg.get("wins"),
            "losses": reg.get("losses"),
            "draws": reg.get("draws"),
        })
    return rows, "standings"


def preview(folder: str) -> dict | None:
    """Who would earn each avatar's badge at this event. None if no such event."""
    repo = EventRepository()
    event = _find_event(repo, folder)
    if event is None:
        return None
    rows, source = _field(repo, folder)

    players = pf._summit_players()
    index = pf._name_index(players)
    linked, rejected, assignments, _ = pf._decisions()
    claimed = pf._claims()

    best, counts = {}, {}
    for row in rows:
        if not row["avatar"]:
            continue
        counts[row["avatar"]] = counts.get(row["avatar"], 0) + 1
        if row["avatar"] not in best:  # rows are best finish first
            best[row["avatar"]] = row

    def entry(row):
        match = pf._resolve(
            {"folder": folder, **row}, index, linked, rejected, assignments, claimed
        )
        user_id = match["user_id"] if match["status"] in pf.EARNS_BADGE else None
        player = players.get(user_id) if user_id else None
        winning = winning_record(row["wins"], row["losses"])
        return {
            "avatar": row["avatar"],
            "place": row["place"],
            "finish": pf.finish_label(row["place"]),
            "deck_id": row["deck_id"],
            "paper_name": row["names"][0] if row["names"] else "",
            "wins": row["wins"],
            "losses": row["losses"],
            "draws": row["draws"],
            "avatar_players": counts[row["avatar"]],
            "winning_record": winning,
            # Missing the winning record rule: shown, but never awarded.
            "eligible": winning is not False,
            "status": match["status"],
            "player": (
                {"user_id": user_id, "name": player["name"] if player else f"Player {user_id}"}
                if user_id else None
            ),
        }

    avatars = [entry(row) for _, row in sorted(best.items(), key=lambda kv: (kv[1]["place"], kv[0]))]
    # The rest of the top cut, for events whose prize went to e.g. the whole
    # Top 4 rather than one player per avatar. Never ticked unless chosen.
    best_ids = {id(r) for r in best.values()}
    others = [entry(row) for row in rows if row["top_cut"] and row["avatar"] and id(row) not in best_ids]

    return {
        "folder": folder,
        "event": event["name"],
        "event_date": event.get("event_date"),
        "source": source,
        "field_size": len(rows),
        "avatars": avatars,
        "others": others,
        "awarded": awarded_for_event(folder),
    }


def award(folder: str, admin: str, avatars: list[str] | None = None,
          picks: list[dict] | None = None) -> dict | None:
    """Save this event's badges as the preview shows them (replacing earlier ones).

    Events have different prize rules, so the admin ticks who gets one:
    ``picks`` is a list of {"avatar", "user_id"} from the best-per-avatar rows
    and the rest of the top cut; ``avatars`` (older form) ticks best-per-avatar
    rows by avatar. With neither, every best-per-avatar row with a Summit
    account is awarded.
    """
    result = preview(folder)
    if result is None:
        return None
    winners = [a for a in result["avatars"] if a["player"] and a["eligible"]]
    if picks is not None:
        chosen = {(str(p.get("avatar")), str(p.get("user_id"))) for p in picks}
        winners = [
            a for a in winners + result["others"]
            if a["player"] and a["eligible"] and (a["avatar"], str(a["player"]["user_id"])) in chosen
        ]
    elif avatars is not None:
        picked = set(avatars)
        winners = [a for a in winners if a["avatar"] in picked]
    with _lock:
        conn = _conn()
        try:
            conn.execute("DELETE FROM event_avatar_badges WHERE folder = ?", (folder,))
            now = _now()
            conn.executemany(
                """INSERT INTO event_avatar_badges (folder, avatar, user_id, event_name, event_date,
                       place, deck_id, wins, losses, draws, avatar_players, field_size,
                       awarded_by, awarded_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (folder, a["avatar"], a["player"]["user_id"], result["event"],
                     result["event_date"], a["place"], a["deck_id"], a["wins"], a["losses"],
                     a["draws"], a["avatar_players"], result["field_size"], admin, now)
                    for a in winners
                ],
            )
            conn.commit()
        finally:
            conn.close()
    result["awarded"] = awarded_for_event(folder)
    return result


def undo(folder: str) -> int:
    """Remove every badge this event gave. Returns how many were removed."""
    with _lock:
        conn = _conn()
        try:
            cur = conn.execute("DELETE FROM event_avatar_badges WHERE folder = ?", (folder,))
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()


def _badge(row) -> dict:
    label = f"Top {row['avatar']}"
    return {
        "folder": row["folder"],
        "event": row["event_name"],
        "event_date": row["event_date"],
        "event_date_display": pf.format_date_display(row["event_date"]),
        "avatar": row["avatar"],
        "label": label,
        "title": f"{label} · {row['event_name']}",
        "place": row["place"],
        "finish": pf.finish_label(row["place"]) if row["place"] else None,
        "wins": row["wins"],
        "losses": row["losses"],
        "draws": row["draws"],
        "avatar_players": row["avatar_players"],
        "field_size": row["field_size"],
        "user_id": row["user_id"],
        "awarded_at": row["awarded_at"],
        "winning_record": winning_record(row["wins"], row["losses"]),
        "manual": str(row["folder"] or "").startswith("manual-foil-"),
        # The Top 8 page a hand-given foil links to, if the admin picked one
        "event_folder": (row["event_folder"] if "event_folder" in row.keys() else None),
    }


def awarded_for_event(folder: str) -> list[dict]:
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT * FROM event_avatar_badges WHERE folder = ? ORDER BY place, avatar", (folder,)
        ).fetchall()
    finally:
        conn.close()
    return [_badge(r) for r in rows]


def get_badges_by_player() -> dict:
    """{player_id: [badge, ...]}, newest event first."""
    conn = _conn()
    try:
        rows = conn.execute("SELECT * FROM event_avatar_badges").fetchall()
    finally:
        conn.close()
    out = {}
    for row in rows:
        out.setdefault(pf.bare_id(row["user_id"]), []).append(_badge(row))
    for badges in out.values():
        badges.sort(key=lambda b: (b["event_date"] or "", b["avatar"]), reverse=True)
    return out


def failing_awards() -> list[dict]:
    """Saved badges whose stored record misses the winning record rule.

    For review only: nothing is removed here. Taking a badge back (Undo or
    award again on the event's Top 8 page) also makes the bot take back the
    player's Rainbow Foil Discord role.
    """
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT * FROM event_avatar_badges ORDER BY event_date DESC, folder, place, avatar"
        ).fetchall()
    finally:
        conn.close()
    players = pf._summit_players()
    out = []
    for row in rows:
        badge = _badge(row)
        if badge["winning_record"] is not False:
            continue
        player = players.get(pf.bare_id(row["user_id"]))
        badge["player"] = {
            "user_id": pf.bare_id(row["user_id"]),
            "name": player["name"] if player else f"Player {row['user_id']}",
        }
        out.append(badge)
    return out


# -- Rainbow foils given by hand --------------------------------------------
# Stored in the same table so profiles and the bot's Rainbow Foil Discord
# roles treat them like any other badge. Their folder starts with MANUAL_PREFIX,
# which no Top 8 event folder does, so awarding or undoing an event never
# touches them. They skip the winning record rule: the admin made the call.

MANUAL_PREFIX = "manual-foil-"

# Fallback avatar names when the card catalog has not synced (same list as
# discord-bot/utils/avatars.py).
KNOWN_AVATARS = (
    "Animist", "Archimago", "Avatar of Air", "Avatar of Earth", "Avatar of Fire",
    "Avatar of Water", "Battlemage", "Bladedancer", "Corruptor", "Deathspeaker",
    "Dragonlord", "Druid", "Duplicator", "Elementalist", "Enchantress",
    "Flamecaller", "Geomancer", "Harbinger", "Imposter", "Interrogator",
    "Ironclad", "Magician", "Necromancer", "Pathfinder", "Persecutor",
    "Realm-Eater", "Savior", "Seer", "Sorcerer", "Sparkmage", "Spellslinger",
    "Templar", "Waveshaper", "Witch",
)


def _avatar_key(name) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name or "").casefold())


def avatar_names() -> list[str]:
    """Every avatar an admin can pick: card catalog, the known list, and avatars already awarded."""
    names = {}
    try:
        conn = sqlite3.connect(str(webapp_config.ELO_DB_PATH))
        try:
            rows = conn.execute(
                "SELECT name FROM card_catalog WHERE card_type = 'Avatar' COLLATE NOCASE"
            ).fetchall()
        finally:
            conn.close()
        for (name,) in rows:
            if name:
                names.setdefault(_avatar_key(name), name)
    except sqlite3.Error:
        pass
    for name in KNOWN_AVATARS:
        names.setdefault(_avatar_key(name), name)
    conn = _conn()
    try:
        for (name,) in conn.execute("SELECT DISTINCT avatar FROM event_avatar_badges"):
            if name:
                names.setdefault(_avatar_key(name), name)
    finally:
        conn.close()
    return sorted(names.values())


def is_manual(folder) -> bool:
    return str(folder or "").startswith(MANUAL_PREFIX)


def top8_events() -> list[dict]:
    """Top 8 page events an admin can tie a hand-given foil to, newest first."""
    try:
        events = EventRepository().get_all_events() or []
    except Exception as e:
        logger.warning("Could not list events for hand-given foils: %s", e)
        return []
    out = [{"folder": e["folder"], "name": e.get("name") or e["folder"], "event_date": e.get("event_date")}
           for e in events if e.get("folder")]
    out.sort(key=lambda e: (e["event_date"] or "", e["name"]), reverse=True)
    return out


def add_manual(user_id, avatar: str, event_name: str, event_date: str | None, admin: str,
               event_folder: str | None = None) -> dict:
    """Give one rainbow foil by hand. Raises ValueError on a bad avatar or missing fields.

    With ``event_folder`` the foil belongs to that Top 8 event: its name and
    date are used when none are typed, and the profile badge links to it.
    """
    user_id = pf.bare_id(user_id)
    event_name = (event_name or "").strip()
    event_folder = (event_folder or "").strip() or None
    if event_folder:
        event = _find_event(EventRepository(), event_folder)
        if event is None:
            raise ValueError("That event is not on the Top 8 page")
        event_name = event_name or event.get("name") or event_folder
        event_date = event_date or event.get("event_date")
    if not user_id:
        raise ValueError("Pick a Summit player")
    if not event_name:
        raise ValueError("Give the event (or what the foil is for)")
    spelled = {_avatar_key(n): n for n in avatar_names()}.get(_avatar_key(avatar))
    if not spelled:
        raise ValueError("Pick an avatar from the list")
    event_date = (event_date or "").strip() or None
    if event_date:
        try:
            datetime.date.fromisoformat(event_date)
        except ValueError:
            raise ValueError("Date must look like 2026-11-15")
    folder = f"{MANUAL_PREFIX}{uuid.uuid4().hex[:12]}"
    with _lock:
        conn = _conn()
        try:
            conn.execute(
                """INSERT INTO event_avatar_badges (folder, avatar, user_id, event_name, event_date,
                       awarded_by, awarded_at, event_folder) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (folder, spelled, user_id, event_name[:120], event_date, admin, _now(), event_folder),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM event_avatar_badges WHERE folder = ?", (folder,)).fetchone()
        finally:
            conn.close()
    return _manual_row(row, pf._summit_players())


def _manual_row(row, players) -> dict:
    badge = _badge(row)
    player = players.get(pf.bare_id(row["user_id"]))
    badge["manual"] = True
    badge["awarded_by"] = row["awarded_by"]
    badge["player"] = {
        "user_id": pf.bare_id(row["user_id"]),
        "name": player["name"] if player else f"Player {row['user_id']}",
    }
    return badge


def list_manual() -> list[dict]:
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT * FROM event_avatar_badges WHERE folder LIKE ? ORDER BY awarded_at DESC",
            (MANUAL_PREFIX + "%",),
        ).fetchall()
    finally:
        conn.close()
    players = pf._summit_players()
    return [_manual_row(r, players) for r in rows]


def delete_manual(folder: str) -> bool:
    """Take back one hand-given foil. Never touches an event's badges."""
    if not is_manual(folder):
        return False
    with _lock:
        conn = _conn()
        try:
            cur = conn.execute("DELETE FROM event_avatar_badges WHERE folder = ?", (folder,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()
