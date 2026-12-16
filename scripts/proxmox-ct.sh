#!/usr/bin/env bash
# Lemoncello — Proxmox VE channel (M9, channel 2 of the publication plan).
#
# A THIN WRAPPER over channel 1 (scripts/install.sh): this script only creates the
# LXC container (Debian 13 template by default, any Debian 12+ as fallback, /data
# bind mount), then calls install.sh in unattended mode inside the CT. Any
# installation logic duplicated here would be a design bug — everything else lives
# in install.sh / the `lemoncello` CLI.
#
# Run ON THE PROXMOX VE HOST, as root:
#
#   scripts/proxmox-ct.sh --vmid 9100 [--hostname lemoncello]
#       [--template /var/lib/vz/template/cache/debian-13-standard_*.tar.zst]
#       [--storage local-lvm] [--cores 2] [--memory 2048] [--disk 20]
#       [--data-mount /mnt/lemoncello-data] [--bridge vmbr0] [--ip dhcp]
#       [--version latest|vX.Y.Z] [--base-url http://scores.example.com]
#       [--web-port 8080] [--install-script /path/to/install.sh]
#       [--force] [--dry-run]
#
#   --force       destroy an existing CT with the same VMID first (destructive)
#   --dry-run     print every command without executing anything (safe smoke test)
#
# After the install: open http://<ct-ip>:<web-port> — the SPA is served on the LAN by
# the bundled nginx, the REST API stays on loopback inside the CT. Put your reverse
# proxy (HTTPS) in front for public access and set --base-url to the public URL.
# See docs/install-lxc.md.

set -euo pipefail

VMID=""
HOSTNAME=lemoncello
TEMPLATE=""
STORAGE=local-lvm
CORES=2
MEMORY=2048
DISK=20
DATA_MOUNT=/mnt/lemoncello-data
BRIDGE=vmbr0
IP=dhcp
VERSION=latest
BASE_URL=""
WEB_PORT=8080
INSTALL_SCRIPT=""
FORCE=0
DRY_RUN=0

REPO=Bylos/lemoncello
RAW_URL="https://raw.githubusercontent.com/${REPO}/master/scripts/install.sh"
TEMPLATE_CACHE=/var/lib/vz/template/cache

log()  { printf '[proxmox-ct] %s\n' "$*" >&2; }
step() { printf '[step] %s ... ' "$*" >&2; }
ok()   { printf 'OK\n' >&2; }
fail() { printf 'FAIL\n' >&2; printf '[proxmox-ct] ERROR: %s\n' "$*" >&2; }
die()  { fail "$*"; exit 1; }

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
  sed -n '2,25p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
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
    --data-mount)     DATA_MOUNT="$2"; shift 2;;
    --bridge)         BRIDGE="$2"; shift 2;;
    --ip)             IP="$2"; shift 2;;
    --version)        VERSION="$2"; shift 2;;
    --base-url)       BASE_URL="$2"; shift 2;;
    --web-port)       WEB_PORT="$2"; shift 2;;
    --install-script) INSTALL_SCRIPT="$2"; shift 2;;
    --force)          FORCE=1; shift;;
    --dry-run)        DRY_RUN=1; shift;;
    -h|--help)        usage 0;;
    *) die "unknown option: $1 (see --help)";;
  esac
done

[ -n "$VMID" ] || { usage 1 >&2; die "--vmid is required"; }
case "$VMID" in ''|*[!0-9]*) die "--vmid must be a number";; esac

if [ "$DRY_RUN" -eq 0 ]; then
  [ "$(id -u)" -eq 0 ] || die "run as root on the Proxmox VE host (pct needs root)"
  command -v pct >/dev/null 2>&1 || die "pct not found — this script must run on the Proxmox VE host"
fi

