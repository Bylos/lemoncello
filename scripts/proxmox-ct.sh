#!/usr/bin/env bash
# Lemoncello — Proxmox VE channel (M9, channel 2 of the publication plan).
#
# A THIN WRAPPER over channel 1 (scripts/install.sh), in the style of the
# community-scripts/ProxmoxVE catalog: it only creates the LXC container (Debian 13
# template, auto-downloaded via pveam when missing), then calls
# install.sh in unattended mode inside the CT. Any installation logic duplicated here
# would be a design bug — everything else lives in install.sh / the `lemoncello` CLI.
#
# Run ON THE PROXMOX VE HOST, as root — either piped directly (community-script style,
# the VMID is then picked automatically):
#
#   bash -c "$(curl -fsSL https://raw.githubusercontent.com/Bylos/lemoncello/master/scripts/proxmox-ct.sh)"
#
# or downloaded first, with a pinned VMID and options:
#
#   curl -fsSL .../scripts/proxmox-ct.sh -o /tmp/proxmox-ct.sh
#   sudo bash /tmp/proxmox-ct.sh --vmid 9100 [--hostname lemoncello]
#       [--template /var/lib/vz/template/cache/debian-13-standard_*.tar.zst]
#       [--storage local-lvm] [--cores 2] [--memory 2048] [--disk 8]
#       [--bridge vmbr0] [--ip dhcp]
#       [--version latest|vX.Y.Z] [--base-url http://scores.example.com]
#       [--web-port 8080] [--install-script /path/to/install.sh]
#       [--force] [--quiet] [--dry-run]
#
#   --template    use THIS OS template (the only way to install from another template);
#                 otherwise the Debian 13 template is used, downloaded via pveam if absent
#   --force       destroy an existing CT with the same VMID first (destructive)
#   --quiet       errors only (community-script silent mode)
#   --dry-run     print every command without executing anything (safe smoke test)
#
# After the install: open http://<ct-ip>:<web-port> — the SPA is served on the LAN by
# the bundled nginx, the REST API stays on loopback inside the CT. Put your reverse
# proxy (HTTPS) in front for public access and pass --base-url. See docs/install-lxc.md.

set -euo pipefail

VMID=""
HOSTNAME=lemoncello
TEMPLATE=""
STORAGE=local-lvm
CORES=2
MEMORY=2048
DISK=8
BRIDGE=vmbr0
IP=dhcp
VERSION=latest
BASE_URL=""
WEB_PORT=8080
INSTALL_SCRIPT=""
FORCE=0
QUIET=0
DRY_RUN=0

REPO=Bylos/lemoncello
RAW_URL="https://raw.githubusercontent.com/${REPO}/master/scripts/install.sh"
TEMPLATE_CACHE=/var/lib/vz/template/cache
DEFAULT_TEMPLATE=debian-13-standard

# ---------------------------------------------------------------- presentation
# Community-script style: ASCII header + colored [INFO]/[OK]/[WARN]/[ERROR] lines.
if [ -t 2 ] && [ -z "${NO_COLOR:-}" ]; then
  RED=$'\033[0;31m'; GREEN=$'\033[0;32m'; YELLOW=$'\033[1;33m'; BLUE=$'\033[0;34m'; BOLD=$'\033[1m'; NC=$'\033[0m'
else
  RED=''; GREEN=''; YELLOW=''; BLUE=''; BOLD=''; NC=''
fi

