#!/usr/bin/env bash
# Lemoncello — manual installation channel (M6), channel 1 of the publication plan.
#
# Non-interactive, idempotent, flag-driven. Re-running it is a no-op.
#
#   scripts/install.sh [--env-file /etc/lemoncello.env] [--data-dir /data]
#                      [--version latest|vX.Y.Z] [--wheel /path/to/lemoncello.whl]
#                      [--base-url https://scores.example.com] [--upgrade]
#
#   --upgrade   backup the database -> install the new wheel -> migrate -> restart
#
# Scope: this script owns SYSTEM administration only (apt packages, MuseScore binary,
# service user, /etc/lemoncello.env, /data, systemd units). All application logic
# (serve/worker/migrate/rescan/doctor) lives in the `lemoncello` CLI from the wheel.
#
# Target: clean Debian 12+ or Ubuntu 24.04 LTS+ (bare metal, VM or LXC), run as root.
# The app serves plain HTTP on 127.0.0.1:8000; TLS and the reverse proxy are yours.

set -euo pipefail

ENV_FILE=/etc/lemoncello.env
DATA_DIR=/data
VERSION=latest
WHEEL=""
BASE_URL=http://localhost:8000
UPGRADE=0

APP_USER=lemoncello
APP_HOME=/opt/lemoncello
VENV=$APP_HOME/venv
MSCORE_PATH=/usr/local/bin/mscore4.AppImage
# MuseScore Studio 4 version installed through the official channel. The running app
# records this version on every derived file (generator_version) — bump it, re-run
# install.sh, then `lemoncello rescan` to regenerate the library.
MSCORE_VERSION=4.7.7
REPO=Bylos/lemoncello
API_PORT=8000

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Progress output goes to stderr: resolve_wheel's return value is captured via
# command substitution ($(resolve_wheel)), so stdout must carry only the wheel path.
log()  { printf '[install] %s\n' "$*" >&2; }
step() { printf '[step] %s ... ' "$*" >&2; }
ok()   { printf 'OK\n' >&2; }
fail() { printf 'FAIL\n' >&2; printf '[install] ERROR: %s\n' "$*" >&2; }
die()  { fail "$*"; exit 1; }

usage() {
  sed -n '2,20p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
  exit "${1:-0}"
}

while [ $# -gt 0 ]; do
  case "$1" in
    --env-file) ENV_FILE="$2"; shift 2;;
    --data-dir) DATA_DIR="$2"; shift 2;;
    --version)  VERSION="$2"; shift 2;;
    --wheel)    WHEEL="$2"; shift 2;;
    --base-url) BASE_URL="$2"; shift 2;;
    --upgrade)  UPGRADE=1; shift;;
    -h|--help)  usage 0;;
    *) die "unknown option: $1 (see --help)";;
  esac
done

[ "$(id -u)" -eq 0 ] || die "run as root (sudo scripts/install.sh ...)"

# ---------------------------------------------------------------- system packages
install_packages() {
  step "system packages (PostgreSQL, Redis, xvfb, fonts, poppler, libmagic)"
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  # postgresql-16 when the distro ships it (Ubuntu 24.04), else the distro default
  # (Debian 12 ships 15) — Lemoncello works on PostgreSQL 15+.
  apt-get install -y -qq postgresql-16 >/dev/null 2>&1 || apt-get install -y -qq postgresql
  apt-get install -y -qq redis-server xvfb fontconfig libgl1 libfontconfig1 \
    libopengl0 libnss3 libatomic1 poppler-utils curl ca-certificates \
    python3 python3-venv python3-pip
  # libmagic: package renamed libmagic1t64 on Ubuntu 24.04+ / Debian 13
  apt-get install -y -qq libmagic1t64 >/dev/null 2>&1 || apt-get install -y -qq libmagic1
  # ALSA: MuseScore 4 needs libasound even headless (renamed libasound2t64 on t64 distros)
  apt-get install -y -qq libasound2t64 >/dev/null 2>&1 || apt-get install -y -qq libasound2
  # FUSE for the AppImage (renamed libfuse2t64 on t64 distros)
  apt-get install -y -qq libfuse2t64 >/dev/null 2>&1 || apt-get install -y -qq libfuse2
  # Engraving fonts (best effort — the AppImage also bundles them)
  apt-get install -y -qq fonts-leland >/dev/null 2>&1 || true
  systemctl enable --now postgresql redis-server >/dev/null 2>&1 || true
  ok
}

# ---------------------------------------------------------------- MuseScore 4
install_mscore() {
  if [ -x "$MSCORE_PATH" ]; then
    step "MuseScore 4 at $MSCORE_PATH"; ok; return
  fi
  step "MuseScore Studio $MSCORE_VERSION (official AppImage)"
  local url="https://github.com/musescore/MuseScore/releases/download/v${MSCORE_VERSION}/MuseScore-Studio-${MSCORE_VERSION}.261109195-x86_64.AppImage"
  curl -fL --retry 3 -o "$MSCORE_PATH" "$url" \
    || die "download of MuseScore $MSCORE_VERSION failed — check MSCORE_VERSION in the script or pass --wheel/--version for your release"
  chmod +x "$MSCORE_PATH"
  ok
  log "MuseScore $MSCORE_VERSION installed; its version is recorded as generator_version on derived files"
}

