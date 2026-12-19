"""Explorer Standings service — event import and leaderboard computation."""

import html
import json
import logging
import re
import statistics
from collections import Counter

import requests

logger = logging.getLogger(__name__)

SORCERY_TRPC_BASE = "https://sorcerytcg.com/api/trpc"
SORCERY_EVENT_URL_RE = re.compile(
    r"https?://(?:play\.)?sorcerytcg\.com/events/([A-Za-z0-9_-]+)", re.IGNORECASE
)
SORCERY_STORE_URL_RE = re.compile(
    r"https?://(?:play\.)?sorcerytcg\.com/stores/([A-Za-z0-9_-]+)", re.IGNORECASE
)

DEFAULT_POINTS_CONFIG = {
    "participation": 10,
    "bonus_pathfinder": {"0": 5, "1": 4, "2": 3},
    "persecutor": {"1": 10, "2": 5, "3": 4, "4": 4, "5": 3, "6": 3, "7": 2, "8": 2},
    "trials_threshold": 10,
}


class ExplorerFetchError(Exception):
    """Raised when sorcerytcg.com API call fails."""


def _normalize_name(name: str) -> str:
    """Lowercase, strip whitespace and common separators for fuzzy matching."""
    return re.sub(r"[\s_\-\.]+", "", name.strip().lower())


# Next.js streams the React Server Components payload into the page as
# self.__next_f.push([1, "<JSON-escaped string>"]) calls.
_NEXT_CHUNK_RE = re.compile(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)')


def _iter_json_arrays(text: str, marker: str):
    """Yield each JSON array that directly follows ``marker`` in ``text``.

    ``marker`` must end with the opening bracket. Arrays that don't parse are
    skipped rather than raised, since the page payload is best-effort input.
    """
    search_from = 0
    while True:
        start = text.find(marker, search_from)
        if start == -1:
            return
        open_at = start + len(marker) - 1
        end = _matching_bracket(text, open_at)
        search_from = open_at + 1
        if end is None:
            continue
        try:
            parsed = json.loads(text[open_at:end + 1])
        except ValueError:
            continue
        if isinstance(parsed, list):
            yield parsed


def _matching_bracket(text: str, open_at: int) -> int | None:
    """Index of the ``]`` closing the ``[`` at ``open_at``, respecting JSON strings."""
    depth = 0
    in_string = False
    escaped = False
    for i in range(open_at, len(text)):
        ch = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return i
    return None


def trpc_error_detail(resp) -> str:
    """Pull sorcerytcg.com's own explanation out of a failed tRPC response.

    tRPC answers errors with [{"error": {"json": {"message": ..., "data":
    {"code": "BAD_REQUEST"}}}}]. Without this we only ever saw "returned 400",
    which says nothing about why. Falls back to the first bit of the body.
    """
    try:
        body = resp.json()
    except ValueError:
        text = (getattr(resp, "text", "") or "").strip()
        return text[:300]
    items = body if isinstance(body, list) else [body]
    for item in items:
        if not isinstance(item, dict):
            continue
        err = item.get("error") or {}
        err = err.get("json", err) if isinstance(err, dict) else {}
        if not isinstance(err, dict):
            continue
        message = str(err.get("message") or "").strip()
        code = ((err.get("data") or {}).get("code") or "") if isinstance(err.get("data"), dict) else ""
        if message or code:
            # Zod validation errors arrive as a JSON list in the message.
            try:
                issues = json.loads(message)
                if isinstance(issues, list):
                    message = "; ".join(
                        f"{'.'.join(str(x) for x in (i.get('path') or [])) or 'input'}: {i.get('message', '')}"
                        for i in issues if isinstance(i, dict)
                    )
            except ValueError:
                pass
            return f"{code}: {message}".strip(": ")[:300]
    return json.dumps(body)[:300]


