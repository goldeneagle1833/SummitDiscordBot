"""The keepalive connection stops SQLite deleting the WAL on the last close."""

import sqlite3

from utils import db_keepalive


def test_wal_survives_other_connections_closing(tmp_path):
    db = tmp_path / "shared.db"
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE t (x)")
    conn.commit()
    conn.close()
    try:
        assert db_keepalive.hold_open(db, tmp_path / "missing.db") == [str(db)]
        writer = sqlite3.connect(db)
        writer.execute("INSERT INTO t VALUES (1)")
        writer.commit()
        writer.close()
        # Not the last connection, so no exclusive checkpoint + WAL delete
        assert (tmp_path / "shared.db-wal").exists()
        # And the held connection blocks nobody
        other = sqlite3.connect(db, timeout=0)
        other.execute("BEGIN IMMEDIATE")
        other.execute("INSERT INTO t VALUES (2)")
        other.commit()
        other.close()
    finally:
        db_keepalive.release_all()


def test_hold_open_is_idempotent(tmp_path):
    db = tmp_path / "a.db"
    sqlite3.connect(db).close()
    try:
        db_keepalive.hold_open(db)
        db_keepalive.hold_open(db)
        assert len(db_keepalive._held) == 1
    finally:
        db_keepalive.release_all()
