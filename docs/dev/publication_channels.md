# Publication channels & release structuring

Reference document for the deployment/publication strategy of LEMONCELLO, detailed
per milestone in `roadmap.md` (release mechanics in **M4**, channel 1 in **M6**,
channels 2-3 in **M9**). `architecture.md` §3.6 remains the source of truth
for the deployment model.

## 1. Context and invariants

- **Project**: LEMONCELLO, self-hosted sheet music reading server, GPL-3.0. Stack:
  FastAPI + PostgreSQL + Celery/Redis, MuseScore 4 headless as a subprocess
  (`xvfb-run`, never linked — GPL containment), React/Vite frontend, browser-side
  audio via alphaTab/alphaSynth (WASM).
- **Target users**: self-hosters (Proxmox, NAS, VPS), families or small communities,
  "Jellyfin" model.
- **Support matrix**: any clean **Debian 12+** or **Ubuntu 24.04 LTS+** (bare metal,
  VM or LXC) for the manual install; the automated channels (2 Proxmox, 3 Docker)
  use **Debian 13 (trixie)** as the reference distribution.
- **Decided items**:
  - plain HTTP API on loopback + bundled nginx web tier on the LAN (`:8080` by default);
    no public TLS or external reverse proxy — the user manages that edge and `BASE_URL`;
  - no embedded IdP — OIDC client only;

## 2. Release model (from M4 on)

- **SemVer**. The alpha (0.x) may break the configuration format; the
  `lemoncello.env` format is **frozen** before the channel 2 catalog submission and
  the channel 3 `latest` image.
- **One tag = all artifacts of the active channels**, published together: source
  release + wheel/sdist (from M4), then + Docker image (from M9). A release never
  updates one channel without the others.
- **Version**: single source of truth via `importlib.metadata`; `GET /health`
  reports the version and the PostgreSQL/Redis status (used by `install.sh`, the
  Proxmox script and the compose `depends_on: service_healthy`).
- **Wheel**: distributed via **GitHub Releases only** (public PyPI optional later);
  built with hatchling; must install and run outside the repository tree.
- **Default local port**: 8000. **Python environment**: dedicated venv (uv/pipx),
  never the system Python.
- The tag → artifacts procedure is documented in `docs/release.md`; the CHANGELOG
  gets a versioned section at each tag.

## 3. Common foundation (prerequisite of all three channels)

No business or installation logic is ever duplicated from one channel to another;
everything goes through the foundation.

- **Non-interactive, idempotent `install.sh`**: no blocking prompts; everything is
  flag-driven (`--env-file`, `--data-dir`, `--version`); safely re-runnable;
  `--upgrade` = DB backup → code update → Alembic migration → restart.
- **Single configuration** via the environment file `/etc/lemoncello.env`, consumed
  as-is by all three channels; no hardcoded paths anywhere else.
- **Versioned Python wheel** installed by both `install.sh` and the `Dockerfile`.
- **Operations CLI** (`[project.scripts]` entry point):
  `lemoncello serve | migrate | init-db | rescan | doctor`. All operational logic
  lives in the package, never in shell scripts.
- **Strict separation of responsibilities**: the Python package never performs system
  administration (no apt, no user creation, no writes outside its own directories);
  shell scripts contain no application logic (only system packages, MuseScore,
  service user, systemd, config, CLI invocation).
- **Standard healthcheck** `GET /health` (see §2).
- **Symmetric layout**: `/data` (scores; the DB stays outside the app container) and
  `/etc/lemoncello.env` (config) — identical on LXC and Docker.

### Foundation Definition of Done

- [ ] `install.sh` tested from scratch to a green healthcheck on a throwaway Debian LXC.
- [ ] `--upgrade` tested across two consecutive versions.
- [ ] Wheel buildable and installable outside the repository tree.
- [ ] `/health` documented and stable.

## 4. Channel 1 — manual installation (`install.sh`) — milestone M6

The alpha channel; the foundation itself.

- **Layout**: `scripts/install.sh`, self-contained — the systemd units
  (`lemoncello-api.service` / `lemoncello-worker.service`, `EnvironmentFile=` and
  parameterized paths) are embedded in the script as heredocs, because the
  documented usage downloads only `install.sh` to `/tmp`.
