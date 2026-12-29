"""Card and element statistics API routes."""

from utils.match_tables import SEASON_MATCH_TABLE, current_season_clause, live_matches
import fcntl
import itertools
import json
import math
import os
import re
import tempfile
import logging
import sqlite3
import threading
import time
from collections import Counter
from pathlib import Path

from flask import Blueprint, jsonify, current_app, request

from repositories.card_catalog import CardCatalogRepository
from utils.card_images import card_image_key, get_card_image_map
from webapp_config import MATCH_RECORDS_DB_PATH, ELO_DB_PATH, SEASON_FILTERS
from utils.auth import is_admin
from services.shared_stats_cache import SharedStatsCache, StatsBuilding
from services import deck_store

logger = logging.getLogger(__name__)

cards_bp = Blueprint("cards", __name__)


def _load_card_elements():
    """Load card name -> element mapping from card_catalog DB."""
    try:
        catalog = CardCatalogRepository()
        return catalog.get_card_elements_map()
    except Exception as e:
        logger.error(f"Failed to load card elements from DB: {e}")
        return {}


def _build_card_image_lookup():
    """Build card name -> image filename lookup."""
    return get_card_image_map()


def _find_card_image(card_name, lookup):
    """Find matching image filename for a card name."""
    return lookup.get(card_image_key(card_name))


@cards_bp.route("/cards")
def get_cards():
    """API endpoint for per-card winrates from all matches with deck data.

    Includes both current event matches and archived matches for lifetime stats.
    """
    if not is_admin():
        return jsonify({"error": "Unauthorized"}), 403

    card_image_lookup = _build_card_image_lookup()

    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur = conn.cursor()

        all_rows = []
        use_new_columns = True

        # Query current match_records
        try:
            cur.execute(f"""
                SELECT json_deck_data_winner, json_deck_data_loser
                FROM {live_matches()}
                WHERE (json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{{}}')
                   OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{{}}')
            """)
            all_rows.extend(cur.fetchall())
        except sqlite3.OperationalError:
            cur.execute(f"""
                SELECT
                    CASE WHEN reporter_id = winner_id THEN 1 ELSE 0 END as reporter_won,
                    json_deck_data
                FROM {live_matches()}
                WHERE json_deck_data IS NOT NULL AND json_deck_data != '' AND json_deck_data != '{{}}'
            """)
            all_rows.extend(cur.fetchall())
            use_new_columns = False

        # Also query match_records_archive for lifetime stats
        if use_new_columns:
            try:
                cur.execute("""
                    SELECT json_deck_data_winner, json_deck_data_loser
                    FROM match_records_archive
                    WHERE (json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{}')
                       OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{}')
                """)
                all_rows.extend(cur.fetchall())
            except sqlite3.OperationalError:
                pass  # Archive table may not exist

        rows = all_rows
        conn.close()
    except sqlite3.OperationalError:
        return jsonify([])

    card_stats = {}
    sections = ["spellbook", "atlas", "sideboard"]

    def process_deck(deck_str, is_winner):
        if not deck_str or deck_str in ("", "{}"):
            return
        try:
            deck_data = deck_store.loads(deck_str)
            deck = deck_data[0] if isinstance(deck_data, list) else deck_data
            names = set()
            for sec in sections:
                for card in deck.get(sec, []) or []:
                    name = card.get("name")
                    if name:
                        names.add(name)
                    ctype = card.get("type") or "Unknown"
                    if name:
                        if name not in card_stats:
                            card_stats[name] = {"wins": 0, "losses": 0, "type": ctype}
                        elif not card_stats[name].get("type"):
                            card_stats[name]["type"] = ctype

            for name in names:
                if name not in card_stats:
                    card_stats[name] = {"wins": 0, "losses": 0, "type": "Unknown"}
                if is_winner:
                    card_stats[name]["wins"] += 1
                else:
                    card_stats[name]["losses"] += 1
        except (json.JSONDecodeError, KeyError, IndexError, TypeError):
            pass

    if use_new_columns:
        for row in rows:
            process_deck(row[0], is_winner=True)
            process_deck(row[1], is_winner=False)
    else:
        for row in rows:
            reporter_won = row[0]
            process_deck(row[1], is_winner=reporter_won)

    card_list = []
    for name, stats in card_stats.items():
        total = stats["wins"] + stats["losses"]
        if total > 0:
            win_rate = stats["wins"] / total * 100
            if win_rate == 100 and total < 10:
                continue
            image = _find_card_image(name, card_image_lookup)
            card_list.append({
                "name": name,
                "wins": stats["wins"],
                "losses": stats["losses"],
                "total": total,
                "win_rate": round(win_rate, 1),
                "type": stats.get("type", "Unknown"),
                "image": image,
            })

    card_list.sort(key=lambda x: (x["win_rate"], x["total"]), reverse=True)
    return jsonify(card_list)


@cards_bp.route("/live-popular-cards")
def get_live_popular_cards():
    """API endpoint for live card popularity stats from all matches with deck data.

    Supports optional query param: ?source=discord|web (default: discord)
    """
    if not is_admin():
        return jsonify({"error": "Unauthorized"}), 403

    source_filter = request.args.get("source", "discord")

    # Load card metadata from DB
    card_metadata = {}
    try:
        catalog = CardCatalogRepository()
        for card in catalog.get_all_cards():
            sets_json = json.loads(card.get("sets_json") or "[]")
            card_metadata[card["name"]] = {
                "type": card.get("card_type", "Unknown"),
                "element": card.get("elements", "None"),
                "rarity": card.get("rarity", "Unknown"),
                "set": sets_json[0].get("name", "Unknown") if sets_json else "Unknown",
            }
    except Exception as e:
        logger.error(f"Error loading card pool: {e}")
        return jsonify({"error": "Failed to load card data"}), 500

    # Tally each deck as its row streams past. This used to parse every deck
    # into one list first, which held ~3 GB on the full archive.
    card_stats = {}
    total_decks = 0
    sections = ["avatar", "spellbook", "atlas", "sideboard"]

    def tally(deck_str):
        nonlocal total_decks
        if not deck_str or deck_str in ("", "{}"):
            return
        try:
            deck = deck_store.loads(deck_str)
        except json.JSONDecodeError:
            return
        total_decks += 1
        if isinstance(deck, list) and len(deck) > 0:
            deck = deck[0]

        cards_in_deck = set()

        for section in sections:
            for card in deck.get(section, []) or []:
                card_name = card.get("name")
                quantity = card.get("quantity", 1)

                if not card_name:
                    continue

                if card_name not in card_stats:
                    card_stats[card_name] = {"total_count": 0, "decks_with_card": 0}

                card_stats[card_name]["total_count"] += quantity

                if card_name not in cards_in_deck:
                    card_stats[card_name]["decks_with_card"] += 1
                    cards_in_deck.add(card_name)

    conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
    cur = conn.cursor()

    use_new_columns = True

    # Build source filter clause
    if source_filter == "discord":
        where_clause = "AND (source = 'Discord' OR source IS NULL)"
    elif source_filter == "web":
        where_clause = "AND source != 'Discord' AND source IS NOT NULL"
    else:
        where_clause = ""

    # Query current match_records
    try:
        cur.execute(f"""
            SELECT json_deck_data_winner, json_deck_data_loser
            FROM {live_matches()}
            WHERE ((json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{{}}')
               OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{{}}'))
            {where_clause}
        """)
        for row in cur:
            tally(row[0])
            tally(row[1])
    except sqlite3.OperationalError:
        use_new_columns = False
        cur.execute(f"""
            SELECT json_deck_data
            FROM {live_matches()}
            WHERE json_deck_data IS NOT NULL AND json_deck_data != '' AND json_deck_data != '{{}}'
            {where_clause}
        """)
        for row in cur:
            tally(row[0])

    # Also query match_records_archive for lifetime stats
    if use_new_columns:
        try:
            cur.execute(f"""
                SELECT json_deck_data_winner, json_deck_data_loser
                FROM match_records_archive
                WHERE ((json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{{}}')
                   OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{{}}'))
                {where_clause}
            """)
            for row in cur:
                tally(row[0])
                tally(row[1])
        except sqlite3.OperationalError:
            pass  # Archive table may not exist

    # Also get solo match reports
    try:
        cur.execute(f"""
            SELECT json_deck_data
            FROM solo_match_reports
            WHERE json_deck_data IS NOT NULL AND json_deck_data != '' AND json_deck_data != '{{}}'
            {where_clause}
        """)
        for row in cur:
            tally(row[0])
    except sqlite3.OperationalError:
        pass

    conn.close()

    if not total_decks:
        return jsonify([])

    card_list = []
    for name, stats in card_stats.items():
        decks_with = stats["decks_with_card"]
        total_count = stats["total_count"]

        if decks_with == 0:
            continue

        average_played = round(total_count / decks_with) if decks_with > 0 else 0
        percent_of_decks = round((decks_with / total_decks) * 100) if total_decks > 0 else 0

        meta = card_metadata.get(name, {})

        card_list.append({
            "name": name,
            "type": meta.get("type", "Unknown"),
            "element": meta.get("element", "None"),
            "count": total_count,
            "rarity": meta.get("rarity", "Unknown"),
            "set": meta.get("set", "Unknown"),
            "average_played": average_played,
            "percent_of_decks": percent_of_decks,
            "decks_with_card": decks_with,
            "total_decks": total_decks,
        })

    card_list.sort(key=lambda x: (x["percent_of_decks"], x["count"]), reverse=True)
    return jsonify(card_list)


