"""Guild emblems, banners and video links.

Uploads are re-encoded to WEBP by the server (same safety as profile
pictures: known size, no EXIF/GPS, first frame of animations only) and
saved in a private folder that nothing serves directly. Only when a
moderator approves one is it copied into static/uploads/guilds/ where
the public can load it. Rejected files are deleted.

Videos are YouTube links only: we store the 11-character video id and
embed it from youtube-nocookie.com, so no video files are ever hosted
on the Summit server.
"""

from __future__ import annotations

import io
import os
import re
import secrets
import shutil
from pathlib import Path

import webapp_config
from utils.profile_pictures import MAX_UPLOAD_BYTES, PictureError, _open

EMBLEM_SIZE = 400                 # square
BANNER_SIZE = (1500, 500)         # 3:1
URL_PREFIX = "/static/uploads/community-groups/"
_FILE_RE = re.compile(r"^g\d+-(emblem|banner)-[0-9a-f]{12}\.webp$")
_YT_ID = r"([A-Za-z0-9_-]{11})"
_YT_PATTERNS = [
    re.compile(r"^(?:https?://)?(?:www\.|m\.|music\.)?youtube\.com/watch\?(?:.*&)?v=" + _YT_ID),
    re.compile(r"^(?:https?://)?(?:www\.|m\.)?youtube\.com/(?:shorts|embed|live)/" + _YT_ID),
    re.compile(r"^(?:https?://)?youtu\.be/" + _YT_ID),
    re.compile(r"^(?:https?://)?(?:www\.)?youtube-nocookie\.com/embed/" + _YT_ID),
]


def _pending_dir() -> Path:
    path = Path(webapp_config.GUILD_PENDING_UPLOADS_DIR)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _public_dir() -> Path:
    path = Path(webapp_config.GUILD_UPLOADS_DIR)
    path.mkdir(parents=True, exist_ok=True)
    return path


def valid_file(name: str) -> bool:
    return bool(name) and bool(_FILE_RE.match(name))


def _fit(img, size: tuple[int, int], crop: dict | None):
    """Crop img to the size's shape (centre, or the picker's box) and resize."""
    from PIL import Image

    img = img.convert("RGBA") if img.mode in ("RGBA", "LA", "P") else img.convert("RGB")
    w, h = img.size
    target_ratio = size[0] / size[1]
    if crop:
        try:
            x, y, cw = float(crop["x"]), float(crop["y"]), float(crop["w"])
            cw = min(max(cw, 0.05), 1.0)
            box_w = round(w * cw)
            box_h = round(box_w / target_ratio)
            if box_h > h:
                box_h = h
                box_w = round(h * target_ratio)
            left = min(max(round(x * w), 0), w - box_w)
            top = min(max(round(y * h), 0), h - box_h)
            img = img.crop((left, top, left + box_w, top + box_h))
        except (KeyError, TypeError, ValueError):
            crop = None
    if not crop:
        if w / h > target_ratio:
            new_w = round(h * target_ratio)
            left = (w - new_w) // 2
            img = img.crop((left, 0, left + new_w, h))
        else:
            new_h = round(w / target_ratio)
            top = (h - new_h) // 2
            img = img.crop((0, top, w, top + new_h))
    return img.resize(size, Image.LANCZOS)


def process(kind: str, data: bytes, crop: dict | None = None) -> bytes:
    """An uploaded emblem or banner as WEBP bytes (raises PictureError)."""
    if not data:
        raise PictureError("Choose a picture to upload.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise PictureError(
            f"That picture is {len(data) / (1024 * 1024):.1f} MB. Pictures must be 5 MB or smaller."
        )
    img = _open(data)
    size = (EMBLEM_SIZE, EMBLEM_SIZE) if kind == "emblem" else BANNER_SIZE
    img = _fit(img, size, crop)
    out = io.BytesIO()
    img.save(out, "WEBP", quality=85, method=6)
    return out.getvalue()


def save_pending(guild_id: int, kind: str, webp: bytes) -> str:
    name = f"g{int(guild_id)}-{kind}-{secrets.token_hex(6)}.webp"
    (_pending_dir() / name).write_bytes(webp)
    return name


def pending_path(name: str) -> Path | None:
    if not valid_file(name):
        return None
    path = _pending_dir() / name
    return path if path.is_file() else None


def publish(name: str) -> bool:
    """Move an approved file from the private folder to the public one."""
    src = pending_path(name)
    if src is None:
        return (_public_dir() / name).is_file() if valid_file(name) else False
    shutil.move(str(src), str(_public_dir() / name))
    return True


def delete(name: str) -> None:
    """Remove a file from either folder (rejected, replaced or taken down)."""
    if not valid_file(name):
        return
    for folder in (_pending_dir(), _public_dir()):
        try:
            os.remove(folder / name)
        except OSError:
            pass


def public_url(name: str | None) -> str | None:
    return URL_PREFIX + name if name and valid_file(name) else None


def youtube_id(link) -> str:
    """The video id from a YouTube link (raises PictureError for anything else)."""
    text = str(link or "").strip()
    if re.fullmatch(_YT_ID, text):
        return text
    for pattern in _YT_PATTERNS:
        m = pattern.match(text)
        if m:
            return m.group(1)
    raise PictureError("Paste a YouTube link (youtube.com/watch?v=..., youtu.be/... or a Shorts link).")


def youtube_embed(video_id: str | None) -> str | None:
    if not video_id or not re.fullmatch(_YT_ID, video_id):
        return None
    return f"https://www.youtube-nocookie.com/embed/{video_id}"
