"""The **Post Replay** button: share a match's replay in the replay forum.

Every match message carries the button (next to Report Player and Give
Kudos, and like them it stays after the result is in). Pressing it opens a
post in the replay forum channel (``REPLAY_FORUM_CHANNEL_ID`` in config.py,
default the Summit replays forum) with who played, which Avatars, the match
type, season, the result (spoiler-tagged) and the Play Sorcery Online replay
link. Never a deck list or deck link.

Rules:
- Only the two players can post, only once the result is recorded and the
  match has a replay link. Either player alone is enough (Bruce, 2026-12-03:
  no opponent check).
- One post per match. A second press links the existing post.
- Pressing the button opens a short form: "Why was this game cool?". The
  player's answer goes in the post under their name (optional, 500 chars).
- Play Sorcery Online asks through POST /api/partner/replay-post (web app),
  which reaches :func:`request_replay_post` through the bot's loopback API.

Tags: Discord allows 20 tags per forum and 5 per post. Each post gets its
queue tag (Ranked, Casual, ...) and one tag per Avatar. The bot creates
missing tags while the forum has room; once it is full, an Avatar without a
tag gets "Other Avatar". Avatar names are always in the post title, so the
forum search finds them either way. Admins can delete or rename tags in
Discord; the bot matches tags by name.
"""

from __future__ import annotations

import asyncio
import logging

import discord

import config
from repositories import replay_posts_repo as repo

logger = logging.getLogger("discord_bot")

REPLAY_PREFIX = "rpf:"
DEFAULT_REPLAY_FORUM_CHANNEL_ID = 1578129194263519304

MAX_FORUM_TAGS = 20  # Discord's limit per forum channel
MAX_POST_TAGS = 5  # Discord's limit per post
OTHER_AVATAR_TAG = "Other Avatar"
# Always kept in the forum so every post can get a queue tag and the fallback.
CORE_TAGS = ("Ranked", "Casual", OTHER_AVATAR_TAG)
QUEUE_TAGS = {
    "ranked": "Ranked",
    "unranked": "Unranked",
    "dragonlord": "Casual",
    "testing": "Casual",
    "casual": "Casual",
    "limited": "Limited",
    "rumble": "Rumble",
    "points": "Rumble",
    "precon": "Precon",
}
NO_PINGS = discord.AllowedMentions.none()
MAX_COMMENT_LENGTH = 500
# Discord gives a button press 3 seconds to answer; the "can this be posted?"
# check before the form opens must finish well inside that.
PRECHECK_TIMEOUT_SECONDS = 1.5

# One post at a time per match, so two quick presses can't make two posts.
_match_locks: dict[int, asyncio.Lock] = {}


def _lock_for(match_id: int) -> asyncio.Lock:
    lock = _match_locks.get(match_id)
    if lock is None:
        lock = _match_locks[match_id] = asyncio.Lock()
    return lock


def forum_channel_id() -> int:
    return int(getattr(config, "REPLAY_FORUM_CHANNEL_ID", 0) or DEFAULT_REPLAY_FORUM_CHANNEL_ID)


# ── text ──


def queue_label(match_type) -> str:
    return QUEUE_TAGS.get((match_type or "ranked").lower(), "Casual")


def _avatar(name) -> str:
    return name or "Unknown Avatar"


def post_title(match: dict) -> str:
    """'Sparkmage vs Druid · Alice vs Bob' (Discord caps titles at 100)."""
    avatars = f"{_avatar(match.get('winner_avatar'))} vs {_avatar(match.get('loser_avatar'))}"
    names = f"{match.get('winner_display_name') or 'Player'} vs {match.get('loser_display_name') or 'Player'}"
    title = f"{avatars} · {names}"
    if len(title) > 100:
        title = title[:99] + "…"
    return title


def _date(timestamp) -> str:
    from datetime import datetime

    text = str(timestamp or "")
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text[:26], fmt).strftime("%b %d, %Y").replace(" 0", " ")
        except ValueError:
            continue
    return text[:10]


def clean_comment(comment) -> str:
    """The player's "why was it cool" text: trimmed, capped, blank lines squeezed."""
    text = str(comment or "").strip()[:MAX_COMMENT_LENGTH]
    lines = [line.rstrip() for line in text.splitlines()]
    out = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