def _get_event_date_range(event_id):
    """Get start/end dates for an event. Returns (start_date, end_date) or (None, None)."""
    # Check season filters first (string IDs like "season_gothic_1")
    if isinstance(event_id, str) and event_id.startswith("season_"):
        for sf in SEASON_FILTERS:
            if sf["id"] == event_id:
                return sf["start_date"], sf["end_date"]
        return None, None

    try:
        conn = sqlite3.connect(str(ELO_DB_PATH))
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='events'")
        if not cur.fetchone():
            conn.close()
            return None, None
        if event_id == "current":
            cur.execute("SELECT start_date, end_date FROM events WHERE is_active = 1 LIMIT 1")
            if cur.fetchone() is None:
                # Between seasons "current" is the season that just ended.
                cur.execute("SELECT start_date, end_date FROM events ORDER BY event_id DESC LIMIT 1")
            else:
                cur.execute("SELECT start_date, end_date FROM events WHERE is_active = 1 LIMIT 1")
        else:
            cur.execute("SELECT start_date, end_date FROM events WHERE event_id = ?", (int(event_id),))
        row = cur.fetchone()
        conn.close()
        if row:
            return row[0], row[1]
    except (sqlite3.OperationalError, ValueError) as e:
        logger.warning(f"Could not get event date range: {e}")
    return None, None


@cards_bp.route("/elements/filters")
def get_element_filters():
    """Return available events for element page filtering."""
    events = []
    try:
        conn = sqlite3.connect(str(ELO_DB_PATH))
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='events'")
        if cur.fetchone():
            cur.execute("""
                SELECT event_id, event_name, start_date, end_date, is_active
                FROM events
                ORDER BY start_date DESC
            """)
            user_admin = is_admin()
            for row in cur.fetchall():
                active = bool(row[4])
                if active and not user_admin:
                    continue
                events.append({
                    "event_id": row[0],
                    "event_name": row[1],
                    "start_date": row[2],
                    "end_date": row[3],
                    "is_active": active,
                })
        conn.close()
    except sqlite3.OperationalError as e:
        logger.warning(f"Could not query events: {e}")

    # Append season date-range filters at the end
    for sf in SEASON_FILTERS:
        events.append({
            "event_id": sf["id"],
            "event_name": sf["name"],
            "start_date": sf["start_date"],
            "end_date": sf["end_date"],
            "is_active": False,
        })

    return jsonify({"events": events})


def _collect_element_rows(cur, source_filter, event_filter, with_timestamp=False, stream=False):
    """Collect deck data rows for element stats based on source and event filters.

    Returns (rows, use_new_columns). With ``with_timestamp`` each row gains the
    match timestamp as its last column. With ``stream`` the rows come back as
    an iterator read from the database as it is consumed (the connection must
    stay open until then), instead of every deck's JSON held in one list.
    """
    ts = ", timestamp" if with_timestamp else ""
    all_rows = []
    streams = []
    use_new_columns = True

    def run(sql, params=()):
        if stream:
            # Each query gets its own cursor so they can be read one after another.
            streams.append(cur.connection.execute(sql, params))
        else:
            cur.execute(sql, params)
            all_rows.extend(cur.fetchall())

    deck_where = ("((json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{}')"
                  " OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{}'))")

    if source_filter == "discord":
        source_clause = "AND (source = 'Discord' OR source IS NULL)"
    elif source_filter == "web":
        source_clause = "AND source != 'Discord' AND source IS NOT NULL"
    else:
        source_clause = ""

    # For discord source: use event_id-based filtering on archive (same as avatars)
    if source_filter == "discord":
        if event_filter in ("all", "current"):
            try:
                # Season 9 on every season stays in season_match_records,
                # so "current" names its season.
                season_clause = current_season_clause(cur) if event_filter == "current" else ""
                run(f"""
                    SELECT json_deck_data_winner, json_deck_data_loser{ts}
                    FROM {live_matches()}
                    WHERE {deck_where} {source_clause}{season_clause}
                """)
            except sqlite3.OperationalError:
                try:
                    run(f"""
                        SELECT
                            CASE WHEN reporter_id = winner_id THEN 1 ELSE 0 END as reporter_won,
                            json_deck_data{ts}
                        FROM {live_matches()}
                        WHERE json_deck_data IS NOT NULL AND json_deck_data != '' AND json_deck_data != '{{}}'
                    """)
                    use_new_columns = False
                except sqlite3.OperationalError:
                    pass

        # Archive: all events or specific past event
        if event_filter == "all" and use_new_columns:
            try:
                run(f"""
                    SELECT json_deck_data_winner, json_deck_data_loser{ts}
                    FROM match_records_archive
                    WHERE {deck_where}
                """)
            except sqlite3.OperationalError:
                pass
        elif event_filter not in ("all", "current") and use_new_columns:
            if isinstance(event_filter, str) and event_filter.startswith("season_"):
                # Season date-range filter - query both tables by timestamp
                start_date, end_date = _get_event_date_range(event_filter)
                if start_date and end_date:
                    try:
                        run(f"""
                            SELECT json_deck_data_winner, json_deck_data_loser{ts}
                            FROM {live_matches()}
                            WHERE {deck_where} {source_clause}
                              AND timestamp >= ? AND timestamp <= ?
                        """, (start_date, end_date))
                    except sqlite3.OperationalError:
                        pass
                    try:
                        run(f"""
                            SELECT json_deck_data_winner, json_deck_data_loser{ts}
                            FROM match_records_archive
                            WHERE {deck_where}
                              AND timestamp >= ? AND timestamp <= ?
                        """, (start_date, end_date))
                    except sqlite3.OperationalError:
                        pass
            else:
                # Past season by event id: archive (Seasons 1-8) or
                # season_match_records (Season 9 on, never archived).
                for table, extra in (("match_records_archive", ""), (SEASON_MATCH_TABLE, f" {source_clause}")):
                    try:
                        run(f"""
                            SELECT json_deck_data_winner, json_deck_data_loser{ts}
                            FROM {table}
                            WHERE event_id = ?{extra}
                              AND {deck_where}
                        """, (int(event_filter),))
                    except (sqlite3.OperationalError, ValueError):
                        pass

    elif source_filter == "web":
        # Web/paper matches - filter by date range for specific events
        event_start, event_end = None, None
        if event_filter not in ("all",):
            event_start, event_end = _get_event_date_range(event_filter)

        params = []
        where_parts = [
            deck_where,
            "source != 'Discord'",
            "source IS NOT NULL",
        ]
        if event_start:
            where_parts.append("timestamp >= ?")
            params.append(event_start)
        if event_end:
            where_parts.append("timestamp <= ?")
            params.append(event_end)

        try:
            query = f"SELECT json_deck_data_winner, json_deck_data_loser{ts} FROM {live_matches()} WHERE {' AND '.join(where_parts)}"
            run(query, params)
        except sqlite3.OperationalError:
            pass

    if stream:
        return itertools.chain.from_iterable(streams), use_new_columns
    return all_rows, use_new_columns


