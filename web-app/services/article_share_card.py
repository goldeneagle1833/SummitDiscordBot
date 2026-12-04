"""Wide (1200x630) share images for player articles.

Reddit, Discord, X, Bluesky and friends show a link's og:image as a wide
banner. The site logo is square, so on its own it gets cropped badly. This
draws a proper banner per article: the title, author and category on the
left, and on the right the card the author picked as the article's header
(card art the site already shows on that article) or the Summit mountain
logo when there isn't one.

Images are cached on disk, keyed on everything drawn, so an edit to the
article makes a fresh image and repeat crawler hits cost nothing.
"""

from __future__ import annotations

import hashlib
import io
import logging
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import webapp_config

logger = logging.getLogger(__name__)

WIDTH, HEIGHT = 1200, 630
CACHE_DIR = Path(tempfile.gettempdir()) / "summit-web-cache" / "og-articles"
_VERSION = "2"  # bump when the layout changes so old cached images are redrawn

_FONTS = webapp_config.STATIC_DIR / "fonts"
_TITLE_FONT = _FONTS / "Almendra-Bold.ttf"
_SANS_FONT = _FONTS / "Figtree-Variable.ttf"
_LOGO = webapp_config.STATIC_DIR / "images" / "summit-logo-hero.png"

BG_TOP = (22, 33, 63)       # brand panel blue
BG_BOTTOM = (13, 17, 23)    # site background
GOLD = (255, 215, 0)
TEXT = (240, 246, 252)
MUTED = (168, 188, 240)     # brand sky


def card_key(article: dict) -> str:
    """Short hash of everything the image shows (used for cache + ?v=)."""
    parts = [_VERSION, str(article.get("id")), article.get("title") or "",
             article.get("author_name") or "", article.get("category") or "",
             str(article.get("reading_minutes") or ""), article.get("header_image") or "",
             article.get("external_site") or "", article.get("external_url") or ""]
    return hashlib.sha1("\x1f".join(parts).encode()).hexdigest()[:12]


def _font(path: Path, size: int, weight: int | None = None) -> ImageFont.FreeTypeFont:
    try:
        font = ImageFont.truetype(str(path), size)
        if weight is not None:
            try:
                font.set_variation_by_axes([weight])
            except Exception:
                pass
        return font
    except Exception:
        logger.warning("Share card font missing: %s", path)
        return ImageFont.load_default(size)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    words, lines, line = text.split(), [], ""
    for word in words:
        test = f"{line} {word}".strip()
        if draw.textlength(test, font=font) <= max_width or not line:
            line = test
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def _fit_title(draw, title: str, max_width: int, max_height: int):
    """Biggest title size (down to 40px) that fits in 4 lines; else ellipsis."""
    for size in range(76, 39, -4):
        font = _font(_TITLE_FONT, size)
        lines = _wrap(draw, title, font, max_width)
        line_h = int(size * 1.12)
        if len(lines) <= 4 and len(lines) * line_h <= max_height:
            return font, lines, line_h
    font = _font(_TITLE_FONT, 40)
    lines = _wrap(draw, title, font, max_width)[:4]
    while lines and draw.textlength(lines[-1] + "…", font=font) > max_width:
        lines[-1] = lines[-1].rsplit(" ", 1)[0] if " " in lines[-1] else lines[-1][:-1]
    if lines:
        lines[-1] += "…"
    return font, lines, int(40 * 1.12)


def _background() -> Image.Image:
    img = Image.new("RGB", (WIDTH, HEIGHT), BG_BOTTOM)
    top = Image.new("RGB", (WIDTH, HEIGHT), BG_TOP)
    mask = Image.linear_gradient("L").resize((WIDTH, HEIGHT)).rotate(180)
    img.paste(top, (0, 0), mask)
    return img


def _rounded(im: Image.Image, radius: int) -> Image.Image:
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, im.width - 1, im.height - 1), radius, fill=255)
    out = im.convert("RGBA")
    out.putalpha(mask)
    return out


