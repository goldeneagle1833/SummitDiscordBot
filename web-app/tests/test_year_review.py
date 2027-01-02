"""Year in Review: one player's yearly recap, built from saved tables and kept."""

import json
import sqlite3
from datetime import datetime, timezone

import pytest

from repositories.matches import MatchRepository
from services import year_review
from services.glicko2_season import create_season_match_table

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)

# The columns the bot adds to match_records (and its archive) on startup
BOT_COLUMNS = (
    "voice INTEGER NOT NULL DEFAULT 0", "pairing_id INTEGER", "replay_url TEXT",
    "winner_avatar TEXT", "loser_avatar TEXT",
    "winner_avatar_elo_change INTEGER", "loser_avatar_elo_change INTEGER",
    "winner_avatar_elo_after INTEGER", "loser_avatar_elo_after INTEGER", "event_k INTEGER",
)


def _deck(avatar, *cards):
    return json.dumps({
        "avatar": [{"name": avatar, "type": "Avatar"}],
        "spellbook": [{"name": c, "elements": el} for c, el in cards],
    })


ME_DECK = _deck("Sparkmage", ("Lightning Bolt", "Air"), ("Wildfire", "Fire"))
OPP_DECK = _deck("Geomancer", ("Secret Opponent Card", "Earth"))


@pytest.fixture
def tables(app, match_db, elo_db):
    """Live (Season 9) table, legacy table and archive, laid out like production."""
    conn = sqlite3.connect(str(match_db))
    conn.execute(MatchRepository._ARCHIVE_SCHEMA)
    for table, cols in (("match_records", BOT_COLUMNS), ("match_records_archive", BOT_COLUMNS[:1] + BOT_COLUMNS[3:])):
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        for col in cols:
            if col.split()[0] not in have:  # app startup may have added it already
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col}")
    create_season_match_table(conn)
    conn.commit()
    conn.close()
    e = sqlite3.connect(str(elo_db))
    e.execute("INSERT INTO events (event_id, event_name, start_date, end_date) VALUES"
              " (8, 'Gothic Season 8', '2026-09-01', '2026-11-12'),"
              " (9, 'Gothic Season 9', '2026-11-13', NULL)")
    e.execute("INSERT INTO event_standings_archive (user_id, event_id, final_rank, final_event_elo)"
              " VALUES ('100', 8, 4, 1710)")
    e.commit()
    e.close()
    year_review._community_cache.clear()
    return match_db


def _add(db, table, ts, winner, loser, *, match_type="ranked", w_deck=None, l_deck=None,
         w_name=None, l_name=None, match_time=30, voice=0, w_after=None, l_after=None,
         w_games=None, l_games=None, winner_first="y"):
    conn = sqlite3.connect(str(db))
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    row = {
        "winner_id": winner, "losser_id": loser, "timestamp": ts, "match_type": match_type,
        "winner_display_name": w_name or f"P{winner}", "losser_display_name": l_name or f"P{loser}",
        "json_deck_data_winner": w_deck or "", "json_deck_data_loser": l_deck or "",
        "match_time": match_time, "voice": voice,
        "winner_avatar_elo_after": w_after, "loser_avatar_elo_after": l_after,
        "winner_avatar_games": w_games, "loser_avatar_games": l_games,
        "winner_went_first": winner_first, "loser_went_first": "n" if winner_first == "y" else "y",
    }
    if table == "match_records_archive":
        row["event_id"] = 8
    row = {k: v for k, v in row.items() if k in cols}
    conn.execute(
        f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values())
    )
    conn.commit()
    conn.close()


def _win(db, table, ts, opp, **kw):
    _add(db, table, ts, "100", opp, w_deck=ME_DECK, l_deck=OPP_DECK, w_name="Bruce", **kw)


def _loss(db, table, ts, opp, **kw):
    _add(db, table, ts, opp, "100", w_deck=OPP_DECK, l_deck=ME_DECK, l_name="Bruce", **kw)


def test_counts_only_this_players_games_in_the_year_across_every_table(tables):
    _win(tables, "match_records_archive", "2026-10-01 10:00:00", "200")
    _win(tables, "season_match_records", "2026-11-20 10:00:00", "200")
    _loss(tables, "season_match_records", "2026-11-21 10:00:00", "300", match_type="unranked")
    _win(tables, "season_match_records", "2025-12-31 23:00:00", "200")  # last year
    _add(tables, "season_match_records", "2026-11-22 10:00:00", "200", "300")  # not this player

    review = year_review.build_year_review("100", 2026, now=NOW)

    assert review["totals"]["games"] == 3
    assert (review["totals"]["wins"], review["totals"]["losses"]) == (2, 1)
    assert review["ranked"]["games"] == 2
    assert review["player"]["name"] == "Bruce"
    assert {t["label"] for t in review["totals"]["by_type"]} == {"Ranked", "Competitive Unranked"}
    assert review["totals"]["minutes_played"] == 90
    assert review["complete"] is False


