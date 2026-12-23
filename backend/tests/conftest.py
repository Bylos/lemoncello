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


MUSICXML_BYTES = b"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" "http://www.musicxml.org/dtds/partwise.dtd">
<score-partwise version="4.0">
  <movement-title>Etude in C</movement-title>
  <identification>
    <creator type="composer">Jane Composer</creator>
  </identification>
  <part-list>
    <score-part id="P1"><part-name>Flute</part-name></score-part>
  </part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>1</divisions>
        <key><fifths>0</fifths></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <clef><sign>G</sign><line>2</line></clef>
      </attributes>
      <note>
        <pitch><step>C</step><octave>4</octave></pitch>
        <duration>4</duration>
        <type>whole</type>
      </note>
    </measure>
  </part>
</score-partwise>
"""


def mxl_bytes() -> bytes:
    """Compressed MusicXML (.mxl): standard container.xml + the score document."""
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "META-INF/container.xml",
            b'<container><rootfiles><rootfile full-path="score.musicxml" '
            b'media-type="application/vnd.recordare.musicxml+xml"/></rootfiles></container>',
        )
        zf.writestr("score.musicxml", MUSICXML_BYTES)
    return buf.getvalue()


ALPHATEX_BYTES = b"""\\title "Etude alphaTex"
\\music "Jane Composer"
\\tempo 120
1.1.1:4 1.1.2:4 | 1.1.3:2 1.1.4:2 |
"""

CAPXML_BYTES = b"""<?xml version="1.0" encoding="UTF-8"?>
<score>
  <info>
    <comment>Minimal CapXML for detection tests</comment>
  </info>
  <gallery/>
  <pageObjects/>
  <systems/>
</score>
"""


def capx_bytes() -> bytes:
    """Capella .capx: a zip whose score.xml entry holds the CapXML document."""
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("score.xml", CAPXML_BYTES)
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
    monkeypatch.setattr(
        worker, "enqueue_pdf_export", lambda score_id: calls.append(f"pdf:{score_id}")
    )
    return calls


@pytest.fixture
def make_user(client):
    """Create a LOCAL user directly in the DB (self-registration is bootstrap-only,
    so tests cannot rely on POST /auth/register beyond the first account), then
    log in through the API to get a real token."""

    def _make(email: str | None = None, level: str = "guest") -> dict:
        from lemoncello.db import SessionLocal
        from lemoncello.models import User, UserLevel
        from lemoncello.security import hash_password

        email = email or f"user-{uuid.uuid4()}@example.com"
        db = SessionLocal()
        try:
            u = User(
                email=email,
                password_hash=hash_password(PASSWORD),
                display_name=email.split("@")[0],
                level=UserLevel(level),
            )
            db.add(u)
            db.commit()
            db.refresh(u)
        finally:
            db.close()
        r = client.post("/auth/login", json={"email": email, "password": PASSWORD})
        assert r.status_code == 200, r.text
        token = r.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        me = client.get("/auth/me", headers=headers).json()
        return {"id": me["id"], "email": email, "headers": headers, "level": me["level"]}

    return _make


@pytest.fixture
def admin(make_user):
    """An admin user (the bootstrap rule makes the first local account admin; tests
    set the level directly)."""
    return make_user("admin@example.com", level="admin")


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


PNG_1PX = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d4944415478da63fcffff3f030005fe02fea72d994d"
    "0000000049454e44ae426082"
)

MUSICXML = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <work><work-title>Test Sonata</work-title></work>
  <identification><creator type="composer">Jane Doe</creator></identification>
  <part-list><score-part id="P1"><part-name>Part 1</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes><divisions>1</divisions></attributes>
      <direction><sound tempo="120"/></direction>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration></note>
    </measure>
  </part>
</score-partwise>
"""

FAKE_MSCORE = f"""#!/usr/bin/env python3
import sys, zipfile
args = sys.argv[1:]
if args and args[0] == "--version":
    print("MuseScore4 4.7.7-fake")
    sys.exit(0)
out = args[args.index("-o") + 1]
inp = args[-1]
try:
    names = zipfile.ZipFile(inp).namelist()
except Exception:
    names = []
if "corrupt" in names:
    sys.exit(0)  # MuseScore 4 CLI fails silently: exit 0, no output file
if out.endswith(".mxl"):
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("score.musicxml", {MUSICXML!r})
elif out.endswith(".pdf"):
    with open(out, "wb") as f:
        f.write(b"%PDF-1.4 fake\\n%%EOF")
sys.exit(0)
"""

FAKE_PDFTOPPM = f"""#!/usr/bin/env python3
import sys
with open(sys.argv[-1] + ".png", "wb") as f:
    f.write(bytes.fromhex({PNG_1PX.hex()!r}))
"""


def corrupt_mscz_bytes() -> bytes:
    """A valid .mscz container the (fake) converter cannot read."""
    import io as _io
    import zipfile

    buf = _io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("META-INF/container.xml", "<container/>")
        zf.writestr("score.mscx", "<Score/>")
        zf.writestr("corrupt", "")
    return buf.getvalue()


@pytest.fixture
def fake_toolchain(tmp_path, monkeypatch):
    """Fake mscore4 + pdftoppm binaries; settings point at them."""
    from lemoncello.config import settings

    mscore = tmp_path / "fake-mscore"
    mscore.write_text(FAKE_MSCORE)
    mscore.chmod(0o755)
    pdftoppm = tmp_path / "fake-pdftoppm"
    pdftoppm.write_text(FAKE_PDFTOPPM)
    pdftoppm.chmod(0o755)
    monkeypatch.setattr(settings, "mscore_path", str(mscore))
    monkeypatch.setattr(settings, "pdftoppm_path", str(pdftoppm))
    return tmp_path


def auth_headers(user: dict) -> dict:
    return user["headers"]
