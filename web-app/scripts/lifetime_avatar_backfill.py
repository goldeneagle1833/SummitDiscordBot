"""Fill lifetime Avatar ratings in from Seasons 1-8 Ranked games.

Lifetime Avatar ratings (one Glicko-2 entry per player and Avatar) started in
Season 9. This replays every archived Seasons 1-8 Ranked game where both
players' Avatars can be read, oldest first, ahead of the Season 9+ games.
Games missing an Avatar are skipped. Only lifetime Avatar entries change: the
player lifetime ladder, season ratings and Legacy ELO are left alone.

The games are saved once in elo.db (``lifetime_avatar_backfill``), so every
later lifetime rebuild (after a match fix, say) replays them too.

Run inside the web container:

    docker exec -w /app/web-app summit-web-green /opt/venv/web/bin/python scripts/lifetime_avatar_backfill.py
        Dry run (the default): works on a temporary copy, writes nothing, and
        prints what would change.

    ... scripts/lifetime_avatar_backfill.py --write
        Saves a backup copy of elo.db and match_records.db next to them, then
        does it for real in one go. Running it again gives the same result.

Use whichever web slot is running (summit-web-blue or summit-web-green).
"""

import argparse
import datetime
import os
import shutil
import sqlite3
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import webapp_config  # noqa: E402
from scripts.lifetime_avatar_coverage import RANKED, avatar_of  # noqa: E402
from services import deck_store, glicko2_season  # noqa: E402

SETTLED = glicko2_season.PROVISIONAL_GAMES


def _when(ts):
    """The game time as naive UTC ISO, the way lifetime ratings compare times."""
    try:
        moment = datetime.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is not None:
        moment = moment.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return moment.isoformat()


def collect_games(match_conn, decks_path):
    """(games to save, per-season counts) from the archive. Reads only."""
    cols = {r[1] for r in match_conn.execute("PRAGMA table_info(match_records_archive)")}

    def col(name):
        return name if name in cols else "NULL"

    ranked = RANKED if "match_type" in cols else "1"
    rows = match_conn.execute(
        # rowid = archive_id, the archive's own key (it has no match_id column)
        f"""SELECT rowid, {col('event_id')}, timestamp, winner_id, winner_display_name,
                   losser_id, losser_display_name, {col('winner_avatar')}, {col('loser_avatar')},
                   {col('json_deck_data_winner')}, {col('json_deck_data_loser')}, {col('json_deck_data')}
            FROM match_records_archive WHERE {ranked}"""
    )
    games, counts = [], defaultdict(lambda: {"games": 0, "used": 0})
    for (archive_id, event_id, ts, w_id, w_name, l_id, l_name, w_av, l_av,
         w_json, l_json, old_json) in rows:
        counts[event_id]["games"] += 1
        # Older games only saved json_deck_data, the winner's deck
        w_av = w_av or avatar_of(w_json, decks_path) or avatar_of(old_json, decks_path)
        l_av = l_av or avatar_of(l_json, decks_path)
        when = _when(ts)
        if not (w_av and l_av and when and w_id and l_id) or w_id == l_id:
            continue
        counts[event_id]["used"] += 1
        games.append((archive_id, event_id, when, w_id, w_name, w_av, l_id, l_name, l_av))
    games.sort(key=lambda g: (g[2], g[0]))
    return games, counts