def test_avatars_elements_streak_and_opponent_avatars(tables):
    for i in range(5):
        _win(tables, "season_match_records", f"2026-11-1{i} 10:00:00", "200")
    for i in range(3):
        _loss(tables, "season_match_records", f"2026-11-2{i} 10:00:00", "300")
    _win(tables, "season_match_records", "2026-11-25 10:00:00", "300")

    review = year_review.build_year_review("100", 2026, now=NOW)

    assert review["avatars"][0]["name"] == "Sparkmage"
    assert review["avatars"][0]["games"] == 9
    assert {e["name"] for e in review["elements"]} == {"Air", "Fire"}
    assert review["streaks"]["best_win"] == 5
    assert review["opponents"]["unique"] == 2
    assert review["opponents"] == {"unique": 2}  # no opponent is named
    assert review["opponent_avatars"]["most_seen"]["name"] == "Geomancer"
    assert review["calendar"]["months"][10]["games"] == 9
    assert review["calendar"]["busiest_month"]["month"] == 11


def test_never_holds_a_deck_list(tables):
    _win(tables, "season_match_records", "2026-11-20 10:00:00", "200")
    _loss(tables, "season_match_records", "2026-11-21 10:00:00", "200")
    text = json.dumps(year_review.build_year_review("100", 2026, now=NOW))
    assert "Secret Opponent Card" not in text
    assert "Lightning Bolt" not in text  # own deck list stays out too (card counts come from PSO data)


def test_peak_rating_skips_provisional_games(tables):
    _win(tables, "season_match_records", "2026-11-20 10:00:00", "200", w_after=1900, w_games=3)
    _win(tables, "season_match_records", "2026-11-21 10:00:00", "200", w_after=1640, w_games=9)
    review = year_review.build_year_review("100", 2026, now=NOW)
    assert review["peak_rating"]["rating"] == 1640
    assert review["peak_rating"]["season"] == "Gothic Season 9"


def test_seasons_and_final_rank(tables):
    _win(tables, "match_records_archive", "2026-10-01 10:00:00", "200")
    _win(tables, "season_match_records", "2026-11-20 10:00:00", "200")
    review = year_review.build_year_review("100", 2026, now=NOW)
    assert [s["name"] for s in review["seasons"]] == ["Gothic Season 8", "Gothic Season 9"]
    assert review["season_finishes"] == [{"season": "Gothic Season 8", "rank": 4, "rating": 1710}]


def test_going_first_and_community_share(tables):
    _win(tables, "season_match_records", "2026-11-20 10:00:00", "200", winner_first="y")
    _loss(tables, "season_match_records", "2026-11-21 10:00:00", "200", winner_first="y")
    _add(tables, "season_match_records", "2026-11-22 10:00:00", "300", "400")
    review = year_review.build_year_review("100", 2026, now=NOW)
    assert review["going_first"]["games"] == 1 and review["going_first"]["wins"] == 1
    assert review["going_second"]["games"] == 1 and review["going_second"]["wins"] == 0
    # 100 and 200 have 2 games; 300 and 400 have 1: more than half the players
    assert review["more_games_than_pct"] == 50


class _Clock:
    """Stands in for the time module in services.year_review, reading ``now``."""

    def __init__(self, now):
        self.now = now

    def time(self):
        return self.now.timestamp()


def _pin_clock(monkeypatch, now):
    clock = _Clock(now)
    monkeypatch.setattr(year_review, "time", clock)
    return clock


def test_review_is_saved_and_reused(tables, monkeypatch):
    _win(tables, "season_match_records", "2026-11-20 10:00:00", "200")
    calls = []
    real = year_review.build_year_review
    monkeypatch.setattr(year_review, "build_year_review", lambda *a, **k: calls.append(1) or real(*a, **k))
    # Build times come from the clock; on the real clock after 2026 settled
    # (Jan 2, 2027) every 2026 copy counts as final and is never rebuilt
    _pin_clock(monkeypatch, NOW)

    first = year_review.get_year_review("100", 2026, now=NOW)
    again = year_review.get_year_review("100", 2026, now=NOW)
    assert len(calls) == 1
    assert again == first

    # Stale current-year copy is rebuilt
    conn = sqlite3.connect(str(year_review._store_path()))
    conn.execute("UPDATE year_reviews SET built_at = built_at - ?", (year_review.REFRESH_SECONDS + 5,))
    conn.commit()
    conn.close()
    year_review.get_year_review("100", 2026, now=NOW)
    assert len(calls) == 2


