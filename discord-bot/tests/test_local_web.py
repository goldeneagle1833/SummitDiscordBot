"""The bot reaches the web app over gunicorn's unix socket, else the public URL."""

import asyncio
import socket

import aiohttp

from services import local_web


def test_uses_unix_socket_when_present(tmp_path, monkeypatch):
    path = tmp_path / "web.sock"
    s = socket.socket(socket.AF_UNIX)
    s.bind(str(path))
    monkeypatch.setattr(local_web, "WEB_APP_SOCKET", str(path))

    async def go():
        session, base = local_web.local_web_session()
        async with session:
            assert isinstance(session.connector, aiohttp.UnixConnector)
        return base

    try:
        assert asyncio.run(go()) == "http://localhost"
    finally:
        s.close()


def test_falls_back_to_public_url(tmp_path, monkeypatch):
    monkeypatch.setattr(local_web, "WEB_APP_SOCKET", str(tmp_path / "missing.sock"))
    monkeypatch.setattr(local_web, "PUBLIC_WEB_APP_URL", "https://example.test")

    async def go():
        session, base = local_web.local_web_session()
        async with session:
            assert not isinstance(session.connector, aiohttp.UnixConnector)
        return base

    assert asyncio.run(go()) == "https://example.test"


def test_no_hardcoded_port_5000_left():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    for rel in ("cogs/match_confirmation_jobs.py", "cogs/lfg/persistent_confirm.py",
                "services/underdog_standings.py"):
        assert "127.0.0.1:5000" not in (root / rel).read_text(encoding="utf-8"), rel
