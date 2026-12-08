"""API routes for event deck management."""

import functools
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
import time
import uuid

from flask import Blueprint, jsonify, request, session

from repositories.events import EventRepository, EVENT_FORMATS, usable_username
from utils.auth import is_admin, require_admin, require_auth
from utils.formatting import format_event_name
from webapp_config import EVENT_TAGS

# File-based job store for background Curiosa fetching.
# Using files instead of an in-memory dict so that jobs are visible
# across multiple Gunicorn worker processes.
_JOBS_DIR = os.environ.get("SUMMIT_EVENT_JOBS_DIR") or os.path.join(
    tempfile.gettempdir(), "summit_event_jobs"
)
os.makedirs(_JOBS_DIR, exist_ok=True)




def _looks_like_url(text: str) -> bool:
    """True for a pasted link (or bare sorcerytcg.com address), not a name."""
    lowered = (text or "").strip().lower()
    return lowered.startswith(("http://", "https://", "www.")) or "sorcerytcg.com/" in lowered

def _job_error_text(exc: Exception) -> str:
    """What the admin sees when an event job fails.

    ValueErrors from the importer are already written for people (bad link,
    sorcerytcg.com refused the event and why), so show them as they are;
    anything else is a real bug and keeps the "Internal error" label.
    """
    if isinstance(exc, ValueError):
        return str(exc)
    return f"Internal error: {exc}"

def _job_path(job_id):
    """Return the filesystem path for a job's status file."""
    # Sanitise to prevent path traversal
    safe_id = job_id.replace(os.sep, "").replace("/", "").replace("..", "")
    return os.path.join(_JOBS_DIR, f"{safe_id}.json")


def _write_job(job_id, data):
    """Atomically write job status to disk.

    The writing process's pid rides along so the poll can tell when the
    worker running the job has died (see _job_died).
    """
    path = _job_path(job_id)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump({**data, "pid": os.getpid()}, f)
    os.replace(tmp, path)


def _read_job(job_id):
    """Read job status from disk, or return None."""
    path = _job_path(job_id)
    try:
        with open(path, "r") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def _delete_job(job_id):
    """Remove a job status file."""
    try:
        os.remove(_job_path(job_id))
    except FileNotFoundError:
        pass


# Jobs run on a daemon thread inside the gunicorn worker that took the
# request, so a worker recycle (max_requests) or a restart kills the job
# mid-way and its status file says "processing" forever. A running job
# touches its file every _JOB_HEARTBEAT_SECONDS; the poll calls it dead when
# its worker is gone or the file has gone quiet for _JOB_STALE_SECONDS.
_JOB_HEARTBEAT_SECONDS = 30
_JOB_STALE_SECONDS = 180

_JOB_DIED_ERROR = (
    "This stopped part way because the web server restarted (usually a deploy). Please start it "
    "again; an event import keeps the decks it already fetched and picks up "
    "where it left off."
)


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (PermissionError, OSError):
        return True
    return True


def _job_died(job_id, job):
    """True when a processing job's worker is gone or has stopped heartbeating."""
    if job.get("status") != "processing":
        return False
    pid = job.get("pid")
    if pid and not _pid_alive(pid):
        return True
    try:
        quiet_for = time.time() - os.path.getmtime(_job_path(job_id))
    except OSError:
        return False
    return quiet_for > _JOB_STALE_SECONDS


def _job_worker(fn):
    """Run a background job function with a heartbeat on its status file."""
    @functools.wraps(fn)
    def run(job_id, *args, **kwargs):
        stop = threading.Event()

        def beat():
            while not stop.wait(_JOB_HEARTBEAT_SECONDS):
                job = _read_job(job_id)
                if not job or job.get("status") != "processing":
                    return
                try:
                    os.utime(_job_path(job_id))
                except OSError:
                    return

        # Claim the job for this process, so the poll watches the pid that
        # is actually running it rather than the worker that started it
        job = _read_job(job_id)
        if job and job.get("status") == "processing":
            _write_job(job_id, {k: v for k, v in job.items() if k != "pid"})

        threading.Thread(target=beat, daemon=True).start()
        try:
            return fn(job_id, *args, **kwargs)
        finally:
            stop.set()
    return run


# Jobs run in their own process, not on a thread in the gunicorn worker that
# took the request. A worker is recycled every ~2000 requests (max_requests)
# and an event import takes ~13 minutes (a 20s wait per deck), so a job on a
# worker thread was regularly killed part way. The job process is in its own
# session, so a worker recycle leaves it running; only a full service restart
# (a deploy) stops it, and the poll reports that as above.
_WEB_APP_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_JOB_RUNNER = os.path.join(_WEB_APP_DIR, "scripts", "run_event_job.py")


def _job_log_path(job_id):
    return _job_path(job_id)[: -len(".json")] + ".log"


def _start_job(target, args):
    """Start target(*args) in a separate process; fall back to a thread."""
    job_id = args[0]
    try:
        with open(_job_log_path(job_id), "ab") as log:
            proc = subprocess.Popen(
                [sys.executable, _JOB_RUNNER, target.__name__, json.dumps(list(args))],
                cwd=_WEB_APP_DIR,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                close_fds=True,
                env={**os.environ, "SUMMIT_EVENT_JOBS_DIR": _JOBS_DIR},
            )
    except OSError as e:
        logger.warning("Could not start a job process, running %s on a thread: %s",
                       target.__name__, e)
        threading.Thread(target=target, args=args, daemon=True).start()
        return
    # Reap it when it ends so it never lingers as a zombie of this worker
    threading.Thread(target=proc.wait, daemon=True).start()


# Decks an event import has already fetched, kept per sorcerytcg.com event so
# a rerun after a restart only fetches the rest (each deck costs a 20s wait).
_IMPORT_CACHE_MAX_AGE = 24 * 60 * 60


def _import_cache_path(event_id):
    safe_id = "".join(c for c in event_id if c.isalnum() or c in "-_")
    return os.path.join(_JOBS_DIR, f"import-decks-{safe_id}.json")


def _load_import_cache(event_id):
    path = _import_cache_path(event_id)
    try:
        if time.time() - os.path.getmtime(path) > _IMPORT_CACHE_MAX_AGE:
            os.remove(path)
            return {}
        with open(path, "r") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_import_cache(event_id, decks_by_id):
    path = _import_cache_path(event_id)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w") as f:
            json.dump(decks_by_id, f)
        os.replace(tmp, path)
    except OSError as e:
        logger.warning("Could not save import deck cache: %s", e)


def _clear_import_cache(event_id):
    try:
        os.remove(_import_cache_path(event_id))
    except FileNotFoundError:
        pass

logger = logging.getLogger(__name__)

events_bp = Blueprint("events", __name__)

# Player-submitted events with fewer players than this are tagged "Local".
LOCAL_PLAYER_THRESHOLD = 16