def _header_card(article: dict) -> Image.Image | None:
    name = article.get("header_image")
    if not name:
        return None
    base = Path(webapp_config.CARD_IMAGES_DIR).resolve()
    path = (base / name).resolve()
    if base not in path.parents or not path.is_file():
        return None
    try:
        return Image.open(path).convert("RGB")
    except Exception:
        logger.exception("Could not open header card %s", name)
        return None


def _paste_card(img: Image.Image, card: Image.Image) -> int:
    """Card art, upright, with a soft shadow, on the right."""
    h = 520
    w = round(card.width * h / card.height)
    if w > 420:  # landscape cards (sites): cap the width instead
        w, h = 420, round(card.height * 420 / card.width)
    card = _rounded(card.resize((w, h), Image.LANCZOS), 18)
    x, y = WIDTH - 64 - w, (HEIGHT - h) // 2
    shadow = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((x + 8, y + 14, x + w + 8, y + h + 14), 18, fill=(0, 0, 0, 170))
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    img.paste(shadow, (0, 0), shadow)
    img.paste(card, (x, y), card)
    return w


def _paste_logo(img: Image.Image) -> None:
    """Summit mountain logo on the right when the article has no header card."""
    try:
        logo = Image.open(_LOGO).convert("RGB")
    except Exception:
        return
    w = 420
    h = round(logo.height * w / logo.width)
    logo = logo.resize((w, h), Image.LANCZOS)
    # The logo is drawn on near-black: key that out so it sits on the banner.
    mask = logo.convert("L").point(lambda v: 0 if v < 28 else min(255, (v - 28) * 6))
    img.paste(logo, (WIDTH - 60 - w, (HEIGHT - h) // 2), mask.filter(ImageFilter.GaussianBlur(0.6)))


def render(article: dict) -> bytes:
    """Draw the share banner and return PNG bytes."""
    img = _background()
    draw = ImageDraw.Draw(img)

    card = _header_card(article)
    if card is not None:
        text_right = WIDTH - 64 - _paste_card(img, card) - 48
    else:
        _paste_logo(img)
        text_right = WIDTH - 60 - 420 - 32
    left = 64
    max_w = text_right - left

    # Kicker: PLAYER ARTICLE · CATEGORY
    kicker = "PLAYER ARTICLE"
    if article.get("category"):
        kicker += f"  ·  {article['category'].upper()}"
    draw.rectangle((left, 70, left + 6, 100), fill=GOLD)
    draw.text((left + 20, 70), kicker, font=_font(_SANS_FONT, 26, 700), fill=GOLD)

    # Title
    title_top, title_bottom = 128, 450
    font, lines, line_h = _fit_title(draw, article.get("title") or "Player Article", max_w,
                                     title_bottom - title_top)
    y = title_top
    for line in lines:
        draw.text((left, y), line, font=font, fill=TEXT)
        y += line_h

    # Byline, just under the title. Nothing goes in the bottom ~15%: Reddit
    # lays the site name over that strip of the image.
    byline = f"by {article.get('author_name') or 'a Summit player'}"
    if article.get("external_url"):
        byline += f"  ·  on {article.get('external_site') or 'another site'}"
    elif article.get("reading_minutes"):
        byline += f"  ·  {article['reading_minutes']} min read"
    by_font = _font(_SANS_FONT, 30, 500)
    by_lines = _wrap(draw, byline, by_font, max_w)[:1]
    by_y = min(max(y + 36, 330), 470)
    draw.rectangle((left, by_y - 14, left + 80, by_y - 11), fill=GOLD)
    draw.text((left, by_y + 6), by_lines[0] if by_lines else byline, font=by_font, fill=MUTED)

    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()


def get_png(article: dict) -> bytes:
    """Cached PNG for this article's current title/author/header."""
    path = CACHE_DIR / f"{article.get('id')}-{card_key(article)}.png"
    try:
        if path.is_file():
            return path.read_bytes()
    except OSError:
        pass
    data = render(article)
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
    except OSError:
        logger.warning("Could not cache article share card %s", path)
    return data
