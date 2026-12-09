"""Health report for ``GET /health``: package version + PostgreSQL/Redis status.

Consumed by ``install.sh``, the Proxmox script and the compose healthchecks (from M6):
the endpoint reports the single-source version (``importlib.metadata``) and one check
per dependency. HTTP 200 when everything is ok, 503 when degraded.
"""

import redis
from sqlalchemy import text

from lemoncello import __version__
from lemoncello.config import settings
from lemoncello.db import engine


def check_database() -> dict[str, str]:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok"}
    except Exception as e:
        return {"status": "error", "detail": str(e)}


def check_redis() -> dict[str, str]:
    try:
        client = redis.Redis.from_url(
            settings.redis_url, socket_timeout=2, socket_connect_timeout=2
        )
        client.ping()
        return {"status": "ok"}
    except Exception as e:
        return {"status": "error", "detail": str(e)}


def health_report() -> tuple[dict, int]:
    """(payload, HTTP status code): 200 when all checks pass, 503 when degraded."""
    checks = {"database": check_database(), "redis": check_redis()}
    ok = all(c["status"] == "ok" for c in checks.values())
    payload = {
        "status": "ok" if ok else "degraded",
        "version": __version__,
        "checks": checks,
    }
    return payload, (200 if ok else 503)
