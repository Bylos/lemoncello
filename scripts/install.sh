#!/usr/bin/env bash
# Lemoncello — manual installation channel (M6), channel 1 of the publication plan.
#
# Non-interactive, idempotent, flag-driven. Re-running it is a no-op.
#
#   scripts/install.sh [--env-file /etc/lemoncello.env] [--data-dir /data]
#                      [--version latest|vX.Y.Z] [--wheel /path/to/lemoncello.whl]
#                      [--frontend-dist /path/to/frontend-dist.tgz] [--web-port 8080]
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

# A minimal LXC often ships LANG=C in /etc/default/locale (POSIX), and on Debian 13
# postgresql-common takes the SYSTEM locale from that file, not the environment:
# the cluster is then initdb'd as SQL_ASCII. psycopg returns text as raw bytes and
# SQLAlchemy crashes ("cannot use a string pattern on a bytes-like object" in
# _get_server_version_info). Pin C.UTF-8 persistently before apt installs
# PostgreSQL (C.UTF-8 is built into glibc, no locales package needed).
localectl set-locale LANG=C.UTF-8 2>/dev/null || printf 'LANG=C.UTF-8\n' > /etc/default/locale
export LC_ALL=C.UTF-8

# Some LXC templates give root a restrictive umask (077): the venv would then be
# created 0700 and the systemd units (User=lemoncello) fail with status=203/EXEC
# "Permission denied". Normalize the umask for everything this script creates.
umask 022

# uv's standalone Python (needed when the distro Python is < 3.14, e.g. 3.11 on
# Debian 12) defaults to $HOME/.local/share/uv — i.e. /root, mode 0700. The venv's
# bin/python then symlinks into /root and the systemd units (User=lemoncello)
# fail with status=203/EXEC "Permission denied" (root can still run the CLI,
# which is why 'lemoncello doctor' works as root). Keep uv's Python under /opt.
UV_PYTHON_INSTALL_DIR=/opt/lemoncello/python
export UV_PYTHON_INSTALL_DIR

ENV_FILE=/etc/lemoncello.env
DATA_DIR=/data
VERSION=latest
WHEEL=""
FRONTEND_DIST=""
WEB_PORT=8080
BASE_URL=http://localhost:8080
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
    --frontend-dist) FRONTEND_DIST="$2"; shift 2;;
    --web-port) WEB_PORT="$2"; shift 2;;
    --base-url) BASE_URL="$2"; shift 2;;
    --upgrade)  UPGRADE=1; shift;;
    -h|--help)  usage 0;;
    *) die "unknown option: $1 (see --help)";;
  esac
done

[ "$(id -u)" -eq 0 ] || die "run as root (sudo scripts/install.sh ...)"

# Never prompt during package installation. NEEDRESTART_MODE=a additionally silences
# needrestart's "which services to restart?" prompt on Ubuntu.
export DEBIAN_FRONTEND=noninteractive
export NEEDRESTART_MODE=a

# apt wrapper: Ubuntu cloud images run unattended-upgrades at boot and hold the
# dpkg/apt locks — a bare `apt-get -qq` then blocks forever with no output. Wait
# for the locks (bounded to 10 min), then run apt-get.
apt_lock_free() {
  flock -n /var/lib/dpkg/lock-frontend -c true 2>/dev/null &&
    flock -n /var/lib/apt/lists/lock -c true 2>/dev/null
}
aptw() {
  local waited=0
  until apt_lock_free; do
    waited=$((waited + 10))
    [ "$waited" -ge 600 ] && die "apt/dpkg lock still held after 600s (unattended-upgrades still running?)"
    [ "$waited" -eq 10 ] && log "apt/dpkg lock busy (unattended-upgrades at boot?) — waiting up to 600s"
    sleep 10
  done
  apt-get "$@"
}

