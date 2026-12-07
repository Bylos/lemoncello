"""Shared helpers for user-provided images (score thumbnails, library covers)."""

from pathlib import Path

import magic
from fastapi import HTTPException, status

from lemoncello.config import settings

# Real image MIME types (python-magic) accepted, mapped to a file extension.
IMAGE_MIME_EXT = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
}

SNIFF_BYTES = 1024 * 1024


def sniff_image_mime(data: bytes) -> str:
    return magic.from_buffer(data[:SNIFF_BYTES], mime=True)


def save_image_bytes(data: bytes, mime: str, dest_base: Path, label: str = "Thumbnail") -> Path:
    """Validate `data` as an image and write it to `dest_base.<ext>`; returns the path."""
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
    dest = dest_base.with_suffix(f".{ext}")
    dest.write_bytes(data)
    return dest
