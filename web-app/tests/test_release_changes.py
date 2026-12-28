"""Admin > Deploys "What changed": PRs between two release tags."""

import json

from services import release_changes as rc


def _rec(sha, subject, body=""):
    return f"{sha}\x1f2026-12-28T10:00:00-05:00\x1f{subject}\x1f{body}\x1e\n"


SHA = {k: (k * 40)[:40] for k in "abcdef"}
LOG = (
    _rec(SHA["a"], "Show what changed on Deploys page (#540)")
    + _rec(SHA["b"], "Merge pull request #539 from x/y", "Fix leaderboard filter\n\nmore")
    + _rec(SHA["c"], "Tidy README")
    + _rec(SHA["d"], "Add ticket filter (#538)")
    + _rec(SHA["e"], "Older thing (#530)")
)
TAGS = f"v1.20261228.5 {SHA['a']}\nv1.20261228.4 {SHA['d']}\nv1.20261227 {SHA['e']}\n"


def _facts():
    return rc.parse_commits(LOG), rc.parse_tags(TAGS)


def test_changes_between_two_tags():
    commits, tags = _facts()
    items = rc.changes_between("v1.20261228.4", "v1.20261228.5", commits, tags)
    assert items == [
        {"title": "Show what changed on Deploys page", "number": 540},
        {"title": "Fix leaderboard filter", "number": 539},
        {"title": "Tidy README", "number": None},
    ]
    assert [i["number"] for i in rc.changes_between("v1.20261227", "v1.20261228.4", commits, tags)] == [538]


def test_unknown_or_rollback_gives_none():
    commits, tags = _facts()
    assert rc.changes_between("v1.20261228.5", "v1.20261299", commits, tags) is None  # newer than image
    assert rc.changes_between("v1.20261228.5", "v1.20261228.4", commits, tags) is None  # rollback
    assert rc.changes_between(None, "v1.20261228.5", commits, tags) is None


def test_add_changes_and_compare_link():
    out = rc.add_changes({"kind": "canary", "tag": "v1.20261228.5", "from": "v1.20261228.4"}, _facts())
    assert len(out["changes"]) == 3
    assert out["compare_url"].endswith("/compare/v1.20261228.4...v1.20261228.5")
    rb = rc.add_changes({"kind": "rollback", "tag": "v1.20261228.4", "from": "v1.20261228.5"}, _facts())
    assert rb["changes"] is None and rb["compare_url"]
    assert rc.add_changes({"kind": "web", "tag": "v1"}, _facts())["compare_url"] is None


def test_image_files_and_own_release(tmp_path, monkeypatch):
    (tmp_path / "GIT_LOG.txt").write_text(LOG)
    # The image's own version isn't tagged yet when it is built
    (tmp_path / "GIT_TAGS.txt").write_text(f"v1.20261228.4 {SHA['d']}\n")
    monkeypatch.setenv("SUMMIT_RELEASE", "v1.20261228.5")
    commits, tags = rc.load_facts(tmp_path)
    assert tags["v1.20261228.5"] == SHA["a"]
    assert len(rc.changes_between("v1.20261228.4", "v1.20261228.5", commits, tags)) == 3


def test_deploys_api_includes_changes(admin_session, monkeypatch, tmp_path):
    rc.clear_cache()
    monkeypatch.setattr(rc, "load_facts", lambda *a, **k: _facts())
    hist = {"kind": "canary", "tag": "v1.20261228.5", "from": "v1.20261228.4", "state": "done", "started": 1}
    (tmp_path / "history.jsonl").write_text(json.dumps(hist) + "\n")
    monkeypatch.setenv("SUMMIT_DEPLOY_STATUS_DIR", str(tmp_path))
    data = admin_session.get("/api/admin/deploys").get_json()
    rc.clear_cache()
    assert data["repo_url"].startswith("https://github.com/")
    assert data["history"][0]["changes"][0]["number"] == 540
