"""PostHog MCP analytics: one $mcp_tool_call event per tool call.

Off unless POSTHOG_PROJECT_TOKEN is set (service environment, or the shared
discord-bot/.env; only the two POSTHOG_* keys are read from that file, the
service never loads the rest of it). POSTHOG_HOST defaults to US Cloud.

Privacy: events carry the tool name, outcome, timing, argument NAMES, client
app and model. Never argument values (player names, deck lists), results
(my_* data) or error text, and no identify, so events stay anonymous.
"""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

logger = logging.getLogger("summit_mcp.analytics")

DEFAULT_HOST = "https://us.i.posthog.com"
SHARED_ENV = Path(__file__).resolve().parent.parent.parent / "discord-bot" / ".env"
KEYS = ("POSTHOG_PROJECT_TOKEN", "POSTHOG_HOST")

_client = None
_handles: list = []


def _from_env_file(path: Path) -> dict[str, str]:
    """Read only the POSTHOG_* keys from a KEY=value file."""
    found: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return found
    for line in lines:
        line = line.strip()
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if sep and key in KEYS:
            found[key] = value.strip().strip("'\"")
    return found


def settings(env_file: Path = SHARED_ENV) -> tuple[str, str]:
    """(token, host); token is "" when analytics is off."""
    file_values = _from_env_file(env_file)
    token = os.environ.get("POSTHOG_PROJECT_TOKEN") or file_values.get("POSTHOG_PROJECT_TOKEN", "")
    host = os.environ.get("POSTHOG_HOST") or file_values.get("POSTHOG_HOST") or DEFAULT_HOST
    return token.strip(), host.strip().rstrip("/")


def instrument_servers(*servers) -> bool:
    """Instrument each FastMCP server once. Never raises; False when off."""
    global _client
    token, host = settings()
    if not token:
        return False
    try:
        from posthog import Posthog
        from posthog.mcp import MCPAnalyticsOptions, instrument

        if _client is None:
            _client = Posthog(token, host=host)
        options = MCPAnalyticsOptions(
            capture_parameters=False,      # no argument values
            capture_responses=False,       # no tool results
            capture_error_messages=False,  # error text can name a player
            context=False,                 # keep tool schemas unchanged
            server_build=os.environ.get("SUMMIT_MCP_BUILD") or None,
        )
        for server in servers:
            _handles.append(instrument(server, _client, options))
    except Exception:  # analytics must never take the server down
        logger.exception("PostHog MCP analytics not started")
        return False
    logger.info("PostHog MCP analytics on (%s)", host)
    return True


async def shutdown() -> None:
    """Send queued events before the process exits."""
    global _client
    for handle in _handles:
        try:
            await handle.flush()
        except Exception:
            logger.exception("PostHog flush failed")
    _handles.clear()
    if _client is not None:
        client, _client = _client, None
        try:
            await asyncio.to_thread(client.shutdown)
        except Exception:
            logger.exception("PostHog shutdown failed")
