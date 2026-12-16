# Installing Lemoncello on Proxmox VE (one command)

Lemoncello runs **natively in an LXC container** on your Proxmox VE host: the community
script creates the CT (Debian 13 template by default, 12+ accepted, 2 vCPU / 2 GB RAM / 20 GB disk, `/data`
bind-mounted from the host so your score library survives container rebuilds) and then
runs the standard unattended [`install.sh`](install-manual.md) inside it. The script is
a thin wrapper — all installation logic stays in `install.sh` and the `lemoncello` CLI.

- **Support matrix**: Proxmox VE 8+ with a clean **Debian 13** template (Debian 12+ also accepted)
  template. No Docker nesting is enabled in the CT — everything runs natively.
- **Network**: the CT gets an IP on `vmbr0` via DHCP by default. The web UI is served on
  the LAN in plain HTTP on `:8080` by a bundled nginx; the REST API stays on loopback
  inside the CT. For public access, point your own reverse proxy (HTTPS) at the CT and
  pass `--base-url https://your-public-domain` (HTTPS is effectively required for OIDC).

## Prerequisites

On the Proxmox VE host (as root), upload a Debian template once:

```bash
pveam update
pveam download local debian-13-standard
```

## One command install

```bash
# on the Proxmox VE host:
curl -fsSL https://raw.githubusercontent.com/Bylos/lemoncello/master/scripts/proxmox-ct.sh -o /tmp/proxmox-ct.sh
sudo bash /tmp/proxmox-ct.sh --vmid 9100
```

Then open `http://<ct-ip>:8080` and register — the first **local** account becomes the
server admin.

Useful flags:

```bash
sudo bash /tmp/proxmox-ct.sh --vmid 9100 \
  --hostname lemoncello \
  --version v0.8.0                        # release to install (default: latest)
  --base-url https://scores.example.com   # public URL (OIDC redirects, links)
  --data-mount /mnt/lemoncello-data       # host dir bind-mounted at /data in the CT
  --storage local-lvm --cores 2 --memory 2048 --disk 20 \
  --bridge vmbr0 --ip dhcp                # or --ip 192.168.1.50/24,gw=192.168.1.1
  --dry-run                               # print every command, execute nothing
```

The script is **idempotent**: re-running it on an existing VMID skips the CT creation and
re-runs `install.sh` inside the container (itself a no-op when nothing changed).
`--force` destroys the existing CT first (destructive — your `/data` bind mount is kept).

## After the install

- Config lives in `/etc/lemoncello.env` **inside the CT** — same file as the manual
  install. Edit it, then `pct exec 9100 -- systemctl restart lemoncello-api lemoncello-worker`.
- Health check: `pct exec 9100 -- curl -s http://127.0.0.1:8000/health` →
  `{"status":"ok","version":…,"checks":{…}}`, or `curl -s http://<ct-ip>:8080/health` from
  the LAN (proxied by nginx).
- Diagnose: `pct exec 9100 -- /opt/lemoncello/venv/bin/lemoncello doctor`.

## Upgrading

```bash
pct exec 9100 -- bash /tmp/install.sh --upgrade                   # latest release
pct exec 9100 -- bash /tmp/install.sh --upgrade --version vX.Y.Z  # pinned release
```

(pull a fresh `install.sh` into the CT first if it is not there anymore). This performs
the `pg_dump` backup into `/data/backups/`, the wheel update, the migrations and the
service restart, then waits for a green `/health`. After a MuseScore upgrade, regenerate
the derived files: `pct exec 9100 -- /opt/lemoncello/venv/bin/lemoncello rescan`.

## Layout reference (inside the CT)

Same layout as the [manual install](install-manual.md): `/etc/lemoncello.env`,
`/opt/lemoncello/venv`, `/opt/lemoncello/frontend`, `/data` (the host bind mount),
`/usr/local/bin/mscore4.AppImage`, the `lemoncello-{api,worker}` systemd units.
