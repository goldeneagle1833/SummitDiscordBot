"""PSO can send the set or cube a Limited game was drafted from; it's saved with the report."""

import os
import sqlite3
import sys
from unittest.mock import MagicMock

sys.modules.setdefault("config", MagicMock(GUILD_ID=1))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import matchmaking_api, summit_result_reporting  # noqa: E402


def test_result_fields_read_the_format():
    base = {"queue_type": "limited", "winner_id": "1", "loser_id": "2"}
    assert matchmaking_api._result_fields({**base, "format": "  Frogimago's   Cube "})["limited_format"] == "Frogimago's Cube"
    assert matchmaking_api._result_fields({**base, "limitedFormat": "Gothic"})["limited_format"] == "Gothic"
    assert matchmaking_api._result_fields(base)["limited_format"] is None
    assert matchmaking_api._result_fields({**base, "format": {"x": 1}})["limited_format"] is None


def test_callback_saves_the_format(tmp_path, monkeypatch):
    db = tmp_path / "match_records.db"
    monkeypatch.setattr(summit_result_reporting, "MATCH_RECORDS_DB", str(db))
    summit_result_reporting._save_callback(1, 9, "limited", "decided", 1, 1, 2, 5, {"1": ["Accusation"]}, None,
                                           "Gothic")
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT queue_type, format FROM sorcery_online_match_callbacks").fetchone() == ("limited", "Gothic")
    conn.close()


def test_old_callback_table_gets_the_format_column(tmp_path, monkeypatch):
    db = tmp_path / "match_records.db"
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE sorcery_online_match_callbacks (id INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id INTEGER NOT NULL, pairing_id INTEGER NOT NULL, queue_type TEXT NOT NULL, outcome TEXT NOT NULL,
        reporter_id INTEGER, winner_id INTEGER, loser_id INTEGER, match_id INTEGER, played_cards TEXT,
        raw_players TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
    conn.execute("INSERT INTO sorcery_online_match_callbacks (guild_id, pairing_id, queue_type, outcome) "
                 "VALUES (1, 1, 'ranked', 'decided')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(summit_result_reporting, "MATCH_RECORDS_DB", str(db))
    summit_result_reporting._save_callback(1, 2, "limited", "decided", 1, 1, 2, 6, None, None, "Gothic")
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT COUNT(*), COUNT(format) FROM sorcery_online_match_callbacks").fetchone() == (2, 1)
    conn.close()
