"""Archived Limited seasons keep each run's card list, and old archives can get theirs back."""

import asyncio
import json
import sqlite3
from unittest.mock import AsyncMock, MagicMock, patch

from cogs.lfg.cog import LFGCog
from repositories.limited_repo import (
    archive_limited_arena_runs,
    archive_limited_matches,
    archived_runs_missing_decks,
    copy_archived_run_decks_to_games,
    create_arena_run,
    create_limited_archive_tables,
    insert_limited_match_record,
)

DECK_A = json.dumps({"avatar": [{"name": "Spellslinger"}], "spellbook": [{"name": "Fireball"}]})
DECK_B = json.dumps({"avatar": [{"name": "Sorcerer"}], "spellbook": [{"name": "Sling Pixies"}]})


def _game(w_run, l_run, w_deck="{}", l_deck="{}"):
    return insert_limited_match_record(
        1, 10, "A", 20, "B", True, "A", 25, None, None, None,
        w_deck, l_deck, 16, -16, "y", "n", w_run, l_run)


def _archived_games():
    conn = sqlite3.connect("match_records.db")
    rows = conn.execute(
        "SELECT json_deck_data_winner, json_deck_data_loser FROM limited_match_records_archive"
    ).fetchall()
    conn.close()
    return rows


def test_archive_keeps_run_decks_and_copies_them_onto_games():
    run_a = create_arena_run(10, "A", "https://curiosa.io/decks/a", DECK_A)
    run_b = create_arena_run(20, "B", "https://curiosa.io/decks/b", DECK_B)
    _game(run_a, run_b)
    archive_limited_matches(1, "2026-12-31T19:00:00")
    archive_limited_arena_runs(1, "2026-12-31T19:00:00")

    assert _archived_games() == [(DECK_A, DECK_B)]
    conn = sqlite3.connect("match_records.db")
    decks = conn.execute("SELECT json_deck_data FROM limited_arena_runs_archive ORDER BY original_run_id").fetchall()
    conn.close()
    assert decks == [(DECK_A,), (DECK_B,)]


def test_a_deck_saved_on_the_game_wins_over_the_run():
    run_a = create_arena_run(10, "A", "u", DECK_A)
    run_b = create_arena_run(20, "B", "u", DECK_B)
    own = json.dumps({"avatar": [{"name": "Geomancer"}]})
    _game(run_a, run_b, w_deck=own)
    archive_limited_matches(1, "now")
    assert _archived_games() == [(own, DECK_B)]


def test_old_archive_table_gets_the_card_list_column():
    conn = sqlite3.connect("match_records.db")
    conn.execute("""CREATE TABLE limited_arena_runs_archive (
        archive_id INTEGER PRIMARY KEY AUTOINCREMENT, event_id INTEGER NOT NULL,
        original_run_id INTEGER, user_id INTEGER, user_display_name TEXT, deck_url TEXT,
        wins INTEGER, losses INTEGER, starting_elo INTEGER, status TEXT,
        created_at TEXT, completed_at TEXT, archived_at TEXT)""")
    conn.commit()
    conn.close()
    create_limited_archive_tables()
    conn = sqlite3.connect("match_records.db")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(limited_arena_runs_archive)")}
    conn.close()
    assert "json_deck_data" in cols


def _old_style_archive():
    """A season archived the old way: runs without card lists, games with '{}'."""
    run_a = create_arena_run(10, "A", "https://curiosa.io/decks/a", DECK_A)
    run_b = create_arena_run(20, "B", "https://curiosa.io/decks/b", DECK_B)
    _game(run_a, run_b)
    conn = sqlite3.connect("match_records.db")
    conn.execute("UPDATE limited_arena_runs SET json_deck_data = '{}'")
    conn.commit()
    conn.close()
    archive_limited_matches(7, "now")
    archive_limited_arena_runs(7, "now")


def test_restore_fills_runs_then_games():
    _old_style_archive()
    assert _archived_games() == [("{}", "{}")]
    assert len(archived_runs_missing_decks()) == 2

    ctx = MagicMock()
    ctx.send = AsyncMock()
    cog = LFGCog.__new__(LFGCog)
    links = {"https://curiosa.io/decks/a": DECK_A, "https://curiosa.io/decks/b": "{}"}
    with patch("utils.deck_checker.scrape_Curosa", side_effect=lambda url, name: links[url]), \
         patch("cogs.lfg.cog.time.sleep"):
        asyncio.run(LFGCog.restore_limited_decks.callback(cog, ctx))

    assert _archived_games() == [(DECK_A, "{}")]
    embed = ctx.send.call_args.kwargs["embed"]
    assert "Card lists found: **1**" in embed.description
    assert "Links that no longer load: **1**" in embed.description
    assert "Archived game decks filled in: **1**" in embed.description
    # Running again only retries the link that failed
    assert [url for _, url in archived_runs_missing_decks()] == ["https://curiosa.io/decks/b"]


def test_copy_only_matches_runs_from_the_same_season():
    _old_style_archive()
    conn = sqlite3.connect("match_records.db")
    # Same run id in another season must not be used
    conn.execute("""INSERT INTO limited_arena_runs_archive (event_id, original_run_id, json_deck_data)
                    VALUES (99, 1, ?)""", (DECK_B,))
    conn.commit()
    conn.close()
    assert copy_archived_run_decks_to_games() == 0
    assert _archived_games() == [("{}", "{}")]
