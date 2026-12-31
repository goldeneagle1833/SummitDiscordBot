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
    _LOGO, _background, _fit_title, _font, _paste_logo, _rounded, _wrap,
)
from utils.card_images import resolve_card_image

logger = logging.getLogger(__name__)

CACHE_DIR = Path(tempfile.gettempdir()) / "summit-web-cache" / "og-decks"
_VERSION = "4"  # bump when the layout changes so old cached images are redrawn
KEY_CARDS = 2

ELEMENTS = ("air", "earth", "fire", "water")
EL_NAME = {"air": "Air", "earth": "Earth", "fire": "Fire", "water": "Water"}
# Same hues as the site's element icons, a touch brighter for the dark banner
EL_COLOR = {"air": (176, 186, 228), "earth": (196, 170, 118), "fire": (240, 110, 30), "water": (105, 218, 240)}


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


def _thresholds(card: dict, meta: dict | None) -> dict:
    th = card.get("thresholds")
    if isinstance(th, dict) and any(th.get(e) for e in ELEMENTS):
        return th
    flat = {e: card.get(f"{e}_threshold") for e in ELEMENTS}
    if any(flat.values()):
        return flat
    info = (meta or {}).get(str(card.get("name") or "").strip().lower()) or {}
    return info.get("thresholds") or {}


def _catalog() -> dict:
    try:
        from routes.api.deck_recommendations import _get_card_metadata
        return _get_card_metadata()
    except Exception:
        logger.exception("Card catalog lookup failed for deck elements")
        return {}


def element_shares(deck: dict, meta: dict | None = None) -> list[tuple[str, int]]:
    """[(element, percent)] by threshold symbols across the Spellbook, biggest
    first, like the Elements chart in Deck Stats. Elements at 0 are left out."""
    spells = [c for c in deck.get("mainboard") or [] if isinstance(c, dict) and not _is_site(c)]
    needs_catalog = meta is None and any(
        not any((c.get("thresholds") or {}).get(e) or c.get(f"{e}_threshold") for e in ELEMENTS) for c in spells)
    if needs_catalog:
        meta = _catalog()
    total = {e: 0 for e in ELEMENTS}
    for c in spells:
        th = _thresholds(c, meta)
        for e in ELEMENTS:
            try:
                total[e] += int(th.get(e) or 0) * _qty(c)
            except (TypeError, ValueError):
                pass
    whole = sum(total.values())
    if not whole:
        return []
    shares = [(e, round(100 * n / whole)) for e, n in total.items() if n]
    return sorted(shares, key=lambda kv: (-kv[1], ELEMENTS.index(kv[0])))


def element_line(deck: dict) -> str:
    return ", ".join(f"{EL_NAME[e]} {p}%" for e, p in element_shares(deck))


def count_line(deck: dict) -> str:
    n = counts(deck)
    parts = [f"{n['spellbook']} Spellbook", f"{n['atlas']} Atlas"]
    if n["collection"]:
        parts.append(f"{n['collection']} Collection")
    return "  ·  ".join(parts)


def card_key(deck: dict, owner_name: str = "") -> str:
    """Short hash of everything the image shows (used for cache + ?v=)."""
    parts = [_VERSION, str(deck.get("id")), deck.get("name") or "", avatar_name(deck), deck.get("kicker") or "",
             owner_name or "", count_line(deck), element_line(deck), *key_cards(deck)]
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


def _symbol(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, el: str, width: int = 3) -> None:
    """Alchemical element triangle: Fire/Air point up, Water/Earth down, Air/Earth crossed."""
    col = EL_COLOR[el]
    h = r * 1.73
    if el in ("fire", "air"):
        pts = [(cx, cy - h * 0.6), (cx - r, cy + h * 0.4), (cx + r, cy + h * 0.4)]
        bar_y = cy - h * 0.05
    else:
        pts = [(cx, cy + h * 0.6), (cx - r, cy - h * 0.4), (cx + r, cy - h * 0.4)]
        bar_y = cy + h * 0.05
    draw.line(pts + [pts[0]], fill=col, width=width, joint="curve")
    if el in ("air", "earth"):
        draw.line([(cx - r * 0.78, bar_y), (cx + r * 0.78, bar_y)], fill=col, width=width)


