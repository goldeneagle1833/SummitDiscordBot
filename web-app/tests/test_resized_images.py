"""/img/<width>/<source>/<file>: web-sized WEBP copies of site images."""
import io

import pytest
from PIL import Image

from utils import resized_images


@pytest.fixture()
def sources(tmp_path, monkeypatch):
    avatar_dir = tmp_path / "avatars"
    uploads_dir = tmp_path / "uploads" / "store"
    avatar_dir.mkdir()
    uploads_dir.mkdir(parents=True)
    Image.new("RGBA", (744, 1039), (200, 30, 30, 255)).save(avatar_dir / "Big.png")
    Image.new("RGB", (1200, 800), (10, 120, 40)).save(uploads_dir / "photo.jpg")
    (uploads_dir / "anim.gif").write_bytes(b"GIF89a-not-really")
    monkeypatch.setattr(resized_images, "SOURCES", {"avatar": avatar_dir, "uploads": tmp_path / "uploads"})
    monkeypatch.setattr(resized_images, "CACHE_DIR", tmp_path / "cache")
    return tmp_path


def _image(resp):
    return Image.open(io.BytesIO(resp.data))


def test_avatar_art_comes_back_as_smaller_webp(client, sources):
    resp = client.get("/img/400/avatar/Big.png")
    assert resp.status_code == 200
    assert resp.mimetype == "image/webp"
    img = _image(resp)
    assert img.format == "WEBP"
    assert img.size == (400, 559)
    assert "public" in resp.headers["Cache-Control"]
    assert "no-cache" not in resp.headers["Cache-Control"]


def test_uploads_are_resized_and_never_made_bigger(client, sources):
    assert _image(client.get("/img/800/uploads/store/photo.jpg")).size == (800, 533)
    assert _image(client.get("/img/1200/uploads/store/photo.jpg")).size == (1200, 800)


def test_copy_is_kept_on_disk_and_reused(client, sources):
    client.get("/img/200/avatar/Big.png")
    files = list((sources / "cache").glob("*.webp"))
    assert len(files) == 1
    client.get("/img/200/avatar/Big.png")
    assert list((sources / "cache").glob("*.webp")) == files


def test_a_new_release_reuses_copies_of_unchanged_art(client, sources):
    # Each release copies the art into a new image with new modified times;
    # the same bytes must still find the copy already made.
    import os
    client.get("/img/400/avatar/Big.png")
    files = list((sources / "cache").glob("*.webp"))
    art = sources / "avatars" / "Big.png"
    os.utime(art, (1_700_000_000, 1_700_000_000))
    client.get("/img/400/avatar/Big.png")
    assert list((sources / "cache").glob("*.webp")) == files


def test_changed_art_gets_a_new_copy(client, sources):
    client.get("/img/400/avatar/Big.png")
    Image.new("RGBA", (744, 1039), (10, 30, 200, 255)).save(sources / "avatars" / "Big.png")
    client.get("/img/400/avatar/Big.png")
    assert len(list((sources / "cache").glob("*.webp"))) == 2


def test_gifs_are_sent_unchanged(client, sources):
    resp = client.get("/img/200/uploads/store/anim.gif")
    assert resp.status_code == 200
    assert resp.data == b"GIF89a-not-really"


@pytest.mark.parametrize("url", [
    "/img/401/avatar/Big.png",           # width not allowed
    "/img/400/secret/Big.png",           # unknown source
    "/img/400/avatar/Missing.png",       # no such file
    "/img/400/avatar/../uploads/store/photo.jpg",
    "/img/400/uploads/..%2f..%2fapp.py",
])
def test_bad_requests_404(client, sources, url):
    assert client.get(url).status_code == 404


def test_warming_makes_every_avatar_copy_once(client, sources):
    made = resized_images.warm_avatar_copies()
    assert made == len(resized_images.WARM_WIDTHS)
    assert resized_images.warm_avatar_copies() == 0
    # A visitor's request then reuses the warmed copy
    before = sorted((sources / "cache").glob("*.webp"))
    assert client.get("/img/400/avatar/Big.png").status_code == 200
    assert sorted((sources / "cache").glob("*.webp")) == before
