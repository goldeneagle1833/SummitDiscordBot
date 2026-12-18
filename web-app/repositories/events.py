"""Repository for event/tournament data access from files."""

import json
import csv
import logging
import re
import shutil
import time
import unicodedata
from pathlib import Path

from webapp_config import TOP_8_DIR, EVENT_RATINGS, EVENT_TAGS
from services.curiosa import EVENT_SNAPSHOT_DECK_SOURCE, CuriosaService
from utils.formatting import (
    format_event_name,
    extract_year_from_name,
    extract_date_from_name,
    strip_date_from_name,
    format_date_display,
)

logger = logging.getLogger(__name__)

# Event format is separate from tier (stars) and type (Grand Contest, etc.).
# Most legacy events are Constructed; explicit overrides always take precedence.
EVENT_FORMATS = ("Constructed", "Sealed", "Draft", "Peasant", "Unknown")

# sorcerytcg.com deck owners with no handle set come back with an empty
# username, or with the sign-in provider's name in its place.
PLACEHOLDER_USERNAMES = {"discord", "google"}


def usable_username(name) -> str:
    """The deck owner's handle, or "" when it is blank or a placeholder."""
    name = (name or "").strip() if isinstance(name, str) else ""
    return "" if name.lower() in PLACEHOLDER_USERNAMES else name


def deck_player_name(deck: dict, history_names: dict | None = None) -> str:
    """Name to show for a deck: its owner's handle, else the name the player
    registered for the event under (from the saved match history)."""
    name = usable_username(deck.get("username"))
    if name:
        return name
    fallback = (history_names or {}).get(deck.get("id") or "")
    return fallback or "Unknown"


def canonical_event_format(value: str | None) -> str:
    if isinstance(value, str):
        for event_format in EVENT_FORMATS:
            if value.strip().lower() == event_format.lower():
                return event_format
    return "Unknown"


def resolve_event_format(overrides: dict, *event_names: str) -> str:
    """Read the admin choice, otherwise default to Constructed except named special formats.

    Existing production-only events (for example Adelaide's Sealed Grand Contest)
    are classified from their name even when absent from the local checkout.
    An explicit Unknown is not silently converted into Constructed.
    """
    if "format" in overrides:
        return canonical_event_format(overrides["format"])
    title = " ".join(str(name or "") for name in event_names)
    for token, value in (("sealed", "Sealed"), ("draft", "Draft"), ("peasant", "Peasant"), ("limited", "Unknown")):
        if re.search(r"\b" + token + r"\b", title, re.IGNORECASE):
            return value
    return "Constructed"

# events_dir -> (file signature, deck index); rebuilt when any event JSON changes.
_DECK_INDEX_CACHE: dict[str, tuple] = {}


_AUTO_TAG_PATTERNS = [
    ("Grand Contest", re.compile(r"\bgrand\s+contest\b", re.I)),
    ("Cornerstone", re.compile(r"\bcornerstone\b", re.I)),
    ("Local", re.compile(r"\blocal\b", re.I)),
]


def guess_event_tag(*names: str) -> str | None:
    """Event type implied by the event's title, e.g. "Sydney Cornerstone" -> Cornerstone."""
    for tag, pattern in _AUTO_TAG_PATTERNS:
        if tag in EVENT_TAGS and any(pattern.search(n or "") for n in names):
            return tag
    return None


def resolve_event_tag(overrides: dict, *names: str) -> str | None:
    """Admin's choice wins (including an explicit "None"); otherwise guess from the title."""
    if "tag" in overrides:
        tag = overrides.get("tag")
        return tag if tag in EVENT_TAGS else None
    return guess_event_tag(*names)


