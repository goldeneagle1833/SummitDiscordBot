"""Tests for DMing the owner each new website feedback submission."""

import os
import sqlite3
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cogs.feedback_admin_alerts as fa
from cogs.feedback_admin_alerts import (
    FeedbackAdminAlertsCog,
    alert_recipient_ids,
    feedback_embed,
    fetch_new_feedback,
    mark_alerted,
)

OWNER = 111111111111111111
OTHER = 222222222222222222
SENDER = 333333333333333333


def _make_db(path, *, with_added_columns=True):
    """Same layout web-app/repositories/feedback.py creates on the live site."""
    conn = sqlite3.connect(path)
    conn.execute("""CREATE TABLE IF NOT EXISTS feedback (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        type TEXT NOT NULL DEFAULT 'general',
        title TEXT NOT NULL,
        description TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'backlog',
        user_id TEXT,
        username TEXT,
        admin_notes TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        resolved_at TEXT,
        notified INTEGER NOT NULL DEFAULT 0
    )""")
    if with_added_columns:
        for name, ddl in (
            ("source", "TEXT NOT NULL DEFAULT 'site'"),
            ("source_ref", "TEXT"),
            ("auto_status", "TEXT"),
            ("auto_pr_url", "TEXT"),
            ("auto_note", "TEXT"),
            ("auto_updated_at", "TEXT"),
        ):
            conn.execute(f"ALTER TABLE feedback ADD COLUMN {name} {ddl}")
    conn.commit()
    conn.close()


def _add(path, title="Hi", description="Details", *, type="general",
         user_id=None, username=None, source=None):
    conn = sqlite3.connect(path)
    cols = ["type", "title", "description", "user_id", "username", "created_at", "updated_at"]
    vals = [type, title, description, user_id, username, "2026-11-30T00:00:00", "2026-11-30T00:00:00"]
    if source is not None:
        cols.append("source")
        vals.append(source)
    cur = conn.execute(
        f"INSERT INTO feedback ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
        vals,
    )
    conn.commit()
    new_id = cur.lastrowid
    conn.close()
    return new_id


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "feedback.db"
    _make_db(path)
    return path


@pytest.fixture(autouse=True)
def _config():
    with patch.object(fa.config, "OWNER_ID", OWNER, create=True), \
         patch.object(fa.config, "FEEDBACK_ALERT_USER_IDS", None, create=True), \
         patch.object(fa.config, "WEB_APP_URL", "https://sorcererssummit.com", create=True):
        yield


def _cog(db, user=None):
    bot = MagicMock()
    user = user or MagicMock()
    user.send = getattr(user, "send", None) or AsyncMock()
    if not isinstance(user.send, AsyncMock):
        user.send = AsyncMock()
    bot.get_user = MagicMock(return_value=user)
    bot.fetch_user = AsyncMock(return_value=user)
    with patch.object(fa.tasks.Loop, "start"):
        cog = FeedbackAdminAlertsCog(bot, db_path=db)
    return cog, user


def test_first_run_skips_old_feedback(db):
    _add(db, "old one")
    _add(db, "old two")
    assert fetch_new_feedback(db) == []
    new_id = _add(db, "brand new")
    items = fetch_new_feedback(db)
    assert [i["id"] for i in items] == [new_id]


def test_mark_alerted_moves_bookmark(db):
    fetch_new_feedback(db)
    a = _add(db, "a")
    b = _add(db, "b")
    mark_alerted(a, db)
    assert [i["id"] for i in fetch_new_feedback(db)] == [b]
    mark_alerted(b, db)
    assert fetch_new_feedback(db) == []


def test_discord_items_skipped(db):
    fetch_new_feedback(db)
    _add(db, "from discord", source="discord")
    site = _add(db, "from site", source="site")
    assert [i["id"] for i in fetch_new_feedback(db)] == [site]


def test_works_before_added_columns(tmp_path):
    path = tmp_path / "old.db"
    _make_db(path, with_added_columns=False)
    fetch_new_feedback(path)
    new_id = _add(path, "x")
    assert [i["id"] for i in fetch_new_feedback(path)] == [new_id]


def test_missing_db_or_table(tmp_path):
    assert fetch_new_feedback(tmp_path / "nope.db") == []
    empty = tmp_path / "empty.db"
    sqlite3.connect(empty).close()
    assert fetch_new_feedback(empty) == []


def test_recipients_default_to_owner():
    assert alert_recipient_ids() == [OWNER]
    with patch.object(fa.config, "FEEDBACK_ALERT_USER_IDS", [OTHER, str(OWNER), OTHER], create=True):
        assert alert_recipient_ids() == [OTHER, OWNER]


def test_embed_shows_text_and_sender():
    e = feedback_embed({"id": 7, "type": "bug_report", "title": "Button broken",
                        "description": "The export button does nothing",
                        "user_id": str(SENDER), "username": "grish"})
    assert "Button broken" in e.title
    assert e.description == "The export button does nothing"
    fields = {f.name: f.value for f in e.fields}
    assert fields["Type"] == "🐞 Bug report"
    assert fields["From"] == f"<@{SENDER}> (grish)"
    assert "#7" in e.footer.text


def test_embed_anonymous():
    e = feedback_embed({"id": 1, "type": "general", "title": "t", "description": "d",
                        "user_id": None, "username": None})
    fields = {f.name: f.value for f in e.fields}
    assert "anonymous" in fields["From"]


@pytest.mark.asyncio
async def test_run_once_dms_owner_and_does_not_repeat(db):
    cog, user = _cog(db)
    await cog.run_once()  # seeds bookmark
    _add(db, "New idea", "Please add X", type="feature_request", user_id=str(SENDER), username="p")
    assert await cog.run_once() == 1
    user.send.assert_awaited_once()
    embed = user.send.call_args.kwargs["embed"]
    assert "New idea" in embed.title
    assert await cog.run_once() == 0
    assert user.send.await_count == 1


@pytest.mark.asyncio
async def test_transient_failure_retries_next_time(db):
    cog, user = _cog(db)
    await cog.run_once()
    _add(db, "retry me")
    user.send = AsyncMock(side_effect=RuntimeError("network"))
    assert await cog.run_once() == 0
    user.send = AsyncMock()
    assert await cog.run_once() == 1


@pytest.mark.asyncio
async def test_closed_dms_do_not_block_queue(db):
    cog, user = _cog(db)
    await cog.run_once()
    _add(db, "a")
    resp = MagicMock(status=403, reason="Forbidden")
    user.send = AsyncMock(side_effect=discord.Forbidden(resp, "closed"))
    assert await cog.run_once() == 1
    assert fetch_new_feedback(db) == []


def test_embed_contact_shows_email():
    e = feedback_embed({"id": 9, "type": "contact", "title": "Store order: Late",
                        "description": "Where is it?", "contact_email": "buyer@example.com"})
    assert e.title.startswith("New message:")
    fields = {f.name: f.value for f in e.fields}
    assert fields["Email"] == "buyer@example.com"
    assert "Contact" in fields["Type"]