_PRESENCE_SECTIONS = ("spellbook", "atlas", "sideboard")


def _deck_element_profile(deck_json, card_elements):
    """Element breakdown of one deck.

    Returns (elements_set, element_counts, dominant_element, splash_element, combo_key):
    elements across all sections; counts, dominant, splash and combo from the
    spellbook only (no sites). Splash needs 2+ spellbook elements.
    """
    elements = set()
    element_counts = Counter()
    if not deck_json or deck_json in ("", "{}"):
        return elements, element_counts, None, None, None
    try:
        deck_data = deck_store.loads(deck_json) if isinstance(deck_json, str) else deck_json
        deck = deck_data[0] if isinstance(deck_data, list) else deck_data
        for sec in _PRESENCE_SECTIONS:
            for card in deck.get(sec, []) or []:
                card_name = (card.get("name") or "").lower()
                if card_name in card_elements:
                    elements.update(card_elements[card_name])
        for card in deck.get("spellbook", []) or []:
            card_name = (card.get("name") or "").lower()
            if card_name in card_elements:
                qty = card.get("quantity", 1) or 1
                for el in card_elements[card_name]:
                    element_counts[el] += qty
    except (json.JSONDecodeError, KeyError, IndexError, TypeError, AttributeError):
        pass

    dominant = element_counts.most_common(1)[0][0] if element_counts else None
    splash = element_counts.most_common()[-1][0] if len(element_counts) >= 2 else None
    combo_key = ", ".join(sorted(element_counts)) if element_counts else None
    return elements, element_counts, dominant, splash, combo_key


@cards_bp.route("/elements")
def get_elements():
    """API endpoint for elemental winrates from all matches with deck data.

    Includes both current event matches and archived matches for lifetime stats.
    Supports optional query params:
      ?source=discord|web (default: discord)
      ?event=all|current|<event_id> (default: all)
    """
    source_filter = request.args.get("source", "discord")
    event_filter = request.args.get("event", "all")
    card_elements = _load_card_elements()

    # Only admins can query the active event
    if event_filter == "current" and not is_admin():
        event_filter = "all"

    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur = conn.cursor()

        rows, use_new_columns = _collect_element_rows(cur, source_filter, event_filter)

        conn.close()
    except sqlite3.OperationalError:
        return jsonify([])

    element_stats = {
        "Fire": {"wins": 0, "losses": 0},
        "Water": {"wins": 0, "losses": 0},
        "Earth": {"wins": 0, "losses": 0},
        "Air": {"wins": 0, "losses": 0},
    }
    # Stats for dominant element only (element with most cards)
    dominant_stats = {
        "Fire": {"wins": 0, "losses": 0},
        "Water": {"wins": 0, "losses": 0},
        "Earth": {"wins": 0, "losses": 0},
        "Air": {"wins": 0, "losses": 0},
    }
    # Stats for splash element (element with least cards, excluding mono-element decks)
    splash_stats = {
        "Fire": {"wins": 0, "losses": 0},
        "Water": {"wins": 0, "losses": 0},
        "Earth": {"wins": 0, "losses": 0},
        "Air": {"wins": 0, "losses": 0},
    }
    # Stats for element combinations
    combination_stats = {}  # {"Fire, Water": {"wins": 0, "losses": 0}, ...}

    def get_deck_elements_detailed(deck_json):
        """Returns (elements_set, element_counts, dominant_element, splash_element, combo_key)."""
        return _deck_element_profile(deck_json, card_elements)

    def get_deck_elements(deck_json):
        """Legacy function - returns just elements set."""
        elements, _, _, _, _ = get_deck_elements_detailed(deck_json)
        return elements

    def record_stats(deck_json, is_win):
        """Record stats for a deck in all tracking methods."""
        elements, counts, dominant, splash, combo = get_deck_elements_detailed(deck_json)

        # Original: count all elements present
        for element in elements:
            if element in element_stats:
                if is_win:
                    element_stats[element]["wins"] += 1
                else:
                    element_stats[element]["losses"] += 1

        # Dominant element only
        if dominant and dominant in dominant_stats:
            if is_win:
                dominant_stats[dominant]["wins"] += 1
            else:
                dominant_stats[dominant]["losses"] += 1

        # Splash element (least cards, only for multi-element decks)
        if splash and splash in splash_stats:
            if is_win:
                splash_stats[splash]["wins"] += 1
            else:
                splash_stats[splash]["losses"] += 1

        # Element combination
        if combo:
            if combo not in combination_stats:
                combination_stats[combo] = {"wins": 0, "losses": 0}
            if is_win:
                combination_stats[combo]["wins"] += 1
            else:
                combination_stats[combo]["losses"] += 1

    if use_new_columns:
        for row in rows:
            if row[0]:  # winner deck exists
                record_stats(row[0], is_win=True)
            if row[1]:  # loser deck exists
                record_stats(row[1], is_win=False)
    else:
        for row in rows:
            reporter_won = row[0]
            record_stats(row[1], is_win=bool(reporter_won))

    total_wins = sum(stats["wins"] for stats in element_stats.values())
    total_losses = sum(stats["losses"] for stats in element_stats.values())

    element_list = []
    for name in ["Fire", "Water", "Earth", "Air"]:
        stats = element_stats[name]
        total = stats["wins"] + stats["losses"]
        win_rate = (stats["wins"] / total * 100) if total > 0 else 50.0
        win_presence = (stats["wins"] / total_wins * 100) if total_wins > 0 else 0
        loss_presence = (stats["losses"] / total_losses * 100) if total_losses > 0 else 0
        element_list.append({
            "name": name,
            "wins": stats["wins"],
            "losses": stats["losses"],
            "total": total,
            "win_rate": round(win_rate, 1),
            "win_presence": round(win_presence, 1),
            "loss_presence": round(loss_presence, 1),
        })

    # Base response with public data
    response = {"elements": element_list}

    # Build dominant element list (public)
    dominant_list = []
    for name in ["Fire", "Water", "Earth", "Air"]:
        stats = dominant_stats[name]
        total = stats["wins"] + stats["losses"]
        win_rate = (stats["wins"] / total * 100) if total > 0 else 50.0
        dominant_list.append({
            "name": name,
            "wins": stats["wins"],
            "losses": stats["losses"],
            "total": total,
            "win_rate": round(win_rate, 1),
        })
    response["dominant"] = dominant_list

    # Admin-only data: splash element and combinations
    if is_admin():
        # Build splash element list (least common element in multi-element decks)
        splash_list = []
        for name in ["Fire", "Water", "Earth", "Air"]:
            stats = splash_stats[name]
            total = stats["wins"] + stats["losses"]
            win_rate = (stats["wins"] / total * 100) if total > 0 else 50.0
            splash_list.append({
                "name": name,
                "wins": stats["wins"],
                "losses": stats["losses"],
                "total": total,
                "win_rate": round(win_rate, 1),
            })
        response["splash"] = splash_list

        # Build combination list (sorted by total games descending)
        combo_list = []
        for combo, stats in combination_stats.items():
            total = stats["wins"] + stats["losses"]
            if total >= 3:  # Only show combos with at least 3 games
                win_rate = (stats["wins"] / total * 100) if total > 0 else 50.0
                combo_list.append({
                    "name": combo,
                    "wins": stats["wins"],
                    "losses": stats["losses"],
                    "total": total,
                    "win_rate": round(win_rate, 1),
                })
        combo_list.sort(key=lambda x: x["total"], reverse=True)
        response["combinations"] = combo_list

    return jsonify(response)