header() {
  [ "$QUIET" -eq 1 ] && return 0
  printf '%s%s\n' "$YELLOW$BOLD" >&2
  cat >&2 <<'EOF'
   __                                     _ _       
  / /  ___ _ __ ___   ___  _ __   ___ ___| | | ___  
 / /  / _ \ '_ ` _ \ / _ \| '_ \ / __/ _ \ | |/ _ \ 
/ /__|  __/ | | | | | (_) | | | | (_|  __/ | | (_) |
\____/\___|_| |_| |_|\___/|_| |_|\___\___|_|_|\___/ 

  Self-hosted score library and playback server — Proxmox VE LXC installer
EOF
  printf '%s\n' "$NC" >&2
}
info() { [ "$QUIET" -eq 1 ] || printf '%s[INFO]%s %s\n' "$BLUE" "$NC" "$*" >&2; }
ok()   { [ "$QUIET" -eq 1 ] || printf '%s[ OK ]%s %s\n' "$GREEN" "$NC" "$*" >&2; }
warn() { printf '%s[WARN]%s %s\n' "$YELLOW" "$NC" "$*" >&2; }
error() { printf '%s[ERROR]%s %s\n' "$RED" "$NC" "$*" >&2; }
die()  { error "$*"; exit 1; }
step() { [ "$QUIET" -eq 1 ] || printf '%s[....]%s %s ...\n' "$BLUE" "$NC" "$*" >&2; }

# Every host/CT-mutating command goes through run(): --dry-run prints instead of
# executing, which also makes the script smoke-testable without a Proxmox host.
run() {
  if [ "$DRY_RUN" -eq 1 ]; then
    printf '[dry-run] %s\n' "$*" >&2
  else
    "$@"
  fi
}

usage() {
  sed -n '2,34p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
  exit "${1:-0}"
}

while [ $# -gt 0 ]; do
  case "$1" in
    --vmid)           VMID="$2"; shift 2;;
    --hostname)       HOSTNAME="$2"; shift 2;;
    --template)       TEMPLATE="$2"; shift 2;;
    --storage)        STORAGE="$2"; shift 2;;
    --cores)          CORES="$2"; shift 2;;
    --memory)         MEMORY="$2"; shift 2;;
    --disk)           DISK="$2"; shift 2;;
    --bridge)         BRIDGE="$2"; shift 2;;
    --ip)             IP="$2"; shift 2;;
    --version)        VERSION="$2"; shift 2;;
    --base-url)       BASE_URL="$2"; shift 2;;
    --web-port)       WEB_PORT="$2"; shift 2;;
    --install-script) INSTALL_SCRIPT="$2"; shift 2;;
    --force)          FORCE=1; shift;;
    --quiet)          QUIET=1; shift;;
    --dry-run)        DRY_RUN=1; shift;;
    -h|--help)        usage 0;;
    *) die "unknown option: $1 (see --help)";;
  esac
done

if [ "$DRY_RUN" -eq 0 ]; then
  [ "$(id -u)" -eq 0 ] || die "run as root on the Proxmox VE host (pct needs root)"
  command -v pct >/dev/null 2>&1 || die "pct not found — this script must run on the Proxmox VE host"
fi

# ---------------------------------------------------------------- VMID
vmid_taken() {  # a VMID is taken by a CT *or* a QEMU VM — pct status alone misses VMs
  pct status "$1" >/dev/null 2>&1 && return 0
  command -v qm >/dev/null 2>&1 && qm status "$1" >/dev/null 2>&1 && return 0
  return 1
}

next_free_vmid() {
  if [ "$DRY_RUN" -eq 1 ]; then printf '9100'; return; fi
  local v
  for v in $(seq 100 9999); do
    if ! vmid_taken "$v"; then printf '%s' "$v"; return; fi
  done
  die "no free VMID in 100-9999"
}

[ -n "$VMID" ] || VMID="$(next_free_vmid)"
case "$VMID" in ''|*[!0-9]*) die "--vmid must be a number";; esac
if [ "$DRY_RUN" -eq 0 ] && command -v qm >/dev/null 2>&1 && qm status "$VMID" >/dev/null 2>&1; then
  die "VMID $VMID is an existing QEMU VM — pick another (--vmid) or a free auto-detected one"
fi

