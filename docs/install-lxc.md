# Installing Lemoncello on Proxmox VE (one command)

Lemoncello runs **natively in an LXC container** on your Proxmox VE host: the community
script creates the CT (Debian 13 template by default, 12+ accepted, 2 vCPU / 2 GB RAM / 8 GB disk)
and then runs the standard unattended [`install.sh`](install-manual.md) inside it. The script is
a thin wrapper — all installation logic stays in `install.sh` and the `lemoncello` CLI.
The score library lives in `/data` **inside the CT** — point `DATA_DIR`
in `/etc/lemoncello.env` elsewhere if you want it on separate storage, or add a
bind mount to the CT yourself (`pct set <vmid> --mp0 /host/path,mp=/data`, then
restart the CT).

- **Support matrix**: Proxmox VE 8+; the CT uses a clean **Debian 13** template, downloaded
  automatically via `pveam` when absent from the host (use `--template` to force another
  one). The CT gets `nesting=1,keyctl=1` (usual community-script features — needed on
  Debian 13 so systemd 257 can start `User=` services like redis in the unprivileged
  CT), but no Docker runs inside: the app runs natively.
- **Network**: the CT gets an IP on `vmbr0` via DHCP by default. The web UI is served on
  the LAN in plain HTTP on `:8080` by a bundled nginx; the REST API stays on loopback
  inside the CT. For public access, point your own reverse proxy (HTTPS) at the CT and
  pass `--base-url https://your-public-domain` (HTTPS is effectively required for OIDC).

## One command install

Like the community-scripts, the script is self-contained and can be piped straight to
bash on the Proxmox VE host (the VMID is then picked automatically — the next free one):

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/Bylos/lemoncello/master/scripts/proxmox-ct.sh)"
```

or with a pinned VMID and options:

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/Bylos/lemoncello/master/scripts/proxmox-ct.sh)" -- --vmid 9100
```

(The equivalent with a local copy: `curl -fsSL …/proxmox-ct.sh -o /tmp/proxmox-ct.sh &&
sudo bash /tmp/proxmox-ct.sh --vmid 9100`.)

The script downloads the **Debian 13** template itself via `pveam` when the host has
none, creates the CT (2 vCPU / 2 GB RAM / **8 GB** rootfs — `/data` lives on the CT rootfs,
so size the disk for your score library), then runs `install.sh`
unattended inside. It prints a progress log (`[INFO]`/`[ OK ]`) and a final summary box;
`--quiet` reduces the output to errors only.

Then open `http://<ct-ip>:8080` and register — the first **local** account becomes the
server admin.

Useful flags:

```bash
bash -c "$(curl -fsSL …/proxmox-ct.sh)" -- \
  --vmid 9100 \
  --hostname lemoncello \
  --version v0.8.0                        # release to install (default: latest)
  --base-url https://scores.example.com   # public URL (OIDC redirects, links)
  --storage local-lvm --cores 2 --memory 2048 --disk 8 \
  --bridge vmbr0 --ip dhcp                # or --ip 192.168.1.50/24,gw=192.168.1.1
  --template debian-12-standard_…tar.zst  # force another OS template (only way)
  --quiet                                 # errors only
  --dry-run                               # print every command, execute nothing
```

The script is **idempotent**: re-running it on an existing VMID skips the CT creation and
re-runs `install.sh` inside the container (itself a no-op when nothing changed).
`--force` destroys the existing CT first (destructive — `/data` inside the CT is lost; back it up first if needed).

## After the install

- Config lives in `/etc/lemoncello.env` **inside the CT** — same file as the manual
  install. Edit it, then `pct exec 9100 -- systemctl restart lemoncello-api lemoncello-worker`.
- Health check: `pct exec 9100 -- curl -s http://127.0.0.1:8000/health` →
  `{"status":"ok","version":…,"checks":{…}}`, or `curl -s http://<ct-ip>:8080/health` from
  the LAN (proxied by nginx).
- Diagnose: `pct exec 9100 -- /opt/lemoncello/venv/bin/lemoncello doctor`.

## Upgrading

The installer leaves an update helper inside the CT (community-script style), so an
upgrade never depends on a leftover `/tmp` file:

```bash
pct exec 9100 -- update                   # latest release
pct exec 9100 -- update --version vX.Y.Z  # pinned release
```

(`update` = `/usr/bin/update`, installed by `proxmox-ct.sh`;
it downloads the current `install.sh` and runs it with `--upgrade`.) This performs
the `pg_dump` backup into `/data/backups/`, the wheel update, the migrations and the
service restart, then waits for a green `/health`. After a MuseScore upgrade, regenerate
the derived files: `pct exec 9100 -- /opt/lemoncello/venv/bin/lemoncello rescan`.

## Layout reference (inside the CT)

Same layout as the [manual install](install-manual.md): `/etc/lemoncello.env`,
`/opt/lemoncello/venv`, `/opt/lemoncello/frontend`, `/data` (on the CT rootfs — change
`DATA_DIR` in `/etc/lemoncello.env` to store scores elsewhere),
`/usr/local/bin/mscore4.AppImage`, the `lemoncello-{api,worker}` systemd units.
