# M9 verification guide — publication channels 2 & 3 (Proxmox + Docker Compose)

M9 delivers the two remaining publication channels on top of the M6 foundation. Both are
thin wrappers — no installation logic is duplicated: channel 2 calls `install.sh`
unattended inside a new LXC, channel 3 packages the wheel + SPA + MuseScore into a
single image and runs it with compose.

## What M9 delivers

### Channel 2 — Proxmox VE (`scripts/proxmox-ct.sh`, doc `docs/install-lxc.md`)

- Run on the Proxmox host as root: creates the CT (Debian 13 template by default, 12+ fallback, from
  `/var/lib/vz/template/cache` or `--template`; 2 vCPU / 2 GB / 20 GB by default;
  `--data-mount` host dir bind-mounted at `/data`; DHCP on `vmbr0` or `--ip`), waits for
  its IP, then runs `install.sh` unattended inside via `pct exec` (version / base-url /
  web-port forwarded; `BASE_URL` defaults to `http://<ct-ip>:<web-port>`).
- Idempotent: an existing VMID only re-runs `install.sh` inside the CT. `--force`
  destroys the CT first (the `/data` bind mount is kept). `--dry-run` prints every
  command without executing — safe smoke test anywhere.

### Channel 3 — Docker Compose (`Dockerfile`, `compose.yaml`, doc `docs/install-docker.md`)

- Single image `ghcr.io/bylos/lemoncello` for `api` / `worker` / `web` (different
  commands). Multi-stage, wheel-based: builder stages build the wheel (`python -m
  build --wheel`) and the SPA (pnpm); the runtime stage installs system packages +
  artifacts only. MuseScore 4 (`ARG MSCORE_VERSION`, official AppImage), Leland fonts
  and the GeneralUser GS soundfont are downloaded at **build** time — nothing at
  container startup. MuseScore stays a subprocess (GPL containment).
- `compose.yaml`: services `api`, `worker`, `web`, `postgres`, `redis`; healthchecks via
  `/health` (`depends_on: service_healthy`); `./data` → `/data` and
  `./lemoncello.env` → `/etc/lemoncello.env:ro` — the same layout and config path as the
  LXC install. Only the web port (`${WEB_PORT:-8080}:8080`) is published, plain HTTP, no
  TLS/embedded proxy; the API container is never published.
- `scripts/docker-entrypoint.sh`: runs `lemoncello migrate` at container start for app
  commands, then execs the command. `scripts/docker-nginx-site.conf`: SPA on :8080 with
  the API proxied to the `api` service (browser navigations get the SPA shell, XHR the
  API — same rules as the LXC nginx).
- `.github/workflows/docker.yml`: on every push/PR builds the image and runs
  `scripts/test-compose.sh` (compose up → green `/health` → register → library → real
  `.mscz` upload → conversion `ready` → derived `.mxl` downloadable); on `v*` tags also
  pushes to GHCR with tags `latest`, `X.Y`, `X.Y.Z`, short SHA.

### Tests

`backend/tests/test_publication_channels.py` (12 tests): `bash -n` on all channel
scripts, `proxmox-ct.sh --help` / argument validation / `--dry-run` command generation
(`pct create` with the `/data` bind mount, `pct exec … install.sh`, no `apt-get` /
`systemctl` in the wrapper), Dockerfile wheel-based + pinned MuseScore + subprocess,
`compose.yaml` structure (services, volumes, healthchecks, api port unpublished), nginx
site, entrypoint. CI (`ci.yml`) gained a script smoke step (`bash -n`, `--help`,
`--dry-run`).

## Verification commands

All from the repository root unless noted.

### Step 0 — quality gate

```bash
uv run ruff check && uv run ruff format --check && uv run pytest
# expect: All checks passed! / already formatted / 264 passed, 1 deselected
bash -n scripts/install.sh scripts/proxmox-ct.sh scripts/docker-entrypoint.sh scripts/test-compose.sh
```

### Step 1 — channel 2 static checks (any machine)

```bash
bash scripts/proxmox-ct.sh --help
bash scripts/proxmox-ct.sh --vmid 9100 --dry-run
# expect: the pct create (with --mp0 /mnt/lemoncello-data,mp=/data) and the
#   pct exec … install.sh --version … --base-url 'http://<ip>:8080' commands, exit 0
```

### Step 2 — channel 2 real run (needs a Proxmox VE host, root)