def _record_event_size(folder, attendance):
    """Save how many played and tag the event Local when under the threshold.

    The title's own tag (Grand Contest, Cornerstone...) wins. Returns True
    when it was tagged Local.
    """
    if not attendance:
        return False
    from repositories.events import guess_event_tag
    repo = EventRepository()
    repo.update_event_metadata(folder, attendance=int(attendance))
    if attendance < LOCAL_PLAYER_THRESHOLD and not guess_event_tag(folder):
        repo.update_event_metadata(folder, tag="Local")
        return True
    return False


def _attendance(discovery):
    count = discovery.get("player_count")
    if count is None:
        count = len(discovery.get("match_history") or [])
    return count


def _apply_event_page(folder, event_url, discovery):
    """Use a sorcerytcg.com event's page for an event whose decks came from links.

    Many events only collect their top 4 lists while 30 people played, so
    the number of decks is not the event's size: the page gives the real
    player count, the date, and the standings (for profile placings).
    """
    repo = EventRepository()
    if discovery.get("match_history"):
        repo.save_match_history(folder, {
            "event_id": discovery.get("event_id", ""),
            "event_url": event_url,
            "event_title": discovery.get("event_name") or "",
            "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "players": discovery["match_history"],
        })
    if discovery.get("event_date"):
        repo.update_event_metadata(folder, event_date=discovery["event_date"])
    attendance = _attendance(discovery)
    local = _record_event_size(folder, attendance)
    return {"attendance": attendance, "local": local, "event_date": discovery.get("event_date")}


@events_bp.route("/top-8-events")
def list_top8_events():
    """Return all top-8 event folders with metadata."""
    try:
        repo = EventRepository()
        events = repo.get_all_events()
        featured = repo.get_featured_event()
        admin = is_admin()
        payload = {
            "events": events, "is_admin": admin, "featured_event": featured, "event_tags": EVENT_TAGS, "event_formats": EVENT_FORMATS,
            "logged_in": bool(session.get("user_id")),
            "local_player_threshold": LOCAL_PLAYER_THRESHOLD,
        }
        if admin:
            try:
                from repositories.event_submissions import EventSubmissionRepository
                payload["pending_submissions"] = EventSubmissionRepository().count_pending()
            except Exception:
                logger.exception("Could not count Top 8 submissions")
        return jsonify(payload)
    except Exception as e:
        logger.exception("Error listing events: %s", e)
        return jsonify({"error": "Failed to load events"}), 500


@events_bp.route("/top-8-events/deck-index")
def top8_deck_index():
    """Player / avatar / elements / placement for every deck on the Top 8 page.

    Public tournament lists only (the Top 8 event folders); never ranked decks.
    """
    try:
        resp = jsonify(EventRepository().get_deck_index())
        resp.headers["Cache-Control"] = "public, max-age=300"
        return resp
    except Exception as e:
        logger.exception("Error building Top 8 deck index: %s", e)
        return jsonify({"error": "Failed to load deck index"}), 500


@events_bp.route("/top-8-events/card-search")
def top8_card_search():
    """Which Top 8 page decks run a card: {"matches": {folder: [deck index positions]}}."""
    card = (request.args.get("card") or "").strip()[:100]
    if not card:
        return jsonify({"matches": {}})
    try:
        return jsonify({"card": card, "matches": EventRepository().find_decks_with_card(card)})
    except Exception as e:
        logger.exception("Error searching Top 8 decks for card %r: %s", card, e)
        return jsonify({"error": "Failed to search decks"}), 500


def _event_articles(event_folder: str) -> list[dict]:
    """Published player articles (tournament reports) tied to this event."""
    try:
        from repositories.articles import ArticleRepository
        return [
            {k: a.get(k) for k in ("id", "slug", "title", "summary", "author_name",
                                   "author_avatar", "published_at", "external_url",
                                   "external_site", "header_image")}
            for a in ArticleRepository().list_for_event(event_folder)
        ]
    except Exception:
        logger.exception("Could not load articles for event %s", event_folder)
        return []


@events_bp.route("/events/<event_folder>")
def get_event_detail(event_folder: str):
    """Return deck tables, card stats, and element charts for a single event."""
    try:
        repo = EventRepository()
        decks = repo.get_event_decks(event_folder)
        if decks is None:
            return jsonify({"error": "Event not found"}), 404

        stats = repo.get_event_stats(event_folder)
        element_stats = repo.get_event_element_stats(event_folder)
        element_stats_by_group = repo.get_event_element_stats_by_group(event_folder)
        description = repo.get_event_description(event_folder)
        event_summary = next((event for event in repo.get_all_events() if event["folder"] == event_folder), {})

        return jsonify({
            "event_name": format_event_name(event_folder),
            "event_date_display": event_summary.get("event_date_display"),
            "format": event_summary.get("format", "Constructed"),
            "event_folder": event_folder,
            "description": description,
            "top8_decks": decks["top8_decks"],
            "all_decks": decks["all_decks"],
            "card_data": stats["card_data"] if stats else [],
            "top8_card_data": stats["top8_card_data"] if stats else [],
            "element_stats": element_stats,
            "element_stats_by_group": element_stats_by_group,
            "articles": _event_articles(event_folder),
            "is_admin": is_admin(),
        })
    except Exception as e:
        logger.exception("Error loading event %s: %s", event_folder, e)
        return jsonify({"error": "Failed to load event data"}), 500


