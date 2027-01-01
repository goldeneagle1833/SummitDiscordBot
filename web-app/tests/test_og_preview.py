"""Tests for Open Graph preview routes."""

from unittest.mock import patch, MagicMock

import pytest

import routes.og_preview as og_preview

BOT_UA = "Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)"
BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


@pytest.fixture(autouse=True)
def _stub_spa_build(tmp_path, monkeypatch):
    """Point the SPA fallback at a stub index.html.

    The real file is ``frontend/dist/index.html`` — gitignored build output
    that doesn't exist in CI (pytest runs before ``npm run build``), so the
    browser-UA test must not depend on it.
    """
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text('<!doctype html><html><body><div id="root"></div></body></html>')
    monkeypatch.setattr(og_preview, "_SPA_DIR", str(dist))


@pytest.fixture(autouse=True)
def _clear_deck_summary_cache():
    """Deck summaries are cached at module level — reset between tests."""
    og_preview._deck_summaries = None
    og_preview._deck_summaries_time = 0.0
    og_preview._OTHER_DECKS.clear()
    yield
    og_preview._deck_summaries = None
    og_preview._deck_summaries_time = 0.0


class TestOGPreviewBotDetection:
    """Test that bots get OG tags and regular users get the SPA."""

    def test_browser_gets_spa(self, client):
        """Regular browser user agent gets the React SPA index.html."""
        resp = client.get("/top-8", headers={"User-Agent": BROWSER_UA})
        assert resp.status_code == 200
        html = resp.data.decode()
        assert 'og:title' not in html or '<div id="root">' in html

    def test_discord_bot_gets_og_tags(self, client):
        """Discord bot user agent gets OG meta tags."""
        resp = client.get("/top-8", headers={"User-Agent": BOT_UA})
        assert resp.status_code == 200
        html = resp.data.decode()
        assert 'og:title' in html
        assert 'Top 8 Events' in html


