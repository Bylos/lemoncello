# Upgrade policy — dependencies, Python, distributions

How Lemoncello tracks upstream lifecycles and when each component is bumped. Rule of
thumb: **the reference platform is the current Debian stable; everything else follows
published EOL dates, never automatic upgrades.** Every bump is validated by the full
pytest suite + the CI Docker e2e (real `.mscz` conversion) before release.

## Support targets (as of 2026-12)

| Component | Current | Support until | Plan |
|---|---|---|---|
| Python | **3.14** (`requires-python = ">=3.14,<3.15"`) | 3.14 security support until **Oct 2030** | Adopt 3.15 once binary deps ship cp315 wheels (psycopg-binary is the blocker); check at each release, then raise floor+cap and re-lock |
| Debian (reference, channels 2-3 + manual) | **13 trixie** | LTS until ~**2030** | Move reference to Debian 14 when released (~2027), after a CI e2e pass on the new base |
| Debian (manual install only) | 12+ still supported | 12 LTS ends **June 2028** | Drop Debian 12 from the manual matrix when its LTS ends; until then "current stable + previous oldstable" |
| Ubuntu (manual install only) | 24.04 LTS+ | standard support until **Apr 2029** (ESM 2034) | Keep "current LTS + previous LTS": 24.04 until 26.04 LTS is out + one overlap year |
| PostgreSQL (compose image) | 16 (`postgres:16-trixie` + contrib) | 16 EOL **Nov 2028** | Move to 17/18 during 2027-2028, at least 6 months before EOL; app works on PG 15+; test via `pg_dump`/restore |
| MuseScore (AppImage, pinned `MSCORE_VERSION`) | 4.7.7 | upstream release cycle | Bump deliberately per release; **the AppImage URL hardcodes a build number (`…261109195…`) — update it or resolve the asset via the GitHub release API when bumping** (TODO); after a bump, `lemoncello rescan` regenerates derived files (`generator_version`) |
| Node.js (SPA build only) | 22 (`node:22-trixie-slim`) | 22 EOL **Apr 2027** | Follow LTS (→ 24); build-time only, low risk |
| Redis (compose image) | 7 | upstream | Bump to 8 when the compose e2e passes on it |
| Python deps (FastAPI, SQLAlchemy, Celery, …) | locked in `uv.lock` | — | `uv lock --upgrade` at each release + security-driven bumps; majors (SQLAlchemy 3, Celery 6, FastAPI 1.x) get a dedicated test pass |

## Procedures per bump

- **Python**: set `requires-python` floor/cap in `pyproject.toml` → `uv lock` →
  `UV_PYTHON` in `ci.yml`/`release.yml` → `install.sh` (`uv venv --python X.Y` + guard) →
  `Dockerfile` base `python:X.Y-slim-trixie` → README badge, `setup.md` → full pytest +
  CI. Wheel stays `py3-none-any`.
- **Distribution (Docker/LXC reference)**: new `python/node/postgres` `-trixie` →
  `-<newcodename>` tags, apt package names (t64 renames etc.) re-checked, e2e in CI.
  Manual matrix updated in README + `install-manual.md` at the same time.
- **PostgreSQL**: bump the compose image tag, run `scripts/test-compose.sh` locally,
  validate upgrade path with `pg_dump`/`pg_restore` (the `--upgrade` flow already does
  pg_dump; test restore on the new major).
- **MuseScore**: bump `MSCORE_VERSION` in `install.sh` + `ARG MSCORE_VERSION` in the
  Dockerfile, fix/resolve the AppImage URL, then `lemoncello rescan` on existing
  installs (derived files are a cache, invalidated by `generator_version`).
- **Python deps**: `uv lock --upgrade` (or targeted `uv lock --upgrade-package <pkg>`),
  full pytest, CI. Review the diff of `uv.lock` for unexpected majors.

## Deliberately NOT automatic

- `requires-python` is raised by hand at a release, never by a bot.
- The distro of the Docker/LXC channels changes only at a release, after CI e2e.
- No dependency is auto-upgraded on a schedule without a test run.
