"""Site deploys and canary rollouts, for Admin > Deploys.

summit-deploy (deploy/summit-deploy.sh) writes these on the server into a folder
mounted read-only into the web containers (SUMMIT_DEPLOY_STATUS_DIR):
  rollout.json   the current or last site deploy, refreshed every 30 s
  history.jsonl  the last 50 site deploys, one JSON object per line
Before the cutover to release images the folder doesn't exist: available=False.

Force deploy (the button on Admin > Deploys) writes deploy-requests/force into
the state folder (SUMMIT_STATE_DIR, writable). A canary rolling out picks it up
and goes live for everyone at once; otherwise the summit-deploy-force systemd
unit on the server deploys all at once. summit-deploy writes force-ready into
the status folder once that unit is installed.
"""

import json
import os
import time
from pathlib import Path

HISTORY_LIMIT = 30
FORCE_STALE_SECONDS = 15 * 60   # a request nobody picked up by then is dropped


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


def _force_file() -> Path | None:
    state = os.environ.get("SUMMIT_STATE_DIR", "").strip()
    return Path(state) / "deploy-requests" / "force" if state else None


def _read_force_request(path: Path | None) -> dict | None:
    if path is None:
        return None
    try:
        text = path.read_text(encoding="utf-8")
        at = int(path.stat().st_mtime)
    except OSError:
        return None
    fields = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
    return {"by": fields.get("by", ""), "bot": fields.get("bot") == "1", "at": at}


def _version_key(tag: str):
    return [int(p) if p.isdigit() else 0 for p in tag.lstrip("v").split(".")]


def force_target(history: list[dict], live: str | None) -> str | None:
    """The release a forced deploy would put live (same rule as summit-deploy
    force_tag): the newest deploy's release if it failed and is newer than
    live, else live again. The server also checks the image is still there."""
    last = history[0] if history else None
    if last and last.get("state") == "failed" and last.get("kind") in ("canary", "web"):
        tag = last.get("tag") or ""
        if tag and tag != live:
            if not (live and live.startswith("v") and tag.startswith("v")) or _version_key(tag) > _version_key(live):
                return tag
    return live


def force_info(folder: Path | None, rollout, history: list[dict] | None = None, live: str | None = None) -> dict:
    """Whether Force deploy can be used now, and a request still waiting."""
    running = isinstance(rollout, dict) and rollout.get("state") == "running"
    watcher = folder is not None and (folder / "force-ready").is_file()
    pending = _read_force_request(_force_file())
    return {
        # A running canary checks for the request itself; otherwise the
        # server's watcher (installed by the first deploy with this code) must be there
        "ready": _force_file() is not None and (watcher or (running and rollout.get("kind") == "canary")),
        "mode": "skip_canary" if running and rollout.get("kind") == "canary" else ("wait" if running else "deploy"),
        "pending": pending,
        "tag": force_target(history or [], live),
    }


def request_force(admin_name: str, bot: bool) -> tuple[dict, int]:
    """Write the force deploy request for the server. Returns (body, status)."""
    folder = _status_dir()
    if folder is None or not folder.is_dir():
        return {"error": "Deploys aren't available on this server"}, 503
    rollout = _read_json(folder / "rollout.json")
    info = force_info(folder, rollout)
    if not info["ready"]:
        return {"error": "The server can't take a forced deploy yet. It can after the next deploy finishes."}, 503
    if info["mode"] == "wait":
        return {"error": "A deploy is already running. Wait for it to finish, then try again."}, 409
    path = _force_file()
    pending = info["pending"]
    if pending and time.time() - pending["at"] < FORCE_STALE_SECONDS:
        return {"error": f"{pending['by'] or 'An admin'} already forced a deploy; it starts in a moment."}, 409
    name = "".join(ch for ch in (admin_name or "") if ch.isalnum() or ch in " ._-")[:40] or "an admin"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("force.tmp")
    tmp.write_text(f"by={name}\nbot={1 if bot else 0}\nat={int(time.time())}\n", encoding="utf-8")
    tmp.replace(path)
    return {"ok": True, "mode": info["mode"], "by": name, "bot": bool(bot)}, 202


def _live_release(folder: Path, rollout, history: list[dict]) -> str | None:
    """The release everyone is on: the newest finished site deploy's tag."""
    for h in history:
        if h.get("state") == "done":
            return h.get("tag")
    return None


def deploy_status() -> dict:
    """Current rollout + recent deploys, newest first."""
    folder = _status_dir()
    release = os.environ.get("SUMMIT_RELEASE", "").strip() or None
    if folder is None or not folder.is_dir():
        return {"available": False, "release": release, "rollout": None, "history": [], "now": int(time.time())}
    from services.release_changes import REPO_URL, add_changes, _facts

    rollout = _read_json(folder / "rollout.json")
    history = _read_history(folder / "history.jsonl")
    live = _live_release(folder, rollout, history) or release
    facts = _facts()
    return {
        "available": True,
        "release": release,
        "rollout": add_changes(rollout, facts) if isinstance(rollout, dict) else None,
        "history": [add_changes(h, facts) for h in history],
        "repo_url": REPO_URL,
        "force": force_info(folder, rollout, history, live),
        "now": int(time.time()),
    }