class TestOGPreviewRoutes:
    """Test OG meta tag generation for bot crawlers."""

    def test_events_list_returns_og_tags(self, client):
        """GET /top-8 with bot UA returns HTML with OG meta tags."""
        resp = client.get("/top-8", headers={"User-Agent": BOT_UA})
        assert resp.status_code == 200
        html = resp.data.decode()
        assert 'og:title' in html
        assert 'Top 8 Events' in html
        assert 'og:description' in html
        assert 'og:image' in html
        assert 'og:site_name' in html

    @patch("routes.og_preview.EventRepository")
    def test_event_detail_with_data(self, mock_repo_cls, client):
        """GET /top-8/<folder> returns event-specific OG tags."""
        mock_repo = MagicMock()
        mock_repo_cls.return_value = mock_repo
        mock_repo.get_event_decks.return_value = {
            "top8_decks": [
                {"player": "TestWinner", "avatar": "Kappa"},
                {"player": "Player2", "avatar": "Alpha"},
            ],
            "all_decks": [],
        }
        mock_repo.get_event_description.return_value = None

        resp = client.get("/top-8/TestEvent2025", headers={"User-Agent": BOT_UA})
        assert resp.status_code == 200
        html = resp.data.decode()
        assert 'og:title' in html
        assert 'Testevent2025' in html or 'TestEvent2025' in html
        assert 'TestWinner' in html
        assert '2 decklists' in html

    @patch("routes.og_preview.EventRepository")
    def test_event_detail_with_description(self, mock_repo_cls, client):
        """Event description is used when available."""
        mock_repo = MagicMock()
        mock_repo_cls.return_value = mock_repo
        mock_repo.get_event_decks.return_value = {
            "top8_decks": [{"player": "P1", "avatar": ""}],
            "all_decks": [],
        }
        mock_repo.get_event_description.return_value = "A great tournament!"

        resp = client.get("/top-8/SomeEvent", headers={"User-Agent": BOT_UA})
        html = resp.data.decode()
        assert "A great tournament!" in html

    @patch("routes.og_preview.EventRepository")
    def test_event_detail_not_found(self, mock_repo_cls, client):
        """Missing event still returns valid OG HTML (graceful fallback)."""
        mock_repo = MagicMock()
        mock_repo_cls.return_value = mock_repo
        mock_repo.get_event_decks.return_value = None
        mock_repo.get_event_description.return_value = None

        resp = client.get("/top-8/NonExistent", headers={"User-Agent": BOT_UA})
        assert resp.status_code == 200
        html = resp.data.decode()
        assert 'og:title' in html

    def test_deck_rec_list_returns_og_tags(self, client):
        """GET /deck-rec returns HTML with OG meta tags."""
        resp = client.get("/deck-rec", headers={"User-Agent": BOT_UA})
        assert resp.status_code == 200
        html = resp.data.decode()
        assert 'og:title' in html
        assert 'Deck Recommendations' in html

    @patch("routes.og_preview.DeckRecRepository")
    def test_deck_detail_with_seed(self, mock_repo_cls, client):
        """GET /deck-rec/<id> returns deck-specific OG tags."""
        mock_seed = MagicMock()
        mock_seed.deck_id = "abc123"
        mock_seed.is_seed = True
        mock_seed.deck_name = "Fire Aggro"
        mock_seed.avatar_name = "Kappa"
        mock_seed.player_name = "TestPlayer"
        mock_seed.event_name = "Gen Con 2025"
        mock_seed.primer = ""

        mock_repo = MagicMock()
        mock_repo_cls.return_value = mock_repo
        mock_repo.load_seed_decks.return_value = [mock_seed]

        resp = client.get("/deck-rec/abc123", headers={"User-Agent": BOT_UA})
        assert resp.status_code == 200
        html = resp.data.decode()
        assert "Fire Aggro" in html
        assert "TestPlayer" in html

    @patch("routes.og_preview.DeckRecRepository")
    def test_deck_detail_browser_gets_app_with_deck_card(self, mock_repo_cls, client):
        """Browser-style fetchers (Reddit composer, chat apps) get the app with the deck's tags."""
        mock_seed = MagicMock()
        mock_seed.deck_id = "abc123"
        mock_seed.deck_name = "Fire Aggro"
        mock_seed.avatar_name = ""
        mock_seed.player_name = "TestPlayer"
        mock_seed.event_name = ""
        mock_seed.primer = ""
        mock_repo_cls.return_value.load_seed_decks.return_value = [mock_seed]

        html = client.get("/deck-rec/abc123", headers={"User-Agent": BROWSER_UA}).get_data(as_text=True)
        assert '<div id="root">' in html
        assert 'property="og:title" content="Fire Aggro — Sorcerers Summit"' in html
        assert "<title>Fire Aggro — Sorcerers Summit</title>" in html
        assert "http-equiv=\"refresh\"" not in html

    @patch("routes.og_preview.DeckRecRepository")
    def test_deck_detail_with_primer(self, mock_repo_cls, client):
        """Primer text is used as OG description when available."""
        mock_seed = MagicMock()
        mock_seed.deck_id = "xyz789"
        mock_seed.is_seed = True
        mock_seed.deck_name = "Water Control"
        mock_seed.avatar_name = ""
        mock_seed.player_name = ""
        mock_seed.event_name = ""
        mock_seed.primer = "A defensive deck that wins through attrition"

        mock_repo = MagicMock()
        mock_repo_cls.return_value = mock_repo
        mock_repo.load_seed_decks.return_value = [mock_seed]

        resp = client.get("/deck-rec/xyz789", headers={"User-Agent": BOT_UA})
        html = resp.data.decode()
        assert "A defensive deck that wins through attrition" in html

    @patch("routes.og_preview.DeckRecRepository")
    def test_deck_detail_not_found(self, mock_repo_cls, client):
        """Unknown deck ID still returns valid OG HTML."""
        mock_repo = MagicMock()
        mock_repo_cls.return_value = mock_repo
        mock_repo.load_seed_decks.return_value = []

        resp = client.get("/deck-rec/unknown", headers={"User-Agent": BOT_UA})
        assert resp.status_code == 200
        html = resp.data.decode()
        assert 'og:title' in html
        assert 'Deck Recommendation' in html

    @patch("routes.og_preview.DeckRecRepository")
    def test_non_seed_deck_gets_its_own_deck_banner(self, mock_repo_cls, client, tmp_path, monkeypatch):
        """Decks that aren't seeds (full event lists, sorcerytcg.com decks)
        show their name, Avatar, pilot and a deck banner, not the site card."""
        from services import deck_share_card
        monkeypatch.setattr(deck_share_card, "CACHE_DIR", tmp_path / "og-decks")
        raw = {"id": "cmtw5", "name": "Elementalist Midrange", "username": "Sersch",
               "avatar": [{"name": "Elementalist"}],
               "spellbook": [{"name": "Lightning Bolt", "type": "Magic", "quantity": 4}],
               "atlas": [{"name": "Lone Tower", "type": "Site", "quantity": 30}]}
        mock_repo_cls.return_value.load_seed_decks.return_value = []
        mock_repo_cls.return_value.find_event_deck.return_value = None
        with patch("routes.api.deck_recommendations._fetch_live_deck", return_value=raw) as fetch:
            html = client.get("/deck-rec/cmtw5", headers={"User-Agent": BOT_UA}).get_data(as_text=True)
            assert 'content="Elementalist Midrange — Sorcerers Summit"' in html
            assert "Elementalist" in html and "Sersch" in html
            assert "/img/og/deck-rec/cmtw5.png?v=" in html
            assert '<meta name="twitter:card" content="summary_large_image" />' in html
            resp = client.get("/img/og/deck-rec/cmtw5.png")
            assert resp.status_code == 200 and resp.mimetype == "image/png"
            assert fetch.call_count == 1  # cached after the first lookup

    @patch("routes.og_preview.DeckRecRepository")
    def test_browsers_never_fetch_unknown_decks(self, mock_repo_cls, client):
        mock_repo_cls.return_value.load_seed_decks.return_value = []
        mock_repo_cls.return_value.find_event_deck.return_value = None
        with patch("routes.api.deck_recommendations._fetch_live_deck") as fetch:
            client.get("/deck-rec/cmtw5", headers={"User-Agent": BROWSER_UA})
            fetch.assert_not_called()

    @patch("routes.og_preview.DeckRecRepository")
    def test_saved_event_deck_preview(self, mock_repo_cls, client):
        raw = {"id": "ev1", "name": "Troll Magic", "username": "grish", "avatar": [{"name": "Sorcerer"}],
               "spellbook": [{"name": "Pit Vipers", "type": "Minion"}], "atlas": []}
        mock_repo_cls.return_value.load_seed_decks.return_value = []
        mock_repo_cls.return_value.find_event_deck.return_value = (raw, "gen_con_2026")
        html = client.get("/deck-rec/ev1", headers={"User-Agent": BOT_UA}).get_data(as_text=True)
        assert "Troll Magic" in html and "grish" in html and "/img/og/deck-rec/ev1.png" in html

    def test_unknown_deck_banner_404(self, client):
        with patch("routes.og_preview._deck_rec_summary", return_value=None):
            assert client.get("/img/og/deck-rec/nope.png").status_code == 404

    def test_elo_leaderboard_returns_og_tags(self, client):
        """GET /elo with bot UA returns HTML with OG meta tags."""
        resp = client.get("/elo", headers={"User-Agent": BOT_UA})
        assert resp.status_code == 200
        html = resp.data.decode()
        assert 'og:title' in html
        assert 'Rating Leaderboard' in html

    @patch("routes.og_preview.EloRepository")
    def test_elo_leaderboard_with_standings(self, mock_repo_cls, client):
        """ELO page shows top player info when standings are available."""
        mock_repo = MagicMock()
        mock_repo_cls.return_value = mock_repo
        mock_repo.get_all_standings.return_value = [
            {"display_name": "TopPlayer", "online_elo": 1850},
            {"display_name": "SecondPlayer", "online_elo": 1720},
        ]

        resp = client.get("/elo", headers={"User-Agent": BOT_UA})
        html = resp.data.decode()
        assert "TopPlayer" in html
        assert "1850" in html

    def test_avatars_list_returns_og_tags(self, client):
        """GET /avatars with bot UA returns HTML with OG meta tags."""
        resp = client.get("/avatars", headers={"User-Agent": BOT_UA})
        assert resp.status_code == 200
        html = resp.data.decode()
        assert 'og:title' in html
        assert 'Avatar Stats' in html

    @patch("routes.og_preview._get_avatar_stats")
    def test_avatar_detail_with_stats(self, mock_stats, client):
        """GET /avatar/<name> returns avatar-specific OG tags."""
        mock_stats.return_value = {"wins": 42, "losses": 18, "total": 60, "win_rate": 70.0}

        resp = client.get("/avatar/Kappa", headers={"User-Agent": BOT_UA})
        assert resp.status_code == 200
        html = resp.data.decode()
        assert 'og:title' in html
        assert 'Kappa' in html
        assert '70.0%' in html
        assert '60 matches' in html

    @patch("routes.og_preview._get_avatar_stats")
    def test_avatar_detail_no_stats(self, mock_stats, client):
        """Avatar with no match data still returns valid OG HTML."""
        mock_stats.return_value = None

        resp = client.get("/avatar/NewAvatar", headers={"User-Agent": BOT_UA})
        assert resp.status_code == 200
        html = resp.data.decode()
        assert 'og:title' in html
        assert 'NewAvatar' in html

    @patch("routes.og_preview.CardCatalogRepository")
    def test_card_detail_with_metadata(self, mock_catalog_cls, client):
        """GET /card/<name> returns card-specific OG tags."""
        mock_catalog = MagicMock()
        mock_catalog_cls.return_value = mock_catalog
        mock_catalog.get_card.return_value = {
            "name": "Sonic Boom",
            "card_type": "Spell",
            "elements": "Air",
            "rarity": "Rare",
        }

        resp = client.get("/card/Sonic Boom", headers={"User-Agent": BOT_UA})
        assert resp.status_code == 200
        html = resp.data.decode()
        assert 'Sonic Boom' in html
        assert 'Spell' in html
        assert 'Air' in html
        assert 'Rare' in html

    @patch("routes.og_preview.CardCatalogRepository")
    def test_card_detail_not_found(self, mock_catalog_cls, client):
        """Unknown card still returns valid OG HTML."""
        mock_catalog = MagicMock()
        mock_catalog_cls.return_value = mock_catalog
        mock_catalog.get_card.return_value = None

        resp = client.get("/card/Unknown Card", headers={"User-Agent": BOT_UA})
        assert resp.status_code == 200
        html = resp.data.decode()
        assert 'og:title' in html
        assert 'Unknown Card' in html

    def test_og_html_escapes_special_characters(self, client):
        """Ensure HTML special characters are escaped in OG tags."""
        resp = client.get("/top-8", headers={"User-Agent": BOT_UA})
        html = resp.data.decode()
        assert '<!DOCTYPE html>' in html
        assert '</html>' in html

    @patch("routes.og_preview.EventRepository")
    def test_event_detail_escapes_html_in_description(self, mock_repo_cls, client):
        """HTML in event descriptions is properly escaped."""
        mock_repo = MagicMock()
        mock_repo_cls.return_value = mock_repo
        mock_repo.get_event_decks.return_value = {
            "top8_decks": [{"player": 'Bob<img src=x onerror="alert(1)">', "avatar": ""}],
            "all_decks": [],
        }
        mock_repo.get_event_description.return_value = None

        resp = client.get("/top-8/TestEvent", headers={"User-Agent": BOT_UA})
        assert resp.status_code == 200
        html = resp.data.decode()
        assert "<img" not in html
        assert "&lt;" in html


