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

- 65 pytest tests in `backend/tests/` (auth, parametrized role × endpoint matrix, upload /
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

## Verification commands (run from the repository root)

1. Quality gate:

   ```bash
   uv sync && uv run ruff check && uv run ruff format --check && uv run pytest
   # expect: All checks passed! / already formatted / 65 passed
   ```

2. Migration on the existing M0 database (migration, not recreation):

   ```bash
   uv run alembic upgrade head
   psql postgresql://lemoncello:lemoncello@localhost:5432/lemoncello -c '\dt'
   # expect: alembic_version + the 7 new tables
   ```

3. API + Swagger UI:

   ```bash
   uv run uvicorn lemoncello.api:app --host 0.0.0.0 --port 8000
   # Swagger UI: http://localhost:8000/docs
   ```

   Guided manual scenario in Swagger (all steps should succeed):

   1. `POST /auth/register` a first account → `is_admin: true`; a second account → `false`
   2. `POST /auth/login` → copy the `access_token`, click **Authorize** in Swagger, paste
      `Bearer <token>`
   3. `POST /libraries` `{"name": "Piano"}` → 201, `role: "owner"`
   4. `POST /libraries/{id}/scores/upload` with a real PDF file → 201, `status: "pending"`,
      one entry in `source_files`
   5. Upload the same file again → **409** (SHA-256 duplicate)
   6. Upload a text file renamed `.pdf` → **415**
   7. Upload a real `.mscz` (ZIP with `META-INF/container.xml`) → 201, format `mscz`
   8. `GET /libraries/{id}/scores?sort=title&order=asc&page=1&page_size=10` → paginated result
   9. `DELETE /scores/{id}` → 204; check the folder is gone under `$DATA_DIR/libraries/...`

4. Frontend:

   ```bash
   cd frontend && pnpm install && pnpm dev    # http://localhost:5173/ (proxies the API on :8000)
   pnpm build                                  # expect: dist/ produced without error
   ```

   Guided manual scenario in the browser (API running on :8000):

   1. Open http://localhost:5173/ → redirected to the login page; create an account
      (first account = admin) or sign in
   2. Create a library on the home page; it appears in the grid with its score count
   3. Open the library → scores view; upload a PDF via the **Upload score** button → the new
      score appears with status `pending`
   4. Switch Grid/List, change sort/order, type a search or a tag filter, paginate
   5. Sign out, sign back in → still authenticated flow works

5. Check the on-disk layout after uploads:

   ```bash
   find $DATA_DIR/libraries -type f
   # expect: {DATA_DIR}/libraries/{library_id}/scores/{score_id}/original.{pdf|mscz|...}
   ```

## Notes

- Scores are created with status `pending`; the conversion to `ready` arrives with M2.
- `audio_tracks` and `derived_files` tables exist but are only populated from M2/M4.
- OIDC is not part of M1 (M5); the `oidc_subject` column and settings are already in place.
