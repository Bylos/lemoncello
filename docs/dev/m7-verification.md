# M7 verification guide

M7 (admin page, global permission levels & user profile) is implemented. It **supersedes
the per-library `guest/manager/owner` role model of M1**: a global user level replaces
per-library write roles, and library visibility becomes an explicit grant list. This
document describes what M7 delivers and how to verify it yourself: automated tests, the
API (Swagger UI), and the React UI in a browser.

## What M7 delivers

### Data model (migration `c3d4e5f6a7b8`)

- `users.level` — new enum `user_level` (`guest` / `standard` / `admin`), migrated from
  the `is_admin` boolean (`is_admin=true` → `admin`, otherwise `standard`); `is_admin`
  is dropped. New accounts (local registration after the first, or OIDC
  auto-provisioning) start as **guest**; the first local account still bootstraps as
  **admin**.
- `libraries.is_restricted` (default `false`) + new table `library_user_grants`
  (composite PK `library_id` + `user_id`, both FK `ON DELETE CASCADE`).
- `library_roles` table and its endpoints are **removed** (superseded).

### Permission rules

- **guest**: read-only on the whole site, including file/audio download, covers,
  thumbnails, players and own playback settings.
- **standard**: guest + create libraries, upload scores, edit library/score metadata,
  covers, thumbnails, audio tracks, retry/rescan, delete libraries and scores.
- **admin**: standard + the admin API/page; always sees all libraries.
- **Visibility**: every library is visible to every user by default; when
  `is_restricted` is true, only users with an explicit grant (and admins) see it —
  `GET /libraries` hides it, and library/score endpoints return 403.

### API (`backend/lemoncello/routers/`)

- `deps.py`: `require_level(min_level)`, `require_library_access(min_level=...)`
  (visibility + level), `require_admin` — all level-based now.
- `admin.py` (all endpoints require admin):
  - `GET /admin/users` — list users (level, local/SSO flags, created_at)
  - `POST /admin/users` — create a local user at any level (not bound by
    `ALLOW_LOCAL_REGISTRATION`, which gates self-registration only); 409 on duplicate email
  - `PATCH /admin/users/{id}` — promote/demote (including admin); 409 when demoting the
    last admin or on unknown user
  - `DELETE /admin/users/{id}` — 204; grants and playback settings cascade (FK), uploaded
    files keep their row with `uploaded_by` NULL; 409 when deleting your own account
  - `GET /admin/libraries` — the library × user visibility matrix
  - `PATCH /admin/libraries/{id}/visibility` — `{is_restricted}`
  - `PUT` / `DELETE /admin/libraries/{id}/grants/{user_id}` — add/remove a grant
- `auth.py`: `GET /auth/me` and register responses expose `level` (no more `is_admin`);
  `PATCH /auth/me` now also accepts `display_name` (profile page) and still merges
  `preferences`.
- `libraries.py` / `scores.py` / `audio_tracks.py`: write endpoints gated on
  `standard+`; library listing and score listing filter by visibility.

### Frontend

- Top bar: the user name is a **button opening a contextual menu** — `Profile`,
  `Administration` (admin only, between Profile and Sign out), `Sign out`.
- `/admin` (admin only; non-admin gets an explicit 403 page): users table with a level
  editor and delete button, create-local-user form, and the visibility matrix
  (per-library "restricted" toggle + per-user grant checkboxes).
- `/profile` (all users): email + level, change display name, and a **typed preferences
  form** generated from the keys the code actually uses (currently `soundfont`, a select
  fed by `GET /soundfonts`). On load the user's preferences JSON is parsed to prefill the
  form; on save the JSON is generated from the form.
- Libraries page: the `+` button and the ⋮ menu (edit/delete) are shown to
  standard/admin only; the per-card "role" label is gone (`restricted` badge instead).

### Tests

- `backend/tests/test_admin.py` — admin API access control (403 for guest/standard,
  401 unauthenticated), user list/create/promote/demote/delete with cascade check,
  last-admin and self-delete guards, the full visibility matrix flow, profile updates.
- `backend/tests/test_permissions.py` — rewritten as a parametrized **level × endpoint
  matrix** (guest/standard/admin × 18 actions) plus unauthenticated 401s.
- Existing suites updated to the new model (`conftest.set_level` helper; default
  visibility replaces the old "grant a role to read" setups).

## How to verify

### Automated

```bash
uv sync
uv run ruff check && uv run ruff format --check
uv run pytest                                   # 226 passed, 1 deselected (slow)
# migration applies on the previous milestone's database (not a recreation):
uv run alembic upgrade head                     # from b2c3d4e5f6a7: is_admin -> level backfill
```

### API (Swagger UI)

```bash
uv run uvicorn lemoncello.api:app --host 127.0.0.1 --port 8000   # Swagger at /docs
```

1. `POST /auth/register` a first account → response `level: "admin"`; a second account →
   `"guest"`. `GET /auth/me` shows `level`.
2. As the guest: `GET /admin/users` → 403; `POST /libraries` → 403; `GET /libraries` → 200
   (default visibility).
3. As admin: `POST /libraries` → 201; `GET /admin/users`; `PATCH
   /admin/users/{guest_id}` `{"level":"standard"}` → 200; `POST /admin/users` creates a
   local user at any level; `PATCH /admin/libraries/{id}/visibility`
   `{"is_restricted":true}` → the guest's `GET /libraries` no longer lists it and
   `GET /libraries/{id}` → 403; `PUT /admin/libraries/{id}/grants/{guest_id}` restores
   it; `DELETE /admin/users/{guest_id}` → 204 (grants/playback settings gone with it).
4. `PATCH /auth/me` `{"display_name": "…", "preferences": {"soundfont": "…"}}` → persisted
   and merged on the next `GET /auth/me`.

### React UI

```bash
cd frontend && pnpm dev        # http://localhost:5173 (proxy to the API)
# or: pnpm build && serve dist/ behind the API origin
```

1. Log in: the top-right user name is a button; its menu shows **Profile** and
   **Sign out** for everyone, plus **Administration** (between them) only for admins.
2. `/profile`: change the display name (top bar updates immediately) and pick the
   soundfont in the preferences form (prefilled from your stored preferences); reload —
   both persist; your level is shown.
3. `/admin` as admin: promote/demote a user in the table, delete one, create a local
   user, restrict a library and tick/untick users in the visibility matrix — the
   libraries page of a non-granted user updates accordingly. As a non-admin, `/admin`
   shows the 403 page.
4. Guest account: no `+` button on Libraries, no ⋮ menus, upload/edit buttons hidden;
   reading, players and downloads still work.

### Expected results

- `uv run pytest`: all green (226 passed).
- Migration from the M6 head backfills `is_admin=true` → `admin`, others → `standard`,
  drops `library_roles`, adds `library_user_grants` + `libraries.is_restricted`.
- The matrix above behaves as described (403 for guest on writes and on admin API,
  visibility default open, restricted libraries hidden without a grant, admins see all).
