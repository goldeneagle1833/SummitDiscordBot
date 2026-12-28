"""What changed in each release, for Admin > Deploys.

A release is a version tag (v1.YYYYMMDD[.N]) on a main commit. The changes
from release A to release B are the first-parent commits after A up to and
including B; a squash merge names its PR ("Add Share button (#343)").

Read from the server's own files, never from GitHub per visitor. A release
image has no .git folder, so its build saves the facts next to the code
(deploy/write-git-facts.sh):
  GIT_LOG.txt   a month of first-parent history (same as /new-features)
  GIT_TAGS.txt  "<tag> <commit sha>" for every version tag
The image's own version is tagged only after it is built, so it is not in
GIT_TAGS.txt; it is the newest commit of GIT_LOG.txt (HEAD).
A release newer than the one serving the page, or older than a month, can't be
worked out here: those get only the GitHub compare link.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
REPO_URL = "https://github.com/goldeneagle1833/SummitDiscordBot"
GIT_LOG_FILE = "GIT_LOG.txt"
GIT_TAGS_FILE = "GIT_TAGS.txt"
CACHE_SECONDS = 600
MAX_ITEMS = 40

_SQUASH = re.compile(r"^(?P<title>.+?)\s*\(#(?P<number>\d+)\)\s*$")
_MERGE = re.compile(r"^Merge pull request #(?P<number>\d+)\b")

_cache: dict = {"at": 0.0, "facts": None}
_lock = threading.Lock()


def parse_commits(output: str) -> list[dict]:
    """git log records (sha \\x1f date \\x1f subject \\x1f body \\x1e) -> commits, newest first."""
    commits = []
    for record in output.split("\x1e"):
        parts = record.strip("\n").split("\x1f")
        if len(parts) < 3 or not parts[0].strip():
            continue
        commits.append({
            "sha": parts[0].strip(),
            "subject": parts[2].strip(),
            "body": parts[3].strip() if len(parts) > 3 else "",
        })
    return commits


def parse_tags(text: str) -> dict[str, str]:
    """'<tag> <sha>' lines -> {tag: sha}."""
    tags = {}
    for line in text.splitlines():
        bits = line.split()
        if len(bits) >= 2:
            tags[bits[0]] = bits[1]
    return tags


def describe(commit: dict) -> dict:
    """One bullet: the PR title and number, or the commit subject."""
    subject = commit["subject"]
    m = _SQUASH.match(subject)
    if m:
        return {"title": m["title"].strip(), "number": int(m["number"])}
    m = _MERGE.match(subject)
    if m:
        title = (commit["body"].splitlines() or [""])[0].strip() or subject
        return {"title": title, "number": int(m["number"])}
    return {"title": subject, "number": None}


def _git(repo_root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo_root), *args],
        capture_output=True, text=True, timeout=10, check=True,
    ).stdout


def load_facts(repo_root: Path = REPO_ROOT) -> tuple[list[dict], dict[str, str]]:
    """(commits newest first, {tag: sha}) from the image files or a git checkout."""
    commits, tags = [], {}
    try:
        if (repo_root / ".git").exists():
            commits = parse_commits(_git(
                repo_root, "log", "HEAD", "--first-parent", "--since=30 days ago",
                "--format=%H%x1f%cI%x1f%s%x1f%b%x1e"))
            tags = parse_tags(_git(
                repo_root, "for-each-ref", "refs/tags/v*",
                "--format=%(refname:short) %(*objectname)%(objectname)"))
        else:
            if (repo_root / GIT_LOG_FILE).is_file():
                commits = parse_commits((repo_root / GIT_LOG_FILE).read_text(encoding="utf-8"))
            if (repo_root / GIT_TAGS_FILE).is_file():
                tags = parse_tags((repo_root / GIT_TAGS_FILE).read_text(encoding="utf-8"))
    except Exception:
        logger.warning("release changes lookup failed", exc_info=True)
    # An annotated tag prints "<commit><tag object>"; keep the commit
    tags = {t: s[:40] for t, s in tags.items()}
    release = os.environ.get("SUMMIT_RELEASE", "").strip()
    if release and release not in tags and commits:
        tags[release] = commits[0]["sha"]
    return commits, tags


def _facts():
    with _lock:
        if _cache["facts"] is not None and time.time() - _cache["at"] < CACHE_SECONDS:
            return _cache["facts"]
    facts = load_facts()
    with _lock:
        _cache["facts"] = facts
        _cache["at"] = time.time()
    return facts


def clear_cache() -> None:
    with _lock:
        _cache["facts"] = None
        _cache["at"] = 0.0


def changes_between(old: str | None, new: str | None, commits: list[dict], tags: dict[str, str]):
    """Bullets for the commits after `old` up to `new`, or None if unknown here."""
    if not old or not new:
        return None
    index = {c["sha"]: i for i, c in enumerate(commits)}
    i_new, i_old = index.get(tags.get(new, "")), index.get(tags.get(old, ""))
    if i_new is None or i_old is None or i_new > i_old:
        return None  # newer than this image, older than a month, or a rollback
    items, seen = [], set()
    for commit in commits[i_new:i_old]:
        item = {**describe(commit), "sha": commit["sha"]}
        if item["number"] is not None:
            if item["number"] in seen:
                continue
            seen.add(item["number"])
        items.append(item)
    return items[:MAX_ITEMS]


def compare_url(old: str | None, new: str | None) -> str | None:
    if not old or not new or old == new:
        return None
    return f"{REPO_URL}/compare/{old}...{new}"


def add_changes(deploy: dict | None, facts=None, page_facts=None) -> dict | None:
    """Copy of a rollout / history entry with `changes` (each with site `links`) and `compare_url`."""
    if not isinstance(deploy, dict):
        return deploy
    commits, tags = facts if facts is not None else _facts()
    old, new = deploy.get("from"), deploy.get("tag")
    out = dict(deploy)
    changes = None if deploy.get("kind") == "rollback" else changes_between(old, new, commits, tags)
    if changes:
        from services.release_pages import links_for_commit
        for item in changes:
            item["links"] = links_for_commit(item["sha"], page_facts)
    out["changes"] = changes
    out["compare_url"] = compare_url(old, new)
    return out
