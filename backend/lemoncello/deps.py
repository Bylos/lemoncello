"""FastAPI dependencies: DB session, current user, library permission checks."""

import uuid
from collections.abc import Callable, Generator

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from lemoncello.db import SessionLocal
from lemoncello.models import Library, LibraryMembership, LibraryRole, User
from lemoncello.security import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)

ROLE_LEVEL = {LibraryRole.guest: 1, LibraryRole.manager: 2, LibraryRole.owner: 3}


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


def get_membership(db: Session, library_id: uuid.UUID, user: User) -> LibraryMembership | None:
    return db.execute(
        select(LibraryMembership).where(
            LibraryMembership.library_id == library_id,
            LibraryMembership.user_id == user.id,
        )
    ).scalar_one_or_none()


def require_library_access(
    min_role: LibraryRole | None = None,
) -> Callable[..., tuple[User, Session, Library]]:
    """Dependency factory: 404 if the library does not exist, 403 if the user has no
    (sufficient) role. The ``library_id`` path parameter is resolved by FastAPI.
    Server admins bypass role checks."""

    def dep(
        library_id: uuid.UUID,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> tuple[User, Session, Library]:
        library = db.get(Library, library_id)
        if library is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Library not found")
        if not user.is_admin:
            membership = get_membership(db, library_id, user)
            if membership is None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="No access to this library",
                )
            if min_role is not None and ROLE_LEVEL[membership.role] < ROLE_LEVEL[min_role]:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Requires role '{min_role.value}' or above",
                )
        return user, db, library

    return dep


def require_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin rights required")
    return user