def post_body(match: dict, posted_by_name: str | None = None, comment: str | None = None) -> str:
    """The post's opening message: players, Avatars, result, the sharer's comment and replay. No decks."""
    header = f"**{queue_label(match.get('match_type'))} match #{match['match_id']}**"
    extras = [x for x in (match.get("event_name"), _date(match.get("timestamp"))) if x]
    if extras:
        header += " · " + " · ".join(extras)
    lines = [
        header,
        f"**{match.get('winner_display_name') or 'Player'}** played **{_avatar(match.get('winner_avatar'))}**",
        f"**{match.get('loser_display_name') or 'Player'}** played **{_avatar(match.get('loser_avatar'))}**",
        f"Winner: ||{match.get('winner_display_name') or 'Player'}||",
    ]
    comment = clean_comment(comment)
    if comment:
        lines += ["", f"**Why it's worth watching ({posted_by_name or 'a player'}):**"]
        lines += [f"> {line}" for line in comment.splitlines()]
    lines += [
        "",
        f"Watch the replay: {match['replay_url']}",
    ]
    if posted_by_name:
        lines.append(f"Shared by {posted_by_name}. Talk about the game below.")
    return "\n".join(lines)


def _name_of(match: dict, player_id) -> str:
    pid = str(player_id)
    if pid == match["winner_id"]:
        return match.get("winner_display_name") or "A player"
    return match.get("loser_display_name") or "A player"


# ── forum + tags ──


