"""Libraries CRUD and cover images (M7: write access gated on the global user level,
visibility on the explicit grant list)."""

import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from lemoncello import storage
from lemoncello.config import settings
from lemoncello.deps import (
    get_current_user,
    get_db,
    require_level,
    require_library_access,
)
from lemoncello.images import COVER_HEIGHT, save_image_bytes, sniff_image_mime
from lemoncello.models import Library, LibraryUserGrant, Score, User, UserLevel
from lemoncello.schemas import (
    LibraryCreate,
    LibraryOut,
    LibraryUpdate,
)

router = APIRouter(prefix="/libraries", tags=["libraries"])


def _cover_path(library_id: uuid.UUID) -> Path | None:
    """The library cover lives in the library folder as cover.<ext> (disk is the source
    of truth; deleting the library folder removes the cover with it)."""
    lib_dir = storage.library_dir(library_id)
    if not lib_dir.is_dir():
        return None
    matches = sorted(lib_dir.glob("cover.*"))
    return matches[0] if matches else None


def _to_out(db: Session, library: Library) -> LibraryOut:
    score_count = db.execute(
        select(func.count()).select_from(Score).where(Score.library_id == library.id)
    ).scalar_one()
    return LibraryOut(
        id=library.id,
        name=library.name,
        description=library.description,
        created_at=library.created_at,
        updated_at=library.updated_at,
        is_restricted=library.is_restricted,
        score_count=score_count,
        has_cover=_cover_path(library.id) is not None,
    )


@router.get("", response_model=list[LibraryOut])
def list_libraries(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[LibraryOut]:
    """M7 visibility: admins see all libraries; others see unrestricted libraries plus
    restricted libraries where they hold an explicit grant."""
    stmt = select(Library)
    if user.level != UserLevel.admin:
        has_grant = (
            select(LibraryUserGrant.library_id)
            .where(LibraryUserGrant.user_id == user.id)
            .exists()
            .correlate(Library)
        )
        stmt = stmt.where(or_(Library.is_restricted.is_(False), has_grant))
    libraries = db.execute(stmt.order_by(Library.name)).scalars().all()
    return [_to_out(db, lib) for lib in libraries]


@router.post("", response_model=LibraryOut, status_code=status.HTTP_201_CREATED)
def create_library(
    payload: LibraryCreate,
    user: User = Depends(require_level(UserLevel.standard)),
    db: Session = Depends(get_db),
) -> LibraryOut:
    existing = db.execute(select(Library).where(Library.name == payload.name)).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Library name already used"
        )
    library = Library(name=payload.name, description=payload.description)
    db.add(library)
    db.commit()
    db.refresh(library)
    return _to_out(db, library)


@router.get("/{library_id}", response_model=LibraryOut)
def get_library(
    ctx: tuple[User, Session, Library] = Depends(require_library_access()),
) -> LibraryOut:
    _user, db, library = ctx
    return _to_out(db, library)


@router.patch("/{library_id}", response_model=LibraryOut)
def update_library(
    payload: LibraryUpdate,
    ctx: tuple[User, Session, Library] = Depends(
        require_library_access(min_level=UserLevel.standard)
    ),
) -> LibraryOut:
    user, db, library = ctx
    if payload.name is not None and payload.name != library.name:
        existing = db.execute(
            select(Library).where(Library.name == payload.name)
        ).scalar_one_or_none()
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Library name already used"
            )
        library.name = payload.name
    if payload.description is not None:
        library.description = payload.description
    db.commit()
    db.refresh(library)
    return _to_out(db, library)


@router.delete("/{library_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_library(
    ctx: tuple[User, Session, Library] = Depends(
        require_library_access(min_level=UserLevel.standard)
    ),
) -> None:
    _, db, library = ctx
    db.delete(library)
    db.commit()
    # Remove the on-disk folder (scores cascade in the DB; files go with the folder).
    shutil.rmtree(storage.library_dir(library.id), ignore_errors=True)


@router.put("/{library_id}/cover", response_model=LibraryOut)
async def set_cover(
    library_id: uuid.UUID,
    # File() (not Form()) so the OpenAPI schema is multipart/form-data and Swagger UI
    # renders a proper -F file upload instead of a urlencoded -d body.
    file: UploadFile = File(...),
    ctx: tuple[User, Session, Library] = Depends(
        require_library_access(min_level=UserLevel.standard)
    ),
) -> LibraryOut:
    """Upload a cover image for the library (standard+, PNG/JPEG/WebP/GIF, multipart)."""
    user, db, library = ctx
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Missing filename"
        )
    data = await file.read(settings.max_thumbnail_bytes + 1)
    mime = sniff_image_mime(data)
    lib_dir = storage.library_dir(library.id)
    lib_dir.mkdir(parents=True, exist_ok=True)
    dest = save_image_bytes(data, mime, lib_dir / "cover", label="Cover", height=COVER_HEIGHT)
    # Replace any previous cover (old extension may differ).
    for old in lib_dir.glob("cover.*"):
        if old != dest:
            old.unlink(missing_ok=True)
    return _to_out(db, library)


@router.get("/{library_id}/cover")
def get_cover(
    ctx: tuple[User, Session, Library] = Depends(require_library_access()),
) -> FileResponse:
    _, _, library = ctx
    path = _cover_path(library.id)
    if path is None or not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No cover")
    return FileResponse(path)
