"""M4 follow-up: uploaded images (score thumbnails, library covers) are downscaled to
the fixed display height at upload time, keeping the aspect ratio."""

import io
from pathlib import Path

from conftest import PDF_BYTES
from PIL import Image

from lemoncello.images import COVER_HEIGHT, THUMBNAIL_HEIGHT, resize_to_height


def _png_bytes(width: int, height: int, color=(200, 30, 30)) -> bytes:
    img = Image.new("RGB", (width, height), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _png_size(data: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(data)) as img:
        return img.size


# --- unit: resize_to_height ---


def test_resize_downscales_to_target_height_keeping_ratio():
    big = _png_bytes(800, 1200)
    out = resize_to_height(big, "image/png", THUMBNAIL_HEIGHT)
    w, h = _png_size(out)
    assert h == THUMBNAIL_HEIGHT
    assert w == round(800 * THUMBNAIL_HEIGHT / 1200)  # ratio preserved
    assert len(out) < len(big)


def test_resize_leaves_small_images_byte_identical():
    small = _png_bytes(100, 50)
    assert resize_to_height(small, "image/png", THUMBNAIL_HEIGHT) == small


def test_resize_jpeg_with_alpha_channel():
    img = Image.new("RGBA", (400, 800), (0, 0, 0, 128))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    out = resize_to_height(buf.getvalue(), "image/png", 100)
    assert _png_size(out)[1] == 100
    # a JPEG upload (no alpha) resized and re-encoded as JPEG
    img2 = Image.new("RGB", (400, 800), (10, 20, 30))
    buf2 = io.BytesIO()
    img2.save(buf2, format="JPEG")
    out2 = resize_to_height(buf2.getvalue(), "image/jpeg", 100)
    with Image.open(io.BytesIO(out2)) as im:
        assert im.size == (50, 100)
        assert im.format == "JPEG"


def test_resize_keeps_animated_gif_frames():
    frames = [Image.new("RGB", (200, 400), (i * 80, 0, 0)) for i in range(3)]
    buf = io.BytesIO()
    frames[0].save(buf, format="GIF", save_all=True, append_images=frames[1:], duration=100, loop=0)
    data = buf.getvalue()
    with Image.open(io.BytesIO(data)) as im:
        assert im.n_frames == 3
    out = resize_to_height(data, "image/gif", COVER_HEIGHT)
    with Image.open(io.BytesIO(out)) as im:
        assert im.format == "GIF"
        assert im.size[1] == COVER_HEIGHT
        assert getattr(im, "is_animated", False) and im.n_frames == 3


def test_resize_static_gif_stays_gif():
    img = Image.new("RGB", (200, 400), (5, 5, 5))
    buf = io.BytesIO()
    img.save(buf, format="GIF")
    out = resize_to_height(buf.getvalue(), "image/gif", COVER_HEIGHT)
    with Image.open(io.BytesIO(out)) as im:
        assert im.format == "GIF"
        assert im.size == (round(200 * COVER_HEIGHT / 400), COVER_HEIGHT)


def test_resize_unknown_mime_returns_input():
    assert resize_to_height(b"whatever", "application/octet-stream", 100) == b"whatever"


# --- API: uploads are stored at the display height ---


def _upload_pdf_score(client, admin, library):
    r = client.post(
        f"/libraries/{library['id']}/scores/upload",
        files={"file": ("etude.pdf", PDF_BYTES, "application/pdf")},
        headers=admin["headers"],
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_score_thumbnail_upload_is_resized(client, admin, library, data_dir):
    score = _upload_pdf_score(client, admin, library)
    big = _png_bytes(800, 1200)
    r = client.put(
        f"/scores/{score['id']}/thumbnail",
        files={"file": ("thumb.png", big, "image/png")},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    score_dir = Path(data_dir) / "libraries" / library["id"] / "scores" / score["id"]
    stored = next(score_dir.glob("thumbnail_custom.*"))
    w, h = _png_size(stored.read_bytes())
    assert (w, h) == (round(800 * THUMBNAIL_HEIGHT / 1200), THUMBNAIL_HEIGHT)
    # serving returns the resized file
    r = client.get(f"/scores/{score['id']}/thumbnail", headers=admin["headers"])
    assert _png_size(r.content) == (w, h)


def test_library_cover_upload_is_resized(client, admin, library, data_dir):
    big = _png_bytes(600, 900)
    r = client.put(
        f"/libraries/{library['id']}/cover",
        files={"file": ("cover.png", big, "image/png")},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    lib_dir = Path(data_dir) / "libraries" / library["id"]
    stored = next(lib_dir.glob("cover.*"))
    w, h = _png_size(stored.read_bytes())
    assert (w, h) == (round(600 * COVER_HEIGHT / 900), COVER_HEIGHT)


def test_small_thumbnail_upload_stored_unchanged(client, admin, library, data_dir):
    score = _upload_pdf_score(client, admin, library)
    small = _png_bytes(50, 40)
    r = client.put(
        f"/scores/{score['id']}/thumbnail",
        files={"file": ("t.png", small, "image/png")},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    score_dir = Path(data_dir) / "libraries" / library["id"] / "scores" / score["id"]
    stored = next(score_dir.glob("thumbnail_custom.*"))
    assert stored.read_bytes() == small
