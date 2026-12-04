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

### Added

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

- Upload: ZIP-based formats (`.mscz`, `.gpx`) are now detected via the ZIP container
  itself (`zipfile.is_zipfile` fallback) when libmagic reports the archive as
  `application/octet-stream` — fixes a 415 on CI runners with a different magic database
- Upload: if `DATA_DIR` is missing or not writable, the API now returns a readable 500
  ("Cannot write to storage directory …") instead of a bare "Internal Server Error",
  logs a warning at startup, and rolls back the pending score row; dev docs now include
  `sudo mkdir -p /data && sudo chown "$USER" /data`