# ---------------------------------------------------------------- template
# Default: Debian 13 (trixie), the reference distribution of this channel. The template
# is downloaded via pveam when absent from the local cache — the only way to use another
# template is an explicit --template.
resolve_template() {
  if [ -n "$TEMPLATE" ]; then
    case "$TEMPLATE" in
      /*) ;;
      *) TEMPLATE="$TEMPLATE_CACHE/$TEMPLATE";;
    esac
    [ -f "$TEMPLATE" ] || die "OS template not found: $TEMPLATE (the default Debian 13 template is auto-downloaded; --template is the only way to use another one)"
    printf '%s' "$TEMPLATE"; return
  fi
  local t
  t="$(ls -1 "$TEMPLATE_CACHE"/${DEFAULT_TEMPLATE}_*.tar.* 2>/dev/null | sort -V | tail -1 || true)"
  if [ -z "$t" ]; then
    if [ "$DRY_RUN" -eq 1 ]; then
      printf '%s' "$TEMPLATE_CACHE/${DEFAULT_TEMPLATE}_PLACEHOLDER.tar.zst"; return
    fi
    step "downloading the Debian 13 template (pveam download local $DEFAULT_TEMPLATE)"
    run pveam update
    run pveam download "$STORAGE" "$DEFAULT_TEMPLATE" \
      || die "pveam could not download $DEFAULT_TEMPLATE — check pveam update output / network"
    ok "template $DEFAULT_TEMPLATE downloaded"
    t="$(ls -1 "$TEMPLATE_CACHE"/${DEFAULT_TEMPLATE}_*.tar.* 2>/dev/null | sort -V | tail -1 || true)"
    [ -n "$t" ] || die "template $DEFAULT_TEMPLATE not found in $TEMPLATE_CACHE after pveam download"
  fi
  printf '%s' "$t"
}

ct_exists() { [ "$DRY_RUN" -eq 1 ] && return 1; pct status "$VMID" >/dev/null 2>&1; }
# (a QEMU VM with the same VMID is rejected above before we get here)

# Community-script convention: install a stable update helper INSIDE the CT, so an
# upgrade never depends on a leftover /tmp file — `pct exec <vmid> -- update`.
install_update_helper() {
  step "installing the update helper /usr/bin/update in CT $VMID"
  local tmp
  tmp="$(mktemp)"
  cat >"$tmp" <<'EOF'
#!/usr/bin/env bash
# Lemoncello update — installed inside the CT by proxmox-ct.sh.
# Downloads the current install.sh and runs it with --upgrade:
# pg_dump backup -> wheel update -> Alembic migrations -> restart -> green /health.
# Usage: update [--version vX.Y.Z]
set -euo pipefail
curl -fsSL "https://raw.githubusercontent.com/Bylos/lemoncello/master/scripts/install.sh" -o /tmp/install.sh
exec bash /tmp/install.sh --upgrade "$@"
EOF
  run pct push "$VMID" "$tmp" /usr/bin/update
  run pct exec "$VMID" -- chmod 755 /usr/bin/update
  rm -f "$tmp"
  ok "update helper installed (upgrade: pct exec $VMID -- update)"
}

wait_for_ip() {
  local ip i
  step "waiting for the CT to get an IP on $BRIDGE"
  for i in $(seq 1 30); do
    ip="$(pct exec "$VMID" -- hostname -I 2>/dev/null | tr ' ' '\n' | grep -E '^[0-9]+\.' | head -1 || true)"
    if [ -n "$ip" ]; then ok "CT $VMID has IP $ip"; printf '%s' "$ip"; return; fi
    sleep 2
  done
  die "the CT got no IP within 60s — check the bridge $BRIDGE / DHCP (pct exec $VMID -- ip addr)"
}

main() {
  header
  local template ip
  template="$(resolve_template)"
  info "Lemoncello Proxmox channel — CT $VMID ($HOSTNAME), template $(basename "$template"), storage $STORAGE"

  if ct_exists; then
    if [ "$FORCE" -eq 1 ]; then
      step "destroying existing CT $VMID (--force)"
      run pct stop "$VMID" || true
      run pct destroy "$VMID" --purge
      ok "CT $VMID destroyed"
    else
      warn "CT $VMID already exists — skipping creation, re-running install.sh inside it (idempotent)"
      run pct start "$VMID" 2>/dev/null || true   # no-op when already running
    fi
  else
    step "creating CT $VMID ($CORES vCPU / $MEMORY MB / ${DISK} GB)"
    # nesting=1,keyctl=1 like the usual community scripts: Debian 13's systemd 257 wants
    # a user namespace for User= services (e.g. redis-server) and refuses to start them
    # without it in an unprivileged CT (217/USER). The app itself still runs natively —
    # no Docker inside the CT.
    # No bind mount: /data is a plain directory on the CT rootfs (created by install.sh);
    # move it elsewhere via DATA_DIR in /etc/lemoncello.env if needed.
    # Tag: plain "github-script" (PVE 8 CLI rejects "name:color"; color it yellow in
    # the web UI if your PVE supports colored tags). The "community-script" tag is
    # reserved for the official catalog — added when merged into community-scripts/ProxmoxVE.
    run pct create "$VMID" "$template" \
      --hostname "$HOSTNAME" \
      --cores "$CORES" --memory "$MEMORY" \
      --rootfs "$STORAGE:$DISK" \
      --net0 "name=eth0,bridge=$BRIDGE,ip=$IP" \
      --features "nesting=1,keyctl=1" \
      --tags "github-script" \
      --onboot 1 --start 1
    ok "CT $VMID created"
  fi

  if [ "$DRY_RUN" -eq 0 ]; then
    ip="$(wait_for_ip)"
  else
    ip=192.0.2.10
  fi

  # Default BASE_URL: the SPA served by the bundled nginx on the CT's LAN IP.
  if [ -z "$BASE_URL" ]; then BASE_URL="http://$ip:$WEB_PORT"; fi
  info "BASE_URL=$BASE_URL — pass --base-url with the public URL when a reverse proxy is in front (HTTPS required for OIDC)"

  # A fresh Debian CT ships no curl, but install.sh needs it to fetch the release
  # wheel — bootstrap it first.
  step "bootstrapping curl in the fresh CT $VMID"
  run pct exec "$VMID" -- env DEBIAN_FRONTEND=noninteractive apt-get update -qq
  run pct exec "$VMID" -- env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq curl ca-certificates
  ok "curl ready in CT $VMID"

  step "running install.sh unattended inside CT $VMID (version: $VERSION)"
  if [ -n "$INSTALL_SCRIPT" ]; then
    [ -f "$INSTALL_SCRIPT" ] || die "install script not found: $INSTALL_SCRIPT"
    run pct push "$VMID" "$INSTALL_SCRIPT" /tmp/install.sh
    run pct exec "$VMID" -- bash /tmp/install.sh --version "$VERSION" --base-url "$BASE_URL" --web-port "$WEB_PORT" --data-dir /data
  else
    run pct exec "$VMID" -- bash -c "curl -fsSL '$RAW_URL' -o /tmp/install.sh && bash /tmp/install.sh --version '$VERSION' --base-url '$BASE_URL' --web-port '$WEB_PORT' --data-dir /data"
  fi
  ok "install.sh finished inside CT $VMID"

  install_update_helper

  [ "$QUIET" -eq 1 ] || {
    printf '%s%s\n' "$GREEN$BOLD" >&2
    cat >&2 <<EOF
  ── Lemoncello installed ──────────────────────────────
  Web UI : http://$ip:$WEB_PORT   (LAN, plain HTTP)
  CT     : $VMID ($HOSTNAME) — first local account becomes admin
  Data   : /data inside the CT — change DATA_DIR in /etc/lemoncello.env to store elsewhere
  Config : /etc/lemoncello.env inside the CT
  Health : pct exec $VMID -- curl -s http://127.0.0.1:8000/health
  Upgrade: pct exec $VMID -- update [--version vX.Y.Z]
  Docs   : https://github.com/Bylos/lemoncello/blob/master/docs/install-lxc.md
EOF
    printf '%s\n' "$NC" >&2
  }
}

main
