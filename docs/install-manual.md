# Installing Lemoncello manually

Lemoncello can run directly on a Linux system. The manual install serves the **web UI on
the LAN through a bundled nginx** (default port **8080**), which also reverse-proxies the
REST API on the same origin — so you can test directly in a browser on `http://<host>:8080`.
The API itself serves **plain HTTP on `127.0.0.1:8000` only** and is never exposed directly.
For public access, set up your own reverse proxy in front of the LAN port (TLS, domain name
and upload limit are your responsibility).

- **Support matrix**: clean **Debian 12+** or **Ubuntu 24.04 LTS+** (bare metal, VM or
  LXC). The manual procedure has been tested on **Debian 12 and 13** and **Ubuntu 24.04
  and 26.04**. Recommended: 2 vCPU, 2 GB RAM, 8 GB disk space (for the app itself), plus an optional,
  dedicated mount for `/data` (for your score library, metadata, etc.).
- **What you get**: PostgreSQL + Redis as system services, MuseScore 4 headless
  (subprocess), the `lemoncello` operations CLI installed from the release wheel into a 
  dedicated venv (`/opt/lemoncello/venv`), the `lemoncello` service user, the systemd units 
  `lemoncello-api` / `lemoncello-worker`, nginx serving the web UI on the LAN (`:8080` by 
  default, REST API proxied to loopback on the same origin), the Leland engraving font and 
  a GeneralUser GS soundfont, a single configuration file `/etc/lemoncello.env`, and the 
  score storage in `/data`.
- **Python**: the bootstrap only needs an available Python interpreter, regardless of
  version. `install.sh` installs `uv`, which automatically manages a standalone
  **Python 3.14** build and isolates it in the application venv, whatever your Linux
  system ships. You do not need to install Python 3.14 yourself.

## One command install

> [!Note]
> Ensure `sudo` and `curl` packages are installed (most probable). If on a light
> image such as a fresh Proxmox LXC template, first run:
> ```bash
> apt update && apt upgrade -y && apt install -y sudo curl
> ```

Run on the target machine:

```bash
curl -fsSL https://raw.githubusercontent.com/Bylos/lemoncello/master/scripts/install.sh -o /tmp/install.sh
sudo bash /tmp/install.sh
```

The script is **non-interactive and idempotent** (re-running it is a no-op) and ends
with a green `GET /health`. Useful flags:

```bash
sudo bash /tmp/install.sh \
  --version v0.1.2            # release to install (default: latest)
  --base-url https://scores.example.com   # public URL (OIDC redirects, links)
  --data-dir /data            # score storage (default: /data)
  --env-file /etc/lemoncello.env          # config file (default shown)
  --wheel /path/lemoncello-0.1.2-py3-none-any.whl   # install a local wheel instead
  --upgrade                   # backup DB -> new wheel -> migrate -> restart
```

## After the install

1. **Frontend**: `install.sh` deploys the SPA (the `frontend-dist.tgz` asset of the
   release) behind **nginx**, listening on `:8080` (flag `--web-port`).
   The web UI is therefore reachable on the LAN in plain HTTP at
   `http://<host>:8080/`; the REST API itself stays on `127.0.0.1:8000` and is
   never exposed — nginx proxies the API paths to it on the same origin. For the
   public internet path, point your reverse proxy (e.g. Caddy on your OVH server)
   at `http://<host>:8080` and set
   `BASE_URL=https://your-public-domain` (HTTPS must be added by your proxy, and is
   effectively required for OIDC).
2. **First account**: open the site — on an empty server the create-account page is
   shown instead of the login form; the first **local** account becomes the server
   admin. Self-registration is bootstrap-only: afterwards the login page shows only
   sign-in and accounts are created by an admin (Administration page). With OIDC
   configured, `HIDE_LOCAL_LOGIN=true` hides the local login form so only the SSO
   button remains.
3. **Check everything**:
   ```bash
   curl -s http://127.0.0.1:8000/health     # {"status":"ok","version":…,"checks":{…}}
   /opt/lemoncello/venv/bin/lemoncello doctor
   journalctl -u lemoncello-api -u lemoncello-worker -n 50
   ```

## CLI

All operational logic lives in the package — the CLI is the only supported way to
run and maintain the app (the systemd units call it):

```bash
L=/opt/lemoncello/venv/bin/lemoncello
$L doctor                               # diagnose DB/Redis/MuseScore/fonts/data/config
$L rescan [--library <id>]              # regenerate derived files (cache rebuild)
$L migrate                              # apply Alembic migrations (default: head)
$L init-db                              # ensure role/database exist, then migrate
```

Run them with the production config loaded (`set -a; . /etc/lemoncello.env; set +a`)
or via `systemctl`/`sudo -u lemoncello` so the environment file applies.

## Upgrading

```bash
sudo bash /tmp/install.sh --upgrade                   # upgrades to the latest release
sudo bash /tmp/install.sh --upgrade --version vX.Y.Z  # or pin a specific release
```

This performs, in order: a `pg_dump` backup into `/data/backups/`, the new wheel
install, `lemoncello migrate`, and a restart of both services, then waits for a green
`/health`. After a **MuseScore** upgrade, regenerate the derived files (they are a
cache): `lemoncello rescan` — the new `generator_version` invalidates them.

## Development

The development environment setup (for running from a source checkout instead)
is documented in [dev/setup.md](dev/setup.md).

## Layout reference

| Path | Content |
|---|---|
| `/etc/lemoncello.env` | single configuration file (EnvironmentFile of both units) |
| `/opt/lemoncello/venv` | dedicated Python venv with the wheel + `lemoncello` CLI |
| `/opt/lemoncello/frontend` | SPA build (`frontend/dist`), served by nginx on `:8080` |
| `/data` | score storage: `/data/libraries/{library_id}/scores/{score_id}/…` |
| `/data/backups` | `pg_dump` backups taken by `--upgrade` |
| `/usr/local/bin/mscore4.AppImage` | MuseScore 4 (version tracked as `generator_version`) |
| `/etc/systemd/system/lemoncello-{api,worker}.service` | systemd units |