@events_bp.route("/events/compare")
def compare_events():
    """Return comparison data for multiple events."""
    folders_param = request.args.get("folders", "")
    folders = [f.strip() for f in folders_param.split(",") if f.strip()]
    top8_only = request.args.get("top8_only", "").lower() in ("1", "true", "yes")

    if len(folders) < 2:
        return jsonify({"error": "At least 2 event folders required"}), 400
    if len(folders) > 10:
        return jsonify({"error": "Maximum 10 events for comparison"}), 400

    try:
        repo = EventRepository()
        results = []
        for folder in folders:
            decks = repo.get_event_decks(folder)
            if decks is None:
                continue

            # Choose raw decks based on top8_only flag
            if top8_only:
                files = repo._find_json_files(folder)
                raw_decks = []
                if files and files["top8"] and files["top8"].exists():
                    try:
                        with open(files["top8"], "r", encoding="utf-8") as f:
                            raw_decks = json.load(f)[:8]
                    except Exception:
                        pass
                if not raw_decks:
                    # Fallback: use all decks if no top8 file
                    raw_decks = repo._load_all_decks(folder) or []
            else:
                raw_decks = repo._load_all_decks(folder) or []

            element_stats = repo._compute_element_stats(raw_decks)

            # Count avatars
            avatar_counts = {}
            for deck in raw_decks:
                av_list = deck.get("avatar", [])
                av_name = av_list[0].get("name", "Unknown") if av_list else "Unknown"
                avatar_counts[av_name] = avatar_counts.get(av_name, 0) + 1

            # Count rarity distribution
            rarity_counts = {}
            for deck in raw_decks:
                for card in deck.get("spellbook", []):
                    rarity = card.get("rarity", "Unknown")
                    qty = card.get("quantity", 1)
                    rarity_counts[rarity] = rarity_counts.get(rarity, 0) + qty

            # Mono vs multi-element breakdown
            elements_order = ["Fire", "Water", "Earth", "Air"]
            mono_count = 0
            multi_count = 0
            element_combo_counts = {}
            for deck in raw_decks:
                el_qty = {e: 0 for e in elements_order}
                for card in deck.get("spellbook", []):
                    for el in card.get("elements", "None").split(", "):
                        el = el.strip()
                        if el in el_qty:
                            el_qty[el] += card.get("quantity", 1)
                present = sorted([e for e in elements_order if el_qty[e] > 0])
                if len(present) <= 1:
                    mono_count += 1
                else:
                    multi_count += 1
                combo_key = "/".join(present) if present else "None"
                element_combo_counts[combo_key] = element_combo_counts.get(combo_key, 0) + 1

            # Full card stats (type, element, rarity, count, avg, % decks)
            card_stats = repo._compute_card_stats(raw_decks)

            # Also build card_deck_presence for overlap computation
            total_decks = len(raw_decks)
            card_deck_presence = {}
            for deck in raw_decks:
                seen_cards = set()
                for card in deck.get("spellbook", []):
                    name = card.get("name", "Unknown")
                    if name not in seen_cards:
                        card_deck_presence[name] = card_deck_presence.get(name, 0) + 1
                        seen_cards.add(name)

            # Keep top_cards for backwards compat (subset of card_stats)
            top_cards = sorted(
                [
                    {"name": c["name"], "total_copies": c["count"], "deck_percent": float(c["deck_percent"])}
                    for c in card_stats
                ],
                key=lambda x: x["deck_percent"],
                reverse=True,
            )[:20]

            # Winner's Meta: top 8 finishers from the top8 file
            winners = []
            files = repo._find_json_files(folder)
            if files and files["top8"] and files["top8"].exists():
                try:
                    with open(files["top8"], "r", encoding="utf-8") as f:
                        top8_raw = json.load(f)[:8]
                    for i, deck in enumerate(top8_raw):
                        av_list = deck.get("avatar", [])
                        av_name = av_list[0].get("name", "Unknown") if av_list else "Unknown"
                        deck_elements = []
                        el_qty = {e: 0 for e in elements_order}
                        for card in deck.get("spellbook", []):
                            for el in card.get("elements", "None").split(", "):
                                el = el.strip()
                                if el in el_qty:
                                    el_qty[el] += card.get("quantity", 1)
                        deck_elements = sorted([e for e in elements_order if el_qty[e] > 0],
                                               key=lambda e: el_qty[e], reverse=True)
                        winners.append({
                            "place": i + 1,
                            "avatar": av_name,
                            "elements": deck_elements,
                            "player": deck.get("username", "Unknown"),
                        })
                except Exception:
                    pass

            # Top 8 Conversion Rate: avatar/element counts for top8 vs all
            top8_avatar_counts = {}
            top8_element_counts = {e: 0 for e in elements_order}
            all_element_counts = {e: 0 for e in elements_order}
            if files and files["top8"] and files["top8"].exists():
                try:
                    with open(files["top8"], "r", encoding="utf-8") as f:
                        t8_raw = json.load(f)[:8]
                    for deck in t8_raw:
                        av_list = deck.get("avatar", [])
                        av_name = av_list[0].get("name", "Unknown") if av_list else "Unknown"
                        top8_avatar_counts[av_name] = top8_avatar_counts.get(av_name, 0) + 1
                        el_qty = {e: 0 for e in elements_order}
                        for card in deck.get("spellbook", []):
                            for el in card.get("elements", "None").split(", "):
                                el = el.strip()
                                if el in el_qty:
                                    el_qty[el] += card.get("quantity", 1)
                        dominant = max(elements_order, key=lambda e: el_qty[e]) if any(el_qty[e] > 0 for e in elements_order) else None
                        if dominant:
                            top8_element_counts[dominant] = top8_element_counts.get(dominant, 0) + 1
                except Exception:
                    pass

            # Dominant element counts for all decks
            all_decks_for_elements = repo._load_all_decks(folder) or []
            for deck in all_decks_for_elements:
                el_qty = {e: 0 for e in elements_order}
                for card in deck.get("spellbook", []):
                    for el in card.get("elements", "None").split(", "):
                        el = el.strip()
                        if el in el_qty:
                            el_qty[el] += card.get("quantity", 1)
                dominant = max(elements_order, key=lambda e: el_qty[e]) if any(el_qty[e] > 0 for e in elements_order) else None
                if dominant:
                    all_element_counts[dominant] = all_element_counts.get(dominant, 0) + 1

            # All-decks avatar counts (for conversion rate)
            all_avatar_counts = {}
            for deck in all_decks_for_elements:
                av_list = deck.get("avatar", [])
                av_name = av_list[0].get("name", "Unknown") if av_list else "Unknown"
                all_avatar_counts[av_name] = all_avatar_counts.get(av_name, 0) + 1

            # Card set for overlap computation (top card names)
            card_set = set(card_deck_presence.keys())

            results.append({
                "folder": folder,
                "name": format_event_name(folder),
                "total_decks": len(decks["all_decks"]),
                "top8_count": len(decks["top8_decks"]),
                "deck_count_used": total_decks,
                "element_stats": element_stats,
                "avatar_counts": dict(sorted(avatar_counts.items(), key=lambda x: x[1], reverse=True)),
                "unique_avatars": len(avatar_counts),
                "rarity_counts": rarity_counts,
                "mono_count": mono_count,
                "multi_count": multi_count,
                "element_combos": dict(sorted(element_combo_counts.items(), key=lambda x: x[1], reverse=True)),
                "top_cards": top_cards,
                "card_stats": card_stats,
                "winners": winners,
                "top8_avatar_counts": top8_avatar_counts,
                "all_avatar_counts": all_avatar_counts,
                "top8_element_counts": top8_element_counts,
                "all_element_counts": all_element_counts,
                "_card_set": card_set,  # internal, stripped before response
            })

        if len(results) < 2:
            return jsonify({"error": "Could not load enough events for comparison"}), 404

        # Load metadata overrides for display names
        meta = repo._load_metadata_overrides()
        for r in results:
            override = meta.get(r["folder"], {})
            if override.get("name"):
                r["name"] = override["name"]

        # Compute card overlap (Jaccard similarity) between events
        card_overlap = []
        for i, a in enumerate(results):
            for j, b in enumerate(results):
                if j <= i:
                    continue
                set_a = a.get("_card_set", set())
                set_b = b.get("_card_set", set())
                union = len(set_a | set_b)
                intersection = len(set_a & set_b)
                jaccard = round(intersection / union * 100, 1) if union else 0
                card_overlap.append({
                    "event_a": a["folder"],
                    "event_b": b["folder"],
                    "name_a": a["name"],
                    "name_b": b["name"],
                    "shared_cards": intersection,
                    "total_unique": union,
                    "jaccard": jaccard,
                })

        # Strip internal fields
        for r in results:
            r.pop("_card_set", None)

        return jsonify({"events": results, "card_overlap": card_overlap})
    except Exception as e:
        logger.exception("Error comparing events: %s", e)
        return jsonify({"error": "Failed to compare events"}), 500


