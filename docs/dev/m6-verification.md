# M6 verification guide

M6 (deployment foundation + channel 1 — manual install) is implemented. This document
describes what M6 delivers and how to verify it yourself: automated tests, the
operations CLI, the wheel outside the repository tree, and the install script.

## What M6 delivers

### Operations CLI — `lemoncello` (`[project.scripts]` entry point)

`backend/lemoncello/cli.py` — all operational logic lives in the package, never in
shell scripts; the package never performs system administration:

- `lemoncello serve [--host 127.0.0.1] [--port 8000] [--reload]` — the API via
  uvicorn (what `lemoncello-api.service` runs)
- `lemoncello worker [--concurrency 1]` — the Celery conversion worker
  (what `lemoncello-worker.service` runs)
- `lemoncello migrate [--revision head]` — Alembic migrations. The wheel **ships the
  migrations** (`hatch force-include` → `lemoncello/migrations` inside the wheel), so
  `migrate` works from a wheel install outside the repo; from a source checkout the
  CLI falls back to the repo-root `migrations/`.
- `lemoncello init-db` — best-effort creation of the DB role/database (actionable
  message when the configured user lacks CREATEDB), then migrations
- `lemoncello rescan [--library <id>]` — regenerates derived files (cache rebuild) and
  re-queues conversions; shares `lemoncello/rescan.py` with the API endpoint
  `POST /libraries/{id}/rescan` (custom user thumbnails preserved)
- `lemoncello doctor` — one `[ok]`/`[warn]`/`[fail]` line per prerequisite with an
  actionable hint (`backend/lemoncello/doctor.py`): JWT secret, database, migrations
  head, Redis, `DATA_DIR` writability, MuseScore binary + probed version (the string
  stored as `generator_version`), `xvfb-run`, `pdftoppm`, Leland/Bravura fonts,
  soundfonts. Exit 0 when nothing fails, 1 otherwise.

### Configuration

- Single configuration via `/etc/lemoncello.env` in production (injected by the
  systemd units through `EnvironmentFile=`; real env vars still win). `config.py`
  falls back to `/etc/lemoncello.env` when there is no `./.env` — dev behavior
  unchanged.

### Channel 1 — manual install

- `scripts/install.sh` — non-interactive, idempotent, flag-driven
  (`--env-file`, `--data-dir`, `--version latest|vX.Y.Z`, `--wheel`, `--base-url`,
  `--upgrade`). One `[step] … OK/FAIL` line per step, meaningful exit codes with
  resolution hints. Installs: system packages (PostgreSQL 16 when the distro ships
  it, else the distro default; Redis; xvfb; fonts; poppler; libmagic; ALSA/FUSE),
  MuseScore Studio 4 via the official AppImage channel at a **pinned version**
  (`MSCORE_VERSION`, recorded at runtime as `generator_version` on derived files),
  the `lemoncello` service user, the dedicated venv `/opt/lemoncello/venv` + wheel
  from the GitHub Release, `/etc/lemoncello.env` (created once with a generated
  `JWT_SECRET`, never overwritten), `/data`, the DB role/database, the systemd
  units, then waits for a green `/health`. `--upgrade` = `pg_dump` backup into
  `/data/backups/` → wheel update → `lemoncello migrate` → restart → health check.
- `scripts/lemoncello-api.service` / `scripts/lemoncello-worker.service` —
  `User=lemoncello`, `EnvironmentFile=/etc/lemoncello.env`, `Restart=always`,
  calling the CLI (`serve` / `worker`).
- `docs/install-manual.md` — user-facing manual install doc (one command, post-install
  config, edge requirements, operations CLI, upgrade, troubleshooting, layout).

### Tests

`backend/tests/test_cli.py` (25 tests): parser (help/unknown/missing command, all six
commands registered), `migrations_dir()` resolution, `migrate` wiring (alembic
`upgrade` called with `head`/custom revision), `init-db` never crashes without
superuser, doctor report semantics + exit codes and each check against
broken/fixed conditions (JWT secret, data dir, MuseScore binary, PATH tools,
soundfonts, database on the test DB, redis fail-or-ok), the shared `rescan_scores`
(derived deleted + re-queued, custom thumbnail preserved, native PDFs → ready with
no enqueue), the `rescan` CLI command (all libraries / one library / unknown library
→ exit 2), and the API rescan endpoint still working through the shared logic.

## Environment prerequisites (dev machine)

Everything from `m5-verification.md` (PostgreSQL + Redis + MuseScore 4 headless +
soundfont + Node/pnpm). No new dependency: the CLI uses stdlib `argparse`.

## Verification commands

Commands are labelled by terminal. **All terminals are WSL terminals** opened at the
repository root.

- **Terminal 1** — long-running API server (optional for the CLI checks)
- **Terminal 4** — one-off commands (quality gate)

### Step 0 — quality gate (Terminal 4, repository root)