- **System packages**: PostgreSQL, Redis, `xvfb`, Leland/Bravura fonts; MuseScore 4
  installed through the official channel, version **tracked** (linked to
  `generator_version`).
- Verbose yet readable output: one step = one log line `[step] ... OK/FAIL`;
  meaningful exit codes with resolution hints (actionable messages, not stack traces).
- `lemoncello doctor`: checks every prerequisite (DB, Redis, MuseScore, fonts,
  `/data` permissions, config version) to diagnose an existing installation.

### Deliverables

- [x] `scripts/install.sh` (systemd units embedded as heredocs) + ops CLI
  (`lemoncello serve|worker|migrate|init-db|rescan|doctor`) — M6.
- [x] `docs/install-manual.md`: prerequisites (a clean Debian 12+/Ubuntu 24.04+),
  one command, OIDC/`BASE_URL` configuration, edge requirements (100 MB upload
  limit, HTTPS for OIDC).
- [x] Procedure tested manually on Debian 12 and 13, Ubuntu 24.04 and 26.04 — see `docs/dev/m6-verification.md` step 4.

## 5. Channel 2 — Proxmox community script — milestone M9

A thin wrapper over channel 1 — never duplicate install logic.

- Two options, decided at the end of M6:
  1. submission to the [community-scripts/ProxmoxVE](https://github.com/community-scripts/ProxmoxVE)
     catalog (maximum visibility; follow their conventions and keep the LEMONCELLO
     entry up to date on every release);
  2. in-repo script `scripts/proxmox-ct.sh` (no constraints, less visibility).
- The script only: creates the CT (Debian template, 2 vCPU / 2 GB / 20 GB, `/data`
  bind mount), provisions the env file, then **calls `install.sh` in unattended
  mode**. Any logic divergence is a design bug.
- The community catalog requires stability: submit only once the `lemoncello.env`
  format is frozen (not during the breaking alpha phase).

### Deliverables

- [x] `scripts/proxmox-ct.sh` (in-repo script; catalog submission deferred until the
  `lemoncello.env` format is frozen after the alpha) calling `install.sh` unattended.
- [x] User-facing doc: "install on Proxmox in 1 command" — `docs/install-lxc.md`.

## 6. Channel 3 — Docker Compose — milestone M9

Start only once the foundation and channels 1-2 are stable.

- Single image `ghcr.io/bylos/lemoncello` (API + worker share the image, different
  commands); multi-stage build relying on the wheel (no dependency rebuild inside
  the Dockerfile).
- MuseScore 4 headless, xvfb and fonts **inside the image**: size (~1-2 GB) and
  validity verified in CI on every build; no downloads at container startup.
- `compose.yaml`: services `api`, `worker`, `web`, `postgres`, `redis`; healthchecks via
  `/health`; volumes mirroring the LXC layout (`/data`, env-file) — users find
  exactly the same paths and config as on LXC.
- Bundled nginx in `web` serves the SPA and proxies the internal API on the LAN port;
  no public TLS or external reverse proxy is added (consistent with §1). A Caddy/Nginx
  example for the user-managed public edge is documented separately.
- Automated publishing: GitHub Actions → GHCR on every tag; tags `latest`, `X.Y`,
  `X.Y.Z`.
- Docker README: recommended resources, where data lives, how to run a `rescan`
  inside the container (`docker compose exec`).

### Deliverables

- [x] `Dockerfile` + `compose.yaml` + `.github/workflows/docker.yml` (GHCR publish on
  tags `latest` / `X.Y` / `X.Y.Z` / short SHA, compose e2e in CI via `scripts/test-compose.sh`).
- [x] `docs/install-docker.md` (+ `lemoncello.env.example`).
- [x] End-to-end test: `scripts/test-compose.sh` — compose up → healthcheck → score upload → conversion OK (runs in `docker.yml` on every push/PR/tag).

## 7. Testing and CI

- Any `install.sh` change passes a full installation test on a throwaway container
  (CI or a documented manual procedure).
- Minimal matrix: **Debian 12 + Ubuntu 24.04**.
- The most expensive regression is MuseScore: test a real `.mscz` → `.mxl`
  conversion on every image or MuseScore version change.

## 8. Mandatory development order

**Foundation → channel 1 → channel 2 → channel 3.** No work on a channel until the
previous one reaches its Definition of Done. After any validated channel change,
synchronize `docs/`, the technical report (§3.6) and this document.
