"""@mention questions + Discord feedback intake."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from cogs import ask_bot
from services import ask_knowledge, feedback_intake


class TestKnowledge:
    def test_only_tracked_allowed_files_are_visible(self):
        files = ask_knowledge.visible_files()
        assert "discord-bot/services/provisional.py" in files
        assert not any(f.split("/")[-1] == "config.py" for f in files)
        assert not any(f.startswith(".github/") for f in files)
        assert not any(f.endswith(".db") or ".env" in f for f in files)

    def test_read_file_refuses_paths_outside_the_list(self):
        assert "isn't available" in ask_knowledge.read_file("../../etc/passwd")
        assert "isn't available" in ask_knowledge.read_file("discord-bot/config.py")
        assert "isn't available" in ask_knowledge.read_file(".github/workflows/deploy-bot.yml")

    def test_read_file_numbers_lines_and_caps_length(self):
        out = ask_knowledge.read_file("discord-bot/services/elo_service.py", 1, 5000)
        assert out.splitlines()[0].startswith("1: ")
        assert f"lines 1-{ask_knowledge.MAX_READ_LINES}" in out

    def test_search_finds_code(self):
        assert "provisional" in ask_knowledge.search_code("provisional", "discord-bot/services").lower()

    def test_secret_looking_lines_are_hidden(self):
        assert ask_knowledge._clean('API_KEY = "sk-ant-abcdefghijklmnop"') == "[line hidden]"
        assert ask_knowledge._clean("rating = 1500") == "rating = 1500"

    def test_pack_has_the_season_calendar(self):
        pack = ask_knowledge.knowledge_pack()
        assert "SEASON_CALENDAR" in pack
        assert "season: 10, start: '2027-01-01', end: '2027-02-12T23:59:00-05:00'" in pack

    def test_today_line_gives_the_eastern_date(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        line = ask_bot.today_line(datetime(2026, 12, 5, 9, 5, tzinfo=ZoneInfo("America/New_York")))
        assert line.startswith("Today is Saturday, December 5, 2026 (9:05 AM Eastern)")

    def test_pack_has_the_curated_files(self):
        pack = ask_knowledge.knowledge_pack()
        assert "===== discord-bot/services/provisional.py =====" in pack
        assert "===== web-app/frontend/src/pages/Help.jsx =====" in pack


class TestFeedbackHelpers:
    def test_guess_type(self):
        assert feedback_intake.guess_type("the button is broken") == "bug_report"
        assert feedback_intake.guess_type("idea: dark mode") == "feature_request"
        assert feedback_intake.guess_type("love the site") == "general"

    def test_make_title_cuts_long_first_line(self):
        title = feedback_intake.make_title("x" * 200 + "\nsecond line")
        assert len(title) == 90 and title.endswith("…")


def _message(content, *, mention=True, ref=None):
    bot_user = SimpleNamespace(id=999)
    msg = MagicMock()
    msg.author.bot = False
    msg.author.id = 1
    msg.author.display_name = "Player"
    msg.guild = object()
    msg.id = 555
    msg.content = (f"<@{bot_user.id}> " if mention else "") + content
    msg.reference = ref
    msg.reply = AsyncMock(return_value=SimpleNamespace(id=777))
    msg.channel.id = 10
    typing = MagicMock()
    typing.__aenter__ = AsyncMock()
    typing.__aexit__ = AsyncMock(return_value=False)
    msg.channel.typing = MagicMock(return_value=typing)
    return msg, bot_user


def _cog(bot_user, client=None):
    bot = MagicMock()
    bot.user = bot_user
    bot.get_cog = MagicMock(return_value=None)
    cog = ask_bot.AskBotCog(bot)
    cog.client = client
    return cog


class TestAskBot:
    async def test_ignores_messages_without_a_mention(self):
        msg, me = _message("how does elo work", mention=False)
        cog = _cog(me, client=MagicMock())
        await cog.on_message(msg)
        msg.reply.assert_not_called()

    async def test_feedback_prefix_files_to_the_board(self, monkeypatch):
        submit = AsyncMock(return_value=12)
        monkeypatch.setattr(feedback_intake, "submit", submit)
        msg, me = _message("feedback: the LFG button does nothing on my phone")
        cog = _cog(me)
        await cog.on_message(msg)
        assert submit.await_args.kwargs["description"] == "the LFG button does nothing on my phone"
        assert submit.await_args.kwargs["feedback_type"] == "general"
        assert "feedback board" in msg.reply.await_args.args[0]

    async def test_question_is_answered_with_no_pings(self):
        response = SimpleNamespace(
            stop_reason="end_turn",
            content=[SimpleNamespace(type="text", text="Ratings start at 1500. @everyone")],
        )
        client = MagicMock()
        client.beta.messages.create = AsyncMock(return_value=response)
        msg, me = _message("what rating do I start at?")
        cog = _cog(me, client=client)
        await cog.on_message(msg)
        kwargs = msg.reply.await_args.kwargs
        assert "1500" in msg.reply.await_args.args[0]
        assert kwargs["allowed_mentions"].everyone is False
        # Replying to the answer continues the conversation.
        assert 777 in cog._answers

    async def test_tool_round_trip(self, monkeypatch):
        tool_call = SimpleNamespace(
            stop_reason="tool_use",
            content=[SimpleNamespace(type="tool_use", id="t1", name="search_code",
                                     input={"query": "provisional", "path_contains": ""})],
        )
        final = SimpleNamespace(stop_reason="end_turn",
                                content=[SimpleNamespace(type="text", text="8 games.")])
        client = MagicMock()
        client.beta.messages.create = AsyncMock(side_effect=[tool_call, final])
        msg, me = _message("how many games until I'm not provisional?")
        cog = _cog(me, client=client)
        await cog.on_message(msg)
        second = client.beta.messages.create.await_args_list[1].kwargs["messages"]
        assert second[-1]["content"][0]["type"] == "tool_result"
        assert msg.reply.await_args.args[0] == "8 games."

    async def test_api_failure_gives_a_friendly_reply(self):
        client = MagicMock()
        client.beta.messages.create = AsyncMock(side_effect=RuntimeError("boom"))
        msg, me = _message("anything")
        cog = _cog(me, client=client)
        await cog.on_message(msg)
        assert "circuits" in msg.reply.await_args.args[0]

    async def test_per_user_limit(self):
        cog = _cog(SimpleNamespace(id=1))
        for _ in range(ask_bot.USER_LIMIT):
            assert cog._rate_limited(5) is None
        assert cog._rate_limited(5) is not None
        assert cog._rate_limited(6) is None

    async def test_no_key_says_so(self):
        msg, me = _message("how does pairing work?")
        cog = _cog(me, client=None)
        await cog.on_message(msg)
        assert "isn't set up" in msg.reply.await_args.args[0]

    async def test_answers_when_the_bots_role_is_tagged(self):
        response = SimpleNamespace(
            stop_reason="end_turn",
            content=[SimpleNamespace(type="text", text="After 8 games.")],
        )
        client = MagicMock()
        client.beta.messages.create = AsyncMock(return_value=response)
        msg, me = _message("", mention=False)
        msg.guild = SimpleNamespace(self_role=SimpleNamespace(id=4242))
        msg.content = "<@&4242> how does provisional rating work?"
        cog = _cog(me, client=client)
        await cog.on_message(msg)
        sent = client.beta.messages.create.await_args.kwargs["messages"][-1]["content"]
        assert sent == "how does provisional rating work?"
        assert msg.reply.await_args.args[0] == "After 8 games."

    async def test_other_role_tags_are_ignored(self):
        msg, me = _message("", mention=False)
        msg.guild = SimpleNamespace(self_role=SimpleNamespace(id=4242))
        msg.content = "<@&1111> hello mods"
        cog = _cog(me, client=MagicMock())
        await cog.on_message(msg)
        msg.reply.assert_not_called()


class TestWebKeyFallback:
    def test_falls_back_to_site_api_keys(self, monkeypatch):
        import config
        monkeypatch.delattr(config, "WEB_APP_API_KEY", raising=False)
        monkeypatch.delenv("WEB_APP_API_KEY", raising=False)
        monkeypatch.setenv("API_KEYS", "first-key, second-key")
        assert feedback_intake._web_api_key() == "first-key"

    def test_config_wins(self, monkeypatch):
        import config
        monkeypatch.setattr(config, "WEB_APP_API_KEY", "from-config", raising=False)
        assert feedback_intake._web_api_key() == "from-config"


class TestNoCardStats:
    @pytest.mark.parametrize("question", [
        "what's the win rate of Sparkmage?",
        "best cards for fire decks?",
        "what are the staples right now",
        "what's the meta looking like",
        "can you give me deck advice for water",
    ])
    async def test_card_stats_questions_are_declined_without_ai(self, question):
        client = MagicMock()
        client.beta.messages.create = AsyncMock()
        msg, me = _message(question)
        cog = _cog(me, client=client)
        await cog.on_message(msg)
        assert "Card Stats" in msg.reply.await_args.args[0]
        client.beta.messages.create.assert_not_called()

    async def test_summit_questions_still_go_to_the_ai(self):
        response = SimpleNamespace(stop_reason="end_turn",
                                   content=[SimpleNamespace(type="text", text="Top 32 make the cut.")])
        client = MagicMock()
        client.beta.messages.create = AsyncMock(return_value=response)
        msg, me = _message("how does the season top cut work?")
        cog = _cog(me, client=client)
        await cog.on_message(msg)
        client.beta.messages.create.assert_awaited()

    def test_prompt_rules_out_card_stats(self):
        assert "card or deck stats" in ask_bot.SYSTEM_PROMPT


class TestFeedbackNotSaved:
    async def test_unsaved_feedback_is_dmed_to_admins(self, monkeypatch):
        monkeypatch.setattr(feedback_intake, "submit", AsyncMock(return_value=None))
        from cogs import feedback_admin_alerts
        monkeypatch.setattr(feedback_admin_alerts, "alert_recipient_ids", lambda: [42])
        msg, me = _message("feedback: decay starts at 10 games but top cut needs 8, so 8–9 game entries camp")
        msg.jump_url = "https://discord.com/channels/1/2/3"
        cog = _cog(me)
        admin = MagicMock()
        admin.send = AsyncMock()
        cog.bot.get_user = MagicMock(return_value=admin)
        await cog.on_message(msg)
        dm = admin.send.await_args.args[0]
        assert "8–9 game entries" in dm and msg.jump_url in dm
        assert "straight to the admins" in msg.reply.await_args.args[0]

    async def test_falls_back_to_old_reply_when_dm_fails(self, monkeypatch):
        monkeypatch.setattr(feedback_intake, "submit", AsyncMock(return_value=None))
        from cogs import feedback_admin_alerts
        monkeypatch.setattr(feedback_admin_alerts, "alert_recipient_ids", lambda: [42])
        msg, me = _message("feedback: the LFG button does nothing on my phone")
        cog = _cog(me)
        cog.bot.get_user = MagicMock(return_value=None)
        cog.bot.fetch_user = AsyncMock(side_effect=RuntimeError("nope"))
        await cog.on_message(msg)
        assert "Feedback link" in msg.reply.await_args.args[0]


class _Resp:
    def __init__(self, status, data=None, text=""):
        self.status, self._data, self._text = status, data, text

    async def json(self, content_type=None):
        return self._data

    async def text(self):
        return self._text

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _Session:
    def __init__(self, answers):
        self.answers, self.urls, self.headers = answers, [], []

    def post(self, url, **kwargs):
        self.urls.append(url)
        self.headers.append(kwargs.get("headers"))
        answer = self.answers[len(self.urls) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class TestSubmitFallback:
    def _patch(self, monkeypatch, answers):
        session = _Session(answers)
        monkeypatch.setattr(feedback_intake, "WEB_APP_API_KEY", "k")
        monkeypatch.setattr(feedback_intake, "LOCAL_WEB_APP_URL", "http://127.0.0.1:5000")
        monkeypatch.setattr(feedback_intake, "WEB_APP_URL", "https://sorcererssummit.com")
        monkeypatch.setattr(feedback_intake.aiohttp, "ClientSession", lambda **kw: session)
        monkeypatch.setattr(feedback_intake, "FEEDBACK_DB_PATH", self.db_path)
        return session

    db_path = feedback_intake.Path("/nonexistent/feedback.db")

    async def _submit(self):
        return await feedback_intake.submit(title="t", description="d", feedback_type="general",
                                            source_ref="1", username="u", user_id=1)

    async def test_local_site_first(self, monkeypatch):
        session = self._patch(monkeypatch, [_Resp(201, {"id": 7})])
        assert await self._submit() == 7
        assert session.urls == ["http://127.0.0.1:5000/api/feedback/feedback/intake"]

    async def test_public_site_when_local_fails(self, monkeypatch):
        session = self._patch(monkeypatch, [OSError("refused"), _Resp(201, {"id": 8})])
        assert await self._submit() == 8
        assert session.urls[1] == "https://sorcererssummit.com/api/feedback/feedback/intake"

    async def test_none_when_both_fail(self, monkeypatch):
        self._patch(monkeypatch, [_Resp(401, text="bad key"), _Resp(403, text="blocked")])
        assert await self._submit() is None


# Same layout as web-app/repositories/feedback.py builds on the live server:
# the original table, then the columns it adds on startup.
_LIVE_FEEDBACK_DDL = [
    """CREATE TABLE feedback (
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
    )""",
    "ALTER TABLE feedback ADD COLUMN source TEXT NOT NULL DEFAULT 'site'",
    "ALTER TABLE feedback ADD COLUMN source_ref TEXT",
    "ALTER TABLE feedback ADD COLUMN auto_status TEXT",
    "ALTER TABLE feedback ADD COLUMN auto_pr_url TEXT",
    "ALTER TABLE feedback ADD COLUMN auto_note TEXT",
    "ALTER TABLE feedback ADD COLUMN auto_updated_at TEXT",
]


class TestSubmitSavesToDb(TestSubmitFallback):
    @pytest.fixture(autouse=True)
    def _db(self, tmp_path):
        import sqlite3
        self.db_path = tmp_path / "feedback.db"
        conn = sqlite3.connect(self.db_path)
        for ddl in _LIVE_FEEDBACK_DDL:
            conn.execute(ddl)
        conn.commit()
        conn.close()

    def _rows(self):
        import sqlite3
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        rows = [dict(r) for r in conn.execute("SELECT * FROM feedback")]
        conn.close()
        return rows

    async def test_saves_to_db_when_site_refuses(self, monkeypatch):
        self._patch(monkeypatch, [_Resp(401, text="bad key"), _Resp(401, text="bad key")])
        item_id = await self._submit()
        rows = self._rows()
        assert item_id == rows[0]["id"]
        assert rows[0]["source"] == "discord" and rows[0]["source_ref"] == "1"
        assert rows[0]["status"] == "backlog" and rows[0]["auto_status"] == "pending"
        assert rows[0]["username"] == "u" and rows[0]["user_id"] == "1"

    async def test_saves_to_db_with_no_api_key(self, monkeypatch):
        session = self._patch(monkeypatch, [])
        monkeypatch.setattr(feedback_intake, "WEB_APP_API_KEY", "")
        monkeypatch.setattr(feedback_intake, "_web_api_key", lambda: "")
        assert await self._submit() == 1
        assert session.urls == []

    async def test_repeat_message_is_not_saved_twice(self, monkeypatch):
        self._patch(monkeypatch, [OSError("x")] * 4)
        first = await self._submit()
        assert await self._submit() == first
        assert len(self._rows()) == 1

    async def test_site_save_skips_db(self, monkeypatch):
        self._patch(monkeypatch, [_Resp(201, {"id": 7})])
        assert await self._submit() == 7
        assert self._rows() == []

    async def test_none_when_both_fail(self, monkeypatch):
        """With a db present the item lands there instead."""
        self._patch(monkeypatch, [_Resp(401, text="bad key"), _Resp(403, text="blocked")])
        assert await self._submit() == 1


class TestKeyLoadedLate(TestSubmitFallback):
    async def test_key_from_env_loaded_after_import(self, monkeypatch):
        """main.py imports cogs before load_dotenv, so the key can arrive late."""
        session = self._patch(monkeypatch, [_Resp(201, {"id": 9})])
        monkeypatch.setattr(feedback_intake, "WEB_APP_API_KEY", "")
        monkeypatch.setattr(feedback_intake.config, "WEB_APP_API_KEY", "", raising=False)
        monkeypatch.delenv("WEB_APP_API_KEY", raising=False)
        monkeypatch.setenv("API_KEYS", "late-key,other")
        assert await self._submit() == 9
        assert session.headers == [{"X-API-Key": "late-key"}]
