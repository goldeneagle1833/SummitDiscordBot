"""Wide (1200x630) share images for every other page of the site.

Discord, Reddit, X, Bluesky, iMessage and friends show a link's og:image as a
picture next to (or above) the link. Most pages used to send the square site
logo, which those apps show as a small cropped icon. This draws a proper wide
banner in the same look as the article and deck banners: a gold kicker
("META REPORT", "AVATAR"...), the page title and a short line under it on the
left, and on the right a card picture (an Avatar, a card) or the Summit
mountain logo.

Only text the server picked goes on an image: the image routes rebuild the
banner from the page's own data, so a link can't be made to draw anything
else. Images are cached on disk, keyed on everything drawn.
"""

from __future__ import annotations

import hashlib
import io
import logging
import tempfile
from pathlib import Path

from PIL import ImageDraw

from services.article_share_card import (
    GOLD, HEIGHT, MUTED, TEXT, WIDTH, _SANS_FONT,
    _background, _fit_title, _font, _paste_card, _paste_logo, _wrap,
)

logger = logging.getLogger(__name__)

CACHE_DIR = Path(tempfile.gettempdir()) / "summit-web-cache" / "og-pages"
_VERSION = "1"  # bump when the layout changes so old cached images are redrawn

SUFFIX = " — Sorcerers Summit"


def banner(kicker: str, title: str, subtitle: str = "", art: str | None = None) -> dict:
    """What a page banner shows. ``art`` is a card name whose picture goes on
    the right (an Avatar, a card); without one the Summit logo is drawn."""
    if title.endswith(SUFFIX):
        title = title[: -len(SUFFIX)]
    return {"kicker": kicker or "SORCERERS SUMMIT", "title": title or "Sorcerers Summit",
            "subtitle": subtitle or "", "art": art or ""}


def banner_key(b: dict) -> str:
    """Short hash of everything the image shows (used for cache + ?v=)."""
    parts = [_VERSION, b.get("kicker") or "", b.get("title") or "",
             b.get("subtitle") or "", b.get("art") or ""]
    return hashlib.sha1("\x1f".join(parts).encode()).hexdigest()[:12]


def _art_image(name: str):
    if not name:
        return None
    from services.deck_share_card import _card_image
    try:
        return _card_image(name)
    except Exception:
        logger.exception("Page share card art failed for %s", name)
        return None


def render(b: dict) -> bytes:
    """Draw the share banner and return PNG bytes."""
    img = _background()
    art = _art_image(b.get("art") or "")
    if art is not None:
        text_right = WIDTH - 64 - _paste_card(img, art) - 48
    else:
        _paste_logo(img)
        text_right = WIDTH - 60 - 420 - 32
    draw = ImageDraw.Draw(img)
    left = 64
    max_w = text_right - left

    draw.rectangle((left, 70, left + 6, 100), fill=GOLD)
    kicker_font = _font(_SANS_FONT, 26, 700)
    kicker = (b.get("kicker") or "").upper()
    while kicker and draw.textlength(kicker, font=kicker_font) > max_w - 20:
        kicker = kicker[:-1]
    draw.text((left + 20, 70), kicker, font=kicker_font, fill=GOLD)

    title_top, title_bottom = 128, 400
    font, lines, line_h = _fit_title(draw, b.get("title") or "Sorcerers Summit", max_w,
                                     title_bottom - title_top)
    y = title_top
    for line in lines:
        draw.text((left, y), line, font=font, fill=TEXT)
        y += line_h

    # Short line under the title (2 lines at most). Nothing goes in the bottom
    # ~15%: Reddit lays the site name over that strip of the image.
    subtitle = b.get("subtitle") or ""
    if subtitle:
        sub_font = _font(_SANS_FONT, 28, 500)
        sub_lines = _wrap(draw, subtitle, sub_font, max_w)
        if len(sub_lines) > 2:
            sub_lines = sub_lines[:2]
            last = sub_lines[1]
            while last and draw.textlength(last + "…", font=sub_font) > max_w:
                last = last.rsplit(" ", 1)[0] if " " in last else last[:-1]
            sub_lines[1] = last + "…"
        sub_y = min(max(y + 30, 300), 470 - 40 * len(sub_lines))
        draw.rectangle((left, sub_y - 14, left + 80, sub_y - 11), fill=GOLD)
        for line in sub_lines:
            draw.text((left, sub_y + 6), line, font=sub_font, fill=MUTED)
            sub_y += 40

    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()


def get_png(b: dict) -> bytes:
    """Cached PNG for this banner."""
    path = CACHE_DIR / f"{banner_key(b)}.png"
    try:
        if path.is_file():
            return path.read_bytes()
    except OSError:
        pass
    data = render(b)
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
    except OSError:
        logger.warning("Could not cache page share card %s", path)
    return data
