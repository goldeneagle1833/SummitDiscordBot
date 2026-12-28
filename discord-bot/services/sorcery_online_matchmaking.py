"""Best-effort Play Sorcery Online table provisioning for Summit pairings."""

import asyncio
import logging
import os
import re
import urllib.parse
from pathlib import Path

import aiohttp
from dotenv import dotenv_values

from cogs.lfg.voice import NO_VOICE, VOICE
from repositories.turn_order_repo import pick_first_player, save_chooser
from utils.player_ids import is_summit_player_number


logger = logging.getLogger("discord_bot")
BOT_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
PROVISION_ATTEMPTS = 3
PROVISION_RETRY_DELAYS = (0.25, 0.75)
PSO_HOST = "playsorceryonline.com"
# PSO also serves the game from playsorcery.online; links from either are kept
PSO_HOSTS = (PSO_HOST, "playsorcery.online")
# Table names look like "glowing-lantern-citadel"
_TABLE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


# Query keys that would put a viewer in a player's seat; never kept in a shared link
_SEAT_PARAMS = {"m", "seat", "token"}


def _table_link(value) -> str | None:
    """A playsorceryonline.com (or playsorcery.online) link carrying ``table=<name>``, kept as PSO sent it.

    PSO's link (e.g. ``/?table=K7QF&join=spectator``) is kept with its path and
    query, so ``join=spectator`` survives; only seat parameters are stripped.
    """
    value = str(value or "").strip()
    if "table=" not in value:
        return None
    if value.startswith("/"):
        value = f"https://{PSO_HOST}{value}"
    elif value.startswith("?"):
        value = f"https://{PSO_HOST}/{value}"
    elif not value.lower().startswith(("http://", "https://")):
        value = f"https://{PSO_HOST}/?{value.lstrip('&')}"
    parsed = urllib.parse.urlparse(value)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    if not any(host == h or host.endswith("." + h) for h in PSO_HOSTS):
        return None
    params = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    name = next((v.strip() for k, v in params if k == "table"), "")
    if not _TABLE_NAME_RE.match(name):
        return None
    query = urllib.parse.urlencode([(k, v) for k, v in params if k.lower() not in _SEAT_PARAMS])
    return urllib.parse.urlunparse(("https", parsed.netloc.lower(), parsed.path or "/", "", query, ""))


def _named_table_link(name: str) -> str:
    """The spectator link for a table PSO only named (same shape as PSO's tableUrl)."""
    return f"https://{PSO_HOST}/?table={urllib.parse.quote(name)}&join=spectator"


_UNSAFE_SCHEMES = ("javascript:", "data:", "vbscript:", "file:")


def _strip_seat_params(value: str) -> str:
    """PSO's table link as sent, minus any parameter that would put a viewer in a seat."""
    parsed = urllib.parse.urlparse(value)
    if not parsed.query:
        return value
    params = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    kept = [(k, v) for k, v in params if k.lower() not in _SEAT_PARAMS]
    if len(kept) == len(params):
        return value  # nothing to take out: keep PSO's link exactly as sent
    if not any(k.lower() == "table" for k, _ in kept):
        return None  # a player's seat link, never a shared table link
    return urllib.parse.urlunparse(parsed._replace(query=urllib.parse.urlencode(kept)))


