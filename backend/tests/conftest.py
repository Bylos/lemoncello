"""Shared pytest fixtures: dedicated test database (DATABASE_URL), temp DATA_DIR, TestClient."""

import os
import uuid

# Must be set before importing any lemoncello module (settings singleton reads env at import).
os.environ["DATABASE_URL"] = (
    "postgresql+psycopg://lemoncello:lemoncello@localhost:5432/lemoncello_test"
)

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from lemoncello.config import settings

TEST_DATABASE_URL = os.environ["DATABASE_URL"]
_test_engine = create_engine(TEST_DATABASE_URL)

PASSWORD = "supersecret1"
PDF_BYTES = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
# Minimal files python-magic identifies as their real MIME type.
MP3_BYTES = b"\xff\xfb\x90\x64" + b"\x00" * 200
_OGG_PAYLOAD = (
    b"\x01vorbis"
    + (0).to_bytes(4, "little")
    + b"\x02"
    + (44100).to_bytes(4, "little")
    + b"\x00" * 12
)
OGG_BYTES = (
    b"OggS\x00\x02"
    + (0).to_bytes(8, "little")
    + (1).to_bytes(4, "little")
    + (0).to_bytes(4, "little")
    + (0).to_bytes(4, "little")
    + bytes([len(_OGG_PAYLOAD), len(_OGG_PAYLOAD)])
    + _OGG_PAYLOAD
)
MIDI_BYTES = (
    b"MThd\x00\x00\x00\x06\x00\x01\x00\x01\x01\xe0" + b"MTrk\x00\x00\x00\x04\x00\xff\x2f\x00"
)


def mscz_bytes() -> bytes:
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("META-INF/container.xml", "<container/>")
        zf.writestr("score.mscx", "<Score/>")
    return buf.getvalue()


@pytest.fixture(scope="session", autouse=True)
def _prepare_database():
    with _test_engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS citext"))
    from lemoncello import models  # noqa: F401
    from lemoncello.db import Base

    Base.metadata.drop_all(_test_engine)
    Base.metadata.create_all(_test_engine)
    yield


@pytest.fixture(scope="session")
def data_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("lemoncello-data")
    settings.data_dir = str(d)
    return d


@pytest.fixture(autouse=True)
def _clean_tables(_prepare_database, data_dir):
    from lemoncello.db import Base, SessionLocal

    db = SessionLocal()
    try:
        for table in reversed(Base.metadata.sorted_tables):
            db.execute(text(f'TRUNCATE TABLE "{table.name}" CASCADE'))
        db.commit()
    finally:
        db.close()
    yield


@pytest.fixture(scope="session")
def client():
    from lemoncello.api import app

    return TestClient(app)


@pytest.fixture(autouse=True)
def enqueued_conversions(monkeypatch):
    """Tests never touch a real Celery broker: record enqueue calls instead.

    Tests that need to assert on queuing read this list (score ids as strings).
    """
    from lemoncello import worker

    calls: list[str] = []
    monkeypatch.setattr(worker, "enqueue_conversion", lambda score_id: calls.append(str(score_id)))
    monkeypatch.setattr(
        worker, "enqueue_audio_conversion", lambda track_id: calls.append(f"audio:{track_id}")
    )
    return calls


@pytest.fixture
def make_user(client):
    def _make(email: str | None = None) -> dict:
        email = email or f"user-{uuid.uuid4()}@example.com"
        client.post(
            "/auth/register",
            json={"email": email, "password": PASSWORD, "display_name": email.split("@")[0]},
        )
        r = client.post("/auth/login", json={"email": email, "password": PASSWORD})
        assert r.status_code == 200, r.text
        token = r.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        me = client.get("/auth/me", headers=headers).json()
        return {"id": me["id"], "email": email, "headers": headers, "level": me["level"]}

    return _make


@pytest.fixture
def admin(make_user):
    """The first registered local account bootstraps as level=admin (M7)."""
    return make_user("admin@example.com")


@pytest.fixture
def set_level(client, admin):
    """Promote/demote a user through the admin API (M7)."""

    def _set(user: dict, level: str) -> dict:
        r = client.patch(
            f"/admin/users/{user['id']}", json={"level": level}, headers=admin["headers"]
        )
        assert r.status_code == 200, r.text
        user["level"] = r.json()["level"]
        return user

    return _set


@pytest.fixture
def library(client, admin):
    r = client.post(
        "/libraries",
        json={"name": f"Lib-{uuid.uuid4()}", "description": "test"},
        headers=admin["headers"],
    )
    assert r.status_code == 201, r.text
    return r.json()


def auth_headers(user: dict) -> dict:
    return user["headers"]
