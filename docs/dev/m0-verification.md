# M0 verification guide

M0 (project foundation) is implemented and validated, including CI on GitHub. This document
describes what exists and how to verify it. It is written both for manual testing and for the
agent implementing the next milestone (M1).

## What M0 delivers

- Repository layout: `backend/` (Python package `lemoncello`), `frontend/` (React 18 + Vite + TypeScript), `docs/`, `scripts/`
- Python project managed by uv: `pyproject.toml` at the root, package in `backend/lemoncello/`, lockfile `uv.lock`
- Backend dependencies: fastapi, uvicorn, sqlalchemy, alembic, pydantic-settings, psycopg[binary], redis, celery
- Dev tooling: ruff (lint + format), pytest
- Configuration: `.env.example` + `backend/lemoncello/config.py` (`Settings`, reads `.env` and env vars)
- Alembic: `alembic.ini` + `migrations/` (`env.py` reads `DATABASE_URL` from the settings)
- Minimal API: `backend/lemoncello/api.py` → `uvicorn lemoncello.api:app`, Swagger UI at `/docs`, endpoints `GET /` and `GET /health`
- Frontend scaffold: `frontend/` with pnpm, Vite dev server on :5173, blank React page, working `pnpm build`
- CI: `.github/workflows/ci.yml` (ruff check + format check + pytest via uv), green on the first push
- License: GPL-3.0-or-later, (C) 2026 Bylos <bylos@jolibergo.fr>

## Environment prerequisites (already in place on the dev machine)

- uv, Python 3.12, Node 20+ with pnpm, git
- PostgreSQL 16 on localhost:5432, role `lemoncello` / password `lemoncello`, database `lemoncello` created
- Redis on localhost:6379 (`redis-cli ping` → PONG)
- Passwordless sudo for the `bmassot` user (NOPASSWD)

## Verification commands (run from the repository root)

1. Dependencies and tests:

   ```bash
   uv sync && uv run pytest          # expect: 1 passed
   uv run ruff check                 # expect: All checks passed!
   uv run ruff format --check        # expect: already formatted
   ```

2. Migrations against the dev database:

   ```bash
   uv run alembic upgrade head       # expect: applies cleanly
   psql postgresql://lemoncello:lemoncello@localhost:5432/lemoncello -c '\dt'
   # expect: table alembic_version
   ```

3. API:

   ```bash
   uv run uvicorn lemoncello.api:app --host 0.0.0.0 --port 8000
   curl http://localhost:8000/        # {"name":"Lemoncello","version":"0.1.0","docs":"/docs"}
   curl http://localhost:8000/health  # {"status":"ok"}
   curl -o /dev/null -w '%{http_code}' http://localhost:8000/docs   # 200 (Swagger UI)
   ```

   Note: cold start can take ~10 s before the port answers.
4. Frontend:

   ```bash
   cd frontend && pnpm install && pnpm dev     # http://localhost:5173/ serves the blank React page
   pnpm build                                  # expect: dist/ produced without error
   ```

## Notes for the agent implementing M1

- The Python package lives in `backend/lemoncello/` and is importable as `lemoncello.*` after `uv sync`.
- Settings singleton: `from lemoncello.config import settings` (env vars override `.env`; defaults work without `.env`).
- ORM base for models: `from lemoncello.db import Base`. Migrations live in `migrations/`; `env.py` is already wired to `settings.database_url`. Create and apply a migration with:

  ```bash
  uv run alembic revision --autogenerate -m "description"
  uv run alembic upgrade head
  ```

- Tests: pytest with `testpaths = ["backend/tests"]`. For integration tests, use a dedicated test database (e.g. `lemoncello_test`) via the `DATABASE_URL` env var.
- Quality gate (enforced by CI): `uv run ruff check` and `uv run ruff format --check` must pass, `uv run pytest` must pass.
- API entrypoint: `lemoncello.api:app` — mount new routers there.
- Frontend: add pages/components under `frontend/src/`; when API endpoints exist, add a dev proxy to `http://localhost:8000` in `frontend/vite.config.ts`.
- Git: remote `origin` = `git@github.com:Bylos/lemoncello.git` (SSH key already configured, passwordless push). Commit per logical step; pushing to `master` triggers the CI workflow.
- Never commit `.env`, `.venv/`, `node_modules/`, `dist/` (already gitignored).
