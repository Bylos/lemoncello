# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Convention: changes are documented under `[Unreleased]` with each commit/push (each CI run covers
the corresponding entry). Before each release, `[Unreleased]` is renamed to the release version
and date, and a fresh empty `[Unreleased]` section is opened.

## [Unreleased]

### Added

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
