"""Profile view counts: visitors count once a day, the owner never; anyone can read it."""

from repositories.profile_views import ProfileViewsRepository

BROWSER = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/120"}


def _login(client, user_id):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id


def _logout(client):
    with client.session_transaction() as sess:
        sess.clear()


def _views(client, player="100"):
    _login(client, player)
    return client.get(f"/api/player/{player}/views").get_json()


def test_new_profile_has_no_views(client):
    assert _views(client) == {"total": 0, "last_7_days": 0, "since": None}


def test_refreshes_by_one_visitor_count_once(client):
    _login(client, "200")
    for _ in range(3):
        assert client.post("/api/player/100/view", headers=BROWSER).status_code == 204
    assert _views(client)["total"] == 1


def test_different_visitors_each_count(client):
    for viewer in ("200", "300"):
        _login(client, viewer)
        client.post("/api/player/100/view", headers=BROWSER)
    _logout(client)
    client.post("/api/player/100/view", headers=BROWSER, environ_base={"REMOTE_ADDR": "1.2.3.4"})
    client.post("/api/player/100/view", headers=BROWSER, environ_base={"REMOTE_ADDR": "1.2.3.4"})
    client.post("/api/player/100/view", headers=BROWSER, environ_base={"REMOTE_ADDR": "5.6.7.8"})
    assert _views(client)["total"] == 4


def test_owner_visits_do_not_count(client):
    _login(client, "100")
    client.post("/api/player/100/view", headers=BROWSER)
    assert _views(client)["total"] == 0


def test_bots_do_not_count(client):
    _logout(client)
    client.post("/api/player/100/view", headers={"User-Agent": "Discordbot/2.0"})
    client.post("/api/player/100/view", headers={"User-Agent": "Googlebot/2.1"})
    assert _views(client)["total"] == 0


def test_same_visitor_counts_again_on_a_new_day():
    repo = ProfileViewsRepository()
    assert repo.record("100", "u:200", day="2026-11-01")
    assert not repo.record("100", "u:200", day="2026-11-01")
    assert repo.record("100", "u:200", day="2026-11-28")
    assert repo.record("100", "u:300", day="2026-11-30")
    assert repo.counts("100", today="2026-11-30") == {"total": 3, "last_7_days": 2, "since": "2026-11-01"}


def test_anyone_can_read_the_count(client):
    _login(client, "200")
    client.post("/api/player/100/view", headers=BROWSER)
    assert client.get("/api/player/100/views").get_json()["total"] == 1
    _logout(client)
    assert client.get("/api/player/100/views").get_json()["total"] == 1
