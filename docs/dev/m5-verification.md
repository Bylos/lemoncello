# M5 verification guide

M5 (OIDC compatibility) is implemented and validated. This document describes what M5
delivers and how to verify it yourself: automated tests, the API (Swagger UI), the React
UI in a browser, and a full SSO flow against a disposable test IdP.

## What M5 delivers

### Backend (`backend/lemoncello/`)

- **OIDC client** (`lemoncello/oidc.py`, authlib): discovery
  (`{OIDC_ISSUER}/.well-known/openid-configuration`), Authorization Code + PKCE (S256),
  token exchange, ID-token signature validation against the provider JWKS and claims
  validation (`iss`/`aud`/`exp`/`nonce` via `CodeIDToken`). SSO is enabled when
  `OIDC_ISSUER` + `OIDC_CLIENT_ID` + `OIDC_CLIENT_SECRET` are set; `OIDC_REDIRECT_URI`
  defaults to `{BASE_URL}/auth/oidc/callback`. The app is a client only — no IdP embedded.
- **Flow state** travels in a short-lived (10 min) httponly cookie signed with
  `JWT_SECRET` (state + nonce + PKCE verifier) — no server-side session store needed.
- **Endpoints** (`routers/auth.py`):
  - `GET /auth/config` (public): `{"oidc_enabled": …, "allow_local_registration": …}` —
    drives the login page's SSO button and create-account tab
  - `GET /auth/oidc/login`: 303 redirect to the IdP authorization endpoint; when the IdP
    is unreachable, 303 back to `{FRONTEND_URL}/login?oidc_error=…` (local login unaffected)
  - `GET /auth/oidc/callback`: verifies state, exchanges the code (PKCE), maps `sub` →
    user — **auto-provisioning** on first login, or **linking** onto the existing
    `users` row when the email matches — then 303 to `{FRONTEND_URL}/auth/callback#token=<JWT>`
    (the JWT rides in the fragment, never sent back to a server). Errors (IdP
    `error=…`, bad/expired state, missing claims) redirect to the login page with a
    readable `oidc_error`.
- **Registration gate**: `ALLOW_LOCAL_REGISTRATION` (default `true`). When `false` **and**
  OIDC is enabled, `POST /auth/register` → 403. When OIDC is off, local registration is
  always available (it is the only way in).
- **Bootstrap rule**: the first **local** account (`password_hash IS NOT NULL`) becomes
  the server admin; OIDC auto-provisioned accounts are always normal users
  (promotion happens from the admin page, M7). No schema change: `users.oidc_subject`
  and nullable `password_hash` shipped in M1.
- **Settings** (`config.py`, `.env.example`): `OIDC_*` (unchanged names), new
  `ALLOW_LOCAL_REGISTRATION` and `FRONTEND_URL` (SPA origin for the post-callback
  redirect; dev default `http://localhost:5173`, production = public origin).
  OIDC configuration is **env-only** — no runtime admin toggle.

### Frontend (`frontend/`)

- Login page fetches `GET /auth/config`: shows a **Sign in with SSO** button only when
  `oidc_enabled`, hides the **Create account** tab when registration is closed, and
  displays `?oidc_error=…` as a form error.
- New public route `/auth/callback` (`src/pages/OidcCallback.tsx`): reads `#token=…`
  from the URL fragment, stores it, loads `/auth/me`, lands on `/`; `#error=…` bounces
  to `/login?oidc_error=…`.
- The SSO button is a full-page navigation to `/auth/oidc/login`; the Vite dev proxy
  forwards `/auth/oidc/*` navigations to the API (SPA-route bypass exception), and in
  production the reverse proxy already routes `/auth/*` to the app.

### Tests

