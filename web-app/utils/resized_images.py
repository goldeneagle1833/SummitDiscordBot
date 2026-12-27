"""Web-sized copies of site images.

Avatar art and store photos are stored at full size (avatar PNGs up to
1.9 MB, store photos up to 7 MB). Pages show them in small boxes, so
/img/<width>/<source>/<file> serves a WEBP copy no wider than <width>.
Each copy is made once and kept on disk; Cloudflare caches the response,
so Python rarely sees these requests. The original file is never touched.
"""
from __future__ import annotations

import functools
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


@functools.lru_cache(maxsize=4096)
def _content_hash(path: str, mtime_ns: int, size: int) -> str:
    """sha1 of a file's bytes, read once per process per file version."""
    digest = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _cache_path(path: Path, width: int) -> Path:
    # Keyed on the file's bytes, not its modified time: every release copies
    # the avatar art into a new image with new times, which made each release
    # remake every copy (slow first views, canaries stopped 2026-12-26).
    st = path.stat()
    content = _content_hash(str(path), st.st_mtime_ns, st.st_size)
    key = f"{path.name}|{content}|{width}".encode()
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


# Widths the site asks avatar art at (frontend/src/utils/sizedImage.js)
WARM_WIDTHS = (96, 200, 400, 800)


def warm_avatar_copies() -> int:
    """Make any missing web-sized copies of the avatar art; returns how many.

    Run once in the background when the web app starts. Copies are keyed on
    the art's bytes and kept on the shared cache volume, so after the first
    run a new release finds them all and this only reads the files. Without
    it a new release's first visitors waited while each copy was made.
    One process does the work; the others skip it.
    """
    import fcntl
    import time

    base = SOURCES.get("avatar")
    if not base or not os.path.isdir(base):
        return 0
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    made = 0
    with open(CACHE_DIR / ".warm.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 0  # another worker is on it
        for path in sorted(Path(base).iterdir()):
            if not path.is_file() or path.suffix.lower() not in CONVERTIBLE:
                continue
            for width in WARM_WIDTHS:
                try:
                    if _cache_path(path, width).exists():
                        continue
                    _cached_webp(path, width)
                    made += 1
                    time.sleep(0.05)  # leave room for real requests
                except Exception:
                    logger.warning("Could not warm %s at %s", path.name, width, exc_info=True)
    if made:
        logger.info("Made %d web-sized avatar copies", made)
    return made


def start_warming() -> None:
    """warm_avatar_copies on a background thread (never blocks start-up)."""
    import threading

    threading.Thread(target=warm_avatar_copies, name="warm-avatar-copies", daemon=True).start()