# ---------------------------------------------------------------- template
resolve_template() {
  if [ -n "$TEMPLATE" ]; then
    # Accept a bare filename (resolved in the cache dir) or a full/relative path.
    case "$TEMPLATE" in
      /*) ;;
      *) TEMPLATE="$TEMPLATE_CACHE/$TEMPLATE";;
    esac
    [ -f "$TEMPLATE" ] || die "OS template not found: $TEMPLATE (upload a Debian 12+ template first: pveam update && pveam available)"
    printf '%s' "$TEMPLATE"; return
  fi
  # Default: Debian 13 (trixie) — the reference distribution for this channel (longest
  # support window for a new project); fall back to any Debian 12+ template in the cache.
  local t
  t="$(ls -1 "$TEMPLATE_CACHE"/debian-13-standard_*.tar.zst 2>/dev/null | sort -V | tail -1 || true)"
  if [ -z "$t" ]; then
    t="$(ls -1 "$TEMPLATE_CACHE"/debian-1[2-9]-standard_*.tar.zst 2>/dev/null | sort -V | tail -1 || true)"
  fi
  if [ -z "$t" ]; then
    # A dry run has no Proxmox host behind it: a placeholder keeps the smoke test green.
    [ "$DRY_RUN" -eq 1 ] && { printf '%s' "$TEMPLATE_CACHE/debian-13-standard_PLACEHOLDER.tar.zst"; return; }
    die "no Debian 13/12+ template in $TEMPLATE_CACHE — download one first: pveam update && pveam download local debian-13-standard"
  fi
  printf '%s' "$t"
}

ct_exists() { [ "$DRY_RUN" -eq 1 ] && return 1; pct status "$VMID" >/dev/null 2>&1; }

wait_for_ip() {
  local ip i
  step "waiting for the CT to get an IP on $BRIDGE"
  for i in $(seq 1 30); do
    ip="$(pct exec "$VMID" -- hostname -I 2>/dev/null | tr ' ' '\n' | grep -E '^[0-9]+\.' | head -1 || true)"
    if [ -n "$ip" ]; then printf '\n'; ok; printf '%s' "$ip"; return; fi
    sleep 2
  done
  printf '\n'
  die "the CT got no IP within 60s — check the bridge $BRIDGE / DHCP (pct exec $VMID -- ip addr)"
}

main() {
  local template ip
  template="$(resolve_template)"
  log "Lemoncello Proxmox channel — CT $VMID ($HOSTNAME), template $(basename "$template"), storage $STORAGE, /data <- $DATA_MOUNT"

  if ct_exists; then
    if [ "$FORCE" -eq 1 ]; then
      step "destroying existing CT $VMID (--force)"
      run pct stop "$VMID" || true
      run pct destroy "$VMID" --purge
      ok
    else
      log "CT $VMID already exists — skipping creation, re-running install.sh inside it (idempotent)"
      run pct start "$VMID" 2>/dev/null || true   # no-op when already running
    fi
  else
    step "creating CT $VMID ($CORES vCPU / $MEMORY MB / ${DISK} GB, /data bind-mounted from $DATA_MOUNT)"
    [ "$DRY_RUN" -eq 0 ] && mkdir -p "$DATA_MOUNT"
    # No nesting=1: the app runs natively in the LXC, Docker nesting stays off by design.
    run pct create "$VMID" "$template" \
      --hostname "$HOSTNAME" \
      --cores "$CORES" --memory "$MEMORY" \
      --rootfs "$STORAGE:$DISK" \
      --mp0 "$DATA_MOUNT,mp=/data" \
      --net0 "name=eth0,bridge=$BRIDGE,ip=$IP" \
      --onboot 1 --start 1
    ok
  fi

  if [ "$DRY_RUN" -eq 0 ]; then
    ip="$(wait_for_ip)"
  else
    ip=192.0.2.10
  fi

  # Default BASE_URL: the SPA served by the bundled nginx on the CT's LAN IP.
  if [ -z "$BASE_URL" ]; then BASE_URL="http://$ip:$WEB_PORT"; fi
  log "BASE_URL=$BASE_URL — set --base-url to the public URL when you put a reverse proxy in front (HTTPS required for OIDC)"

  step "running install.sh unattended inside CT $VMID (version: $VERSION)"
  if [ -n "$INSTALL_SCRIPT" ]; then
    [ -f "$INSTALL_SCRIPT" ] || die "install script not found: $INSTALL_SCRIPT"
    run pct push "$VMID" "$INSTALL_SCRIPT" /tmp/install.sh
    run pct exec "$VMID" -- bash /tmp/install.sh --version "$VERSION" --base-url "$BASE_URL" --web-port "$WEB_PORT" --data-dir /data
  else
    run pct exec "$VMID" -- bash -c "curl -fsSL '$RAW_URL' -o /tmp/install.sh && bash /tmp/install.sh --version '$VERSION' --base-url '$BASE_URL' --web-port '$WEB_PORT' --data-dir /data"
  fi
  ok

  log "done. Web UI: http://$ip:$WEB_PORT (LAN, plain HTTP) — first local account becomes admin."
  log "upgrade later: pct exec $VMID -- bash /tmp/install.sh --upgrade   |   re-run this script (idempotent) — see docs/install-lxc.md"
}

main
