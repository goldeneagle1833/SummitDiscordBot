"""Recently merged pull requests, for the "Recent updates" list on /new-features.

Read from the server's own git checkout (each deploy resets it to the latest
main), never from GitHub per visitor. A release image has no .git folder, so
its build writes the same `git log` output to GIT_LOG.txt and that is read
instead. Squash merges look like
"Add Share button to Deck Rec deck pages (#343)"; only commits with a PR
number count. Worked out at most once every CACHE_SECONDS per worker.
"""

from __future__ import annotations

import logging
import re
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
WINDOW_HOURS = 96
CACHE_SECONDS = 600

_SQUASH = re.compile(r"^(?P<title>.+?)\s*\(#(?P<number>\d+)\)\s*$")
_MERGE = re.compile(r"^Merge pull request #(?P<number>\d+)\b")

_cache: dict = {"at": 0.0, "prs": None}
_lock = threading.Lock()


def parse_log(output: str) -> list[dict]:
    """git log lines (sha \\x1f ISO date \\x1f subject \\x1f body) -> PRs, newest first."""
    prs, seen = [], set()
    for record in output.split("\x1e"):
        parts = record.strip("\n").split("\x1f")
        if len(parts) < 3:
            continue
        sha, merged_at, subject = parts[0].strip(), parts[1].strip(), parts[2].strip()
        body = parts[3].strip() if len(parts) > 3 else ""
        m = _SQUASH.match(subject)
        if m:
            number, title = int(m["number"]), m["title"].strip()
        else:
            m = _MERGE.match(subject)
            if not m:
                continue
            number = int(m["number"])
            # A merge commit's PR title is the first line of its body
            title = (body.splitlines() or [""])[0].strip() or subject
        # Pilot work merged before it's public: "[pilot]" in the PR title keeps it off New Features
        if number in seen or not title or "[pilot]" in title.lower():
            continue
        seen.add(number)
        prs.append({"number": number, "title": title, "merged_at": merged_at, "sha": sha[:7]})
    return prs


# Written by the image build (deploy/write-git-facts.sh); same format as below
GIT_LOG_FILE = "GIT_LOG.txt"


def _within(prs: list[dict], hours: int) -> list[dict]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    kept = []
    for pr in prs:
        try:
            if datetime.fromisoformat(pr["merged_at"]) >= cutoff:
                kept.append(pr)
        except ValueError:
            continue
    return kept


def compute_merged_prs(hours: int = WINDOW_HOURS, repo_root: Path = REPO_ROOT) -> list[dict]:
    if not (repo_root / ".git").exists() and (repo_root / GIT_LOG_FILE).is_file():
        try:
            out = (repo_root / GIT_LOG_FILE).read_text(encoding="utf-8")
        except OSError:
            logger.warning("merged PR lookup failed", exc_info=True)
            return []
        return _within(parse_log(out), hours)
    try:
        out = subprocess.run(
            ["git", "-C", str(repo_root), "log", "HEAD", "--first-parent",
             f"--since={int(hours)} hours ago", "--format=%H%x1f%cI%x1f%s%x1f%b%x1e"],
            capture_output=True, text=True, timeout=10, check=True,
        ).stdout
    except Exception:
        logger.warning("merged PR lookup failed", exc_info=True)
        return []
    return parse_log(out)


def get_merged_prs() -> list[dict]:
    """Cached compute_merged_prs()."""
    with _lock:
        if _cache["prs"] is not None and time.time() - _cache["at"] < CACHE_SECONDS:
            return _cache["prs"]
    prs = compute_merged_prs()
    with _lock:
        _cache["prs"] = prs
        _cache["at"] = time.time()
    return prs


def clear_cache() -> None:
    with _lock:
        _cache["prs"] = None
        _cache["at"] = 0.0