async def get_forum(bot) -> discord.ForumChannel | None:
    channel_id = forum_channel_id()
    channel = bot.get_channel(channel_id)
    if channel is None:
        try:
            channel = await bot.fetch_channel(channel_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return None
    return channel if isinstance(channel, discord.ForumChannel) else None


def wanted_tag_names(match: dict) -> list[str]:
    """Queue tag first, then each distinct Avatar (at most 5 in all)."""
    names = [queue_label(match.get("match_type"))]
    for avatar in (match.get("winner_avatar"), match.get("loser_avatar")):
        if avatar and avatar.lower() not in {n.lower() for n in names}:
            names.append(avatar)
    return names[:MAX_POST_TAGS]


def plan_tags(existing: list[str], wanted: list[str], can_create: bool) -> tuple[list[str], list[str]]:
    """Decide which tag names to create and which to apply.

    ``existing`` are the forum's tag names now; ``wanted`` from
    :func:`wanted_tag_names` (queue tag first, then Avatars). Returns
    (to_create, to_apply). The core tags (Ranked, Casual, Other Avatar) are
    created first so there is always room for them; an Avatar that can't get
    its own tag gets "Other Avatar".
    """
    have = {n.lower(): n for n in existing}
    to_create: list[str] = []

    def room() -> int:
        return MAX_FORUM_TAGS - len(have)

    def add(name) -> bool:
        if name.lower() in have:
            return True
        if not can_create or room() <= 0:
            return False
        have[name.lower()] = name
        to_create.append(name)
        return True

    for core in CORE_TAGS:
        add(core)

    apply: list[str] = []
    queue, avatars = wanted[0], wanted[1:]
    if add(queue):
        apply.append(have[queue.lower()])
    for avatar in avatars:
        if add(avatar):
            apply.append(have[avatar.lower()])
        elif OTHER_AVATAR_TAG.lower() in have and have[OTHER_AVATAR_TAG.lower()] not in apply:
            apply.append(have[OTHER_AVATAR_TAG.lower()])
    return to_create, apply[:MAX_POST_TAGS]


async def tags_for(forum: discord.ForumChannel, match: dict) -> list[discord.ForumTag]:
    me = forum.guild.me if forum.guild else None
    can_create = bool(me and forum.permissions_for(me).manage_channels)
    existing = list(forum.available_tags)
    to_create, apply = plan_tags([t.name for t in existing], wanted_tag_names(match), can_create)
    if to_create:
        try:
            forum = await forum.edit(
                available_tags=existing + [discord.ForumTag(name=name[:20]) for name in to_create],
                reason="Replay forum tags",
            )
            existing = list(forum.available_tags)
        except (discord.Forbidden, discord.HTTPException) as e:
            logger.warning("Replay forum: could not add tags %s: %s", to_create, e)
    by_name = {t.name.lower(): t for t in existing}
    return [by_name[n.lower()] for n in apply if n.lower() in by_name]


async def _existing_thread_url(bot, post: dict) -> str | None:
    """The saved post's link, or None when the thread was deleted in Discord."""
    thread_id = int(post["thread_id"])
    if bot.get_channel(thread_id) is not None:
        return post.get("thread_url")
    try:
        await bot.fetch_channel(thread_id)
    except discord.NotFound:
        repo.delete_replay_post(post["match_id"])
        return None
    except (discord.Forbidden, discord.HTTPException):
        pass
    return post.get("thread_url")


async def post_replay(bot, match: dict, *, requested_by, source="discord", comment=None) -> dict:
    """Open the forum post for ``match`` (once). Returns a result dict with ``status``."""
    match_id = int(match["match_id"])
    async with _lock_for(match_id):
        post = await asyncio.to_thread(repo.get_replay_post, match_id)
        if post:
            url = await _existing_thread_url(bot, post)
            if url:
                return {"status": "already_posted", "match_id": match_id, "thread_url": url}
        forum = await get_forum(bot)
        if forum is None:
            logger.warning("Replay forum: channel %s not found or not a forum", forum_channel_id())
            return {"status": "forum_unavailable", "match_id": match_id,
                    "message": "The replay forum isn't set up right now."}
        tags = await tags_for(forum, match)
        try:
            created = await forum.create_thread(
                name=post_title(match),
                content=post_body(match, _name_of(match, requested_by), comment),
                applied_tags=tags,
                allowed_mentions=NO_PINGS,
                reason=f"Replay post for match #{match_id}",
            )
        except discord.Forbidden:
            logger.warning("Replay forum: no permission to post in %s", forum.id)
            return {"status": "forum_unavailable", "match_id": match_id,
                    "message": "The bot can't post in the replay forum yet."}
        except discord.HTTPException as e:
            logger.error("Replay forum: could not create post for match #%s: %s", match_id, e)
            return {"status": "failed", "match_id": match_id,
                    "message": "Discord refused the post. Try again in a minute."}
        thread = created.thread
        url = thread.jump_url
        await asyncio.to_thread(
            repo.save_replay_post, match_id, thread.id, url,
            requested_by=requested_by, source=source,
            tags=[t.name for t in tags],
        )
        logger.info("Replay forum: match #%s posted as thread %s (by %s, %s)",
                    match_id, thread.id, requested_by, source)
        return {"status": "posted", "match_id": match_id, "thread_url": url,
                "tags": [t.name for t in tags]}


# ── asking ──


async def request_replay_post(bot, *, requester_id, match_id=None, pairing_id=None,
                              opponent_id=None, source="discord", comment=None) -> dict:
    """A player asked to share a match's replay. Posts it or says why not.

    ``comment`` is the player's "why was it cool" text, shown in the post.

    Statuses: posted, already_posted, not_found, not_a_player, no_replay,
    forum_unavailable, failed.
    """
    match = await asyncio.to_thread(
        repo.find_replay_match, match_id=match_id, pairing_id=pairing_id,
        player_id=requester_id, opponent_id=opponent_id,
    )
    if not match:
        return {"status": "not_found",
                "message": "No recorded result for this match yet. Post Replay works once the result is in."}
    base = {"match_id": int(match["match_id"])}
    if str(requester_id) not in (match["winner_id"], match["loser_id"]):
        return {**base, "status": "not_a_player", "message": "Only the two players can share this replay."}
    if not match.get("replay_url"):
        return {**base, "status": "no_replay",
                "message": "This match has no Play Sorcery Online replay link, so there's nothing to post."}
    return await post_replay(bot, match, requested_by=requester_id, source=source, comment=comment)


def status_reply(result: dict) -> str:
    """What the player who pressed Post Replay sees."""
    status = result.get("status")
    if status == "posted":
        return f"🎬 Your replay is posted: {result['thread_url']}"
    if status == "already_posted":
        return f"This replay is already posted: {result['thread_url']}"
    return result.get("message") or "Couldn't post the replay. Try again in a minute."


def precheck(requester_id, pairing_id=None, opponent_id=None) -> dict | None:
    """Database-only check before the form opens: a refusal dict, or None to open it."""
    match = repo.find_replay_match(pairing_id=pairing_id, player_id=requester_id, opponent_id=opponent_id)
    if not match:
        return {"status": "not_found",
                "message": "No recorded result for this match yet. Post Replay works once the result is in."}
    if not match.get("replay_url"):
        return {"status": "no_replay",
                "message": "This match has no Play Sorcery Online replay link, so there's nothing to post."}
    post = repo.get_replay_post(match["match_id"])
    if post and post.get("thread_url"):
        return {"status": "already_posted", "thread_url": post["thread_url"]}
    return None


class ReplayCommentModal(discord.ui.Modal, title="Post Replay"):
    def __init__(self, *, player_id: int, opponent_id: int, pairing_id: int):
        super().__init__()
        self.player_id = player_id
        self.opponent_id = opponent_id
        self.pairing_id = pairing_id
        self.comment = discord.ui.TextInput(
            label="Why was this game cool?",
            style=discord.TextStyle.paragraph,
            required=False,
            max_length=MAX_COMMENT_LENGTH,
            placeholder="Big turn, close finish, a combo people should see... Shown in the post.",
        )
        self.add_item(self.comment)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            result = await request_replay_post(
                interaction.client, requester_id=self.player_id,
                pairing_id=self.pairing_id or None, opponent_id=self.opponent_id,
                comment=self.comment.value,
            )
        except Exception as e:
            logger.error(f"Replay post failed: {e}", exc_info=True)
            result = {"status": "failed"}
        await interaction.followup.send(status_reply(result), ephemeral=True)


# ── buttons ──


class PersistentReplayPostButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"rpf:(?P<player>\d+):(?P<opponent>\d+):(?P<pairing>\d+)",
):
    """Post Replay button on a match message; survives bot restarts."""

    def __init__(self, player_id: int, opponent_id: int, pairing_id: int = 0):
        self.player_id = int(player_id)
        self.opponent_id = int(opponent_id)
        self.pairing_id = int(pairing_id or 0)
        super().__init__(
            discord.ui.Button(
                label="Post Replay",
                style=discord.ButtonStyle.secondary,
                emoji="🎬",
                custom_id=f"{REPLAY_PREFIX}{self.player_id}:{self.opponent_id}:{self.pairing_id}",
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["player"]), int(match["opponent"]), int(match["pairing"]))

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.player_id:
            await interaction.response.send_message(
                "This button is for the player this match message was sent to.", ephemeral=True,
            )
            return
        # Say no straight away when there's nothing to post, so nobody types
        # a comment for nothing. A slow database just opens the form; the
        # post step checks again.
        try:
            refusal = await asyncio.wait_for(
                asyncio.to_thread(precheck, self.player_id, self.pairing_id or None, self.opponent_id),
                timeout=PRECHECK_TIMEOUT_SECONDS,
            )
        except asyncio.TimeoutError:
            logger.warning("Replay pre-check took over %ss; opening the form anyway", PRECHECK_TIMEOUT_SECONDS)
            refusal = None
        except Exception as e:
            logger.error(f"Replay pre-check failed: {e}", exc_info=True)
            refusal = None
        if refusal:
            await interaction.response.send_message(status_reply(refusal), ephemeral=True)
            return
        await interaction.response.send_modal(
            ReplayCommentModal(player_id=self.player_id, opponent_id=self.opponent_id,
                               pairing_id=self.pairing_id)
        )


def _as_int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def replay_post_button(player_id, opponent_id, pairing_id=None):
    """Build the Post Replay button for ``player_id``'s copy of a match message."""
    return PersistentReplayPostButton(_as_int(player_id), _as_int(opponent_id), _as_int(pairing_id))


def is_replay_post_item(item) -> bool:
    return str(getattr(item, "custom_id", "") or "").startswith(REPLAY_PREFIX)