def event_fetch_error_message(status_code: int, event_id: str, detail: str) -> str:
    """Plain-English error for a failed event lookup, with the site's reason."""
    if "No procedure found" in detail:
        lead = (
            "sorcerytcg.com changed how events are loaded, so the importer needs an update "
            f"(event {event_id} itself is fine)."
        )
    elif status_code == 404 or "NOT_FOUND" in detail:
        lead = f"sorcerytcg.com couldn't find event {event_id}. Check the link is right and the event is public."
    elif status_code in (401, 403) or "UNAUTHORIZED" in detail or "FORBIDDEN" in detail:
        lead = f"sorcerytcg.com won't share event {event_id} without a login (it may be private)."
    elif status_code >= 500:
        lead = f"sorcerytcg.com had a problem loading event {event_id} (HTTP {status_code}). Try again in a few minutes."
    else:
        lead = (
            f"sorcerytcg.com refused our request for event {event_id} (HTTP {status_code}). "
            "Their site may have changed how events are loaded, so the importer needs an update."
        )
    return f"{lead} Their reply: {detail}" if detail else lead


# sorcerytcg.com moved its event calls under "play." on 2026-11-26
# (event.get -> play.getEvent, event.playerSnapshot -> play.getPlayerSnapshot,
# event.search -> play.searchEvents, store.get -> play.getStore).
EVENT_GET_PROCEDURE = "play.getEvent"
EVENT_ROUND_PROCEDURE = "play.getEventRound"
PLAYER_SNAPSHOT_PROCEDURE = "play.getPlayerSnapshot"
EVENT_SEARCH_PROCEDURE = "play.searchEvents"
STORE_GET_PROCEDURE = "play.getStore"
ROUND_BATCH_SIZE = 4


def request_event_get(event_id: str, timeout: int = 15):
    """GET play.getEvent for one event in compact mode.

    The reply is {"event": {...}, "standings": [...], "historyRevision": n}.
    Since Nov 2026 the players carry no ``seats`` and the rounds no
    ``pairings``; ``event_from_reply`` fetches the rounds and puts the seats
    back where the importers look. ``compact: true`` is still sent because the
    old procedure refused big events without it and the new one accepts it.
    """
    return requests.get(
        f"{SORCERY_TRPC_BASE}/{EVENT_GET_PROCEDURE}",
        params={
            "batch": "1",
            "input": json.dumps({"0": {"json": {"id": event_id, "compact": True}}}),
        },
        timeout=timeout,
    )


def has_played(player: dict) -> bool:
    """True when a registration played at least one game (seats or record)."""
    if player.get("seats"):
        return True
    record = player.get("record") or {}
    return any(record.get(k) for k in ("wins", "losses", "draws"))


def is_active_player(player: dict) -> bool:
    """Counted in the field: still registered, or dropped after playing."""
    return player.get("status") != "Dropped" or has_played(player)


def api_registration_standings(event: dict) -> dict[str, int]:
    """{registration id: final position} from play.getEvent's standings list."""
    standings = {}
    for row in event.get("standings") or []:
        if isinstance(row, dict) and row.get("id") and isinstance(row.get("position"), int):
            standings[row["id"]] = row["position"]
    return standings


def fetch_round_pairings(event_id: str, event: dict, revision: int = 0, timeout: int = 30) -> str:
    """Fill phases[].rounds[].pairings from play.getEventRound.

    Returns "" on success, else a short note of what failed, so imports can
    still save decks and standings when the round lookups break.
    """
    rounds = [
        rnd for phase in event.get("phases") or [] for rnd in (phase.get("rounds") or [])
        if isinstance(rnd, dict) and rnd.get("id") and not rnd.get("pairings")
    ]
    failed = 0
    for i in range(0, len(rounds), ROUND_BATCH_SIZE):
        batch = rounds[i:i + ROUND_BATCH_SIZE]
        inputs = {
            str(j): {"json": {"id": event_id, "roundId": rnd["id"], "revision": revision or 0}}
            for j, rnd in enumerate(batch)
        }
        try:
            resp = requests.get(
                f"{SORCERY_TRPC_BASE}/" + ",".join([EVENT_ROUND_PROCEDURE] * len(batch)),
                params={"batch": "1", "input": json.dumps(inputs)},
                timeout=timeout,
            )
            body = resp.json() if resp.status_code in (200, 207) else None
        except (requests.exceptions.RequestException, ValueError) as exc:
            logger.warning("Round fetch for %s failed: %s", event_id, exc)
            body = None
        if not isinstance(body, list):
            if body is None:
                logger.warning("Round fetch for %s returned %s", event_id, getattr(resp, "status_code", "?"))
            failed += len(batch)
            continue
        for j, rnd in enumerate(batch):
            data = (((body[j] if j < len(body) else {}) or {}).get("result") or {}).get("data") or {}
            pairings = (data.get("json") or {}).get("pairings") if isinstance(data, dict) else None
            if isinstance(pairings, list):
                rnd["pairings"] = pairings
            else:
                failed += 1
    if failed:
        return f"Couldn't load results for {failed} of {len(rounds)} rounds from sorcerytcg.com"
    return ""