@events_bp.route("/events/<event_folder>/metadata", methods=["PUT"])
@require_admin
def update_event_metadata(event_folder):
    """Update event name, rating, date, type, attendance, and format (admin only)."""
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"success": False, "error": "Request body required"}), 400

    name = data.get("name")
    rating = data.get("rating")
    description = data.get("description")
    event_date = data.get("event_date")
    tag = data.get("tag")
    event_format = data.get("format")
    attendance = data.get("attendance")
    if attendance == "":
        attendance = 0

    if name is not None and (not isinstance(name, str) or not name.strip()):
        return jsonify({"success": False, "error": "Name must be a non-empty string"}), 400

    if rating is not None:
        if not isinstance(rating, int) or rating < 1 or rating > 3:
            return jsonify({"success": False, "error": "Rating must be 1, 2, or 3"}), 400

    if description is not None and not isinstance(description, str):
        return jsonify({"success": False, "error": "Description must be a string"}), 400

    if tag is not None and (not isinstance(tag, str) or (tag and tag not in EVENT_TAGS)):
        return jsonify({"success": False, "error": "Tag must be one of: " + ", ".join(EVENT_TAGS)}), 400

    if event_format is not None and (not isinstance(event_format, str) or event_format not in EVENT_FORMATS):
        return jsonify({"success": False, "error": "Format must be one of: " + ", ".join(EVENT_FORMATS)}), 400

    if attendance is not None and (not isinstance(attendance, int) or isinstance(attendance, bool) or attendance < 0):
        return jsonify({"success": False, "error": "Players must be a whole number"}), 400

    repo = EventRepository()
    result = repo.update_event_metadata(
        event_folder,
        attendance=attendance,
        name=name.strip() if name else None,
        rating=rating,
        description=description.strip() if description else description,
        event_date=event_date.strip() if isinstance(event_date, str) else event_date,
        tag=tag,
        event_format=event_format,
    )

    status = 200 if result.get("success") else 400
    return jsonify(result), status


@events_bp.route("/events/<event_folder>/reorder", methods=["POST"])
@require_admin
def reorder_event_decks(event_folder):
    """Reorder decks in an event's JSON file (admin only)."""
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"success": False, "error": "Request body required"}), 400

    table_type = data.get("table")
    if table_type not in ("top8", "all"):
        return jsonify({"success": False, "error": "table must be 'top8' or 'all'"}), 400

    new_order = data.get("order")
    if not isinstance(new_order, list) or not all(isinstance(i, int) for i in new_order):
        return jsonify({"success": False, "error": "order must be a list of integers"}), 400

    repo = EventRepository()
    result = repo.reorder_event_decks(event_folder, table_type, new_order)

    status = 200 if result.get("success") else 400
    return jsonify(result), status


def _create_event_with_optional_format(repo, *args, event_format=None):
    """Preserve internal callers while persisting explicitly chosen formats.

    New admin HTTP requests must pass a format before this helper is reached.
    Older import jobs and tests may still call the service without one.
    """
    if event_format is None:
        return repo.create_event(*args)
    return repo.create_event(*args, event_format=event_format)


def _required_event_format(data):
    """Require a conscious choice; reject null, missing and unsupported values."""
    value = data.get("format") if isinstance(data, dict) else None
    return value if isinstance(value, str) and value in EVENT_FORMATS else None


def _format_required_error():
    return jsonify({
        "success": False,
        "error": "Select a tournament format: " + ", ".join(EVENT_FORMATS),
    }), 400


@_job_worker
def _run_event_creation(job_id, title, valid_ranked, valid_bulk, event_url="", event_format=None):
    """Background worker for event creation — fetches from Curiosa and saves."""
    try:
        from services.curiosa import CuriosaService
        curiosa = CuriosaService()

        errors = []
        top8_decks = []
        bulk_decks = []

        total_batches = 0
        if valid_ranked:
            total_batches += max(1, -(-len(valid_ranked) // 10))
        if valid_bulk:
            total_batches += max(1, -(-len(valid_bulk) // 10))

        completed_batches = [0]

        # Monkey-patch the rate_limit to update progress
        original_rate_limit = curiosa._rate_limit
        def _tracking_rate_limit():
            original_rate_limit()
            completed_batches[0] += 1
            _write_job(job_id, {"status": "processing", "progress": f"Fetching batch {completed_batches[0]}/{total_batches}"})
        curiosa._rate_limit = _tracking_rate_limit

        if valid_ranked:
            top8_decks, ranked_errors = curiosa.fetch_decks_batch(valid_ranked)
            errors.extend(ranked_errors)

        if valid_bulk:
            bulk_decks, bulk_errors = curiosa.fetch_decks_batch(valid_bulk)
            errors.extend(bulk_errors)

        if not top8_decks and not bulk_decks:
            _write_job(job_id, {
                "status": "failed",
                "result": {
                    "success": False,
                    "error": "No decks could be fetched. Check your URLs.",
                    "fetch_errors": errors,
                },
            })
            return

        repo = EventRepository()
        result = _create_event_with_optional_format(
            repo, title, top8_decks, bulk_decks if bulk_decks else None, event_format=event_format
        )

        if result.get("success"):
            result["top8_added"] = len(top8_decks)
            result["bulk_added"] = len(bulk_decks)
            if event_url:
                _write_job(job_id, {"status": "processing", "progress": "Reading player count from the event page..."})
                try:
                    page = curiosa.fetch_event_deck_ids(event_url, with_decks=False)
                    result.update(_apply_event_page(title, event_url, page))
                except Exception as e:
                    logger.warning("Event page %s for %s could not be read: %s", event_url, title, e)
                    errors.append(f"Could not read the player count from the event page: {e}")
            if errors:
                result["warnings"] = errors

        _write_job(job_id, {
            "status": "completed" if result.get("success") else "failed",
            "result": result,
        })

    except Exception as e:
        logger.exception("Background event creation failed: %s", e)
        _write_job(job_id, {
            "status": "failed",
            "result": {"success": False, "error": _job_error_text(e)},
        })


@events_bp.route("/events/create", methods=["POST"])
@require_admin
def create_event():
    """Create a new event from Curiosa deck URLs (admin only).

    Returns a job_id immediately; the client polls /events/jobs/<job_id>.
    """
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"success": False, "error": "Request body required"}), 400

    title = data.get("title", "").strip()
    if not title:
        return jsonify({"success": False, "error": "Title is required"}), 400

    title, name_error = EventRepository().check_new_folder_name(title)
    if name_error:
        return jsonify({"success": False, "error": name_error}), 400

    ranked_urls = data.get("ranked_urls", [])
    if not isinstance(ranked_urls, list):
        return jsonify({"success": False, "error": "ranked_urls must be a list"}), 400

    bulk_urls = data.get("bulk_urls", [])
    if not isinstance(bulk_urls, list):
        return jsonify({"success": False, "error": "bulk_urls must be a list"}), 400

    valid_ranked = [u.strip() for u in ranked_urls if u and isinstance(u, str) and u.strip()]
    valid_bulk = [u.strip() for u in bulk_urls if u and isinstance(u, str) and u.strip()]

    if not valid_ranked and not valid_bulk:
        return jsonify({"success": False, "error": "At least one deck URL is required"}), 400

    # Manual adds are for events whose page has no deck lists, so the
    # event page is still needed for the real player count and standings.
    event_url = (data.get("event_url") or "").strip()
    from services.curiosa import CuriosaService
    if not event_url or not CuriosaService.get_event_id_from_url(event_url):
        return jsonify({"success": False, "error": "Add the sorcerytcg.com event link (sorcerytcg.com/events/...) so we get the player count."}), 400

    event_format = _required_event_format(data)
    if event_format is None:
        return _format_required_error()

    job_id = str(uuid.uuid4())
    _write_job(job_id, {"status": "processing", "progress": "Starting..."})

    _start_job(_run_event_creation, (job_id, title, valid_ranked, valid_bulk, event_url, event_format))

    return jsonify({"success": True, "job_id": job_id}), 202


@events_bp.route("/events/jobs/<job_id>")
@require_admin
def get_event_job_status(job_id):
    """Poll for background event job status."""
    job = _read_job(job_id)

    if not job:
        return jsonify({"error": "Job not found"}), 404

    if _job_died(job_id, job):
        logger.warning("Event job %s died while processing (%s)", job_id, job.get("progress"))
        _delete_job(job_id)
        return jsonify({
            "status": "failed",
            "result": {
                "success": False,
                "error": _JOB_DIED_ERROR,
                "stopped_at": job.get("progress"),
            },
        })

    response = {"status": job["status"]}
    if "progress" in job:
        response["progress"] = job["progress"]
    if "result" in job:
        response["result"] = job["result"]
        # Clean up completed/failed jobs after they're read
        _delete_job(job_id)

    return jsonify(response)


@_job_worker
def _run_event_deck_update(job_id, event_folder, table_type, urls, mode):
    """Background worker for updating event decks."""
    try:
        from services.curiosa import CuriosaService
        curiosa = CuriosaService()

        decks, errors = curiosa.fetch_decks_batch(urls)

        if not decks:
            _write_job(job_id, {
                "status": "failed",
                "result": {
                    "success": False,
                    "error": "No decks could be fetched. Check your URLs.",
                    "fetch_errors": errors,
                },
            })
            return

        repo = EventRepository()
        result = repo.update_event_decks(event_folder, table_type, decks, mode)

        if result.get("success"):
            result["decks_added"] = len(decks)
            if errors:
                result["warnings"] = errors

        _write_job(job_id, {
            "status": "completed" if result.get("success") else "failed",
            "result": result,
        })

    except Exception as e:
        logger.exception("Background deck update failed: %s", e)
        _write_job(job_id, {
            "status": "failed",
            "result": {"success": False, "error": _job_error_text(e)},
        })


@events_bp.route("/events/<event_folder>/decks", methods=["POST"])
@require_admin
def update_event_decks(event_folder):
    """Add or replace decks in an existing event via Curiosa URLs (admin only)."""
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"success": False, "error": "Request body required"}), 400

    table_type = data.get("table")
    if table_type not in ("top8", "all"):
        return jsonify({"success": False, "error": "table must be 'top8' or 'all'"}), 400

    mode = data.get("mode", "replace")
    if mode not in ("replace", "append"):
        return jsonify({"success": False, "error": "mode must be 'replace' or 'append'"}), 400

    urls = data.get("urls", [])
    if not isinstance(urls, list):
        return jsonify({"success": False, "error": "urls must be a list"}), 400

    job_id = str(uuid.uuid4())
    _write_job(job_id, {"status": "processing", "progress": "Starting..."})

    _start_job(_run_event_deck_update, (job_id, event_folder, table_type, urls, mode))

    return jsonify({"success": True, "job_id": job_id}), 202