@cards_bp.route("/card/<card_name>")
def get_card_stats(card_name):
    """API endpoint for individual card detail: metadata + match stats.

    Public endpoint — returns card info from card pool JSON and win/loss stats
    from match history. Stats will be null if the card has no recorded matches.
    """
    from urllib.parse import unquote
    card_name = unquote(card_name)

    card_image_lookup = _build_card_image_lookup()

    # Load card metadata from card_catalog DB
    card_meta = {}
    try:
        catalog = CardCatalogRepository()
        c = catalog.get_card(card_name)
        if c:
            sets_json = json.loads(c.get("sets_json") or "[]")
            card_meta = {
                "name": c["name"],
                "element": c.get("elements", None),
                "type": c.get("card_type", None),
                "rarity": c.get("rarity", None),
                "set": sets_json[0].get("name") if sets_json else None,
                "threshold": None,
                "cost": c.get("cost", None),
                "power": c.get("attack", None),
                "defense": c.get("defence", None),
                "text": c.get("rules_text", None),
            }
    except Exception as e:
        logger.warning(f"Could not load card metadata for {card_name}: {e}")

    # Wins/losses come from one tally of every card, built in the background
    # and shared by all workers, instead of parsing every deck per visit.
    try:
        tally = card_match_tally()
    except StatsBuilding:
        return jsonify({"error": "Card stats are still being prepared, try again shortly."}), 503
    wins, losses = (tally or {}).get(card_name, (0, 0))
    card_stats = {"wins": wins, "losses": losses}

    total = card_stats["wins"] + card_stats["losses"]
    image = _find_card_image(card_name, card_image_lookup)

    # Use name from metadata if found (preserves correct casing), else use URL param
    resolved_name = card_meta.get("name", card_name)

    if not card_meta and total == 0:
        return jsonify({"error": f"Card '{card_name}' not found"}), 404

    return jsonify({
        "name": resolved_name,
        "element": card_meta.get("element"),
        "type": card_meta.get("type"),
        "rarity": card_meta.get("rarity"),
        "set": card_meta.get("set"),
        "threshold": card_meta.get("threshold"),
        "cost": card_meta.get("cost"),
        "power": card_meta.get("power"),
        "defense": card_meta.get("defense"),
        "text": card_meta.get("text"),
        "image": image,
        "wins": card_stats["wins"] if total > 0 else None,
        "losses": card_stats["losses"] if total > 0 else None,
        "total_matches": total if total > 0 else None,
        "win_rate": round(card_stats["wins"] / total * 100, 1) if total > 0 else None,
    })


# Every card's ranked-match tally for the card page's Match Stats:
# {card name: [decks that won, decks that lost]}. Same rules as the old
# per-request scan: every reported deck in match_records, the archive and
# season_match_records, each card counted once per deck (spellbook, atlas or
# sideboard). Live data, so it is refreshed every few minutes.
_CARD_TALLY_SECTIONS = ("spellbook", "atlas", "sideboard")
_card_tally_cache = SharedStatsCache("card-match-tally", version=1, ttl=600)


def _build_card_match_tally():
    tally = {}

    def add(deck_str, idx):
        if not deck_str or deck_str in ("", "{}"):
            return
        names = set()
        try:
            deck_data = deck_store.loads(deck_str)
            deck = deck_data[0] if isinstance(deck_data, list) else deck_data
            for sec in _CARD_TALLY_SECTIONS:
                for card in deck.get(sec, []) or []:
                    name = card.get("name")
                    if isinstance(name, str):
                        names.add(name)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            pass  # cards read before the bad entry still count, as before
        for name in names:
            tally.setdefault(name, [0, 0])[idx] += 1

    deck_where = ("(json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{}')"
                  " OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{}')")
    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
    except sqlite3.OperationalError:
        return tally
    try:
        cur = conn.cursor()
        for table in ("match_records", "match_records_archive", "season_match_records"):
            try:
                cur.execute(f"SELECT json_deck_data_winner, json_deck_data_loser FROM {table} WHERE {deck_where}")
                # Streamed: each row holds two full decks (~38 KB).
                for winner, loser in cur:
                    add(winner, 0)
                    add(loser, 1)
            except sqlite3.OperationalError:
                pass
    finally:
        conn.close()
    return tally


def card_match_tally():
    return _card_tally_cache.get(("all",), _build_card_match_tally)


def warm_card_match_tally():
    """Load or build the card tally in the background (called when a worker starts)."""
    _card_tally_cache.warm(("all",), _build_card_match_tally)