def event_from_reply(data, event_id: str, with_pairings: bool = True) -> dict:
    """Turn a play.getEvent reply into the event dict the importers read.

    Copies the standings onto the event (``event["standings"]`` and each
    player's ``record``), fetches round pairings when asked, then rebuilds
    players[].seats. Raises ValueError when the reply has no usable event.
    """
    if not isinstance(data, dict) or not isinstance(data.get("event"), dict):
        raise ValueError(f"sorcerytcg.com sent no event data for {event_id}.")
    event = data["event"]
    standings = data.get("standings")
    if isinstance(standings, list) and standings:
        event["standings"] = standings
        by_registration = {s.get("id"): s for s in standings if isinstance(s, dict)}
        for player in event.get("players") or []:
            row = by_registration.get(player.get("id")) if isinstance(player, dict) else None
            if row:
                player["record"] = {
                    k: row.get(k) for k in ("position", "score", "wins", "losses", "draws")
                }
    if with_pairings:
        note = fetch_round_pairings(event_id, event, data.get("historyRevision") or 0)
        if note:
            event["pairings_error"] = note
    return check_event_payload(event, event_id)


def attach_seats_from_phases(event: dict) -> dict:
    """Rebuild players[].seats from phases[].rounds[].pairings (compact replies).

    Each rebuilt seat has the old shape the importers read:
    {"round": {"number", "phase": {"structure"}}, "result": {...},
     "pairing": {"seats": [...]}, "registrationId": ...}.
    Round numbers run on across phases (Swiss 1-9, then top cut 10, 11, 12)
    so the newest match still sorts first; the site already numbers them that
    way, and a phase that restarts at 1 is shifted to match. Players that already carry seats
    (full replies) are left alone.
    """
    players = event.get("players")
    if not isinstance(players, list) or any(p.get("seats") for p in players if isinstance(p, dict)):
        return event

    seats_by_registration: dict[str, list] = {}
    last_number = 0
    planned = 0  # rounds the earlier phases were scheduled for
    for phase in sorted(event.get("phases") or [], key=lambda ph: ph.get("number") or 0):
        rounds = phase.get("rounds") or []
        earlier_planned = planned
        planned += phase.get("roundCount") or 0
        if not rounds:
            continue
        phase_info = {"structure": phase.get("structure") or "", "type": phase.get("type")}
        # The live site numbers rounds across phases already (Swiss 1-9, top
        # cut 10-12); only shift a phase whose numbering starts over.
        first = min((r.get("number") or 0) for r in rounds)
        shift = max(last_number, earlier_planned) if first <= last_number else 0
        for rnd in rounds:
            number = (rnd.get("number") or 0) + shift
            last_number = max(last_number, number)
            round_info = {"number": number, "phase": phase_info}
            for pairing in rnd.get("pairings") or []:
                for seat in pairing.get("seats") or []:
                    registration_id = seat.get("registrationId")
                    if not registration_id:
                        continue
                    seats_by_registration.setdefault(registration_id, []).append({
                        **seat,
                        "round": round_info,
                        "pairing": pairing,
                    })

    if seats_by_registration:
        for player in players:
            if isinstance(player, dict) and player.get("id") in seats_by_registration:
                player["seats"] = seats_by_registration[player["id"]]
    return event


def check_event_payload(event, event_id: str) -> dict:
    """Make sure a play.getEvent payload is usable; say what we got if not."""
    if not isinstance(event, dict):
        raise ValueError(f"sorcerytcg.com sent no event data for {event_id}.")
    if not isinstance(event.get("players"), list):
        keys = ", ".join(sorted(event.keys())[:40])
        raise ValueError(
            f"sorcerytcg.com sent event {event_id} without its player list, so the "
            f"importer needs an update. Fields received: {keys}"
        )
    return attach_seats_from_phases(event)


