#!/usr/bin/env bash
# Runs during the image build; a failure stops the build, so a broken image
# never reaches the server.
set -euo pipefail

/opt/venv/web/bin/python -c "import flask, gunicorn, pandas, stripe, PIL, apscheduler"
/opt/venv/bot/bin/python -c "import discord, aiohttp, PIL, anthropic"
/opt/venv/mcp/bin/python -c "import mcp"
test -f /app/web-app/frontend/dist/index.html

# Live databases are reached through symlinks (deploy/link-state.sh). SQLite
# must put the -wal/-shm files next to the REAL file, or the bot and the site
# would each get their own WAL for the same database.
/opt/venv/web/bin/python - <<'PY'
import os, sqlite3, tempfile
d = tempfile.mkdtemp()
os.makedirs(f"{d}/state"); os.makedirs(f"{d}/app")
os.symlink(f"{d}/state/x.db", f"{d}/app/x.db")      # dangling, like a new database
c = sqlite3.connect(f"{d}/app/x.db")
c.execute("pragma journal_mode=wal"); c.execute("create table t(a)"); c.commit()
c.execute("insert into t values (1)")
c.commit()
state, app = sorted(os.listdir(f"{d}/state")), sorted(os.listdir(f"{d}/app"))
assert "x.db" in state and "x.db-wal" in state and app == ["x.db"], (state, app)
print("sqlite", sqlite3.sqlite_version, "follows symlinks: ok")
PY

# Every manifest line must be well formed
awk '!/^[[:space:]]*(#|$)/ && $1 !~ /^(file|dir|mixed)$/ {print "bad line: " $0; bad=1} END {exit bad}' \
  /app/deploy/state-paths.txt
echo "selftest ok"