- `backend/tests/test_oidc.py` (12 tests, no network: the authlib calls are mocked at
  the `lemoncello.oidc` module boundary, the signed flow cookie is real): config flags,
  registration gate (403 when closed; open when OIDC off even if the flag is false),
  first-local-account bootstrap admin **after** an OIDC user exists, OIDC provisioning
  (non-admin, `password_hash` NULL, password login 401), second login reuses the same
  account, linking local + OIDC on one row by email (local password still works),
  conflicting SSO identity rejected, state mismatch / tampered cookie / IdP error /
  missing params → clean `oidc_error` redirect, IdP unreachable → clean error and
  local auth still works.

## Environment prerequisites (dev machine)

Everything from `m4-verification.md` (PostgreSQL + Redis + MuseScore 4 headless +
soundfont). No new system dependency; new Python dependency: `authlib` (+ `joserfc`,
`cryptography`). For the manual SSO test you also need a disposable IdP (see below).

## Verification commands

Commands are labelled by terminal. **All terminals are WSL terminals** opened at the
repository root.

- **Terminal 1** — long-running API server
- **Terminal 3** — long-running frontend dev server
- **Terminal 4** — one-off commands (quality gate)
- **Terminal 5** — throwaway IdP (Pocket-ID) for the manual SSO test

### Step 0 — one-off checks (Terminal 4, repository root)

```bash
# Quality gate: lint, format, full test suite (~170 tests + 1 slow deselected).
uv sync && uv run ruff check && uv run ruff format --check && uv run pytest
# expect: All checks passed! / already formatted / N passed, 1 deselected

# No new migration in M5 (oidc_subject + nullable password_hash shipped in M1),
# but the chain must still apply on the M4 database:
uv run alembic upgrade head
# expect: no pending migrations (already at head)

# Frontend production build:
cd frontend && pnpm install && pnpm build
# expect: "✓ built in …"
```

### Step 1 — start the API (Terminal 1, repository root)

```bash
uv run uvicorn lemoncello.api:app --reload --host 127.0.0.1 --port 8000
```

### Step 2 — start the frontend (Terminal 3, repository root)

```bash
cd frontend && pnpm dev
```

### Step 3 — API checks without OIDC configured (Swagger UI at http://127.0.0.1:8000/docs)

1. `GET /auth/config` → `{"oidc_enabled": false, "allow_local_registration": true}`.
2. `GET /auth/oidc/login` → 404 (`OIDC is not configured`).
3. `POST /auth/register` + `POST /auth/login` still work; first registered account is admin.

### Step 4 — UI checks without OIDC configured (http://localhost:5173)

1. Login page: **no SSO button**, Create account tab visible, local sign-in works.

### Step 5 — full SSO flow against a disposable IdP (manual)

Easiest throwaway IdP: **Pocket-ID as a single static binary** (no Java, no Docker):

```bash
# Terminal 5 — Pocket-ID, port 1411 by default, data in ./data
mkdir -p /tmp/pocketid && cd /tmp/pocketid
curl -fL -o pocket-id https://github.com/pocket-id/pocket-id/releases/latest/download/pocket-id_linux_amd64
chmod +x pocket-id
ENCRYPTION_KEY=$(openssl rand -base64 32) APP_URL=http://localhost:1411 ./pocket-id
```

1. Open **http://localhost:1411/setup** and create the first (admin) user. Pocket-ID is
   passkey-first: when the browser's WebAuthn dialog opens, choose **“Use another device →
   Security key”**, plug the key, wait for the blink, **touch it** — touching is what
   *enrolls* the credential. (A key never enrolled for this site answers “this key doesn't
   seem familiar”: that message is about *signing in*; at setup you are *registering*.)
   If the physical key is troublesome, pick **“This device” / Windows Hello** instead —
   `localhost` is a secure context. Prefer Chrome or Edge for security keys.
2. In the Pocket-ID admin: **OIDC Clients → Add client** → name « Lemoncello », redirect
   URI `http://localhost:5173/auth/oidc/callback` → note the **Client ID** and **Client
   Secret**. Also create a test user (**Users**) with its own passkey — that is the account
   you will use for the SSO button.
