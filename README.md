# Lemoncello

*Open source, self-hosted score library and playback server.*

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

- Score formats: MuseScore (`.mscz`), Guitar Pro (`.gp` / `.gp3` / `.gp4` / `.gp5` / `.gpx`), MusicXML (`.musicxml` / `.xml` / `.mxl`), alphaTex, Capella (`.capx`), PDF
  - **Guitar Pro (GP3-GP8), MusicXML, Capella, alphaTex**: read directly by AlphaTab (natively supported format); playable immediately after upload
  - **MuseScore**: converted to an internal compressed MusicXML (`.mxl`) by MuseScore 4 headless, rendered with AlphaTab / AlphaSynth
  - **PDF**: manual page turning (keyboard, click, tap), with optional associated audio tracks (MP3/OGG, or MIDI rendered to MP3); 
  **automatic page turning** synchronized on the audio track via per-track page markers ("this page starts here" button)
- Notation player: per-track mute/solo/volume, playback cursor, per-user playback settings; notation display modes (tablature / standard / both), layout selector (justified rows or variable bar widths), **track focus** selector and **fullscreen** mode
- Download: original source file PDF / MuseScore / Guitar Pro / MusicXML / alphaTex / Capella / MIDI / audio, converted MusicXML `.mxl`
- Metadata enrichment from MusicBrainz: from the score edition dialog, search Works (classical: title + composer) or Recordings (modern: one search using all known song metadata — title + known artist, from the user fields, extracted from the original file, or typed after a comma, resolved server-side to the artist's MusicBrainz ID; official releases only, paginated past the first 100 matches; results sorted by artist, then type (Album first), then year ascending within each type, tagged by variant with the album name shown; the preview also proposes the release-group genre and cover) — preview the proposed values field by field and apply; empty fields are filled, non-empty ones only with an explicit confirmation
- Print to PDF from the notation player toolbar based on the current rendering (layout / notation / instruments)
- Authentication: local accounts plus optional SSO through any external OIDC provider
- Global permission levels (guest / standard / admin) with an admin page and per-library visibility grants
- Multilingual UI : 12 languages (English, French, Spanish, German, Portuguese, Italian, Dutch, Polish, Russian, Arabic, Chinese, Japanese) — the instance-wide interface language is set by an admin from the admin page, backend error messages stay in English.
_Translation is made using AI and needs review_.
- Deployment: one-command manual install (`install.sh`), one-command Proxmox LXC install (`proxmox-ct.sh`), Docker Compose (`ghcr.io/bylos/lemoncello`)

**Stack**: FastAPI + PostgreSQL 16 + Celery/Redis backend, React 18 + TypeScript + Vite frontend.

**Status**: v1.0+ (stable).

## Future versions

Planned future functionality includes:

- **An installable PWA** for the application shell, with static assets and application updates. It requires a reverse proxy and HTTPS supplied by the user; without HTTPS, PWA installation and the service worker are unavailable in production. Offline score packages are not included at this stage.
- **Explicit, read-only offline downloads** for individual scores, with background downloads and automatic updates of online changes.
- **Online annotations** for PDF and notation scores, with visibility, permissions and anchor formats decided up front.
- **Offline annotations and synchronization**, with the conflict-resolution strategy defined before implementation.

Metadata that is not automatically enriched will remain manually editable. These are general directions, not fixed commitments; priorities and scope may evolve.

## Installation

Lemoncello can be installed in three ways, from the most automated to the most hands-on.
The automated channels (Proxmox, Docker) use Debian 13 (trixie) as the reference
distribution; the manual install also supports Debian 12+ and Ubuntu 24.04 LTS+.

- **Docker Compose** (`compose.yaml`, image `ghcr.io/bylos/lemoncello` published on GHCR on
  each release tag) — see [docs/install-docker.md](docs/install-docker.md).
- **Proxmox LXC script** (one command creates the LXC container and installs Lemoncello
  unattended) — see [docs/install-lxc.md](docs/install-lxc.md).
- **Manual install** (`install.sh` + systemd units on a clean Debian 12+ / Ubuntu 24.04+
  system, Debian 13 is recommended) —  see   [docs/install-manual.md](docs/install-manual.md).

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

### Basic environment configuration

All runtime configuration lives in the env file: `/etc/lemoncello.env` for the
LXC/manual installs, `lemoncello.env` next to `compose.yaml` for Docker, `./.env`
in development (annotated template: [.env.example](.env.example)). After editing
it, restart the services (`systemctl restart lemoncello-api lemoncello-worker`,
or `docker compose up -d` again).

A minimal configuration requires to change `BASE_URL`, `FRONTEND_URL` accordingly, and `JWT_SECRET`, others can be used with default values.

| Variable | Purpose | Example |
|---|---|---|
| `DATABASE_URL` | PostgreSQL connection string | `postgresql+psycopg://lemoncello:lemoncello@localhost:5432/lemoncello` |
| `REDIS_URL` | Redis broker of the Celery conversion worker | `redis://localhost:6379/0` |
| `DATA_DIR` | Score storage: original uploads + derived files (a regenerable cache) | `/data` |
| `BASE_URL` | Public origin of the instance as seen from the browser — builds the OIDC redirect URI (next section) | `https://scores.example.com` |
| `FRONTEND_URL` | SPA origin of the post-SSO-callback redirect; in production, same origin as `BASE_URL` | `https://scores.example.com` |
| `JWT_SECRET` | Secret signing the session JWTs — generate with `openssl rand -hex 32` | `change-me-in-production` |
| `JWT_EXPIRE_MINUTES` | Session JWT lifetime, in minutes | `1440` |
| `MAX_UPLOAD_BYTES` | Upload size limit, in bytes | `104857600` (100 MB) |
| `MSCORE_PATH` | MuseScore 4 executable, run as a subprocess by the conversion worker | `/usr/local/bin/mscore4.AppImage` |
| `CONVERSION_TIMEOUT_SECONDS` | Timeout of a MuseScore conversion run, in seconds | `600` |
| `PDFTOPPM_PATH` | `pdftoppm` (poppler-utils) — legacy: only checked by `lemoncello doctor` since automatic thumbnails were removed | `pdftoppm` |
| `MAX_THUMBNAIL_BYTES` | Size limit of custom score thumbnails (file upload or URL fetch), in bytes | `10485760` |
| `THUMBNAIL_URL_TIMEOUT_SECONDS` | Timeout when fetching a custom thumbnail from a URL, in seconds | `15` |
| `SOUNDFONTS_DIR` | Directory of `.sf2`/`.sf3` soundfonts served to the notation player (alphaSynth) | `/opt/lemoncello/soundfonts` |
| `MUSICBRAINZ_BASE_URL` | MusicBrainz WS/2 endpoint used by metadata enrichment | `https://musicbrainz.org/ws/2` |
| `MUSICBRAINZ_USER_AGENT` | Contactable User-Agent sent to MusicBrainz (default: app version + project URL) — set your own contact on a public instance | `Lemoncello/1.3 ( https://github.com/Bylos/lemoncello )` |
| `MUSICBRAINZ_CACHE_TTL_SECONDS` | In-memory cache TTL of MusicBrainz responses (repeat previews/applies don't re-hit the rate-limited API); 0 disables | `3600` |
| `MUSICBRAINZ_MAX_ATTEMPTS` | Total attempts (initial + retries) when MusicBrainz answers 503 (load shedding), with capped backoff honoring `Retry-After` | `5` |
| `COVERARTARCHIVE_BASE_URL` | Cover Art Archive endpoint for the canonical release-group cover proposed by metadata enrichment (recordings) | `https://coverartarchive.org` |

### OIDC single sign-on (SSO)

Optional. Lemoncello is an OIDC *client* (relying party) — any external identity
provider works (Authentik, Keycloak, ...). Enable SSO by setting these variables in the
env file (`/etc/lemoncello.env` for the LXC/manual installs, `lemoncello.env` next to
`compose.yaml` for Docker), then restart the services
(`systemctl restart lemoncello-api lemoncello-worker`, or `docker compose up -d` again):

```bash
BASE_URL=https://scores.example.com       # public origin of the instance, as seen from the browser — builds the redirect URI below
FRONTEND_URL=https://scores.example.com   # same origin, served through your reverse proxy
OIDC_HOST=https://auth.example.com        # base URL of the issuer
OIDC_ISSUER=https://auth.example.com/application/o/lemoncello/   # exact issuer advertised by the IdP (trailing slash optional)
OIDC_CLIENT_ID=...
OIDC_CLIENT_SECRET=...
# OIDC_REDIRECT_URI=                      # defaults to {BASE_URL}/auth/oidc/callback
# OIDC_NAME=SSO                           # login page label: "Sign in with <OIDC_NAME>" button + "Back to <OIDC_NAME>" link
# HIDE_LOCAL_LOGIN=false                  # true = the login page shows only the SSO button (ignored when OIDC is off)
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
(`https://<authentik-host>/application/o/<app-slug>/`) as `OIDC_ISSUER`. Set
`OIDC_HOST=https://<authentik-host>` (the portal root, without the
`/application/o/<app-slug>/` path) so the login page's back link returns to the
Authentik portal, and `OIDC_NAME` to the label you want on the SSO button and the
back link (default `SSO`).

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
[roadmap](docs/dev/roadmap.md) describes current development priorities if you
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
