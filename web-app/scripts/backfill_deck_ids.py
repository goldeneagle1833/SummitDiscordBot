#!/usr/bin/env python3
"""Fill decks.db from the games already saved, and point each game at its decks.

Every game row still carries full copies of both decks. This reads them in
small batches, stores each different deck once in decks.db and sets the
game's winner_deck_id / loser_deck_id. It never changes or removes the deck
JSON on the game rows; emptying those columns is a later, separate step.

From web-app/ inside the venv:

    python scripts/backfill_deck_ids.py                # dry run: reads only, prints what it would do
    python scripts/backfill_deck_ids.py --write        # do it (take a backup first)
    python scripts/backfill_deck_ids.py --write --tables season_match_records

The dry run opens match_records.db read-only and doesn't create decks.db.
With --write, each batch saves its decks first and then sets the ids in one
short transaction, pausing between batches so the bot and site keep
writing. Safe to stop with Ctrl+C and run again: rows that already have ids
are skipped. Run it again just before the old columns are emptied, to pick
up any game whose deck was edited in the meantime.
"""

import argparse
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from services import deck_store  # noqa: E402
from webapp_config import MATCH_RECORDS_DB_PATH  # noqa: E402

MB = 1024 * 1024


def _mb(n) -> str:
    return f"{(n or 0) / MB:,.1f} MB"


def _size(path) -> int:
    total = 0
    for suffix in ("", "-wal"):
        p = f"{path}{suffix}"
        if os.path.exists(p):
            total += os.path.getsize(p)
    return total


def run(match_db, write=False, tables=None, batch=200, pause=0.05, out=print) -> dict:
    match_db = str(match_db)
    decks_path = deck_store.decks_db_path(match_db)
    tables = tables or deck_store.DECK_TABLES

    if write:
        match_conn = sqlite3.connect(match_db, timeout=30)
        decks_conn = deck_store.connect(decks_path, timeout=30)
    else:
        match_conn = sqlite3.connect(f"file:{match_db}?mode=ro", uri=True, timeout=30)
        decks_conn = sqlite3.connect(":memory:")  # never written in a dry run
        deck_store.ensure_schema(decks_conn)

    out(f"match_records.db: {match_db} ({_mb(_size(match_db))})")
    out(f"decks.db:         {decks_path} ({_mb(_size(decks_path))})")
    out("Mode: WRITE" if write else "Mode: dry run (nothing is written)")
    out("")

    seen = set()
    totals: dict = {}
    per_table = {}
    try:
        for table in tables:
            if not deck_store._table_exists(match_conn, table):
                continue
            stats: dict = {}
            started = time.time()
            last = deck_store.index_table(
                match_conn, decks_conn, table, 0, batch=batch, write=write,
                pause=pause if write else 0.0, stats=stats, seen=seen,
            )
            if write:
                # The 10-minute deck index loop carries on from here
                done = deck_store._progress(decks_conn, table) or 0
                deck_store._set_progress(decks_conn, table, max(done, last))
                decks_conn.commit()
            per_table[table] = stats
            for k, v in stats.items():
                totals[k] = totals.get(k, 0) + v
            out(
                f"{table}: {stats.get('rows', 0):,} games, {stats.get('deck_copies', 0):,} deck copies"
                f" ({_mb(stats.get('copy_bytes'))}), new different decks {stats.get('unique_decks', 0):,}"
                f" ({_mb(stats.get('unique_bytes'))}), ids {'set' if write else 'to set'}"
                f" {stats.get('ids_set', 0):,}, unreadable {stats.get('unreadable', 0):,}"
                f" [{time.time() - started:.0f} s]"
            )
    finally:
        decks_conn.close()
        match_conn.close()

    out("")
    out(
        f"All tables: {totals.get('deck_copies', 0):,} deck copies ({_mb(totals.get('copy_bytes'))})"
        f" -> {totals.get('unique_decks', 0):,} different decks ({_mb(totals.get('unique_bytes'))})"
    )
    if write:
        out(f"decks.db is now {_mb(_size(decks_path))}")
    free = shutil.disk_usage(os.path.dirname(os.path.abspath(match_db))).free
    out(f"Free disk: {_mb(free)} (VACUUM later needs about the size of match_records.db)")
    return {"tables": per_table, "totals": totals}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write", action="store_true", help="save decks and set ids (default: dry run)")
    parser.add_argument("--tables", nargs="*", help="only these match tables")
    parser.add_argument("--batch", type=int, default=200, help="rows per batch (default 200)")
    parser.add_argument("--pause", type=float, default=0.05, help="seconds between batches when writing")
    parser.add_argument("--db", default=str(MATCH_RECORDS_DB_PATH), help="path to match_records.db")
    args = parser.parse_args(argv)
    run(args.db, write=args.write, tables=args.tables, batch=args.batch, pause=args.pause)


if __name__ == "__main__":
    main()