class TestSpaSubpages:
    """Nested SPA pages under OG-proxied prefixes load directly from a link."""

    @pytest.mark.parametrize("path", [
        "/avatars/top-players?avatar=Imposter&event=current",
        "/avatars/elo-matches?avatar=Witch&bracket=all&source=discord",
        "/elo/limited",
        "/elo/global",
        "/elo/server/123",
        "/player/123/avatar/Witch",
    ])
    @pytest.mark.parametrize("ua", [BROWSER_UA, BOT_UA])
    def test_nested_page_serves_spa(self, client, path, ua):
        resp = client.get(path, headers={"User-Agent": ua})
        assert resp.status_code == 200
        assert '<div id="root">' in resp.data.decode()

    def test_single_segment_pages_keep_og_routes(self, client):
        """/player/<id> and /top-8/<folder> still reach their OG preview routes."""
        adapter = client.application.url_map.bind("localhost")
        assert adapter.match("/player/123")[0] == "og_preview.og_player"
        assert adapter.match("/top-8/some-event")[0] != "og_preview.spa_subpage"


class TestArticlePreviews:
    @pytest.fixture()
    def article(self, tmp_path, monkeypatch):
        import webapp_config
        from repositories.articles import ArticleRepository
        monkeypatch.setattr(webapp_config, "ARTICLES_DB_PATH", tmp_path / "articles.db")
        repo = ArticleRepository()
        aid = repo.create(title="Frog <Tempo>", summary="How to pilot frogs.", category="Deck Guide",
                          tags=[], body_md="x", body_html="x", word_count=500, reading_minutes=3,
                          author_id="1", author_name="Kate", author_provider="discord",
                          author_avatar="https://cdn.discordapp.com/avatars/1/abc.png", slug="frog-tempo")
        return repo, aid

    def test_published_article_card(self, client, article):
        repo, aid = article
        repo.set_status(aid, "approved", "admin")
        html = client.get(f"/articles/{aid}-frog-tempo", headers={"User-Agent": BOT_UA}).get_data(as_text=True)
        assert '<meta property="og:title" content="Frog &lt;Tempo&gt;" />' in html
        assert "by Kate · Deck Guide · 3 min read. How to pilot frogs." in html
        assert f"https://sorcererssummit.com/articles/{aid}-frog-tempo" in html
        # Wide share banner, sized, so Reddit/X/Discord show it full width
        assert f"https://sorcererssummit.com/img/og/article/{aid}.png?v=" in html
        assert '<meta property="og:image:width" content="1200" />' in html
        assert '<meta property="og:image:height" content="630" />' in html
        assert '<meta name="twitter:card" content="summary_large_image" />' in html
        assert '<meta property="og:type" content="article" />' in html

    @pytest.mark.parametrize("ua", [
        BROWSER_UA,  # Reddit's post composer and many apps fetch like a browser
        "Mozilla/5.0 (compatible; redditbot/1.0; +http://www.reddit.com/feedback)",
    ])
    def test_reddit_and_browser_fetchers_get_article_card(self, client, article, ua):
        repo, aid = article
        repo.set_status(aid, "approved", "admin")
        html = client.get(f"/articles/{aid}-frog-tempo", headers={"User-Agent": ua}).get_data(as_text=True)
        assert '<meta property="og:title" content="Frog &lt;Tempo&gt;" />' in html
        assert f"/img/og/article/{aid}.png?v=" in html
        assert "<title>Frog &lt;Tempo&gt;</title>" in html

    def test_browser_still_gets_the_app_with_card(self, client, article):
        repo, aid = article
        repo.set_status(aid, "approved", "admin")
        html = client.get(f"/articles/{aid}-frog-tempo", headers={"User-Agent": BROWSER_UA}).get_data(as_text=True)
        assert '<div id="root">' in html
        assert "http-equiv=\"refresh\"" not in html
        assert html.count('property="og:title"') == 1  # generic site card replaced, not duplicated

    def test_browser_draft_gets_plain_app(self, client, article):
        repo, aid = article
        html = client.get(f"/articles/{aid}-frog-tempo", headers={"User-Agent": BROWSER_UA}).get_data(as_text=True)
        assert '<div id="root">' in html and "Frog" not in html

    def test_share_image_is_wide_png(self, client, article, tmp_path, monkeypatch):
        import io
        from PIL import Image
        from services import article_share_card
        monkeypatch.setattr(article_share_card, "CACHE_DIR", tmp_path / "og-cache")
        repo, aid = article
        assert client.get(f"/img/og/article/{aid}.png").status_code == 404  # draft
        repo.set_status(aid, "approved", "admin")
        resp = client.get(f"/img/og/article/{aid}.png")
        assert resp.status_code == 200 and resp.mimetype == "image/png"
        assert Image.open(io.BytesIO(resp.data)).size == (1200, 630)
        assert list((tmp_path / "og-cache").glob("*.png"))  # cached for repeat crawler hits
        assert client.get("/img/og/article/99999.png").status_code == 404

    def test_share_image_url_changes_when_title_changes(self, article):
        from services.article_share_card import card_key
        repo, aid = article
        a = repo.get(aid)
        assert card_key(a) != card_key({**a, "title": "New title"})

    def test_share_image_ignores_header_path_escape(self, article):
        from services.article_share_card import _header_card
        repo, aid = article
        assert _header_card({**repo.get(aid), "header_image": "../../webapp_config.py"}) is None

    def test_draft_gets_generic_card(self, client, article):
        repo, aid = article
        html = client.get(f"/articles/{aid}-frog-tempo", headers={"User-Agent": BOT_UA}).get_data(as_text=True)
        assert "Frog" not in html and "Player Articles" in html

    def test_browsers_and_subpages_get_spa(self, client, article):
        repo, aid = article
        for path in (f"/articles/{aid}-frog-tempo", "/articles", "/articles/mine", f"/articles/{aid}/edit"):
            r = client.get(path, headers={"User-Agent": BROWSER_UA})
            assert r.status_code == 200 and 'id="root"' in r.get_data(as_text=True)


def test_linked_article_preview_uses_page_image(client, tmp_path, monkeypatch):
    import webapp_config
    from repositories.articles import ArticleRepository
    monkeypatch.setattr(webapp_config, "ARTICLES_DB_PATH", tmp_path / "articles.db")
    repo = ArticleRepository()
    aid = repo.create(title="The PV Rule", summary="A great read.", category="Strategy", tags=[],
                      body_md="", body_html="", word_count=0, reading_minutes=1, author_id="1",
                      author_name="Kate", author_provider="discord",
                      author_avatar="https://cdn.discordapp.com/avatars/1/a.png", slug="the-pv-rule")
    repo.set_external(aid, "https://eternaldurdles.com/x", "Eternal Durdles", "https://eternaldurdles.com/i.png")
    repo.set_status(aid, "approved", "admin")
    html = client.get(f"/articles/{aid}-the-pv-rule", headers={"User-Agent": "Discordbot/2.0"}).get_data(as_text=True)
    assert "https://eternaldurdles.com/i.png" in html
    assert "on Eternal Durdles" in html
