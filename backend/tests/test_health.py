"""M4 release mechanics: single version source (importlib.metadata) + extended /health."""

from importlib.metadata import version as pkg_version

import lemoncello
from lemoncello import health as health_mod


def test_version_single_source(client):
    """pyproject.toml is the only place the version is written: the package, the
    FastAPI app and the root endpoint all read the installed distribution metadata."""
    assert lemoncello.__version__ == pkg_version("lemoncello")
    from lemoncello.api import app

    assert app.version == pkg_version("lemoncello")
    r = client.get("/")
    assert r.status_code == 200
    assert r.json()["version"] == pkg_version("lemoncello")


def test_health_ok(client, monkeypatch):
    """200 with version + per-dependency status; the database check runs against the
    real test database (Redis is stubbed: CI provides no Redis service)."""
    monkeypatch.setattr(health_mod, "check_redis", lambda: {"status": "ok"})
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["version"] == pkg_version("lemoncello")
    assert body["checks"]["database"]["status"] == "ok"
    assert body["checks"]["redis"]["status"] == "ok"


def test_health_degraded_when_redis_down(client, monkeypatch):
    monkeypatch.setattr(
        health_mod, "check_redis", lambda: {"status": "error", "detail": "connection refused"}
    )
    r = client.get("/health")
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "degraded"
    assert body["version"] == pkg_version("lemoncello")
    assert body["checks"]["database"]["status"] == "ok"
    assert body["checks"]["redis"]["status"] == "error"


def test_health_degraded_when_database_down(client, monkeypatch):
    monkeypatch.setattr(health_mod, "check_database", lambda: {"status": "error", "detail": "down"})
    monkeypatch.setattr(health_mod, "check_redis", lambda: {"status": "ok"})
    r = client.get("/health")
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "degraded"
    assert body["checks"]["database"]["status"] == "error"
    assert body["checks"]["redis"]["status"] == "ok"
