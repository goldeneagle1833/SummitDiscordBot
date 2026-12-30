"""New feature announcements: bar, seen tracking, admin editor."""

from datetime import datetime, timedelta, timezone

from repositories.site_features import SiteFeaturesRepository, clean_link


def _post(client, **body):
    return client.post("/api/admin/features", json={"title": "Share buttons", **body})


class TestCleanLink:
    def test_site_paths_and_https_only(self):
        assert clean_link("/deck-rec") == "/deck-rec"
        assert clean_link("https://example.com/x") == "https://example.com/x"
        assert clean_link("//evil.com") is None
        assert clean_link("javascript:alert(1)") is None
        assert clean_link("http://example.com") is None
        assert clean_link("") is None


class TestAdmin:
    def test_non_admin_cannot_post(self, user_session):
        assert _post(user_session).status_code == 403

    def test_post_edit_hide_delete(self, admin_session):
        res = _post(admin_session, body="Copy a link to any deck.", link="/deck-rec")
        assert res.status_code == 201
        feature = res.get_json()["feature"]
        assert feature["title"] == "Share buttons" and feature["link"] == "/deck-rec"

        res = admin_session.put(f"/api/admin/features/{feature['id']}", json={"title": "Share deck links"})
        assert res.get_json()["feature"]["title"] == "Share deck links"
        assert res.get_json()["feature"]["body"] == "Copy a link to any deck."

        admin_session.put(f"/api/admin/features/{feature['id']}", json={"hidden": True})
        assert admin_session.get("/api/features/bar").get_json()["features"] == []
        assert admin_session.get("/api/features").get_json()["features"] == []
        assert admin_session.get("/api/admin/features").get_json()["features"][0]["hidden"] is True

        assert admin_session.delete(f"/api/admin/features/{feature['id']}").status_code == 200
        assert admin_session.get("/api/admin/features").get_json()["features"] == []

    def test_validation(self, admin_session):
        assert admin_session.post("/api/admin/features", json={"title": "  "}).status_code == 400
        assert _post(admin_session, title="x" * 81).status_code == 400
        assert _post(admin_session, link="javascript:alert(1)").status_code == 400
        assert admin_session.put("/api/admin/features/999", json={"title": "x"}).status_code == 404

    def test_posting_is_in_audit_log(self, admin_session):
        _post(admin_session)
        entries = admin_session.get("/api/admin/audit-log").get_json()["entries"]
        assert entries[0]["action"] == "web_feature_posted"


class TestBar:
    def test_newest_first_and_seen_for_logged_in(self, admin_session):
        first = _post(admin_session, title="One").get_json()["feature"]["id"]
        second = _post(admin_session, title="Two").get_json()["feature"]["id"]
        data = admin_session.get("/api/features/bar").get_json()
        assert [f["title"] for f in data["features"]] == ["Two", "One"]
        assert data["seen_id"] == 0

        res = admin_session.post("/api/features/seen", json={"id": second})
        assert res.get_json()["seen_id"] == second
        # Never moves backwards
        admin_session.post("/api/features/seen", json={"id": first})
        assert admin_session.get("/api/features/bar").get_json()["seen_id"] == second

    def test_logged_out_gets_features_without_seen(self, client, app):
        SiteFeaturesRepository().create("Hello", "", None, "1")
        data = client.get("/api/features/bar").get_json()
        assert data["features"][0]["title"] == "Hello"
        assert data["seen_id"] is None
        assert client.post("/api/features/seen", json={"id": 1}).status_code == 401

    def test_bad_seen_id(self, user_session):
        assert user_session.post("/api/features/seen", json={"id": "x"}).status_code == 400
        assert user_session.post("/api/features/seen", json={}).status_code == 400

    def test_old_features_leave_the_bar_but_stay_listed(self, client, app):
        repo = SiteFeaturesRepository()
        repo.create("Old", "", None, "1")
        later = datetime.now(timezone.utc) + timedelta(days=31)
        assert repo.bar_features(now=later) == []
        assert client.get("/api/features").get_json()["features"][0]["title"] == "Old"


class TestRecentUpdates:
    def test_parse_squash_and_merge_commits(self):
        from services.merged_prs import parse_log
        out = (
            "aaaaaaaa\x1f2026-12-03T20:41:56+00:00\x1fAdd Share button (#343)\x1f\x1e\n"
            "bbbbbbbb\x1f2026-12-03T19:00:00+00:00\x1fMerge pull request #300 from x/y\x1fShadow ban tools\n\nmore\x1e\n"
            "cccccccc\x1f2026-12-03T18:00:00+00:00\x1fDirect push with no PR\x1f\x1e\n"
            "dddddddd\x1f2026-12-03T17:00:00+00:00\x1fRevert thing (#343)\x1f\x1e\n"
            "eeeeeeee\x1f2026-12-03T16:00:00+00:00\x1fGuilds [pilot] (#564)\x1f\x1e\n"
        )
        prs = parse_log(out)
        assert [(p["number"], p["title"]) for p in prs] == [(343, "Add Share button"), (300, "Shadow ban tools")]

    def test_reads_real_git_checkout(self):
        from services.merged_prs import compute_merged_prs
        assert isinstance(compute_merged_prs(24 * 365 * 20), list)

    def test_bad_repo_gives_empty_list(self, tmp_path):
        from services.merged_prs import compute_merged_prs
        assert compute_merged_prs(96, repo_root=tmp_path) == []

    def test_release_image_reads_saved_git_log(self, tmp_path):
        """A release image has no .git; its build saves the log to GIT_LOG.txt."""
        from datetime import datetime, timedelta, timezone
        from services.merged_prs import compute_merged_prs
        now = datetime.now(timezone.utc)
        recent = (now - timedelta(hours=5)).isoformat()
        old = (now - timedelta(hours=200)).isoformat()
        (tmp_path / "GIT_LOG.txt").write_text(
            f"aaaaaaaa\x1f{recent}\x1fAdd Share button (#343)\x1f\x1e\n"
            f"bbbbbbbb\x1f{old}\x1fOld change (#100)\x1f\x1e\n",
            encoding="utf-8",
        )
        prs = compute_merged_prs(96, repo_root=tmp_path)
        assert [p["number"] for p in prs] == [343]

    def test_page_lists_updates_and_admin_can_hide(self, admin_session, monkeypatch):
        import routes.api.site_features as mod
        prs = [{"number": 343, "title": "Add Share button", "merged_at": "2026-12-03T16:53:27+00:00", "sha": "d11592d"},
               {"number": 316, "title": "Shadow ban", "merged_at": "2026-12-03T10:00:00+00:00", "sha": "e19ba50"}]
        monkeypatch.setattr(mod, "get_merged_prs", lambda: prs)
        data = admin_session.get("/api/features").get_json()
        assert [u["number"] for u in data["updates"]] == [343, 316]
        assert data["update_hours"] == 96

        assert admin_session.put("/api/admin/features/updates/316", json={"hidden": True}).status_code == 200
        assert [u["number"] for u in admin_session.get("/api/features").get_json()["updates"]] == [343]
        admin = admin_session.get("/api/admin/features").get_json()["updates"]
        assert [(u["number"], u["hidden"]) for u in admin] == [(343, False), (316, True)]
        # Never in the bar
        assert admin_session.get("/api/features/bar").get_json()["features"] == []

        admin_session.put("/api/admin/features/updates/316", json={"hidden": False})
        assert len(admin_session.get("/api/features").get_json()["updates"]) == 2

    def test_non_admin_cannot_hide(self, user_session):
        assert user_session.put("/api/admin/features/updates/1", json={"hidden": True}).status_code == 403
