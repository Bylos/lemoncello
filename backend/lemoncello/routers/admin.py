"""Admin API (M7, admin level only): user management (list, create local user,
promote/demote, delete with cascades) and the library x user visibility matrix."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lemoncello.deps import get_db, require_admin
from lemoncello.i18n import get_language, set_language
from lemoncello.models import Library, LibraryUserGrant, User, UserLevel
from lemoncello.schemas import (
    AdminUserCreate,
    AdminUserOut,
    AdminUserUpdate,
    LanguageOut,
    LanguageUpdate,
    LibraryGrantOut,
    LibraryVisibilityOut,
    VisibilityUpdate,
)
from lemoncello.security import hash_password

router = APIRouter(prefix="/admin", tags=["admin"])


def _user_out(user: User) -> AdminUserOut:
    return AdminUserOut(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        level=user.level,
        has_password=user.password_hash is not None,
        has_oidc=user.oidc_subject is not None,
        created_at=user.created_at,
    )


def _admin_count(db: Session) -> int:
    return db.execute(
        select(func.count()).select_from(User).where(User.level == UserLevel.admin)
    ).scalar_one()


def _visibility_out(db: Session, library: Library) -> LibraryVisibilityOut:
    grants = db.execute(
        select(LibraryUserGrant, User)
        .join(User, User.id == LibraryUserGrant.user_id)
        .where(LibraryUserGrant.library_id == library.id)
        .order_by(User.display_name)
    ).all()
    return LibraryVisibilityOut(
        library_id=library.id,
        name=library.name,
        is_restricted=library.is_restricted,
        grants=[
            LibraryGrantOut(user_id=u.id, email=u.email, display_name=u.display_name)
            for _g, u in grants
        ],
    )


@router.get("/users", response_model=list[AdminUserOut])
def list_users(
    admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> list[AdminUserOut]:
    users = db.execute(select(User).order_by(User.created_at)).scalars().all()
    return [_user_out(u) for u in users]


@router.post("/users", response_model=AdminUserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: AdminUserCreate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminUserOut:
    """Create a local user at any level. This is the only way to create accounts
    once the bootstrap admin exists (self-registration is bootstrap-only)."""
    existing = db.execute(select(User).where(User.email == payload.email)).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")
    user = User(
        email=payload.email,
        password_hash=hash_password(payload.password),
        display_name=payload.display_name,
        level=payload.level,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Email already registered"
        ) from None
    db.refresh(user)
    return _user_out(user)


@router.patch("/users/{user_id}", response_model=AdminUserOut)
def update_user_level(
    user_id: uuid.UUID,
    payload: AdminUserUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminUserOut:
    """Promote/demote a user, including to admin. Guard: never demote the last admin."""
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if (
        target.id == admin.id
        and payload.level != UserLevel.admin
        and target.level == UserLevel.admin
        and _admin_count(db) <= 1
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot demote the last remaining admin",
        )
    target.level = payload.level
    db.commit()
    db.refresh(target)
    return _user_out(target)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: uuid.UUID,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> None:
    """Delete a user. Visibility grants and playback settings cascade (FK CASCADE);
    uploaded source files keep their row with uploaded_by set to NULL."""
    if user_id == admin.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Cannot delete your own account"
        )
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    db.delete(target)
    db.commit()


# --- library x user visibility matrix ---


@router.get("/libraries", response_model=list[LibraryVisibilityOut])
def list_visibility(
    admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> list[LibraryVisibilityOut]:
    libraries = db.execute(select(Library).order_by(Library.name)).scalars().all()
    grants = db.execute(
        select(LibraryUserGrant, User)
        .join(User, User.id == LibraryUserGrant.user_id)
        .order_by(User.display_name)
    ).all()
    by_library: dict[uuid.UUID, list[LibraryGrantOut]] = {}
    for grant, user in grants:
        by_library.setdefault(grant.library_id, []).append(
            LibraryGrantOut(user_id=user.id, email=user.email, display_name=user.display_name)
        )
    return [
        LibraryVisibilityOut(
            library_id=lib.id,
            name=lib.name,
            is_restricted=lib.is_restricted,
            grants=by_library.get(lib.id, []),
        )
        for lib in libraries
    ]


@router.patch("/libraries/{library_id}/visibility", response_model=LibraryVisibilityOut)
def set_visibility(
    library_id: uuid.UUID,
    payload: VisibilityUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> LibraryVisibilityOut:
    """Restrict a library to its explicit grant list (or open it back to everyone)."""
    library = db.get(Library, library_id)
    if library is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Library not found")
    library.is_restricted = payload.is_restricted
    db.commit()
    db.refresh(library)
    return _visibility_out(db, library)


@router.put(
    "/libraries/{library_id}/grants/{user_id}",
    response_model=LibraryVisibilityOut,
)
def add_grant(
    library_id: uuid.UUID,
    user_id: uuid.UUID,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> LibraryVisibilityOut:
    """Grant a user visibility on a (restricted) library. Idempotent."""
    library = db.get(Library, library_id)
    if library is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Library not found")
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if db.get(LibraryUserGrant, (library_id, user_id)) is None:
        db.add(LibraryUserGrant(library_id=library_id, user_id=user_id))
        db.commit()
    db.refresh(library)
    return _visibility_out(db, library)


@router.delete(
    "/libraries/{library_id}/grants/{user_id}",
    response_model=LibraryVisibilityOut,
)
def remove_grant(
    library_id: uuid.UUID,
    user_id: uuid.UUID,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> LibraryVisibilityOut:
    library = db.get(Library, library_id)
    if library is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Library not found")
    grant = db.get(LibraryUserGrant, (library_id, user_id))
    if grant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grant not found")
    db.delete(grant)
    db.commit()
    return _visibility_out(db, library)


# --- instance settings (UI language) ---


@router.get("/settings/language", response_model=LanguageOut)
def read_language(
    admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> LanguageOut:
    """The instance-wide UI language (default English when never set)."""
    return LanguageOut(language=get_language(db))


@router.put("/settings/language", response_model=LanguageOut)
def write_language(
    payload: LanguageUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> LanguageOut:
    """Set the instance-wide UI language. Takes effect for every user at their
    next page load (the SPA reads it from the public GET /auth/config)."""
    return LanguageOut(language=set_language(db, payload.language))
