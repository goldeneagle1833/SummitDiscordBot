"""scripts/lifetime_avatar_coverage.py counts archived Ranked games with both Avatars readable."""

import importlib.util
import json
import sqlite3
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "lifetime_avatar_coverage.py"


def _deck(avatar):
    return json.dumps({"avatar": [{"name": avatar, "type": "Avatar"}]})


def test_counts_per_season(tmp_path, monkeypatch, capsys):
    match_db, elo_db = tmp_path / "m.db", tmp_path / "e.db"
    e = sqlite3.connect(elo_db)
    e.execute("CREATE TABLE events (event_id INTEGER, event_name TEXT)")
    e.execute("INSERT INTO events VALUES (7, 'Season 7')")
    e.commit()
    e.close()
    m = sqlite3.connect(match_db)
    m.execute("CREATE TABLE match_records_archive (event_id INTEGER, match_type TEXT, json_deck_data TEXT, "
              "json_deck_data_winner TEXT, json_deck_data_loser TEXT)")
    m.executemany("INSERT INTO match_records_archive VALUES (?, ?, ?, ?, ?)", [
        (7, "ranked", None, _deck("Witch"), _deck("Seer")),       # both
        (7, None, _deck("Witch"), None, None),                    # winner only (old column)
        (7, "ranked", None, None, None),                          # neither
        (7, "casual", None, _deck("Witch"), _deck("Seer")),       # not Ranked: skipped
    ])
    m.commit()
    m.close()

    import webapp_config
    monkeypatch.setattr(webapp_config, "MATCH_RECORDS_DB_PATH", match_db)
    monkeypatch.setattr(webapp_config, "ELO_DB_PATH", elo_db)
    spec = importlib.util.spec_from_file_location("coverage_script", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.main()
    out = capsys.readouterr().out
    line = next(l for l in out.splitlines() if l.startswith("Season 7"))
    assert line.split()[2:6] == ["3", "1", "1", "1"]
    # nothing written
    assert sqlite3.connect(match_db).execute("SELECT COUNT(*) FROM match_records_archive").fetchone()[0] == 4
