"""Post Replay button: replay forum posts with tags, one per match."""

import sqlite3
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

import cogs.lfg.replay_forum as rf
from cogs.lfg.player_report import report_player_only_view
from repositories import replay_posts_repo as repo
from repositories.elo_repo import create_db

P1, P2 = 111111111111111111, 222222222222222222
REPLAY = "https://playsorceryonline.com/replay/abcdef0123456789abcdef0123456789"


def _add_match(*, replay=REPLAY, pairing=77, winner_avatar="Sparkmage", loser_avatar="Druid",
               match_type="ranked"):
    create_db()
    conn = sqlite3.connect("match_records.db")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(match_records)")}
    for col, decl in (("pairing_id", "INTEGER"), ("match_type", "TEXT"), ("replay_url", "TEXT"),
                      ("winner_avatar", "TEXT"), ("loser_avatar", "TEXT")):
        if col not in cols:
            conn.execute(f"ALTER TABLE match_records ADD COLUMN {col} {decl}")
    cur = conn.execute(
        "INSERT INTO match_records (winner_id, winner_display_name, losser_id, losser_display_name, "
        "timestamp, match_type, pairing_id, replay_url, winner_avatar, loser_avatar, "
        "curiosa_url_winner, curiosa_url_loser) "
        "VALUES (?, 'Alice', ?, 'Bob', ?, ?, ?, ?, ?, ?, 'https://curiosa.io/decks/secret1', "
        "'https://curiosa.io/decks/secret2')",
        (P1, P2, datetime.now().isoformat(), match_type, pairing, replay, winner_avatar, loser_avatar),
    )
    conn.commit()
    mid = cur.lastrowid
    conn.close()
    return mid


# ── tags ──


def test_plan_tags_creates_core_queue_and_avatars():
    create, apply = rf.plan_tags([], ["Ranked", "Sparkmage", "Druid"], can_create=True)
    assert create == ["Ranked", "Casual", "Other Avatar", "Sparkmage", "Druid"]
    assert apply == ["Ranked", "Sparkmage", "Druid"]


def test_plan_tags_uses_other_avatar_when_forum_is_full():
    existing = ["Ranked", "Casual", "Other Avatar"] + [f"Avatar {i}" for i in range(16)] + ["Druid"]
    assert len(existing) == 20
    create, apply = rf.plan_tags(existing, ["Ranked", "Sparkmage", "Druid"], can_create=True)
    assert create == []
    assert apply == ["Ranked", "Other Avatar", "Druid"]


def test_plan_tags_without_manage_channels_uses_existing_only():
    create, apply = rf.plan_tags(["ranked", "Druid"], ["Ranked", "Sparkmage", "Druid"], can_create=False)
    assert create == []
    assert apply == ["ranked", "Druid"]


def test_plan_tags_same_avatar_mirror_match():
    _, apply = rf.plan_tags([], rf.wanted_tag_names(
        {"match_type": "testing", "winner_avatar": "Druid", "loser_avatar": "Druid"}), can_create=True)
    assert apply == ["Casual", "Druid"]


# ── post text ──


def test_post_never_has_deck_links():
    mid = _add_match()
    match = repo.find_replay_match(match_id=mid)
    body = rf.post_body(match, "Alice")
    assert "curiosa" not in body.lower() and "deck" not in body.lower()
    assert REPLAY in body
    assert "**Alice** played **Sparkmage**" in body and "**Bob** played **Druid**" in body
    assert "Winner: ||Alice||" in body
    assert rf.post_title(match) == "Sparkmage vs Druid · Alice vs Bob"


def test_long_titles_fit_discord():
    title = rf.post_title({"winner_avatar": "A" * 60, "loser_avatar": "B" * 60,
                           "winner_display_name": "x", "loser_display_name": "y"})
    assert len(title) <= 100


# ── finding the match (real table layout) ──


def test_find_by_pairing_and_players():
    mid = _add_match()
    match = repo.find_replay_match(pairing_id=77, player_id=P2, opponent_id=P1)
    assert match["match_id"] == mid and match["replay_url"] == REPLAY
    assert match["winner_id"] == str(P1) and match["loser_id"] == str(P2)
    assert "curiosa_url_winner" not in match


