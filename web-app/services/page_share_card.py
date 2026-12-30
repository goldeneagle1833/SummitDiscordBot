"""Wide (1200x630) share images for every other page of the site.

Discord, Reddit, X, Bluesky, iMessage and friends show a link's og:image as a
picture next to (or above) the link. This draws a proper wide banner in the
same family as the article and deck banners:

- left: a gold kicker ("META REPORT", "AVATAR"...), the title, a short line,
  then up to three stat tiles ("54.2%  win rate") and element chips;
- right: the page's card (an Avatar, a card) upright, a product photo, or the
  Summit mountain logo;
- behind it all: that art blurred and darkened, or the brand gradient with a
  glow in the elements' colours.

Only text the server picked goes on an image: the image routes rebuild the
banner from the page's own data, so a link can't be made to draw anything
else. Images are cached on disk, keyed on everything drawn.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

import webapp_config
from services.article_share_card import (
    GOLD, HEIGHT, MUTED, TEXT, WIDTH, _SANS_FONT, _TITLE_FONT,
    _background, _fit_title, _font, _paste_card, _paste_logo, _rounded, _wrap,
)

logger = logging.getLogger(__name__)

CACHE_DIR = Path(tempfile.gettempdir()) / "summit-web-cache" / "og-pages"
_VERSION = "2"  # bump when the layout changes so old cached images are redrawn

SUFFIX = " — Sorcerers Summit"
_SAFE_BOTTOM = 530  # Reddit lays the site name over the bottom ~15%
_ELEMENTS = ("air", "earth", "fire", "water")


def banner(kicker: str, title: str, subtitle: str = "", art: str | None = None, *,
           photo: str | None = None, tiles: list | None = None,
           elements: list | None = None, backdrop: str | None = None) -> dict:
    """What a page banner shows.

    art      card name whose picture goes on the right (and blurred behind)
    photo    a store photo (/static/uploads/store/<file>) or guild emblem instead of a card
    backdrop a different upload blurred behind everything (a guild's banner)
    tiles    up to 3 (value, label) pairs, e.g. ("54.2%", "win rate")
    elements [(element, percent or None)], e.g. [("fire", 70), ("air", 30)]
    """
    if title.endswith(SUFFIX):
        title = title[: -len(SUFFIX)]
    els = []
    for item in elements or []:
        el, pct = (item if isinstance(item, (list, tuple)) else (item, None))
        el = str(el or "").strip().lower()
        if el in _ELEMENTS and el not in [e for e, _ in els]:
            els.append((el, pct))
    return {
        "kicker": kicker or "SORCERERS SUMMIT",
        "title": title or "Sorcerers Summit",
        "subtitle": subtitle or "",
        "art": art or "",
        "photo": photo or "",
        "tiles": [(str(v), str(lbl)) for v, lbl in (tiles or []) if v not in (None, "")][:3],
        "elements": els,
        # Only when set, so other pages' banner keys (and cached images) stay the same
        **({"backdrop": backdrop} if backdrop else {}),
    }


def banner_key(b: dict) -> str:
    """Short hash of everything the image shows (used for cache + ?v=)."""
    raw = json.dumps([_VERSION, b], sort_keys=True, default=str)
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


# ---------------------------------------------------------------------------
# Pictures
# ---------------------------------------------------------------------------

def _art_image(name: str):
    if not name:
        return None
    from services.deck_share_card import _card_image
    try:
        return _card_image(name)
    except Exception:
        logger.exception("Page share card art failed for %s", name)
        return None


def _photo_image(url: str):
    """A store upload (/static/uploads/store/<file>) or an approved group picture
    (/static/uploads/community-groups/<file>), never anything else."""
    if not url:
        return None
    for prefix, folder in (("/static/uploads/store/", webapp_config.STORE_UPLOADS_DIR),
                           ("/static/uploads/community-groups/", webapp_config.GUILD_UPLOADS_DIR)):
        if url.startswith(prefix):
            break
    else:
        return None
    base = Path(folder).resolve()
    path = (base / url[len(prefix):]).resolve()
    if base not in path.parents or not path.is_file():
        return None
    try:
        return Image.open(path).convert("RGB")
    except Exception:
        logger.exception("Could not open store photo %s", url)
        return None


def _backdrop(img: Image.Image, pic: Image.Image) -> None:
    """The picture, blurred and darkened, filling the banner, then a dark
    fade from the left so the text stays easy to read."""
    scale = max(WIDTH / pic.width, HEIGHT / pic.height)
    w, h = round(pic.width * scale), round(pic.height * scale)
    cover = pic.resize((w, h), Image.LANCZOS)
    # Card art sits in the top half of a card: aim there, not at the rules text
    top = max(0, min(h - HEIGHT, round(h * 0.18) - 40))
    cover = cover.crop(((w - WIDTH) // 2, top, (w - WIDTH) // 2 + WIDTH, top + HEIGHT))
    cover = cover.filter(ImageFilter.GaussianBlur(22))
    cover = Image.blend(Image.new("RGB", cover.size, (8, 11, 20)), cover, 0.42)
    img.paste(cover, (0, 0))
    shade = Image.new("L", (WIDTH, 1))
    for x in range(WIDTH):
        shade.putpixel((x, 0), max(0, int(225 - x * 225 / 900)))
    img.paste(Image.new("RGB", (WIDTH, HEIGHT), (10, 14, 24)), (0, 0), shade.resize((WIDTH, HEIGHT)))


def _paste_photo(img: Image.Image, photo: Image.Image) -> int:
    """Product photo on the right, rounded, with a thin gold frame + shadow.
    Returns its width."""
    max_w, max_h = 470, 420
    scale = min(max_w / photo.width, max_h / photo.height)
    w, h = round(photo.width * scale), round(photo.height * scale)
    face = _rounded(photo.resize((w, h), Image.LANCZOS), 20)
    x, y = WIDTH - 64 - w, (HEIGHT - h) // 2 - 10
    shadow = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((x + 8, y + 14, x + w + 8, y + h + 14), 20, fill=(0, 0, 0, 180))
    img.paste(shadow.filter(ImageFilter.GaussianBlur(14)), (0, 0), shadow.filter(ImageFilter.GaussianBlur(14)))
    img.paste(face, (x, y), face)
    ImageDraw.Draw(img).rounded_rectangle((x - 2, y - 2, x + w + 1, y + h + 1), 21, outline=GOLD, width=2)
    return w


def _watermark(img: Image.Image) -> None:
    try:
        from services.deck_share_card import _watermark_logo
        _watermark_logo(img, WIDTH - 300, HEIGHT // 2, width=820, strength=0.10)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Text blocks
# ---------------------------------------------------------------------------

def _tiles(img: Image.Image, left: int, y: int, max_w: int, tiles) -> int:
    """Stat tiles in a row: big value over a small label. Returns the bottom."""
    if not tiles:
        return y
    draw = ImageDraw.Draw(img)
    gap, n = 14, len(tiles)
    tile_w = min(220, (max_w - gap * (n - 1)) // n)
    label_font = _font(_SANS_FONT, 19, 600)
    h = 96
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    for i in range(n):
        x = left + i * (tile_w + gap)
        ld.rounded_rectangle((x, y, x + tile_w, y + h), 14, fill=(255, 255, 255, 22), outline=(255, 215, 0, 90), width=2)
    img.paste(layer, (0, 0), layer)
    draw = ImageDraw.Draw(img)
    for i, (value, label) in enumerate(tiles):
        x = left + i * (tile_w + gap)
        # Biggest value size that fits the tile
        for size in (44, 38, 32, 27, 23, 20):
            vf = _font(_TITLE_FONT, size)
            if draw.textlength(value, font=vf) <= tile_w - 24:
                break
        while value and draw.textlength(value, font=vf) > tile_w - 24:
            value = value[:-2] + "…" if len(value) > 2 else ""
        draw.text((x + 14, y + 10 + (44 - size) // 2), value, font=vf, fill=GOLD)
        label = label.upper()
        while label and draw.textlength(label, font=label_font) > tile_w - 24:
            label = label[:-1]
        draw.text((x + 15, y + 62), label, font=label_font, fill=MUTED)
    return y + h


def _elements(img: Image.Image, left: int, y: int, max_w: int, elements) -> int:
    if not elements:
        return y
    from services.deck_share_card import EL_COLOR, EL_NAME, _element_chips, _symbol
    draw = ImageDraw.Draw(img)
    if all(p is not None for _, p in elements):
        _element_chips(draw, left, y, max_w, elements)
        return y + 46
    # No shares (a card's elements): symbol + name chips
    x, size = left, 24
    font = _font(_SANS_FONT, size, 700)
    h = int(size * 1.9)
    for el, _ in elements:
        w = int(size * 1.8 + draw.textlength(EL_NAME[el], font=font) + size * 0.8)
        draw.rounded_rectangle((x, y, x + w, y + h), h // 2, outline=EL_COLOR[el], width=2, fill=(20, 26, 40))
        _symbol(draw, x + size, y + h / 2, size * 0.45, el)
        draw.text((x + size * 1.8, y + (h - size) / 2 - 2), EL_NAME[el], font=font, fill=EL_COLOR[el])
        x += w + 10
    return y + h


def _glow(img: Image.Image, elements) -> None:
    shares = [(el, p if p is not None else round(100 / len(elements))) for el, p in elements]
    try:
        from services.deck_share_card import _deck_glow
        _deck_glow(img, shares)
    except Exception:
        pass


# ---------------------------------------------------------------------------

def render(b: dict) -> bytes:
    """Draw the share banner and return PNG bytes."""
    img = _background()
    art = _art_image(b.get("art") or "")
    photo = _photo_image(b.get("photo") or "")
    elements = [tuple(e) for e in b.get("elements") or []]
    tiles = [tuple(t) for t in b.get("tiles") or []]

    behind = _photo_image(b.get("backdrop") or "")
    if behind is not None or art is not None or photo is not None:
        _backdrop(img, behind if behind is not None else photo if photo is not None else art)
    else:
        if elements:
            _glow(img, elements)
        _watermark(img)

    if photo is not None:
        text_right = WIDTH - 64 - _paste_photo(img, photo) - 48
    elif art is not None:
        text_right = WIDTH - 64 - _paste_card(img, art) - 48
    else:
        _paste_logo(img)
        text_right = WIDTH - 60 - 420 - 32
    draw = ImageDraw.Draw(img)
    left = 64
    max_w = text_right - left

    # Kicker
    draw.rectangle((left, 62, left + 6, 92), fill=GOLD)
    kicker_font = _font(_SANS_FONT, 26, 700)
    kicker = (b.get("kicker") or "").upper()
    while kicker and draw.textlength(kicker, font=kicker_font) > max_w - 20:
        kicker = kicker[:-1]
    draw.text((left + 20, 62), kicker, font=kicker_font, fill=GOLD)

    # Room below the title for the line, the tiles and the chips
    below = (40 * 2 if b.get("subtitle") else 0) + (120 if tiles else 0) + (66 if elements else 0)
    title_top = 112
    title_bottom = max(title_top + 90, min(340, _SAFE_BOTTOM - below))
    font, lines, line_h = _fit_title(draw, b.get("title") or "Sorcerers Summit", max_w,
                                     title_bottom - title_top)
    y = title_top
    for line in lines:
        draw.text((left, y), line, font=font, fill=TEXT)
        y += line_h

    subtitle = b.get("subtitle") or ""
    if subtitle:
        sub_font = _font(_SANS_FONT, 27, 500)
        sub_lines = _wrap(draw, subtitle, sub_font, max_w)
        room = 2 if y + 18 + 80 + (120 if tiles else 0) + (66 if elements else 0) <= _SAFE_BOTTOM else 1
        if len(sub_lines) > room:
            sub_lines = sub_lines[:room]
            last = sub_lines[-1]
            while last and draw.textlength(last + "…", font=sub_font) > max_w:
                last = last.rsplit(" ", 1)[0] if " " in last else last[:-1]
            sub_lines[-1] = last + "…"
        y += 14
        draw.rectangle((left, y, left + 80, y + 3), fill=GOLD)
        y += 16
        for line in sub_lines:
            draw.text((left, y), line, font=sub_font, fill=MUTED)
            y += 38

    if tiles and y + 22 + 96 <= _SAFE_BOTTOM:
        y = _tiles(img, left, y + 22, max_w, tiles)
    if elements and y + 20 + 46 <= _SAFE_BOTTOM:
        y = _elements(img, left, y + 20, max_w, elements)

    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()


def cached_png(key: str) -> bytes | None:
    """An image drawn earlier, by its key (the ?v= on the image URL)."""
    if not key or not key.isalnum() or len(key) != 12:
        return None
    try:
        path = CACHE_DIR / f"{key}.png"
        return path.read_bytes() if path.is_file() else None
    except OSError:
        return None


def get_png(b: dict) -> bytes:
    """Cached PNG for this banner."""
    cached = cached_png(banner_key(b))
    if cached is not None:
        return cached
    data = render(b)
    path = CACHE_DIR / f"{banner_key(b)}.png"
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
    except OSError:
        logger.warning("Could not cache page share card %s", path)
    return data
