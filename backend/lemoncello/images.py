"""Shared helpers for user-provided images (score thumbnails, library covers).

Uploaded images are downscaled to the fixed display height (see THUMBNAIL_HEIGHT /
COVER_HEIGHT, matching the frontend's fixed-height slots) keeping the aspect ratio:
the UI never shows more than that height, so the extra pixels are pure waste.
"""

import io
from pathlib import Path

import magic
from fastapi import HTTPException, status
from PIL import Image

from lemoncello.config import settings

# Real image MIME types (python-magic) accepted, mapped to a file extension.
IMAGE_MIME_EXT = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
}

# Fixed display heights in the frontend (styles.css: .score-thumb / .lib-cover).
# Stored at 2x the frontend display slot (styles.css: .score-thumb 200px / .lib-cover 120px)
# so images stay crisp when downscaled to the slot (no visible pixelation).
THUMBNAIL_HEIGHT = 400
COVER_HEIGHT = 240

SNIFF_BYTES = 1024 * 1024

_PIL_FORMAT = {"png": "PNG", "jpg": "JPEG", "webp": "WEBP", "gif": "GIF"}


def sniff_image_mime(data: bytes) -> str:
    return magic.from_buffer(data[:SNIFF_BYTES], mime=True)


def resize_to_height(data: bytes, mime: str, height: int) -> bytes:
    """Downscale an image to `height` pixels, keeping the aspect ratio.

    Images already at or below the target height are returned byte-identical (no
    recompression artifacts). Undecodable data is returned as-is: validation is the
    caller's job (python-magic sniffing).
    """
    ext = IMAGE_MIME_EXT.get(mime)
    if ext is None:
        return data
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:
        return data
    if img.height <= height:
        return data
    new_size = (max(1, round(img.width * height / img.height)), height)
    pil_format = _PIL_FORMAT[ext]
    if pil_format == "GIF" and getattr(img, "is_animated", False):
        frames, durations = [], []
        for i in range(img.n_frames):
            img.seek(i)
            frames.append(img.copy().convert("RGBA").resize(new_size, Image.LANCZOS))
            durations.append(img.info.get("duration", 100))
        buf = io.BytesIO()
        frames[0].save(
            buf,
            format="GIF",
            save_all=True,
            append_images=frames[1:],
            duration=durations,
            loop=img.info.get("loop", 0),
        )
        return buf.getvalue()
    img = img.resize(new_size, Image.LANCZOS)
    if pil_format == "JPEG" and img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    buf = io.BytesIO()
    if pil_format == "PNG":
        img.save(buf, format="PNG", optimize=True)
    elif pil_format == "JPEG":
        img.save(buf, format="JPEG", quality=88)
    elif pil_format == "WEBP":
        img.save(buf, format="WEBP", quality=88)
    else:  # GIF
        img.save(buf, format="GIF")
    return buf.getvalue()


def save_image_bytes(
    data: bytes, mime: str, dest_base: Path, label: str = "Thumbnail", height: int | None = None
) -> Path:
    """Validate `data` as an image, optionally downscale it to `height` px, and write it
    to `dest_base.<ext>`; returns the path."""
    ext = IMAGE_MIME_EXT.get(mime)
    if ext is None:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"{label} must be a PNG, JPEG, WebP or GIF image",
        )
    if len(data) > settings.max_thumbnail_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"{label} exceeds the {settings.max_thumbnail_bytes} bytes limit",
        )
    if height is not None:
        data = resize_to_height(data, mime, height)
    dest = dest_base.with_suffix(f".{ext}")
    dest.write_bytes(data)
    return dest
