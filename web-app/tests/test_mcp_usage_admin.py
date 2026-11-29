"""Admin page "AI Apps (MCP)" section: GET /api/admin/mcp-usage reads the MCP server's usage log."""

from datetime import datetime, timezone

import pytest


@pytest.fixture
def usage_db(tmp_path, monkeypatch):
    from mcp_server import usage

    monkeypatch.setattr(usage, "DB_PATH", tmp_path / "mcp_usage.db")
    return usage


def test_admin_sees_ai_app_usage(admin_session, usage_db):
    usage = usage_db
    now = datetime.now(timezone.utc)
    usage.record("public", "meta_report", "ok", usage.caller_key(ip="1.2.3.4"), 200, now=now)
    usage.record("public", "meta_report", "error", usage.caller_key(ip="5.6.7.8"), 90000, now=now)
    usage.record("account", "my_match_review", "ok", usage.caller_key(player_id="42"), 800, now=now)
    usage.record("account", "my_decks", "ok", usage.caller_key(player_id="42"), 400, now=now)
    usage.record("public", usage.RATE_LIMITED_TOOL, "limited", usage.caller_key(ip="5.6.7.8"), now=now)

    r = admin_session.get("/api/admin/mcp-usage?days=7")
    assert r.status_code == 200, r.get_json()
    body = r.get_json()
    t = body["totals"]
    assert t["calls"] == 5 and t["public"] == 3 and t["account"] == 2
    assert t["players"] == 1 and t["visitors"] == 2 and t["error"] == 1 and t["limited"] == 1
    tools = {x["tool"]: x for x in body["by_tool"]}
    assert tools["meta_report"]["calls"] == 2 and tools["meta_report"]["visitors"] == 2
    assert tools["my_match_review"]["players"] == 1 and tools["my_match_review"]["avg_ms"] == 800
    assert body["by_tool"][-1]["tool"] == usage.RATE_LIMITED_TOOL
    assert len(body["by_day"]) == 7 and body["by_day"][-1]["account"] == 2
    # No raw IPs or player ids in the answer
    text = r.get_data(as_text=True)
    assert "1.2.3.4" not in text and '"42"' not in text


def test_ai_app_usage_with_no_calls_yet(admin_session, usage_db):
    body = admin_session.get("/api/admin/mcp-usage?days=1").get_json()
    assert body["totals"]["calls"] == 0 and body["by_tool"] == [] and len(body["by_day"]) == 1


def test_ai_app_usage_is_admin_only(client, user_session, usage_db):
    assert client.get("/api/admin/mcp-usage").status_code in (401, 403)
    assert user_session.get("/api/admin/mcp-usage").status_code in (401, 403)


def test_admin_sees_who_signed_in(admin_session, usage_db, monkeypatch, tmp_path):
    import webapp_config
    from services import mcp_oauth

    usage = usage_db
    monkeypatch.setattr(webapp_config, "MCP_AUTH_DB_PATH", tmp_path / "mcp_auth.db")
    client = mcp_oauth.register_client({"client_name": "Claude", "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"]})
    conn = mcp_oauth._connect()
    conn.execute(
        "INSERT INTO mcp_tokens (token_hash, kind, client_id, user_id, grant_id, expires_at, created_at)"
        " VALUES ('h1', 'refresh', ?, '4242', 'g1', 9999999999, 1764300000)", (client["client_id"],))
    conn.commit()
    conn.close()
    monkeypatch.setattr("routes.api.mcp_account._display_name", lambda pid: "Golden Eagle" if pid == "4242" else None)

    now = datetime.now(timezone.utc)
    me = usage.caller_key(player_id="4242")
    stranger = usage.caller_key(player_id="9999")  # signed in once, token since cleaned up
    usage.record("account", "my_match_review", "ok", me, 100, now=now)
    usage.record("account", "my_match_review", "ok", me, 100, now=now)
    usage.record("account", "my_decks", "error", me, 100, now=now)
    usage.record("account", "my_decks", "ok", stranger, 100, now=now)
    usage.record("public", "meta_report", "ok", usage.caller_key(ip="1.2.3.4"), 100, now=now)

    body = admin_session.get("/api/admin/mcp-usage/players?days=7").get_json()
    players = body["players"]
    assert len(players) == 2
    top = players[0]
    assert top["name"] == "Golden Eagle" and top["player_id"] == "4242" and top["profile"] == "/player/4242"
    assert top["calls"] == 3 and top["error"] == 1 and top["tools"] == {"my_match_review": 2, "my_decks": 1}
    assert top["apps"] == ["Claude"]
    assert players[1]["player_id"] is None and players[1]["name"] is None and "caller" not in players[1]

    one = admin_session.get("/api/admin/mcp-usage/players?days=7&tool=my_match_review").get_json()["players"]
    assert [p["player_id"] for p in one] == ["4242"] and one[0]["calls"] == 2


def test_signed_in_players_list_is_admin_only(client, user_session, usage_db):
    assert client.get("/api/admin/mcp-usage/players").status_code in (401, 403)
    assert user_session.get("/api/admin/mcp-usage/players").status_code in (401, 403)
