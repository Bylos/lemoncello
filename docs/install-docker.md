# Installing Lemoncello with Docker Compose

The whole stack runs from a single image, `ghcr.io/bylos/lemoncello` (published on GHCR
on every release tag, also tagged `latest`, `X.Y` and `X.Y.Z`). The `api`, `worker` and
`web` containers share that image and differ only by their command. PostgreSQL runs from
a small companion image, `ghcr.io/bylos/lemoncello-postgres` (stock `postgres:16` plus
the contrib modules — the app's first migration needs the `citext` extension; the stock
image ships none). MuseScore 4, the
Leland fonts and the soundfont are baked into the image at build time (pinned versions,
nothing is downloaded at container startup); MuseScore still runs as a **subprocess**
inside the container — the GPL containment rule is unchanged.

- **Requirements**: Docker Engine 24+ with the compose plugin (`docker compose`).
- **Base image**: **Debian 13 (trixie)** — the reference distribution of this channel
  (`python:3.14-slim-trixie`, `node:22-trixie-slim` for the build, `postgres:16-trixie`
  + contrib for the database). Python 3.14 is already included in the image; no host
  Python installation is required.
- **Recommended resources**: 2 vCPU, 2 GB RAM, 8 GB disk for the app + the image
  (~1–2 GB), plus disk space for your score library in `./data` and the PostgreSQL
  volume.
- **Network**: only the **web port** (`8080` by default) is published, in plain HTTP on
  the LAN — the API container is internal and proxied by the bundled nginx `web`
  container on the same origin. No public TLS or external reverse proxy is included:
  for public access, point your own reverse proxy (Caddy, Nginx, Traefik…) at
  `http://<host>:8080` and set `BASE_URL` to the public `https://` URL (HTTPS is
  effectively required for OIDC). Edge requirements: upload limit ≥ 100 MB.

## Install

```bash
git clone https://github.com/Bylos/lemoncello.git && cd lemoncello
cp lemoncello.env.example lemoncello.env
# set at least JWT_SECRET (openssl rand -hex 32) and BASE_URL in lemoncello.env
# (keep the file world-readable like the example — it is mounted read-only into the
#  containers, whose app user must be able to read it)
docker compose up -d
```

Then open `http://localhost:8080` and register — the first **local** account becomes
the server admin. Check the stack:

```bash
docker compose ps                          # all services healthy
docker compose exec api curl -s http://127.0.0.1:8000/health
# {"status":"ok","version":"…","checks":{"database":{"status":"ok"},"redis":{"status":"ok"}}}
```

## Where things live

The layout mirrors the LXC/manual install — same paths, same config file:

| Path | Content |
|---|---|
| `./lemoncello.env` → `/etc/lemoncello.env` | single configuration (mounted read-only) |
| `./data` → `/data` | score storage: `/data/libraries/{library_id}/scores/{score_id}/…` (the entrypoint chowns it to the app user at container start) |
| `postgres-data` volume | the PostgreSQL database |
| image `/opt/lemoncello/venv` | the `lemoncello` CLI + app (from the release wheel) |
| image `/opt/lemoncello/frontend` | the SPA, served by nginx on `:8080` |
| image `/usr/local/bin/mscore4.AppImage` | MuseScore 4 (version = `generator_version`) |

## Operations

Migrations run automatically at every container start (the image entrypoint runs
`lemoncello migrate`). The rest goes through `docker compose exec`:

```bash
docker compose exec api lemoncello doctor            # diagnose the stack
docker compose exec api lemoncello rescan            # regenerate derived files (cache)
docker compose exec api lemoncello rescan --library <id>
docker compose logs -f worker                        # conversion logs
```

## Upgrading

```bash
docker compose pull        # fetch the new image (tag latest, or pin LEMONCELLO_IMAGE=ghcr.io/bylos/lemoncello:X.Y.Z in .env/compose override)
docker compose up -d       # recreates the containers; migrations run at startup
```

The database lives in the `postgres-data` volume and survives. To back it up:
`docker compose exec postgres pg_dump -U lemoncello lemoncello > backup.sql`.

## Reverse-proxy example (Caddy)

```bash
# /etc/caddy/Caddyfile on the Docker host (or any reverse proxy in front):
scores.example.com {
    reverse_proxy http://<docker-host>:8080
}
```

Then set `BASE_URL=https://scores.example.com` (and `FRONTEND_URL` likewise) in
`lemoncello.env` and `docker compose up -d` again.

## Development / testing the image

```bash
docker build -t ghcr.io/bylos/lemoncello:dev .
scripts/test-compose.sh ghcr.io/bylos/lemoncello:dev   # e2e: up → health → upload → conversion
```
