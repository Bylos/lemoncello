"""Libraries CRUD, role management and cover images."""

import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lemoncello import storage
from lemoncello.config import settings
from lemoncello.deps import (
    get_current_user,
    get_db,
    get_membership,
    require_library_access,
)
from lemoncello.images import COVER_HEIGHT, save_image_bytes, sniff_image_mime
from lemoncello.models import Library, LibraryMembership, LibraryRole, Score, User
from lemoncello.schemas import (
    LibraryCreate,
    LibraryOut,
    LibraryUpdate,
    MemberOut,
    MemberUpdate,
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


def _owner_count(db: Session, library_id: uuid.UUID) -> int:
    return db.execute(
        select(func.count())
        .select_from(LibraryMembership)
        .where(
            LibraryMembership.library_id == library_id,
            LibraryMembership.role == LibraryRole.owner,
        )
    ).scalar_one()


def _to_out(db: Session, library: Library, user: User) -> LibraryOut:
    membership = get_membership(db, library.id, user)
    score_count = db.execute(
        select(func.count()).select_from(Score).where(Score.library_id == library.id)
    ).scalar_one()
    return LibraryOut(
        id=library.id,
        name=library.name,
        description=library.description,
        created_at=library.created_at,
        updated_at=library.updated_at,
        role=membership.role if membership is not None else None,
        score_count=score_count,
        has_cover=_cover_path(library.id) is not None,
    )


@router.get("", response_model=list[LibraryOut])
def list_libraries(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[LibraryOut]:
    if user.is_admin:
        libraries = db.execute(select(Library).order_by(Library.name)).scalars().all()
    else:
        libraries = (
            db.execute(
                select(Library)
                .join(LibraryMembership, LibraryMembership.library_id == Library.id)
                .where(LibraryMembership.user_id == user.id)
                .order_by(Library.name)
            )
            .scalars()
            .all()
        )
    return [_to_out(db, lib, user) for lib in libraries]


@router.post("", response_model=LibraryOut, status_code=status.HTTP_201_CREATED)
def create_library(
    payload: LibraryCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> LibraryOut:
    existing = db.execute(select(Library).where(Library.name == payload.name)).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Library name already used"
        )
    library = Library(name=payload.name, description=payload.description)
    db.add(library)
    db.flush()
    db.add(LibraryMembership(library_id=library.id, user_id=user.id, role=LibraryRole.owner))
    db.commit()
    db.refresh(library)
    return _to_out(db, library, user)


@router.get("/{library_id}", response_model=LibraryOut)
def get_library(
    ctx: tuple[User, Session, Library] = Depends(require_library_access()),
) -> LibraryOut:
    user, db, library = ctx
    return _to_out(db, library, user)


@router.patch("/{library_id}", response_model=LibraryOut)
def update_library(
    payload: LibraryUpdate,
    ctx: tuple[User, Session, Library] = Depends(
        require_library_access(min_role=LibraryRole.owner)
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
    return _to_out(db, library, user)


@router.delete("/{library_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_library(
    ctx: tuple[User, Session, Library] = Depends(
        require_library_access(min_role=LibraryRole.owner)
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
        require_library_access(min_role=LibraryRole.owner)
    ),
) -> LibraryOut:
    """Upload a cover image for the library (owner+, PNG/JPEG/WebP/GIF, multipart)."""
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
    return _to_out(db, library, user)


@router.get("/{library_id}/cover")
def get_cover(
    ctx: tuple[User, Session, Library] = Depends(require_library_access()),
) -> FileResponse:
    _, _, library = ctx
    path = _cover_path(library.id)
    if path is None or not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No cover")
    return FileResponse(path)


@router.get("/{library_id}/members", response_model=list[MemberOut])
def list_members(
    ctx: tuple[User, Session, Library] = Depends(require_library_access()),
) -> list[MemberOut]:
    _, db, library = ctx
    rows = db.execute(
        select(LibraryMembership, User)
        .join(User, User.id == LibraryMembership.user_id)
        .where(LibraryMembership.library_id == library.id)
        .order_by(User.display_name)
    ).all()
    return [
        MemberOut(user_id=user.id, email=user.email, display_name=user.display_name, role=m.role)
        for m, user in rows
    ]


@router.put("/{library_id}/members/{user_id}", response_model=MemberOut)
def set_member_role(
    payload: MemberUpdate,
    user_id: uuid.UUID,
    ctx: tuple[User, Session, Library] = Depends(
        require_library_access(min_role=LibraryRole.owner)
    ),
) -> MemberOut:
    user, db, library = ctx
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    membership = get_membership(db, library.id, target)
    if membership is None:
        membership = LibraryMembership(library_id=library.id, user_id=target.id)
        db.add(membership)
    # Guard: never leave a library without an owner (admins excepted).
    if (
        membership.role == LibraryRole.owner
        and payload.role != LibraryRole.owner
        and not user.is_admin
        and _owner_count(db, library.id) <= 1
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="A library must keep at least one owner"
        )
    membership.role = payload.role
    db.commit()
    return MemberOut(
        user_id=target.id,
        email=target.email,
        display_name=target.display_name,
        role=membership.role,
    )


@router.delete("/{library_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(
    user_id: uuid.UUID,
    ctx: tuple[User, Session, Library] = Depends(
        require_library_access(min_role=LibraryRole.owner)
    ),
) -> None:
    user, db, library = ctx
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    membership = get_membership(db, library.id, target)
    if membership is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Membership not found")
    if (
        membership.role == LibraryRole.owner
        and not user.is_admin
        and _owner_count(db, library.id) <= 1
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="A library must keep at least one owner"
        )
    db.delete(membership)
    db.commit()
