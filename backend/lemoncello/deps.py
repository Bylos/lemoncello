"""FastAPI dependencies: DB session, current user, level and library visibility checks."""

import uuid
from collections.abc import Callable, Generator

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from lemoncello.db import SessionLocal
from lemoncello.models import Library, LibraryUserGrant, User, UserLevel
from lemoncello.security import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)

LEVEL_ORDER = {UserLevel.guest: 1, UserLevel.standard: 2, UserLevel.admin: 3}


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    try:
        user_id = decode_access_token(credentials.credentials)
    except (jwt.PyJWTError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token"
        ) from None
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    return user


def get_grant(db: Session, library_id: uuid.UUID, user_id: uuid.UUID) -> LibraryUserGrant | None:
    return db.get(LibraryUserGrant, (library_id, user_id))


def can_see_library(db: Session, library: Library, user: User) -> bool:
    """M7 visibility rule: admins see everything; a restricted library is visible only
    to users with an explicit grant; unrestricted libraries are visible to everyone."""
    if user.level == UserLevel.admin:
        return True
    if not library.is_restricted:
        return True
    return get_grant(db, library.id, user.id) is not None


def require_level(min_level: UserLevel) -> Callable[..., User]:
    """Dependency factory for endpoints gated on the global user level (not tied to
    a library), e.g. creating a library requires standard+."""

    def dep(user: User = Depends(get_current_user)) -> User:
        if LEVEL_ORDER[user.level] < LEVEL_ORDER[min_level]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires level '{min_level.value}' or above",
            )
        return user

    return dep


def require_library_access(
    min_level: UserLevel | None = None,
) -> Callable[..., tuple[User, Session, Library]]:
    """Dependency factory: 404 if the library does not exist, 403 if the user cannot
    see it (restricted library without a grant) or has an insufficient global level.
    The ``library_id`` path parameter is resolved by FastAPI. Admins see all libraries."""

    def dep(
        library_id: uuid.UUID,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> tuple[User, Session, Library]:
        library = db.get(Library, library_id)
        if library is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Library not found")
        if not can_see_library(db, library, user):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No access to this library",
            )
        if min_level is not None and LEVEL_ORDER[user.level] < LEVEL_ORDER[min_level]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires level '{min_level.value}' or above",
            )
        return user, db, library

    return dep


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.level != UserLevel.admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin rights required")
    return user
