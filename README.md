# Lemoncello

*Self-hosted score library and playback server.*

[![CI](https://github.com/Bylos/lemoncello/actions/workflows/ci.yml/badge.svg)](https://github.com/Bylos/lemoncello/actions)
[![License](https://img.shields.io/badge/License-GPL--3.0--or--later-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/Bylos/lemoncello)](https://github.com/Bylos/lemoncello/releases)
[![Python](https://img.shields.io/badge/Python-3.12%2B-blue.svg)](pyproject.toml)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-blue.svg)](docs/dev/architecture.md)
[![React](https://img.shields.io/badge/React-18-blue.svg)](frontend/package.json)
[![Docker](https://img.shields.io/badge/Docker-not%20used-blue.svg)](docs/dev/architecture.md)

> [!WARNING]
> Issues are not enabled on this repository and pull requests will not be processed. Forks are welcome, though: anyone is encouraged to fork the project, take ownership of it, and contribute improvements to it, in compliance with the terms of the license.

## Description

Lemoncello is a self-hosted score library and playback server: upload your sheet music once,
browse it from any browser, and play it back with synchronized audio.

## Features

- Shared libraries with per-user roles (guest / manager / owner), media-server style
- Score formats: MuseScore (`.mscz`), Guitar Pro (`.gp` / `.gpx` / `.gp5`), PDF, MIDI, plus MP3/OGG audio tracks
- Automatic conversion of notation files to an internal compressed MusicXML (`.mxl`) via MuseScore 4 headless, run as an isolated subprocess (GPL containment); derived files (MusicXML, PDF export, thumbnail) are a regenerable cache of the originals
- Notation player: alphaTab rendering with alphaSynth audio synthesized in the browser (per-track mute/solo/volume, playback cursor)
- PDF player: PDF.js with manual page turning and optional associated audio tracks
- Authentication: local accounts (argon2id) plus optional SSO through any external OIDC provider (no embedded IdP)
- Deployment: native LXC container, no Docker in v1; plain HTTP on a local port behind your own reverse proxy

**Stack**: FastAPI + PostgreSQL 16 + Celery/Redis backend, React 18 + TypeScript + Vite frontend.

**Status**: early development. M0 (project foundation), M1 (application core: local auth,
libraries with roles, score upload and listing), M2 (conversion pipeline: Celery worker,
MuseScore 4 headless conversion to `.mxl` + PDF export + thumbnail, metadata extraction,
retry/rescan, custom thumbnails), M3 (notation player: alphaTab + alphaSynth with a
soundfont served by the API, transport bar, per-track mixer, per-user playback settings),
M4 (PDF player: PDF.js + manual page turning + audio tracks, and release mechanics:
single version source, `/health` with DB/Redis status, tag → GitHub Release with
wheel + sdist) and M5 (OIDC single sign-on via an external IdP: Authorization Code + PKCE,
auto-provisioning and account linking, `ALLOW_LOCAL_REGISTRATION` gate, first local
account as bootstrap admin) are complete and the CI is green. M6 (manual install channel:
`install.sh` + systemd + ops CLI + `doctor`) is next.
See [docs/dev/roadmap.md](docs/dev/roadmap.md) for the milestone plan.

## Installation

Lemoncello is designed to run directly in an LXC container (Debian 12+ / Ubuntu 24.04 LTS+),
**without Docker in v1**: each service is a standard systemd unit and the score storage
lives on a dedicated `/data` mount. The application itself serves **plain HTTP on a local
port** (default 8000). TLS, HTTPS, domain name and reverse proxy are **out of the
application's scope** and left to you (Caddy, Nginx, Traefik, or an existing central reverse
proxy). Edge requirements: proxy to the local port, upload limit ≥ 100 MB, HTTPS
recommended (effectively required for OIDC), and `BASE_URL` set to the public URL.

Three publication channels are planned, developed in this order (details in
[docs/dev/publication_channels.md](docs/dev/publication_channels.md)):

- **Manual installation** (`install.sh` + systemd units on a clean Debian 12+ /
  Ubuntu 24.04+): documentation `docs/install-manual.md` delivered with milestone **M6**.
- **Proxmox community script** (one command creates the LXC and installs unattended,
  via the community-scripts catalog or an in-repo script): milestone **M7 or V2.5**.
- **Docker Compose** (`Dockerfile` + `compose.yaml` + image on GHCR): **V2+** — deliberately
  reopens the v1 "no Docker" decision; documentation `docs/install-docker.md`.

Summary of requirements for the manual channel: 2 vCPU, 2 GB RAM (4 GB recommended),
disk for the system + score storage, PostgreSQL 16 and Redis as system services,
MuseScore 4 headless (official AppImage), `lemoncello-api.service` and
`lemoncello-worker.service` systemd units, secrets in `/etc/lemoncello.env`.
The full deployment procedure (container creation, systemd units, example Caddyfile/nginx
configurations) will be documented in `docs/install-lxc.md` (planned).

## Development

The development environment setup (system packages, Python/uv toolchain, Node.js/pnpm,
MuseScore 4 headless, soundfont, local PostgreSQL/Redis, verification checklist,
troubleshooting) is documented in **[docs/dev/setup.md](docs/dev/setup.md)**.

Quick start, once the environment is set up:

```bash
uv sync
uv run alembic upgrade head
uv run uvicorn lemoncello.api:app --reload --host 0.0.0.0 --port 8000   # API + Swagger at /docs
uv run celery -A lemoncello.worker worker --loglevel=info               # conversion worker
cd frontend && pnpm install && pnpm dev                                # frontend on :5173
```

## Documentation

- [docs/dev/architecture.md](docs/dev/architecture.md) — technical report (source of truth)
- [docs/dev/roadmap.md](docs/dev/roadmap.md) — milestone plan (M0-M6, V2) and validation criteria
- [docs/dev/publication_channels.md](docs/dev/publication_channels.md) — release structuring and the three publication channels
- [docs/dev/release.md](docs/dev/release.md) — tag → GitHub Release (wheel + sdist) procedure
- [docs/dev/setup.md](docs/dev/setup.md) — development environment setup
- [docs/dev/m0-verification.md](docs/dev/m0-verification.md), [m1](docs/dev/m1-verification.md), [m2](docs/dev/m2-verification.md), [m3](docs/dev/m3-verification.md), [m4](docs/dev/m4-verification.md), [m5](docs/dev/m5-verification.md) — how to verify the current state

## Contributing

This project is primarily vibe-coded with Mistral Large 4.

Issues are not enabled on this repository and pull requests will not be processed. Forks are welcome, though: anyone is encouraged to fork the project, take ownership of it, and contribute improvements to it, in compliance with the terms of the license.

## License

Copyright (C) 2026 Bylos <bylos@jolibergo.fr>

Lemoncello is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License (SPDX: GPL-3.0-or-later) as published by the Free Software Foundation: either version 3 of the License, or (at your option) any later version. See [LICENSE](LICENSE) for the full text.