def table_url_from_response(data, _depth=0) -> str | None:
    """The table's shared spectator link (PSO's ``tableUrl``), if PSO sent one.

    PSO's reply format for this isn't fixed yet, so any ``table=`` link
    anywhere in the reply counts (searched breadth-first, top level first),
    and so does a bare table name under a "table"/"tableName"/"tableId" key.
    This is the shared room link, never a player's seat link (``?m=...``),
    so it is safe to show other people.
    """
    if _depth > 4:
        return None
    if _depth == 0 and isinstance(data, dict):
        # PSO's own tableUrl is saved as sent, whatever host or format
        # (Bruce, 2026-12-22); only seat parameters are taken out, since the
        # table link is shown to other people.
        sent = data.get("tableUrl") or data.get("table_url")
        if isinstance(sent, str) and sent.strip():
            sent = sent.strip()
            if not sent.lower().replace(" ", "").startswith(_UNSAFE_SCHEMES):
                if sent.startswith("/") and not sent.startswith("//"):
                    sent = f"https://{PSO_HOST}{sent}"
                shared = _strip_seat_params(sent)
                return shared[:500] if shared else None
    if isinstance(data, str):
        return _table_link(data)
    if isinstance(data, list):
        children = data
    elif isinstance(data, dict):
        for key in ("table", "tableName", "table_name", "tableId", "table_id", "tableSlug"):
            name = data.get(key)
            if isinstance(name, dict):
                # e.g. {"table": {"name": "glowing-lantern-citadel"}}
                name = name.get("name") or name.get("slug") or name.get("id")
            if isinstance(name, str) and _TABLE_NAME_RE.match(name.strip()):
                return _named_table_link(name.strip())
        children = list(data.values())
    else:
        return None
    for child in children:
        if isinstance(child, str):
            link = _table_link(child)
            if link:
                return link
    for child in children:
        if isinstance(child, (dict, list)):
            link = table_url_from_response(child, _depth + 1)
            if link:
                return link
    return None


def describe_link(value) -> str:
    """A log-safe outline of a link PSO sent: its type, scheme, host and path shape.

    Long path pieces and query values (replay ids, seat tokens) are masked, so
    the log shows why a link was turned down without keeping the link itself.
    """
    if value is None:
        return "None"
    if not isinstance(value, str):
        return f"{type(value).__name__} (not a string)"
    text = value.strip()
    if not text:
        return "empty string"
    parsed = urllib.parse.urlparse(text)
    path = "/".join(
        "<id>" if len(piece) > 12 else piece for piece in (parsed.path or "").split("/")
    )
    keys = sorted({k for k, _ in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)})
    query = f"?{'&'.join(f'{k}=...' for k in keys)}" if keys else ""
    return f"{parsed.scheme or '(no scheme)'}://{parsed.hostname or '(no host)'}{path}{query}"


def summit_matchmaking_api_key():
    """Read the shared integration key used by both Summit services."""
    file_key = dotenv_values(BOT_ENV_PATH).get("DRAFT_SORCERY_API_KEY")
    return str(file_key or os.getenv("DRAFT_SORCERY_API_KEY", "")).strip()


def _provision_player(player):
    player_id = str(player["discord_user_id"])
    entry = {
        "discordUserId": player_id,
        "displayName": player["display_name"],
        "deckUrl": player.get("deck_url") or None,
    }
    if is_summit_player_number(player_id):
        # A website-only player (no Discord): their Summit player number rides in
        # discordUserId too, so seat links come back keyed the same way.
        entry["summitUserId"] = player_id
        entry["hasDiscord"] = False
    if player.get("precon"):
        # Precon queue: PSO loads the named precon ("lavamancer" / "frostmage")
        entry["precon"] = player["precon"]
    if player.get("meta_deck"):
        # Casual: this player's deck is a near copy of a recent Top 8 deck
        # (services/meta_deck_warning.py); PSO can show the warning messages.
        entry["metaDeck"] = player["meta_deck"]
    return entry


