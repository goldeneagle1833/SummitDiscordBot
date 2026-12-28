"""Admin > Deploys (/api/admin/deploys) and the admins-first canary cookie."""

import json

from utils.early_release import COOKIE


def _cookie(resp, name):
    return [h for h in resp.headers.getlist("Set-Cookie") if h.startswith(f"{name}=")]


def test_deploys_needs_admin(client, user_session):
    assert user_session.get("/api/admin/deploys").status_code == 403


def test_deploys_logged_out_refused(app):
    assert app.test_client().get("/api/admin/deploys").status_code in (401, 403)


def test_deploys_before_cutover(admin_session, monkeypatch):
    monkeypatch.delenv("SUMMIT_DEPLOY_STATUS_DIR", raising=False)
    monkeypatch.setenv("SUMMIT_RELEASE", "v1.20261228")
    data = admin_session.get("/api/admin/deploys").get_json()
    assert data["available"] is False
    assert data["release"] == "v1.20261228"
    assert data["rollout"] is None and data["history"] == []


def test_deploys_reads_rollout_and_history(admin_session, monkeypatch, tmp_path):
    rollout = {
        "kind": "canary", "tag": "v1.20261228.2", "from": "v1.20261228", "state": "running",
        "reason": "", "started": 100, "updated": 160, "plan": "5 20 50", "minutes": 10, "percent": 20,
        "steps": [{"percent": 5, "since": 100, "ended": 700, "verdict": "passed",
                   "new": {"requests": 40, "errors": 0, "p95": 0.2},
                   "live": {"requests": 800, "errors": 1, "p95": 0.3}}],
        "current": {"percent": 20, "since": 700, "new": {"requests": 9, "errors": 0, "p95": 0.1},
                    "live": {"requests": 50, "errors": 0, "p95": 0.1}},
    }
    (tmp_path / "rollout.json").write_text(json.dumps(rollout))
    old = [{"kind": "web", "tag": f"v1.2026122{i}", "state": "done", "started": i} for i in range(3)]
    lines = [json.dumps(h) for h in old] + ["not json", json.dumps(rollout)]
    (tmp_path / "history.jsonl").write_text("\n".join(lines) + "\n")
    monkeypatch.setenv("SUMMIT_DEPLOY_STATUS_DIR", str(tmp_path))

    data = admin_session.get("/api/admin/deploys").get_json()
    assert data["available"] is True
    assert data["rollout"]["percent"] == 20
    assert data["rollout"]["steps"][0]["verdict"] == "passed"
    # newest first, bad lines skipped
    assert [h["tag"] for h in data["history"]] == ["v1.20261228.2", "v1.20261222", "v1.20261221", "v1.20261220"]


def test_deploys_half_written_rollout(admin_session, monkeypatch, tmp_path):
    (tmp_path / "rollout.json").write_text("{")
    monkeypatch.setenv("SUMMIT_DEPLOY_STATUS_DIR", str(tmp_path))
    data = admin_session.get("/api/admin/deploys").get_json()
    assert data["available"] is True and data["rollout"] is None


def test_admin_gets_early_cookie(admin_session):
    resp = admin_session.get("/api/admin/deploys")
    set_cookie = _cookie(resp, COOKIE)
    assert set_cookie and set_cookie[0].startswith(f"{COOKIE}=1")
    # already marked: not set again
    admin_session.set_cookie(COOKIE, "1")
    assert not _cookie(admin_session.get("/api/admin/deploys"), COOKIE)


def test_non_admin_loses_early_cookie(user_session):
    user_session.set_cookie(COOKIE, "1")
    set_cookie = _cookie(user_session.get("/api/admin/deploys"), COOKIE)
    assert set_cookie and "Expires=Thu, 01 Jan 1970" in set_cookie[0]


def test_logged_out_cookie_left_alone(app):
    c = app.test_client()
    c.set_cookie(COOKIE, "1")
    assert not _cookie(c.get("/api/admin/deploys"), COOKIE)
    c2 = app.test_client()
    assert not _cookie(c2.get("/api/admin/deploys"), COOKIE)
