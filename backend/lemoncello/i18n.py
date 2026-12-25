"""Instance-wide UI language setting (frontend i18n).

The language is a single instance-wide value editable by admins from the admin
page (table `app_settings`), exposed publicly through `GET /auth/config` so the
SPA can pick it before authentication (login page included). Backend error
messages stay in English on purpose: they are developer-facing (bug reports),
not user-facing UI.
"""

from fastapi import HTTPException
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from lemoncello.models import AppSetting

SUPPORTED_LANGUAGES = ("en", "fr", "es", "de", "pt", "it", "nl", "pl", "ru", "ar", "zh", "ja")
DEFAULT_LANGUAGE = "en"
LANGUAGE_KEY = "language"


def _get_setting(db: Session, key: str) -> AppSetting | None:
    """Read a setting row. When the database schema is behind the code (the
    app_settings migration was not applied), raise an explicit error instead of
    letting the undefined-table SQL error surface as a generic 500."""
    try:
        return db.get(AppSetting, key)
    except ProgrammingError as e:
        # SQLSTATE 42P01 = undefined table (psycopg exposes it as `sqlstate`).
        sqlstate = getattr(e.orig, "sqlstate", None) or getattr(e.orig, "pgcode", None)
        if sqlstate == "42P01":
            raise HTTPException(
                status_code=500,
                detail="Database schema is behind the code — run `alembic upgrade head` "
                "(the app_settings table is missing)",
            ) from e
        raise


def get_language(db: Session) -> str:
    """The instance UI language, defaulting to English when unset or invalid."""
    row = _get_setting(db, LANGUAGE_KEY)
    if row is None or row.value not in SUPPORTED_LANGUAGES:
        return DEFAULT_LANGUAGE
    return row.value


def set_language(db: Session, language: str) -> str:
    """Upsert the instance UI language. Callers validate against SUPPORTED_LANGUAGES."""
    row = _get_setting(db, LANGUAGE_KEY)
    if row is None:
        db.add(AppSetting(key=LANGUAGE_KEY, value=language))
    else:
        row.value = language
    db.commit()
    return language
