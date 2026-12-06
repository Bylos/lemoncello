# M1 verification guide

M1 (application core: auth, libraries, scores) is implemented and validated. This document
describes what M1 delivers and how to verify it yourself, both via the API (Swagger UI) and the
React UI.

## What M1 delivers

### Backend (`backend/lemoncello/`)

- **Schema v1** (migration `bdc7337ccc0c`): `users` (email CITEXT unique, `password_hash`,
  `is_admin`, `oidc_subject`, `preferences` JSONB), `libraries`, `library_roles`
  (guest/manager/owner), `scores` (status `pending|processing|ready|failed`, `metadata` JSONB),
  `source_files` (SHA-256 checksum, format enum), `derived_files`, `audio_tracks`, with indexes
  and FK cascades.
- **Local auth**: `POST /auth/register`, `POST /auth/login`, `GET /auth/me`; argon2id hashing
  (argon2-cffi), JWT Bearer sessions (`JWT_SECRET`, `JWT_EXPIRE_MINUTES`). The **first
  registered account becomes the server admin**.
- **Libraries**: CRUD + members management (`PUT/DELETE /libraries/{id}/members/{user_id}`),
  visibility restricted to libraries where the user has a role (admins see all), last-owner
  guard, on-disk folder removed on delete.
- **Scores**: upload `POST /libraries/{id}/scores/upload` (multipart) — streamed SHA-256,
  duplicate detection within the library (409), real MIME validation via python-magic (fake
  extension → 415, size limit → 413), file stored at
  `{DATA_DIR}/libraries/{library_id}/scores/{score_id}/original.{ext}`, score created `pending`.
  `POST /scores/{id}/source_files`, `GET/PATCH/DELETE /scores/{id}`,
  `GET /scores/{id}/files/{file_id}/download`. Deleting a score deletes its folder, no orphans.
- **Paginated listing**: `GET /scores` and `GET /libraries/{id}/scores` with
  `view=list|grid`, `sort=title|composer|created_at|updated_at|duration_seconds|status`,
  `order=asc|desc`, `page`, `page_size`, filters `library_id`, `tag`, `instrument`, `q`, `status`.
- **Permissions**: dependency factory `require_library_access(min_role=...)`; manager and above
  may upload/edit/delete scores; owner manages members and the library; admin bypasses.

### Frontend (`frontend/`)

React 18 + TypeScript + Vite, react-router-dom + TanStack Query, hand-written CSS (M1 scope;
MUI/HeroUI-style component library remains planned for the M3/M4 player screens per
`docs/architecture.md` §3.4 — deliberate deviation recorded here, roadmap unchanged).
Pages: `/login` (sign in / create account), `/` (libraries grid + create), `/libraries/:id`
(scores grid/list, sort, search, tag filter, pagination, upload button for manager+).
Vite dev proxy forwards `/auth`, `/libraries`, `/scores` to `http://localhost:8000`.

### Tests and CI

- 66 pytest tests in `backend/tests/` (auth, parametrized role × endpoint matrix, upload /
  dedup / MIME / size limit, pagination / sorting / filters, deletion without orphans) run
  against the dedicated `lemoncello_test` database selected via the `DATABASE_URL` env var,
  with `DATA_DIR` redirected to a temp directory.
- CI (`.github/workflows/ci.yml`) now starts a PostgreSQL 16 service (`lemoncello_test`),
  installs `libmagic1t64` for python-magic, pins `UV_PYTHON=3.12`, and sets
  `DATABASE_URL`/`DATA_DIR` for the test step.

## Environment prerequisites (dev machine)

- uv, Python 3.12, Node 20+ with pnpm
- PostgreSQL 16 on localhost:5432 with role `lemoncello` / password `lemoncello` and databases
  `lemoncello` (dev) and `lemoncello_test` (tests, `CREATE EXTENSION citext` is done by the
  tests/migration)
- Redis on localhost:6379 (not needed for M1 tests, needed from M2)
- `libmagic1t64` system package on Ubuntu 24.04+ (`libmagic1` on older releases) for python-magic
- The storage directory must exist and be writable by the user running the API:

  ```bash
  sudo mkdir -p /data && sudo chown "$USER" /data    # or point DATA_DIR elsewhere in .env
  ```

## Verification commands

Commands are labelled by terminal. **All terminals are WSL terminals** opened at the repository
root; the browser may be the Windows one (WSL2 forwards `localhost` automatically).

