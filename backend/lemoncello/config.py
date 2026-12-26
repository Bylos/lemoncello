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
    # Browser-facing origin of the instance, used to build the default OIDC redirect
    # URI ({BASE_URL}/auth/oidc/callback). The default matches the dev template: the
    # Vite server on :5173 proxies /auth/oidc/* to the API on :8000. Production: set
    # BASE_URL to the LAN address or the public HTTPS domain behind the reverse proxy.
    base_url: str = "http://localhost:5173"

    jwt_secret: str = "change-me-in-production-32bytes!!"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24
    max_upload_bytes: int = 100 * 1024 * 1024

    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: str | None = None
    # Defaults to {BASE_URL}/auth/oidc/callback when unset.
    oidc_redirect_uri: str | None = None
    # Display name of the SSO provider on the login page: the button reads
    # "Sign in with <OIDC_NAME>" and a "Back to <OIDC_NAME>" link sits under it.
    # Purely cosmetic, defaults to "SSO".
    oidc_name: str = "SSO"
    # Base URL of the identity provider (e.g. https://my-authentik.com), targeted by
    # the login page "Back to <OIDC_NAME>" link — distinct from OIDC_ISSUER, which
    # must stay the exact issuer advertised by the IdP. The link is shown only when
    # OIDC_HOST is set (no fallback to the issuer).
    oidc_host: str | None = None

    # OIDC-only mode: when True and OIDC is enabled, the login page shows only the
    # SSO button — the local email/password form is hidden (and stays usable via
    # the API). Ignored when OIDC is off.
    hide_local_login: bool = False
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
    # Not shipped with the app (size/licensing): point SOUNDFONTS_DIR at a directory
    # of downloaded General User GS / MuseScore General .sf2/.sf3 files — the user
    # picks one in the player UI.
    soundfonts_dir: str | None = None

    # Metadata enrichment (M10): MusicBrainz WS/2 base URL and the contactable
    # User-Agent sent with every request (default: built from the app version +
    # the project URL). Override MUSICBRAINZ_USER_AGENT with your own contact
    # (e.g. "MyScores/1.0 ( https://scores.example.com )") on a public instance.
    # Responses are cached in memory for this many seconds (repeat previews /
    # applies of the same entity don't re-hit MusicBrainz, which rate-limits
    # per IP); 0 disables the cache.
    musicbrainz_base_url: str = "https://musicbrainz.org/ws/2"
    musicbrainz_user_agent: str | None = None
    musicbrainz_cache_ttl_seconds: int = 3600
    # Total attempts (initial + retries) for a MusicBrainz call answered 503
    # (load shedding): capped exponential backoff honoring Retry-After, each
    # attempt still going through the process-wide throttle (1 req/s rule).
    musicbrainz_max_attempts: int = 5
    # Cover Art Archive base URL — the canonical album cover of a
    # release-group is {base}/release-group/{mbid}/front-500.
    coverartarchive_base_url: str = "https://coverartarchive.org"


settings = Settings()
