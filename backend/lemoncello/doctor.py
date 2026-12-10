"""`lemoncello doctor` — diagnose an installation with actionable messages.

Each check returns a Check(name, level, detail, hint). Levels: "ok", "warn", "fail".
The command exits 0 when nothing fails, 1 otherwise. The Python package never
performs system administration: doctor only *reads* the system and reports.
"""

import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from lemoncello.config import settings

DEFAULT_JWT_SECRET = "change-me-in-production-32bytes!!"


@dataclass
class Check:
    name: str
    level: str  # "ok" | "warn" | "fail"
    detail: str
    hint: str = ""


@dataclass
class DoctorReport:
    checks: list[Check] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return any(c.level == "fail" for c in self.checks)

    def render(self) -> str:
        lines = []
        for c in self.checks:
            line = f"[{c.level}] {c.name}: {c.detail}"
            if c.hint and c.level != "ok":
                line += f"\n       hint: {c.hint}"
            lines.append(line)
        lines.append(
            "doctor: " + ("FAIL" if self.failed else "OK") + f" ({len(self.checks)} checks)"
        )
        return "\n".join(lines)


def check_config() -> Check:
    """Which configuration source is in effect + the obvious misconfigurations."""
    if settings.jwt_secret == DEFAULT_JWT_SECRET:
        return Check(
            "jwt-secret",
            "warn",
            "JWT_SECRET is the built-in default — sessions are forgeable",
            "set a long random JWT_SECRET in the environment file (openssl rand -hex 32)",
        )
    return Check("jwt-secret", "ok", "a custom JWT_SECRET is configured")


def check_database() -> Check:
    from sqlalchemy import text

    from lemoncello.db import engine

    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as e:
        return Check(
            "database",
            "fail",
            f"cannot connect to {settings.database_url}: {e}",
            "start PostgreSQL (systemctl start postgresql), check DATABASE_URL in the env file",
        )
    return Check("database", "ok", f"PostgreSQL reachable ({settings.database_url})")


def check_migrations(migrations_dir: Path) -> Check:
    """Is the schema at the head revision? (warn only — `lemoncello migrate` fixes it.)"""
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import text

    from lemoncello.db import engine

    try:
        cfg = Config()
        cfg.set_main_option("script_location", str(migrations_dir))
        heads = set(ScriptDirectory.from_config(cfg).get_heads())
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
        current = set(rows)
        if current == heads:
            return Check("migrations", "ok", f"schema at head ({', '.join(sorted(heads))})")
        return Check(
            "migrations",
            "warn",
            f"schema at {sorted(current) or ['<none>']}, head is {sorted(heads)}",
            "run `lemoncello migrate` (after a backup when upgrading)",
        )
    except Exception as e:
        return Check(
            "migrations",
            "warn",
            f"could not compare schema version: {e}",
            "run `lemoncello migrate` to apply pending migrations",
        )


def check_redis() -> Check:
    import redis

    try:
        client = redis.Redis.from_url(
            settings.redis_url, socket_timeout=2, socket_connect_timeout=2
        )
        client.ping()
    except Exception as e:
        return Check(
            "redis",
            "fail",
            f"cannot connect to {settings.redis_url}: {e}",
            "start Redis (systemctl start redis-server), check REDIS_URL in the env file",
        )
    return Check("redis", "ok", f"Redis reachable ({settings.redis_url})")


def check_data_dir() -> Check:
    data_dir = Path(settings.data_dir)
    if not data_dir.is_dir():
        return Check(
            "data-dir",
            "fail",
            f"DATA_DIR {data_dir} does not exist",
            f"mkdir -p {data_dir} and give the service user ownership "
            f"(chown lemoncello:lemoncello {data_dir})",
        )
    if not os.access(data_dir, os.W_OK):
        return Check(
            "data-dir",
            "fail",
            f"DATA_DIR {data_dir} is not writable by the current user",
            f"chown lemoncello:lemoncello {data_dir} (the API/worker run as the lemoncello user)",
        )
    return Check("data-dir", "ok", f"{data_dir} exists and is writable")


def check_tool_on_path(name: str, binary: str, purpose: str) -> Check:
    """A binary expected on PATH."""
    resolved = shutil.which(binary)
    if resolved is None:
        return Check(
            name,
            "fail",
            f"'{binary}' not found on PATH",
            f"install {purpose}",
        )
    return Check(name, "ok", resolved)


