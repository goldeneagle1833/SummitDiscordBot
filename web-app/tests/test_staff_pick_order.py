"""Staff Pick order on Deck Rec: newest first by default, admin order once set."""
import sqlite3

import pytest

from repositories.deck_rec_repo import DeckRecRepository


@pytest.fixture()
def repo(match_db):
    return DeckRecRepository(db_path=match_db)


def _add(repo, deck_id, added_at):
    repo.save_admin_deck(deck_id, f"https://curiosa.io/decks/{deck_id}", deck_id, "Seer", "{}", "admin")
    conn = sqlite3.connect(str(repo._db_path))
    conn.execute("UPDATE admin_recommended_decks SET added_at = ? WHERE deck_id = ?", (added_at, deck_id))
    conn.commit()
    conn.close()


def test_newest_first_by_default(repo):
    _add(repo, "old", "2026-01-01 00:00:00")
    _add(repo, "new", "2026-11-01 00:00:00")
    _add(repo, "mid", "2026-06-01 00:00:00")
    assert repo.get_admin_deck_order() == ["new", "mid", "old"]


def test_saved_order_wins_and_new_decks_go_on_top(repo):
    _add(repo, "a", "2026-01-01 00:00:00")
    _add(repo, "b", "2026-02-01 00:00:00")
    _add(repo, "c", "2026-03-01 00:00:00")
    assert repo.set_admin_deck_order(["a", "c", "b"])
    assert repo.get_admin_deck_order() == ["a", "c", "b"]

    _add(repo, "d", "2026-04-01 00:00:00")
    assert repo.get_admin_deck_order() == ["d", "a", "c", "b"]

    repo.clear_admin_deck_order()
    assert repo.get_admin_deck_order() == ["d", "c", "b", "a"]


def test_order_must_list_every_deck_once(repo):
    _add(repo, "a", "2026-01-01 00:00:00")
    _add(repo, "b", "2026-02-01 00:00:00")
    assert not repo.set_admin_deck_order(["a"])
    assert not repo.set_admin_deck_order(["a", "a"])
    assert not repo.set_admin_deck_order(["a", "b", "zzz"])
    assert repo.get_admin_deck_order() == ["b", "a"]


def test_reorder_endpoint(admin_session, match_db, monkeypatch):
    import repositories.deck_rec_repo as deck_rec_repo
    monkeypatch.setattr(deck_rec_repo, "MATCH_RECORDS_DB_PATH", match_db)
    repo = DeckRecRepository(db_path=match_db)
    _add(repo, "a", "2026-01-01 00:00:00")
    _add(repo, "b", "2026-02-01 00:00:00")

    resp = admin_session.post("/api/deck-rec/admin/reorder", json={"deck_ids": ["a", "b"]})
    assert resp.status_code == 200
    assert DeckRecRepository(db_path=match_db).get_admin_deck_order() == ["a", "b"]

    resp = admin_session.post("/api/deck-rec/admin/reorder", json={"deck_ids": ["a"]})
    assert resp.status_code == 409

    resp = admin_session.post("/api/deck-rec/admin/reorder", json={"deck_ids": "a"})
    assert resp.status_code == 400

    resp = admin_session.post("/api/deck-rec/admin/reorder", json={"reset": True})
    assert resp.status_code == 200
    assert DeckRecRepository(db_path=match_db).get_admin_deck_order() == ["b", "a"]


def test_reorder_endpoint_requires_admin(user_session, monkeypatch):
    import utils.auth
    monkeypatch.setattr(utils.auth, "is_admin", lambda: False)
    resp = user_session.post("/api/deck-rec/admin/reorder", json={"reset": True})
    assert resp.status_code == 403
