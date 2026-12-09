"""OIDC client (M5): discovery, Authorization Code + PKCE, token exchange, claims.

Lemoncello is an OIDC *client* (relying party) only — no IdP is embedded. SSO is
enabled when OIDC_ISSUER + OIDC_CLIENT_ID + OIDC_CLIENT_SECRET are set;
OIDC_REDIRECT_URI defaults to {BASE_URL}/auth/oidc/callback.

The flow state (state + nonce + PKCE code_verifier) is carried between
/auth/oidc/login and /auth/oidc/callback in a short-lived signed cookie (JWT
signed with JWT_SECRET), so no server-side session store is needed.
"""

import secrets
from datetime import UTC, datetime, timedelta

import httpx2
import jwt
from authlib.integrations.httpx_client import OAuth2Client
from authlib.oidc.core import CodeIDToken, UserInfo
from joserfc import jwt as jose_jwt
from joserfc.jwk import KeySet
from joserfc.jws import JWSRegistry

from lemoncello.config import settings

DISCOVERY_PATH = "/.well-known/openid-configuration"
SCOPE = "openid email profile"
FLOW_COOKIE = "lemoncello_oidc_flow"
FLOW_TTL_SECONDS = 600
HTTP_TIMEOUT_SECONDS = 10


def oidc_enabled() -> bool:
    return bool(settings.oidc_issuer and settings.oidc_client_id and settings.oidc_client_secret)


def registration_open() -> bool:
    """Local registration stays available whenever OIDC is off (it is then the only
    way to create an account); otherwise ALLOW_LOCAL_REGISTRATION applies."""
    return not oidc_enabled() or settings.allow_local_registration


def oidc_redirect_uri() -> str:
    return settings.oidc_redirect_uri or f"{settings.base_url.rstrip('/')}/auth/oidc/callback"


def fetch_discovery() -> dict:
    """Fetch the provider's discovery document."""
    resp = httpx2.get(
        f"{settings.oidc_issuer.rstrip('/')}{DISCOVERY_PATH}",
        timeout=HTTP_TIMEOUT_SECONDS,
        follow_redirects=True,
    )
    resp.raise_for_status()
    return resp.json()


def _client(metadata: dict) -> OAuth2Client:
    return OAuth2Client(
        client_id=settings.oidc_client_id,
        client_secret=settings.oidc_client_secret,
        scope=SCOPE,
        redirect_uri=oidc_redirect_uri(),
        code_challenge_method="S256",
        authorization_endpoint=metadata["authorization_endpoint"],
        token_endpoint=metadata["token_endpoint"],
    )


def create_authorization_flow() -> tuple[str, str]:
    """Start an Authorization Code + PKCE flow.

    Returns ``(authorization_url, flow_cookie)`` where the cookie is a signed blob
    carrying state + nonce + code_verifier, valid for FLOW_TTL_SECONDS.
    """
    metadata = fetch_discovery()
    client = _client(metadata)
    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(64)
    url, state = client.create_authorization_url(
        metadata["authorization_endpoint"],
        state=state,
        code_verifier=verifier,
        nonce=nonce,
        redirect_uri=oidc_redirect_uri(),
    )
    cookie = jwt.encode(
        {
            "state": state,
            "nonce": nonce,
            "verifier": verifier,
            "exp": datetime.now(UTC) + timedelta(seconds=FLOW_TTL_SECONDS),
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    return url, cookie


def decode_flow_cookie(cookie: str) -> dict:
    """Verify and decode the signed flow cookie (raises jwt.PyJWTError when invalid)."""
    return jwt.decode(cookie, settings.jwt_secret, algorithms=[settings.jwt_algorithm])


def exchange_code(code: str, flow: dict) -> UserInfo:
    """Exchange the authorization code (PKCE) and validate the ID token claims."""
    metadata = fetch_discovery()
    client = _client(metadata)
    token = client.fetch_token(
        metadata["token_endpoint"],
        grant_type="authorization_code",
        code=code,
        code_verifier=flow["verifier"],
        redirect_uri=oidc_redirect_uri(),
    )
    return validate_id_token(metadata, token, flow["nonce"])


def validate_id_token(metadata: dict, token: dict, nonce: str) -> UserInfo:
    """Validate the id_token signature against the provider JWKS and its claims
    (iss, aud, exp, nonce). The openid scope guarantees an id_token per spec."""
    if "id_token" not in token:
        raise ValueError("The token response contains no id_token")
    resp = httpx2.get(metadata["jwks_uri"], timeout=HTTP_TIMEOUT_SECONDS)
    resp.raise_for_status()
    key_set = KeySet.import_key_set(resp.json())
    alg_values = metadata.get("id_token_signing_alg_values_supported")
    decoded = jose_jwt.decode(
        token["id_token"],
        key=key_set,
        registry=JWSRegistry(algorithms=alg_values, strict_check_header=False),
    )
    options = {"iss": {"values": [metadata["issuer"]]}} if metadata.get("issuer") else None
    claims = CodeIDToken(
        decoded.claims,
        decoded.header,
        options,
        {"nonce": nonce, "client_id": settings.oidc_client_id},
    )
    claims.validate()
    return UserInfo(claims)