def _element_chips(draw: ImageDraw.ImageDraw, left: int, y: int, max_w: int, shares) -> None:
    """One outlined chip per element: symbol + "Fire 74%"."""
    # Shrink the chips until every element fits on one line
    for size in (24, 21, 18, 16):
        font = _font(_SANS_FONT, size, 700)
        pad, r, gap = size * 1.8, size * 0.45, 10
        widths = [int(pad + draw.textlength(f"{EL_NAME[el]} {pct}%", font=font) + size * 0.8) for el, pct in shares]
        if sum(widths) + gap * (len(widths) - 1) <= max_w:
            break
    h = int(size * 1.9)
    x = left
    for (el, pct), w in zip(shares, widths):
        if x + w > left + max_w:
            break
        draw.rounded_rectangle((x, y, x + w, y + h), h // 2, outline=EL_COLOR[el], width=2, fill=(20, 26, 40))
        _symbol(draw, x + size, y + h / 2, r, el, width=3 if size > 18 else 2)
        draw.text((x + pad, y + (h - size) / 2 - 2), f"{EL_NAME[el]} {pct}%", font=font, fill=EL_COLOR[el])
        x += w + gap


def _deck_glow(img: Image.Image, shares) -> None:
    """Behind the cards: a diagonal gradient in the deck's element colours
    (each colour's band sized by its share), fading out towards the text."""
    if not shares:
        return
    # Colour stops along a diagonal, one band per element
    stops, pos = [], 0.0
    for el, pct in shares:
        mid = pos + pct / 200
        stops.append((mid, EL_COLOR[el]))
        pos += pct / 100
    n = 256
    ramp = Image.new("RGB", (n, 1))
    for i in range(n):
        t = i / (n - 1)
        if t <= stops[0][0]:
            col = stops[0][1]
        elif t >= stops[-1][0]:
            col = stops[-1][1]
        else:
            for (a, ca), (b, cb) in zip(stops, stops[1:]):
                if a <= t <= b:
                    k = (t - a) / (b - a) if b > a else 0
                    col = tuple(round(ca[j] + (cb[j] - ca[j]) * k) for j in range(3))
                    break
        ramp.putpixel((i, 0), col)
    diag = int((WIDTH ** 2 + HEIGHT ** 2) ** 0.5) + 2
    band = ramp.resize((diag, diag), Image.BILINEAR).rotate(-28, resample=Image.BILINEAR)
    band = band.crop(((diag - WIDTH) // 2, (diag - HEIGHT) // 2, (diag - WIDTH) // 2 + WIDTH, (diag - HEIGHT) // 2 + HEIGHT))
    # Strongest behind the cards, gone by the text column
    row = Image.new("L", (WIDTH, 1))
    for x in range(WIDTH):
        row.putpixel((x, 0), 0 if x < 430 else min(175, int((x - 430) * 175 / 330)))
    fade = row.resize((WIDTH, HEIGHT))
    img.paste(band, (0, 0), fade)


def _watermark_logo(img: Image.Image, cx: int, cy: int, width: int = 640, strength: float = 0.16) -> None:
    """Faint, see-through Summit mountain logo (keyed off its black backdrop)."""
    try:
        logo = Image.open(_LOGO).convert("RGB")
    except Exception:
        return
    h = round(logo.height * width / logo.width)
    logo = logo.resize((width, h), Image.LANCZOS)
    mask = logo.convert("L").point(lambda v: 0 if v < 28 else int(min(255, (v - 28) * 6) * strength))
    img.paste(logo, (cx - width // 2, cy - h // 2), mask.filter(ImageFilter.GaussianBlur(0.6)))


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
    shares = element_shares(deck)
    # (No element-colour gradient behind the cards: Bruce, 2026-12-30)
    _watermark_logo(img, WIDTH - 335, HEIGHT // 2, width=860, strength=0.14)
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
    draw.text((left + 20, 70), (deck.get("kicker") or "SUMMIT DECK").upper()[:40],
              font=_font(_SANS_FONT, 26, 700), fill=GOLD)

    title_top = 124
    title_bottom = 300 if shares else 340
    font, lines, line_h = _fit_title(draw, deck.get("name") or "Untitled deck", max_w, title_bottom - title_top)
    y = title_top
    for line in lines:
        draw.text((left, y), line, font=font, fill=TEXT)
        y += line_h

    # Avatar + owner, the counts, then the element chips. Nothing in the bottom
    # ~15%: Reddit lays the site name over that strip of the image.
    line_y = y + 18
    who = " · ".join(p for p in [avatar, f"by {owner_name}" if owner_name else ""] if p)
    sans = _font(_SANS_FONT, 30, 600)
    small = _font(_SANS_FONT, 24, 500)
    if who:
        draw.text((left, line_y), (_wrap(draw, who, sans, max_w) or [who])[0], font=sans, fill=TEXT)
        line_y += 44
    draw.text((left, line_y), count_line(deck), font=small, fill=MUTED)
    line_y += 54
    if shares:
        _element_chips(draw, left, min(line_y, 470), max_w, shares)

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
