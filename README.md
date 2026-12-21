# Lemoncello

*Self-hosted score library and playback server.*

[![CI](https://github.com/Bylos/lemoncello/actions/workflows/ci.yml/badge.svg)](https://github.com/Bylos/lemoncello/actions)
[![License](https://img.shields.io/badge/License-GPL--3.0--or--later-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/Bylos/lemoncello)](https://github.com/Bylos/lemoncello/releases)
[![Python](https://img.shields.io/badge/Python-3.14%2B-blue.svg)](pyproject.toml)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-blue.svg)](docs/dev/architecture.md)
[![React](https://img.shields.io/badge/React-18-blue.svg)](frontend/package.json)
[![Docker](https://img.shields.io/badge/Docker%20image-ghcr.io%2Fbylos%2Flemoncello-blue.svg)](docs/install-docker.md)

![Demo](docs/demo.gif)

## Description

Lemoncello is a self-hosted score library, reader and playback server: upload your sheet music once,
browse it from any browser, and play it back with synchronized audio.

## Features

- Global permission levels (guest / standard / admin) with an admin page and per-library visibility grants (restricted libraries visible only to granted users)
- Score formats: MuseScore (`.mscz`), Guitar Pro (`.gp` / `.gp3` / `.gp4` / `.gp5` / `.gpx`), PDF
  - **MuseScore (`.mscz`)**: converted to an internal compressed MusicXML (`.mxl`) by MuseScore 4 headless, run as an isolated subprocess (GPL containment); the derived MusicXML file is a regenerable cache of the original, with retry/rescan and custom thumbnails
  - **Guitar Pro (GP3-GP8)**: read **directly** by alphaTab — never converted, so the tablature is preserved; playable immediately after upload, no conversion step
  - **PDF**: displayed with PDF.js, manual page turning (keyboard, click, tap), with optional associated audio tracks (MP3/OGG, or MIDI rendered to MP3) and track switching during playback; **automatic page turning** synchronized on the audio track via per-track page markers ("this page starts here" button during playback; a marker can anchor 0:00 to any page, e.g. one track per movement)
- Notation player: alphaTab rendering with alphaSynth audio synthesized in the browser from a soundfont served by the API (per-track mute/solo/volume, playback cursor, per-user playback settings); notation display modes (tablature / standard / both) and a layout selector (parchment with variable bar widths by default)
- Download: Original PDF / MuseScore / Guitar Pro / MIDI / audio, converted MusicXML `.mxl`
- Print to PDF from the notation player toolbar: For MuseScore and GuitarPro files, browser print dialog on the current rendering (layout / notation / instruments honored), paginated into A4 pages cut between staves
- Authentication: local accounts (argon2id) plus optional SSO through any external OIDC provider
- Deployment: manual install (`install.sh` + systemd + bundled nginx serving the web UI on the LAN, API on loopback), one-command Proxmox LXC install (`proxmox-ct.sh`), Docker Compose (`ghcr.io/bylos/lemoncello`)

**Stack**: FastAPI + PostgreSQL 16 + Celery/Redis backend, React 18 + TypeScript + Vite frontend.

**Status**: v1.0 (stable).
See [docs/dev/roadmap.md](docs/dev/roadmap.md) for the milestone plan.

---

- [X] M0 (project foundation)
- [X] M1 (application core: local auth libraries with roles, score upload and listing)
- [X] M2 (conversion pipeline: Celery worker,
MuseScore 4 headless conversion to `.mxl` (PDF export on demand), metadata extraction,
retry/rescan, custom thumbnails)
- [X] M3 (notation player: alphaTab + alphaSynth with a
soundfont served by the API, transport bar, per-track mixer, per-user playback settings)
- [X] M4 (PDF player: PDF.js + manual page turning + audio tracks, and release mechanics:
single version source, `/health` with DB/Redis status, tag → GitHub Release with
wheel + sdist)
- [X] M5 (OIDC single sign-on via an external IdP: Authorization Code + PKCE,
auto-provisioning and account linking, `HIDE_LOCAL_LOGIN` OIDC-only mode, first local
account as bootstrap admin — self-registration is bootstrap-only, then admin-created)
- [X] M6 (manual install channel: `install.sh` + systemd + ops CLI + `doctor`)
- [X] M7 (admin page, global permission levels guest/standard/admin, library visibility matrix, user profile)
- [X] M8 (download with format choice & automatic PDF page turning during audio playback)
- [X] M9 (Proxmox LXC script and Docker Compose publication channels)
- [ ] M10 (metadata scrapping, planned after v1.0 release)

## Installation

Lemoncello can be installed in three ways, from the most automated to the most hands-on.
The automated channels (Proxmox, Docker) use Debian 13 (trixie) as the reference
distribution; the manual install also supports Debian 12+ and Ubuntu 24.04 LTS+.

- **Docker Compose** (`compose.yaml`, image `ghcr.io/bylos/lemoncello` published on GHCR on
  each release tag) — see [docs/install-docker.md](docs/install-docker.md).
- **Proxmox LXC script** (one command creates the LXC container and installs Lemoncello
  unattended) — see [docs/install-lxc.md](docs/install-lxc.md).
- **Manual install** (`install.sh` + systemd units on a clean Debian 12+ / Ubuntu 24.04+
  system, Debian 13 is recommended) — the first functional channel; see 
  [docs/install-manual.md](docs/install-manual.md).

### Docker Compose

`docker compose up` from the repo's `compose.yaml` runs the whole stack (`api`, `worker`,
`web`, `postgres`, `redis`) from the single image published on GHCR (tagged `latest`,
`X.Y`, `X.Y.Z` on each release, based on Debian 13 trixie). Only the web port is published, in plain HTTP; the API
stays internal behind nginx. MuseScore still runs as a subprocess inside the image — the
GPL containment rule is unchanged. Full procedure: [docs/install-docker.md](docs/install-docker.md).

### Proxmox LXC

On a Proxmox VE host, a single command creates the LXC container (Debian 13 template,
score storage in `/data` inside the CT) and runs the manual installation unattended inside it
— a thin wrapper over `install.sh`, no duplicated install logic. Full procedure:
[docs/install-lxc.md](docs/install-lxc.md).

### Manual install

Lemoncello is firstly designed to run directly on a Linux system (Debian 12+ / Ubuntu 24.04 LTS+ 
— Debian 13 is the most recommended), each service is a standard systemd unit and the score storage
lives on a dedicated `/data` mount. The manual install serves the **web UI on the LAN through
a bundled nginx** (default port 8080), which also reverse-proxies the REST API on the same
origin; the API itself binds **loopback only** (127.0.0.1:8000) and is never exposed directly.
TLS, HTTPS, domain name and the public edge are **out of the application's scope** and left to
your own reverse proxy in front (Caddy, Nginx, Traefik, or an existing central reverse proxy).
Edge requirements: proxy to the LAN port, upload limit ≥ 100 MB, HTTPS recommended
(effectively required for OIDC), and `BASE_URL` set to the public URL.
Full procedure: [docs/install-manual.md](docs/install-manual.md).

### OIDC single sign-on (SSO)

Optional. Lemoncello is an OIDC *client* (relying party) — any external identity
provider works (Authentik, Keycloak, ...). Enable SSO by setting these variables in the
env file (`/etc/lemoncello.env` for the LXC/manual installs, `lemoncello.env` next to
`compose.yaml` for Docker), then restart the services
(`systemctl restart lemoncello-api lemoncello-worker`, or `docker compose up -d` again):

```bash
BASE_URL=https://scores.example.com       # public HTTPS URL — required for OIDC redirects
FRONTEND_URL=https://scores.example.com   # same origin, served through your reverse proxy
OIDC_ISSUER=https://auth.example.com/application/o/lemoncello/   # exact issuer advertised by the IdP (trailing slash optional)
OIDC_CLIENT_ID=...
OIDC_CLIENT_SECRET=...
# OIDC_REDIRECT_URI=                     # defaults to {BASE_URL}/auth/oidc/callback
# HIDE_LOCAL_LOGIN=false                  # true = the login page shows only the SSO button
```

Register this redirect URI at the IdP:
`https://scores.example.com/auth/oidc/callback`

The app requests the scopes `openid email profile` and requires the `sub` and `email`
claims — make sure your IdP users have an email attribute.

Minimal reverse-proxy example (Caddy, automatic HTTPS via Let's Encrypt):

```caddy
scores.example.com {
    reverse_proxy http://<lxc-ip>:8080
}
```

Example with Authentik: create an OAuth2/OpenID provider (confidential client, the
redirect URI above, scopes `openid`/`email`/`profile`), then an application bound to that
provider, and use the provider's issuer URL
(`https://<authentik-host>/application/o/<app-slug>/`) as `OIDC_ISSUER`.

Accounts are matched by email: the first OIDC login with a given email creates the
account (or links it to the existing local account). The bootstrap admin is still the
first *local* account created on an empty server.

## Development

The development environment setup (system packages, Python/uv toolchain, Node.js/pnpm,
MuseScore 4 headless, soundfont, local PostgreSQL/Redis, verification checklist,
troubleshooting) is documented in **[docs/dev/setup.md](docs/dev/setup.md)**.

Quick start, once the environment is set up:

```bash
# in a first terminal
uv sync
uv run alembic upgrade head
uv run uvicorn lemoncello.api:app --reload --host 127.0.0.1 --port 8000   # API + Swagger at /docs
# in a second terminal
uv run celery -A lemoncello.worker worker --loglevel=info               # conversion worker
# in a third terminal
cd frontend && pnpm install && pnpm dev                                # frontend on :5173
```

## Contributing

Issues and pull requests are welcome: bug reports, feature requests, documentation
fixes, new importers/formats, UI improvements — see the
[issue tracker](https://github.com/Bylos/lemoncello/issues) and open a
[pull request](https://github.com/Bylos/lemoncello/pulls). The
[roadmap](docs/dev/roadmap.md) lists the planned milestones (M10 and beyond) if you
want a bigger task to take on.

To work on the code:

1. Set up the development environment — **[docs/dev/setup.md](docs/dev/setup.md)**
   (system packages, uv, pnpm, local PostgreSQL/Redis, test database). The quick start
   above runs the API (`:8000`, Swagger at `/docs`), the worker and the UI (`:5173`).
2. Create a branch, make your change, and add a `CHANGELOG.md` entry under
   `[Unreleased]` describing it (user-facing changes; follow the existing style).
3. Run the quality gate — all must pass:

   ```bash
   uv run ruff check && uv run ruff format --check && uv run pytest
   cd frontend && pnpm build
   ```

4. Commit with a short conventional-style message (`feat:`, `fix:`, `docs:`, ... —
   see `git log`) and open the PR. CI runs on every push and must be green; keep PRs
   focused and describe the change and how you tested it.

Releases are cut by the maintainer from `master` (tag `vX.Y.Z` → CI → wheel + sdist +
Docker image + GitHub Release, see [docs/dev/release.md](docs/dev/release.md)).

By contributing, you agree that your contributions are licensed under
[GPL-3.0-or-later](LICENSE), like the rest of the project.

## License

Copyright (C) 2026 Bylos <bylos@jolibergo.fr>

Lemoncello is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License (SPDX: GPL-3.0-or-later) as published by the Free Software Foundation: either version 3 of the License, or (at your option) any later version. See [LICENSE](LICENSE) for the full text.
