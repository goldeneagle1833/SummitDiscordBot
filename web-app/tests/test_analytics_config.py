"""GET /api/analytics-config: the public PostHog browser key for the React app."""

import webapp_config


def test_off_without_a_token(client, monkeypatch):
    monkeypatch.setattr(webapp_config, "POSTHOG_PROJECT_TOKEN", "")
    r = client.get("/api/analytics-config")
    assert r.status_code == 200
    assert r.get_json() == {"posthog_token": None, "posthog_host": None}


def test_returns_token_and_host(client, monkeypatch):
    monkeypatch.setattr(webapp_config, "POSTHOG_PROJECT_TOKEN", "phc_test")
    monkeypatch.setattr(webapp_config, "POSTHOG_HOST", "https://us.i.posthog.com")
    body = client.get("/api/analytics-config").get_json()
    assert body == {"posthog_token": "phc_test", "posthog_host": "https://us.i.posthog.com"}
