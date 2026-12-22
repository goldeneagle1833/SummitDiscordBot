"""Wide (1200x630) share images for deck builder decks.

When a public deck link (/decks/<id>, or a /deck-builder/build?deck=<id> link
someone copied from their address bar) is pasted into Discord, Reddit, X and
friends, they show this banner: the deck name, Avatar, owner and card counts
on the left, and on the right the Avatar card with the deck's key cards fanned
behind it.

Drawn with the same look as the article banners (services/article_share_card)
and cached on disk, keyed on everything drawn, so an edit to the deck makes a
fresh image and repeat crawler hits cost nothing.
"""

from __future__ import annotations

import hashlib
import io
import logging
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

import webapp_config
from services.article_share_card import (
    GOLD, HEIGHT, MUTED, TEXT, WIDTH, _SANS_FONT,
    _background, _fit_title, _font, _paste_logo, _rounded, _wrap,
)
from utils.card_images import resolve_card_image

logger = logging.getLogger(__name__)

CACHE_DIR = Path(tempfile.gettempdir()) / "summit-web-cache" / "og-decks"
_VERSION = "1"  # bump when the layout changes so old cached images are redrawn
KEY_CARDS = 2


def _qty(card) -> int:
    try:
        return int(card.get("quantity") or card.get("qty") or 1)
    except (TypeError, ValueError, AttributeError):
        return 0


def _is_site(card: dict) -> bool:
    return "site" in str(card.get("type") or "").lower()


def _cost(card: dict) -> float:
    try:
        return float(card.get("cost") or 0)
    except (TypeError, ValueError):
        return 0.0


def avatar_name(deck: dict) -> str:
    avatar = deck.get("avatar")
    if isinstance(avatar, dict):
        return avatar.get("name") or ""
    return str(avatar or "")


def counts(deck: dict) -> dict:
    main = [c for c in deck.get("mainboard") or [] if isinstance(c, dict)]
    side = [c for c in deck.get("sideboard") or [] if isinstance(c, dict)]
    return {
        "spellbook": sum(_qty(c) for c in main if not _is_site(c)),
        "atlas": sum(_qty(c) for c in main if _is_site(c)),
        "collection": sum(_qty(c) for c in side),
    }


def key_cards(deck: dict, n: int = KEY_CARDS) -> list[str]:
    """The deck's signature spells: most copies first, then the costliest."""
    spells = [c for c in deck.get("mainboard") or [] if isinstance(c, dict) and c.get("name") and not _is_site(c)]
    spells.sort(key=lambda c: (-_qty(c), -_cost(c), c["name"]))
    seen, out = set(), []
    for c in spells:
        if c["name"] not in seen:
            seen.add(c["name"])
            out.append(c["name"])
        if len(out) == n:
            break
    return out


def count_line(deck: dict) -> str:
    n = counts(deck)
    parts = [f"{n['spellbook']} Spellbook", f"{n['atlas']} Atlas"]
    if n["collection"]:
        parts.append(f"{n['collection']} Collection")
    return "  ·  ".join(parts)


def card_key(deck: dict, owner_name: str = "") -> str:
    """Short hash of everything the image shows (used for cache + ?v=)."""
    parts = [_VERSION, str(deck.get("id")), deck.get("name") or "", avatar_name(deck),
             owner_name or "", count_line(deck), *key_cards(deck)]
    return hashlib.sha1("\x1f".join(parts).encode()).hexdigest()[:12]


def _card_image(name: str) -> Image.Image | None:
    fname = resolve_card_image(name) if name else None
    if not fname:
        return None
    base = Path(webapp_config.CARD_IMAGES_DIR).resolve()
    path = (base / fname).resolve()
    if base not in path.parents or not path.is_file():
        return None
    try:
        return Image.open(path).convert("RGB")
    except Exception:
        logger.exception("Could not open card image %s", fname)
        return None