class ExplorerService:
    def fetch_event_data(self, url: str) -> dict:
        """Fetch and structure event data from a sorcerytcg.com event URL.

        Returns a dict with keys:
          event_name, event_date, total_players, venue_name, play_format,
          top_cut_size, cardeio_event_id, cardeio_swiss_phase_id,
          cardeio_final_tournament_id, results
        """
        match = SORCERY_EVENT_URL_RE.match(url.strip())
        if not match:
            raise ValueError(
                "URL must be in the format https://sorcerytcg.com/events/{id}"
            )
        event_id = match.group(1)

        event = self._fetch_event_trpc(event_id)

        players_data = event.get("players", [])

        # Derive play format from phases
        phases = event.get("phases", [])
        play_format = None
        for phase in phases:
            if phase.get("type") == "Play":
                play_format = phase.get("format")
                break

        # Standings order: play.getEvent's own standings list (keyed by
        # registration id), else the Play Network page as before.
        registration_standings = api_registration_standings(event)
        html_standings = {}
        if not registration_standings:
            page_html = self._fetch_page_html(url)
            html_standings = self._parse_page_standings(page_html)
            registration_standings = self._parse_registration_standings(page_html)

        results = self._build_results(players_data, html_standings, registration_standings)
        unmatched = [r["display_name"] for r in results if not r.pop("_official_rank")]

        # Extract venue name from store or owner
        venue_name = None
        store = event.get("store")
        if store:
            venue_name = store.get("name")
        if not venue_name:
            owner = event.get("owner")
            if owner:
                venue_name = owner.get("name")

        event_date = (event.get("startsAt") or "")
        if event_date:
            event_date = event_date[:10]  # YYYY-MM-DD

        return {
            "event_id": event_id,
            "event_name": event.get("title", ""),
            "event_date": event_date or None,
            "total_players": len([p for p in players_data if is_active_player(p)]),
            "venue_name": venue_name,
            "play_format": play_format,
            "top_cut_size": self.top_cut_size(event),
            "results": results,
            # "official" = order taken from the sorcerytcg.com standings list;
            # "estimated" = scrape failed for some/all players, order falls back
            # to Swiss points without tiebreakers and may not match the site.
            "standings_source": "official" if results and not unmatched else "estimated",
            "unmatched_players": unmatched,
        }

    @staticmethod
    def _fetch_page_html(url: str) -> str:
        """Fetch the event page HTML that carries the Play Network standings.

        Returns "" on any failure so callers fall back to algorithmic ranking.
        """
        try:
            resp = requests.get(
                url, timeout=15, headers={"User-Agent": "Mozilla/5.0"}
            )
            if resp.status_code != 200:
                logger.warning("Failed to fetch event page: HTTP %s", resp.status_code)
                return ""
            return resp.text
        except Exception as exc:
            logger.warning("Could not fetch event page: %s", exc)
            return ""

    @staticmethod
    def top_cut_size(event: dict, default: int = 0) -> int:
        """Read the top-cut size from a tRPC event.

        sorcerytcg.com used to return ``topcut`` as a bare number; it is now
        an object (``{"size": 8, "format": ...}``), and ``None`` when the
        event has no cut.
        """
        topcut = event.get("topcut")
        if isinstance(topcut, dict):
            topcut = topcut.get("size")
        try:
            return int(topcut) if topcut else default
        except (TypeError, ValueError):
            return default

    @staticmethod
    def resolve_standing(
        registration_id: str | None,
        display_name: str,
        registration_standings: dict[str, int] | None,
        html_standings: dict[str, int] | None,
    ) -> int | None:
        """Look a player's official position up by registration id, then by name.

        The registration lookup is authoritative: display names are not
        unique (Grand Contest Italy had two "Luca M"s, in 2nd and 10th), and
        the name-keyed scrape can only ever return one position for both.
        """
        if registration_id and registration_standings:
            position = registration_standings.get(registration_id)
            if position:
                return position
        if html_standings and display_name:
            position = html_standings.get(display_name)
            if position:
                return position
            normalized = _normalize_name(display_name)
            for name, pos in html_standings.items():
                if _normalize_name(name) == normalized:
                    return pos
        return None

    @staticmethod
    def _parse_registration_standings(page_html: str) -> dict[str, int]:
        """Parse the standings array Next.js embeds in the event page.

        The page's React Server Components payload carries the same
        ``standings`` list the site renders, one entry per registration with
        its ``position``. Keying by registration id means two players with
        the same display name can't collide. Returns {} if the payload can't
        be found, in which case callers use the name-based scrape.
        """
        if not page_html:
            return {}
        # The payload is streamed as JS string literals; decode and join them
        # in order, since one array can straddle two chunks.
        chunks = []
        for match in _NEXT_CHUNK_RE.finditer(page_html):
            try:
                chunks.append(json.loads('"' + match.group(1) + '"'))
            except ValueError:
                continue
        payload = "".join(chunks) if chunks else page_html

        for entries in _iter_json_arrays(payload, '"standings":['):
            standings = {}
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                registration_id = entry.get("id")
                position = entry.get("position")
                if registration_id and isinstance(position, int) and position > 0:
                    standings[registration_id] = position
            if standings:
                return standings
        return {}

    @staticmethod
    def _parse_page_standings(page_html: str) -> dict[str, int]:
        """Parse rank -> player name pairs from the event page's standings list.

        Matches on class tokens rather than exact class strings so minor
        Tailwind tweaks (w-4 -> w-5, span -> button) don't silently break it.

        Display names are not unique, so prefer _parse_registration_standings
        and keep this as the fallback when the embedded payload is missing.
        """
        if not page_html:
            return {}
        entries = re.findall(
            r'<span class="[^"]*\bfont-title text-lg\b[^"]*">\s*(\d+)\s*</span>.*?'
            r'<(?:span|button)[^>]*class="[^"]*\btruncate font-title\b[^"]*"[^>]*>(.*?)</(?:span|button)>',
            page_html,
            re.DOTALL,
        )
        # For duplicate names keep first occurrence (highest/best standing)
        standings = {}
        for pos_str, name in entries:
            name = html.unescape(re.sub(r"<[^>]+>", "", name)).strip()
            if name and name not in standings:
                standings[name] = int(pos_str)
        return standings

    def _fetch_event_trpc(self, event_id: str) -> dict:
        """Fetch event data from sorcerytcg.com tRPC endpoint."""
        try:
            resp = request_event_get(event_id)
        except requests.exceptions.RequestException as exc:
            raise ExplorerFetchError(f"Network error fetching event: {exc}") from exc

        if resp.status_code != 200:
            detail = trpc_error_detail(resp)
            logger.warning(
                "play.getEvent for %s returned %s: %s", event_id, resp.status_code, detail
            )
            raise ExplorerFetchError(
                event_fetch_error_message(resp.status_code, event_id, detail)
            )

        try:
            body = resp.json()
            data = body[0]["result"]["data"]["json"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ExplorerFetchError(
                f"Unexpected response format from sorcerytcg.com: {exc}"
            ) from exc
        try:
            return event_from_reply(data, event_id)
        except ValueError as exc:
            raise ExplorerFetchError(str(exc)) from exc

    def _build_results(
        self,
        players_data: list,
        html_standings: dict[str, int],
        registration_standings: dict[str, int] | None = None,
    ) -> list[dict]:
        """Build results list from the tRPC event players data.

        Standing order comes from the Play Network page (source of truth):
        registration_standings first, then html_standings by display name.
        Falls back to Swiss score descending if both are empty or a player
        is not found in either (e.g. CSS class names changed).

        Wins = total match wins (Swiss + top-cut), matching Play Network's displayed record.
        """
        player_rows = []

        for player in players_data:
            user = player.get("user", {})
            user_id = user.get("id", "")
            display_name = user.get("displayname") or user.get("username") or ""

            # Avatar image from feature
            image_url = None
            feature = user.get("feature")
            if feature:
                meta = feature.get("meta", {})
                image_url = meta.get("image")

            seats = player.get("seats", [])

            # Skip dropped players with no games played
            if not is_active_player(player):
                continue

            wins = sum(1 for s in seats if s.get("result", {}).get("result") == "Win")
            if not seats:
                wins = (player.get("record") or {}).get("wins") or 0
            swiss_score = sum(
                s.get("result", {}).get("score", 0) for s in seats
                if s.get("round", {}).get("phase", {}).get("structure") == "Swiss"
            )

            player_rows.append({
                "cardeio_user_id": user_id,
                "display_name": display_name,
                "wins": wins,
                "swiss_score": swiss_score,
                "image_url": image_url,
                "team_name": "",
                "_official_rank": self.resolve_standing(
                    player.get("id"), display_name, registration_standings, html_standings
                ),
            })

        # Sort by Play Network page standings (source of truth).
        # Fall back to Swiss score descending for any player not found on the page.
        known = max(len(registration_standings or {}), len(html_standings or {}))
        fallback_rank = known + 1 if known else 1
        player_rows.sort(
            key=lambda r: (
                r["_official_rank"] or fallback_rank,
                -r["swiss_score"],
            )
        )

        total_players = len(player_rows)

        for i, row in enumerate(player_rows):
            row["final_standing"] = i + 1
            row["total_players"] = total_players
            del row["swiss_score"]

        return player_rows

    # ── Venue Attendance ────────────────────────────────────────────────────

    def fetch_venue_attendance(self, url: str) -> dict:
        """Fetch past event attendance for a store/venue from sorcerytcg.com.

        Returns a dict with keys:
          store_name, store_id, address, events (list of {date, title, player_count, tier, format})
        """
        match = SORCERY_STORE_URL_RE.match(url.strip().split("?")[0].split("/events")[0])
        if not match:
            raise ValueError(
                "URL must be in the format https://sorcerytcg.com/stores/{id}"
            )
        store_id = match.group(1)

        # Fetch store info
        store_info = self._fetch_store_info(store_id)
        from services.explorer_pins import store_coordinates

        # Fetch all past events (paginated)
        all_events = self._fetch_store_events(store_id)

        # Fetch player counts for each event via batched play.getEvent calls
        events_with_counts = self._fetch_event_player_counts(all_events)

        return {
            "store_id": store_id,
            "store_name": store_info.get("name", "Unknown"),
            "address": store_info.get("address", ""),
            "coordinates": store_coordinates(store_info),
            "status": store_info.get("status", ""),
            "events": events_with_counts,
        }

    def fetch_store_info_for_url(self, url: str) -> dict:
        """Just the store details (name, address) for a sorcerytcg.com store link."""
        match = SORCERY_STORE_URL_RE.match(url.strip().split("?")[0].split("/events")[0])
        if not match:
            raise ValueError(
                "URL must be in the format https://sorcerytcg.com/stores/{id}"
            )
        return self._fetch_store_info(match.group(1))

    def _fetch_store_info(self, store_id: str) -> dict:
        """Fetch basic store info from sorcerytcg.com tRPC."""
        params = {
            "batch": "1",
            "input": json.dumps({"0": {"json": {"id": store_id}}}),
        }
        try:
            resp = requests.get(
                f"{SORCERY_TRPC_BASE}/{STORE_GET_PROCEDURE}",
                params=params,
                timeout=15,
            )
        except requests.exceptions.RequestException as exc:
            raise ExplorerFetchError(f"Network error fetching store: {exc}") from exc

        if resp.status_code != 200:
            raise ExplorerFetchError(
                f"sorcerytcg.com returned {resp.status_code} for store {store_id}"
            )
        try:
            return resp.json()[0]["result"]["data"]["json"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ExplorerFetchError(f"Unexpected store response format: {exc}") from exc

    def _fetch_store_events(self, store_id: str) -> list[dict]:
        """Fetch all past events for a store via paginated event.search."""
        all_events = []
        cursor = None
        max_pages = 10  # safety limit

        for _ in range(max_pages):
            input_data = {
                "0": {
                    "json": {
                        "scope": "store",
                        "feed": "Past",
                        # play.searchEvents accepts Date | Proximity | Zipcode
                        # (Past is newest first); results are re-sorted below.
                        "sort": "Date",
                        "query": "",
                        "target": store_id,
                        "tiers": [],
                        "cursor": cursor,
                    },
                }
            }
            if cursor is None:
                input_data["0"]["meta"] = {"values": {"cursor": ["undefined"]}}

            try:
                resp = requests.get(
                    f"{SORCERY_TRPC_BASE}/{EVENT_SEARCH_PROCEDURE}",
                    params={"batch": "1", "input": json.dumps(input_data)},
                    timeout=15,
                )
            except requests.exceptions.RequestException as exc:
                raise ExplorerFetchError(f"Network error searching events: {exc}") from exc

            if resp.status_code != 200:
                raise ExplorerFetchError(
                    f"sorcerytcg.com returned {resp.status_code} for event search"
                )

            try:
                data = resp.json()[0]["result"]["data"]["json"]
            except (KeyError, IndexError, TypeError) as exc:
                raise ExplorerFetchError(f"Unexpected search response: {exc}") from exc

            events = data.get("events", [])
            all_events.extend(events)

            cursor = data.get("nextCursor")
            if not cursor or not events:
                break

        return all_events

    def _fetch_event_player_counts(self, events: list[dict]) -> list[dict]:
        """Fetch player counts for events using batched play.getEvent calls.

        Returns list sorted by date ascending with attendance data.
        """
        BATCH_SIZE = 10
        results = []

        for i in range(0, len(events), BATCH_SIZE):
            batch = events[i:i + BATCH_SIZE]
            event_ids = [ev["id"] for ev in batch]

            # Build batched tRPC request
            input_data = {}
            for j, eid in enumerate(event_ids):
                input_data[str(j)] = {"json": {"id": eid, "compact": True}}

            path = ",".join([EVENT_GET_PROCEDURE] * len(event_ids))
            try:
                resp = requests.get(
                    f"{SORCERY_TRPC_BASE}/{path}",
                    params={"batch": "1", "input": json.dumps(input_data)},
                    timeout=30,
                )
            except requests.exceptions.RequestException as exc:
                logger.warning("Batch event fetch failed: %s", exc)
                # Fall back to basic info without player counts
                for ev in batch:
                    results.append(self._event_summary(ev, 0))
                continue

            if resp.status_code not in (200, 207):
                logger.warning("Batch event fetch returned %s", resp.status_code)
                for ev in batch:
                    results.append(self._event_summary(ev, 0))
                continue

            try:
                body = resp.json()
                for j, ev in enumerate(batch):
                    if j < len(body):
                        if body[j].get("error"):
                            # Big events refuse the batched plain request
                            # (they need compact mode); fetch them one by one.
                            results.append(self._single_event_summary(ev))
                            continue
                        try:
                            detail = event_from_reply(
                                body[j].get("result", {}).get("data", {}).get("json", {}),
                                ev["id"], with_pairings=False,
                            )
                        except ValueError:
                            results.append(self._event_summary(ev, 0))
                            continue
                        players = detail.get("players", [])
                        active = [p for p in players if is_active_player(p)]
                        results.append(self._event_summary(ev, len(active)))
                    else:
                        results.append(self._event_summary(ev, 0))
            except (TypeError, AttributeError) as exc:
                logger.warning("Error parsing batch response: %s", exc)
                for ev in batch:
                    results.append(self._event_summary(ev, 0))

        # Sort by date ascending for chronological graph
        results.sort(key=lambda r: r["date"] or "")
        return results

    def _single_event_summary(self, ev: dict) -> dict:
        """Player count for one event via play.getEvent."""
        try:
            resp = request_event_get(ev["id"], timeout=30)
            event = event_from_reply(
                resp.json()[0]["result"]["data"]["json"], ev["id"], with_pairings=False
            )
            players = event.get("players") or []
            active = [p for p in players if is_active_player(p)]
            return self._event_summary(ev, len(active))
        except Exception as exc:  # best effort, same as the batch path
            logger.warning("Single event fetch for %s failed: %s", ev.get("id"), exc)
            return self._event_summary(ev, 0)

    @staticmethod
    def _event_summary(event: dict, player_count: int) -> dict:
        date = (event.get("startsAt") or "")[:10] or None
        return {
            "date": date,
            "title": event.get("title", ""),
            "player_count": player_count,
            "tier": event.get("tier", ""),
            "status": event.get("status", ""),
        }

    def find_potential_duplicates(self) -> list[dict]:
        """Find players that may be duplicates based on normalized name matching.

        Returns groups of players whose names match after normalization,
        excluding pairs that are already aliased.
        """
        from repositories.explorer import ExplorerRepository

        repo = ExplorerRepository()
        all_players = repo.get_all_unique_players()
        alias_map = repo.get_alias_map()

        # Already-linked IDs (both directions)
        linked = set(alias_map.keys()) | set(alias_map.values())

        # Group by normalized name
        name_groups: dict[str, list[dict]] = {}
        for p in all_players:
            norm = _normalize_name(p["display_name"])
            if not norm:
                continue
            name_groups.setdefault(norm, []).append(p)

        duplicates = []
        for norm_name, group in name_groups.items():
            if len(group) < 2:
                continue
            # Filter out groups where all members are already aliased together
            unlinked = [p for p in group if p["cardeio_user_id"] not in alias_map]
            if len(unlinked) < 2 and len(group) < 3:
                continue
            duplicates.append({
                "normalized_name": norm_name,
                "players": group,
            })

        return duplicates

    def compute_leaderboard(self, season_id: int) -> dict:
        """Compute three-track season leaderboard from stored results.

        Returns full leaderboard response per contracts/explorer-api.md.
        """
        from repositories.explorer import ExplorerRepository

        repo = ExplorerRepository()
        season = repo.get_season(season_id)
        if not season:
            return None

        # Parse points config
        raw_config = season.get("points_config")
        if raw_config:
            try:
                config = json.loads(raw_config) if isinstance(raw_config, str) else raw_config
            except (json.JSONDecodeError, TypeError):
                config = DEFAULT_POINTS_CONFIG
        else:
            config = DEFAULT_POINTS_CONFIG

        participation = config.get("participation", 10)
        bonus_pathfinder = config.get("bonus_pathfinder", {})
        points_per_win = config.get("points_per_win", 0)
        persecutor_config = config.get("persecutor", {})
        trials_threshold = config.get("trials_threshold", 10)

        all_results = repo.get_results_for_season(season_id)

        # Build alias map: alias_user_id -> canonical_user_id
        alias_map = repo.get_alias_map()

        # Group results by player (resolving aliases to canonical IDs)
        players: dict[str, dict] = {}
        for row in all_results:
            uid = row["cardeio_user_id"]
            uid = alias_map.get(uid, uid)  # resolve to canonical
            if uid not in players:
                players[uid] = {
                    "cardeio_user_id": uid,
                    "display_name": row["display_name"],
                    "image_url": row.get("image_url"),
                    "team_name": row.get("team_name") or "",
                    "pathfinder_total": 0,
                    "persecutor_total": 0,
                    "grand_explorer": 0,
                    "events_played": 0,
                    "event_results": [],
                }

            wins = row.get("wins", 0) or 0
            final_standing = row.get("final_standing")

            pathfinder = (
                participation
                + bonus_pathfinder.get(str(wins), 0)
                + points_per_win * wins
            )
            persecutor = persecutor_config.get(str(final_standing), 0) if final_standing else 0
            grand = pathfinder + persecutor

            players[uid]["pathfinder_total"] += pathfinder
            players[uid]["persecutor_total"] += persecutor
            players[uid]["grand_explorer"] += grand
            players[uid]["events_played"] += 1
            players[uid]["event_results"].append({
                "event_id": row.get("event_db_id") or row.get("event_id"),
                "event_name": row.get("event_name"),
                "event_date": row.get("event_date"),
                "final_standing": final_standing,
                "wins": wins,
                "pathfinder": pathfinder,
                "persecutor": persecutor,
                "grand_explorer": grand,
                "venue_name": row.get("event_venue_name") or "",
                "event_total_players": row.get("event_total_players"),
                "source_url": row.get("event_source_url") or "",
            })

        # Sort: grand_explorer desc, persecutor_total desc, pathfinder_total desc
        sorted_players = sorted(
            players.values(),
            key=lambda p: (
                -p["grand_explorer"],
                -p["persecutor_total"],
                -p["pathfinder_total"],
            ),
        )

        ranked = []
        for i, p in enumerate(sorted_players):
            p["rank"] = i + 1
            p["qualified"] = p["persecutor_total"] >= trials_threshold
            ranked.append(p)

        unique_1_event = sum(1 for p in ranked if p["events_played"] >= 1)
        unique_3_events = sum(1 for p in ranked if p["events_played"] >= 3)

        events_counts = [p["events_played"] for p in ranked]
        median_events = statistics.median(events_counts) if events_counts else 0
        events_distribution = [
            {"events_attended": k, "num_players": v}
            for k, v in sorted(Counter(events_counts).items())
        ]

        return {
            "season_id": season_id,
            "season_name": season.get("name", ""),
            "points_config": config,
            "players": ranked,
            "unique_players_1_event": unique_1_event,
            "unique_players_3_events": unique_3_events,
            "median_events_attended": median_events,
            "events_distribution": events_distribution,
        }
