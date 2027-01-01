"""READ-ONLY: how many Seasons 1-8 Ranked games could feed lifetime Avatar ratings.

Lifetime Avatar ratings start in Season 9. Before filling in Seasons 1-8, this
counts, per season, the archived Ranked games where both players' Avatars can
be read from the saved decks (the only way to know the Avatar in those player
mode seasons). Nothing is written; the databases are opened read-only.

Run inside the web container, e.g.:
    docker exec -w /app/web-app summit-web-green /opt/venv/web/bin/python scripts/lifetime_avatar_coverage.py
(use whichever web slot is running, blue or green)

Prints one line per season and a total. Only counts leave the server (no
player names, decks or ids).
"""

import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import webapp_config  # noqa: E402
from services import deck_store  # noqa: E402

# The Ranked filter player stats use: rows from before match_type existed are ranked
RANKED = "(match_type = 'ranked' OR match_type IS NULL)"


def avatar_of(text, decks_path):
    """The deck's Avatar name, or None when the deck is missing or unreadable."""
    if not text or text in ("{}", ""):
        return None
    try:
        deck = deck_store.loads(text, decks_path) or {}
    except Exception:
        return None
    avatars = deck.get("avatar") or []
    for card in avatars:
        if card and card.get("type") == "Avatar" and card.get("name"):
            return card["name"]
    return (avatars[0] or {}).get("name") if avatars else None


def main():
    match_db = str(webapp_config.MATCH_RECORDS_DB_PATH)
    decks_path = deck_store.decks_db_path(match_db)
    conn = sqlite3.connect(f"file:{match_db}?mode=ro", uri=True)
    elo = sqlite3.connect(f"file:{webapp_config.ELO_DB_PATH}?mode=ro", uri=True)
    names = dict(elo.execute("SELECT event_id, event_name FROM events").fetchall())

    cols = {r[1] for r in conn.execute("PRAGMA table_info(match_records_archive)")}
    winner_col = "json_deck_data_winner" if "json_deck_data_winner" in cols else "NULL"
    loser_col = "json_deck_data_loser" if "json_deck_data_loser" in cols else "NULL"
    old_col = "json_deck_data" if "json_deck_data" in cols else "NULL"
    event_col = "event_id" if "event_id" in cols else "NULL"
    ranked = RANKED if "match_type" in cols else "1"

    stats = defaultdict(lambda: [0, 0, 0])  # event -> [games, both avatars, one avatar]
    rows = conn.execute(
        f"SELECT {event_col}, {winner_col}, {loser_col}, {old_col} FROM match_records_archive WHERE {ranked}"
    )
    for event_id, w_json, l_json, old_json in rows:
        # Older games only saved json_deck_data, the winner's deck
        w = avatar_of(w_json, decks_path) or avatar_of(old_json, decks_path)
        l = avatar_of(l_json, decks_path)
        s = stats[event_id]
        s[0] += 1
        if w and l:
            s[1] += 1
        elif w or l:
            s[2] += 1

    print(f"{'Season':<32} {'Ranked games':>12} {'Both Avatars':>13} {'One only':>9} {'Neither':>8}  Usable")
    total = [0, 0, 0]
    for event_id in sorted(stats, key=lambda e: (e is None, e or 0)):
        games, both, one = stats[event_id]
        total = [total[0] + games, total[1] + both, total[2] + one]
        label = names.get(event_id) or f"event {event_id}"
        print(f"{label[:32]:<32} {games:>12} {both:>13} {one:>9} {games - both - one:>8}  {100 * both / games:5.1f}%")
    games, both, one = total
    if games:
        print(f"{'TOTAL':<32} {games:>12} {both:>13} {one:>9} {games - both - one:>8}  {100 * both / games:5.1f}%")
    else:
        print("No archived Ranked games found.")


if __name__ == "__main__":
    main()