def test_past_year_is_kept_once_built_after_it_ended(tables, monkeypatch):
    _win(tables, "season_match_records", "2025-06-01 10:00:00", "200")
    calls = []
    real = year_review.build_year_review
    monkeypatch.setattr(year_review, "build_year_review", lambda *a, **k: calls.append(1) or real(*a, **k))
    year_review.get_year_review("100", 2025, now=NOW)
    conn = sqlite3.connect(str(year_review._store_path()))
    conn.execute("UPDATE year_reviews SET built_at = built_at - 30 * 86400")
    conn.commit()
    conn.close()
    review = year_review.get_year_review("100", 2025, now=NOW)
    assert len(calls) == 1
    assert review["complete"] is True


def test_just_ended_year_is_reused_on_new_years_day(tables, monkeypatch):
    """Jan 1: the year isn't settled yet, but a copy is reused like a current-year one.

    It used to count as stale on every visit all of Jan 1, so each visit
    rebuilt the whole review.
    """
    _win(tables, "season_match_records", "2026-11-20 10:00:00", "200")
    calls = []
    real = year_review.build_year_review
    monkeypatch.setattr(year_review, "build_year_review", lambda *a, **k: calls.append(1) or real(*a, **k))
    # The saved copy's build time comes from the clock, so pin it to the day
    # being tested (the real clock made this pass only before Jan 2, 2027).
    clock = _pin_clock(monkeypatch, datetime(2027, 1, 1, 15, 0, tzinfo=timezone.utc))
    year_review.get_year_review("100", 2026, now=clock.now)
    year_review.get_year_review("100", 2026, now=clock.now)
    assert len(calls) == 1

    # Once the year settles (Jan 2), a copy built before then is rebuilt once
    clock.now = datetime(2027, 1, 2, 9, 0, tzinfo=timezone.utc)
    year_review.get_year_review("100", 2026, now=clock.now)
    assert len(calls) == 2


def test_fresh_rules(monkeypatch):
    jan1 = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
    jan3 = datetime(2027, 1, 3, tzinfo=timezone.utc)
    settled = datetime(2027, 1, 2, tzinfo=timezone.utc).timestamp()
    _pin_clock(monkeypatch, jan1)
    recent = jan1.timestamp() - 60
    old = jan1.timestamp() - year_review.REFRESH_SECONDS - 60
    assert year_review._fresh(recent, 2026, jan1) is True
    assert year_review._fresh(old, 2026, jan1) is False
    assert year_review._fresh(settled + 1, 2026, jan3) is True
    assert year_review._fresh(settled - 1, 2026, jan3) is False


def test_available_years(tables):
    _win(tables, "season_match_records", "2025-06-01 10:00:00", "200")
    assert year_review.available_years("100", now=NOW) == [2026, 2025]
    assert year_review.available_years("999", now=NOW) == [2026]


# ── Endpoint ──────────────────────────────────────────────────────────


def _login(client, user_id):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["username"] = "Bruce"


def test_endpoint_needs_login(client, tables, clock):
    assert client.get("/api/me/year-review").status_code == 401


def test_api_key_alone_gets_nothing(client, tables):
    resp = client.get("/api/me/year-review", headers={"X-API-Key": "test-api-key-123"})
    assert resp.status_code == 401


@pytest.fixture
def clock(monkeypatch):
    """Pin the route's clock: set clock.now to move it."""
    import routes.api.year_review as routes

    class Clock:
        now = NOW

    monkeypatch.setattr(routes, "_now", lambda: Clock.now)
    return Clock


def test_endpoint_returns_the_logged_in_players_own_review(client, tables, clock):
    _win(tables, "season_match_records", "2026-03-01 10:00:00", "200")
    _login(client, "100")
    resp = client.get("/api/me/year-review")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["review"]["player"]["id"] == "100"
    assert body["review"]["year"] == 2026
    assert body["review"]["totals"]["games"] == 1
    assert body["years"] == [2026]
    assert "no-store" in resp.headers["Cache-Control"]


def test_endpoint_refuses_other_years(client, tables, clock):
    _win(tables, "season_match_records", "2025-03-01 10:00:00", "200")
    _login(client, "100")
    assert client.get("/api/me/year-review?year=2025").status_code == 400  # only this year's review
    assert client.get("/api/me/year-review?year=abc").status_code == 400


