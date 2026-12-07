# Lemoncello

*Self-hosted score library and playback server.*

[![CI](https://github.com/Bylos/lemoncello/actions/workflows/ci.yml/badge.svg)](https://github.com/Bylos/lemoncello/actions)
[![License](https://img.shields.io/badge/License-GPL--3.0--or--later-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/Bylos/lemoncello)](https://github.com/Bylos/lemoncello/releases)
[![Python](https://img.shields.io/badge/Python-3.12%2B-blue.svg)](pyproject.toml)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-blue.svg)](docs/architecture.md)
[![React](https://img.shields.io/badge/React-18-blue.svg)](frontend/package.json)
[![Docker](https://img.shields.io/badge/Docker-not%20used-blue.svg)](docs/architecture.md)

> [!WARNING]
> Issues are not enabled on this repository and pull requests will not be processed. Forks are welcome, though: anyone is encouraged to fork the project, take ownership of it, and contribute improvements to it, in compliance with the terms of the license.

## About

Lemoncello is a self-hosted score library and playback server: upload your sheet music once,
browse it from any browser, and play it back with synchronized audio.

- Shared libraries with per-user roles (guest / manager / owner), media-server style
- Score formats: MuseScore (`.mscz`), Guitar Pro (`.gp` / `.gpx` / `.gp5`), PDF, MIDI, plus MP3/OGG audio tracks
- Automatic conversion of notation files to an internal compressed MusicXML (`.mxl`) via MuseScore 4 headless, run as an isolated subprocess (GPL containment); derived files (MusicXML, PDF export, thumbnail) are a regenerable cache of the originals
- Notation player: alphaTab rendering with alphaSynth audio synthesized in the browser (per-track mute/solo/volume, playback cursor)
- PDF player: PDF.js with manual page turning and optional associated audio tracks
- Authentication: local accounts (argon2id) plus optional SSO through any external OIDC provider (no embedded IdP)
- Deployment: native LXC container, no Docker; plain HTTP on a local port behind your own reverse proxy

**Stack**: FastAPI + PostgreSQL 16 + Celery/Redis backend, React 18 + TypeScript + Vite frontend.

**Status**: early development. M0 (project foundation), M1 (application core: local auth,
libraries with roles, score upload and listing), M2 (conversion pipeline: Celery worker,
MuseScore 4 headless conversion to `.mxl` + PDF export + thumbnail, metadata extraction,
retry/rescan, custom thumbnails) and M3 (notation player: alphaTab + alphaSynth with a
soundfont served by the API, transport bar, per-track mixer, per-user playback settings)
are complete and the CI is green. M4 (PDF player) is next.
See [docs/roadmap.md](docs/roadmap.md) for the milestone plan,
[docs/architecture.md](docs/architecture.md) for the technical reference,
[docs/m0-verification.md](docs/m0-verification.md),
[docs/m1-verification.md](docs/m1-verification.md),
[docs/m2-verification.md](docs/m2-verification.md) and
[docs/m3-verification.md](docs/m3-verification.md) for how to verify the current state.

## Installation & deployment

Lemoncello is designed to run directly in an LXC container (Debian 12+ / Ubuntu LTS), **without Docker**:
each service is a standard systemd unit and the score storage lives on a dedicated `/data` mount.

Summary of requirements:

- 2 vCPU, 2 GB RAM (4 GB recommended), disk for the system + score storage
- PostgreSQL 16 and Redis as system services
- MuseScore 4 headless (official AppImage) for the conversion pipeline
- `lemoncello-api.service` and `lemoncello-worker.service` systemd units, secrets in `/etc/lemoncello.env`

The application itself serves **plain HTTP on a local port**. TLS, HTTPS, domain name and reverse
proxy are **out of the application's scope** and left to you (Caddy, Nginx, Traefik, or an existing
central reverse proxy). Edge requirements: proxy to the local port, upload limit ≥ 100 MB, HTTPS
recommended (effectively required for OIDC), and `BASE_URL` set to the public URL used for OIDC
redirects and generated links.

The full deployment procedure (container creation, systemd units, example Caddyfile/nginx
configurations) will be documented in `docs/install-lxc.md` (planned). The development environment
setup is described under [Development](#development) below; the complete setup guide will live in
`docs/setup.md`.

## Development

Targets any modern Linux distribution (Debian 12+, Ubuntu 22.04+/24.04, or equivalent). The same
steps apply inside WSL2, a local VM, or an LXC container.

### Prerequisites

| Requirement | Minimum | Notes |
|---|---|---|
| Linux distribution | Debian 12+ / Ubuntu 22.04+ | Exact package names given for apt; equivalents exist elsewhere (see System packages) |
| CPU | 2 vCPU | MuseScore conversion is CPU-bound |
| RAM | 2 GB (4 GB recommended) | Frontend build + workers |
| Disk | 10 GB free + score storage | Keep `/data` on a separate mount if possible |
| Privileges | sudo/root | For system packages only |

WSL2 note: run everything inside the WSL2 distribution, not from the Windows side. Port forwarding to the Windows host browser is automatic (`localhost`).

### System packages

#### Debian / Ubuntu (apt)

```bash
sudo apt update
sudo apt install -y \
  build-essential git curl ca-certificates \
  python3 python3-venv python3-pip \
  libmagic1 \
  postgresql redis-server \
  xvfb libgl1 libfontconfig1 fontconfig \
  libopengl0 libnss3 libatomic1 \
  poppler-utils
```

Notes on package names:

- **Python**: keep the system Python as a bootstrap only; the project Python (3.12) is managed by `uv` (see Python toolchain), which sidesteps distro version differences (Debian 12 ships 3.11, Ubuntu 24.04 ships 3.12).
- **ALSA**: MuseScore 4 requires `libasound` even in headless mode (the AppImage aborts with `error while loading shared libraries: libasound.so.2` otherwise). On Ubuntu 24.04+/Debian 13 the package is `libasound2t64`; on Debian 12/Ubuntu 22.04 it is `libasound2`:
  ```bash
  sudo apt install -y libasound2t64 || sudo apt install -y libasound2
  ```
- `libmagic1` — real MIME-type detection at upload time (python-magic).
- `xvfb` — MuseScore 4 headless runs without a graphical session (`xvfb-run -a`).
- `poppler-utils` — `pdftoppm` renders the first page of the exported PDF into the score thumbnail.
- PostgreSQL 16 and Redis are used by the API and Celery workers respectively.

#### Other distributions

Install the equivalent packages with your package manager: a C toolchain, Python 3.11+ (bootstrap only), libmagic, PostgreSQL 16+, Redis, Xvfb, GL, fontconfig, ALSA and OpenGL libraries. See Verification checklist below to verify each dependency.

### Python toolchain

We recommend [uv](https://docs.astral.sh/uv/) for fast, reproducible environments. A plain `venv + pip` also works.

```bash
# Install uv (recommended)
curl -LsSf https://astral.sh/uv/install.sh | sh
exec $SHELL   # or open a new shell: the installer adds uv to PATH

# Project Python: let uv manage it, independent of the distro version
uv python install 3.12
```

Plain venv alternative:

```bash
uv venv --python 3.12    # or: python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

**These commands assume the repository exists.** `uv sync` is a checkout step, run after cloning the project; it fails with `No pyproject.toml found` if no repository is present. `alembic` likewise only exists inside the project's `.venv` (see Local services).

Alembic and SQLAlchemy are regular project dependencies, declared in `pyproject.toml` and installed by `uv sync` (never via the system package manager: they live in the project's virtual environment, pinned by the lockfile). After cloning the repository:

```bash
uv sync    # creates .venv and installs dependencies from the lockfile
```

`alembic upgrade head` (applying migrations) comes later, in Local services, once the development database exists.

> Project scaffolding commands (`uv add ...`, `alembic init migrations`) are run once when the repository is created; they do not belong to an environment setup guide.

### Node.js toolchain (frontend)

The frontend is React 18 + TypeScript built with Vite.

- **Node.js 20 LTS or newer** (22 LTS recommended)
- **pnpm** as the package manager (fast, strict, disk-efficient)

```bash
# Node via nvm (independent of the distro's Node package, which is outdated)
curl -fsSL https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.1/install.sh | bash

# Load nvm in the CURRENT shell (the installer only wires future shells):
export NVM_DIR="$HOME/.nvm"
[ -s "$NVM_DIR/nvm.sh" ] && \. "$NVM_DIR/nvm.sh"
# (or simply open a new terminal)

nvm install --lts
nvm alias default 'lts/*'

# pnpm
npm install -g pnpm
```

Notes:

- The nvm installer may print a warning about globally installed Windows npm modules (electron, yarn...) when run inside WSL2: it sees the Windows-side Node. This is harmless and unrelated to the WSL environment.
- `nvm` must be loaded in the current shell (`node: command not found` otherwise). The installer adds the loader to `~/.bashrc`, so any **new** terminal works automatically.

Then, inside the cloned repository:

```bash
cd frontend/           # requires the repository to exist
pnpm install
pnpm dev        # dev server with hot reload
pnpm build      # production bundle
```

### MuseScore 4 headless (conversion pipeline)

MuseScore 4 converts `.mscz` / `.gp` / `.gpx` sources to internal compressed MusicXML (`.mxl`). It runs as an isolated subprocess, never as a linked library (GPL containment).

**Use the official AppImage** (from [musescore.org/en/download](https://musescore.org/en/download) or [GitHub releases](https://github.com/musescore/MuseScore/releases)). Two important warnings:

- Do **not** `apt install musescore`: Debian repositories only ship MuseScore 2/3, which cannot read MuseScore 4 files. MuseScore Studio 4 is not packaged by Debian at all.
- Do not download MuseSounds Manager: server-side conversion is silent; sound is rendered in the browser by alphaSynth with a soundfont.

```bash
sudo apt install -y libfuse2 || sudo apt install -y libfuse2t64   # required to run AppImages
# (package renamed libfuse2t64 on Ubuntu 24.04+ / Debian 13)

# Pick the latest x86_64 AppImage from the releases page, then:
wget https://github.com/musescore/MuseScore/releases/download/v4.7.7/MuseScore-Studio-4.7.7.261109195-x86_64.AppImage
chmod +x MuseScore-Studio-*.AppImage
# Production (systemd worker): fixed system path
sudo mv MuseScore-Studio-*.AppImage /usr/local/bin/mscore4.AppImage
# — or, in dev only, no sudo needed: keep it in your user bin and point MSCORE_PATH at it
mkdir -p ~/.local/bin && mv MuseScore-Studio-*.AppImage ~/.local/bin/mscore4.AppImage
# .env (absolute path — no ~ or $VAR expansion in .env):
# MSCORE_PATH=/home/<username>/.local/bin/mscore4.AppImage
```

> **WSL2 note**: download and `chmod` inside the Linux filesystem (e.g. `~/`), not on `/mnt/c`. The Windows mount does not support the executable bit (`chmod: Operation not permitted`), and I/O there is much slower. A `wget` warning `utime(...): Operation not permitted` when downloading to `/mnt/c` is harmless, but the AppImage cannot be made executable there.

If `libfuse2` is unavailable (minimal LXC container, some WSL2 setups), run the AppImage **extracted** instead of mounted, by appending `--appimage-extract-and-run` to the commands below:

```bash
MSCORE=~/.local/bin/mscore4.AppImage   # your MSCORE_PATH (dev) — /usr/local/bin/mscore4.AppImage in production
xvfb-run -a "$MSCORE" --appimage-extract-and-run -o /tmp/test.mxl my-score.mscz
```

Verify headless conversion without a GUI, using a **real input file** (replace `my-score.mscz` below):

```bash
xvfb-run -a "$MSCORE" -o /tmp/test.mxl my-score.mscz
file /tmp/test.mxl    # expected: "Zip archive data" (.mxl is a ZIP containing MusicXML)
```

> **Caveat**: the MuseScore 4 CLI **fails silently** (no error message, no output file) when the input file does not exist or cannot be read. Always verify the output file exists instead of trusting the exit code alone.

If `file` reports a Zip archive, the conversion pipeline is ready. Store the AppImage version in the worker configuration: it feeds the `generator_version` field used to invalidate derived-file caches after upgrades.

### Soundfont (notation player audio, M3)

The notation player synthesizes audio in the browser (alphaSynth) from a soundfont
served by the API. Soundfonts are **not shipped with the app** (size/licensing):
download one or more — e.g. **General User GS**, **MuseScore General**, or the
`MS Basic.sf3` embedded in the portable AppImage — into any user-readable folder:

```bash
# No sudo needed, e.g. the XDG user dir:
mkdir -p ~/.local/share/soundfonts
wget -O ~/.local/share/soundfonts/GeneralUserGS.sf2 \
  https://schristiancollins.com/soundfonts/GeneralUserGS.sf2
# MuseScore General / MS Basic are inside the AppImage (usr is a symlink loop in the
# extracted tree — read the files at the squashfs root instead):
cd /tmp && ~/.local/bin/mscore4.AppImage --appimage-extract
cp "/tmp/squashfs-root/share/mscore4portable-*/sound/MS Basic.sf3" ~/.local/share/soundfonts/
# .env — either a single file:
# SOUNDFONT_PATH=/home/<username>/.local/share/soundfonts/GeneralUserGS.sf2
# or a whole directory of .sf2/.sf3 files (the player then offers a soundfont picker):
SOUNDFONTS_DIR=/home/<username>/.local/share/soundfonts
```

With `SOUNDFONTS_DIR`, `GET /soundfonts` lists the detected `.sf2`/`.sf3` files,
`GET /soundfont` serves the default one and `GET /soundfonts/{name}` any of them;
the choice is remembered per user (`PATCH /auth/me` preferences). Without any
soundfont configured the player still renders scores but stays silent
(`GET /soundfont` answers 404 and the player page shows a warning).

> **Note**: alphaSynth only plays embedded **mono** samples. MuseScore's SF3 files
> (`MS Basic.sf3` from the portable AppImage, `MuseScore_General.sf3`) contain only
> ROM or stereo samples → they load but stay **silent** (console warnings
> "sample type 18/20 is not supported"). Use a mono SF2 such as General User GS.

### Verification checklist

Run these commands **after completing the sections above**; each should succeed before you start development. Items marked *(repo)* require the repository to be cloned and `uv sync` to have been run; everything else validates the environment alone:

```bash
python3 --version          # 3.11+ as bootstrap; project Python is uv-managed 3.12
pg_isready                 # PostgreSQL accepting connections
redis-cli ping             # PONG
node --version             # v20+ (via nvm)
pnpm --version
xvfb-run -a "${MSCORE_PATH:-/usr/local/bin/mscore4.AppImage}" --version   # prints MuseScore version, exit 0 (or source .env first)
pdftoppm -v                # poppler-utils available for thumbnails
file --version             # libmagic available for MIME checks
alembic --version          # (repo) migrations tool available in the .venv
ls "$SOUNDFONT_PATH" 2>/dev/null || echo "SOUNDFONT_PATH unset: player renders silently (audio needs a soundfont)"
```

### Local services

For development, run PostgreSQL and Redis as plain system services (no Docker):

```bash
sudo systemctl enable --now postgresql redis-server

# Create the dev database and user
sudo -u postgres psql <<'SQL'
CREATE USER lemoncello WITH PASSWORD 'lemoncello';
CREATE DATABASE lemoncello OWNER lemoncello;
SQL

# Create the score storage directory, owned by your user (or point DATA_DIR elsewhere in .env)
sudo mkdir -p /data && sudo chown "$USER" /data
```

Copy the example environment file and adjust (provided by the repository):

```bash
cp .env.example .env   # DATABASE_URL, REDIS_URL, DATA_DIR, OIDC_* (optional)
```

Apply database migrations (requires the database created above):

```bash
uv run alembic upgrade head
```

Start the API and the Celery worker in two shells:

```bash
uv run uvicorn lemoncello.api:app --reload --host 0.0.0.0 --port 8000
uv run celery -A lemoncello.worker worker --loglevel=info --concurrency=2
```

The OpenAPI/Swagger UI is served at `http://localhost:8000/docs`.

### Production notes (LXC, no Docker)

Development and production share the same stack; production adds systemd units and a dedicated `/data` bind mount for score storage. The application itself serves **plain HTTP on a local port**: TLS, HTTPS, domain name and reverse proxy are **out of the application's scope** and left to the user's responsibility (Caddy, Nginx, Traefik, or an existing central reverse proxy). See `docs/install-lxc.md` (planned) for the full deployment procedure, including:

- `lemoncello-api.service` and `lemoncello-worker.service` systemd units
- Documented edge requirements: proxy to the local port, upload limit ≥ 100 MB, HTTPS recommended (effectively required for OIDC), with example Caddyfile and nginx configurations
- `BASE_URL` configuration (public base URL used for OIDC redirects and generated links)
- Secrets via `EnvironmentFile=/etc/lemoncello.env`
- Cache invalidation of derived files through `generator_version` after MuseScore upgrades

### Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| `mscore4` fails with Qt/platform errors | Run it through `xvfb-run -a`; missing `libgl1`/`libfontconfig1` |
| `GLIBCXX_3.4.29 not found` from `libQt6QmlModels.so.6` | Worker started from a VSCode terminal: its `LD_LIBRARY_PATH` leaks a foreign `libstdc++` into the AppImage. Fixed in code (subprocess env sanitized); alternatively start the worker from a clean shell |
| Conversion hangs in workers | Xvfb instances colliding: keep `-a` (auto display number) |
| AppImage fails with `libasound.so.2: cannot open shared object file` | MuseScore requires ALSA even headless: install `libasound2t64` (Ubuntu 24.04+/Debian 13) or `libasound2` (older) |
| AppImage prints `findlib: libpipewire-0.3.so.0 ... Using fallback` | Harmless fallback message; no action needed |
| Conversion produces no output file and no error | MuseScore 4 CLI fails silently when the input path is wrong: check the input file exists, verify output with `file` |
| AppImage won't start: FUSE error | Install `libfuse2`, or append `--appimage-extract-and-run` (minimal LXC/WSL2) |
| `chmod: Operation not permitted` on the AppImage (WSL2) | File is on `/mnt/c`: move it to the Linux filesystem (e.g. `~/`) before `chmod +x` |
| Vite HMR / `--reload` never picks up file changes | The repo is on `/mnt/c` and inotify does not cross the Windows mount: **restart** `pnpm dev` / `uvicorn --reload` after editing files (or clone the repo inside the Linux filesystem, e.g. `~/lemoncello`) |
| `node: command not found` after installing nvm | nvm not loaded in the current shell: `source ~/.nvm/nvm.sh` or open a new terminal |
| `node: error while loading shared libraries: libatomic.so.1` | Official Node builds need libatomic: `sudo apt install libatomic1` |
| `No pyproject.toml found` / `alembic: command not found` | Repository not cloned yet; these commands only run after `git clone` + `uv sync` |
| `alembic upgrade` fails to connect | PostgreSQL not running, or wrong `DATABASE_URL`; check `pg_isready` |
| Uploads rejected with unknown MIME | `libmagic1` not installed |
| Frontend can't reach API | Dev proxy misconfigured; check Vite proxy target and API port |
| Fonts look wrong in exported PDFs | AppImage update or font issue; re-run `fc-cache -f`, check the AppImage is intact |

## Contributing

This project is primarily vibe-coded with Mistral Large 4.

Issues are not enabled on this repository and pull requests will not be processed. Forks are welcome, though: anyone is encouraged to fork the project, take ownership of it, and contribute improvements to it, in compliance with the terms of the license.

## License

Copyright (C) 2026 Bylos <bylos@jolibergo.fr>

Lemoncello is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License (SPDX: GPL-3.0-or-later) as published by the Free Software Foundation: either version 3 of the License, or (at your option) any later version. See [LICENSE](LICENSE) for the full text.