# ---------------------------------------------------------------- service user
install_user() {
  if id "$APP_USER" >/dev/null 2>&1; then
    step "service user $APP_USER"; ok; return
  fi
  step "service user $APP_USER"
  useradd --system --home "$APP_HOME" --shell /usr/sbin/nologin "$APP_USER"
  ok
}

# ---------------------------------------------------------------- wheel
resolve_wheel() {
  if [ -n "$WHEEL" ]; then
    [ -f "$WHEEL" ] || die "wheel not found: $WHEEL"
    printf '%s' "$WHEEL"; return
  fi
  local tag asset
  if [ "$VERSION" = latest ]; then
    tag="$(curl -fsSL "https://api.github.com/repos/${REPO}/releases/latest" \
      | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])')" \
      || die "no published release found on github.com/${REPO} (releases/latest) — either push a v* tag (see docs/dev/release.md) or build the wheel locally ('uv build' on a dev machine) and pass --wheel /path/to/lemoncello-*.whl"
  else
    tag="$VERSION"; case "$tag" in v*) ;; *) tag="v$tag";; esac
  fi
  asset="$(curl -fsSL "https://api.github.com/repos/${REPO}/releases/tags/${tag}" \
    | python3 -c 'import json,sys; print(next(a["browser_download_url"] for a in json.load(sys.stdin)["assets"] if a["name"].endswith(".whl")))')" \
    || die "no wheel asset found on release ${tag} of ${REPO} — pass --wheel /path/to/lemoncello-*.whl to install a locally built wheel"
  # Keep the original asset filename: uv/pip require a valid wheel filename
  # (name-version-pythag-abitag-platformtag.whl); a synthesized
  # "lemoncello-v0.1.0.whl" is rejected with "Must have a Python tag".
  local dest="/tmp/$(basename "$asset")"
  step "download wheel from release $tag"
  curl -fL --retry 3 -o "$dest" "$asset" || die "wheel download failed: $asset"
  ok
  printf '%s' "$dest"
}

UV_BIN=/usr/local/bin/uv

install_uv() {
  if [ -x "$UV_BIN" ]; then
    step "uv at $UV_BIN"; ok; return
  fi
  step "uv (provisions the standalone Python 3.12 for the venv)"
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh \
    || die "uv install failed — install uv manually (https://docs.astral.sh/uv/) and re-run"
  ok
}

install_venv() {
  local wheel; wheel="$(resolve_wheel)"
  if [ ! -d "$VENV" ]; then
    step "Python 3.12 venv at $VENV (uv standalone build; the distro Python may be older, e.g. 3.11 on Debian 12)"
    "$UV_BIN" venv --python 3.12 "$VENV" \
      || die "uv venv --python 3.12 failed — the wheel requires Python >= 3.12 (pyproject requires-python)"
    ok
  else
    step "Python venv at $VENV"; ok
  fi
  # Guard: the app requires Python >= 3.12 (pyproject requires-python). Refuse the
  # install with an actionable message rather than failing later at wheel install.
  local pyver
  pyver="$("$VENV/bin/python" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')" \
    || die "cannot execute $VENV/bin/python — recreate the venv: rm -rf $VENV and re-run"
  if [ "$(printf '%s\n' 3.12 "$pyver" | sort -V | head -1)" != "3.12" ]; then
    die "Python $pyver in $VENV is below the required 3.12 — recreate the venv with a 3.12+ interpreter: rm -rf $VENV && $UV_BIN venv --python 3.12 $VENV"
  fi
  step "Python $pyver in $VENV"; ok
  step "install the lemoncello wheel"
  "$UV_BIN" pip install --python "$VENV/bin/python" --upgrade "$wheel" \
    || die "wheel install failed (requires Python >=3.12): $wheel"
  ok
}

