# Installing Lemoncello manually (channel 1)

Lemoncello runs directly on a Linux system — no Docker. Each service is a standard
systemd unit; the app serves **plain HTTP on `127.0.0.1:8000`** and you put your own
reverse proxy in front (TLS, domain name and upload limit are your responsibility).

- **Support matrix**: clean **Debian 12+** or **Ubuntu 24.04 LTS+** (bare metal, VM or
  LXC). Recommended: 2 vCPU, 2 GB RAM, 20 GB disk, plus a dedicated mount for `/data`.
- **What you get**: PostgreSQL + Redis as system services, MuseScore 4 headless
  (subprocess, GPL containment), the `lemoncello` operations CLI installed from the
  release wheel into a dedicated venv (`/opt/lemoncello/venv`), the `lemoncello`
  service user, the systemd units `lemoncello-api` / `lemoncello-worker`, a single
  configuration file `/etc/lemoncello.env`, and the score storage in `/data`.
- **Python**: the app requires **Python ≥ 3.12**. The distro Python is only a
  bootstrap — `install.sh` installs `uv` and creates the venv with a standalone
  Python 3.12 build, so Debian 12's system Python 3.11 is fine.

## One command

On the target machine, as root:

```bash
curl -fsSL https://raw.githubusercontent.com/Bylos/lemoncello/master/scripts/install.sh -o /tmp/install.sh
bash /tmp/install.sh
```

The script is **non-interactive and idempotent** (re-running it is a no-op) and ends
with a green `GET /health`. Useful flags:

```bash
bash /tmp/install.sh \
  --version v0.1.0            # release to install (default: latest)
  --base-url https://scores.example.com   # public URL (OIDC redirects, links)
  --data-dir /data            # score storage (default: /data)
  --env-file /etc/lemoncello.env          # config file (default shown)
  --wheel /path/lemoncello-0.1.0-py3-none-any.whl   # install a local wheel instead
  --upgrade                   # backup DB -> new wheel -> migrate -> restart
```

## After the install

1. **Edit `/etc/lemoncello.env`** (never overwritten by re-runs): set `BASE_URL` to
   your public URL, and optionally the OIDC block (`OIDC_ISSUER` / `OIDC_CLIENT_ID` /
   `OIDC_CLIENT_SECRET` — SSO is disabled when unset; HTTPS is effectively required
   for OIDC). The install already downloads the Leland engraving font (OFL) and the
   GeneralUser GS soundfont (`SOUNDFONTS_DIR=/opt/lemoncello/soundfonts` is set for
   you — soundfonts are deployment assets, never shipped in the wheel); replace the
   soundfont with another `.sf2`/`.sf3` in that directory if you prefer. Then:
   ```bash
   systemctl restart lemoncello-api lemoncello-worker
   ```
2. **Reverse proxy** (your side): proxy your domain to `http://127.0.0.1:8000`,
   with an upload limit ≥ 100 MB and HTTPS. Example Caddyfile:
   ```caddy
   scores.example.com {
     reverse_proxy 127.0.0.1:8000
   }
   ```
   and set `BASE_URL=https://scores.example.com`.
3. **Frontend**: `install.sh` deploys the SPA (the `frontend-dist.tgz` asset of the
   release) behind **nginx on the LXC**, listening on `:8080` (flag `--web-port`).
   The web UI is therefore reachable on the LAN in plain HTTP at
   `http://<lxc-ip>:8080/`; the REST API itself stays on `127.0.0.1:8000` and is
   never exposed — nginx proxies the API paths to it on the same origin. For the
   public internet path, point your reverse proxy (e.g. Caddy on your OVH server)
   through the WireGuard tunnel at `http://<lxc-wireguard-ip>:8080` and set
   `BASE_URL=https://your-public-domain` (HTTPS is added by your proxy, and is
   effectively required for OIDC).
4. **First account**: open the site, register — the first **local** account becomes
   the server admin.
5. **Check everything**:
   ```bash
   curl -s http://127.0.0.1:8000/health     # {"status":"ok","version":…,"checks":{…}}
   /opt/lemoncello/venv/bin/lemoncello doctor
   journalctl -u lemoncello-api -u lemoncello-worker -n 50
   ```

## Day-2 operations (the `lemoncello` CLI)

All operational logic lives in the package — the CLI is the only supported way to
run and maintain the app (the systemd units call it):

```bash
L=/opt/lemoncello/venv/bin/lemoncello
$L serve --host 127.0.0.1 --port 8000   # API (what lemoncello-api.service runs)
$L worker --concurrency 1               # conversion worker (lemoncello-worker.service)
$L migrate                              # apply Alembic migrations (default: head)
$L init-db                              # ensure role/database exist, then migrate
$L rescan [--library <id>]              # regenerate derived files (cache rebuild)
$L doctor                               # diagnose DB/Redis/MuseScore/fonts//data/config
```

Run them with the production config loaded (`set -a; . /etc/lemoncello.env; set +a`)
or via `systemctl`/`sudo -u lemoncello` so the environment file applies.

## Upgrading

```bash
bash /tmp/install.sh --upgrade --version vX.Y.Z
```

This performs, in order: a `pg_dump` backup into `/data/backups/`, the new wheel
install, `lemoncello migrate`, and a restart of both services, then waits for a green
`/health`. After a **MuseScore** upgrade, regenerate the derived files (they are a
cache): `lemoncello rescan` — the new `generator_version` invalidates them.

## Troubleshooting

- `lemoncello doctor` prints one `[ok]`/`[warn]`/`[fail]` line per prerequisite with
  an actionable hint; it exits non-zero when a required check fails.
- `/health` returns 503 when the database or Redis is down:
  `{"status":"degraded","version":…,"checks":{"database":…,"redis":…}}`.
- Logs: `journalctl -u lemoncello-api -u lemoncello-worker -f`.
- In an **unprivileged LXC** there is no `/dev/fuse`: the MuseScore AppImage cannot
  mount itself. The app detects this and runs it with `--appimage-extract-and-run`
  (extracts to a temp dir), and the worker unit uses `PrivateTmp=true` so the
  extraction never collides with a root-run one. `install.sh` installs the extra
  runtime libraries the extracted AppImage needs (`libegl1`, `libglib2.0-0`,
  `libpipewire-0.3-0`, …). `lemoncello doctor` reports the probed MuseScore version.
- `TypeError: cannot use a string pattern on a bytes-like object` during
  `lemoncello migrate`: the PostgreSQL cluster was created with a POSIX locale
  (typical in a minimal LXC) and is **SQL_ASCII**, so psycopg returns text as raw
  bytes. `install.sh` now forces `LC_ALL=C.UTF-8` before installing PostgreSQL so
  fresh clusters are UTF-8; on an existing SQL_ASCII cluster, recreate it
  (`pg_dropcluster <ver> main --stop && LC_ALL=C.UTF-8 pg_createcluster <ver> main
  --locale=C.UTF-8 --encoding=UTF8 && systemctl start postgresql`) and re-run
  `install.sh`, which refuses to continue on a SQL_ASCII cluster with this hint.
- The development environment setup (for running from a source checkout instead)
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

The same `/data` + env-file layout is shared unchanged with the future Proxmox and
Docker channels (see [dev/publication_channels.md](dev/publication_channels.md)).