- **Terminal 1** — long-running API server (keep it open, do not Ctrl+C while testing):
- **Terminal 2** — long-running frontend dev server (keep it open while testing the UI):
- **Terminal 3** — one-off commands (quality gate, migrations, disk checks); the prompt returns
  after each command.

### Step 0 — one-off checks (Terminal 3, repository root)

```bash
# Quality gate: install deps, lint, format check, run the test suite (66 tests, ~1 min).
# Objective: prove the code is sound and CI will stay green.
uv sync && uv run ruff check && uv run ruff format --check && uv run pytest
# expect: All checks passed! / already formatted / 66 passed

# Apply migrations on the existing dev database (migration, not recreation — global
# validation criterion n°2), then list the tables.
uv run alembic upgrade head
psql postgresql://lemoncello:lemoncello@localhost:5432/lemoncello -c '\dt'
# expect: alembic_version + the 7 new tables (users, libraries, library_roles, scores,
# source_files, derived_files, audio_tracks)
```

### Step 1 — start the API (Terminal 1, repository root)

```bash
# Long-running API server on port 8000. Objective: serve the REST API that Swagger UI
# (http://localhost:8000/docs) and the Vite proxy (terminal 2) will talk to.
# Keep this terminal open; watch it for tracebacks if a request returns 500.
uv run uvicorn lemoncello.api:app --reload --host 0.0.0.0 --port 8000
```

Guided manual scenario in **Swagger UI** (Windows browser, http://localhost:8000/docs — use
**Try it out** → **Execute** on each endpoint and check the response code):

1. `POST /auth/register` a first account → 201, `is_admin: true`; a second account → `false`
2. `POST /auth/login` → 200, copy the `access_token`; click **Authorize** (lock icon), paste
   `Bearer <token>`; `GET /auth/me` → 200
3. `POST /libraries` `{"name": "Piano"}` → 201, `role: "owner"`
4. `POST /libraries/{id}/scores/upload` with a real PDF file → 201, `status: "pending"`,
   one entry in `source_files`
5. Upload the same file again → **409** (SHA-256 duplicate)
6. Upload a text file renamed `.pdf` → **415**
7. Upload a real `.mscz` (ZIP containing `META-INF/container.xml`) → 201, format `mscz`
8. `GET /libraries/{id}/scores?sort=title&order=asc&page=1&page_size=10` → paginated result
   (`total`, `items`)
9. `DELETE /scores/{id}` → **204**; then `GET /scores/{id}` → **404**

### Step 2 — start the frontend dev server (Terminal 2, repository root)

```bash
# Objective: serve the React UI on http://localhost:5173/, proxying API calls to :8000.
# Keep this terminal open while testing the UI (Ctrl+C to stop it).
cd frontend && pnpm install && pnpm dev
```

In a **third terminal** (Terminal 3), verify the production build still works:

```bash
# Objective: prove the frontend compiles for production (dist/ bundle without errors).
cd frontend && pnpm build
# expect: "✓ built in …" and dist/ produced
```