def test_production_layout_without_match_id_column(tmp_path, monkeypatch):
    import utils.match_tables as mt

    db = tmp_path / "prod.db"
    conn = sqlite3.connect(str(db))
    conn.execute(
        "CREATE TABLE match_records (reporter_id INTEGER, winner_id INTEGER, winner_display_name TEXT, "
        "losser_id INTEGER, losser_display_name TEXT, timestamp TEXT, match_type TEXT, pairing_id INTEGER, "
        "replay_url TEXT)"
    )
    conn.execute(
        "INSERT INTO match_records (winner_id, winner_display_name, losser_id, losser_display_name, timestamp, "
        "match_type, pairing_id, replay_url) VALUES (?, 'A', ?, 'B', ?, 'ranked', 5, ?)",
        (P1, P2, datetime.now().isoformat(), REPLAY),
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(repo, "DB_NAME", str(db))
    monkeypatch.setattr(mt, "MATCH_DB", str(db))
    match = repo.find_replay_match(pairing_id=5)
    assert match["match_id"] == 1 and match["winner_avatar"] is None



def test_avatars_from_saved_decks_when_row_has_none(tmp_path, monkeypatch):
    """Casual games, and every game while no season runs, save no Avatar
    columns; the post names each Avatar from that side's saved deck instead
    (2026-12-30: posts read "Unknown Avatar vs Unknown Avatar")."""
    import json
    import utils.match_tables as mt

    db = tmp_path / "prod.db"
    conn = sqlite3.connect(str(db))
    conn.execute(
        "CREATE TABLE match_records (reporter_id INTEGER, winner_id INTEGER, winner_display_name TEXT, "
        "losser_id INTEGER, losser_display_name TEXT, timestamp TEXT, match_type TEXT, pairing_id INTEGER, "
        "replay_url TEXT, winner_avatar TEXT, loser_avatar TEXT, event_id INTEGER, "
        "json_deck_data_winner TEXT, json_deck_data_loser TEXT)"
    )
    winner_deck = json.dumps({"avatar": [{"name": "Necromancer", "quantity": 1}], "spellbook": [{"name": "X"}]})
    loser_deck = json.dumps({"avatar": [{"name": "Sorcerer", "quantity": 1}]})
    conn.execute(
        "INSERT INTO match_records (winner_id, winner_display_name, losser_id, losser_display_name, timestamp, "
        "match_type, pairing_id, replay_url, winner_avatar, loser_avatar, event_id, "
        "json_deck_data_winner, json_deck_data_loser) "
        "VALUES (?, 'A', ?, 'B', ?, 'ranked', 6, ?, NULL, NULL, NULL, ?, ?)",
        (P1, P2, datetime.now().isoformat(), REPLAY, winner_deck, loser_deck),
    )
    # A row that does carry Avatars keeps them, and an empty deck stays unknown
    conn.execute(
        "INSERT INTO match_records (winner_id, winner_display_name, losser_id, losser_display_name, timestamp, "
        "match_type, pairing_id, replay_url, winner_avatar, loser_avatar, json_deck_data_winner, "
        "json_deck_data_loser) VALUES (?, 'A', ?, 'B', ?, 'casual', 7, ?, 'Druid', NULL, ?, '{}')",
        (P1, P2, datetime.now().isoformat(), REPLAY, winner_deck),
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(repo, "DB_NAME", str(db))
    monkeypatch.setattr(mt, "MATCH_DB", str(db))

    match = repo.find_replay_match(pairing_id=6)
    assert match["winner_avatar"] == "Necromancer" and match["loser_avatar"] == "Sorcerer"
    assert not any("deck" in key for key in match)
    assert rf.post_title(match).startswith("Necromancer vs Sorcerer")

    other = repo.find_replay_match(pairing_id=7)
    assert other["winner_avatar"] == "Druid" and other["loser_avatar"] is None


# ── posting ──


def _forum(tags=()):
    forum = MagicMock(spec=discord.ForumChannel)
    forum.id = 1578129194263519304
    forum.available_tags = [discord.ForumTag(name=n) for n in tags]
    forum.guild.me = MagicMock()
    forum.permissions_for.return_value = MagicMock(manage_channels=False)
    thread = MagicMock()
    thread.id = 999
    thread.jump_url = "https://discord.com/channels/1/999"
    forum.create_thread = AsyncMock(return_value=MagicMock(thread=thread))
    return forum


def _bot(forum):
    bot = MagicMock()
    bot.get_channel.side_effect = lambda cid: forum if cid == forum.id else MagicMock()
    return bot


async def test_either_player_posts_once():
    mid = _add_match()
    forum = _forum(["Ranked", "Druid"])
    bot = _bot(forum)
    result = await rf.request_replay_post(bot, requester_id=P2, pairing_id=77, opponent_id=P1)
    assert result["status"] == "posted" and result["thread_url"].endswith("/999")
    kwargs = forum.create_thread.call_args.kwargs
    assert [t.name for t in kwargs["applied_tags"]] == ["Ranked", "Druid"]
    assert "Shared by Bob" in kwargs["content"]
    assert repo.get_replay_post(mid)["thread_id"] == "999"

    # The other player pressing too just gets the link
    again = await rf.request_replay_post(bot, requester_id=P1, pairing_id=77, opponent_id=P2)
    assert again["status"] == "already_posted"
    assert forum.create_thread.await_count == 1


async def test_refusals():
    _add_match(replay=None, pairing=78)
    bot = _bot(_forum())
    assert (await rf.request_replay_post(bot, requester_id=P1, pairing_id=78, opponent_id=P2))["status"] == "no_replay"
    assert (await rf.request_replay_post(bot, requester_id=P1, pairing_id=12345))["status"] == "not_found"
    mid = _add_match(pairing=79)
    assert (await rf.request_replay_post(bot, requester_id=333, match_id=mid))["status"] == "not_a_player"


async def test_missing_forum_is_reported():
    _add_match()
    bot = MagicMock()
    bot.get_channel.return_value = None
    bot.fetch_channel = AsyncMock(side_effect=discord.NotFound(MagicMock(status=404), "gone"))
    result = await rf.request_replay_post(bot, requester_id=P1, pairing_id=77, opponent_id=P2)
    assert result["status"] == "forum_unavailable"


# ── button ──


def test_button_stays_after_the_result():
    message = MagicMock()
    message.components = [
        discord.ActionRow({"type": 1, "components": [
            {"type": 2, "style": 1, "label": "Report Result", "custom_id": "pmcr:5"},
            {"type": 2, "style": 2, "label": "Report Player", "custom_id": "prp:10:20:77:ranked"},
            {"type": 2, "style": 3, "label": "Give Kudos", "custom_id": "pkd:10:20:77"},
            {"type": 2, "style": 2, "label": "Post Replay", "custom_id": "rpf:10:20:77"},
        ]}),
    ]
    view = report_player_only_view(message)
    assert [i.custom_id for i in view.children] == ["prp:10:20:77:ranked", "pkd:10:20:77", "rpf:10:20:77"]


def test_button_custom_id():
    assert rf.replay_post_button(10, 20, 77).item.custom_id == "rpf:10:20:77"
    assert rf.replay_post_button(10, 20, None).item.custom_id == "rpf:10:20:0"


# ── comment ("why was it cool") ──


def test_comment_goes_in_the_post():
    mid = _add_match()
    match = repo.find_replay_match(match_id=mid)
    body = rf.post_body(match, "Bob", "Came back from 3 life\n\n\nwith a huge Avalanche turn")
    assert "**Why it's worth watching (Bob):**" in body
    assert "> Came back from 3 life\n> \n> with a huge Avalanche turn" in body
    assert body.index("Avalanche") < body.index("Watch the replay")
    assert "Why it's worth watching" not in rf.post_body(match, "Bob", "   ")
    assert len(rf.clean_comment("x" * 900)) == rf.MAX_COMMENT_LENGTH


async def test_comment_reaches_the_forum_post():
    _add_match()
    forum = _forum(["Ranked"])
    result = await rf.request_replay_post(_bot(forum), requester_id=P1, pairing_id=77, opponent_id=P2,
                                          comment="Turn 6 was nuts")
    assert result["status"] == "posted"
    assert "> Turn 6 was nuts" in forum.create_thread.call_args.kwargs["content"]


def _press(player_id=P1):
    interaction = MagicMock()
    interaction.user.id = player_id
    interaction.response.send_modal = AsyncMock()
    interaction.response.send_message = AsyncMock()
    return interaction


async def test_button_opens_the_comment_form():
    _add_match()
    interaction = _press()
    await rf.replay_post_button(P1, P2, 77).callback(interaction)
    modal = interaction.response.send_modal.await_args.args[0]
    assert isinstance(modal, rf.ReplayCommentModal)
    assert modal.comment.label == "Why was this game cool?"
    interaction.response.send_message.assert_not_awaited()


async def test_button_says_no_without_a_form_when_nothing_to_post():
    _add_match(replay=None)
    interaction = _press()
    await rf.replay_post_button(P1, P2, 77).callback(interaction)
    interaction.response.send_modal.assert_not_awaited()
    assert "no Play Sorcery Online replay" in interaction.response.send_message.await_args.args[0]


async def test_button_links_existing_post_without_a_form():
    mid = _add_match()
    repo.save_replay_post(mid, 999, "https://discord.com/channels/1/999", requested_by=P2)
    interaction = _press()
    await rf.replay_post_button(P1, P2, 77).callback(interaction)
    interaction.response.send_modal.assert_not_awaited()
    assert "already posted" in interaction.response.send_message.await_args.args[0]
