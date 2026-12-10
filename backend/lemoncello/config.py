from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


def _env_files() -> list[str]:
    """Configuration source: ./.env in development; /etc/lemoncello.env in production
    (the systemd units inject it via EnvironmentFile=, which still wins over the file:
    real environment variables always take precedence over dotenv values)."""
    if Path(".env").exists():
        return [".env"]
    if Path("/etc/lemoncello.env").exists():
        return ["/etc/lemoncello.env"]
    return [".env"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_env_files(),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql+psycopg://lemoncello:lemoncello@localhost:5432/lemoncello"
    redis_url: str = "redis://localhost:6379/0"
    data_dir: str = "/data"
    base_url: str = "http://localhost:8000"

    jwt_secret: str = "change-me-in-production-32bytes!!"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24
    max_upload_bytes: int = 100 * 1024 * 1024

    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: str | None = None
    # Defaults to {BASE_URL}/auth/oidc/callback when unset.
    oidc_redirect_uri: str | None = None

    # Registration gate (M5): when False and OIDC is enabled, POST /auth/register
    # returns 403. Local registration stays available whenever OIDC is off.
    allow_local_registration: bool = True
    # SPA origin used for the post-OIDC-callback redirect (dev: the Vite server on
    # :5173; production behind the reverse proxy: the public origin, like BASE_URL).
    frontend_url: str = "http://localhost:5173"

    # Conversion pipeline (M2)
    mscore_path: str = "/usr/local/bin/mscore4.AppImage"
    pdftoppm_path: str = "pdftoppm"
    conversion_timeout_seconds: int = 600
    max_thumbnail_bytes: int = 10 * 1024 * 1024
    thumbnail_url_timeout_seconds: int = 15

    # Notation player (M3): soundfonts served by the API for alphaSynth.
    # Not shipped with the app (size/licensing): point them at downloaded
    # General User GS / MuseScore General .sf2/.sf3 files.
    # soundfont_path: a single soundfont file (legacy/simple mode).
    # soundfonts_dir: a directory scanned for *.sf2/*.sf3 — the user picks one in the UI.
    soundfont_path: str | None = None
    soundfonts_dir: str | None = None


settings = Settings()