@cards_bp.route("/card/<card_name>/popularity")
def get_card_popularity(card_name):
    """API endpoint for card popularity over time.

    Returns daily counts of how many decks played this card.
    """
    if not is_admin():
        return jsonify({"error": "Unauthorized"}), 403

    from urllib.parse import unquote
    from datetime import datetime, timedelta
    from collections import defaultdict

    card_name = unquote(card_name)

    # Check if database exists
    if not MATCH_RECORDS_DB_PATH.exists():
        logger.warning(f"Database not found at {MATCH_RECORDS_DB_PATH}")
        return jsonify({
            "card_name": card_name,
            "timeline": [],
            "total_days": 0,
        })

    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur = conn.cursor()

        all_rows = []
        use_new_columns = True

        # Query current match_records with timestamps
        try:
            cur.execute(f"""
                SELECT json_deck_data_winner, json_deck_data_loser, timestamp
                FROM {live_matches()}
                WHERE (json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{{}}')
                   OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{{}}')
            """)
            all_rows.extend(cur.fetchall())
        except sqlite3.OperationalError as e:
            logger.warning(f"Failed to query new columns format: {e}")
            try:
                cur.execute(f"""
                    SELECT json_deck_data, '', timestamp
                    FROM {live_matches()}
                    WHERE json_deck_data IS NOT NULL AND json_deck_data != '' AND json_deck_data != '{{}}'
                """)
                all_rows.extend(cur.fetchall())
                use_new_columns = False
            except sqlite3.OperationalError as e2:
                logger.error(f"Failed to query match_records: {e2}")
                conn.close()
                return jsonify({
                    "card_name": card_name,
                    "timeline": [],
                    "total_days": 0,
                })

        # Also query match_records_archive for historical data
        if use_new_columns:
            try:
                cur.execute("""
                    SELECT json_deck_data_winner, json_deck_data_loser, timestamp
                    FROM match_records_archive
                    WHERE (json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{}')
                       OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' and json_deck_data_loser != '{}')
                """)
                all_rows.extend(cur.fetchall())
            except sqlite3.OperationalError:
                logger.info("Archive table not found or error querying - continuing without archive data")

        rows = all_rows
        conn.close()
    except sqlite3.OperationalError as e:
        logger.error(f"Database error: {e}")
        return jsonify({
            "card_name": card_name,
            "timeline": [],
            "total_days": 0,
        })
    except Exception as e:
        logger.error(f"Unexpected error in get_card_popularity: {e}")
        return jsonify({
            "card_name": card_name,
            "timeline": [],
            "total_days": 0,
        })

    # Count card appearances by date
    daily_counts = defaultdict(int)
    daily_deck_totals = defaultdict(int)
    sections = ["spellbook", "atlas", "sideboard"]

    def has_deck_data(deck_str):
        return deck_str and deck_str not in ("", "{}")

    def check_card_in_deck(deck_str):
        """Check if card is in deck."""
        if not deck_str or deck_str in ("", "{}"):
            return False
        try:
            deck_data = deck_store.loads(deck_str)
            deck = deck_data[0] if isinstance(deck_data, list) else deck_data
            for sec in sections:
                for card in deck.get(sec, []) or []:
                    name = card.get("name")
                    if name and name == card_name:
                        return True
        except (json.JSONDecodeError, KeyError, IndexError, TypeError):
            pass
        return False

    for row in rows:
        match_date = row[2] if len(row) > 2 else None
        if not match_date:
            continue

        # Parse date (handle various formats)
        try:
            # Try ISO format first
            date_obj = datetime.fromisoformat(match_date.replace('Z', '+00:00'))
        except (ValueError, AttributeError):
            try:
                # Try common formats
                date_obj = datetime.strptime(match_date, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                try:
                    date_obj = datetime.strptime(match_date, "%Y-%m-%d")
                except ValueError:
                    continue

        # Get just the date (no time)
        date_key = date_obj.strftime("%Y-%m-%d")

        # Check both decks if using new columns
        if use_new_columns:
            if has_deck_data(row[0]):
                daily_deck_totals[date_key] += 1
                if check_card_in_deck(row[0]):
                    daily_counts[date_key] += 1
            if has_deck_data(row[1]):
                daily_deck_totals[date_key] += 1
                if check_card_in_deck(row[1]):
                    daily_counts[date_key] += 1
        else:
            if has_deck_data(row[0]):
                daily_deck_totals[date_key] += 1
                if check_card_in_deck(row[0]):
                    daily_counts[date_key] += 1

    # Convert to timeline format (sorted by date)
    timeline = []
    for date_str, count in sorted(daily_counts.items()):
        timeline.append({
            "date": date_str,
            "count": count,
        })

    # Fill in missing dates with 0 counts (for better visualization)
    if timeline:
        start_date = datetime.strptime(timeline[0]["date"], "%Y-%m-%d")
        end_date = datetime.strptime(timeline[-1]["date"], "%Y-%m-%d")

        # Create a complete timeline
        complete_timeline = []
        current_date = start_date
        date_counts = {item["date"]: item["count"] for item in timeline}

        while current_date <= end_date:
            date_str = current_date.strftime("%Y-%m-%d")
            complete_timeline.append({
                "date": date_str,
                "count": date_counts.get(date_str, 0),
            })
            current_date += timedelta(days=1)

        timeline = complete_timeline

    # Build daily totals for normalization
    if timeline:
        daily_totals_list = [daily_deck_totals.get(item["date"], 0) for item in timeline]
    else:
        daily_totals_list = []

    return jsonify({
        "card_name": card_name,
        "timeline": timeline,
        "total_days": len(timeline),
        "daily_totals": daily_totals_list,
    })


@cards_bp.route("/cards/popularity")
def get_all_cards_popularity():
    """API endpoint for all cards' popularity over time.

    Returns daily counts for every card in a single response.
    Supports optional query param: ?source=discord|web (default: discord)
    Admin only.
    """
    if not is_admin():
        return jsonify({"error": "Unauthorized"}), 403

    source_filter = request.args.get("source", "discord")

    from datetime import datetime, timedelta
    from collections import defaultdict

    if not MATCH_RECORDS_DB_PATH.exists():
        return jsonify({"cards": {}})

    # Build source filter clause
    if source_filter == "discord":
        where_clause = "AND (source = 'Discord' OR source IS NULL)"
    elif source_filter == "web":
        where_clause = "AND source != 'Discord' AND source IS NOT NULL"
    else:
        where_clause = ""

    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur = conn.cursor()

        all_rows = []
        use_new_columns = True

        try:
            cur.execute(f"""
                SELECT json_deck_data_winner, json_deck_data_loser, timestamp
                FROM {live_matches()}
                WHERE ((json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{{}}')
                   OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{{}}'))
                {where_clause}
            """)
            all_rows.extend(cur.fetchall())
        except sqlite3.OperationalError:
            try:
                cur.execute(f"""
                    SELECT json_deck_data, '', timestamp
                    FROM {live_matches()}
                    WHERE json_deck_data IS NOT NULL AND json_deck_data != '' AND json_deck_data != '{{}}'
                    {where_clause}
                """)
                all_rows.extend(cur.fetchall())
                use_new_columns = False
            except sqlite3.OperationalError:
                conn.close()
                return jsonify({"cards": {}})

        if use_new_columns:
            try:
                cur.execute(f"""
                    SELECT json_deck_data_winner, json_deck_data_loser, timestamp
                    FROM match_records_archive
                    WHERE ((json_deck_data_winner IS NOT NULL AND json_deck_data_winner != '' AND json_deck_data_winner != '{{}}')
                       OR (json_deck_data_loser IS NOT NULL AND json_deck_data_loser != '' AND json_deck_data_loser != '{{}}'))
                    {where_clause}
                """)
                all_rows.extend(cur.fetchall())
            except sqlite3.OperationalError:
                pass

        conn.close()
    except sqlite3.OperationalError:
        return jsonify({"cards": {}})

    # {card_name: {date_str: count}}
    card_daily_counts = defaultdict(lambda: defaultdict(int))
    # {date_str: total_decks} for normalization
    daily_deck_totals = defaultdict(int)
    sections = ["spellbook", "atlas", "sideboard"]

    def extract_card_names(deck_str):
        """Extract all unique card names from a deck."""
        if not deck_str or deck_str in ("", "{}"):
            return set()
        try:
            deck_data = deck_store.loads(deck_str)
            deck = deck_data[0] if isinstance(deck_data, list) else deck_data
            names = set()
            for sec in sections:
                for card in deck.get(sec, []) or []:
                    name = card.get("name")
                    if name:
                        names.add(name)
            return names
        except (json.JSONDecodeError, KeyError, IndexError, TypeError):
            return set()

    def has_deck_data(deck_str):
        """Check if a deck string contains valid data."""
        return deck_str and deck_str not in ("", "{}")

    for row in all_rows:
        match_date = row[2] if len(row) > 2 else None
        if not match_date:
            continue

        try:
            date_obj = datetime.fromisoformat(match_date.replace('Z', '+00:00'))
        except (ValueError, AttributeError):
            try:
                date_obj = datetime.strptime(match_date, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                try:
                    date_obj = datetime.strptime(match_date, "%Y-%m-%d")
                except ValueError:
                    continue

        date_key = date_obj.strftime("%Y-%m-%d")

        if use_new_columns:
            if has_deck_data(row[0]):
                daily_deck_totals[date_key] += 1
                for name in extract_card_names(row[0]):
                    card_daily_counts[name][date_key] += 1
            if has_deck_data(row[1]):
                daily_deck_totals[date_key] += 1
                for name in extract_card_names(row[1]):
                    card_daily_counts[name][date_key] += 1
        else:
            if has_deck_data(row[0]):
                daily_deck_totals[date_key] += 1
                for name in extract_card_names(row[0]):
                    card_daily_counts[name][date_key] += 1

    # Find global date range
    all_dates = set()
    for counts in card_daily_counts.values():
        all_dates.update(counts.keys())

    if not all_dates:
        return jsonify({"cards": {}})

    sorted_dates = sorted(all_dates)
    start_date = datetime.strptime(sorted_dates[0], "%Y-%m-%d")
    end_date = datetime.strptime(sorted_dates[-1], "%Y-%m-%d")

    complete_dates = []
    current_date = start_date
    while current_date <= end_date:
        complete_dates.append(current_date.strftime("%Y-%m-%d"))
        current_date += timedelta(days=1)

    # Build response per card
    result = {}
    for card_name, daily in card_daily_counts.items():
        timeline = [{"date": d, "count": daily.get(d, 0)} for d in complete_dates]
        result[card_name] = timeline

    # Build daily totals for normalization
    totals = [daily_deck_totals.get(d, 0) for d in complete_dates]

    return jsonify({"cards": result, "dates": complete_dates, "daily_totals": totals})


def _deck_avatar_name(deck_str):
    """Return the avatar name from a JSON deck string (or already-parsed deck), or None."""
    if not deck_str or deck_str in ("", "{}"):
        return None
    try:
        deck_data = deck_store.loads(deck_str) if isinstance(deck_str, str) else deck_str
        deck = deck_data[0] if isinstance(deck_data, list) else deck_data
        avatar = deck.get("avatar") or [{}]
        name = (avatar[0].get("name") or "").strip()
        return name or None
    except (json.JSONDecodeError, KeyError, IndexError, TypeError, AttributeError):
        return None


def _element_pair(element_counts):
    """Top two spellbook elements by copies, alphabetical ("Air / Fire").

    Same rule as the Deck Archetypes page, so an Avatar + pair names the same
    group in both places. Empty string when the deck has no element data.
    """
    order = ("Air", "Earth", "Fire", "Water")
    top = [e for e in sorted(order, key=lambda e: -element_counts.get(e, 0)) if element_counts.get(e, 0) > 0][:2]
    return " / ".join(sorted(top))


def _timeline_event_filter():
    """The request's ?event= filter; non-admins asking for the active event get every event.

    Anything that isn't a real filter value is treated as "all", so made-up
    values can't each start a build and fill the cache.
    """
    event_filter = request.args.get("event", "all")
    if not _EVENT_FILTER_RE.match(event_filter):
        event_filter = "all"
    if event_filter == "current" and not is_admin():
        event_filter = "all"
    return event_filter


def _timeline_decks(event_filter):
    """Yield (day, deck, is_win, match_no) for each Discord deck under an event filter.

    Both decks of one match share a match_no (winner first); rows that only hold
    one deck get a number of their own.

    Rows are read from the database one at a time and each deck's JSON is
    parsed once, so a build never holds the whole match archive in memory.
    Matches with an unparseable timestamp or deck JSON are skipped.
    """
    from datetime import date

    try:
        conn = sqlite3.connect(f"file:{MATCH_RECORDS_DB_PATH}?mode=ro", uri=True)
    except sqlite3.OperationalError as e:
        logger.warning(f"Could not read element timeline: {e}")
        return
    try:
        rows, use_new_columns = _collect_element_rows(
            conn.cursor(), "discord", event_filter, with_timestamp=True, stream=True)

        def parsed(deck_json):
            if not deck_json or deck_json in ("", "{}"):
                return None
            try:
                return deck_store.loads(deck_json)
            except (TypeError, ValueError):
                return None

        for match_no, row in enumerate(rows):
            day = str(row[-1] or "")[:10]
            try:
                date.fromisoformat(day)
            except ValueError:
                continue
            if use_new_columns:
                for deck_json, is_win in ((row[0], True), (row[1], False)):
                    deck = parsed(deck_json)
                    if deck:
                        yield day, deck, is_win, match_no
            else:
                deck = parsed(row[1])
                if deck:
                    yield day, deck, bool(row[0]), match_no
    except sqlite3.OperationalError as e:
        logger.warning(f"Could not read element timeline: {e}")
    finally:
        conn.close()


def _date_range(days):
    """Every ISO day from the earliest to the latest in ``days``."""
    from datetime import date, timedelta
    if not days:
        return []
    first = date.fromisoformat(min(days))
    last = date.fromisoformat(max(days))
    return [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]


def _build_timeline(event_filter):
    """One pass over every deck: daily avatar counts and daily element win/loss counts.

    Element days hold every group, admin-only ones included; the routes strip
    those for other viewers.
    """
    card_elements = _load_card_elements()
    avatars = {}
    avatar_totals = Counter()
    pairs = {}
    element_days = {}

    def bump(group, key, is_win):
        pair = group.setdefault(key, [0, 0])
        pair[0 if is_win else 1] += 1

    matchups = {}
    winner = None  # (match_no, "Avatar|Air / Fire") of the last winning deck

    for day, deck, is_win, match_no in _timeline_decks(event_filter):
        name = _deck_avatar_name(deck)
        elements, counts, dominant, splash, combo = _deck_element_profile(deck, card_elements)
        pair = _element_pair(counts)
        if name:
            avatar_totals[day] += 1
            avatars.setdefault(name, Counter())[day] += 1
            pairs.setdefault(f"{name}|{pair}", Counter())[day] += 1
        # Deck type matchups: winner "Avatar|pair" > loser "Avatar|pair", per day.
        side = f"{name}|{pair}" if name and pair else None
        if is_win:
            winner = (match_no, side)
        elif side and winner and winner[0] == match_no and winner[1]:
            key = f"{winner[1]}>{side}"
            matchups.setdefault(day, Counter())[key] += 1

        if not elements and not combo:
            continue
        entry = element_days.setdefault(day, {"el": {}, "dom": {}})
        for element in elements:
            if element in ("Fire", "Water", "Earth", "Air"):
                bump(entry["el"], element, is_win)
        if dominant:
            bump(entry["dom"], dominant, is_win)
        if splash:
            bump(entry.setdefault("spl", {}), splash, is_win)
        if combo:
            bump(entry.setdefault("combo", {}), combo, is_win)

    return {
        "meta": {
            "dates": _date_range(avatar_totals),
            "avatars": {name: dict(counts) for name, counts in avatars.items()},
            "pairs": {key: dict(counts) for key, counts in pairs.items()},
            "daily_totals": dict(avatar_totals),
            # {day: {"Winner Avatar|pair>Loser Avatar|pair": games}}; totals only
            "matchups": {day: dict(c) for day, c in matchups.items()},
        },
        "elements": {"dates": _date_range(element_days), "days": element_days},
    }


# Parsing every reported deck takes tens of seconds and a lot of memory, so it
# never runs per request. Each event filter's result is built by one worker at a
# time (a lock file), written to a shared cache file, and read from there by
# the other workers. In each worker a stale copy keeps being served while a
# single background thread refreshes it; only the very first visit after a
# restart waits, and concurrent first visits wait on the same build.
_TIMELINE_TTL = 1800  # seconds
_TIMELINE_CACHE_DIR = Path(tempfile.gettempdir()) / "summit-web-cache"
_TIMELINE_MAX_FILTERS = 8  # event filters kept in memory per worker
_TIMELINE_WAIT = 90  # seconds a first visit waits for a build (gunicorn timeout is 120)
_timeline_cache = {}  # event_filter -> (built_at wall time, data)
_timeline_builds = {}  # event_filter -> threading.Event set when its build ends
_timeline_lock = threading.Lock()
_EVENT_FILTER_RE = re.compile(r"^(all|current|\d{1,9}|season_[A-Za-z0-9_-]{1,40})$")


# Bump when the build's output changes, so a deploy never serves an older
# shape from the shared cache files (v2: avatar-meta "matchups").
_TIMELINE_VERSION = 2


def _timeline_file(event_filter):
    return _TIMELINE_CACHE_DIR / f"elements-timeline-v{_TIMELINE_VERSION}-{event_filter}.json"


def _fresh_timeline_file(path):
    """(built_at, data) from a cache file younger than the TTL, else None."""
    try:
        built_at = path.stat().st_mtime
        if time.time() - built_at >= _TIMELINE_TTL:
            return None
        with open(path, "r", encoding="utf-8") as f:
            return built_at, json.load(f)
    except (OSError, ValueError):
        return None


def _load_or_build_timeline(event_filter):
    """Another worker's fresh build if there is one, else build it here."""
    path = _timeline_file(event_filter)
    fresh = _fresh_timeline_file(path)
    if fresh:
        return fresh
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_suffix(".lock"), "w") as lock:
        # Waits while another worker builds the same filter, then uses its result.
        fcntl.flock(lock, fcntl.LOCK_EX)
        fresh = _fresh_timeline_file(path)
        if fresh:
            return fresh
        data = _build_timeline(event_filter)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(tmp, path)
        except OSError as e:
            logger.warning(f"Could not write element timeline cache: {e}")
        return time.time(), data


def _refresh_timeline(event_filter, done):
    try:
        built_at, data = _load_or_build_timeline(event_filter)
        with _timeline_lock:
            _timeline_cache[event_filter] = (built_at, data)
            while len(_timeline_cache) > _TIMELINE_MAX_FILTERS:
                oldest = min((k for k in _timeline_cache if k != "all"),
                             key=lambda k: _timeline_cache[k][0], default=None)
                if oldest is None:
                    break
                del _timeline_cache[oldest]
    except Exception as e:  # keep serving the stale copy
        logger.warning(f"Element timeline rebuild failed for {event_filter}: {e}")
    finally:
        with _timeline_lock:
            _timeline_builds.pop(event_filter, None)
        done.set()


def _start_timeline_build(event_filter):
    """The in-flight build for this filter, starting one if none is running.

    Caller holds _timeline_lock.
    """
    done = _timeline_builds.get(event_filter)
    if done is None:
        done = _timeline_builds[event_filter] = threading.Event()
        threading.Thread(target=_refresh_timeline, args=(event_filter, done),
                         name=f"elements-timeline-{event_filter}", daemon=True).start()
    return done


class TimelineBuilding(Exception):
    pass


def _timeline_data(event_filter):
    with _timeline_lock:
        cached = _timeline_cache.get(event_filter)
        done = None
        if cached is None or time.time() - cached[0] >= _TIMELINE_TTL:
            done = _start_timeline_build(event_filter)
    if cached is not None:
        return cached[1]
    done.wait(_TIMELINE_WAIT)
    with _timeline_lock:
        cached = _timeline_cache.get(event_filter)
    if cached is None:
        raise TimelineBuilding()
    return cached[1]


def warm_timeline_cache():
    """Build the all-events timeline in the background (called when a worker starts)."""
    with _timeline_lock:
        _start_timeline_build("all")


def reset_timeline_cache():
    with _timeline_lock:
        _timeline_cache.clear()
        _timeline_builds.clear()


@cards_bp.errorhandler(TimelineBuilding)
def _timeline_building(_e):
    return jsonify({"error": "Element stats are still being prepared, try again shortly."}), 503


@cards_bp.route("/elements/avatar-meta")
def get_avatar_meta():
    """Daily avatar counts from reported Discord decks, for the Elements page Meta chart.

    Each deck in a match (winner and loser) counts once for its avatar on the
    day the match was reported. Takes the same ?event= filter as /api/elements.

    Returns {"dates": [first..last day], "avatars": {name: {date: count}},
             "pairs": {"Avatar|Air / Fire": {date: count}}, "daily_totals": {date: decks}}.
    A pair is the deck's top two spellbook elements, as on Deck Archetypes;
    it is empty when the deck's cards have no element data.
    """
    return jsonify(_timeline_data(_timeline_event_filter())["meta"])


@cards_bp.route("/elements/timeline")
def get_element_timeline():
    """Daily element win/loss counts, so the Elements page can chart any date window.

    Same decks and ?event= filter as /api/elements. Per day, each group maps a
    key to [wins, losses]:
      el:  every element present in the deck (all sections)
      dom: the deck's dominant spellbook element
      spl: its splash element (admin only)
      combo: its spellbook element combination (admin only)
    """
    admin = is_admin()
    data = _timeline_data(_timeline_event_filter())["elements"]
    days = data["days"]
    if not admin:
        days = {day: {"el": entry["el"], "dom": entry["dom"]} for day, entry in days.items()}
    return jsonify({"dates": data["dates"], "days": days, "is_admin": admin})


@cards_bp.route("/deck-composition")
def get_deck_composition():
    """API endpoint for deck element composition across all decks.

    Includes both current event matches and archived matches for lifetime stats.
    Supports optional query params:
      ?source=discord|web (default: discord)
      ?event=all|current|<event_id> (default: all)
    """
    if not is_admin():
        return jsonify({"error": "Forbidden"}), 403

    source_filter = request.args.get("source", "discord")
    event_filter = request.args.get("event", "all")
    card_elements = _load_card_elements()

    # Only admins can query the active event
    if event_filter == "current" and not is_admin():
        event_filter = "all"

    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur = conn.cursor()

        rows, use_new_columns = _collect_element_rows(cur, source_filter, event_filter)

        conn.close()
    except sqlite3.OperationalError:
        return jsonify({"error": "Database not found"}), 404

    sections = ["spellbook"]

    def get_deck_elements(deck_json):
        elements = set()
        if not deck_json or deck_json in ("", "{}"):
            return elements
        try:
            deck_data = deck_store.loads(deck_json)
            deck = deck_data[0] if isinstance(deck_data, list) else deck_data
            for sec in sections:
                for card in deck.get(sec, []) or []:
                    card_name = (card.get("name") or "").lower()
                    if card_name in card_elements:
                        elements.update(card_elements[card_name])
        except (json.JSONDecodeError, KeyError, IndexError, TypeError):
            pass
        return elements

    element_combo_counter = Counter()
    total_decks = 0

    if use_new_columns:
        for row in rows:
            for deck_json in [row[0], row[1]]:
                if deck_json and deck_json not in ("", "{}"):
                    elements = get_deck_elements(deck_json)
                    if elements:
                        combo = ", ".join(sorted(elements))
                        element_combo_counter[combo] += 1
                        total_decks += 1
    else:
        for row in rows:
            deck_json = row[0]
            if deck_json and deck_json not in ("", "{}"):
                elements = get_deck_elements(deck_json)
                if elements:
                    combo = ", ".join(sorted(elements))
                    element_combo_counter[combo] += 1
                    total_decks += 1

    composition_data = []
    for combo, count in element_combo_counter.most_common():
        percent = (count / total_decks * 100) if total_decks > 0 else 0
        composition_data.append({
            "elements": combo,
            "count": count,
            "percent": round(percent, 1),
        })

    return jsonify({"total_decks": total_decks, "composition": composition_data})


# ---------------------------------------------------------------------------
# Card Played Winrates (from Play Sorcery Online match callbacks)
# ---------------------------------------------------------------------------

_PLAYED_WR_Z = 1.96  # 95% confidence


def _played_wilson_lower(wins, total):
    if total <= 0:
        return 0
    p = wins / total
    z2 = _PLAYED_WR_Z ** 2
    num = p + z2 / (2 * total) - _PLAYED_WR_Z * math.sqrt(
        (p * (1 - p) / total) + (z2 / (4 * total ** 2))
    )
    return max(0, num / (1 + z2 / total))


def _played_card_score(wins, losses):
    total = wins + losses
    if total <= 0:
        return 0
    base = _played_wilson_lower(wins, total) * 100
    volume = 10 * math.log(total)
    return int((base + volume) * 10 + 0.5)


def _get_all_seasons_for_played():
    """Return all seasons from elo.db events + SEASON_FILTERS."""
    seasons = []
    try:
        conn = sqlite3.connect(str(ELO_DB_PATH))
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='events'")
        if cur.fetchone():
            cur.execute(
                "SELECT event_id, event_name, start_date, end_date, is_active FROM events ORDER BY start_date ASC"
            )
            for row in cur.fetchall():
                seasons.append({
                    "id": row[0], "name": row[1],
                    "start_date": row[2], "end_date": row[3],
                    "is_active": bool(row[4]),
                })
        conn.close()
    except sqlite3.OperationalError:
        pass
    db_names = [s["name"].lower() for s in seasons]
    for sf in SEASON_FILTERS:
        if any(sf["name"].lower() in n for n in db_names):
            continue
        seasons.append({
            "id": sf["id"], "name": sf["name"],
            "start_date": sf["start_date"], "end_date": sf["end_date"],
            "is_active": False,
        })
    seasons.sort(key=lambda s: s["start_date"] or "")
    return seasons


@cards_bp.route("/cards/played-winrates/filters")
def get_played_winrate_filters():
    """Return available events for card played winrate filtering.

    Active events are hidden from non-admins (same rule as avatar winrates).
    """
    events = []
    try:
        conn = sqlite3.connect(str(ELO_DB_PATH))
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='events'")
        if cur.fetchone():
            cur.execute(
                "SELECT event_id, event_name, start_date, end_date, is_active FROM events ORDER BY start_date DESC"
            )
            user_admin = is_admin()
            for row in cur.fetchall():
                active = bool(row[4])
                if active and not user_admin:
                    continue
                events.append({
                    "event_id": row[0], "event_name": row[1],
                    "start_date": row[2], "end_date": row[3],
                    "is_active": active,
                })
        conn.close()
    except sqlite3.OperationalError as e:
        logger.warning("Could not query events for played winrate filters: %s", e)

    for sf in SEASON_FILTERS:
        events.append({
            "event_id": sf["id"], "event_name": sf["name"],
            "start_date": sf["start_date"], "end_date": sf["end_date"],
            "is_active": False,
        })

    return jsonify({"events": events})


@cards_bp.route("/cards/played-winrates/season-stats")
def get_played_winrate_season_stats():
    """Return game counts per season that have played-card data."""
    results = []
    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur = conn.cursor()
        # Check table exists
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='sorcery_online_match_callbacks'")
        if not cur.fetchone():
            conn.close()
            return jsonify(results)

        for season in _get_all_seasons_for_played():
            if season["end_date"]:
                cur.execute(
                    f"""SELECT COUNT(*) FROM sorcery_online_match_callbacks c
                       JOIN {live_matches()} m ON c.match_id = m.match_id
                       WHERE c.outcome = 'decided' AND c.played_cards IS NOT NULL
                         AND m.timestamp >= ? AND m.timestamp < ?""",
                    (season["start_date"], season["end_date"]),
                )
            else:
                cur.execute(
                    f"""SELECT COUNT(*) FROM sorcery_online_match_callbacks c
                       JOIN {live_matches()} m ON c.match_id = m.match_id
                       WHERE c.outcome = 'decided' AND c.played_cards IS NOT NULL
                         AND m.timestamp >= ?""",
                    (season["start_date"],),
                )
            total = cur.fetchone()[0]
            results.append({
                "id": season["id"], "name": season["name"],
                "total_games": total, "is_active": season["is_active"],
            })
        conn.close()
    except sqlite3.OperationalError as e:
        logger.warning("Could not query played winrate season stats: %s", e)
    return jsonify(results)


@cards_bp.route("/cards/played-winrates")
def get_played_winrates():
    """Card played winrates from Play Sorcery Online match callback data.

    Returns per-card stats: when a card is played in a game, how often does that
    player win? Supports ?event=all|current|<event_id> filtering.
    Active events are admin-only (same rule as avatar winrates).
    """
    event_filter = request.args.get("event", "all")
    if event_filter == "current" and not is_admin():
        event_filter = "all"

    if not MATCH_RECORDS_DB_PATH.exists():
        return jsonify([])

    # Determine date range
    event_start, event_end = None, None
    if event_filter not in ("all",):
        event_start, event_end = _get_event_date_range(event_filter)

    try:
        conn = sqlite3.connect(str(MATCH_RECORDS_DB_PATH))
        cur = conn.cursor()

        # Check table exists
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='sorcery_online_match_callbacks'")
        if not cur.fetchone():
            conn.close()
            return jsonify([])

        # Build query — use the callback's own winner/loser columns so we
        # pick up both bot-pipeline matches (match_records) and web-pipeline
        # PSO Ranked matches (match_reports_web) without a fragile JOIN.
        where_parts = [
            "c.outcome = 'decided'",
            "c.match_id IS NOT NULL",
            "c.played_cards IS NOT NULL",
        ]
        params = []
        if event_start:
            where_parts.append("c.created_at >= ?")
            params.append(event_start)
        if event_end:
            where_parts.append("c.created_at < ?")
            params.append(event_end)

        query = f"""
            SELECT c.played_cards, c.winner_id, c.loser_id
            FROM sorcery_online_match_callbacks c
            WHERE {' AND '.join(where_parts)}
        """
        cur.execute(query, params)
        rows = cur.fetchall()
        conn.close()
    except sqlite3.OperationalError as e:
        logger.error("Database error in played winrates: %s", e)
        return jsonify([])

    # Tally per-card wins/losses
    card_stats = {}  # card_name -> {"wins": N, "losses": N}
    for played_json, winner_id, loser_id in rows:
        try:
            played = json.loads(played_json)
        except (json.JSONDecodeError, TypeError):
            continue
        winner_id = str(winner_id) if winner_id else None
        loser_id = str(loser_id) if loser_id else None
        for discord_id, cards in played.items():
            is_winner = discord_id == winner_id
            is_loser = discord_id == loser_id
            if not is_winner and not is_loser:
                continue
            for card_name in cards:
                if not card_name:
                    continue
                if card_name not in card_stats:
                    card_stats[card_name] = {"wins": 0, "losses": 0}
                if is_winner:
                    card_stats[card_name]["wins"] += 1
                else:
                    card_stats[card_name]["losses"] += 1

    # Build response with images
    image_lookup = _build_card_image_lookup()
    card_elements = _load_card_elements()
    result = []
    for name, stats in card_stats.items():
        total = stats["wins"] + stats["losses"]
        if total < 1:
            continue
        win_rate = round(stats["wins"] / total * 100, 1)
        img_file = _find_card_image(name, image_lookup)
        element = card_elements.get(name.lower())
        result.append({
            "name": name,
            "wins": stats["wins"],
            "losses": stats["losses"],
            "total": total,
            "win_rate": win_rate,
            "played_score": _played_card_score(stats["wins"], stats["losses"]),
            "image_url": f"/card-images/{img_file}" if img_file else None,
            "element": element,
        })

    result.sort(key=lambda x: x["total"], reverse=True)
    return jsonify(result)