class EventRepository:
    """Data access for event JSON/CSV files."""

    # Safe pattern: alphanumeric, spaces, hyphens, underscores, apostrophes
    SAFE_FOLDER_PATTERN = re.compile(r"^[a-zA-Z0-9 _\-']+$")

    def __init__(self, events_dir: Path | None = None):
        self._events_dir = events_dir or TOP_8_DIR

    @staticmethod
    def sanitize_folder_name(name: str) -> str:
        """Turn an event title into a safe folder name.

        Accented letters become plain ASCII (Café -> Cafe), curly apostrophes
        become straight ones, any other character outside
        SAFE_FOLDER_PATTERN is dropped, and runs of spaces collapse to one.
        Returns "" when nothing usable is left.
        """
        if not name or not isinstance(name, str):
            return ""
        name = name.replace("’", "'").replace("‘", "'")
        name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
        name = re.sub(r"[^a-zA-Z0-9 _\-']", "", name)
        return re.sub(r"\s+", " ", name).strip(" -_'")

    def check_new_folder_name(self, title: str) -> tuple[str, str | None]:
        """Sanitize a title and confirm a new event can be created under it.

        Call this before fetching any deck data so a bad name fails fast.
        Returns (folder_name, error); error is None when the name is usable.
        """
        folder_name = self.sanitize_folder_name(title)
        if not folder_name:
            return "", "Event name has no usable characters (letters, numbers, spaces, - _ ')"
        if (self._events_dir / folder_name).exists():
            return folder_name, f'An event named "{folder_name}" already exists'
        return folder_name, None

    def _validate_event_folder(self, event_folder: str) -> Path | None:
        """
        Validate event_folder to prevent path traversal attacks.
        Returns the safe path if valid, None otherwise.
        """
        # Reject empty or obviously malicious input
        if not event_folder or not isinstance(event_folder, str):
            return None

        # Reject path traversal attempts
        if ".." in event_folder or "/" in event_folder or "\\" in event_folder:
            return None

        # Only allow safe characters
        if not self.SAFE_FOLDER_PATTERN.match(event_folder):
            return None

        # Construct and resolve the path
        event_path = (self._events_dir / event_folder).resolve()

        # Verify the resolved path is still within the events directory
        try:
            event_path.relative_to(self._events_dir.resolve())
        except ValueError:
            # Path escaped the events directory
            return None

        return event_path

    def _find_json_files(self, event_folder: str) -> dict:
        """Find top8 and full JSON files for an event folder.

        Returns dict with 'top8' and 'full' keys (Path or None), or None if invalid.
        """
        event_path = self._validate_event_folder(event_folder)
        if event_path is None or not event_path.exists():
            return None

        json_files = list(event_path.glob("*.json"))
        top8_json = None
        full_json = None

        for json_file in json_files:
            if "top8" in json_file.name.lower() or "top 8" in json_file.name.lower():
                top8_json = json_file
            elif json_file.name.lower().startswith(event_folder.lower()):
                full_json = json_file

        return {"top8": top8_json, "full": full_json}

    def reorder_event_decks(
        self, event_folder: str, table_type: str, new_order: list[int]
    ) -> dict:
        """Reorder decks in a JSON file by rearranging the array.

        Args:
            event_folder: The event folder name.
            table_type: "top8" or "all" to select which JSON file.
            new_order: List of original indices in their new positions.

        Returns:
            dict with "success" bool and optional "error" string.
        """
        files = self._find_json_files(event_folder)
        if files is None:
            return {"success": False, "error": "Event not found"}

        if table_type == "top8":
            json_path = files["top8"]
        elif table_type == "all":
            json_path = files["full"]
        else:
            return {"success": False, "error": "Invalid table type"}

        if not json_path or not json_path.exists():
            return {"success": False, "error": f"No {table_type} JSON file found"}

        try:
            with open(json_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            logger.error(f"Failed to read {json_path}: {e}")
            return {"success": False, "error": "Failed to read JSON file"}

        # For top8, only reorder the first 8 entries
        if table_type == "top8":
            reorder_slice = data[:8]
            remainder = data[8:]
        else:
            reorder_slice = data
            remainder = []

        # Validate order array
        if len(new_order) != len(reorder_slice):
            return {
                "success": False,
                "error": f"Order length {len(new_order)} doesn't match deck count {len(reorder_slice)}",
            }

        if sorted(new_order) != list(range(len(reorder_slice))):
            return {
                "success": False,
                "error": "Invalid order: must contain each index exactly once",
            }

        # Apply reorder
        reordered = [reorder_slice[i] for i in new_order]
        new_data = reordered + remainder

        try:
            with open(json_path, "w", encoding="utf-8") as f:
                json.dump(new_data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.error(f"Failed to write {json_path}: {e}")
            return {"success": False, "error": "Failed to save reordered data"}

        return {"success": True}

    def _get_metadata_file(self) -> Path:
        """Get the path to the event metadata overrides JSON file."""
        return self._events_dir / "_event_metadata.json"

    def _load_metadata_overrides(self) -> dict:
        """Load saved event metadata overrides (name/rating), or empty dict."""
        meta_file = self._get_metadata_file()
        if not meta_file.exists():
            return {}
        try:
            with open(meta_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return {}

    def get_event_dates(self) -> dict[str, str | None]:
        """ISO date for each event folder (admin override first, then parsed
        from the folder name), without reading the deck files."""
        if not self._events_dir.exists():
            return {}
        overrides = self._load_metadata_overrides()
        return {
            folder.name: (overrides.get(folder.name, {}).get("event_date")
                          or extract_date_from_name(folder.name))
            for folder in self._events_dir.iterdir()
            if folder.is_dir()
        }

    def get_event_ranks(self) -> dict[str, int]:
        """Each event folder's position on the Top 8 page (0 = first), without
        reading the deck files: the admin's saved order when set, otherwise
        newest date first with undated events last."""
        dates = self.get_event_dates()
        saved_order = self._load_event_order()
        if saved_order:
            order_map = {name: i for i, name in enumerate(saved_order)}
            folders = sorted(dates, key=lambda f: order_map.get(f, len(saved_order)))
        else:
            folders = sorted(dates, key=lambda f: (dates[f] is not None, dates[f] or ""), reverse=True)
        return {folder: i for i, folder in enumerate(folders)}

    def get_event_description(self, folder: str) -> str:
        """Get the description for an event, or empty string if none set."""
        overrides = self._load_metadata_overrides()
        return overrides.get(folder, {}).get("description", "")

    def update_event_metadata(self, folder: str, name: str | None = None, rating: int | None = None, description: str | None = None, event_date: str | None = None, tag: str | None = None, attendance: int | None = None, event_format: str | None = None) -> dict:
        """Update display name, rating, description, date, and/or tag for an event.

        Args:
            folder: The event folder name.
            name: New display name (or None to keep current).
            rating: New star rating 1-3 (or None to keep current).
            description: Event description text (or None to keep current).
            event_date: ISO date string override (or None to keep current).
            tag: Event type from EVENT_TAGS, "" to clear, or None to keep current.
            attendance: How many players the event had (0 clears it), or None to keep.
            event_format: Constructed, Sealed, Draft, Peasant, or Unknown; None keeps current.

        Returns:
            dict with "success" bool and optional "error" string.
        """
        overrides = self._load_metadata_overrides()
        entry = overrides.get(folder, {})

        if name is not None:
            entry["name"] = name
        if rating is not None:
            if not isinstance(rating, int) or rating < 1 or rating > 3:
                return {"success": False, "error": "Rating must be 1, 2, or 3"}
            entry["rating"] = rating
        if description is not None:
            entry["description"] = description
        if event_date is not None:
            entry["event_date"] = event_date if event_date else None
        if tag is not None:
            if tag == "" or tag in EVENT_TAGS:
                # "" is stored on purpose: the admin chose "None", which also
                # stops the title-based auto tag from coming back.
                entry["tag"] = tag
            else:
                return {"success": False, "error": "Tag must be one of: " + ", ".join(EVENT_TAGS)}

        if event_format is not None:
            if event_format not in EVENT_FORMATS:
                return {"success": False, "error": "Format must be one of: " + ", ".join(EVENT_FORMATS)}
            entry["format"] = event_format

        if attendance is not None:
            if not isinstance(attendance, int) or isinstance(attendance, bool) or attendance < 0 or attendance > 100000:
                return {"success": False, "error": "Players must be a whole number"}
            if attendance:
                entry["attendance"] = attendance
            else:
                entry.pop("attendance", None)

        overrides[folder] = entry

        try:
            with open(self._get_metadata_file(), "w", encoding="utf-8") as f:
                json.dump(overrides, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.error(f"Failed to save event metadata: {e}")
            return {"success": False, "error": "Failed to save metadata"}

        return {"success": True}

    def _get_featured_file(self) -> Path:
        """Get the path to the featured event JSON file."""
        return self._events_dir / "_featured_event.json"

    def get_featured_event(self) -> str | None:
        """Get the manually-set featured event folder name, or None."""
        featured_file = self._get_featured_file()
        if not featured_file.exists():
            return None
        try:
            with open(featured_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data.get("folder")
        except Exception:
            pass
        return None

    def set_featured_event(self, folder: str | None) -> dict:
        """Set (or clear) the featured event.

        Args:
            folder: Event folder name to feature, or None to clear.

        Returns:
            dict with "success" bool and optional "error" string.
        """
        featured_file = self._get_featured_file()

        if folder is None:
            # Clear featured event
            try:
                if featured_file.exists():
                    featured_file.unlink()
            except Exception as e:
                logger.error(f"Failed to clear featured event: {e}")
                return {"success": False, "error": "Failed to clear featured event"}
            return {"success": True}

        # Validate the folder exists
        event_path = self._validate_event_folder(folder)
        if event_path is None or not event_path.exists():
            return {"success": False, "error": "Event not found"}

        try:
            with open(featured_file, "w", encoding="utf-8") as f:
                json.dump({"folder": folder}, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.error(f"Failed to save featured event: {e}")
            return {"success": False, "error": "Failed to save featured event"}

        return {"success": True}

    def _get_order_file(self) -> Path:
        """Get the path to the event order JSON file."""
        return self._events_dir / "_event_order.json"

    def _load_event_order(self) -> list[str] | None:
        """Load the saved event order (list of folder names), or None if not set."""
        order_file = self._get_order_file()
        if not order_file.exists():
            return None
        try:
            with open(order_file, "r", encoding="utf-8") as f:
                order = json.load(f)
            if isinstance(order, list):
                return order
        except Exception:
            pass
        return None

    def save_event_order(self, folder_order: list[str]) -> dict:
        """Save a custom event display order.

        Args:
            folder_order: List of event folder names in desired display order.

        Returns:
            dict with "success" bool and optional "error" string.
        """
        # Validate all entries are strings
        if not all(isinstance(f, str) for f in folder_order):
            return {"success": False, "error": "All entries must be strings"}

        try:
            with open(self._get_order_file(), "w", encoding="utf-8") as f:
                json.dump(folder_order, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.error(f"Failed to save event order: {e}")
            return {"success": False, "error": "Failed to save event order"}

        return {"success": True}

    def get_all_events(self) -> list[dict]:
        """Get all events with their metadata."""
        events = []

        if not self._events_dir.exists():
            return events

        metadata_overrides = self._load_metadata_overrides()

        for folder in self._events_dir.iterdir():
            if not folder.is_dir():
                continue

            json_files = list(folder.glob("*.json"))
            top8_json = None
            full_json = None

            for json_file in json_files:
                if (
                    "top8" in json_file.name.lower()
                    or "top 8" in json_file.name.lower()
                ):
                    top8_json = json_file
                elif json_file.name.lower().startswith(folder.name.lower()):
                    full_json = json_file

            json_path = top8_json or full_json

            if json_path:
                try:
                    with open(json_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        overrides = metadata_overrides.get(folder.name, {})

                        # T009: Clean name — strip date from auto-formatted names
                        if "name" in overrides:
                            display_name = overrides["name"]
                        else:
                            display_name = strip_date_from_name(
                                format_event_name(folder.name)
                            )

                        # T008: Extract event date — metadata override first, then parse
                        event_date = overrides.get("event_date") or extract_date_from_name(folder.name)
                        year = extract_year_from_name(folder.name)
                        event_date_display = format_date_display(event_date, year)

                        # T007: Extract winner data from first top8 deck
                        winner_username = None
                        winner_avatar = None
                        winner_avatar_id = None
                        if top8_json is not None and data:
                            try:
                                first_deck = data[0]
                                winner_username = usable_username(
                                    first_deck.get("username")
                                ) or deck_player_name(
                                    first_deck, self._history_names(folder.name)
                                )
                                avatar_list = first_deck.get("avatar", [])
                                if avatar_list:
                                    winner_avatar = avatar_list[0].get("name")
                                    winner_avatar_id = avatar_list[0].get("identifier")
                            except (IndexError, KeyError, TypeError):
                                pass

                        events.append(
                            {
                                "folder": folder.name,
                                "name": display_name,
                                "player_count": len(data),
                                # Players at the event (from its sorcerytcg.com
                                # page or set by an admin); decks can be fewer
                                "attendance": overrides.get("attendance"),
                                "has_top8": top8_json is not None,
                                "has_full": full_json is not None,
                                "rating": overrides.get("rating", EVENT_RATINGS.get(folder.name, 1)),
                                "tag": resolve_event_tag(overrides, display_name, folder.name),
                                "format": resolve_event_format(overrides, display_name, folder.name),
                                "event_date": event_date,
                                "event_date_display": event_date_display,
                                "winner_username": winner_username,
                                "winner_avatar": winner_avatar,
                                "winner_avatar_id": winner_avatar_id,
                            }
                        )
                except Exception:
                    pass

        # T010: Sort by date descending; admin custom order overrides
        saved_order = self._load_event_order()
        if saved_order:
            order_map = {name: i for i, name in enumerate(saved_order)}
            events.sort(key=lambda e: order_map.get(e["folder"], len(saved_order)))
        else:
            events.sort(
                key=lambda e: (
                    e.get("event_date") is not None,
                    e.get("event_date") or "",
                ),
                reverse=True,
            )

        return events

    # ------------------------------------------------------------------
    # Deck index for the Top 8 page filters (avatar, player, elements, card)
    # ------------------------------------------------------------------

    def _deck_index_signature(self) -> tuple:
        sig = []
        for folder in sorted(self._events_dir.iterdir()):
            if not folder.is_dir():
                continue
            for f in sorted(folder.glob("*.json")):
                try:
                    st = f.stat()
                    sig.append((folder.name, f.name, st.st_mtime_ns, st.st_size))
                except OSError:
                    pass
        return tuple(sig)

    def _build_deck_index(self) -> dict:
        """Read every event's deck lists once and keep a small summary.

        Only the Top 8 page's own event folders are read (public tournament
        lists). Ranked match decks are never part of this.
        """
        events: dict[str, list[dict]] = {}
        for folder in self._events_dir.iterdir():
            if not folder.is_dir():
                continue
            top8_json = None
            full_json = None
            for json_file in folder.glob("*.json"):
                lower = json_file.name.lower()
                if "top8" in lower or "top 8" in lower:
                    top8_json = json_file
                elif lower.startswith(folder.name.lower()):
                    full_json = json_file

            decks: list[dict] = []
            seen: set[str] = set()
            history_names = self._history_names(folder.name)
            for path, is_top8 in ((top8_json, True), (full_json, False)):
                if path is None or (not is_top8 and path == top8_json):
                    continue
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                except Exception:
                    continue
                if not isinstance(data, list):
                    continue
                for i, deck in enumerate(data):
                    if not isinstance(deck, dict):
                        continue
                    deck_id = deck.get("id", "") or ""
                    if deck_id and deck_id in seen:
                        continue
                    if deck_id:
                        seen.add(deck_id)
                    avatar_list = deck.get("avatar") or [{}]
                    avatar = (avatar_list[0] or {}).get("name") if avatar_list else None
                    cards = set()
                    for section in ("spellbook", "atlas"):
                        for card in deck.get(section) or []:
                            if isinstance(card, dict) and card.get("name"):
                                cards.add(card["name"])
                    decks.append({
                        # Top 8 list order is the finishing order.
                        "place": i + 1 if is_top8 else None,
                        "player": deck_player_name(deck, history_names),
                        "avatar": avatar or "Unknown",
                        "elements": self._get_deck_elements(deck),
                        "deck_id": deck_id,
                        "cards": cards,
                    })
            if decks:
                events[folder.name] = decks
        return events

    def _get_deck_index(self) -> dict:
        if not self._events_dir.exists():
            return {}
        key = str(self._events_dir.resolve())
        sig = self._deck_index_signature()
        cached = _DECK_INDEX_CACHE.get(key)
        if cached and cached[0] == sig:
            return cached[1]
        index = self._build_deck_index()
        _DECK_INDEX_CACHE[key] = (sig, index)
        return index

    def get_deck_index(self) -> dict:
        """Compact deck summaries per event for client-side filtering.

        Returns {"events": {folder: [[place, player, avatar, elements, deck_id], ...]},
                 "avatars": [...], "cards": [...]}.
        Card lists stay on the server; use find_decks_with_card for those.
        """
        index = self._get_deck_index()
        out = {}
        avatars = set()
        cards = set()
        for folder, decks in index.items():
            rows = []
            for d in decks:
                rows.append([d["place"], d["player"], d["avatar"], d["elements"], d["deck_id"]])
                if d["avatar"] and d["avatar"] != "Unknown":
                    avatars.add(d["avatar"])
                cards.update(d["cards"])
            out[folder] = rows
        return {
            "events": out,
            "avatars": sorted(avatars, key=str.lower),
            "cards": sorted(cards, key=str.lower),
        }

    def find_decks_with_card(self, card_name: str) -> dict[str, list[int]]:
        """{folder: [positions in that event's deck index]} for decks running the card."""
        wanted = (card_name or "").strip().lower()
        if not wanted:
            return {}
        result = {}
        for folder, decks in self._get_deck_index().items():
            hits = [i for i, d in enumerate(decks) if any(c.lower() == wanted for c in d["cards"])]
            if hits:
                result[folder] = hits
        return result

    def get_recent_event(self, hours: int = 0) -> dict | None:
        """Get the latest event if it was added within the last N hours."""
        latest_file = self._events_dir / "latest_event.json"
        if not latest_file.exists():
            return None

        try:
            with open(latest_file, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError):
            return None

        added_at = data.get("added_at", "")
        if not added_at:
            return None

        # Parse ISO timestamp and check if within the time window
        try:
            added_ts = time.mktime(time.strptime(added_at, "%Y-%m-%dT%H:%M:%S"))
        except ValueError:
            return None

        if time.time() - added_ts > hours * 3600:
            return None

        folder = data.get("folder", "")
        return {
            "folder": folder,
            "name": format_event_name(folder),
            "winner_avatar": self._top8_winner_avatar(folder),
        }

    def _top8_winner_avatar(self, folder: str) -> str | None:
        """Avatar name of the event winner (first deck of its Top 8 file)."""
        event_dir = self._events_dir / folder
        if not folder or not event_dir.is_dir():
            return None
        for json_file in event_dir.glob("*.json"):
            name = json_file.name.lower()
            if "top8" not in name and "top 8" not in name:
                continue
            try:
                with open(json_file, "r", encoding="utf-8") as f:
                    decks = json.load(f)
                avatars = decks[0].get("avatar") or []
                return avatars[0].get("name") if avatars else None
            except (OSError, json.JSONDecodeError, IndexError, KeyError, TypeError, AttributeError):
                return None
        return None

    def get_events_with_stats(self) -> list[dict]:
        """Get events that have CSV statistics files."""
        events = []

        if not self._events_dir.exists():
            return events

        for folder in self._events_dir.iterdir():
            if not folder.is_dir():
                continue

            csv_files = list(folder.glob("*.csv"))
            elements_csv = None
            cards_csv = None

            for csv_file in csv_files:
                if "element" in csv_file.name.lower():
                    elements_csv = csv_file
                elif not any(
                    x in csv_file.name.lower() for x in ["element", "top8", "top 8"]
                ):
                    cards_csv = csv_file

            if elements_csv or cards_csv:
                events.append(
                    {
                        "folder": folder.name,
                        "name": format_event_name(folder.name),
                        "has_elements": elements_csv is not None,
                        "has_cards": cards_csv is not None,
                    }
                )

        events.sort(
            key=lambda e: (
                extract_year_from_name(e["name"]) > 0,
                extract_year_from_name(e["name"]),
            ),
            reverse=True,
        )

        return events

    def get_event_decks(self, event_folder: str) -> dict:
        """Get deck data for a specific event."""
        event_path = self._validate_event_folder(event_folder)

        if event_path is None or not event_path.exists():
            return None

        json_files = list(event_path.glob("*.json"))
        top8_json = None
        full_json = None

        for json_file in json_files:
            if "top8" in json_file.name.lower() or "top 8" in json_file.name.lower():
                top8_json = json_file
            elif json_file.name.lower().startswith(event_folder.lower()):
                full_json = json_file

        top8_decks = []
        all_decks = []
        seen_ids = set()
        history_names = self._history_names(event_folder)

        if top8_json:
            try:
                with open(top8_json, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for deck in data[:8]:
                        deck_entry = {
                            "player": deck_player_name(deck, history_names),
                            "avatar": deck.get("avatar", [{}])[0].get(
                                "name", "Unknown"
                            ),
                            "deck_name": deck.get("name", "Unnamed Deck"),
                            "deck_id": deck.get("id", ""),
                            "elements": self._get_deck_elements(deck),
                        }
                        top8_decks.append(deck_entry)
                        all_decks.append(deck_entry)
                        if deck_entry["deck_id"]:
                            seen_ids.add(deck_entry["deck_id"])
            except Exception:
                pass

        if full_json and full_json != top8_json:
            try:
                with open(full_json, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for deck in data:
                        deck_id = deck.get("id", "")
                        if deck_id and deck_id in seen_ids:
                            continue
                        deck_entry = {
                            "player": deck_player_name(deck, history_names),
                            "avatar": deck.get("avatar", [{}])[0].get(
                                "name", "Unknown"
                            ),
                            "deck_name": deck.get("name", "Unnamed Deck"),
                            "deck_id": deck_id,
                            "elements": self._get_deck_elements(deck),
                        }
                        all_decks.append(deck_entry)
                        if deck_id:
                            seen_ids.add(deck_id)
            except Exception:
                pass

        return {
            "top8_decks": top8_decks,
            "all_decks": all_decks,
        }

    def _load_all_decks(self, event_folder: str) -> list[dict] | None:
        """Load all deck JSON data for an event, combining top8 and full lists.

        Merges both files (deduplicating by deck ID) so element stats
        cover all decks in the event.
        """
        files = self._find_json_files(event_folder)
        if files is None:
            return None

        all_decks = []
        seen_ids = set()

        # Load top8 first
        if files["top8"] and files["top8"].exists():
            try:
                with open(files["top8"], "r", encoding="utf-8") as f:
                    for deck in json.load(f):
                        deck_id = deck.get("id", "")
                        all_decks.append(deck)
                        if deck_id:
                            seen_ids.add(deck_id)
            except Exception:
                pass

        # Add full/all participants, skipping duplicates
        if files["full"] and files["full"].exists() and files["full"] != files.get("top8"):
            try:
                with open(files["full"], "r", encoding="utf-8") as f:
                    for deck in json.load(f):
                        deck_id = deck.get("id", "")
                        if deck_id and deck_id in seen_ids:
                            continue
                        all_decks.append(deck)
                        if deck_id:
                            seen_ids.add(deck_id)
            except Exception:
                pass

        return all_decks if all_decks else None

    @staticmethod
    def _get_deck_elements(deck: dict) -> list[str]:
        """Return the top 2 elements in a deck by card quantity."""
        elements_order = ["Fire", "Water", "Earth", "Air"]
        element_quantities = {e: 0 for e in elements_order}
        for card in deck.get("spellbook", []):
            card_elements = card.get("elements", "None")
            quantity = card.get("quantity", 1)
            for el in card_elements.split(", "):
                el = el.strip()
                if el in element_quantities:
                    element_quantities[el] += quantity
        ranked = sorted(elements_order, key=lambda e: element_quantities[e], reverse=True)
        return [e for e in ranked if element_quantities[e] > 0][:2]

    @staticmethod
    def _compute_element_stats(decks: list[dict]) -> dict | None:
        """Compute element presence and dominant element distribution from a list of decks."""
        if not decks:
            return None

        elements_order = ["Fire", "Water", "Earth", "Air"]
        presence_counts = {e: 0 for e in elements_order}
        dominant_counts = {e: 0 for e in elements_order}
        total_decks = len(decks)

        for deck in decks:
            spellbook = deck.get("spellbook", [])
            if not spellbook:
                continue

            # Track which elements appear and their total card quantity
            element_quantities = {e: 0 for e in elements_order}

            for card in spellbook:
                card_elements = card.get("elements", "None")
                quantity = card.get("quantity", 1)
                for el in card_elements.split(", "):
                    el = el.strip()
                    if el in element_quantities:
                        element_quantities[el] += quantity

            # Element presence: does this deck contain at least one card of each element?
            for el in elements_order:
                if element_quantities[el] > 0:
                    presence_counts[el] += 1

            # Dominant element: which element has the most cards?
            max_qty = max(element_quantities.values())
            if max_qty > 0:
                dominant = max(elements_order, key=lambda e: element_quantities[e])
                dominant_counts[dominant] += 1

        element_presence = []
        for el in elements_order:
            count = presence_counts[el]
            percent = round(count / total_decks * 100, 1) if total_decks else 0
            element_presence.append({"name": el, "count": count, "percent": percent})

        dominant_element = []
        for el in elements_order:
            count = dominant_counts[el]
            percent = round(count / total_decks * 100, 1) if total_decks else 0
            dominant_element.append({"name": el, "count": count, "percent": percent})

        return {
            "total_decks": total_decks,
            "element_presence": element_presence,
            "dominant_element": dominant_element,
        }

    def get_event_element_stats(self, event_folder: str) -> dict | None:
        """Compute element presence and dominant element distribution from event deck data."""
        decks = self._load_all_decks(event_folder)
        return self._compute_element_stats(decks)

    def get_event_element_stats_by_group(self, event_folder: str) -> dict | None:
        """Compute element stats separately for top8 and all-participant decks.

        Returns dict with 'top8' and 'all' keys (each an element stats dict or None),
        or None if the event has no data.
        """
        files = self._find_json_files(event_folder)
        if files is None:
            return None

        top8_decks = []

        if files["top8"] and files["top8"].exists():
            try:
                with open(files["top8"], "r", encoding="utf-8") as f:
                    top8_decks = json.load(f)[:8]
            except Exception:
                pass

        # "all" combines top8 + full (deduplicated)
        combined_decks = self._load_all_decks(event_folder) or []

        top8_stats = self._compute_element_stats(top8_decks) if top8_decks else None
        all_stats = self._compute_element_stats(combined_decks) if combined_decks else None

        if not top8_stats and not all_stats:
            return None

        return {"top8": top8_stats, "all": all_stats}

    @staticmethod
    def _read_card_csv(csv_path) -> list[dict]:
        """Read a card stats CSV and return list of card data dicts."""
        card_data = []
        if not csv_path:
            return card_data
        try:
            with open(csv_path, "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    count = int(row.get("Count", 0))
                    if count > 0:
                        card_data.append(
                            {
                                "name": row.get("Name", "Unknown"),
                                "type": row.get("Type", "Unknown"),
                                "element": row.get("Element", "Unknown"),
                                "count": count,
                                "rarity": row.get("Rarity", "Unknown"),
                                "avg_played": row.get("Average_Played", "0"),
                                "deck_percent": row.get(
                                    "Percent_of_Decks_with_at_least_one_copy", "0"
                                ),
                            }
                        )
            card_data.sort(key=lambda x: x["count"], reverse=True)
        except Exception:
            pass
        return card_data

    def _compute_card_stats(self, decks: list[dict]) -> list[dict]:
        """Compute card usage statistics from deck JSON data.

        Returns a list of card stat dicts matching the format from _read_card_csv.
        """
        if not decks:
            return []

        total_decks = len(decks)
        card_stats = {}

        for deck in decks:
            seen_in_deck = set()
            for group_name in ("avatar", "spellbook", "atlas"):
                group = deck.get(group_name, [])
                for card in group:
                    name = card.get("name", "")
                    if not name:
                        continue
                    qty = card.get("quantity", 1)

                    if name not in card_stats:
                        elements = card.get("elements", "None")
                        card_stats[name] = {
                            "type": card.get("type", "Unknown"),
                            "element": elements,
                            "rarity": card.get("rarity", "Unknown"),
                            "total_qty": 0,
                            "decks_with": 0,
                        }

                    card_stats[name]["total_qty"] += qty
                    if name not in seen_in_deck:
                        card_stats[name]["decks_with"] += 1
                        seen_in_deck.add(name)

        result = []
        for name, stats in sorted(card_stats.items()):
            decks_with = stats["decks_with"]
            avg_played = round(stats["total_qty"] / decks_with) if decks_with else 0
            deck_percent = round((decks_with / total_decks) * 100) if total_decks else 0
            if stats["total_qty"] > 0:
                result.append({
                    "name": name,
                    "type": stats["type"],
                    "element": stats["element"],
                    "count": stats["total_qty"],
                    "rarity": stats["rarity"],
                    "avg_played": str(avg_played),
                    "deck_percent": str(deck_percent),
                    "decks_with": decks_with,
                })

        result.sort(key=lambda x: x["count"], reverse=True)
        return result

    # ── Match history (Play Network pairings) ─────────────────────────────

    MATCH_HISTORY_FILE = "_match_history.json"

    def save_match_history(self, event_folder: str, history: dict) -> dict:
        """Persist round-by-round pairings for an event.

        Args:
            event_folder: The event folder name.
            history: Payload from CuriosaService.fetch_event_match_history().

        Returns:
            dict with "success" bool and optional "error" string.
        """
        event_path = self._validate_event_folder(event_folder)
        if event_path is None or not event_path.exists():
            return {"success": False, "error": "Event not found"}

        self._keep_known_deck_ids(event_folder, history)
        try:
            with open(
                event_path / self.MATCH_HISTORY_FILE, "w", encoding="utf-8"
            ) as f:
                json.dump(history, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.error(f"Failed to write match history for {event_folder}: {e}")
            return {"success": False, "error": "Failed to save match history"}

        return {"success": True, "players": len(history.get("players", []))}

    def _keep_known_deck_ids(self, event_folder: str, history: dict) -> None:
        """Keep the real deck ids a re-imported history would otherwise lose.

        sorcerytcg.com stopped naming each player's source deck, so a fresh
        import keys decks by registration id. Events imported before that
        store the real deck ids, which is what links a Top 8 deck to its
        player, so carry them over from the saved history.
        """
        old = self._load_match_history(event_folder) or {}
        known = {
            p.get("registration_id"): p.get("deck_id")
            for p in old.get("players", [])
            if p.get("registration_id") and p.get("deck_id")
        }
        if not known:
            return

        def fix(entry):
            if not isinstance(entry, dict):
                return
            reg = entry.get("registration_id")
            if reg and reg in known and entry.get("deck_id") in ("", reg):
                entry["deck_id"] = known[reg]

        for player in history.get("players", []):
            fix(player)
            for match in player.get("matches", []):
                fix(match.get("opponent"))

    def _load_match_history(self, event_folder: str) -> dict | None:
        """Load the raw match history file for an event, or None."""
        event_path = self._validate_event_folder(event_folder)
        if event_path is None:
            return None

        history_path = event_path / self.MATCH_HISTORY_FILE
        if not history_path.exists():
            return None

        try:
            with open(history_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else None
        except Exception as e:
            logger.error(f"Failed to read match history for {event_folder}: {e}")
            return None

    def get_event_url(self, event_folder: str) -> str:
        """The sorcerytcg.com page of an imported event, or "" when unknown.

        Saved with the event's match history at import time. Only a
        sorcerytcg.com event link is returned, so nothing else can leak out.
        """
        if not event_folder:
            return ""
        history = self._load_match_history(event_folder) or {}
        url = (history.get("event_url") or "").strip()
        return url if url and CuriosaService.get_event_id_from_url(url) else ""

    def _history_names(self, event_folder: str) -> dict[str, str]:
        """deck id -> the name each player registered under, from the saved
        match history. Fills in decks whose owner has no handle."""
        history = self._load_match_history(event_folder) or {}
        names = {}
        for player in history.get("players") or []:
            if not isinstance(player, dict):
                continue
            deck_id = player.get("deck_id") or ""
            name = (player.get("display_name") or "").strip()
            if deck_id and name and name != "Unknown":
                names.setdefault(deck_id, name)
        return names

    def get_event_match_history(self, event_folder: str) -> dict | None:
        """Get match history for an event, keyed by the deck ID each player ran.

        Opponents are enriched with the avatar of the deck they registered so
        the UI can show what each match was played against.

        Returns None when no history has been imported for this event.
        """
        history = self._load_match_history(event_folder)
        if not history:
            return None

        decks = self._load_all_decks(event_folder) or []
        deck_avatars = {}
        deck_elements = {}
        for deck in decks:
            deck_id = deck.get("id", "")
            if deck_id:
                deck_avatars[deck_id] = (
                    (deck.get("avatar") or [{}])[0].get("name") or ""
                )
                deck_elements[deck_id] = self._get_deck_elements(deck)

        def describe(person: dict | None) -> dict | None:
            """Trim a stored player/opponent down to what the UI renders."""
            if not person:
                return None
            deck_id = person.get("deck_id", "")
            return {
                "display_name": person.get("display_name", "Unknown"),
                "deck_id": deck_id,
                "avatar": deck_avatars.get(deck_id, ""),
                "elements": deck_elements.get(deck_id, []),
                "profile_image": person.get("profile_image", ""),
            }

        by_deck_id = {}
        by_username = {}
        for player in history.get("players", []):
            deck_id = player.get("deck_id", "")
            if not deck_id:
                # Without a deck there is no row on the page to attach to.
                continue
            entry = describe(player)
            entry.update({
                "wins": player.get("wins", 0),
                "losses": player.get("losses", 0),
                "draws": player.get("draws", 0),
                "matches": [
                    {
                        "round": match.get("round"),
                        "phase": match.get("phase", ""),
                        "result": match.get("result"),
                        "is_bye": bool(match.get("is_bye")),
                        "opponent": describe(match.get("opponent")),
                    }
                    for match in player.get("matches", [])
                ],
            })
            by_deck_id[deck_id] = entry
            username = (player.get("username") or "").lower()
            if username and username not in by_username:
                by_username[username] = deck_id

        return {
            "event_url": history.get("event_url", ""),
            "fetched_at": history.get("fetched_at", ""),
            "by_deck_id": by_deck_id,
            "by_username": by_username,
            "avatar_stats": self._compute_avatar_stats(by_deck_id.values()),
        }

    @staticmethod
    def _compute_avatar_stats(entries) -> list[dict]:
        """Rank avatars by match win % across every round of an event.

        Each player contributes their own result to their own avatar, so a
        mirror match scores one win and one loss for that avatar.  Byes are
        skipped — they inflate whoever happened to draw one.
        """
        stats = {}
        for entry in entries:
            avatar = entry.get("avatar")
            if not avatar:
                continue
            row = stats.setdefault(avatar, {
                "name": avatar, "wins": 0, "losses": 0, "draws": 0, "players": 0,
            })
            row["players"] += 1
            for match in entry.get("matches", []):
                if match.get("is_bye"):
                    continue
                result = match.get("result")
                if result == "Win":
                    row["wins"] += 1
                elif result == "Loss":
                    row["losses"] += 1
                elif result == "Draw":
                    row["draws"] += 1

        ranked = []
        for row in stats.values():
            played = row["wins"] + row["losses"] + row["draws"]
            if not played:
                continue
            row["matches"] = played
            row["win_rate"] = round(row["wins"] / played * 100, 1)
            ranked.append(row)

        ranked.sort(key=lambda r: (-r["win_rate"], -r["matches"], r["name"]))
        return ranked

    def get_event_stats(self, event_folder: str) -> dict:
        """Get statistics data for a specific event."""
        event_path = self._validate_event_folder(event_folder)

        if event_path is None or not event_path.exists():
            return None

        csv_files = list(event_path.glob("*.csv"))
        elements_csv = None
        top8_cards_csv = None

        for csv_file in csv_files:
            name_lower = csv_file.name.lower()
            if "element" in name_lower:
                elements_csv = csv_file
            elif "top8" in name_lower or "top 8" in name_lower:
                top8_cards_csv = csv_file

        element_data = []

        if elements_csv:
            try:
                with open(elements_csv, "r", encoding="utf-8") as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        element_data.append(
                            {
                                "elements": row.get("Deck Elements", "").strip(
                                    "\"()' "
                                ),
                                "count": row.get(" Count", row.get("Count", "0")),
                            }
                        )
            except Exception:
                pass

        # Compute card_data from combined top8 + all participants deck JSON
        all_decks = self._load_all_decks(event_folder)
        card_data = self._compute_card_stats(all_decks) if all_decks else []

        # Compute top8 card stats from JSON for conversion rate
        files = self._find_json_files(event_folder)
        top8_decks = []
        if files and files["top8"] and files["top8"].exists():
            try:
                with open(files["top8"], "r", encoding="utf-8") as f:
                    top8_decks = json.load(f)[:8]
            except Exception:
                pass

        top8_card_stats = self._compute_card_stats(top8_decks) if top8_decks else []
        top8_card_data = self._read_card_csv(top8_cards_csv)

        # Build top8 decks_with lookup for conversion rate
        if top8_card_stats:
            top8_decks_with = {c["name"]: c["decks_with"] for c in top8_card_stats}
            for card in card_data:
                t8 = top8_decks_with.get(card["name"], 0)
                all_count = card["decks_with"]
                card["conversion_rate"] = round(t8 / all_count * 100, 1) if all_count > 0 else 0
                card["top8_decks_with"] = t8

        return {
            "element_data": element_data,
            "card_data": card_data,
            "top8_card_data": top8_card_data,
        }

    def create_event(self, folder_name: str, top8_decks: list[dict], bulk_decks: list[dict] | None = None, event_format: str | None = None) -> dict:
        """Create a new event folder with deck JSON files.

        Args:
            folder_name: Name for the event folder.
            top8_decks: List of deck data dicts for the top 8 JSON file.
            bulk_decks: Optional list of additional deck data for the full event JSON file.
            event_format: Explicit admin choice, or None for legacy internal callers.

        Returns:
            dict with "success" bool and optional "error" string.
        """
        # Admin publication routes require an explicit format. Other internal
        # callers keep the legacy fallback until their workflows are updated.
        if event_format is not None and event_format not in EVENT_FORMATS:
            return {"success": False, "error": "Invalid event format"}
        if not folder_name or not isinstance(folder_name, str):
            return {"success": False, "error": "Folder name is required"}

        folder_name = self.sanitize_folder_name(folder_name)
        if not folder_name:
            return {"success": False, "error": "Folder name has no usable characters"}

        event_path = self._events_dir / folder_name
        if event_path.exists():
            return {"success": False, "error": "An event with this name already exists"}

        try:
            event_path.mkdir(parents=True, exist_ok=False)
        except Exception as e:
            logger.error(f"Failed to create event directory: {e}")
            return {"success": False, "error": "Failed to create event directory"}

        # Save the chosen format before writing decks. A metadata error must
        # not leave a newly published event silently marked Constructed.
        if event_format is not None:
            saved = self.update_event_metadata(folder_name, event_format=event_format)
            if not saved.get("success"):
                try:
                    event_path.rmdir()
                except OSError:
                    pass
                return {"success": False, "error": "Failed to save required event format"}

        # Write top8 JSON (the ranked placements)
        if top8_decks:
            top8_path = event_path / f"{folder_name}top8.json"
            try:
                with open(top8_path, "w", encoding="utf-8") as f:
                    json.dump(top8_decks, f, indent=2, ensure_ascii=False)
            except Exception as e:
                logger.error(f"Failed to write top8 JSON: {e}")
                return {"success": False, "error": "Failed to write top 8 data"}

        # Write full event JSON only if there are bulk decks beyond the top 8
        # (no point duplicating top8 into all participants)
        if bulk_decks:
            full_path = event_path / f"{folder_name}.json"
            try:
                with open(full_path, "w", encoding="utf-8") as f:
                    json.dump(bulk_decks, f, indent=2, ensure_ascii=False)
            except Exception as e:
                logger.error(f"Failed to write full event JSON: {e}")
                # top8 was already written, partial success

        # Generate card stats CSVs
        all_decks_for_stats = list(top8_decks) + (bulk_decks or [])
        if top8_decks:
            self.generate_card_stats_csv(folder_name, top8_decks, "top8")
        if all_decks_for_stats:
            self.generate_card_stats_csv(folder_name, all_decks_for_stats)

        # Write latest_event.json for the "recent event" banner
        try:
            latest_path = self._events_dir / "latest_event.json"
            with open(latest_path, "w", encoding="utf-8") as f:
                json.dump({
                    "folder": folder_name,
                    "added_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                }, f, indent=2, ensure_ascii=False)
        except Exception:
            pass  # Non-critical

        return {"success": True, "folder": folder_name}

    def generate_card_stats_csv(self, event_folder: str, decks: list[dict], suffix: str = "") -> None:
        """Generate card usage statistics CSV from deck JSON data.

        Produces a CSV with columns matching the cardPercentages.py format:
        Name, Type, Element, Count, Rarity, Set, Average_Played, Percent_of_Decks_with_at_least_one_copy

        Args:
            event_folder: The event folder name.
            decks: List of deck data dicts (Curiosa format).
            suffix: Filename suffix, e.g. "top8" for top8-only stats.
        """
        event_path = self._validate_event_folder(event_folder)
        if event_path is None or not event_path.exists() or not decks:
            return

        total_decks = len(decks)
        # Collect card stats: {card_name: {type, element, rarity, set, total_qty, decks_with}}
        card_stats = {}

        for deck in decks:
            # Track which cards appear in this deck (for % of decks calculation)
            seen_in_deck = set()
            for group_name in ("avatar", "spellbook", "atlas"):
                group = deck.get(group_name, [])
                for card in group:
                    name = card.get("name", "")
                    if not name:
                        continue
                    qty = card.get("quantity", 1)

                    if name not in card_stats:
                        # Determine element - cards can have "elements" as string
                        elements = card.get("elements", "None")
                        card_stats[name] = {
                            "type": card.get("type", "Unknown"),
                            "element": elements,
                            "rarity": card.get("rarity", "Unknown"),
                            "set": "",
                            "total_qty": 0,
                            "decks_with": 0,
                        }

                    card_stats[name]["total_qty"] += qty
                    if name not in seen_in_deck:
                        card_stats[name]["decks_with"] += 1
                        seen_in_deck.add(name)

        # Build CSV rows
        rows = [["Name", "Type", "Element", "Count", "Rarity", "Set", "Average_Played",
                 "Percent_of_Decks_with_at_least_one_copy"]]

        for name, stats in sorted(card_stats.items()):
            decks_with = stats["decks_with"]
            avg_played = round(stats["total_qty"] / decks_with) if decks_with else 0
            deck_percent = round((decks_with / total_decks) * 100) if total_decks else 0
            rows.append([
                name,
                stats["type"],
                stats["element"],
                stats["total_qty"],
                stats["rarity"],
                stats["set"],
                avg_played,
                deck_percent,
            ])

        csv_name = f"{event_folder}{suffix}.csv"
        csv_path = event_path / csv_name
        try:
            with open(csv_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerows(rows)
        except Exception as e:
            logger.error(f"Failed to write card stats CSV {csv_name}: {e}")

    def update_event_decks(self, event_folder: str, table_type: str, new_decks: list[dict], mode: str = "replace") -> dict:
        """Add or replace decks in an existing event's JSON file.

        Args:
            event_folder: The event folder name.
            table_type: "top8" or "all" to select which JSON file.
            new_decks: List of deck data dicts to add or replace with.
            mode: "replace" overwrites the file, "append" adds to existing decks.

        Returns:
            dict with "success" bool and optional "error" string.
        """
        event_path = self._validate_event_folder(event_folder)
        if event_path is None or not event_path.exists():
            return {"success": False, "error": "Event not found"}

        if table_type == "top8":
            json_path = event_path / f"{event_folder}top8.json"
        elif table_type == "all":
            json_path = event_path / f"{event_folder}.json"
        else:
            return {"success": False, "error": "Invalid table type"}

        if mode == "append" and json_path.exists():
            try:
                with open(json_path, "r", encoding="utf-8") as f:
                    existing = json.load(f)
                if isinstance(existing, list):
                    new_decks = existing + new_decks
            except Exception:
                pass  # Fall through to write new_decks only

        try:
            with open(json_path, "w", encoding="utf-8") as f:
                json.dump(new_decks, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.error(f"Failed to write {table_type} JSON for {event_folder}: {e}")
            return {"success": False, "error": f"Failed to write {table_type} data"}

        # Regenerate card stats CSVs
        if table_type == "top8":
            self.generate_card_stats_csv(event_folder, new_decks, "top8")
        # Always regenerate the combined "all" CSV from top8 + full
        all_decks = self._load_all_decks(event_folder)
        if all_decks:
            self.generate_card_stats_csv(event_folder, all_decks)

        return {"success": True}

    def delete_event(self, event_folder: str) -> dict:
        """Delete an event folder and all its contents.

        Also removes the event from metadata overrides and saved order.

        Args:
            event_folder: The event folder name.

        Returns:
            dict with "success" bool and optional "error" string.
        """
        event_path = self._validate_event_folder(event_folder)
        if event_path is None or not event_path.exists():
            return {"success": False, "error": "Event not found"}

        try:
            shutil.rmtree(event_path)
        except Exception as e:
            logger.error(f"Failed to delete event folder {event_folder}: {e}")
            return {"success": False, "error": "Failed to delete event folder"}

        # Remove from metadata overrides
        try:
            overrides = self._load_metadata_overrides()
            if event_folder in overrides:
                del overrides[event_folder]
                with open(self._get_metadata_file(), "w", encoding="utf-8") as f:
                    json.dump(overrides, f, indent=2, ensure_ascii=False)
        except Exception:
            pass  # Non-critical

        # Remove from saved order
        try:
            saved_order = self._load_event_order()
            if saved_order and event_folder in saved_order:
                saved_order.remove(event_folder)
                with open(self._get_order_file(), "w", encoding="utf-8") as f:
                    json.dump(saved_order, f, indent=2, ensure_ascii=False)
        except Exception:
            pass  # Non-critical

        return {"success": True}

    def _refresh_json_file(self, json_path, curiosa_service, label: str) -> tuple[int, list[str]]:
        """Refresh decks in a single JSON file using batched Curiosa API calls.

        Returns (refreshed_count, error_list).
        """
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                old_decks = json.load(f)
        except Exception:
            old_decks = []

        if not old_decks:
            return 0, []

        # Collect deck IDs, preserving order
        deck_ids = []
        old_by_id = {}
        no_id_decks = []
        for deck in old_decks:
            deck_id = deck.get("id", "")
            if deck.get("source") == EVENT_SNAPSHOT_DECK_SOURCE:
                # Frozen event list with no sorcerytcg.com deck to re-fetch
                no_id_decks.append(deck)
            elif deck_id:
                deck_ids.append(deck_id)
                old_by_id[deck_id] = deck
            else:
                no_id_decks.append(deck)

        if not deck_ids:
            return 0, []

        fresh_decks, failed_ids = curiosa_service.fetch_decks_by_ids(deck_ids)
        fresh_by_id = {d.get("id"): d for d in fresh_decks}

        # Rebuild list in original order
        errors = []
        new_decks = []
        refreshed = 0
        for deck in old_decks:
            deck_id = deck.get("id", "")
            if not deck_id or deck.get("source") == EVENT_SNAPSHOT_DECK_SOURCE:
                new_decks.append(deck)
                continue
            if deck_id in fresh_by_id:
                new_decks.append(fresh_by_id[deck_id])
                refreshed += 1
            else:
                errors.append(f"Failed to refresh {label} deck: {deck.get('name', deck_id)}")
                new_decks.append(deck)  # Keep old data on failure

        try:
            with open(json_path, "w", encoding="utf-8") as f:
                json.dump(new_decks, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.error(f"Failed to write refreshed {label}: {e}")
            errors.append(f"Failed to save refreshed {label} data")

        return refreshed, errors

    def refresh_event_decks(self, event_folder: str, curiosa_service) -> dict:
        """Re-fetch all deck data from Curiosa using stored deck IDs.

        Uses batched API calls to minimize request count and respect rate limits.

        Args:
            event_folder: The event folder name.
            curiosa_service: CuriosaService instance for API calls.

        Returns:
            dict with success, counts, and any errors.
        """
        files = self._find_json_files(event_folder)
        if files is None:
            return {"success": False, "error": "Event not found"}

        errors = []
        total_refreshed = 0

        # Refresh top8
        if files["top8"] and files["top8"].exists():
            count, errs = self._refresh_json_file(files["top8"], curiosa_service, "top 8")
            total_refreshed += count
            errors.extend(errs)
            if count > 0:
                try:
                    with open(files["top8"], "r", encoding="utf-8") as f:
                        self.generate_card_stats_csv(event_folder, json.load(f), "top8")
                except Exception:
                    pass

        # Refresh full/all
        if files["full"] and files["full"].exists():
            count, errs = self._refresh_json_file(files["full"], curiosa_service, "all participants")
            total_refreshed += count
            errors.extend(errs)

        # Regenerate combined "all" CSV from top8 + full
        if total_refreshed > 0:
            all_decks = self._load_all_decks(event_folder)
            if all_decks:
                self.generate_card_stats_csv(event_folder, all_decks)

        result = {"success": True, "refreshed": total_refreshed}
        if errors:
            result["warnings"] = errors
        return result