async def provision_sorcery_online_match(
    guild_id, pairing_id, queue_type, players, voice=False, on_replay_url=None,
    on_table_url=None,
):
    """Open a Play Sorcery Online table and return {discord_user_id: seat_url}.

    Play Sorcery Online also hands back a replay link with the table; it is passed
    to ``on_replay_url`` when given. The link is stable but only plays once
    the game has been saved. The table's shared link, when PSO includes it,
    goes to ``on_table_url``.
    """
    api_key = summit_matchmaking_api_key()
    endpoint = os.getenv(
        "SORCERY_ONLINE_MATCHMAKING_URL",
        "https://playsorceryonline.com/api/internal/summit-matchmaking/matches",
    ).strip()
    if not api_key or not endpoint:
        logger.info("Play Sorcery Online matchmaking provisioning is not configured")
        return None

    payload = {
        "guildId": str(guild_id),
        "pairingId": str(pairing_id),
        "queueType": queue_type,
        "voiceType": VOICE if voice else NO_VOICE,
        "players": [_provision_player(player) for player in players],
    }
    # Who gets to choose first or second, balanced from each player's
    # history in this queue. turnOrderChooserDiscordUserId is the current
    # field (PSO asks that player to choose); firstPlayerDiscordUserId is the
    # same id, kept so PSO can still start them first until it supports the choice.
    chooser = pick_first_player(players, queue_type)
    if chooser is not None:
        payload["turnOrderChooserDiscordUserId"] = str(chooser)
        payload["firstPlayerDiscordUserId"] = str(chooser)
        save_chooser(pairing_id, queue_type, chooser)
    timeout = aiohttp.ClientTimeout(total=5, connect=2)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            for attempt in range(1, PROVISION_ATTEMPTS + 1):
                retryable = False
                try:
                    async with session.post(
                        endpoint,
                        json=payload,
                        headers={"X-API-Key": api_key},
                    ) as response:
                        if response.status == 200:
                            data = await response.json()
                            # A website-only player may come back under summitUserId
                            links = {
                                int(player.get("discordUserId") or player["summitUserId"]): player["gameUrl"]
                                for player in data.get("players", [])
                                if (player.get("discordUserId") or player.get("summitUserId"))
                                and player.get("gameUrl")
                            }
                            if len(links) != 2:
                                logger.warning(
                                    "Play Sorcery Online provisioning returned %s usable seat links",
                                    len(links),
                                )
                                return None
                            table_url = table_url_from_response(data)
                            logger.info(
                                "Play Sorcery Online table for pairing %s: fields %s, table link %s",
                                pairing_id, sorted(data), "found" if table_url else "missing",
                            )
                            if not table_url and data.get("tableUrl") is not None:
                                logger.warning(
                                    "Play Sorcery Online tableUrl for pairing %s not recognised: %s",
                                    pairing_id, describe_link(data.get("tableUrl")),
                                )
                            if table_url and on_table_url:
                                try:
                                    on_table_url(table_url)
                                except Exception as exc:
                                    logger.warning(
                                        "Could not save Play Sorcery Online table link for pairing %s: %r",
                                        pairing_id, exc,
                                    )
                            replay_url = data.get("replayUrl") or data.get("replay_url")
                            if not replay_url and ("replayUrl" in data or "replay_url" in data):
                                logger.warning(
                                    "Play Sorcery Online sent no replay link for pairing %s: %s",
                                    pairing_id,
                                    describe_link(data.get("replayUrl", data.get("replay_url"))),
                                )
                            if replay_url and on_replay_url:
                                try:
                                    if on_replay_url(replay_url) is False:
                                        logger.warning(
                                            "Play Sorcery Online replay link for pairing %s not saved: %s",
                                            pairing_id, describe_link(replay_url),
                                        )
                                except Exception as exc:
                                    logger.warning(
                                        "Could not save Play Sorcery Online replay for pairing %s: %r",
                                        pairing_id, exc,
                                    )
                            return links

                        body = await response.text()
                        retryable = response.status in {408, 425, 429} or response.status >= 500
                        logger.warning(
                            "Play Sorcery Online provisioning attempt %s/%s returned status %s: %s",
                            attempt, PROVISION_ATTEMPTS, response.status, body[:500],
                        )
                except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                    retryable = True
                    logger.warning(
                        "Play Sorcery Online provisioning attempt %s/%s failed: %r",
                        attempt, PROVISION_ATTEMPTS, exc,
                    )

                if not retryable or attempt == PROVISION_ATTEMPTS:
                    return None
                await asyncio.sleep(PROVISION_RETRY_DELAYS[attempt - 1])
    except Exception as exc:
        logger.warning("Play Sorcery Online provisioning failed: %r", exc, exc_info=True)
    return None