```bash
# on the PVE host (community-script style one-liner; the Debian 13 template is
# auto-downloaded via pveam, the VMID auto-picked):
bash -c "$(curl -fsSL https://raw.githubusercontent.com/Bylos/lemoncello/master/scripts/proxmox-ct.sh)"
# or pinned VMID: bash -c "$(curl -fsSL …/proxmox-ct.sh)" -- --vmid 9100
# expect: CT created and started, install.sh runs unattended inside, ends green
pct exec 9100 -- curl -s http://127.0.0.1:8000/health
# expect: {"status":"ok","version":…,"checks":{…}} — then open http://<ct-ip>:8080
sudo bash /tmp/proxmox-ct.sh --vmid 9100     # idempotent re-run: no CT recreation
```

### Step 3 — channel 3 build + end-to-end (needs Docker with compose)

```bash
docker build -t ghcr.io/bylos/lemoncello:dev .
scripts/test-compose.sh ghcr.io/bylos/lemoncello:dev
# expect: PASS — /health green on :8080, .mscz uploaded and converted to ready, .mxl downloadable

# manual run:
cp lemoncello.env.example lemoncello.env   # set JWT_SECRET (openssl rand -hex 32), BASE_URL
docker compose up -d
docker compose ps                          # all healthy
curl -s http://127.0.0.1:8080/health
docker compose exec api lemoncello doctor
docker compose exec api lemoncello rescan  # regenerate derived files
```

### Step 4 — GHCR publishing (CI, on tag)

Push a `v*` tag → `docker.yml` builds, runs the e2e, and pushes
`ghcr.io/bylos/lemoncello:{latest,X.Y,X.Y.Z,short-sha}`; `release.yml` ships the
source/wheel/SPA on the same tag. Check:
`https://github.com/Bylos/lemoncello/actions` and `ghcr.io/bylos/lemoncello`.

## Post-M9 verification notes (channels 2-3)

Static verification done from the code and docs (real installs tested separately by hand):

- **OS templates (channel 2)**: the script auto-uses/downloads **Debian 13** (`debian-13-standard`,
  via `pveam`) — the reference distribution. Any other template only via an explicit
  `--template`: Debian 12 and Ubuntu 24.04 CT templates work because the in-CT
  `install.sh` is the same as the manual install (support matrix Debian 12+ / Ubuntu
  24.04 LTS+, apt package fallbacks included). Ubuntu templates are therefore
  *supported but not the default* — deliberate, the reference must be the distro with
  the longest support window.
- **Docker image bases (channel 3)**: `python:3.14-slim-trixie` (runtime + wheel),
  `node:22-trixie-slim` (SPA build only), `postgres:16-trixie` + `postgresql-contrib-16`
  (citext). Application environments use Python 3.14, auto-managed and isolated by `uv`
  or included in the Docker image; no host Python 3.14 is required. All Debian 13
  trixie = reference distro, LTS to ~2030. Watchpoint for durability: PostgreSQL
  16 EOL Nov 2028 (move to 17 when convenient).
- **Disk sizes**: coherent at **8 GB** for the app rootfs everywhere
  (`proxmox-ct.sh --disk 8` default, `install-manual.md`, `install-lxc.md`,
  `install-docker.md`); the bulky score files live in the dedicated `/data` mount
  (LXC bind mount / Docker `./data`), sized separately. On the LXC channel the
  PostgreSQL cluster data is on the 8 GB rootfs (metadata only — small).
- **Changing the storage mount after install**: the DB stores absolute paths rooted at
  `DATA_DIR` (`storage_path=str(dest)` under `{DATA_DIR}/libraries/...`), and
  `DATA_DIR=/data` is identical on all channels. Swapping the mount *underneath*
  `/data` (PVE `mp0` source, Docker bind path, new disk + rsync of the content) is
  therefore transparent — **no rescan needed**, files resolve as before. Changing
  `DATA_DIR` itself is NOT supported (the stored absolute paths would orphan).
  `lemoncello rescan` is only for regenerating derived files (converter version change
  or deleted derived files), never for mount moves. Backups: only a filesystem-level
  backup of `/data` protects the originals — `pg_dump` alone does not (see the
  DATA_DIR tree in this session's notes).

## Validation criteria mapping

- [x] Proxmox: one command creates the CT and installs Lemoncello unattended via
      `install.sh` — step 2 (static smoke in step 1 + `test_publication_channels.py`;
      the real CT run needs a Proxmox host).
- [x] Docker: `compose up` → green `/health` → score upload → conversion OK — step 3
      (`scripts/test-compose.sh`, also the `docker.yml` CI job); image published to GHCR
      on tag — step 4.