def check_configured_path(name: str, path_setting: str, purpose: str) -> Check:
    """A binary at a configured path (absolute path or name on PATH)."""
    value = getattr(settings, path_setting)
    resolved = shutil.which(value) or (value if os.path.isfile(value) else None)
    if resolved is None:
        return Check(
            name,
            "fail",
            f"'{value}' not found",
            f"install {purpose} and/or set {path_setting.upper()} in the env file",
        )
    return Check(name, "ok", resolved)


def check_mscore_version() -> Check:
    """Probe the MuseScore version through xvfb (the string stored as generator_version)."""
    import re

    from lemoncello.conversion import generator_version

    version = generator_version()
    # generator_version takes the last output line even when the binary is missing
    # (xvfb-run then prints an error): only accept something that looks like a version.
    if version is None or not re.search(r"\d+\.\d+", version):
        return Check(
            "musescore-version",
            "warn",
            f"could not probe the version of {settings.mscore_path} via xvfb-run",
            "check xvfb is installed and the AppImage runs: "
            f"xvfb-run -a {settings.mscore_path} --version",
        )
    return Check("musescore-version", "ok", version)


def check_fonts() -> Check:
    """Engraving fonts (Leland/Bravura) for faithful PDF export and thumbnails."""
    fc_list = shutil.which("fc-list")
    if fc_list is None:
        return Check(
            "fonts", "warn", "fc-list not found (fontconfig missing)", "apt install fontconfig"
        )
    try:
        proc = subprocess.run([fc_list], capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        return Check(
            "fonts", "warn", f"fc-list failed: {e}", "apt install fontconfig && fc-cache -f"
        )
    found = [f for f in ("leland", "bravura") if f in proc.stdout.lower()]
    if found:
        return Check("fonts", "ok", f"engraving fonts present: {', '.join(found)}")
    return Check(
        "fonts",
        "warn",
        "no Leland/Bravura engraving font found",
        "apt install fonts-leland (the MuseScore AppImage also bundles them); run fc-cache -f",
    )


def check_soundfonts() -> Check:
    """Soundfonts are deployment assets (not shipped): the player is silent without one."""
    if settings.soundfont_path:
        if Path(settings.soundfont_path).is_file():
            return Check("soundfonts", "ok", f"SOUNDFONT_PATH {settings.soundfont_path}")
        return Check(
            "soundfonts",
            "warn",
            f"SOUNDFONT_PATH {settings.soundfont_path} does not exist",
            "download e.g. General User GS (.sf2) and fix SOUNDFONT_PATH in the env file",
        )
    if settings.soundfonts_dir:
        files = (
            sorted(p for p in Path(settings.soundfonts_dir).glob("*.sf[23]") if p.is_file())
            if Path(settings.soundfonts_dir).is_dir()
            else []
        )
        if files:
            return Check(
                "soundfonts", "ok", f"{len(files)} soundfont(s) in {settings.soundfonts_dir}"
            )
        return Check(
            "soundfonts",
            "warn",
            f"SOUNDFONTS_DIR {settings.soundfonts_dir} has no .sf2/.sf3 file",
            "download e.g. General User GS (.sf2) into SOUNDFONTS_DIR",
        )
    return Check(
        "soundfonts",
        "warn",
        "no soundfont configured (SOUNDFONT_PATH / SOUNDFONTS_DIR unset)",
        "scores render but playback stays silent until a soundfont is configured",
    )


def check_mscore_binary() -> Check:
    """The MuseScore 4 binary at MSCORE_PATH (absolute path check)."""
    mscore = Path(settings.mscore_path)
    if mscore.is_file() and os.access(mscore, os.X_OK):
        return Check("musescore", "ok", str(mscore))
    return Check(
        "musescore",
        "fail",
        f"{settings.mscore_path} is missing or not executable",
        "install the MuseScore 4 AppImage (see docs/install-manual.md) and set MSCORE_PATH",
    )


def run_doctor(migrations_dir: Path) -> DoctorReport:
    return DoctorReport(
        checks=[
            check_config(),
            check_database(),
            check_migrations(migrations_dir),
            check_redis(),
            check_data_dir(),
            check_mscore_binary(),
            check_tool_on_path(
                "xvfb-run", "xvfb-run", "apt install xvfb — MuseScore headless needs it"
            ),
            check_mscore_version(),
            check_configured_path("pdftoppm", "pdftoppm_path", "poppler-utils (thumbnails)"),
            check_fonts(),
            check_soundfonts(),
        ]
    )