Guided manual scenario in the **browser** (Windows browser, http://localhost:5173/):

1. Redirected to the login page → create an account (first account = admin) or sign in
2. Create a library on the home page; it appears in the grid with its score count
3. Open the library → scores view; upload a PDF via the **Upload score** button → the new
   score appears with status `pending`
4. Switch Grid/List, change sort/order, type a search or a tag filter, paginate
5. Sign out, sign back in → the session flow still works

### Step 3 — check the on-disk layout (Terminal 3)

```bash
# Objective: confirm uploaded files land in the expected tree (and disappear on delete).
find $DATA_DIR/libraries -type f
# expect: {DATA_DIR}/libraries/{library_id}/scores/{score_id}/original.{pdf|mscz|...}
# after step 1.9 (DELETE), the deleted score's folder is gone, no orphans
```

## Cleanup after the manual tests (Terminal 3, repository root)

The manual tests leave traces only in the **dev database** and in **`$DATA_DIR`**. Clean them
to restart from a pristine state (e.g. so that the first `POST /auth/register` becomes admin
again):

```bash
# Empty the dev database (cascades remove scores, files, roles).
# Objective: remove test users/libraries/scores created during the manual scenario.
psql postgresql://lemoncello:lemoncello@localhost:5432/lemoncello \
  -c "TRUNCATE users, libraries, library_roles, scores, source_files, derived_files, audio_tracks CASCADE;"

# Remove uploaded test files from the storage directory.
# Objective: empty $DATA_DIR/libraries (the directory itself stays, owned by your user).
rm -rf "$DATA_DIR/libraries"
```

Nothing else to clean:

- the **`lemoncello_test` database** is wiped and recreated by the pytest suite on every run;
- the **git working tree** is untouched by the tests (`.env`, `.venv/`, `node_modules/`,
  `dist/` are gitignored);
- the **browser** keeps the JWT in `localStorage` for localhost:5173 — cleared by the
  **Sign out** button.

Stop the long-running servers with **Ctrl+C** in Terminal 1 (API) and Terminal 2 (Vite).

## Notes

- Scores are created with status `pending`; the conversion to `ready` arrives with M2.
- `audio_tracks` and `derived_files` tables exist but are only populated from M2/M4.
- OIDC is not part of M1 (M5); the `oidc_subject` column and settings are already in place.

## Notes for the agent implementing M2

- Package: `backend/lemoncello/`, importable as `lemoncello.*` after `uv sync`. Routers live in
  `backend/lemoncello/routers/` and are mounted in `lemoncello/api.py` (`auth`, `libraries`,
  `scores`).
- Settings singleton: `from lemoncello.config import settings` (env vars override `.env`).
  M2 needs: `redis_url` (Celery broker — already a dependency), `data_dir`, `base_url`.
- Models: `from lemoncello.db import Base`; all tables in `lemoncello/models.py`. New tables →
  `uv run alembic revision --autogenerate -m "…"` (env.py imports the models) then
  `uv run alembic upgrade head`. Enums are `enum.StrEnum`; `Score.metadata_json` maps to the
  `metadata` column.
- Auth: JWT Bearer (`Authorization: Bearer <token>` from `POST /auth/login`); dependency
  `get_current_user` in `deps.py`; per-library permission factory
  `require_library_access(min_role=LibraryRole.manager)` returns `(user, db, library)`.
  First registered user is admin.
- Storage layout: `storage.py` helpers `library_dir()` / `score_dir()` under
  `{DATA_DIR}/libraries/{library_id}/scores/{score_id}/`. Scores are uploaded with status
  `pending`; M2 moves them through `processing` to `ready`/`failed` and writes `derived_files`
  rows (kinds `musicxml`/`pdf_export`/`thumbnail`, plus `generator_version`).
- Upload format detection lives in `routers/scores.py::detect_format` (python-magic + ZIP
  content sniffing for `.mscz`/`.gpx`). Keep it content-based, not extension-based.
- MuseScore must run **as a subprocess** (`xvfb-run -a /usr/local/bin/mscore4.AppImage …`),
  never linked; check the output file exists (the CLI fails silently). Celery + Redis are
  already dependencies; the worker module does not exist yet — create `lemoncello/worker.py`
  (`celery -A lemoncello.worker worker`).
- Tests: `backend/tests/conftest.py` sets `DATABASE_URL` to `lemoncello_test`, redirects
  `DATA_DIR` to a temp dir, truncates all tables between tests; use the `client`, `make_user`,
  `admin`, `library` fixtures. Quality gate (enforced by CI): `uv run ruff check`,
  `uv run ruff format --check`, `uv run pytest` (66 tests). CI runs a PostgreSQL 16 service and
  installs `libmagic1t64`; `UV_PYTHON=3.12` is pinned.
- Frontend: pages under `frontend/src/pages/`, API client `src/api.ts` (Bearer token in
  localStorage), Vite proxy for `/auth`, `/libraries`, `/scores` in `vite.config.ts`. pnpm 12:
  build-script approvals live in `frontend/pnpm-workspace.yaml` (`allowBuilds`), not in the
  `pnpm` field of `package.json`.
- Dev environment: `/data` must exist and be writable (`sudo mkdir -p /data && sudo chown
  "$USER" /data`) — the API logs a warning at startup and uploads return a readable 500
  otherwise.
- Git: remote `origin` = `git@github.com:Bylos/lemoncello.git` (SSH configured, passwordless
  push). Commit per logical step with the Mistral Vibe trailer; pushing to `master` triggers
  CI. Never commit `.env`, `.venv/`, `node_modules/`, `dist/`.