# ---------------------------------------------------------------- system packages
install_packages() {
  step "system packages (PostgreSQL, Redis, xvfb, fonts, poppler, libmagic)"
  aptw update -qq
  # postgresql-16 when the distro ships it (Ubuntu 24.04), else the distro default
  # (Debian 12 ships 15) — Lemoncello works on PostgreSQL 15+.
  aptw install -y -qq postgresql-16 >/dev/null 2>&1 || aptw install -y -qq postgresql
  # contrib modules: the M1 migration needs the citext extension. Debian bundles contrib
  # in the server package; Ubuntu splits it into postgresql-contrib-<ver> — without it
  # `lemoncello migrate` fails and the install aborts before the systemd units.
  aptw install -y -qq postgresql-contrib-16 >/dev/null 2>&1 || aptw install -y -qq postgresql-contrib
  # No -q/-qq here: keep apt's single global progress bar (all packages + deps of this
  # command) so a slow download is visibly progressing instead of looking like a hang.
  aptw install -y redis-server xvfb fontconfig libgl1 libfontconfig1 \
    libopengl0 libegl1 libnss3 libatomic1 libxkbcommon0 libdbus-1-3 \
    poppler-utils curl ca-certificates \
    python3 python3-venv python3-pip
  # libmagic: package renamed libmagic1t64 on Ubuntu 24.04+ / Debian 13
  aptw install -y -qq libmagic1t64 >/dev/null 2>&1 || aptw install -y -qq libmagic1
  # ALSA: MuseScore 4 needs libasound even headless (renamed libasound2t64 on t64 distros)
  aptw install -y -qq libasound2t64 >/dev/null 2>&1 || aptw install -y -qq libasound2
  # FUSE for the AppImage (renamed libfuse2t64 on t64 distros)
  aptw install -y -qq libfuse2t64 >/dev/null 2>&1 || aptw install -y -qq libfuse2
  # AppImage runtime libs (used when it runs --appimage-extract-and-run, i.e. without
  # FUSE in an unprivileged LXC): glib + pipewire; t64 renames on newer distros
  aptw install -y -qq libglib2.0-0t64 >/dev/null 2>&1 || aptw install -y -qq libglib2.0-0
  aptw install -y -qq libpipewire-0.3-0t64 >/dev/null 2>&1 || aptw install -y -qq libpipewire-0.3-0
  systemctl enable --now postgresql redis-server >/dev/null 2>&1 || true
  ok
}

# ---------------------------------------------------------------- engraving fonts
# There is no fonts-leland package in Debian/Ubuntu repos (verified on 12/13,
# 24.04/26.04) and the MuseScore AppImage does not expose Leland as loose files
# (it embeds it in its binary resources, invisible to fontconfig). The official
# source is the MuseScore repo itself (OFL license), pinned to MSCORE_VERSION.
install_fonts() {
  if command -v fc-list >/dev/null 2>&1 && fc-list 2>/dev/null | grep -qiE "leland|bravura"; then
    step "engraving fonts (already present in fontconfig)"; ok; return
  fi
  step "engraving fonts Leland (OFL, musescore/MuseScore v$MSCORE_VERSION)"
  local dir="/usr/share/fonts/opentype/leland"
  local base="https://raw.githubusercontent.com/musescore/MuseScore/v${MSCORE_VERSION}/fonts/leland"
  local f
  mkdir -p "$dir"
  for f in Leland.otf LelandText.otf; do
    curl -fL --retry 3 -o "$dir/$f" "$base/$f" \
      || { log "font $f download failed — MuseScore's embedded fonts still render conversions; doctor will warn"; rm -f "$dir/$f"; }
  done
  fc-cache -f >/dev/null 2>&1 || true
  ok
}

# ---------------------------------------------------------------- soundfont
# Soundfonts are deployment assets, not shipped in the wheel: download GeneralUser GS
# from its official repository at install time (License v2.0: free of charge, free to
# use in software projects). Without it the player renders scores but stays silent.
install_soundfont() {
  local dir="$APP_HOME/soundfonts"
  local url="https://raw.githubusercontent.com/mrbumpy409/GeneralUser-GS/main/GeneralUser-GS.sf2"
  if [ -f "$dir/GeneralUser-GS.sf2" ]; then
    step "soundfont $dir/GeneralUser-GS.sf2"; ok
  else
    step "soundfont GeneralUser GS (official repo, ~31 MB)"
    mkdir -p "$dir"
    if curl -fL --retry 3 -o "$dir/GeneralUser-GS.sf2" "$url" \
       && [ "$(head -c4 "$dir/GeneralUser-GS.sf2")" = "RIFF" ]; then
      chmod 644 "$dir/GeneralUser-GS.sf2"
      ok
    else
      rm -f "$dir/GeneralUser-GS.sf2"
      log "soundfont download failed or invalid — playback stays silent; set SOUNDFONTS_DIR in $ENV_FILE manually"
    fi
  fi
  # Point the env file at the soundfonts directory. Never overwrite an existing
  # SOUNDFONTS_DIR: on re-runs the user may have customized it (or the file was set
  # by hand) — the install must stay idempotent and non-destructive.
  if [ -f "$dir/GeneralUser-GS.sf2" ] && ! grep -q "^SOUNDFONTS_DIR=" "$ENV_FILE" 2>/dev/null; then
    printf 'SOUNDFONTS_DIR=%s\n' "$dir" >>"$ENV_FILE"
  fi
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
release_tag() {
  local tag
  if [ "$VERSION" = latest ]; then
    tag="$(curl -fsSL "https://api.github.com/repos/${REPO}/releases/latest" \
      | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])')" \
      || die "no published release found on github.com/${REPO} (releases/latest) — either push a v* tag (see docs/dev/release.md) or build the wheel locally ('uv build' on a dev machine) and pass --wheel /path/to/lemoncello-*.whl"
  else
    tag="$VERSION"; case "$tag" in v*) ;; *) tag="v$tag";; esac
  fi
  printf '%s' "$tag"
}