```bash
uv sync && uv run ruff check && uv run ruff format --check && uv run pytest
# expect: All checks passed! / already formatted / N passed, 1 deselected
# (25 of the tests are test_cli.py; no new migration in M6)

cd frontend && pnpm install && pnpm build
# expect: "✓ built in …"
```

### Step 1 — the operations CLI (Terminal 4)

```bash
uv run lemoncello --help
# expect: usage listing {serve,worker,migrate,init-db,rescan,doctor}

uv run lemoncello migrate
# expect: migrations applied up to head (no pending migrations on a current DB)

uv run lemoncello doctor
# expect: one [ok]/[warn]/[fail] line per check; in the dev environment the MuseScore
# check follows MSCORE_PATH from .env; exit code 0 when nothing fails, 1 otherwise.
# Force a failure to see the actionable message + exit code, e.g.:
#   MSCORE_PATH=/nonexistent.AppImage uv run lemoncello doctor; echo $?
# expect: [fail] musescore … hint: install the MuseScore 4 AppImage …, exit 1

uv run lemoncello rescan            # against the dev DB (test DB is separate)
# expect: "rescan of all libraries: N score(s), M conversion(s) enqueued"
```

### Step 2 — the API still serves (Terminal 1, repository root)

```bash
uv run lemoncello serve --host 127.0.0.1 --port 8000    # same as uvicorn lemoncello.api:app
# then: curl -s http://127.0.0.1:8000/health
# expect: {"status":"ok","version":"0.1.0","checks":{"database":{"status":"ok"},"redis":{"status":"ok"}}}
# and http://127.0.0.1:8000/docs shows Swagger UI
```

### Step 3 — wheel installs and runs outside the repository tree (Terminal 4)

```bash
uv build
python3 -m venv /tmp/lemoncello-venv
/tmp/lemoncello-venv/bin/pip install --quiet dist/lemoncello-*.whl
/tmp/lemoncello-venv/bin/lemoncello --help                       # CLI entry point works
/tmp/lemoncello-venv/bin/python - <<'PY'
from pathlib import Path
import lemoncello
from lemoncello.cli import migrations_dir
migs = Path(lemoncello.__file__).parent / "migrations" / "versions"
assert list(migs.glob("*.py")), "the wheel must ship the Alembic migrations"
assert (migrations_dir() / "versions").is_dir()
print("wheel OK:", lemoncello.__version__, "- migrations shipped:", len(list(migs.glob('*.py'))))
PY
cd /tmp && DATABASE_URL=postgresql+psycopg://lemoncello:lemoncello@localhost:5432/lemoncello \
  /tmp/lemoncello-venv/bin/lemoncello migrate    # run from outside the repo tree
# expect: migrations applied up to head (uses the packaged migrations)
```

### Step 4 — install.sh (manual, on a throwaway LXC — not runnable in WSL dev)

Manual unattended validation has been completed on clean **Debian 12 and 13** and
**Ubuntu 24.04 and 26.04** LXC/VM systems.
To repeat the procedure, use a clean target system (root, 2 vCPU / 2 GB / 20 GB):

```bash
# inside the throwaway container:
curl -fsSL https://raw.githubusercontent.com/Bylos/lemoncello/master/scripts/install.sh -o /tmp/install.sh
bash /tmp/install.sh
# expect: one [step] … OK line per step, ending with a green
#   {"status":"ok","version":"…","checks":{…}} from /health and a doctor report
curl -s http://127.0.0.1:8000/health

bash /tmp/install.sh            # idempotency: re-run is a no-op, same green /health

bash /tmp/install.sh --upgrade --version <next-tag>
# expect: pg_dump backup in /data/backups/, wheel update, migrations, restart, green /health
```

Static checks that run anywhere: `bash -n scripts/install.sh` (syntax) and
`scripts/install.sh --help`. ShellCheck if available: `shellcheck scripts/install.sh`.

### Step 5 — frontend (Terminal 4)

```bash
cd frontend && pnpm dev    # http://localhost:5173 — unchanged by M6
```

## Validation criteria mapping

- [x] Fresh unattended install on Debian 12 and 13, Ubuntu 24.04 and 26.04 to a green
      `/health` — step 4, manual validation confirmed.
- [x] `--upgrade` across two consecutive tags (backup → migration → restart) — step 4,
      manual install validation confirmed on the four tested systems.
- [x] Re-running `install.sh` is a no-op — step 4, manual idempotency validation
      confirmed on the four tested systems.
- [x] Wheel installs outside the repository tree; `lemoncello doctor` diagnoses a
      broken prerequisite with an actionable message — steps 1 + 3
      (`test_cli.py`: doctor checks + exit codes; wheel smoke in CI/release workflow).
- [x] `docs/install-manual.md` followed by hand on a clean system — step 4, confirmed
      on Debian 12 and 13, Ubuntu 24.04 and 26.04.
