---
name: new-migration
description: Write a safe, re-runnable SQLite schema migration for the web app (runs on every Flask start against production). Run only when Bruce asks.
disable-model-invocation: true
argument-hint: "[database] [what changes]"
---

# Add a database migration

Change wanted: $ARGUMENTS

Migrations in `web-app/migrations/` run on **every** Flask start, against the live production SQLite files, and the bot writes to the same databases. A migration that fails, or that does something different on its second run, can break the site or the bot. Follow every rule.

## 0. Pick the right place

- **New table owned by one repository**: often no migration is needed. The repo pattern is `CREATE TABLE IF NOT EXISTS` (and `CREATE INDEX IF NOT EXISTS`) the first time the repository connects; see `web-app/repositories/item_views.py`.
- **New column on an existing table, a table several parts of the code read, an index on a big table, or a data fix**: write a migration file here.
- **Tables the Discord bot owns** (`elo.db`, `match_records.db`): the bot creates them too, in `discord-bot/repositories/` and `discord-bot/utils/database.py`. Make the same change on the bot side so a bot restart and a site restart end up with the same schema (see `migrations/add_avatar_elo_mode.py` docstring).
- Never edit an old migration that has already shipped. Add a new one.

## 1. File

`web-app/migrations/add_<what>.py` for new columns/indexes, `create_<what>_tables.py` for new tables. Copy the shape of `migrations/add_avatar_elo_mode.py`:

```python
"""<What this changes and why. Which database. Who else creates this schema.>"""
import logging
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import webapp_config

logger = logging.getLogger(__name__)

NEW_COLUMNS = ("my_column TEXT",)


def _table_exists(cur, table):
    cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,))
    return cur.fetchone() is not None


def _add_columns(cur, table, columns):
    if not _table_exists(cur, table):
        return
    existing = {row[1] for row in cur.execute(f"PRAGMA table_info({table})")}
    for column in columns:
        if column.split()[0] not in existing:
            cur.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
            logger.info("Added %s to %s", column.split()[0], table)


def migrate(db_path=None):
    # Read the path at call time so tests can point it at a temp file
    conn = sqlite3.connect(str(db_path or webapp_config.MATCH_RECORDS_DB_PATH))
    try:
        cur = conn.cursor()
        _add_columns(cur, "my_table", NEW_COLUMNS)
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    migrate()
```

(Check `webapp_config.py` for the real path constant name of the database you are changing.)

## 2. Rules

- **Idempotent**: `CREATE TABLE IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`, `CREATE TRIGGER IF NOT EXISTS`; for columns, check `PRAGMA table_info` first (SQLite has no `ADD COLUMN IF NOT EXISTS`). Data fixes must check whether they already ran (a marker row, or a `WHERE` that matches nothing the second time).
- **Missing table is fine**: if the table isn't there (fresh DB, test DB), skip quietly. Don't create the bot's tables from the site unless that is the point of the migration.
- **Additive only**: no `DROP TABLE`, `DROP COLUMN`, table rebuilds, or renames without Bruce's explicit OK. New `NOT NULL` columns need a `DEFAULT`.
- **Archive tables**: if the table has an `_archive` twin (for example `match_records` / `match_records_archive`), change both.
- **Short**: one connection, commit once, close in `finally`. Big backfills go in a script Bruce runs by hand, not in startup.
- **Never touch real data from Claude**: don't open `discord-bot/*.db` or `discord-bot/pull_from_server/*.db` (a hook blocks edits). Reading production needs Bruce's explicit OK.

## 3. Wire it into startup

In `web-app/app.py`: import it next to the other `from migrations... import ...` lines, then call it inside `create_app()` in its **own** `try/except` that logs `logger.error(f"Failed to ensure <thing>: {e}")`, after the migrations it depends on. One failing migration must not stop the others or the app.

## 4. Test

Add `web-app/tests/test_<what>.py` (see `tests/test_avatar_elo_mode.py`):

- Build the starting table with the **real live layout** (copy it from the bot's `CREATE TABLE` or `scripts/seed_databases.py`, not a guess; a made-up fixture once hid a missing column and a feature shipped broken).
- Run `migrate(...)` **twice** and assert the second run changes nothing and doesn't raise.
- Run it against a database where the table doesn't exist and assert it doesn't raise.
- Assert old rows keep their data and the new column gets its default.

Also try it against the seeded dev databases:

```bash
cd web-app && python scripts/seed_databases.py   # creates ../discord-bot/*.db if missing (local dev copies only)
python migrations/<file>.py && python migrations/<file>.py
python -m pytest tests/test_<what>.py -q
```

## 5. In the PR

Say which database and tables change, that it is additive and re-runnable, and whether the bot needs the same change deployed.