def save_games(elo_conn, games):
    glicko2_season.ensure_lifetime_schema(elo_conn)
    elo_conn.execute("DELETE FROM lifetime_avatar_backfill")
    elo_conn.executemany(
        """INSERT INTO lifetime_avatar_backfill
               (archive_match_id, event_id, timestamp, winner_id, winner_name, winner_avatar,
                loser_id, loser_name, loser_avatar)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        games,
    )


def avatar_entries(elo_conn):
    """(user_id, avatar) -> (name, rating, games)."""
    if not glicko2_season._table_exists(elo_conn, "lifetime_avatar_standings"):
        return {}
    return {
        (r[0], r[1]): (r[2], r[3], r[4] or 0)
        for r in elo_conn.execute(
            "SELECT user_id, avatar, user_display_name, elo, games FROM lifetime_avatar_standings"
        )
    }


def player_lifetime(elo_conn):
    return {
        r[0]: (r[1], r[2])
        for r in elo_conn.execute("SELECT user_id, online_elo, online_games FROM overall_standings")
    }


def _copy(src, dest):
    source = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    target = sqlite3.connect(dest)
    try:
        source.backup(target)
    finally:
        source.close()
        target.close()


def _leaders(entries):
    """Avatar -> (name, rating, games) of its top settled entry."""
    best = {}
    for (_, avatar), (name, rating, games) in entries.items():
        if games >= SETTLED and (avatar not in best or rating > best[avatar][1]):
            best[avatar] = (name, rating, games)
    return best


def report(counts, event_names, games, before, after, life_before, life_after, drift):
    out = []
    say = out.append
    say("LIFETIME AVATAR BACKFILL, Seasons 1-8")
    say("")
    say(f"{'Season':<32} {'Ranked games':>12} {'Used':>7}")
    for event_id in sorted(counts, key=lambda e: (e is None, e or 0)):
        c = counts[event_id]
        label = event_names.get(event_id) or f"event {event_id}"
        say(f"{label[:32]:<32} {c['games']:>12} {c['used']:>7}")
    say(f"{'TOTAL':<32} {sum(c['games'] for c in counts.values()):>12} {len(games):>7}")
    say("")

    settled = lambda d: sum(1 for v in d.values() if v[2] >= SETTLED)  # noqa: E731
    say(f"Lifetime Avatar entries: {len(before)} now -> {len(after)} after "
        f"({settled(before)} -> {settled(after)} settled, {SETTLED}+ games)")
    players = lambda d: len({k[0] for k in d})  # noqa: E731
    say(f"Players with a lifetime Avatar entry: {players(before)} -> {players(after)}")
    changed = [k for k in after if k in before and before[k][1] != after[k][1]]
    say(f"Entries that already exist and change rating: {len(changed)}")
    life_changed = sum(1 for k, v in life_after.items() if life_before.get(k) != v)
    say(f"Player lifetime ratings changed: {life_changed} (should be 0)")
    if drift:
        say(f"Note: {drift} entries differ between the live table and a plain rebuild "
            "(fixes done by hand); the rebuild numbers are used as 'now'.")
    say("")

    say(f"#1 settled player per Avatar (now -> after)")
    now_best, new_best = _leaders(before), _leaders(after)
    for avatar in sorted(set(now_best) | set(new_best)):
        a = now_best.get(avatar)
        b = new_best.get(avatar)
        left = f"{a[0]} {a[1]}" if a else "none"
        right = f"{b[0]} {b[1]} ({b[2]} games)" if b else "none"
        say(f"  {avatar:<24} {left:<30} -> {right}")
    say("")

    moves = sorted(
        ((after[k][1] - before[k][1], k) for k in changed),
        key=lambda m: m[0],
    )
    if moves:
        say("Biggest drops among entries that exist today")
        for delta, k in moves[:10]:
            say(f"  {after[k][0] or k[0]} ({k[1]}): {before[k][1]} -> {after[k][1]} ({delta:+d})")
        say("Biggest rises among entries that exist today")
        for delta, k in list(reversed(moves))[:10]:
            say(f"  {after[k][0] or k[0]} ({k[1]}): {before[k][1]} -> {after[k][1]} ({delta:+d})")
        say("")

    say("Top 20 settled lifetime Avatar entries after")
    top = sorted(((v[1], k, v) for k, v in after.items() if v[2] >= SETTLED), reverse=True)[:20]
    for i, (rating, k, v) in enumerate(top, 1):
        say(f"  {i:>2}. {v[0] or k[0]} ({k[1]}) {rating}, {v[2]} games")
    return "\n".join(out)


def run(match_db, elo_db, write=False, stamp=None):
    """Dry run (default) or the real thing. Returns the report text."""
    decks_path = deck_store.decks_db_path(match_db)
    live_match = sqlite3.connect(f"file:{match_db}?mode=ro", uri=True)
    live_elo = sqlite3.connect(f"file:{elo_db}?mode=ro", uri=True)
    try:
        if not glicko2_season.lifetime_is_glicko2(live_elo):
            raise SystemExit("Lifetime ratings are not on Glicko-2 yet; nothing to fill in.")
        games, counts = collect_games(live_match, decks_path)
        event_names = dict(live_elo.execute("SELECT event_id, event_name FROM events").fetchall())
        live_entries = avatar_entries(live_elo)
    finally:
        live_match.close()
        live_elo.close()

    # Work out "now" and "after" on copies, so the live numbers and the
    # backfill's effect are compared like for like
    with tempfile.TemporaryDirectory() as tmp:
        t_match, t_elo = os.path.join(tmp, "match_records.db"), os.path.join(tmp, "elo.db")
        _copy(match_db, t_match)
        _copy(elo_db, t_elo)
        m, e = sqlite3.connect(t_match), sqlite3.connect(t_elo)
        try:
            glicko2_season.ensure_lifetime_schema(e)
            e.execute("DELETE FROM lifetime_avatar_backfill")
            glicko2_season.rebuild_lifetime(e, m)
            before, life_before = avatar_entries(e), player_lifetime(e)
            save_games(e, games)
            glicko2_season.rebuild_lifetime(e, m)
            after, life_after = avatar_entries(e), player_lifetime(e)
        finally:
            m.close()
            e.close()
    drift = sum(1 for k, v in live_entries.items() if before.get(k, (None, None))[1] != v[1])
    text = report(counts, event_names, games, before, after, life_before, life_after, drift)

    if not write:
        return text + "\n\nDRY RUN: nothing was written. Run again with --write to do it."

    stamp = stamp or datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    backups = []
    for path in (elo_db, match_db):
        dest = f"{path}.before-lifetime-backfill-{stamp}"
        _copy(path, dest)
        backups.append(dest)
    m = sqlite3.connect(match_db, timeout=30)
    e = sqlite3.connect(elo_db, timeout=30)
    try:
        # Hold both write locks so no new match lands mid-rebuild
        m.execute("BEGIN IMMEDIATE")
        e.execute("BEGIN IMMEDIATE")
        save_games(e, games)
        result = glicko2_season.rebuild_lifetime(e, m)
        e.commit()
        m.commit()
    except Exception:
        e.rollback()
        m.rollback()
        raise
    finally:
        m.close()
        e.close()
    return (text + f"\n\nWRITTEN: {result['backfill']} Seasons 1-8 games saved, "
            f"{result['matches']} Season 9+ games replayed.\nBackups: " + ", ".join(backups))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--write", action="store_true", help="do it for real (default is a dry run)")
    args = parser.parse_args()
    print(run(str(webapp_config.MATCH_RECORDS_DB_PATH), str(webapp_config.ELO_DB_PATH), write=args.write))


if __name__ == "__main__":
    main()