@events_bp.route("/events/<event_folder>", methods=["DELETE"])
@require_admin
def delete_event(event_folder):
    """Delete an event and all its data (admin only)."""
    repo = EventRepository()
    result = repo.delete_event(event_folder)

    status = 200 if result.get("success") else 400
    return jsonify(result), status


@_job_worker
def _run_event_refresh(job_id, event_folder):
    """Background worker for refreshing event decks."""
    try:
        from services.curiosa import CuriosaService
        curiosa = CuriosaService()

        repo = EventRepository()
        result = repo.refresh_event_decks(event_folder, curiosa)

        _write_job(job_id, {
            "status": "completed" if result.get("success") else "failed",
            "result": result,
        })

    except Exception as e:
        logger.exception("Background event refresh failed: %s", e)
        _write_job(job_id, {
            "status": "failed",
            "result": {"success": False, "error": _job_error_text(e)},
        })


@events_bp.route("/events/<event_folder>/refresh", methods=["POST"])
@require_admin
def refresh_event(event_folder):
    """Re-fetch all deck data from Curiosa for an event (admin only)."""
    job_id = str(uuid.uuid4())
    _write_job(job_id, {"status": "processing", "progress": "Refreshing decks..."})

    _start_job(_run_event_refresh, (job_id, event_folder))

    return jsonify({"success": True, "job_id": job_id}), 202


