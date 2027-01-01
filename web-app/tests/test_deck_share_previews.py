"""Link previews (embeds) for deck builder decks: /decks/<id> and builder links."""

import io

import pytest
from PIL import Image

import routes.og_preview as og_preview
import webapp_config
from repositories.deck_builder_repo import DeckBuilderRepository
from services import deck_share_card

BOT_UA = "Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)"
BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"

MAIN = [
    {"name": "Pit Vipers", "type": "Minion", "cost": 2, "quantity": 4},
    {"name": "Dragonlord's Lair", "type": "Magic", "cost": 6, "quantity": 2},
    {"name": "Grey Wolves", "type": "Minion", "cost": 3, "quantity": 4},
    {"name": "Lone Tower", "type": "Site", "quantity": 30},
]


@pytest.fixture(autouse=True)
def _stub_spa_build(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text(
        '<!doctype html><html><head><title>Sorcerers Summit</title>'
        '<meta property="og:title" content="Sorcerers Summit" /></head><body><div id="root"></div></body></html>')
    monkeypatch.setattr(og_preview, "_SPA_DIR", str(dist))
    monkeypatch.setattr(deck_share_card, "CACHE_DIR", tmp_path / "og-decks")


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    path = tmp_path / "deck_builder.db"
    monkeypatch.setattr(webapp_config, "DECK_BUILDER_DB_PATH", path)
    import migrations.create_deck_builder_tables as mig
    import repositories.deck_builder_repo as repo_mod
    monkeypatch.setattr(mig, "DECK_BUILDER_DB_PATH", path)
    monkeypatch.setattr(repo_mod, "DECK_BUILDER_DB_PATH", path)
    mig.create_deck_builder_tables()
    return DeckBuilderRepository(path)


def _save(repo, public=True, name="Wolf <Pack>"):
    return repo.save_deck("123", name, MAIN, [{"name": "Frog", "type": "Minion", "quantity": 2}], {},
                          avatar={"name": "Dragonlord"}, is_public=public)


def test_public_deck_card_for_discord(client, repo):
    did = _save(repo)
    html = client.get(f"/decks/{did}", headers={"User-Agent": BOT_UA}).get_data(as_text=True)
    assert '<meta property="og:title" content="Wolf &lt;Pack&gt;" />' in html
    assert "Dragonlord" in html and "10 Spellbook, 30 Atlas, 2 Collection" in html
    assert f"https://sorcererssummit.com/img/og/deck/{did}.png?v=" in html
    assert '<meta name="twitter:card" content="summary_large_image" />' in html
    assert f'content="https://sorcererssummit.com/decks/{did}"' in html


def test_builder_link_gets_the_same_card(client, repo):
    did = _save(repo)
    for ua in (BOT_UA, BROWSER_UA):
        html = client.get(f"/deck-builder/build?deck={did}", headers={"User-Agent": ua}).get_data(as_text=True)
        assert '<meta property="og:title" content="Wolf &lt;Pack&gt;" />' in html
        assert f"/img/og/deck/{did}.png?v=" in html
    # Browsers still get the app, with the generic site tags swapped out
    assert '<div id="root">' in html and html.count('property="og:title"') == 1


def test_private_deck_shows_only_avatar_and_elements(client, repo):
    """A private deck's link shows its Avatar and element mix, never its name or cards."""
    did = _save(repo, public=False)
    for path in (f"/decks/{did}", f"/deck-builder/build?deck={did}"):
        for ua in (BOT_UA, BROWSER_UA):
            html = client.get(path, headers={"User-Agent": ua}).get_data(as_text=True)
            assert "Wolf" not in html and "Pit Vipers" not in html and "Grey Wolves" not in html
            assert "Dragonlord deck" in html
            assert f"/img/og/page/deck/{did}.png?v=" in html
    assert client.get(f"/img/og/deck/{did}.png").status_code == 404
    resp = client.get(f"/img/og/page/deck/{did}.png")
    assert resp.status_code == 200 and resp.mimetype == "image/png"


def test_private_deck_plain_when_switched_off(client, repo, monkeypatch):
    monkeypatch.setattr(og_preview, "PRIVATE_DECK_DETAIL", False)
    did = _save(repo, public=False)
    html = client.get(f"/decks/{did}", headers={"User-Agent": BOT_UA}).get_data(as_text=True)
    assert "Dragonlord" not in html and "Sorcery Deck" in html
    assert client.get(f"/img/og/page/deck/{did}.png").status_code == 404


def test_public_deck_never_uses_the_private_banner(client, repo):
    did = _save(repo)
    assert client.get(f"/img/og/page/deck/{did}.png").status_code == 404


def test_numeric_row_ids_never_preview(client, repo):
    _save(repo)
    html = client.get("/decks/1", headers={"User-Agent": BOT_UA}).get_data(as_text=True)
    assert "Wolf" not in html
    assert client.get("/img/og/deck/1.png").status_code == 404


def test_other_builder_pages_are_the_app(client, repo):
    for path in ("/deck-builder", "/deck-builder/new", "/deck-builder/build"):
        resp = client.get(path, headers={"User-Agent": BROWSER_UA})
        assert resp.status_code == 200 and '<div id="root">' in resp.get_data(as_text=True)


def test_share_image_is_wide_png_and_cached(client, repo, tmp_path):
    did = _save(repo)
    resp = client.get(f"/img/og/deck/{did}.png")
    assert resp.status_code == 200 and resp.mimetype == "image/png"
    assert Image.open(io.BytesIO(resp.data)).size == (1200, 630)
    assert list((tmp_path / "og-decks").glob("*.png"))


def test_key_cards_most_copies_then_cost():
    deck = {"mainboard": MAIN}
    assert deck_share_card.key_cards(deck) == ["Grey Wolves", "Pit Vipers"]
    assert deck_share_card.key_cards(deck, 3)[2] == "Dragonlord's Lair"


def test_image_url_changes_when_the_deck_changes(repo):
    did = _save(repo)
    deck = repo.get_any_deck(did)
    assert deck_share_card.card_key(deck) != deck_share_card.card_key({**deck, "name": "New name"})


def test_element_shares_from_thresholds():
    deck = {"mainboard": [
        {"name": "A", "type": "Minion", "quantity": 4, "thresholds": {"fire": 2}},
        {"name": "B", "type": "Magic", "quantity": 2, "air_threshold": 1},
        {"name": "Site", "type": "Site", "quantity": 30, "thresholds": {"water": 1}},  # sites don't count
    ]}
    assert deck_share_card.element_shares(deck, meta={}) == [("fire", 80), ("air", 20)]
    assert deck_share_card.element_line({"mainboard": deck["mainboard"][:1]}) == "Fire 100%"


def test_element_shares_fill_in_from_catalog():
    deck = {"mainboard": [{"name": "Pit Vipers", "type": "Minion", "quantity": 4}]}
    meta = {"pit vipers": {"thresholds": {"fire": 1}}}
    assert deck_share_card.element_shares(deck, meta=meta) == [("fire", 100)]


def test_card_description_lists_elements(client, repo):
    main = [{**c, "thresholds": {"fire": 1}} if c["type"] != "Site" else c for c in MAIN]
    did = repo.save_deck("123", "Burn", main, [], {}, avatar={"name": "Dragonlord"}, is_public=True)
    html = client.get(f"/decks/{did}", headers={"User-Agent": BOT_UA}).get_data(as_text=True)
    assert "Fire 100%" in html
