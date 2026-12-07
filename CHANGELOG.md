# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Convention: changes are documented under `[Unreleased]` with each commit/push (each CI run covers
the corresponding entry). Before each release, `[Unreleased]` is renamed to the release version
and date, and a fresh empty `[Unreleased]` section is opened.

## [Unreleased]

### Changed

- `docs/roadmap.md`: user-editable thumbnails (online image URL or PNG/JPEG upload) added to the M2 scope; online metadata scraping (IMSLP first, then MusicBrainz) added to V2
- Upload: PDF/MIDI/MP3/OGG scores are `ready` immediately (natively readable); only notation formats (`.mscz`, `.gpx`, `.gp`, `.gp5`) stay `pending` and go through the conversion worker

### Added

- UI: library covers — `PUT /libraries/{id}/cover` (owner+, multipart; PNG/JPEG/WebP/GIF validated with python-magic, size limit) and `GET /libraries/{id}/cover` (any member); `LibraryOut.has_cover`; image helpers shared in `lemoncello/images.py` (score thumbnails refactored onto it); the cover lives as `cover.<ext>` in the library folder and is removed with it on delete; 4 new tests in `backend/tests/test_libraries.py`
- UI: Libraries page — fixed-height cover slot between the title and the description (empty placeholder when the library has no cover), per-card ⋮ context menu (owner/admin) with **Edit library** (name/description/cover dialog) and **Delete Library**, cover upload in the create-library dialog
- UI: the score upload dialog now accepts an optional thumbnail, uploaded right after the score via `PUT /scores/{id}/thumbnail`
- UI: site logo `frontend/public/logo.svg` wired into the graphic charter — favicon (`index.html`), large centered icon on the login page, small icon left of the "Lemoncello" title in the top bar
- M2 conversion pipeline:
  - Celery worker `lemoncello/worker.py` (`uv run celery -A lemoncello.worker worker`), broker/result from `REDIS_URL`, one conversion at a time per worker (`worker_prefetch_multiplier=1`), task time limits from `CONVERSION_TIMEOUT_SECONDS`
  - conversion core `lemoncello/conversion.py`: `xvfb-run -a $MSCORE_PATH -o score.mxl original.{mscz,gpx,gp,gp5}` subprocess (GPL containment; output-file existence checked, not the exit code — the MuseScore 4 CLI fails silently), derived PDF export, first-page PNG thumbnail via `pdftoppm` (poppler-utils), metadata extraction from the `.mxl` (title, composer, duration), states `pending → processing → ready/failed` with a readable `metadata.error`
  - `generator_version` (MuseScore version) recorded on every derived file; custom thumbnails survive rescans
  - uploads of notation formats enqueue `lemoncello.convert_score`; `POST /scores/{id}/retry` (manager+, works from `failed` and from a stuck `processing`) and `POST /libraries/{id}/rescan` (manager+, deletes derived files and re-queues the whole library, tags/metadata intact)
  - `GET /scores/{id}/files/{file_id}/download` now serves derived files too; `GET /scores/{id}/thumbnail`
  - user-replaceable thumbnail `PUT /scores/{id}/thumbnail` (manager+): PNG/JPEG/WebP/GIF upload (python-magic validated) or online image URL fetched and validated server-side
  - settings: `MSCORE_PATH`, `PDFTOPPM_PATH`, `CONVERSION_TIMEOUT_SECONDS`, `MAX_THUMBNAIL_BYTES`, `THUMBNAIL_URL_TIMEOUT_SECONDS`
  - 24 new pytest tests (fake mscore/pdftoppm binaries: success, silent-failure, missing source, retry, rescan, thumbnails incl. blank-field Swagger cases, permissions) + one real-conversion integration test marked `slow` (`backend/tests/fixtures/real.mscz`, runs with `pytest -m slow`, deselected by default and skipped in CI)
  - frontend: status badges with polling while conversions run, retry and rescan buttons (manager+), thumbnail display and custom thumbnail upload; upload dialog with directly editable metadata fields; per-card context menu (⋮) with **Edit metadata** dialog (all score fields + thumbnail upload) and **Delete score** (manager+); **Sign out** always visible in the top bar next to the user name; **+** button next to the "Libraries" title opening a new-library pop-up; Upload/Rescan buttons grouped on the right of the page head
  - `docs/m2-verification.md`
