"""Frontend i18n: instance-wide UI language setting (admin) and its public exposure."""

import pytest

from lemoncello.i18n import SUPPORTED_LANGUAGES


def test_default_language_is_english(client):
    r = client.get("/auth/config")
    assert r.status_code == 200
    assert r.json()["language"] == "en"


def test_language_setting_requires_auth(client):
    assert client.get("/admin/settings/language").status_code == 401
    assert client.put("/admin/settings/language", json={"language": "fr"}).status_code == 401


@pytest.mark.parametrize("level", ["guest", "standard"])
def test_language_setting_forbidden_for_non_admin(client, make_user, set_level, level):
    user = set_level(make_user(), level)
    h = user["headers"]
    assert client.get("/admin/settings/language", headers=h).status_code == 403
    assert (
        client.put("/admin/settings/language", json={"language": "fr"}, headers=h).status_code
        == 403
    )


def test_admin_can_set_and_read_language(client, admin):
    h = admin["headers"]
    assert client.get("/admin/settings/language", headers=h).json() == {"language": "en"}
    r = client.put("/admin/settings/language", json={"language": "fr"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == {"language": "fr"}
    assert client.get("/admin/settings/language", headers=h).json() == {"language": "fr"}
    # The public config reflects the change: the SPA (login page included) picks
    # the language from GET /auth/config before authentication.
    assert client.get("/auth/config").json()["language"] == "fr"


def test_unsupported_language_rejected(client, admin):
    r = client.put("/admin/settings/language", json={"language": "xx"}, headers=admin["headers"])
    assert r.status_code == 422
    # The stored value is untouched.
    assert client.get("/admin/settings/language", headers=admin["headers"]).json() == {
        "language": "en"
    }


@pytest.mark.parametrize("language", SUPPORTED_LANGUAGES)
def test_every_supported_language_is_accepted(client, admin, language):
    h = admin["headers"]
    r = client.put("/admin/settings/language", json={"language": language}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == {"language": language}
    assert client.get("/auth/config").json()["language"] == language


def test_missing_table_gives_explicit_error():
    """A database schema behind the code (app_settings migration not applied)
    yields an explicit error message instead of a generic Internal Server Error."""
    from fastapi import HTTPException
    from sqlalchemy.exc import ProgrammingError

    from lemoncello.i18n import get_language

    class FakeOrig:
        sqlstate = "42P01"  # undefined table

    class FakeDb:
        def get(self, model, key):
            raise ProgrammingError("SELECT ...", {}, FakeOrig())

    with pytest.raises(HTTPException) as exc:
        get_language(FakeDb())
    assert exc.value.status_code == 500
    assert "alembic upgrade head" in exc.value.detail


def test_other_sql_errors_still_propagate():
    """Only the undefined-table case is converted; real SQL errors keep their
    original exception (no misleading message)."""
    from sqlalchemy.exc import ProgrammingError

    from lemoncello.i18n import get_language

    class FakeOrig:
        sqlstate = "42703"  # undefined column

    class FakeDb:
        def get(self, model, key):
            raise ProgrammingError("SELECT ...", {}, FakeOrig())

    with pytest.raises(ProgrammingError):
        get_language(FakeDb())
