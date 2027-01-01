"""Wide link-preview banners for every page (services/page_share_card)."""

import io

import pytest
from PIL import Image

import routes.og_preview as og_preview
from services import page_share_card

BOT_UA = "Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)"
BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


@pytest.fixture(autouse=True)
def _stub_spa_build(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text(
        '<!doctype html><html><head><title>Sorcerers Summit</title>'
        '<meta property="og:title" content="Sorcerers Summit" />'
        '<meta name="twitter:card" content="summary_large_image" /></head>'
        '<body><div id="root"></div></body></html>')
    monkeypatch.setattr(og_preview, "_SPA_DIR", str(dist))
    monkeypatch.setattr(page_share_card, "CACHE_DIR", tmp_path / "og-pages")


@pytest.mark.parametrize("path, title, image", [
    ("/", "Sorcerers Summit", "/img/og/page/page/home.png?v="),
    ("/store", "Summit Store — Sorcerers Summit", "/img/og/page/page/store.png?v="),
    ("/store/p/abc", "Summit Store — Sorcerers Summit", "/img/og/page/page/store.png?v="),
    ("/fun-stats", "Fun Stats — Sorcerers Summit", "/img/og/page/page/fun-stats.png?v="),
    ("/elo/limited", "Limited Leaderboard — Sorcerers Summit", "/img/og/page/page/elo~limited.png?v="),
    ("/articles", "Player Articles — Sorcerers Summit", "/img/og/page/page/articles.png?v="),
    ("/deck-builder", "Deck Builder — Sorcerers Summit", "/img/og/page/page/deck-builder.png?v="),
])
def test_bots_get_a_wide_banner_on_every_page(client, path, title, image):
    html = client.get(path, headers={"User-Agent": BOT_UA}).get_data(as_text=True)
    assert f'<meta property="og:title" content="{title}" />' in html
    assert f'content="https://sorcererssummit.com{image}' in html
    assert '<meta name="twitter:card" content="summary_large_image" />' in html
    assert '<meta property="og:image:width" content="1200" />' in html


def test_browsers_still_get_the_app_with_one_set_of_tags(client):
    html = client.get("/store", headers={"User-Agent": BROWSER_UA}).get_data(as_text=True)
    assert '<div id="root">' in html
    assert html.count('property="og:title"') == 1 and html.count('name="twitter:card"') == 1


def test_no_page_falls_back_to_the_square_logo(client):
    html = client.get("/top-8", headers={"User-Agent": BOT_UA}).get_data(as_text=True)
    assert "favicon-512" not in html and "/img/og/page/page/top-8.png" in html


@pytest.mark.parametrize("name", ["home", "store", "elo~limited", "decks"])
def test_page_banner_is_wide_png_and_cached(client, tmp_path, name):
    resp = client.get(f"/img/og/page/page/{name}.png")
    assert resp.status_code == 200 and resp.mimetype == "image/png"
    assert Image.open(io.BytesIO(resp.data)).size == (1200, 630)
    assert list((tmp_path / "og-pages").glob("*.png"))


@pytest.mark.parametrize("url", [
    "/img/og/page/page/not-a-page.png",
    "/img/og/page/nope/store.png",
    "/img/og/page/avatar/Any%20text%20you%20like.png",
    "/img/og/page/card/Any%20text%20you%20like.png",
    "/img/og/page/meta-report/hello.png",
    "/img/og/page/player/999999999.png",
    "/img/og/page/event/..%2F..%2Fetc.png",
])
def test_banners_only_for_real_pages(client, url):
    """Nobody can get a Summit-branded image with their own text on it."""
    assert client.get(url).status_code == 404


def test_banner_text_and_key():
    b = page_share_card.banner("Card stats", "Lightning Bolt — Sorcerers Summit", "Magic", "Lightning Bolt")
    assert b["title"] == "Lightning Bolt"
    assert page_share_card.banner_key(b) != page_share_card.banner_key({**b, "subtitle": "Air"})
    png = page_share_card.render({**b, "subtitle": "word " * 60})  # long text is cut, not overflowing
    assert Image.open(io.BytesIO(png)).size == (1200, 630)


# ---------------------------------------------------------------------------
# Store items
# ---------------------------------------------------------------------------

@pytest.fixture()
def store(tmp_path, monkeypatch):
    import webapp_config
    from repositories.store import StoreRepository
    path = tmp_path / "store.db"
    monkeypatch.setattr(StoreRepository.__init__, "__defaults__", (path,))
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    Image.new("RGB", (1200, 800), (200, 40, 40)).save(uploads / "pack.png")
    monkeypatch.setattr(webapp_config, "STORE_UPLOADS_DIR", uploads)
    repo = StoreRepository(path)
    pid = repo.create_product(sku="HORNS", name="Horns of Behemoth Pack", price_cents=599,
                              description="Two token cards", stock_quantity=3,
                              images=["/static/uploads/store/pack.png"])
    return repo, pid


def test_store_item_link_shows_the_item(client, store):
    _, pid = store
    for ua in (BOT_UA, BROWSER_UA):
        html = client.get(f"/store?item={pid}", headers={"User-Agent": ua}).get_data(as_text=True)
        assert '<meta property="og:title" content="Horns of Behemoth Pack — Sorcerers Summit" />' in html
        assert "$5.99" in html
        assert f"/img/og/page/store/{pid}.png?v=" in html
    resp = client.get(f"/img/og/page/store/{pid}.png")
    assert resp.status_code == 200
    img = Image.open(io.BytesIO(resp.data)).convert("RGB")
    assert img.size == (1200, 630)
    # The product photo (red) is drawn on the right
    assert img.getpixel((900, 315))[0] > 150


def test_store_without_item_is_the_store_card(client, store):
    html = client.get("/store", headers={"User-Agent": BOT_UA}).get_data(as_text=True)
    assert "Summit Store — Sorcerers Summit" in html


def test_hidden_and_private_items_never_preview_by_id(client, store):
    repo, pid = store
    repo.set_private(pid, True)
    html = client.get(f"/store?item={pid}", headers={"User-Agent": BOT_UA}).get_data(as_text=True)
    assert "Horns" not in html
    assert client.get(f"/img/og/page/store/{pid}.png").status_code == 404
    # ...but the private listing's own link does
    token = repo.get_product(pid)["private_token"]
    html = client.get(f"/store/p/{token}", headers={"User-Agent": BOT_UA}).get_data(as_text=True)
    assert "Horns of Behemoth Pack" in html
    assert client.get(f"/img/og/page/store-p/{token}.png").status_code == 200
    assert client.get("/img/og/page/store-p/nope.png").status_code == 404


def test_store_photo_must_be_a_store_upload():
    from services.page_share_card import _photo_image
    assert _photo_image("/static/uploads/store/../../../etc/passwd") is None
    assert _photo_image("https://example.com/x.png") is None


def test_tiles_and_elements_render():
    b = page_share_card.banner("Card stats", "Lightning Bolt", "Magic", tiles=[("2", "cost"), ("Magic", "type")],
                               elements=["Air", "fire", "nonsense"])
    assert [e for e, _ in b["elements"]] == ["air", "fire"]
    assert Image.open(io.BytesIO(page_share_card.render(b))).size == (1200, 630)
