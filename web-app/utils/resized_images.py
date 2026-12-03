"""Web-sized copies of site images.

Avatar art, store photos and card images are stored at full size (avatar PNGs up to
1.9 MB, store photos up to 7 MB). Pages show them in small boxes, so
/img/<width>/<source>/<file> serves a WEBP copy no wider than <width>.
Each copy is made once and kept on disk; Cloudflare caches the response,
so Python rarely sees these requests. The original file is never touched.
"""
from __future__ import annotations

import hashlib
import io
import logging
import os
import tempfile
from pathlib import Path

from flask import abort, send_file
from werkzeug.security import safe_join

import webapp_config

logger = logging.getLogger(__name__)

# Only these widths, so nobody can fill the disk with odd sizes
ALLOWED_WIDTHS = (96, 200, 400, 800, 1200)

SOURCES = {
    "avatar": webapp_config.AVATAR_IMAGES_DIR,
    "uploads": webapp_config.STATIC_DIR / "uploads",
    # Card images (~90 KB each): the Deck Builder grid shows small copies
    "cards": webapp_config.CARD_IMAGES_DIR,
}

# Kept as-is: animations and vector art would break if converted
PASS_THROUGH = {".gif", ".svg"}
CONVERTIBLE = {".png", ".jpg", ".jpeg", ".webp"}

CACHE_DIR = Path(tempfile.gettempdir()) / "summit-web-cache" / "img"
MAX_SOURCE_PIXELS = 60_000_000
CACHE_SECONDS = 7 * 86400


def _source_path(source: str, filename: str) -> Path | None:
    base = SOURCES.get(source)
    if base is None:
        return None
    joined = safe_join(str(base), filename)
    if not joined or not os.path.isfile(joined):
        return None
    return Path(joined)


def _cache_path(path: Path, width: int) -> Path:
    st = path.stat()
    key = f"{path}|{st.st_mtime_ns}|{st.st_size}|{width}".encode()
    return CACHE_DIR / f"{hashlib.sha1(key).hexdigest()}.webp"


def make_webp(path: Path, width: int) -> bytes:
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = MAX_SOURCE_PIXELS
    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img)
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGBA" if "transparency" in img.info or img.mode in ("P", "LA", "PA") else "RGB")
        if img.width > width:
            img = img.resize((width, max(1, round(img.height * width / img.width))), Image.LANCZOS)
        out = io.BytesIO()
        img.save(out, "WEBP", quality=82, method=4)
        return out.getvalue()


def _cached_webp(path: Path, width: int) -> Path:
    target = _cache_path(path, width)
    if target.exists():
        return target
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    data = make_webp(path, width)
    fd, tmp = tempfile.mkstemp(dir=CACHE_DIR, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, target)  # atomic, so two workers never see half a file
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return target


def serve_resized(width: int, source: str, filename: str):
    if width not in ALLOWED_WIDTHS:
        abort(404)
    path = _source_path(source, filename)
    if path is None:
        abort(404)
    ext = path.suffix.lower()
    if ext in PASS_THROUGH or ext not in CONVERTIBLE:
        response = send_file(path, max_age=CACHE_SECONDS)
    else:
        try:
            response = send_file(_cached_webp(path, width), mimetype="image/webp", max_age=CACHE_SECONDS)
        except Exception:
            # A file Pillow can't read still shows, just at full size
            logger.exception("Could not resize %s", path)
            response = send_file(path, max_age=CACHE_SECONDS)
    response.cache_control.no_cache = None
    response.cache_control.public = True
    return response