# ---------------------------------------------------------------- configuration
write_env_file() {
  if [ -f "$ENV_FILE" ]; then
    step "config $ENV_FILE"; ok; log "existing config kept (idempotent)"; return
  fi
  step "config $ENV_FILE"
  local dir secret
  dir="$(dirname "$ENV_FILE")"; mkdir -p "$dir"
  secret="$(openssl rand -hex 32 2>/dev/null || python3 -c 'import secrets; print(secrets.token_hex(32))')"
  cat >"$ENV_FILE" <<EOF
# Lemoncello configuration — single source, read by the systemd units
# (EnvironmentFile=) and by the lemoncello CLI. Edit then:
#   systemctl restart lemoncello-api lemoncello-worker
DATABASE_URL=postgresql+psycopg://lemoncello:lemoncello@localhost:5432/lemoncello
REDIS_URL=redis://localhost:6379/0
DATA_DIR=$DATA_DIR
BASE_URL=$BASE_URL
FRONTEND_URL=$BASE_URL
JWT_SECRET=$secret
# OIDC single sign-on (optional; leave unset to disable — local accounts only)
# OIDC_ISSUER=
# OIDC_CLIENT_ID=
# OIDC_CLIENT_SECRET=
# OIDC_REDIRECT_URI=   (defaults to {BASE_URL}/auth/oidc/callback)
# ALLOW_LOCAL_REGISTRATION=true
MSCORE_PATH=$MSCORE_PATH
# Soundfont for the notation player (download e.g. General User GS — not shipped):
# SOUNDFONTS_DIR=/opt/lemoncello/soundfonts
EOF
  chmod 600 "$ENV_FILE"
  ok
}

# ---------------------------------------------------------------- data + database
setup_data_dir() {
  step "data dir $DATA_DIR"
  mkdir -p "$DATA_DIR"
  chown "$APP_USER:$APP_USER" "$DATA_DIR"
  ok
}

setup_database() {
  step "database role + database"
  local db_user db_name db_pass
  db_user=lemoncello; db_name=lemoncello; db_pass=lemoncello
  if [ -f "$ENV_FILE" ]; then
    db_pass="$(grep -E '^DATABASE_URL=' "$ENV_FILE" | tail -1 | sed -E 's#.*:([^:@/]+)@.*#\1#')"
  fi
  sudo -u postgres psql -v ON_ERROR_STOP=0 <<SQL
DO \$\$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '$db_user') THEN
    CREATE ROLE $db_user LOGIN PASSWORD '$db_pass';
  END IF;
END \$\$;
SELECT 'CREATE DATABASE $db_name OWNER $db_user'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '$db_name')\gexec
SQL
  ok
}

# ---------------------------------------------------------------- systemd
install_services() {
  step "systemd units"
  for unit in lemoncello-api lemoncello-worker; do
    if [ ! -f "/etc/systemd/system/$unit.service" ] \
       || ! cmp -s "$SCRIPT_DIR/$unit.service" "/etc/systemd/system/$unit.service"; then
      install -m 644 "$SCRIPT_DIR/$unit.service" "/etc/systemd/system/$unit.service"
    fi
  done
  systemctl daemon-reload
  systemctl enable lemoncello-api lemoncello-worker >/dev/null
  ok
}

load_env() {
  set -a; . "$ENV_FILE"; set +a
}

wait_health() {
  step "waiting for a green /health on 127.0.0.1:$API_PORT"
  local i
  for i in $(seq 1 30); do
    if curl -fsS --max-time 3 "http://127.0.0.1:$API_PORT/health" 2>/dev/null; then
      printf '\n'; ok; return 0
    fi
    sleep 2
  done
  printf '\n'
  die "/health did not answer within 60s — run: journalctl -u lemoncello-api -n 50 ; $VENV/bin/lemoncello doctor"
}

# ---------------------------------------------------------------- main
main() {
  log "Lemoncello install (channel 1: manual) — env file: $ENV_FILE, data: $DATA_DIR, version: $VERSION"
  install_packages
  install_mscore
  install_user
  install_uv
  setup_data_dir
  write_env_file
  setup_database
  install_venv

  load_env
  step "apply migrations (lemoncello migrate)"
  "$VENV/bin/lemoncello" migrate || die "migrations failed — inspect DATABASE_URL in $ENV_FILE"
  ok

  install_services

  if [ "$UPGRADE" -eq 1 ]; then
    step "restart services (upgrade)"
    systemctl restart lemoncello-api lemoncello-worker
    ok
  else
    step "start services"
    systemctl restart lemoncello-api lemoncello-worker
    ok
  fi

  wait_health
  log "$VENV/bin/lemoncello doctor:"
  "$VENV/bin/lemoncello" doctor || true
  log "installation complete. Next: set BASE_URL/OIDC in $ENV_FILE, put your reverse proxy in front (HTTPS recommended, required for OIDC), see docs/install-manual.md"
}

# --upgrade: backup -> new code -> migrate -> restart (handled inside main flow:
# the wheel install above already replaced the code, migrations ran, then restart).
if [ "$UPGRADE" -eq 1 ] && [ -f "$ENV_FILE" ]; then
  step "database backup before upgrade"
  BACKUP_DIR="${DATA_DIR}/backups"
  mkdir -p "$BACKUP_DIR" && chown "$APP_USER:$APP_USER" "$BACKUP_DIR"
  sudo -u postgres pg_dump lemoncello >"$BACKUP_DIR/lemoncello-$(date +%Y%m%d-%H%M%S).sql" \
    || die "pg_dump backup failed — aborting upgrade"
  ok
fi

main
