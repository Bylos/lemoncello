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
    assert "password" not in body and "password_hash" not in body

    r = client.post("/auth/login", json={"email": "alice@example.com", "password": PASSWORD})
    assert r.status_code == 200
    token = r.json()["access_token"]
    assert r.json()["token_type"] == "bearer"

    r = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.json()["email"] == "alice@example.com"


def test_second_user_is_guest_by_default(client):
    client.post(
        "/auth/register",
        json={"email": "first@example.com", "password": PASSWORD, "display_name": "First"},
    )
    r = client.post(
        "/auth/register",
        json={"email": "second@example.com", "password": PASSWORD, "display_name": "Second"},
    )
    assert (
        r.json()["level"] == "guest"
    )  # new users start as guests (M7), promoted from the admin page


def test_duplicate_email_rejected(client):
    payload = {"email": "dup@example.com", "password": PASSWORD, "display_name": "Dup"}
    assert client.post("/auth/register", json=payload).status_code == 201
    r = client.post("/auth/register", json=payload)
    assert r.status_code == 409


def test_email_case_insensitive_duplicate(client):
    client.post(
        "/auth/register",
        json={"email": "Case@Example.com", "password": PASSWORD, "display_name": "Case"},
    )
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
