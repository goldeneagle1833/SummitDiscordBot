"""Site deploys and canary rollouts, for Admin > Deploys.

summit-deploy (deploy/summit-deploy.sh) writes these on the server into a folder
mounted read-only into the web containers (SUMMIT_DEPLOY_STATUS_DIR):
  rollout.json   the current or last site deploy, refreshed every 30 s
  history.jsonl  the last 50 site deploys, one JSON object per line
Before the cutover to release images the folder doesn't exist: available=False.
"""

import json
import os
import time
from pathlib import Path

HISTORY_LIMIT = 30


def _status_dir() -> Path | None:
    path = os.environ.get("SUMMIT_DEPLOY_STATUS_DIR", "").strip()
    return Path(path) if path else None


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _read_history(path: Path) -> list[dict]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            out.append(item)
        if len(out) >= HISTORY_LIMIT:
            break
    return out


def deploy_status() -> dict:
    """Current rollout + recent deploys, newest first."""
    folder = _status_dir()
    release = os.environ.get("SUMMIT_RELEASE", "").strip() or None
    if folder is None or not folder.is_dir():
        return {"available": False, "release": release, "rollout": None, "history": [], "now": int(time.time())}
    from services.release_changes import REPO_URL, add_changes, _facts

    rollout = _read_json(folder / "rollout.json")
    facts = _facts()
    return {
        "available": True,
        "release": release,
        "rollout": add_changes(rollout, facts) if isinstance(rollout, dict) else None,
        "history": [add_changes(h, facts) for h in _read_history(folder / "history.jsonl")],
        "repo_url": REPO_URL,
        "now": int(time.time()),
    }