def _paste_fan(img: Image.Image, front: Image.Image | None, back: list[Image.Image]) -> int:
    """Avatar card upright in front, key cards fanned out behind it. Returns the
    left edge of the drawing so the text stays clear of it."""
    h = 440
    shadow_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    cx, cy = WIDTH - 335, HEIGHT // 2 - 10
    # Behind cards first, each rotated a little further out.
    angles = {1: [12], 2: [16, -16]}.get(len(back), [])
    offsets = {1: [-110], 2: [-155, 155]}.get(len(back), [])
    left_edge = WIDTH
    pieces = [(c, a, dx, 0.88) for c, a, dx in zip(back, angles, offsets)]
    if front is not None:
        pieces.append((front, 0, 0, 1.0))
    for card, angle, dx, scale in pieces:
        ch = int(h * scale)
        cw = round(card.width * ch / card.height)
        if cw > ch:  # landscape art (never expected here): fit the width instead
            cw, ch = int(h * 0.72 * scale), round(card.height * int(h * 0.72 * scale) / card.width)
        face = _rounded(card.resize((cw, ch), Image.LANCZOS), 16)
        sh = Image.new("RGBA", face.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle((0, 0, cw - 1, ch - 1), 16, fill=(0, 0, 0, 170))
        if angle:
            face = face.rotate(angle, resample=Image.BICUBIC, expand=True)
            sh = sh.rotate(angle, resample=Image.BICUBIC, expand=True)
        x = cx + dx - face.width // 2
        y = cy - face.height // 2 + (abs(angle) * 2 if angle else 0)
        shadow_layer.paste(sh, (x + 8, y + 14), sh)
        layer.paste(face, (x, y), face)
        left_edge = min(left_edge, x)
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(14))
    img.paste(shadow_layer, (0, 0), shadow_layer)
    img.paste(layer, (0, 0), layer)
    return max(left_edge, 560)


def render(deck: dict, owner_name: str = "") -> bytes:
    """Draw the share banner and return PNG bytes."""
    img = _background()
    draw = ImageDraw.Draw(img)

    avatar = avatar_name(deck)
    front = _card_image(avatar)
    # Key cards that have art (skip any we have no image for)
    back = [im for im in (_card_image(n) for n in key_cards(deck, 8)) if im is not None][:KEY_CARDS]
    if front is not None or back:
        text_right = _paste_fan(img, front, back) - 40
    else:
        _paste_logo(img)
        text_right = WIDTH - 60 - 420 - 32
    draw = ImageDraw.Draw(img)
    left = 64
    max_w = text_right - left

    draw.rectangle((left, 70, left + 6, 100), fill=GOLD)
    draw.text((left + 20, 70), "SUMMIT DECK", font=_font(_SANS_FONT, 26, 700), fill=GOLD)

    title_top, title_bottom = 128, 380
    font, lines, line_h = _fit_title(draw, deck.get("name") or "Untitled deck", max_w, title_bottom - title_top)
    y = title_top
    for line in lines:
        draw.text((left, y), line, font=font, fill=TEXT)
        y += line_h

    # Avatar + owner, then the counts. Nothing in the bottom ~15%: Reddit lays
    # the site name over that strip of the image.
    line_y = min(max(y + 30, 300), 410)
    draw.rectangle((left, line_y - 14, left + 80, line_y - 11), fill=GOLD)
    who = " · ".join(p for p in [avatar, f"by {owner_name}" if owner_name else ""] if p)
    sans = _font(_SANS_FONT, 30, 600)
    small = _font(_SANS_FONT, 26, 500)
    if who:
        draw.text((left, line_y + 6), (_wrap(draw, who, sans, max_w) or [who])[0], font=sans, fill=TEXT)
        line_y += 46
    draw.text((left, line_y + 6), count_line(deck), font=small, fill=MUTED)

    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()


def get_png(deck: dict, owner_name: str = "") -> bytes:
    """Cached PNG for this deck as it is now."""
    path = CACHE_DIR / f"{deck.get('id')}-{card_key(deck, owner_name)}.png"
    try:
        if path.is_file():
            return path.read_bytes()
    except OSError:
        pass
    data = render(deck, owner_name)
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
    except OSError:
        logger.warning("Could not cache deck share card %s", path)
    return data