def _import_event(title, event_url, on_progress, curiosa=None, discovery=None, event_format=None):
    """Import a sorcerytcg.com event onto the Top 8 page; returns the result dict.

    Shared by the admin "Import from Event URL" job and the approval of a
    player's submission. A discovery already fetched can be passed in.
    """
    if curiosa is None:
        from services.curiosa import CuriosaService
        curiosa = CuriosaService()

    # Step 1: Discover deck IDs from event snapshots
    if discovery is None:
        discovery = curiosa.fetch_event_deck_ids(event_url, on_progress=on_progress)
    errors = list(discovery.get("errors", []))

    if not discovery["players"]:
        return {
            "success": False,
            "error": "No decks could be discovered from this event.",
            "fetch_errors": errors,
        }

    # Use event name as title if not provided, and make sure it's a usable
    # folder name before spending time fetching every deck
    if not title or _looks_like_url(title):
        title = discovery["event_name"] or "Imported Event"
    title, name_error = EventRepository().check_new_folder_name(title)
    if name_error:
        return {"success": False, "error": name_error}

    players = discovery["players"]  # already sorted by standing
    deck_ids = [p["deck_id"] for p in players]
    top_cut = discovery.get("top_cut_size", 8)
    on_progress(f"Found {len(deck_ids)} decks, fetching deck data...")

    # Step 2: Fetch full deck data using discovered IDs, one at a time.
    # A deck that fails is skipped and reported, never retried forever,
    # and every fetched deck is cached so a rerun resumes from here.
    event_id = discovery.get("event_id") or curiosa.get_event_id_from_url(event_url)
    cache = _load_import_cache(event_id)
    total = len(deck_ids)
    decks = []
    for n, player in enumerate(players, 1):
        deck_id = player["deck_id"]
        if player.get("deck"):
            # Built from the event snapshot already; nothing to fetch
            decks.append(player["deck"])
            continue
        if deck_id in cache:
            decks.append(cache[deck_id])
            continue
        on_progress(f"Fetching deck {n}/{total}...")
        deck = curiosa.fetch_deck_by_id(deck_id)
        if deck:
            decks.append(deck)
            cache[deck_id] = deck
            _save_import_cache(event_id, cache)
        else:
            errors.append(
                f"Could not fetch deck {n} ({player.get('name') or deck_id}); "
                "it may be private or sorcerytcg.com did not answer"
            )

    if not decks:
        return {
            "success": False,
            "error": "No decks could be fetched. They may be private.",
            "fetch_errors": errors,
        }

    # A deck owner with no sorcerytcg.com handle comes back blank (or as
    # "Discord"); use the name they registered for the event instead.
    name_by_deck = {p["deck_id"]: p.get("name") or "" for p in players}
    for deck in decks:
        name = name_by_deck.get(deck.get("id", ""), "")
        if not usable_username(deck.get("username")) and name and name != "Unknown":
            deck["username"] = name

    # Step 3: Re-sort fetched decks by standing order
    # Build deck_id -> standing index from the discovery order
    deck_id_order = {p["deck_id"]: idx for idx, p in enumerate(players)}
    decks.sort(key=lambda d: deck_id_order.get(d.get("id", ""), 9999))

    # Split into top cut and bulk
    top8_decks = decks[:top_cut]
    bulk_decks = decks[top_cut:] if len(decks) > top_cut else None

    on_progress("Creating event...")
    repo = EventRepository()
    result = _create_event_with_optional_format(
        repo, title, top8_decks, bulk_decks, event_format=event_format
    )

    if result.get("success"):
        _clear_import_cache(event_id)
        result["folder"] = title
        result["top8_added"] = len(top8_decks)
        result["bulk_added"] = len(bulk_decks) if bulk_decks else 0
        result["event_name"] = discovery["event_name"]
        # Pairings came back with the discovery call, so store them too
        if discovery.get("match_history"):
            repo.save_match_history(title, {
                "event_id": discovery.get("event_id", ""),
                "event_url": event_url,
                "event_title": discovery["event_name"],
                "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "players": discovery["match_history"],
            })
            result["match_history_players"] = len(discovery["match_history"])
        if discovery["event_date"]:
            # Auto-set the event date from sorcerytcg.com
            repo.update_event_metadata(
                title, event_date=discovery["event_date"]
            )
            result["event_date"] = discovery["event_date"]
        result["attendance"] = _attendance(discovery)
        result["local"] = _record_event_size(title, result["attendance"])
        if errors:
            result["warnings"] = errors
    return result


@_job_worker
def _run_event_import(job_id, title, event_url, event_format=None):
    """Background worker for importing an event from a sorcerytcg.com URL."""
    try:
        def on_progress(msg):
            _write_job(job_id, {"status": "processing", "progress": msg})

        result = _import_event(title, event_url, on_progress, event_format=event_format)
        _write_job(job_id, {
            "status": "completed" if result.get("success") else "failed",
            "result": result,
        })

    except Exception as e:
        logger.exception("Background event import failed: %s", e)
        _write_job(job_id, {
            "status": "failed",
            "result": {"success": False, "error": _job_error_text(e)},
        })


@events_bp.route("/events/import-from-url", methods=["POST"])
@require_admin
def import_event_from_url():
    """Import an event by discovering decks from a sorcerytcg.com event URL.

    Returns a job_id immediately; the client polls /events/jobs/<job_id>.
    """
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"success": False, "error": "Request body required"}), 400

    event_url = data.get("event_url", "").strip()
    if not event_url:
        return jsonify({"success": False, "error": "event_url is required"}), 400

    from services.curiosa import CuriosaService
    if not CuriosaService.get_event_id_from_url(event_url):
        return jsonify({
            "success": False,
            "error": "Invalid URL. Must be a sorcerytcg.com event URL.",
        }), 400

    title = data.get("title", "").strip()
    if _looks_like_url(title):
        # The event link pasted into the optional title box would become the
        # event's name ("Httpssorcerytcgcomevents..."); use the event's own.
        title = ""
    if title:
        # A given title can be checked now; otherwise the worker checks the
        # event's own name right after discovery, before fetching decks
        title, name_error = EventRepository().check_new_folder_name(title)
        if name_error:
            return jsonify({"success": False, "error": name_error}), 400

    event_format = _required_event_format(data)
    if event_format is None:
        return _format_required_error()

    job_id = str(uuid.uuid4())
    _write_job(job_id, {"status": "processing", "progress": "Starting import..."})

    _start_job(_run_event_import, (job_id, title, event_url, event_format))

    return jsonify({"success": True, "job_id": job_id}), 202


@events_bp.route("/events/<event_folder>/match-history")
def get_event_match_history(event_folder: str):
    """Return round-by-round pairings for an event, keyed by deck ID."""
    try:
        repo = EventRepository()
        history = repo.get_event_match_history(event_folder)
        if history is None:
            return jsonify({
                "available": False, "by_deck_id": {}, "by_username": {},
                "avatar_stats": [],
            })
        return jsonify({"available": True, **history})
    except Exception as e:
        logger.exception("Error loading match history for %s: %s", event_folder, e)
        return jsonify({"error": "Failed to load match history"}), 500


@_job_worker
def _run_match_history_import(job_id, event_folder, event_url):
    """Background worker for importing pairings from a sorcerytcg.com URL."""
    try:
        from services.curiosa import CuriosaService

        def on_progress(msg):
            _write_job(job_id, {"status": "processing", "progress": msg})

        history = CuriosaService().fetch_event_match_history(
            event_url, on_progress=on_progress
        )
        if not history.get("players"):
            _write_job(job_id, {
                "status": "failed",
                "result": {
                    "success": False,
                    "error": "No match history found for this event.",
                },
            })
            return

        result = EventRepository().save_match_history(event_folder, history)
        if result.get("success") and history.get("errors"):
            result["warnings"] = history["errors"]

        _write_job(job_id, {
            "status": "completed" if result.get("success") else "failed",
            "result": result,
        })

    except Exception as e:
        logger.exception("Background match history import failed: %s", e)
        _write_job(job_id, {
            "status": "failed",
            "result": {"success": False, "error": _job_error_text(e)},
        })


@events_bp.route("/events/<event_folder>/match-history", methods=["POST"])
@require_admin
def import_event_match_history(event_folder: str):
    """Import pairings for an event from its sorcerytcg.com event URL.

    Falls back to the URL stored by a previous import when none is supplied,
    so re-syncing an event needs no input.  Returns a job_id to poll.
    """
    repo = EventRepository()
    if repo.get_event_decks(event_folder) is None:
        return jsonify({"success": False, "error": "Event not found"}), 404

    data = request.get_json(silent=True) or {}
    event_url = (data.get("event_url") or "").strip()
    if not event_url:
        existing = repo.get_event_match_history(event_folder) or {}
        event_url = existing.get("event_url", "")

    from services.curiosa import CuriosaService
    if not event_url or not CuriosaService.get_event_id_from_url(event_url):
        return jsonify({
            "success": False,
            "error": "A sorcerytcg.com event URL is required.",
        }), 400

    job_id = str(uuid.uuid4())
    _write_job(job_id, {"status": "processing", "progress": "Starting import..."})

    _start_job(_run_match_history_import, (job_id, event_folder, event_url))

    return jsonify({"success": True, "job_id": job_id}), 202


