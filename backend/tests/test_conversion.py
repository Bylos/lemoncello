"""M2 conversion pipeline tests: fake MuseScore/pdftoppm binaries, states, permissions.

The real end-to-end conversion (real mscore4.AppImage) lives in test_conversion_slow.py
and is marked `slow` (not run in CI by default).
"""

import io
import uuid
import zipfile

import pytest
from conftest import PDF_BYTES, mscz_bytes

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


def _upload(client, headers, library_id, filename, content):
    return client.post(
        f"/libraries/{library_id}/scores/upload",
        files={"file": (filename, content, "application/octet-stream")},
        headers=headers,
    )


def corrupt_mscz_bytes() -> bytes:
    """A valid .mscz container the (fake) converter cannot read."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("META-INF/container.xml", "<container/>")
        zf.writestr("score.mscx", "<Score/>")
        zf.writestr("corrupt", "")
    return buf.getvalue()


@pytest.fixture
def uploaded_pdf(client, admin, library):
    r = _upload(client, admin["headers"], library["id"], "etude.pdf", PDF_BYTES)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def uploaded_mscz(client, admin, library):
    r = _upload(client, admin["headers"], library["id"], "sonata.mscz", mscz_bytes())
    assert r.status_code == 201, r.text
    return r.json()


def _convert(score_id):
    from lemoncello.conversion import convert_score

    convert_score(uuid.UUID(score_id))


def _get_score(client, headers, score_id):
    r = client.get(f"/scores/{score_id}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _add_guest(client, admin, library, make_user):
    guest = make_user()
    r = client.put(
        f"/libraries/{library['id']}/members/{guest['id']}",
        json={"role": "guest"},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    return guest


# --- enqueue on upload ---


def test_upload_mscz_enqueues_conversion(client, admin, library, enqueued_conversions):
    r = _upload(client, admin["headers"], library["id"], "a.mscz", mscz_bytes())
    assert r.status_code == 201
    score = r.json()
    assert score["status"] == "pending"
    assert enqueued_conversions == [score["id"]]


def test_upload_pdf_is_ready_immediately_and_not_enqueued(
    client, admin, library, enqueued_conversions
):
    r = _upload(client, admin["headers"], library["id"], "etude.pdf", PDF_BYTES)
    assert r.status_code == 201
    assert r.json()["status"] == "ready"
    assert enqueued_conversions == []


# --- conversion states ---


def test_tool_subprocess_env_is_sanitized(
    client, admin, library, uploaded_mscz, fake_toolchain, monkeypatch
):
    """LD_LIBRARY_PATH/LD_PRELOAD from the worker's own environment (e.g. a VSCode
    terminal) must not leak into the mscore AppImage subprocess — a foreign libstdc++
    breaks Qt6 with "GLIBCXX_3.4.29 not found"."""
    import subprocess as sp

    from lemoncello import conversion

    captured: list[dict] = []
    real_run = sp.run

    def spy_run(*args, **kwargs):
        captured.append(kwargs.get("env") or {})
        return real_run(*args, **kwargs)

    monkeypatch.setattr(sp, "run", spy_run)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/home/x/.vscode-server/bin/_internal")
    monkeypatch.setenv("LD_PRELOAD", "/home/x/foreign.so")
    conversion._VERSION_CACHE.clear()
    conversion.generator_version()
    _convert(uploaded_mscz["id"])
    assert captured, "no subprocess was captured"
    for env in captured:
        assert "LD_LIBRARY_PATH" not in env
        assert "LD_PRELOAD" not in env


def test_convert_mscz_success(client, admin, library, uploaded_mscz, fake_toolchain, data_dir):
    _convert(uploaded_mscz["id"])
    score = _get_score(client, admin["headers"], uploaded_mscz["id"])
    assert score["status"] == "ready"
    assert score["title"] == "Test Sonata"
    assert score["composer"] == "Jane Doe"
    # duration is not extracted anymore (unreliable estimate, not displayed)
    assert score["duration_seconds"] is None
    assert "error" not in score["metadata"]
    assert score["metadata"]["extracted"]["title"] == "Test Sonata"

    kinds = {d["kind"]: d for d in score["derived_files"]}
    assert set(kinds) == {"musicxml", "pdf_export", "thumbnail"}
    for d in kinds.values():
        assert d["generator_version"] == "MuseScore4 4.7.7-fake"
    assert score["thumbnail_file_id"] == kinds["thumbnail"]["id"]
    score_dir = data_dir / "libraries" / library["id"] / "scores" / uploaded_mscz["id"]
    assert (score_dir / "score.mxl").is_file()
    assert (score_dir / "score.pdf").is_file()
    assert (score_dir / "thumb.png").is_file()


def test_convert_corrupt_file_fails_with_readable_error(client, admin, library, fake_toolchain):
    r = _upload(client, admin["headers"], library["id"], "corrupt.mscz", corrupt_mscz_bytes())
    assert r.status_code == 201
    _convert(r.json()["id"])
    score = _get_score(client, admin["headers"], r.json()["id"])
    assert score["status"] == "failed"
    assert "no output" in score["metadata"]["error"]


def test_convert_missing_source_file_fails(client, admin, library, uploaded_mscz, fake_toolchain):
    import pathlib

    from lemoncello.config import settings

    (
        pathlib.Path(settings.data_dir)
        / "libraries"
        / library["id"]
        / "scores"
        / uploaded_mscz["id"]
        / "original.mscz"
    ).unlink()
    _convert(uploaded_mscz["id"])
    score = _get_score(client, admin["headers"], uploaded_mscz["id"])
    assert score["status"] == "failed"
    assert "missing on disk" in score["metadata"]["error"]


# --- retry ---


def test_retry_failed_score_requeues(client, admin, library, enqueued_conversions, fake_toolchain):
    r = _upload(client, admin["headers"], library["id"], "corrupt.mscz", corrupt_mscz_bytes())
    score_id = r.json()["id"]
    _convert(score_id)
    enqueued_conversions.clear()
    r = client.post(f"/scores/{score_id}/retry", headers=admin["headers"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "pending"
    assert "error" not in r.json()["metadata"]
    assert enqueued_conversions == [score_id]


def test_retry_processing_score_is_recoverable(
    client, admin, library, uploaded_mscz, enqueued_conversions
):
    """Worker killed mid-conversion (kill -9): score stuck in `processing` must be
    recoverable through the manual retry, no indefinite zombie."""
    from lemoncello.db import SessionLocal
    from lemoncello.models import Score, ScoreStatus

    db = SessionLocal()
    score = db.get(Score, uuid.UUID(uploaded_mscz["id"]))
    score.status = ScoreStatus.processing
    db.commit()
    db.close()
    enqueued_conversions.clear()
    r = client.post(f"/scores/{uploaded_mscz['id']}/retry", headers=admin["headers"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "pending"
    assert enqueued_conversions == [uploaded_mscz["id"]]


def test_retry_ready_score_conflicts(client, admin, library, uploaded_mscz, fake_toolchain):
    _convert(uploaded_mscz["id"])
    r = client.post(f"/scores/{uploaded_mscz['id']}/retry", headers=admin["headers"])
    assert r.status_code == 409


def test_retry_forbidden_for_guest(client, admin, library, make_user, uploaded_mscz):
    guest = _add_guest(client, admin, library, make_user)
    r = client.post(f"/scores/{uploaded_mscz['id']}/retry", headers=guest["headers"])
    assert r.status_code == 403


# --- rescan ---


def test_rescan_regenerates_derived_files_and_keeps_tags(
    client, admin, library, uploaded_mscz, fake_toolchain, enqueued_conversions
):
    _convert(uploaded_mscz["id"])
    r = client.patch(
        f"/scores/{uploaded_mscz['id']}",
        json={"tags": ["sonata", "classical"]},
        headers=admin["headers"],
    )
    assert r.status_code == 200
    enqueued_conversions.clear()
    r = client.post(f"/libraries/{library['id']}/rescan", headers=admin["headers"])
    assert r.status_code == 200, r.text
    assert r.json() == {"scores": 1, "enqueued": 1}
    assert enqueued_conversions == [uploaded_mscz["id"]]
    score = _get_score(client, admin["headers"], uploaded_mscz["id"])
    assert score["status"] == "pending"
    assert score["derived_files"] == []
    assert score["tags"] == ["sonata", "classical"]
    # Re-run the conversion: everything is regenerated, tags intact.
    _convert(uploaded_mscz["id"])
    score = _get_score(client, admin["headers"], uploaded_mscz["id"])
    assert score["status"] == "ready"
    assert {d["kind"] for d in score["derived_files"]} == {"musicxml", "pdf_export", "thumbnail"}
    assert score["tags"] == ["sonata", "classical"]


def test_rescan_forbidden_for_guest(client, admin, library, make_user):
    guest = _add_guest(client, admin, library, make_user)
    r = client.post(f"/libraries/{library['id']}/rescan", headers=guest["headers"])
    assert r.status_code == 403


# --- thumbnails ---


def test_thumbnail_upload_png(client, admin, library, uploaded_pdf):
    r = client.put(
        f"/scores/{uploaded_pdf['id']}/thumbnail",
        files={"file": ("thumb.png", PNG_1PX, "image/png")},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    score = r.json()
    assert score["thumbnail_file_id"] is not None
    thumbs = [d for d in score["derived_files"] if d["kind"] == "thumbnail"]
    assert len(thumbs) == 1
    assert thumbs[0]["generator_version"].startswith("custom:")
    r = client.get(f"/scores/{uploaded_pdf['id']}/thumbnail", headers=admin["headers"])
    assert r.status_code == 200
    assert r.content == PNG_1PX


def test_thumbnail_from_url(client, admin, library, uploaded_pdf, monkeypatch):
    import urllib.request

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, n=-1):
            return PNG_1PX

    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: FakeResponse())
    r = client.put(
        f"/scores/{uploaded_pdf['id']}/thumbnail",
        data={"url": "https://example.com/cover.png"},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["thumbnail_file_id"] is not None
    r = client.get(f"/scores/{uploaded_pdf['id']}/thumbnail", headers=admin["headers"])
    assert r.status_code == 200
    assert r.content == PNG_1PX


def test_thumbnail_rejects_non_image(client, admin, library, uploaded_pdf):
    r = client.put(
        f"/scores/{uploaded_pdf['id']}/thumbnail",
        files={"file": ("notes.txt", b"hello", "text/plain")},
        headers=admin["headers"],
    )
    assert r.status_code == 415


def test_thumbnail_requires_exactly_one_source(client, admin, library, uploaded_pdf):
    r = client.put(
        f"/scores/{uploaded_pdf['id']}/thumbnail",
        files={"file": ("t.png", PNG_1PX, "image/png")},
        data={"url": "https://example.com/x.png"},
        headers=admin["headers"],
    )
    assert r.status_code == 422


def test_thumbnail_upload_with_blank_url_field(client, admin, library, uploaded_pdf):
    """Swagger 'send empty value' submits url='' next to the file: must be accepted."""
    r = client.put(
        f"/scores/{uploaded_pdf['id']}/thumbnail",
        files={"file": ("thumb.png", PNG_1PX, "image/png")},
        data={"url": ""},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["thumbnail_file_id"] is not None


def test_thumbnail_forbidden_for_guest(client, admin, library, make_user, uploaded_pdf):
    guest = _add_guest(client, admin, library, make_user)
    r = client.put(
        f"/scores/{uploaded_pdf['id']}/thumbnail",
        files={"file": ("thumb.png", PNG_1PX, "image/png")},
        headers=guest["headers"],
    )
    assert r.status_code == 403


def test_rescan_preserves_custom_thumbnail(
    client, admin, library, uploaded_mscz, fake_toolchain, enqueued_conversions
):
    _convert(uploaded_mscz["id"])
    r = client.put(
        f"/scores/{uploaded_mscz['id']}/thumbnail",
        files={"file": ("thumb.png", PNG_1PX, "image/png")},
        headers=admin["headers"],
    )
    assert r.status_code == 200
    custom_id = r.json()["thumbnail_file_id"]
    client.post(f"/libraries/{library['id']}/rescan", headers=admin["headers"])
    score = _get_score(client, admin["headers"], uploaded_mscz["id"])
    thumbs = [d for d in score["derived_files"] if d["kind"] == "thumbnail"]
    assert len(thumbs) == 1
    assert thumbs[0]["id"] == custom_id
    assert score["thumbnail_file_id"] == custom_id


# --- derived file download ---


def test_derived_file_download(client, admin, library, uploaded_mscz, fake_toolchain):
    _convert(uploaded_mscz["id"])
    score = _get_score(client, admin["headers"], uploaded_mscz["id"])
    mxl = next(d for d in score["derived_files"] if d["kind"] == "musicxml")
    r = client.get(
        f"/scores/{uploaded_mscz['id']}/files/{mxl['id']}/download", headers=admin["headers"]
    )
    assert r.status_code == 200
    assert zipfile.is_zipfile(io.BytesIO(r.content))


def test_thumbnail_url_with_blank_file_field(client, admin, library, uploaded_pdf, monkeypatch):
    """Inverse case: Swagger 'send empty value' on the file part + a real url."""
    import urllib.request

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, n=-1):
            return PNG_1PX

    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: FakeResponse())
    r = client.put(
        f"/scores/{uploaded_pdf['id']}/thumbnail",
        files={"file": ("", b"", "application/octet-stream")},
        data={"url": "https://example.com/cover.png"},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["thumbnail_file_id"] is not None


def test_thumbnail_replace_same_extension_keeps_file(
    client, admin, library, uploaded_pdf, monkeypatch
):
    """Regression: file upload then URL thumbnail with the SAME image type must not
    delete the just-written file (old and new share the thumbnail_custom.<ext> name)."""
    import urllib.request

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, n=-1):
            return PNG_1PX

    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: FakeResponse())
    r = client.put(
        f"/scores/{uploaded_pdf['id']}/thumbnail",
        files={"file": ("t.png", PNG_1PX, "image/png")},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    r = client.put(
        f"/scores/{uploaded_pdf['id']}/thumbnail",
        data={"url": "https://example.com/cover.png"},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    r = client.get(f"/scores/{uploaded_pdf['id']}/thumbnail", headers=admin["headers"])
    assert r.status_code == 200, r.text
    assert r.content == PNG_1PX


def test_upload_with_metadata_fields_stores_them(client, admin, library):
    r = client.post(
        f"/libraries/{library['id']}/scores/upload",
        files={"file": ("etude.pdf", PDF_BYTES, "application/octet-stream")},
        data={
            "title": "My Title",
            "composer": "Someone",
            "tags": "a, b",
            "instruments": "piano",
            "difficulty": "3",
        },
        headers=admin["headers"],
    )
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["title"] == "My Title"
    assert s["composer"] == "Someone"
    assert s["tags"] == ["a", "b"]
    assert s["instruments"] == ["piano"]
    assert s["difficulty"] == 3
    assert set(s["metadata"]["user_fields"]) >= {"title", "composer", "tags"}


def mscz_with_metatags() -> bytes:
    import io
    import zipfile

    mscx = (
        '<museScore version="4.00"><Score>'
        '<metaTag name="workTitle">Embedded Title</metaTag>'
        '<metaTag name="composer">Embedded Composer</metaTag>'
        "</Score></museScore>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("META-INF/container.xml", "<container/>")
        zf.writestr("score.mscx", mscx)
    return buf.getvalue()


def test_upload_prefills_metadata_from_mscz_file(client, admin, library):
    r = client.post(
        f"/libraries/{library['id']}/scores/upload",
        files={"file": ("song.mscz", mscz_with_metatags(), "application/octet-stream")},
        headers=admin["headers"],
    )
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["title"] == "Embedded Title"
    assert s["composer"] == "Embedded Composer"


def test_conversion_does_not_overwrite_user_provided_fields(client, admin, library, fake_toolchain):
    r = client.post(
        f"/libraries/{library['id']}/scores/upload",
        files={"file": ("song.mscz", mscz_bytes(), "application/octet-stream")},
        data={"title": "User Title"},
        headers=admin["headers"],
    )
    assert r.status_code == 201
    score_id = r.json()["id"]
    _convert(score_id)
    score = _get_score(client, admin["headers"], score_id)
    assert score["status"] == "ready"
    assert score["title"] == "User Title"  # fake mxl says "Test Sonata": must not win
    assert score["composer"] == "Jane Doe"  # not user-provided: extracted value applies


def test_mscore_argv_appimage_without_fuse_gets_extract_flag(monkeypatch):
    """Unprivileged LXC has no /dev/fuse: the AppImage must run --appimage-extract-and-run."""
    from lemoncello import conversion
    from lemoncello.config import settings

    monkeypatch.setattr(settings, "mscore_path", "/usr/local/bin/mscore4.AppImage")
    monkeypatch.setattr(conversion, "_fuse_available", lambda: False)
    assert conversion.mscore_argv("--version") == [
        "xvfb-run",
        "-a",
        "/usr/local/bin/mscore4.AppImage",
        "--appimage-extract-and-run",
        "--version",
    ]
    # FUSE present: no flag
    monkeypatch.setattr(conversion, "_fuse_available", lambda: True)
    assert conversion.mscore_argv("--version") == [
        "xvfb-run",
        "-a",
        "/usr/local/bin/mscore4.AppImage",
        "--version",
    ]
    # non-AppImage binary: never the flag
    monkeypatch.setattr(settings, "mscore_path", "/usr/bin/mscore4")
    monkeypatch.setattr(conversion, "_fuse_available", lambda: False)
    assert conversion.mscore_argv("-o", "a.mxl", "b.mscz") == [
        "xvfb-run",
        "-a",
        "/usr/bin/mscore4",
        "-o",
        "a.mxl",
        "b.mscz",
    ]


def test_generator_version_skips_stderr_noise(monkeypatch):
    """The AppImage runtime may print noise after the version: pick the version line."""
    import subprocess

    from lemoncello import conversion
    from lemoncello.config import settings

    monkeypatch.setattr(settings, "mscore_path", "/usr/local/bin/mscore4.AppImage")
    conversion._VERSION_CACHE.clear()

    class FakeProc:
        stdout = "MuseScore4 4.7.7\n"
        stderr = "/lib/x86_64-linux-gnu/libsystemd.so.0\n"

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: FakeProc())
    assert conversion.generator_version() == "MuseScore4 4.7.7"
    conversion._VERSION_CACHE.clear()
