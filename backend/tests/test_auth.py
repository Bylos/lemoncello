"""Local auth: registration, login, current user, first-user admin bootstrap."""

from conftest import PASSWORD


def test_register_login_me(client):
    r = client.post(
        "/auth/register",
        json={"email": "alice@example.com", "password": PASSWORD, "display_name": "Alice"},
    )
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "alice@example.com"
    assert body["display_name"] == "Alice"
    assert body["level"] == "admin"  # first registered user becomes admin (M7)
    assert body["is_local"] is True
    assert "password" not in body and "password_hash" not in body

    r = client.post("/auth/login", json={"email": "alice@example.com", "password": PASSWORD})
    assert r.status_code == 200
    token = r.json()["access_token"]
    assert r.json()["token_type"] == "bearer"

    r = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.json()["email"] == "alice@example.com"


def test_registration_closed_once_a_local_account_exists(client):
    """Self-registration is bootstrap-only: open while no local account exists,
    then 403 — accounts are created by an admin from the admin page."""
    cfg = client.get("/auth/config").json()
    assert cfg["registration_open"] is True  # empty database
    r = client.post(
        "/auth/register",
        json={"email": "first@example.com", "password": PASSWORD, "display_name": "First"},
    )
    assert r.status_code == 201
    cfg = client.get("/auth/config").json()
    assert cfg["registration_open"] is False
    r = client.post(
        "/auth/register",
        json={"email": "second@example.com", "password": PASSWORD, "display_name": "Second"},
    )
    assert r.status_code == 403
    assert "administrator" in r.json()["detail"]


def _oidc_only_user(email: str) -> None:
    """Insert a 100% OIDC account (no password) directly in the DB."""
    from lemoncello.db import SessionLocal
    from lemoncello.models import User, UserLevel

    db = SessionLocal()
    try:
        db.add(
            User(
                email=email,
                password_hash=None,
                display_name=email.split("@")[0],
                level=UserLevel.guest,
                oidc_subject=f"sub-{email}",
            )
        )
        db.commit()
    finally:
        db.close()


def test_duplicate_email_rejected_during_bootstrap(client):
    # An OIDC-only account with the same email still blocks bootstrap registration.
    _oidc_only_user("dup@example.com")
    r = client.post(
        "/auth/register",
        json={"email": "dup@example.com", "password": PASSWORD, "display_name": "Dup"},
    )
    assert r.status_code == 409


def test_email_case_insensitive_duplicate(client):
    _oidc_only_user("Case@Example.com")
    r = client.post(
        "/auth/register",
        json={"email": "case@example.COM", "password": PASSWORD, "display_name": "Case2"},
    )
    assert r.status_code == 409


def test_login_wrong_password(client, make_user):
    make_user("bob@example.com")
    r = client.post("/auth/login", json={"email": "bob@example.com", "password": "wrong-password"})
    assert r.status_code == 401


def test_login_unknown_email(client):
    r = client.post("/auth/login", json={"email": "ghost@example.com", "password": PASSWORD})
    assert r.status_code == 401


def test_me_requires_token(client):
    assert client.get("/auth/me").status_code == 401
    assert (
        client.get("/auth/me", headers={"Authorization": "Bearer not-a-token"}).status_code == 401
    )


def test_register_short_password_rejected(client):
    r = client.post(
        "/auth/register",
        json={"email": "short@example.com", "password": "short", "display_name": "Short"},
    )
    assert r.status_code == 422


# --- change password (local accounts only) ---


def test_change_password(client, make_user):
    user = make_user("pw@example.com")
    r = client.post(
        "/auth/me/password",
        json={"current_password": "wrong-current", "new_password": "newsecret1"},
        headers=user["headers"],
    )
    assert r.status_code == 401
    r = client.post(
        "/auth/me/password",
        json={"current_password": PASSWORD, "new_password": "short"},
        headers=user["headers"],
    )
    assert r.status_code == 422
    r = client.post(
        "/auth/me/password",
        json={"current_password": PASSWORD, "new_password": "newsecret1"},
        headers=user["headers"],
    )
    assert r.status_code == 200
    assert r.json()["is_local"] is True
    # Old password no longer works, the new one does.
    r = client.post("/auth/login", json={"email": "pw@example.com", "password": PASSWORD})
    assert r.status_code == 401
    r = client.post("/auth/login", json={"email": "pw@example.com", "password": "newsecret1"})
    assert r.status_code == 200


def test_change_password_requires_local_account(client, make_user):
    user = make_user("sso@example.com")
    # Turn the account into a 100% OIDC account (password removed).
    from sqlalchemy import select

    from lemoncello.db import SessionLocal
    from lemoncello.models import User

    db = SessionLocal()
    try:
        u = db.execute(select(User).where(User.email == "sso@example.com")).scalar_one()
        u.password_hash = None
        db.commit()
    finally:
        db.close()
    r = client.post(
        "/auth/me/password",
        json={"current_password": PASSWORD, "new_password": "newsecret1"},
        headers=user["headers"],
    )
    assert r.status_code == 403


def test_change_password_requires_token(client):
    r = client.post(
        "/auth/me/password",
        json={"current_password": PASSWORD, "new_password": "newsecret1"},
    )
    assert r.status_code == 401
