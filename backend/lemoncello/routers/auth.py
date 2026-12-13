"""Local auth + OIDC single sign-on: registration, login, current user, SSO flow."""

import logging
from urllib.parse import quote

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lemoncello import oidc
from lemoncello.config import settings
from lemoncello.deps import get_current_user, get_db
from lemoncello.models import User, UserLevel
from lemoncello.schemas import (
    AuthConfig,
    ProfileUpdate,
    Token,
    UserCreate,
    UserLogin,
    UserOut,
)
from lemoncello.security import create_access_token, hash_password, verify_password

logger = logging.getLogger("lemoncello")

router = APIRouter(prefix="/auth", tags=["auth"])


def _frontend_redirect(path: str, status_code: int = status.HTTP_303_SEE_OTHER) -> RedirectResponse:
    return RedirectResponse(f"{settings.frontend_url.rstrip('/')}{path}", status_code=status_code)


def _login_error(message: str) -> RedirectResponse:
    """Back to the SPA login page with a readable error (e.g. IdP unavailable)."""
    return _frontend_redirect(f"/login?oidc_error={quote(message)}")


@router.get("/config", response_model=AuthConfig)
def auth_config() -> AuthConfig:
    """Public auth capabilities: whether SSO is configured and whether local
    registration is open (drives the login page's SSO button / create-account tab)."""
    return AuthConfig(
        oidc_enabled=oidc.oidc_enabled(),
        allow_local_registration=oidc.registration_open(),
    )


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(payload: UserCreate, db: Session = Depends(get_db)) -> User:
    if not oidc.registration_open():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Local registration is disabled"
        )
    existing = db.execute(select(User).where(User.email == payload.email)).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")
    # Bootstrap: the first LOCAL account becomes the server admin. Every other new
    # account (local registration or OIDC auto-provisioning) starts as a guest and is
    # promoted from the admin page (M7).
    is_first_local = (
        db.execute(
            select(func.count()).select_from(User).where(User.password_hash.is_not(None))
        ).scalar_one()
        == 0
    )
    user = User(
        email=payload.email,
        password_hash=hash_password(payload.password),
        display_name=payload.display_name,
        level=UserLevel.admin if is_first_local else UserLevel.guest,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.post("/login", response_model=Token)
def login(payload: UserLogin, db: Session = Depends(get_db)) -> Token:
    user = db.execute(select(User).where(User.email == payload.email)).scalar_one_or_none()
    if (
        user is None
        or user.password_hash is None
        or not verify_password(payload.password, user.password_hash)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password"
        )
    return Token(access_token=create_access_token(user.id))


@router.get("/oidc/login")
def oidc_login() -> RedirectResponse:
    """Start the OIDC Authorization Code + PKCE flow: redirect to the IdP."""
    if not oidc.oidc_enabled():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="OIDC is not configured")
    try:
        url, flow_cookie = oidc.create_authorization_flow()
    except Exception:
        logger.exception("OIDC authorization flow failed (IdP unreachable?)")
        return _login_error("Could not reach the SSO provider — use a local account instead")
    redirect = RedirectResponse(url, status_code=status.HTTP_303_SEE_OTHER)
    redirect.set_cookie(
        oidc.FLOW_COOKIE,
        flow_cookie,
        max_age=oidc.FLOW_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=settings.frontend_url.startswith("https://"),
    )
    return redirect


@router.get("/oidc/callback")
def oidc_callback(request: Request, db: Session = Depends(get_db)) -> RedirectResponse:
    """OIDC redirect endpoint: exchange the code, map `sub` to a user (auto-provision
    or link by email on the same row), issue a JWT, and hand it to the SPA."""

    def fail(message: str) -> RedirectResponse:
        logger.warning("OIDC callback failed: %s", message)
        redirect = _login_error(message)
        redirect.delete_cookie(oidc.FLOW_COOKIE)
        return redirect

    if not oidc.oidc_enabled():
        return fail("OIDC is not configured")
    idp_error = request.query_params.get("error")
    if idp_error:
        return fail(f"The SSO provider refused the sign-in ({idp_error})")
    code = request.query_params.get("code")
    state = request.query_params.get("state")
    cookie = request.cookies.get(oidc.FLOW_COOKIE)
    if not code or not state or not cookie:
        return fail("Missing code, state or sign-in session")
    try:
        flow = oidc.decode_flow_cookie(cookie)
    except jwt.PyJWTError:
        return fail("Invalid or expired sign-in session")
    if flow.get("state") != state:
        return fail("Invalid sign-in state")
    try:
        claims = oidc.exchange_code(code, flow)
    except Exception:
        logger.exception("OIDC token exchange failed")
        return fail("Could not complete the sign-in with the SSO provider")

    sub = claims.get("sub")
    email = claims.get("email")
    if not sub or not email:
        return fail("The SSO provider did not return the expected identity claims")

    user = db.execute(select(User).where(User.oidc_subject == sub)).scalar_one_or_none()
    if user is None:
        # Link a local account on the same users row when the email matches.
        user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if user is not None:
            if user.oidc_subject is not None:
                return fail("This account is already linked to a different SSO identity")
            user.oidc_subject = sub
    if user is None:
        # Auto-provisioning on first login — never an admin (bootstrap is local-only).
        display_name = (
            claims.get("name") or claims.get("preferred_username") or email.split("@")[0]
        )[:100]
        user = User(
            email=email,
            password_hash=None,
            display_name=display_name,
            level=UserLevel.guest,
            oidc_subject=sub,
        )
        db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return fail("This SSO identity conflicts with an existing account")
    db.refresh(user)

    token = create_access_token(user.id)
    redirect = _frontend_redirect(f"/auth/callback#token={token}")
    redirect.delete_cookie(oidc.FLOW_COOKIE)
    # The JWT travels in the URL fragment: it is never sent back to a server.
    return redirect


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> User:
    return user


@router.patch("/me", response_model=UserOut)
def update_me(
    payload: ProfileUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """Profile page (M7): change the visible display name and merge per-user UI
    preferences (e.g. {"soundfont": "GeneralUserGS.sf2"})."""
    if payload.display_name is not None:
        user.display_name = payload.display_name
    if payload.preferences is not None:
        user.preferences = {**(user.preferences or {}), **payload.preferences}
    db.commit()
    db.refresh(user)
    return user
