"""PreToolUse hook: stop Claude from editing secrets and live databases.

Blocks the Edit/Write tools on:
  - .env files (discord-bot/.env etc.); .env.example stays editable
  - SQLite files: *.db, *.db-wal, *.db-shm, *.sqlite, *.sqlite3
    (including the production copies in discord-bot/pull_from_server/)
  - discord-bot/config.py (bot tokens, API keys, channel/role IDs)

Only the file-editing tools are checked. Tests and scripts that create
.db files through Python (pytest tmp_path, seed_databases.py) are not
affected, and Claude can still read these files.

Exit 0 = allowed. Exit 2 = blocked; stderr is shown to Claude.
"""

import json
import os
import sys

BLOCKED_SUFFIXES = (".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3")
BLOCKED_PATHS = ("discord-bot/config.py",)


def is_blocked(path: str) -> bool:
    norm = path.replace("\\", "/").lower()
    name = norm.rsplit("/", 1)[-1]
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return True
    if norm.endswith(BLOCKED_SUFFIXES):
        return True
    return any(norm == p or norm.endswith("/" + p) for p in BLOCKED_PATHS)


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    tool_input = payload.get("tool_input") or {}
    path = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
    if path and is_blocked(path):
        print(
            f"Blocked: {os.path.basename(path)} holds secrets or live data and "
            "must not be edited by Claude. Ask Bruce to change it by hand.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