resolve_wheel() {
  if [ -n "$WHEEL" ]; then
    [ -f "$WHEEL" ] || die "wheel not found: $WHEEL"
    printf '%s' "$WHEEL"; return
  fi
  local tag asset
  tag="$(release_tag)"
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

# The SPA (frontend-dist.tgz, built by the release workflow) is served by nginx on
# the LAN port; the REST API itself stays on 127.0.0.1 behind it. Releases without a
# .tgz asset (before this feature) install the API only: return 1, caller warns.
resolve_frontend_dist() {
  if [ -n "$FRONTEND_DIST" ]; then
    [ -f "$FRONTEND_DIST" ] || die "frontend dist not found: $FRONTEND_DIST"
    printf '%s' "$FRONTEND_DIST"; return
  fi
  local tag asset
  tag="$(release_tag)"
  asset="$(curl -fsSL "https://api.github.com/repos/${REPO}/releases/tags/${tag}" \
    | python3 -c 'import json,sys; assets=[a["browser_download_url"] for a in json.load(sys.stdin)["assets"] if a["name"].endswith(".tgz")]; print(assets[0] if assets else "")')" \
    || die "cannot list assets of release ${tag} of ${REPO}"
  [ -n "$asset" ] || return 1
  local dest="/tmp/$(basename "$asset")"
  step "download frontend dist from release $tag"
  curl -fL --retry 3 -o "$dest" "$asset" || die "frontend dist download failed: $asset"
  ok
  printf '%s' "$dest"
}

UV_BIN=/usr/local/bin/uv

install_uv() {
  if [ -x "$UV_BIN" ]; then
    step "uv at $UV_BIN"; ok; return
  fi
  step "uv (provisions the standalone Python 3.14 for the venv)"
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh \
    || die "uv install failed — install uv manually (https://docs.astral.sh/uv/) and re-run"
  ok
}

