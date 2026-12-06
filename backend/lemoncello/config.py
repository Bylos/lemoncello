from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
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
    oidc_redirect_uri: str | None = None

    # Conversion pipeline (M2)
    mscore_path: str = "/usr/local/bin/mscore4.AppImage"
    pdftoppm_path: str = "pdftoppm"
    conversion_timeout_seconds: int = 600
    max_thumbnail_bytes: int = 10 * 1024 * 1024
    thumbnail_url_timeout_seconds: int = 15


settings = Settings()