@events_bp.route("/events/featured", methods=["PUT"])
@require_admin
def set_featured_event():
    """Set or clear the featured (latest) event on the top 8 page (admin only)."""
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"success": False, "error": "Request body required"}), 400

    folder = data.get("folder")  # None to clear
    if folder is not None and (not isinstance(folder, str) or not folder.strip()):
        return jsonify({"success": False, "error": "folder must be a non-empty string or null"}), 400

    repo = EventRepository()
    result = repo.set_featured_event(folder.strip() if folder else None)

    status = 200 if result.get("success") else 400
    return jsonify(result), status


@events_bp.route("/events/reorder", methods=["POST"])
@require_admin
def reorder_events_list():
    """Reorder the events listing page (admin only)."""
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"success": False, "error": "Request body required"}), 400

    folder_order = data.get("order")
    if not isinstance(folder_order, list) or not all(isinstance(f, str) for f in folder_order):
        return jsonify({"success": False, "error": "order must be a list of folder name strings"}), 400

    repo = EventRepository()
    result = repo.save_event_order(folder_order)

    status = 200 if result.get("success") else 400
    return jsonify(result), status


# Job functions scripts/run_event_job.py may run, by name
# -- Player submissions -----------------------------------------------------
#
# Any logged-in player can send in a sorcerytcg.com event. It waits, unseen,
# until an admin approves it; the admins get a Discord DM (same queue as the
# player article DMs). Approving imports it: with deck lists it goes on the
# Top 8 page (tagged Local under LOCAL_PLAYER_THRESHOLD players); with none,
# its placings go on players' profiles only, as a badges-only event.

SUBMISSIONS_WAITING_PER_PLAYER = 3
SUBMISSION_NOTE_MAX = 500
SUBMISSION_DECK_LINKS_MAX = 32


def _submission_repo():
    from repositories.event_submissions import EventSubmissionRepository
    return EventSubmissionRepository()


def _public_submission(sub, *, admin=False):
    from services.event_submission_notifications import outcome_text
    out = {k: sub.get(k) for k in (
        "id", "event_url", "title", "note", "status", "event_name", "event_date",
        "player_count", "review_note", "created_at", "reviewed_at",
    )}
    result = sub.get("result") or {}
    out["folder"] = result.get("folder")
    out["badges_only"] = bool(result.get("badges_only"))
    out["local"] = bool(result.get("local"))
    out["deck_links"] = len(sub.get("deck_urls") or [])
    out["outcome"] = outcome_text(sub)
    if admin:
        out["submitter_name"] = sub.get("submitter_name")
        out["submitter_id"] = sub.get("submitter_id")
        out["reviewed_by"] = sub.get("reviewed_by")
        out["error"] = result.get("error") if sub.get("status") == "failed" else None
    return out


def _save_badges_only(event_url, discovery, set_by):
    """Keep a deck-less event's standings so its placings go on profiles."""
    from repositories.paper_links import PaperLinkRepository

    standings = [
        {k: p.get(k) for k in ("registration_id", "display_name", "username", "standing", "wins", "losses", "draws")}
        for p in discovery.get("match_history") or []
    ]
    if not standings:
        return {"success": False, "error": "No deck lists and no standings were found for this event (has it been played?)."}
    repo = PaperLinkRepository()
    event_id = discovery.get("event_id")
    existing = next((e for e in repo.get_badge_only_events() if e["event_id"] == event_id), None)
    name = (existing or {}).get("name") or discovery.get("event_name") or "Imported event"
    top_cut = (existing or {}).get("top_cut") or discovery.get("top_cut_size") or 8
    event_date = (existing or {}).get("event_date") or discovery.get("event_date")
    repo.save_badge_only_event(event_id, event_url, name, event_date, top_cut, standings, set_by=set_by)
    return {"success": True, "badges_only": True, "event_name": name, "players": len(standings)}


def _import_linked_submission(sub, deck_urls, on_progress, curiosa, event_format=None):
    """Create a Top 8 event from a submission's deck links plus its event page."""
    on_progress("Reading the event page...")
    page = curiosa.fetch_event_deck_ids(sub["event_url"], with_decks=False)
    title = sub.get("title") or page.get("event_name") or "Submitted Event"
    title, name_error = EventRepository().check_new_folder_name(title)
    if name_error:
        return {"success": False, "error": name_error, "folder_error": True,
                "attendance": _attendance(page)}
    on_progress(f"Fetching {len(deck_urls)} deck list{'s' if len(deck_urls) != 1 else ''}...")
    decks, errors = curiosa.fetch_decks_batch(deck_urls)
    if not decks:
        return {"success": False, "error": "None of the deck links could be read.",
                "fetch_errors": errors, "attendance": _attendance(page)}
    result = _create_event_with_optional_format(
        EventRepository(), title, decks, None, event_format=event_format
    )
    if not result.get("success"):
        result["folder_error"] = True
        result["attendance"] = _attendance(page)
        return result
    result["folder"] = title
    result["top8_added"] = len(decks)
    result["event_name"] = page.get("event_name")
    result.update(_apply_event_page(title, sub["event_url"], page))
    if errors:
        result["warnings"] = errors
    return result


def approve_submission(submission_id, on_progress=lambda msg: None, curiosa=None, event_format=None):
    """Import an approved submission. Returns the result saved on the row."""
    from services import event_submission_notifications as notices

    repo = _submission_repo()
    sub = repo.get(submission_id)
    if not sub:
        return {"success": False, "error": "Submission not found"}

    if curiosa is None:
        from services.curiosa import CuriosaService
        curiosa = CuriosaService()

    try:
        result = None
        player_count = None
        deck_urls = sub.get("deck_urls") or []
        if deck_urls:
            # The player gave the top decks as links (events that only collect
            # the top lists): decks from the links, size from the event page.
            result = _import_linked_submission(sub, deck_urls, on_progress, curiosa, event_format=event_format)
            player_count = result.get("attendance")
            if not result.get("success") and not result.get("folder_error"):
                result = None  # no link worked: import from the event page instead
        if result is None:
            discovery = curiosa.fetch_event_deck_ids(sub["event_url"], on_progress=on_progress)
            player_count = _attendance(discovery)
            if discovery.get("players"):
                result = _import_event(sub.get("title") or "", sub["event_url"], on_progress,
                                       curiosa=curiosa, discovery=discovery, event_format=event_format)
                if not result.get("success") and str(result.get("error", "")).startswith("No decks"):
                    result = None  # every deck private: fall through to badges only
            if result is None:
                on_progress("No deck lists, adding placings to profiles...")
                result = _save_badges_only(sub["event_url"], discovery, sub.get("reviewed_by"))
        result["player_count"] = player_count
        if event_format is not None:
            result["format"] = event_format
    except Exception as e:
        logger.exception("Approving Top 8 submission %s failed: %s", submission_id, e)
        result = {"success": False, "error": f"Could not import the event: {e}"}
        player_count = None

    status = "approved" if result.get("success") else "failed"
    repo.finish(submission_id, status, result, player_count=player_count)
    if status == "approved":
        notices.notify_submitter(repo.get(submission_id))
    return result