def test_review_year_window():
    def at(m, d=15):
        return datetime(2027, m, d, tzinfo=timezone.utc)
    assert year_review.review_year(datetime(2026, 12, 1, tzinfo=timezone.utc)) == 2026
    assert year_review.review_year(at(1, 31)) == 2026  # January looks back at the year just ended
    assert all(year_review.review_year(at(m)) is None for m in range(2, 12))


def test_january_shows_last_year_and_february_closes(client, tables, clock):
    _win(tables, "season_match_records", "2026-03-01 10:00:00", "200")
    _login(client, "100")
    clock.now = datetime(2027, 1, 20, tzinfo=timezone.utc)
    body = client.get("/api/me/year-review").get_json()
    assert body["review"]["year"] == 2026 and body["review"]["complete"] is True
    clock.now = datetime(2027, 2, 1, tzinfo=timezone.utc)
    resp = client.get("/api/me/year-review")
    assert resp.status_code == 404
    assert resp.get_json()["error"] == "closed"


def test_admins_can_open_it_any_time(client, tables, clock):
    clock.now = datetime(2027, 6, 1, tzinfo=timezone.utc)
    _login(client, "admin_user_1")
    assert client.get("/api/me/year-review?year=2027").status_code == 200


def test_profile_notice_status_and_dismiss(client, tables, clock):
    _login(client, "100")
    assert client.get("/api/me/year-review/status").get_json() == {"live": True, "year": 2026, "dismissed": False}
    assert client.post("/api/me/year-review/dismiss").status_code == 200
    assert client.get("/api/me/year-review/status").get_json()["dismissed"] is True
    # Another player still sees theirs
    _login(client, "200")
    assert client.get("/api/me/year-review/status").get_json()["dismissed"] is False
    # Closed months: no notice
    clock.now = datetime(2027, 3, 1, tzinfo=timezone.utc)
    assert client.get("/api/me/year-review/status").get_json()["live"] is False


def test_notice_needs_login(client, tables):
    assert client.get("/api/me/year-review/status").status_code == 401
    assert client.post("/api/me/year-review/dismiss").status_code == 401


def test_year_review_view_kind_counts_by_year(client, tables):
    year = datetime.now(timezone.utc).year
    assert client.post("/api/views/year_review", json={"id": str(year)}).get_json()["views"] >= 0
    assert client.post("/api/views/year_review", json={"id": "1999"}).get_json() == {"views": 0}


# ── Pet card ──────────────────────────────────────────────────────────


def _callback(db, created_at, winner, loser, cards_by_player):
    conn = sqlite3.connect(str(db))
    conn.execute(
        """CREATE TABLE IF NOT EXISTS sorcery_online_match_callbacks (
               id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL,
               pairing_id INTEGER NOT NULL, queue_type TEXT NOT NULL, outcome TEXT NOT NULL,
               reporter_id INTEGER, winner_id INTEGER, loser_id INTEGER, match_id TEXT,
               played_cards TEXT, raw_players TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"""
    )
    conn.execute(
        "INSERT INTO sorcery_online_match_callbacks (guild_id, pairing_id, queue_type, outcome, winner_id,"
        " loser_id, played_cards, created_at) VALUES (0, 1, 'ranked', 'decided', ?, ?, ?, ?)",
        (winner, loser, json.dumps(cards_by_player), created_at),
    )
    conn.commit()
    conn.close()


def test_pet_card_is_the_card_played_far_more_than_everyone_else(tables):
    # Player 100 plays Blink every game and Lightning Bolt every game.
    # Everyone else plays Lightning Bolt all the time but Blink almost never.
    for i in range(6):
        _callback(tables, f"2026-11-1{i} 10:00:00", 100, 200,
                  {"100": ["Blink", "Lightning Bolt"], "200": ["Lightning Bolt"]})
    for i in range(6):
        _callback(tables, f"2026-11-2{i} 10:00:00", 300, 400,
                  {"300": ["Lightning Bolt"], "400": ["Lightning Bolt", "Blink" if i == 0 else "Pudge"]})
    _win(tables, "season_match_records", "2026-11-20 10:00:00", "200")

    review = year_review.build_year_review("100", 2026, now=NOW)

    pet = review["cards"]["pet"]
    assert pet["name"] == "Blink"
    assert pet["my_rate"] == 100.0
    assert pet["others_rate"] == round(1 / 18 * 100, 1)
    assert pet["times_more"] == 18.0


