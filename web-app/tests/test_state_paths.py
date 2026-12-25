"""Every database the code opens must be listed in deploy/state-paths.txt.

Release images link the listed paths to the server's state folder. A database
missing from the list would be created inside one container only (the bot
and the site would each see their own empty copy) and thrown away on the next
deploy.
"""

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MANIFEST = REPO / "deploy" / "state-paths.txt"

# Folders scanned for database names, and code that is not part of the app
SCAN = ["discord-bot", "web-app", "data"]
SKIP_PARTS = {"tests", "scripts", "tools", "venv", "node_modules", "test_data", "__pycache__"}
SKIP_FILES = {"config.example.py", "check_elo_only.py", "check_matches.py",
              "verify_matches.py", "recalculate_event_elo.py", "rename_event.py"}
DB_NAME = re.compile(r"""["']([A-Za-z0-9_.-]+\.db)["']""")


def _manifest():
    entries = []
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            kind, path = line.split()[:2]
            entries.append((kind, path))
    return entries


def _covered_names():
    names, folders = set(), []
    for kind, path in _manifest():
        if kind == "file":
            names.add(Path(path).name)
        else:
            folders.append(path)
    return names, folders


def test_manifest_lines_are_valid():
    for kind, path in _manifest():
        assert kind in {"file", "dir", "mixed"}, kind
        assert not path.startswith("/") and ".." not in path, path


def test_every_database_name_in_code_is_in_the_manifest():
    names, _ = _covered_names()
    missing = {}
    for top in SCAN:
        for py in (REPO / top).rglob("*.py"):
            if SKIP_PARTS & set(py.relative_to(REPO).parts) or py.name in SKIP_FILES:
                continue
            for name in DB_NAME.findall(py.read_text(encoding="utf-8", errors="ignore")):
                if name == ".db" or name in names:
                    continue
                missing.setdefault(name, []).append(str(py.relative_to(REPO)))
    # Databases that live inside a listed folder (web-app/data, data) are fine
    allowed_in_folders = {"search_history.db", "deck_finder_embeddings.cache.db", "streamers.db"}
    missing = {k: v for k, v in missing.items() if k not in allowed_in_folders}
    assert not missing, (
        "Add these databases to deploy/state-paths.txt so release images keep "
        f"them on the server: {missing}"
    )