3. `.env` at the **repository root** (BASE_URL is the browser-facing origin: the Vite
   dev server proxies `/auth/oidc/*` to the API on :8000):

```bash
BASE_URL=http://localhost:5173
FRONTEND_URL=http://localhost:5173
OIDC_ISSUER=http://localhost:1411
OIDC_CLIENT_ID=<client id from Pocket-ID>
OIDC_CLIENT_SECRET=<client secret>
# OIDC_REDIRECT_URI left unset → defaults to {BASE_URL}/auth/oidc/callback
```

4. **Restart Terminal 1 from the repository root.** The `.env` is read relative to the
   process working directory at startup — a server launched from `frontend/` silently runs
   with default settings (no SSO button). `--reload` does not re-read `.env` on this DrvFs
   mount, restart the process. Then verify and hard-refresh the browser (Ctrl+Shift+R):

```bash
curl -s http://127.0.0.1:8000/auth/config
# expect: {"oidc_enabled":true,"allow_local_registration":true}
```

5. Login page now shows **Sign in with SSO** → click → redirected to Pocket-ID →
   authenticate with the test user's passkey → redirected back → logged in; the user was
   **auto-created** (`GET /auth/me` in Swagger with the Bearer token, `is_admin` false).
6. Sign out, SSO again → **same account** (same user id in `/auth/me`, no duplicate).
7. Create a **local** account with the same email as the SSO user, then SSO again →
   both accesses land on the **same profile** (same id). Note: to link, the IdP account
   must be a *new* `sub` with the local account's email (an existing `sub` always matches
   first). After linking, the SSO access inherits the local account's library roles.
   **M1 visibility rule**: a non-admin user only sees libraries where they have a role
   (`GET /libraries` is empty for a fresh OIDC account until a role is granted via
   `PUT /libraries/{id}/members/{user_id}` by an owner/admin — M7 makes all libraries
   visible by default).
8. With `ALLOW_LOCAL_REGISTRATION=false` in `.env` + OIDC on: `POST /auth/register` →
   403 (Swagger), and the login page hides the **Create account** tab; local login still
   works. With OIDC **off**, registration stays open even with the flag `false`.
9. Stop Pocket-ID, click **Sign in with SSO** → back on the login page with a readable
   error message; local login still functional.
10. First local account created on a fresh database is admin even if an OIDC user
    logged in before (covered by `test_oidc.py`).

Alternative IdP: **Keycloak** (`./kc.sh start-dev --http-port=8080`, needs Java 17+), client
in a realm with redirect URI `http://localhost:5173/auth/oidc/callback`, then
`OIDC_ISSUER=http://localhost:8080/realms/<realm>`.

## Validation criteria mapping

- [x] Test IdP (Pocket-ID/Keycloak disposable): SSO button visible, full flow,
      user auto-created on first login — step 5.5 (manual) + `test_oidc.py`.
- [x] Second login: account reused, no duplicate — `test_oidc_provision_then_second_login_reuses_account`.
- [x] Same user with local + OIDC: both accesses → same profile —
      `test_oidc_links_local_account_on_same_email` + step 5.7.
- [x] OIDC not configured: no SSO button, local login works — steps 3-4 +
      `test_config_oidc_disabled_by_default`.
- [x] IdP unavailable: clean error message, local login still functional —
      `test_oidc_login_idp_unavailable_clean_error_and_local_auth_still_works` + step 5.9.
- [x] `ALLOW_LOCAL_REGISTRATION=false`: `POST /auth/register` → 403, no create-account
      button, local login works — `test_register_403_when_registration_closed` /
      `test_register_open_when_oidc_off_even_if_flag_false` + step 5.8.
- [x] First OIDC login creates a **non-admin** account; only the first local account
      bootstraps as admin — `test_first_local_account_is_admin_even_after_an_oidc_user`.
