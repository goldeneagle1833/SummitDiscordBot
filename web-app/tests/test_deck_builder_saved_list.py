"""Saved deck list: Avatar name + spellbook / atlas / collection counts (profile My decks)."""

import sqlite3

from repositories.deck_builder_repo import DeckBuilderRepository

SCHEMA = """
CREATE TABLE saved_decks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    name TEXT NOT NULL,
    source_url TEXT,
    avatar_json TEXT,
    mainboard_json TEXT NOT NULL,
    sideboard_json TEXT NOT NULL DEFAULT '[]',
    card_tags_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
)
"""


def _repo(tmp_path):
    db = tmp_path / "deck_builder.db"
    conn = sqlite3.connect(db)
    conn.execute(SCHEMA)
    conn.commit()
    conn.close()
    return DeckBuilderRepository(db)


def test_list_has_avatar_and_counts(tmp_path):
    repo = _repo(tmp_path)
    repo.save_deck(
        "42", "Zoo",
        mainboard=[
            {"name": "Kettletop Leprechaun", "type": "Minion", "quantity": 4},
            {"name": "Spring River", "type": "Site", "qty": 3},
        ],
        sideboard=[{"name": "Wild Boars", "type": "Minion", "quantity": 2}],
        card_tags={},
        avatar={"name": "Elementalist"},
    )
    repo.save_deck("99", "Not mine", mainboard=[{"name": "X", "quantity": 1}], sideboard=[], card_tags={})

    rows = repo.list_decks("42")
    assert len(rows) == 1
    row = rows[0]
    assert row["name"] == "Zoo"
    assert row["avatar"] == "Elementalist"
    assert (row["spellbook_count"], row["atlas_count"], row["collection_count"]) == (4, 3, 2)
    assert "mainboard_json" not in row and "avatar_json" not in row


def test_list_handles_missing_avatar(tmp_path):
    repo = _repo(tmp_path)
    repo.save_deck("42", "Bare", mainboard=[{"name": "A", "type": "Magic"}], sideboard=[], card_tags={})
    row = repo.list_decks("42", search="Ba")[0]
    assert row["avatar"] is None
    assert row["spellbook_count"] == 1