- M1 application core (auth, libraries, scores):
  - v1 schema + Alembic migration `bdc7337ccc0c`: `users` (CITEXT email, `is_admin`, `oidc_subject`, `preferences` JSONB), `libraries`, `library_roles` (guest/manager/owner), `scores` (status enum, `metadata` JSONB), `source_files` (SHA-256), `derived_files`, `audio_tracks`, with indexes and FK cascades
  - local auth: `POST /auth/register`, `POST /auth/login`, `GET /auth/me`; argon2id hashing (argon2-cffi), JWT Bearer sessions (`JWT_SECRET`, `JWT_EXPIRE_MINUTES`); first registered account becomes admin
  - libraries CRUD + member role management (last-owner guard), visibility restricted to libraries with a role (admins see all)
  - scores: upload endpoint with streamed SHA-256 duplicate detection (409), python-magic MIME validation (415), upload size limit (413), files stored under `{DATA_DIR}/libraries/{library_id}/scores/{score_id}/`; metadata CRUD; download; delete removes the score folder with no orphan rows; scores created `pending`
  - paginated listing `GET /scores` and `GET /libraries/{id}/scores` with `view`, `sort`, `order`, `page`/`page_size`, filters (`library_id`, `tag`, `instrument`, `q`, `status`)
  - permission dependencies by role (manager+ upload/edit/delete, owner manages members, admin bypass)
  - frontend: login/register page, libraries grid, score grid/list with sort/search/tag filter/pagination and upload button; Vite dev proxy to the API; react-router-dom + TanStack Query
  - 65 pytest tests on the dedicated `lemoncello_test` database via `DATABASE_URL` (auth, role × endpoint matrix, upload/dedup/MIME, pagination, deletion)
  - CI: PostgreSQL 16 service + `libmagic1t64` for the test job, `UV_PYTHON=3.12` pinned
  - `docs/m1-verification.md`
- M0 project foundation:
  - repository layout (`backend/`, `frontend/`, `docs/`, `scripts/`) with a uv-managed Python project (`pyproject.toml`, `uv.lock`, package `backend/lemoncello`)
  - backend dependencies: FastAPI, Uvicorn, SQLAlchemy, Alembic, pydantic-settings, psycopg, Redis, Celery
  - dev tooling: ruff (lint + format), pytest
  - `.env.example` and Pydantic settings (`backend/lemoncello/config.py`)
  - Alembic initialized (`alembic.ini`, `migrations/`), `env.py` wired to `DATABASE_URL`
  - minimal FastAPI app `lemoncello.api:app` (`GET /`, `GET /health`, Swagger UI at `/docs`)
  - frontend scaffold: React 18 + TypeScript + Vite + pnpm, blank page, dev server on :5173, working production build
  - GitHub Actions CI (`.github/workflows/ci.yml`): ruff + pytest on every push/PR (validated green on first push)
  - `docs/m0-verification.md`: what M0 delivers and how to verify it
  - `CHANGELOG.md` (Keep a Changelog format) and a restructured project `README.md` (About / Installation & deployment / Development / Contributing / License)
  - `LICENSE`: GPL-3.0-or-later, (C) 2026 Bylos <bylos@jolibergo.fr>

### Fixed

- UI: Vite dev proxy no longer forwards browser navigations (`Accept: text/html`) to the API — refreshing a SPA route such as `/libraries/:id` returned the API's 401 `{"detail": "Not authenticated"}` as a blank page; navigations now fall through to `index.html` while XHR/fetch calls stay proxied
- Frontend: score thumbnails are now fetched with the Bearer token (blob URL) — a plain
  `<img src>` cannot send the `Authorization` header and got 401, so thumbnails never
  displayed in the UI
- Frontend: after a custom thumbnail upload, the card image now refreshes immediately
  (the thumbnail component refetches when `thumbnail_file_id` changes; a manual page
  reload was previously required)
- Thumbnail replace: setting a new custom thumbnail no longer deletes the just-written
  file when the old and new images share the same extension (both use the
  `thumbnail_custom.<ext>` name) — the old row is removed but its file is only unlinked
  when the path differs (regression test added)
- Thumbnail `PUT /scores/{id}/thumbnail`: the file field is now declared with `File()`
  instead of `Form()`, so the OpenAPI schema is `multipart/form-data` and Swagger UI
  renders a real `-F` file upload (it previously showed a non-executable urlencoded `-d`
  body, causing a spurious 422)
- Thumbnail `PUT /scores/{id}/thumbnail`: a blank `url` form field (Swagger "send empty
  value") is now treated as absent, so uploading a file with an empty `url` no longer
  returns 422 (regression test added)
- Replaced deprecated `HTTP_422_UNPROCESSABLE_ENTITY` with `HTTP_422_UNPROCESSABLE_CONTENT`
  (Starlette deprecation warning in the test output)
- Frontend: removed the stale `pnpm.onlyBuiltDependencies` field from `package.json`
  (pnpm 12 warning; build approvals already live in `pnpm-workspace.yaml` `allowBuilds`)
- Upload: ZIP-based formats (`.mscz`, `.gpx`) are now detected via the ZIP container
  itself (`zipfile.is_zipfile` fallback) when libmagic reports the archive as
  `application/octet-stream` — fixes a 415 on CI runners with a different magic database
- Upload: if `DATA_DIR` is missing or not writable, the API now returns a readable 500
  ("Cannot write to storage directory …") instead of a bare "Internal Server Error",
  logs a warning at startup, and rolls back the pending score row; dev docs now include
  `sudo mkdir -p /data && sudo chown "$USER" /data`