install_venv() {
  local wheel; wheel="$(resolve_wheel)"
  # Recreate the venv when its python resolves outside UV_PYTHON_INSTALL_DIR:
  # venvs created before that variable was set symlink into /root/.local/share/uv
  # and cannot be executed by the service user (203/EXEC).
  if [ -d "$VENV" ] && { [ -e "$VENV/bin/python" ] || [ -L "$VENV/bin/python" ]; }; then
    case "$(readlink -f "$VENV/bin/python")" in
      "$UV_PYTHON_INSTALL_DIR"/*) ;;
      *) log "recreating $VENV (python points outside $UV_PYTHON_INSTALL_DIR)"
         rm -rf "$VENV" ;;
    esac
  fi
  if [ ! -d "$VENV" ]; then
    step "Python 3.14 venv at $VENV (uv standalone build; the distro Python may be older, e.g. 3.11 on Debian 12)"
    "$UV_BIN" venv --python 3.14 "$VENV" \
      || die "uv venv --python 3.14 failed — the wheel requires Python >= 3.14 (pyproject requires-python)"
    ok
  else
    step "Python venv at $VENV"; ok
  fi
  # Guard: the app requires Python >= 3.14 (pyproject requires-python). Refuse the
  # install with an actionable message rather than failing later at wheel install.
  local pyver
  pyver="$("$VENV/bin/python" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')" \
    || die "cannot execute $VENV/bin/python — recreate the venv: rm -rf $VENV and re-run"
  if [ "$(printf '%s\n' 3.14 "$pyver" | sort -V | head -1)" != "3.14" ]; then
    die "Python $pyver in $VENV is below the required 3.14 — recreate the venv with a 3.14+ interpreter: rm -rf $VENV && $UV_BIN venv --python 3.14 $VENV"
  fi
  step "Python $pyver in $VENV"; ok
  step "install the lemoncello wheel"
  "$UV_BIN" pip install --python "$VENV/bin/python" --upgrade "$wheel" \
    || die "wheel install failed (requires Python >=3.14): $wheel"
  ok
  # The systemd units run as $APP_USER and must traverse $APP_HOME and execute
  # the venv. Fix permissions explicitly so a re-run also repairs a venv created
  # earlier with a restrictive umask (0700 -> 203/EXEC). The venv holds no
  # secrets (the env file is chmod 600), world-readable is fine.
  chmod 755 "$APP_HOME"
  chmod -R a+rX "$VENV"
  # errexit-safe: with `set -e`, a bare `[ -d ... ] && chmod ...` as the last line of
  # the function makes install_venv return 1 when the dir is absent (Ubuntu 24.04 ships
  # Python 3.14, so uv never downloads a standalone build into UV_PYTHON_INSTALL_DIR)
  # and the script dies silently right after the wheel install.
  if [ -d "$UV_PYTHON_INSTALL_DIR" ]; then chmod -R a+rX "$UV_PYTHON_INSTALL_DIR"; fi
}

# ---------------------------------------------------------------- configuration
write_env_file() {
  if [ -f "$ENV_FILE" ]; then
    step "config $ENV_FILE"; ok; log "existing config kept (idempotent)"
  else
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
# Public origin as seen from the user's browser — used to build the OIDC redirect
# URI ({BASE_URL}/auth/oidc/callback, to register exactly at the IdP). Set it to the
# LAN address (http://<lan-ip>:8080) or your public HTTPS domain behind the reverse
# proxy. The API itself stays on 127.0.0.1:8000, never browser-reachable.
BASE_URL=$BASE_URL
FRONTEND_URL=$BASE_URL
JWT_SECRET=$secret
# OIDC single sign-on (optional — SSO is disabled when OIDC_ISSUER/CLIENT_ID/CLIENT_SECRET
# are unset; the app is an OIDC client only, no IdP is embedded)
# OIDC_HOST=https://auth.example.com
# OIDC_ISSUER=https://auth.example.com/application/o/lemoncello/
# OIDC_CLIENT_ID=
# OIDC_CLIENT_SECRET=
# OIDC_REDIRECT_URI=   (defaults to {BASE_URL}/auth/oidc/callback)
# OIDC_NAME=SSO   (display name on the login page: "Sign in with <OIDC_NAME>" button
# plus a "Back to <OIDC_NAME>" link pointing at OIDC_HOST)
# HIDE_LOCAL_LOGIN=false   (true = login page shows only the SSO button; OIDC only.
# Self-registration is bootstrap-only: the first local account on an empty server
# becomes the admin, then accounts are created by an admin)
MSCORE_PATH=$MSCORE_PATH
# Soundfont for the notation player (download e.g. General User GS — not shipped):
# SOUNDFONTS_DIR=/opt/lemoncello/soundfonts
EOF
  ok
  fi
  # The app reads this file itself as $APP_USER (config.py /etc/lemoncello.env
  # fallback) and systemd reads it as root (EnvironmentFile=): root:APP_USER 0640
  # lets both read it without exposing the secrets to other users. Enforced on
  # every run so a re-run also repairs a 0600 root:root file.
  chown "root:$APP_USER" "$ENV_FILE"
  chmod 640 "$ENV_FILE"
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
  local db_user db_name db_pass enc
  # A SQL_ASCII cluster (initdb with a POSIX locale) makes psycopg return bytes
  # for text and the app crashes at startup. On a fresh install (no lemoncello
  # database yet — only the default databases exist) recreate the cluster as
  # UTF-8 automatically; otherwise refuse with an actionable message.
  enc="$(runuser -u postgres -- psql -tAc 'SHOW server_encoding' 2>/dev/null || true)"
  if [ "$enc" = "SQL_ASCII" ]; then
    local pgver
    pgver="$(ls /etc/postgresql 2>/dev/null | head -1)"
    if runuser -u postgres -- psql -tAc "SELECT 1 FROM pg_database WHERE datname='lemoncello'" 2>/dev/null | grep -q 1; then
      die "the PostgreSQL cluster is SQL_ASCII and already holds a lemoncello database — recreate it manually as UTF-8: pg_dump the lemoncello DB first, then: pg_dropcluster ${pgver:-17} main --stop && LC_ALL=C.UTF-8 pg_createcluster ${pgver:-17} main --locale=C.UTF-8 --encoding=UTF8 && systemctl start postgresql && re-run install.sh"
    fi
    log "cluster is SQL_ASCII — recreating it as UTF-8 (fresh install, no lemoncello database)"
    pg_dropcluster "$pgver" main --stop
    LC_ALL=C.UTF-8 pg_createcluster "$pgver" main --locale=C.UTF-8 --encoding=UTF8
    systemctl start postgresql
  fi
  db_user=lemoncello; db_name=lemoncello; db_pass=lemoncello
  if [ -f "$ENV_FILE" ]; then
    db_pass="$(grep -E '^DATABASE_URL=' "$ENV_FILE" | tail -1 | sed -E 's#.*:([^:@/]+)@.*#\1#')"
  fi
  runuser -u postgres -- psql -v ON_ERROR_STOP=0 <<SQL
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

# ---------------------------------------------------------------- frontend (SPA)
FRONTEND_DIR=$APP_HOME/frontend
NGINX_SITE=/etc/nginx/sites-available/lemoncello

install_frontend() {
  local dist
  if ! dist="$(resolve_frontend_dist)"; then
    log "no frontend-dist asset on this release — API only; serve the SPA separately (docs/install-manual.md)"
    return 0
  fi
  step "nginx + SPA on :$WEB_PORT (API stays on 127.0.0.1:$API_PORT)"
  printf '\n' >&2  # nginx logs append right after the step line — force a newline
  aptw install -y -qq nginx >/dev/null 2>&1 || die "apt install nginx failed"
  mkdir -p "$FRONTEND_DIR"
  tar -xzf "$dist" -C "$FRONTEND_DIR"
  cat >"$NGINX_SITE" <<EOF
# A browser navigation sends Accept: text/html; XHR/fetch from the SPA does not.
# SPA routes collide with API prefixes (/libraries/:id, /scores/:id/play|pdf are
# both SPA routes and API paths), so navigations must get the SPA shell, never the API.
map \$http_accept \$is_navigation {
    default        0;
    "~*text/html"  1;
}
server {
    listen $WEB_PORT default_server;
    server_name _;
    root $FRONTEND_DIR;
    index index.html;
    # Vite build assets: explicit MIME types — the stock mime.types has no 'mjs'
    # entry, and browsers reject module scripts (pdf.worker.mjs, the alphaTab
    # worker) unless served with a JavaScript MIME type. Content-hashed file
    # names allow long caching.
    location /assets/ {
        types {
            text/javascript            js mjs;
            text/css                   css;
            image/png                  png;
            image/jpeg                 jpg jpeg;
            image/svg+xml              svg;
            image/webp                 webp;
            image/gif                  gif;
            image/x-icon               ico;
            font/woff                  woff;
            font/woff2                 woff2;
            font/otf                   otf;
            application/wasm           wasm;
            application/json           json;
            application/manifest+json  webmanifest;
        }
        add_header Cache-Control "public, max-age=31536000, immutable";
        try_files \$uri =404;
    }
    # M11 PWA: the service worker and the manifest must always be revalidated —
    # the browser's update check relies on a fresh sw.js (its own HTTP cache is
    # bypassed for at most 24 h otherwise). workbox-*.js is hash-named, so the
    # default caching of `location /` is fine for it.
    location = /sw.js {
        add_header Cache-Control "no-cache";
        try_files \$uri =404;
    }
    location = /manifest.webmanifest {
        types { application/manifest+json webmanifest; }
        add_header Cache-Control "no-cache";
        try_files \$uri =404;
    }
    # SPA: non-file paths fall back to index.html
    location / { try_files \$uri /index.html; }
    # REST API on the same origin (the SPA uses relative fetch paths).
    # Regex locations are matched in order, first match wins: /auth/oidc/* comes
    # first because the SSO login/callback are full-page browser NAVIGATIONS to
    # the API (the <a href="/auth/oidc/login"> link) — they must never get the
    # SPA shell, even with Accept: text/html.
    location ~ ^/auth/oidc/ {
        proxy_pass http://127.0.0.1:$API_PORT;
        proxy_set_header Host \$host;
        client_max_body_size 100m;
    }
    # Regex locations win over the prefix location above, so a refresh on
    # /libraries/:id or /scores/:id/play would hit the API and return a blank
    # 401/404 page — send navigations to the SPA shell instead (same rule as the
    # Vite dev proxy).
    location ~ ^/(admin|auth|libraries|scores|soundfonts?|health|docs|openapi.json|redoc) {
        if (\$is_navigation) {
            rewrite ^ /index.html last;
        }
        proxy_pass http://127.0.0.1:$API_PORT;
        proxy_set_header Host \$host;
        client_max_body_size 100m;
    }
}
EOF
  ln -sf "$NGINX_SITE" /etc/nginx/sites-enabled/lemoncello
  rm -f /etc/nginx/sites-enabled/default
  nginx -t >/dev/null || die "generated nginx config is invalid"
  systemctl enable nginx >/dev/null 2>&1
  systemctl restart nginx
  ok
}

# ---------------------------------------------------------------- systemd
install_services() {
  step "systemd units"
  # The units are embedded as heredocs so the installer stays a single
  # self-contained file: the documented usage downloads only install.sh
  # (curl -o /tmp/install.sh .../scripts/install.sh && bash /tmp/install.sh),
  # so $SCRIPT_DIR holds no .service files in that flow.
  local tmp unit
  tmp="$(mktemp)"
  for unit in lemoncello-api lemoncello-worker; do
    case "$unit" in
      lemoncello-api)
        cat >"$tmp" <<'EOF'
[Unit]
Description=Lemoncello API (FastAPI, plain HTTP on a local port)
Documentation=https://github.com/Bylos/lemoncello
After=network.target postgresql.service redis-server.service
Wants=postgresql.service redis-server.service

[Service]
Type=simple
User=lemoncello
Group=lemoncello
WorkingDirectory=/opt/lemoncello
EnvironmentFile=/etc/lemoncello.env
ExecStart=/opt/lemoncello/venv/bin/lemoncello serve --host 127.0.0.1 --port 8000
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
        ;;
      lemoncello-worker)
        cat >"$tmp" <<'EOF'
[Unit]
Description=Lemoncello conversion worker (Celery: MuseScore headless subprocess)
Documentation=https://github.com/Bylos/lemoncello
After=network.target postgresql.service redis-server.service
Wants=postgresql.service redis-server.service

[Service]
Type=simple
User=lemoncello
Group=lemoncello
WorkingDirectory=/opt/lemoncello
EnvironmentFile=/etc/lemoncello.env
# The worker runs the MuseScore AppImage with --appimage-extract-and-run (no FUSE
# in an unprivileged LXC); the AppImage extracts to /tmp/appimage_extracted_<hash>,
# which a root run may already own — a private /tmp avoids "Failed to extract".
PrivateTmp=true
ExecStart=/opt/lemoncello/venv/bin/lemoncello worker --loglevel info --concurrency 1
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
        ;;
    esac
    if [ ! -f "/etc/systemd/system/$unit.service" ] \
       || ! cmp -s "$tmp" "/etc/systemd/system/$unit.service"; then
      install -m 644 "$tmp" "/etc/systemd/system/$unit.service"
    fi
  done
  rm -f "$tmp"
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
  install_fonts
  install_user
  install_uv
  setup_data_dir
  write_env_file
  install_soundfont
  setup_database
  install_venv

  load_env
  step "apply migrations (lemoncello migrate)"
  "$VENV/bin/lemoncello" migrate || die "migrations failed — inspect DATABASE_URL in $ENV_FILE"
  ok

  install_services
  install_frontend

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
  log "installation complete. SPA on http://<host>:$WEB_PORT (LAN), REST API on 127.0.0.1:$API_PORT only. Next: set BASE_URL/OIDC in $ENV_FILE, put your reverse proxy in front (HTTPS recommended, required for OIDC), see docs/install-manual.md"
}

# --upgrade: backup -> new code -> migrate -> restart (handled inside main flow:
# the wheel install above already replaced the code, migrations ran, then restart).
if [ "$UPGRADE" -eq 1 ] && [ -f "$ENV_FILE" ]; then
  step "database backup before upgrade"
  BACKUP_DIR="${DATA_DIR}/backups"
  mkdir -p "$BACKUP_DIR" && chown "$APP_USER:$APP_USER" "$BACKUP_DIR"
  runuser -u postgres -- pg_dump lemoncello >"$BACKUP_DIR/lemoncello-$(date +%Y%m%d-%H%M%S).sql" \
    || die "pg_dump backup failed — aborting upgrade"
  ok
fi

main
