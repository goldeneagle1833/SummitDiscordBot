"""About page season stats window + Membership / Past Seasons page content."""

from repositories.explorer import ExplorerRepository


def _event(repo, season_id, cardeio_id, date, venue, players):
    with repo._conn() as conn:
        cur = conn.execute(
            """INSERT INTO explorer_events (season_id, cardeio_event_id, event_name, event_date,
                                           total_players, venue_name)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (season_id, cardeio_id, f"Event {cardeio_id}", date, len(players), venue),
        )
        event_id = cur.lastrowid
        for i, uid in enumerate(players, start=1):
            conn.execute(
                """INSERT INTO explorer_results (event_id, cardeio_user_id, display_name,
                                                final_standing, wins, total_players)
                   VALUES (?, ?, ?, ?, 0, ?)""",
                (event_id, uid, uid, i, len(players)),
            )
        conn.commit()


class TestSeasonStats:
    def test_counts_only_events_in_the_window(self, client, app):
        repo = ExplorerRepository()
        season = repo.create_season("Season 3", None, "{}")
        _event(repo, season["id"], "a", "2027-03-01T15:00:00Z", "Waterloo Games", ["p1", "p2"])
        _event(repo, season["id"], "b", "2027-11-30", "Dragon's Lair", ["p2", "p3"])
        _event(repo, season["id"], "c", "2027-02-28", "Early Store", ["p9"])     # before
        _event(repo, season["id"], "d", "2027-12-01", "Late Store", ["p8"])      # after
        _event(repo, season["id"], "e", "2027-06-05", "waterloo games ", ["p1"])  # same store

        body = client.get("/api/explorer/season-stats").get_json()
        assert body["start"] == "2027-03-01" and body["end"] == "2027-11-30"
        assert body["events"] == 3
        assert body["explorers"] == 3
        assert body["stores"] == 2

    def test_empty(self, client, app):
        body = client.get("/api/explorer/season-stats").get_json()
        assert (body["events"], body["explorers"], body["stores"]) == (0, 0, 0)


class TestCmsPages:
    def test_membership_and_past_seasons_sections_save(self, admin_session, app):
        content = admin_session.get("/api/explorer/site-content").get_json()
        assert content["membership_sections"] == [] and content["past_seasons_sections"] == []
        content["membership_sections"] = [{"title": "Why join", "body": "Support the Series."}]
        content["past_seasons_sections"] = [{"title": "Season 2", "body": "Winner: Someone", "hidden": True}]
        saved = admin_session.post("/api/explorer/site-content", json=content)
        assert saved.status_code == 200
        body = saved.get_json()
        assert body["membership_sections"][0]["title"] == "Why join"
        assert body["past_seasons_sections"][0]["hidden"] is True

    def test_section_pictures_must_be_uploaded(self, admin_session, app):
        content = admin_session.get("/api/explorer/site-content").get_json()
        content["past_seasons_sections"] = [{"title": "x", "images": ["https://evil.example/a.png"]}]
        assert admin_session.post("/api/explorer/site-content", json=content).status_code == 400
