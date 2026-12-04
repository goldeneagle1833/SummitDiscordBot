"""Admin decay pause API (profile Admin Controls > Pause Decay)."""

import datetime
import sqlite3

import pytest

from services import decay_pause
from services import glicko2_season as g2


def test_pause_end_parsing():
    now = datetime.datetime(2026, 12, 4, 13, 0)
    assert decay_pause.pause_end(None, None, now) is None
    assert decay_pause.pause_end(3, None, now) == "2026-12-07T13:00:00"
    assert decay_pause.pause_end(None, "2026-12-08", now) == "2026-12-08T23:59:59"
    for days, until in ((0, None), (400, None), ("x", None), (None, "2026-12-01"), (None, "soon")):
        with pytest.raises(decay_pause.PauseError):
            decay_pause.pause_end(days, until, now)


def test_pause_status_and_lift(tmp_path):
    db = tmp_path / "elo.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE overall_standings (user_id INTEGER PRIMARY KEY, user_display_name TEXT)")
    conn.execute("CREATE TABLE event_avatar_standings (event_id INTEGER, user_id INTEGER, avatar TEXT, "
                 "decay_warned_for TEXT)")
    conn.execute("INSERT INTO overall_standings VALUES (555, 'Zachattack')")
    conn.execute("INSERT INTO event_avatar_standings VALUES (1, 555, 'Archimago', 'x#10d')")
    conn.commit()
    conn.close()

    assert decay_pause.status("555", db_path=db) == {"pause": None, "paused": []}
    p = decay_pause.pause("555", "Bruce", days=4, reason="At Siege", db_path=db)
    assert p["reason"] == "At Siege" and p["ends_at"]
    st = decay_pause.status("555", db_path=db)
    assert st["pause"]["pause_id"] == p["pause_id"]
    assert [(x["user_id"], x["name"]) for x in st["paused"]] == [("555", "Zachattack")]
    assert "555" in decay_pause.pause_windows(db)

    conn = sqlite3.connect(db)
    assert conn.execute("SELECT decay_warned_for FROM event_avatar_standings").fetchone()[0] is None
    conn.close()

    assert decay_pause.lift("555", db_path=db) is True
    assert decay_pause.status("555", db_path=db)["pause"] is None
    assert decay_pause.lift("555", db_path=db) is False


def test_windows_missing_table(tmp_path):
    assert decay_pause.pause_windows(tmp_path / "none.db") == {}


def test_status_shows_paused_on_entries():
    s = g2.decay_status(1700, 12, "2026-11-20T12:00:00", 0, "2026-12-01T12:00:00",
                        paused=[("2026-11-30T12:00:00", None)])
    assert s["decay_paused"] is True and s["decay_in_days"] is None