@_job_worker
def _run_submission_approval(job_id, submission_id, event_format=None):
    def on_progress(msg):
        _write_job(job_id, {"status": "processing", "progress": msg})

    result = approve_submission(submission_id, on_progress, event_format=event_format)
    _write_job(job_id, {
        "status": "completed" if result.get("success") else "failed",
        "result": result,
    })


@_job_worker
def _run_submission_preview(job_id, submission_id):
    """Read the event's name, date and size, then DM the admins about it."""
    from services import event_submission_notifications as notices

    repo = _submission_repo()
    try:
        sub = repo.get(submission_id)
        if sub:
            try:
                from services.curiosa import CuriosaService
                discovery = CuriosaService().fetch_event_deck_ids(sub["event_url"], with_decks=False)
                repo.set_preview(
                    submission_id, discovery.get("event_name") or None,
                    discovery.get("event_date"), discovery.get("player_count"),
                )
                sub = repo.get(submission_id)
            except Exception as e:
                logger.warning("Preview of Top 8 submission %s failed: %s", submission_id, e)
            notices.notify_admins(sub)
    finally:
        _delete_job(job_id)


@events_bp.route("/events/submissions", methods=["POST"])
@require_auth
def submit_event():
    """A logged-in player sends in a sorcerytcg.com event for the Top 8 page."""
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"success": False, "error": "Log in with Discord or Google first."}), 401

    data = request.get_json(silent=True) or {}
    event_url = (data.get("event_url") or "").strip()
    title = (data.get("title") or "").strip()
    note = (data.get("note") or "").strip()
    raw_links = data.get("deck_urls") or []
    if isinstance(raw_links, str):
        raw_links = raw_links.splitlines()
    if not isinstance(raw_links, list):
        return jsonify({"success": False, "error": "deck_urls must be a list"}), 400
    deck_urls = [u.strip() for u in raw_links if isinstance(u, str) and u.strip()]
    if len(deck_urls) > SUBMISSION_DECK_LINKS_MAX:
        return jsonify({"success": False, "error": f"Up to {SUBMISSION_DECK_LINKS_MAX} deck links, please."}), 400
    if any(len(u) > 300 or not u.startswith(("https://curiosa.io/", "https://sorcerytcg.com/", "https://www.sorcerytcg.com/")) for u in deck_urls):
        return jsonify({"success": False, "error": "Deck links must be curiosa.io or sorcerytcg.com deck links."}), 400

    from services.curiosa import CuriosaService
    event_id = CuriosaService.get_event_id_from_url(event_url) if event_url else None
    if not event_id:
        return jsonify({"success": False, "error": "Paste a sorcerytcg.com event link (sorcerytcg.com/events/...)."}), 400
    if len(title) > 120:
        return jsonify({"success": False, "error": "The title is too long (120 characters max)."}), 400
    if len(note) > SUBMISSION_NOTE_MAX:
        return jsonify({"success": False, "error": f"The note is too long ({SUBMISSION_NOTE_MAX} characters max)."}), 400

    from services import paper_finishes
    if paper_finishes.top8_event_ids().get(event_id):
        return jsonify({"success": False, "error": "This event is already on the Top 8 page."}), 409
    from repositories.paper_links import PaperLinkRepository
    if any(e["event_id"] == event_id for e in PaperLinkRepository().get_badge_only_events()):
        return jsonify({"success": False, "error": "This event has already been added to player profiles."}), 409

    repo = _submission_repo()
    if repo.open_for_event(event_id):
        return jsonify({"success": False, "error": "Someone already sent in this event. It is waiting for approval."}), 409
    if not is_admin() and repo.count_open_for_submitter(user_id) >= SUBMISSIONS_WAITING_PER_PLAYER:
        return jsonify({"success": False, "error": f"You have {SUBMISSIONS_WAITING_PER_PLAYER} events waiting already. Please wait for those to be checked."}), 429

    sub = repo.create(
        event_url, event_id, title, note, str(user_id),
        session.get("global_name") or session.get("username") or "A player",
        session.get("auth_provider"),
        deck_urls=deck_urls,
    )
    job_id = str(uuid.uuid4())
    _write_job(job_id, {"status": "processing", "progress": "Reading event..."})
    _start_job(_run_submission_preview, (job_id, sub["id"]))
    return jsonify({"success": True, "submission": _public_submission(sub)}), 201


@events_bp.route("/events/submissions/mine")
@require_auth
def my_submissions():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"submissions": []})
    subs = _submission_repo().list_for_submitter(str(user_id))
    return jsonify({"submissions": [_public_submission(s) for s in subs]})


@events_bp.route("/events/submissions")
@require_admin
def list_submissions():
    status = request.args.get("status") or None
    subs = _submission_repo().list_all(status)
    return jsonify({"submissions": [_public_submission(s, admin=True) for s in subs]})


def _reviewer_name():
    return session.get("username") or "admin"


@events_bp.route("/events/submissions/<int:submission_id>/approve", methods=["POST"])
@require_admin
def approve_submission_route(submission_id):
    data = request.get_json(silent=True) or {}
    repo = _submission_repo()
    existing = repo.get(submission_id)
    if existing and existing.get("status") not in ("pending", "failed"):
        return jsonify({"success": False, "error": "This one has already been handled."}), 409

    event_format = _required_event_format(data)
    if event_format is None:
        return _format_required_error()
    if not existing:
        return jsonify({"success": False, "error": "Submission not found"}), 404

    note = (data.get("note") or "").strip()[:SUBMISSION_NOTE_MAX]
    if not repo.claim_for_import(submission_id, _reviewer_name(), note):
        return jsonify({"success": False, "error": "This one has already been handled."}), 409

    job_id = str(uuid.uuid4())
    _write_job(job_id, {"status": "processing", "progress": "Importing event..."})
    _start_job(_run_submission_approval, (job_id, submission_id, event_format))
    return jsonify({"success": True, "job_id": job_id}), 202


@events_bp.route("/events/submissions/<int:submission_id>/reject", methods=["POST"])
@require_admin
def reject_submission_route(submission_id):
    from services import event_submission_notifications as notices

    note = ((request.get_json(silent=True) or {}).get("note") or "").strip()[:SUBMISSION_NOTE_MAX]
    repo = _submission_repo()
    if not repo.get(submission_id):
        return jsonify({"success": False, "error": "Submission not found"}), 404
    if not repo.reject(submission_id, _reviewer_name(), note):
        return jsonify({"success": False, "error": "This one has already been handled."}), 409
    sub = repo.get(submission_id)
    notices.notify_submitter(sub)
    return jsonify({"success": True, "submission": _public_submission(sub, admin=True)})



JOB_TARGETS = {
    fn.__name__: fn
    for fn in (
        _run_event_creation,
        _run_event_deck_update,
        _run_event_refresh,
        _run_event_import,
        _run_match_history_import,
        _run_submission_approval,
        _run_submission_preview,
    )
}
