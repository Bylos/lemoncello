"""M5 OIDC: config flags, registration gate, bootstrap admin rule, SSO flow
(auto-provisioning, account linking, state/CSRF, IdP errors).

The network-facing authlib calls are monkeypatched at the module boundary
(oidc.create_authorization_flow / oidc.exchange_code); the signed flow cookie is
real (JWT signed with JWT_SECRET), so the cookie + state path is exercised for real.
"""

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import jwt as pyjwt
import pytest
from conftest import PASSWORD

from lemoncello import oidc
from lemoncello.config import settings

IDP_AUTH_URL = "https://idp.example.com/authorize?client_id=lemoncello"
FRONTEND = settings.frontend_url.rstrip("/")


@pytest.fixture
def oidc_on(monkeypatch):
    monkeypatch.setattr(settings, "oidc_issuer", "https://idp.example.com")
    monkeypatch.setattr(settings, "oidc_client_id", "lemoncello")
    monkeypatch.setattr(settings, "oidc_client_secret", "test-secret")


def flow_cookie(state: str = "state-1") -> str:
    return pyjwt.encode(
        {
            "state": state,
            "nonce": "nonce-1",
            "verifier": "verifier-1",
            "exp": datetime.now(UTC) + timedelta(minutes=5),
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )


def mock_idp(monkeypatch, claims: dict, state: str = "state-1"):
    """Make the OIDC login endpoint redirect to a fake IdP and the callback return
    the given claims, without any network access."""
    monkeypatch.setattr(
        oidc, "create_authorization_flow", lambda: (IDP_AUTH_URL, flow_cookie(state))
    )
    monkeypatch.setattr(oidc, "exchange_code", lambda code, flow: claims)


def run_sso_login(client, state: str = "state-1") -> str:
    """Full flow through the real endpoints; returns the issued JWT."""
    r = client.get("/auth/oidc/login", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == IDP_AUTH_URL
    r = client.get(f"/auth/oidc/callback?code=code-1&state={state}", follow_redirects=False)
    assert r.status_code == 303
    location = r.headers["location"]
    assert location.startswith(f"{FRONTEND}/auth/callback#token=")
    return location.split("#token=")[1]


def login_error_of(r) -> str:
    location = r.headers["location"]
    assert location.startswith(f"{FRONTEND}/login?oidc_error=")
    return parse_qs(urlparse(location).query)["oidc_error"][0]


# --- public config + registration gate ---


def test_config_oidc_disabled_by_default(client):
    r = client.get("/auth/config")
    assert r.status_code == 200
    # Empty database: registration is open (bootstrap admin) and the local form shows.
    assert r.json() == {
        "oidc_enabled": False,
        "oidc_name": "SSO",
        "oidc_host": None,
        "oidc_issuer": None,
        "registration_open": True,
        "local_login_visible": True,
        "language": "en",
    }
    # No SSO entry point when OIDC is not configured.
    assert client.get("/auth/oidc/login", follow_redirects=False).status_code == 404


def test_config_oidc_enabled(client, oidc_on):
    r = client.get("/auth/config")
    assert r.json() == {
        "oidc_enabled": True,
        "oidc_name": "SSO",
        "oidc_host": None,
        "oidc_issuer": "https://idp.example.com",
        "registration_open": True,
        "local_login_visible": True,
        "language": "en",
    }


def test_config_oidc_name_custom(client, oidc_on, monkeypatch):
    """OIDC_NAME labels the SSO button and the back link on the login page."""
    monkeypatch.setattr(settings, "oidc_name", "Authentik")
    cfg = client.get("/auth/config").json()
    assert cfg["oidc_name"] == "Authentik"
    assert cfg["oidc_issuer"] == "https://idp.example.com"


def test_config_oidc_host_portal_url(client, oidc_on, monkeypatch):
    """OIDC_HOST is the portal URL targeted by the login page back link,
    distinct from the issuer advertised by the IdP."""
    monkeypatch.setattr(settings, "oidc_host", "https://auth.example.com")
    cfg = client.get("/auth/config").json()
    assert cfg["oidc_host"] == "https://auth.example.com"
    assert cfg["oidc_issuer"] == "https://idp.example.com"


def test_config_hide_local_login_only_with_oidc(client, oidc_on, monkeypatch):
    monkeypatch.setattr(settings, "hide_local_login", True)
    cfg = client.get("/auth/config").json()
    assert cfg["oidc_enabled"] is True
    assert cfg["local_login_visible"] is False  # OIDC-only mode: SSO button only
    # Ignored when OIDC is off — the local form is then the only way in.
    monkeypatch.setattr(settings, "oidc_client_id", None)
    cfg = client.get("/auth/config").json()
    assert cfg["oidc_enabled"] is False
    assert cfg["local_login_visible"] is True


def test_register_closed_after_first_local_even_with_oidc(client, oidc_on, make_user):
    make_user("someone@example.com")
    cfg = client.get("/auth/config").json()
    assert cfg["registration_open"] is False
    r = client.post(
        "/auth/register",
        json={"email": "a@example.com", "password": PASSWORD, "display_name": "A"},
    )
    assert r.status_code == 403
    # Local login is unaffected.
    r = client.post("/auth/login", json={"email": "a@example.com", "password": PASSWORD})
    assert r.status_code == 401


# --- bootstrap admin: first LOCAL account only ---


def test_first_local_account_is_admin_even_after_an_oidc_user(client, oidc_on, monkeypatch):
    mock_idp(monkeypatch, {"sub": "sso-1", "email": "sso@example.com", "name": "SSO"})
    token = run_sso_login(client)
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert me["email"] == "sso@example.com"
    assert me["level"] == "guest"  # OIDC-provisioned accounts are never admin (M7: guest)

    r = client.post(
        "/auth/register",
        json={"email": "local@example.com", "password": PASSWORD, "display_name": "Local"},
    )
    assert r.status_code == 201
    assert r.json()["level"] == "admin"  # first LOCAL account bootstraps as admin


# --- SSO flow: provisioning, reuse, linking ---


def test_oidc_provision_then_second_login_reuses_account(client, oidc_on, monkeypatch):
    claims = {"sub": "sso-42", "email": "jane@example.com", "name": "Jane Doe"}
    mock_idp(monkeypatch, claims)

    token1 = run_sso_login(client)
    me1 = client.get("/auth/me", headers={"Authorization": f"Bearer {token1}"}).json()
    assert me1["email"] == "jane@example.com"
    assert me1["display_name"] == "Jane Doe"
    assert me1["level"] == "guest"

    token2 = run_sso_login(client)
    me2 = client.get("/auth/me", headers={"Authorization": f"Bearer {token2}"}).json()
    assert me2["id"] == me1["id"]  # same account, no duplicate

    # A 100% OIDC account has no password: local login must not work for it.
    r = client.post("/auth/login", json={"email": "jane@example.com", "password": PASSWORD})
    assert r.status_code == 401


def test_oidc_links_local_account_on_same_email(client, oidc_on, monkeypatch, make_user):
    local = make_user("link@example.com")
    mock_idp(monkeypatch, {"sub": "sso-9", "email": "link@example.com", "name": "Linked"})
    token = run_sso_login(client)
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert me["id"] == local["id"]  # same profile: local + OIDC on one users row
    # The local password still works after linking.
    r = client.post("/auth/login", json={"email": "link@example.com", "password": PASSWORD})
    assert r.status_code == 200


def test_oidc_rejects_linking_to_a_different_sso_identity(client, oidc_on, monkeypatch, make_user):
    local = make_user("taken@example.com")
    mock_idp(monkeypatch, {"sub": "sso-a", "email": "taken@example.com"})
    run_sso_login(client)
    # Same email, different sub: the row is already linked to sso-a.
    mock_idp(monkeypatch, {"sub": "sso-b", "email": "taken@example.com"})
    r = client.get("/auth/oidc/login", follow_redirects=False)
    r = client.get("/auth/oidc/callback?code=code-1&state=state-1", follow_redirects=False)
    assert "oidc_error=" in r.headers["location"]
    me = client.get("/auth/me", headers=local["headers"]).json()
    assert me["id"] == local["id"]


# --- SSO flow: errors must be clean and must not break local auth ---


def test_oidc_callback_rejects_state_mismatch(client, oidc_on, monkeypatch):
    mock_idp(monkeypatch, {"sub": "sso-1", "email": "x@example.com"})
    client.get("/auth/oidc/login", follow_redirects=False)
    r = client.get("/auth/oidc/callback?code=code-1&state=forged", follow_redirects=False)
    assert r.status_code == 303
    assert "Invalid sign-in state" in login_error_of(r)
    # No user was created.
    r = client.post("/auth/login", json={"email": "x@example.com", "password": PASSWORD})
    assert r.status_code == 401


def test_oidc_callback_rejects_tampered_cookie(oidc_on):
    # Fresh client so the jar holds only the tampered cookie (set on the instance,
    # not per-request — per-request cookies are deprecated in the TestClient).
    from fastapi.testclient import TestClient

    from lemoncello.api import app

    c = TestClient(app)
    c.cookies.set(oidc.FLOW_COOKIE, "not-a-jwt")
    r = c.get("/auth/oidc/callback?code=code-1&state=state-1", follow_redirects=False)
    assert "Invalid or expired sign-in session" in login_error_of(r)


def test_oidc_callback_handles_idp_error_and_missing_params(client, oidc_on, monkeypatch):
    mock_idp(monkeypatch, {"sub": "sso-1", "email": "x@example.com"})
    r = client.get("/auth/oidc/callback?error=access_denied", follow_redirects=False)
    assert r.status_code == 303
    assert "access_denied" in login_error_of(r)
    r = client.get("/auth/oidc/callback", follow_redirects=False)
    assert "Missing" in login_error_of(r)


def test_oidc_login_idp_unavailable_clean_error_and_local_auth_still_works(
    client, oidc_on, monkeypatch
):
    import httpx2

    def boom():
        raise httpx2.ConnectError("connection refused")

    monkeypatch.setattr(oidc, "create_authorization_flow", boom)
    r = client.get("/auth/oidc/login", follow_redirects=False)
    assert r.status_code == 303
    assert "SSO provider" in login_error_of(r)
    # Local auth is unaffected.
    r = client.post(
        "/auth/register",
        json={"email": "local@example.com", "password": PASSWORD, "display_name": "L"},
    )
    assert r.status_code == 201
    r = client.post("/auth/login", json={"email": "local@example.com", "password": PASSWORD})
    assert r.status_code == 200
