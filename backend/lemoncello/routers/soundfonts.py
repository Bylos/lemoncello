"""Soundfonts served to the browser for alphaSynth (M3 notation player).

Two configuration modes (see config.Settings):
- ``SOUNDFONT_PATH``: a single soundfont file (simple mode);
- ``SOUNDFONTS_DIR``: a directory scanned for ``*.sf2`` / ``*.sf3`` — the user picks
  one in the player UI.

The default soundfont is the first detected file (sorted by name, the single file
first when both are set).
"""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse

from lemoncello.config import settings
from lemoncello.deps import get_current_user
from lemoncello.models import User
from lemoncello.schemas import SoundfontOut

router = APIRouter(tags=["soundfonts"])

_SOUNDFONT_SUFFIXES = {".sf2", ".sf3"}


def soundfont_files() -> list[Path]:
    """All detected soundfont files, default first. Empty when nothing is configured."""
    files: list[Path] = []
    if settings.soundfont_path:
        single = Path(settings.soundfont_path)
        if single.is_file():
            files.append(single)
    if settings.soundfonts_dir:
        directory = Path(settings.soundfonts_dir)
        if directory.is_dir():
            files.extend(
                sorted(
                    p
                    for p in directory.iterdir()
                    if p.is_file() and p.suffix.lower() in _SOUNDFONT_SUFFIXES
                )
            )
    return files


def _not_configured() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="No soundfont available: set SOUNDFONT_PATH (single file) or "
        "SOUNDFONTS_DIR (directory of .sf2/.sf3 files)",
    )


@router.get("/soundfonts", response_model=list[SoundfontOut])
def list_soundfonts(user: User = Depends(get_current_user)) -> list[SoundfontOut]:
    files = soundfont_files()
    return [
        SoundfontOut(name=p.name, size_bytes=p.stat().st_size, is_default=i == 0)
        for i, p in enumerate(files)
    ]


@router.get("/soundfont")
def default_soundfont(user: User = Depends(get_current_user)) -> FileResponse:
    """The default soundfont (first detected)."""
    files = soundfont_files()
    if not files:
        raise _not_configured()
    path = files[0]
    return FileResponse(path, media_type="application/octet-stream", filename=path.name)


@router.get("/soundfonts/{name}")
def get_soundfont(name: str, user: User = Depends(get_current_user)) -> FileResponse:
    """Serve one detected soundfont by file name.

    The name must match exactly the basename of a detected file: anything else
    (including traversal attempts) is a 404, so only files inside the configured
    location can ever be served.
    """
    for path in soundfont_files():
        if path.name == name:
            return FileResponse(path, media_type="application/octet-stream", filename=path.name)
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Soundfont not found")
