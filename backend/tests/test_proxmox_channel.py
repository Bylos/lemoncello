"""Static tests for the M9 Proxmox channel script (run with bash on the CI runner).

`scripts/proxmox-ct.sh` cannot run for real without a Proxmox host, but its argument
parsing, syntax and `--dry-run` command generation are fully testable anywhere.
"""

import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PROXMOX_SCRIPT = REPO_ROOT / "scripts" / "proxmox-ct.sh"
INSTALL_SCRIPT = REPO_ROOT / "scripts" / "install.sh"


def run_script(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(PROXMOX_SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_scripts_syntax():
    for script in (PROXMOX_SCRIPT, INSTALL_SCRIPT):
        result = subprocess.run(
            ["bash", "-n", str(script)], capture_output=True, text=True, timeout=30
        )
        assert result.returncode == 0, f"{script.name}: {result.stderr}"


def test_help():
    result = run_script("--help")
    assert result.returncode == 0
    assert "--vmid" in result.stdout
    assert "--dry-run" in result.stdout


def test_vmid_is_auto_picked_when_omitted():
    # Community-script style: no --vmid -> next free VMID (9100 placeholder in dry-run).
    result = run_script("--dry-run")
    assert result.returncode == 0, result.stderr
    assert "pct create 9100" in result.stderr


def test_non_numeric_vmid_fails():
    result = run_script("--vmid", "abc", "--dry-run")
    assert result.returncode != 0
    assert "must be a number" in result.stderr


def test_unknown_option_fails():
    result = run_script("--vmid", "9100", "--nope")
    assert result.returncode != 0
    assert "unknown option" in result.stderr


def test_dry_run_generates_the_expected_commands():
    result = run_script(
        "--vmid",
        "9100",
        "--hostname",
        "scores",
        "--version",
        "v0.8.0",
        "--dry-run",
    )
    assert result.returncode == 0, result.stderr
    out = result.stderr  # progress + dry-run lines go to stderr
    # The wrapper only creates the CT and calls install.sh — no install logic here.
    assert "pct create 9100" in out
    # Debian 13 is the reference template of the Proxmox channel.
    assert "debian-13-standard" in out
    assert "--hostname scores" in out
    assert "--mp0" not in out  # no bind mount: /data lives on the CT rootfs
    assert "--rootfs local-lvm:8" in out  # 8 GB rootfs by default
    # community-script convention: nesting+keyctl so systemd 257 (Debian 13) can start
    # User= services like redis in the unprivileged CT
    assert "--features nesting=1,keyctl=1" in out
    assert "pct exec 9100" in out
    assert "install.sh --version 'v0.8.0'" in out
    # community-script convention: a stable update helper is installed inside the CT
    assert "pct push 9100" in out and "/usr/bin/update" in out
    # tagged plain "github-script" (PVE 8 CLI rejects "name:color"); "community-script"
    # is added at catalog submission
    assert "--tags github-script" in out
    # No system administration in the wrapper — except the minimal curl bootstrap
    # a fresh Debian CT needs before install.sh can fetch the release wheel.
    apt_lines = [ln for ln in out.splitlines() if "apt-get" in ln]
    assert apt_lines, "expected the curl bootstrap line"
    assert all(
        "apt-get update" in ln or "apt-get install -y -qq curl ca-certificates" in ln
        for ln in apt_lines
    ), apt_lines
    assert "systemctl" not in out


def test_quiet_mode_hides_the_header_and_progress():
    loud = run_script("--vmid", "9100", "--dry-run")
    quiet = run_script("--vmid", "9100", "--dry-run", "--quiet")
    assert loud.returncode == 0 and quiet.returncode == 0
    assert "LEMONCELLO" in loud.stderr or "Self-hosted score library" in loud.stderr
    assert "Self-hosted score library" not in quiet.stderr
    assert "[INFO]" not in quiet.stderr
    assert "[dry-run]" in quiet.stderr  # commands are still printed in dry-run


def test_dry_run_default_base_url_is_the_ct_web_ui():
    result = run_script("--vmid", "9100", "--web-port", "8080", "--dry-run")
    assert result.returncode == 0, result.stderr
    assert "--base-url 'http://192.0.2.10:8080'" in result.stderr