def test_no_pet_card_when_nothing_stands_out():
    community = {"games": 100, "cards": {"Lightning Bolt": 90, "Blink": 50}}
    cards = [{"name": "Lightning Bolt", "games": 9, "win_rate": 50.0},
             {"name": "Blink", "games": 6, "win_rate": 50.0}]
    assert year_review.pet_card(cards, 10, community) is None


def test_pet_card_needs_enough_games():
    community = {"games": 1000, "cards": {"Rare Card": 3}}
    # 3 of 40 games: under 10% of their games, so not a pet card
    assert year_review.pet_card([{"name": "Rare Card", "games": 3, "win_rate": 100.0}], 40, community) is None


def test_community_card_rates_are_saved(tables, monkeypatch):
    _callback(tables, "2026-11-10 10:00:00", 100, 200, {"100": ["Blink", "Blink"], "200": ["Bolt"]})
    first = year_review.community_card_rates(2026)
    assert first["games"] == 2 and first["cards"] == {"Blink": 1, "Bolt": 1}
    _callback(tables, "2026-11-11 10:00:00", 100, 200, {"100": ["Blink"]})
    assert year_review.community_card_rates(2026) == first  # saved copy, not re-read


# ── Limited ───────────────────────────────────────────────────────────


def _limited_tables(match_db, elo_db):
    from repositories import limited_repo
    limited_repo.create_limited_tables()
    limited_repo.create_limited_archive_tables()


def _limited_game(db, ts, winner, loser, *, w_run=None, l_run=None, table="limited_match_records", wf="y"):
    conn = sqlite3.connect(str(db))
    extra = ", event_id" if table.endswith("archive") else ""
    conn.execute(
        f"INSERT INTO {table} (winner_id, loser_id, timestamp, json_deck_data_winner, json_deck_data_loser,"
        f" winner_run_id, loser_run_id, winner_went_first, loser_went_first{extra})"
        f" VALUES (?, ?, ?, '{{}}', '{{}}', ?, ?, ?, ?{', 3' if extra else ''})",
        (winner, loser, ts, w_run, l_run, wf, "n" if wf == "y" else "y"),
    )
    conn.commit()
    conn.close()


def test_limited_section_only_for_players_with_limited_games(tables, elo_db):
    _limited_tables(tables, elo_db)
    _win(tables, "season_match_records", "2026-03-01 10:00:00", "200")
    conn = sqlite3.connect(str(tables))
    conn.execute(
        "INSERT INTO limited_arena_runs (run_id, user_id, user_display_name, deck_url, json_deck_data, wins, losses, status, created_at)"
        " VALUES (7, 100, 'Bruce', 'x', ?, 4, 1, 'completed', '2026-06-01T10:00:00')",
        (_deck("Pathfinder", ("Secret Limited Card", "Water")),),
    )
    conn.commit()
    conn.close()
    _limited_game(tables, "2026-06-01T11:00:00", 100, 300, w_run=7)
    _limited_game(tables, "2026-06-01T12:00:00", 100, 301, w_run=7)
    _limited_game(tables, "2026-06-02T12:00:00", 302, 100, l_run=7, wf="n")
    _limited_game(tables, "2025-06-02T12:00:00", 100, 303, w_run=7)  # last year
    _limited_game(tables, "2026-06-03T12:00:00", 400, 401)  # someone else
    e = sqlite3.connect(str(elo_db))
    e.execute("INSERT INTO limited_events (event_id, event_name, start_date, end_date) VALUES (3, 'Gothic Draft League', '2026-05-01', '2026-07-01')")
    e.execute("INSERT INTO limited_event_standings_archive (event_id, event_name, user_id, final_elo, final_rank, archived_at)"
              " VALUES (3, 'Gothic Draft League', 100, 1620, 2, '2026-07-01')")
    e.commit()
    e.close()

    review = year_review.build_year_review("100", 2026, now=NOW)
    lim = review["limited"]
    assert (lim["games"], lim["wins"], lim["losses"]) == (3, 2, 1)
    assert lim["best_run"] == {"wins": 4, "losses": 1, "avatar": "Pathfinder"}
    assert lim["avatars"][0]["name"] == "Pathfinder"
    assert lim["streak"] == 2 and lim["opponents"] == 3
    assert lim["going_first"]["games"] == 3  # went first in all three
    assert lim["finishes"] == [{"event": "Gothic Draft League", "rank": 2, "rating": 1620}]
    assert "Secret Limited Card" not in json.dumps(review)
    # Constructed numbers stay Constructed only
    assert review["totals"]["games"] == 1

    other = year_review.build_year_review("200", 2026, now=NOW)
    assert other["limited"] is None
