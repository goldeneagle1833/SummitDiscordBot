#!/usr/bin/env python3
"""Swap the full deck copies on game rows for short stubs, and keep it that way.

Run backfill_deck_ids.py --write first (every deck saved once in decks.db).
This then replaces each game's full deck JSON (~15 KB per deck) with a stub
that keeps only its deck id and avatar:

    {"_deck_id":123,"avatar":[...]}

Avatar stats read the stub as they read the full deck; anything that needs
the whole list fills it in from decks.db (services/deck_store.loads). Before
a row is changed, its deck id is checked against the exact deck on the row,
and a row whose deck changed since it was read is left for the next pass.

With --write it also switches stubs on in decks.db, so the bot's 10-minute
deck index loop turns newly reported games into stubs too.

From web-app/ (inside the container or venv):

    python scripts/shrink_deck_copies.py                 # dry run: reads only, prints what it would free
    python scripts/shrink_deck_copies.py --write         # do it (take a backup first)
    python scripts/shrink_deck_copies.py --vacuum        # afterwards, late at night: give the space back

--vacuum rebuilds match_records.db without the freed pages. It needs free
disk about the size of the file and blocks writes to it while it runs (a few
minutes), so the bot queues reports until it ends. Without it the file keeps
its size but stops growing until the freed space is used up.

To undo: --undo puts the full deck JSON back on every stubbed row (and
switches stubs off), using decks.db.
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
LEGACY_COLUMN = "json_deck_data"  # old third copy (the winner's deck again)


def _mb(n) -> str:
    return f"{(n or 0) / MB:,.1f} MB"


def _size(path) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _legacy(match_conn, decks_conn, table, write, batch, pause, stats):
    """Stub the old single json_deck_data column too (it has no id column)."""
    if LEGACY_COLUMN not in deck_store._columns(match_conn, table):
        return
    last = 0
    while True:
        rows = match_conn.execute(
            f"SELECT rowid, {LEGACY_COLUMN} FROM {table} WHERE rowid > ? ORDER BY rowid LIMIT ?",
            (last, batch),
        ).fetchall()
        if not rows:
            return
        changes = []
        for rowid, text in rows:
            last = rowid
            if deck_store._is_empty(text) or deck_store.is_stub(text):
                continue
            canon = deck_store.canonical(text)
            if canon is None:
                continue
            deck_id = deck_store.save_deck(decks_conn, canon) if write else 0
            short = deck_store.make_stub(canon, deck_id)
            stats["legacy_stubbed"] = stats.get("legacy_stubbed", 0) + 1
            stats["stub_bytes_saved"] = stats.get("stub_bytes_saved", 0) + len(text.encode("utf-8")) - len(short)
            changes.append((short, rowid, text))
        if write and changes:
            decks_conn.commit()
            match_conn.executemany(
                f"UPDATE {table} SET {LEGACY_COLUMN} = ? WHERE rowid = ? AND {LEGACY_COLUMN} IS ?", changes
            )
            match_conn.commit()
            if pause:
                time.sleep(pause)


def shrink(match_db, write=False, tables=None, batch=200, pause=0.05, out=print) -> dict:
    match_db = str(match_db)
    decks_path = deck_store.decks_db_path(match_db)
    tables = tables or deck_store.DECK_TABLES
    if not os.path.exists(decks_path):
        out(f"No decks.db at {decks_path}: run backfill_deck_ids.py --write first.")
        return {}
    if write:
        match_conn = sqlite3.connect(match_db, timeout=30)
        decks_conn = deck_store.connect(decks_path, timeout=30)
    else:
        match_conn = sqlite3.connect(f"file:{match_db}?mode=ro", uri=True, timeout=30)
        decks_conn = sqlite3.connect(f"file:{decks_path}?mode=ro", uri=True, timeout=30)

    out(f"match_records.db: {match_db} ({_mb(_size(match_db))})")
    out(f"decks.db:         {decks_path} ({_mb(_size(decks_path))})")
    out("Mode: WRITE" if write else "Mode: dry run (nothing is written)")
    out("")
    totals: dict = {}
    try:
        for table in tables:
            if not deck_store._table_exists(match_conn, table):
                continue
            stats: dict = {}
            started = time.time()
            deck_store.index_table(match_conn, decks_conn, table, 0, batch=batch, write=write,
                                   pause=pause if write else 0.0, stats=stats, seen=set(), stub=True)
            _legacy(match_conn, decks_conn, table, write, batch, pause if write else 0.0, stats)
            for k, v in stats.items():
                totals[k] = totals.get(k, 0) + v
            out(
                f"{table}: {stats.get('rows', 0):,} games, {stats.get('stubbed', 0):,} decks"
                f" {'stubbed' if write else 'to stub'} (+{stats.get('legacy_stubbed', 0):,} old copies),"
                f" frees {_mb(stats.get('stub_bytes_saved'))}, ids fixed {stats.get('ids_fixed', 0):,},"
                f" new ids {stats.get('ids_set', 0):,}, unreadable {stats.get('unreadable', 0):,}"
                f" [{time.time() - started:.0f} s]"
            )
        if write:
            deck_store.set_stubs_on(decks_conn, True)
            decks_conn.commit()
    finally:
        decks_conn.close()
        match_conn.close()
    out("")
    out(f"All tables: frees {_mb(totals.get('stub_bytes_saved'))} inside match_records.db")
    if write:
        out("Stubs switched on: the bot's deck index loop now stubs new games too.")
        out("Run with --vacuum late at night to shrink the file on disk.")
    return totals


def vacuum(match_db, out=print) -> None:
    match_db = str(match_db)
    before = _size(match_db)
    free = shutil.disk_usage(os.path.dirname(os.path.abspath(match_db))).free
    if free < before * 1.1:
        out(f"Not enough free disk for VACUUM: {_mb(free)} free, needs about {_mb(before)}.")
        return
    out(f"VACUUM {match_db} ({_mb(before)}); writes wait until it ends...")
    started = time.time()
    conn = sqlite3.connect(match_db, timeout=120)
    try:
        conn.execute("VACUUM")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()
    out(f"Done in {time.time() - started:.0f} s: {_mb(before)} -> {_mb(_size(match_db))}")


def undo(match_db, tables=None, batch=200, out=print) -> int:
    """Put the full deck JSON back on every stubbed row and switch stubs off."""
    match_db = str(match_db)
    decks_path = deck_store.decks_db_path(match_db)
    tables = tables or deck_store.DECK_TABLES
    match_conn = sqlite3.connect(match_db, timeout=30)
    decks_conn = deck_store.connect(decks_path, timeout=30)
    restored = 0
    try:
        deck_store.set_stubs_on(decks_conn, False)
        decks_conn.commit()
        for table in tables:
            if not deck_store._table_exists(match_conn, table):
                continue
            cols = [j for j, _ in deck_store.DECK_COLUMNS] + [LEGACY_COLUMN]
            cols = [c for c in cols if c in deck_store._columns(match_conn, table)]
            for col in cols:
                last = 0
                while True:
                    rows = match_conn.execute(
                        f"SELECT rowid, {col} FROM {table} WHERE rowid > ? ORDER BY rowid LIMIT ?",
                        (last, batch),
                    ).fetchall()
                    if not rows:
                        break
                    last = rows[-1][0]
                    stubs = [(rid, text) for rid, text in rows if deck_store.is_stub(text)]
                    if not stubs:
                        continue
                    full = deck_store.get_decks(decks_path, [deck_store.stub_id(t) for _, t in stubs])
                    changes = [(full[deck_store.stub_id(t)], rid, t) for rid, t in stubs
                               if deck_store.stub_id(t) in full]
                    match_conn.executemany(f"UPDATE {table} SET {col} = ? WHERE rowid = ? AND {col} IS ?", changes)
                    match_conn.commit()
                    restored += len(changes)
            out(f"{table}: restored")
    finally:
        decks_conn.close()
        match_conn.close()
    out(f"Put back {restored:,} full decks; stubs switched off.")
    return restored


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write", action="store_true", help="stub the decks and switch stubs on (default: dry run)")
    parser.add_argument("--vacuum", action="store_true", help="rebuild match_records.db to give the space back")
    parser.add_argument("--undo", action="store_true", help="put the full decks back and switch stubs off")
    parser.add_argument("--tables", nargs="*", help="only these match tables")
    parser.add_argument("--batch", type=int, default=200, help="rows per batch (default 200)")
    parser.add_argument("--pause", type=float, default=0.05, help="seconds between batches when writing")
    parser.add_argument("--db", default=str(MATCH_RECORDS_DB_PATH), help="path to match_records.db")
    args = parser.parse_args(argv)
    if args.undo:
        undo(args.db, tables=args.tables, batch=args.batch)
    elif args.vacuum:
        vacuum(args.db)
    else:
        shrink(args.db, write=args.write, tables=args.tables, batch=args.batch, pause=args.pause)


if __name__ == "__main__":
    main()
