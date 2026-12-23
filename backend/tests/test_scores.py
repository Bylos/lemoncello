"""Scores: upload (checksum dedup, MIME validation), listing, CRUD, deletion."""

import io
import pathlib
import uuid
import zipfile

import pytest
from conftest import (
    ALPHATEX_BYTES,
    CAPXML_BYTES,
    MUSICXML_BYTES,
    PDF_BYTES,
    capx_bytes,
    mscz_bytes,
    mxl_bytes,
)


def _upload(client, headers, library_id, filename, content, title=None):
    data = {"title": title} if title else None
    return client.post(
        f"/libraries/{library_id}/scores/upload",
        files={"file": (filename, content, "application/octet-stream")},
        data=data,
        headers=headers,
    )


@pytest.fixture
def uploaded_pdf(client, admin, library):
    r = _upload(client, admin["headers"], library["id"], "etude.pdf", PDF_BYTES)
    assert r.status_code == 201, r.text
    return r.json()


def test_upload_pdf_creates_score_ready_with_file_on_disk(
    client, admin, library, data_dir, uploaded_pdf
):
    score = uploaded_pdf
    # M2: PDFs are natively readable, no conversion needed -> ready immediately.
    assert score["status"] == "ready"
    assert score["title"] == "etude"
    assert len(score["source_files"]) == 1
    sf = score["source_files"][0]
    assert sf["format"] == "pdf"
    assert sf["filename_original"] == "etude.pdf"
    assert len(sf["checksum_sha256"]) == 64
    expected = (
        pathlib.Path(data_dir)
        / "libraries"
        / library["id"]
        / "scores"
        / score["id"]
        / "original.pdf"
    )
    assert expected.is_file()
    assert expected.read_bytes() == PDF_BYTES


def test_upload_mscz_detected_as_zip_container(client, admin, library):
    r = _upload(client, admin["headers"], library["id"], "song.mscz", mscz_bytes())
    assert r.status_code == 201, r.text
    assert r.json()["source_files"][0]["format"] == "mscz"
    assert r.json()["status"] == "pending"


def test_upload_mscz_detected_even_if_magic_says_octet_stream(client, admin, library, monkeypatch):
    """Regression: some libmagic versions report a ZIP as application/octet-stream.
    Detection must then fall back to inspecting the ZIP container itself."""
    import magic

    real_from_buffer = magic.from_buffer

    def fake_from_buffer(buf, mime=False):
        if zipfile.is_zipfile(io.BytesIO(buf)):
            return "application/octet-stream"
        return real_from_buffer(buf, mime=mime)

    monkeypatch.setattr(magic, "from_buffer", fake_from_buffer)
    r = _upload(client, admin["headers"], library["id"], "song.mscz", mscz_bytes())
    assert r.status_code == 201, r.text
    assert r.json()["source_files"][0]["format"] == "mscz"


def test_upload_gp3_gp4_detected_by_extension(client, admin, library, enqueued_conversions):
    """GP3/GP4 files are opaque binaries (magic says octet-stream): they are accepted
    via their extension. alphaTab imports Guitar Pro natively (tablature preserved),
    so unlike .mscz they are ready immediately and never enqueued for conversion."""
    for name, fmt in [("song.gp3", "gp"), ("song.gp4", "gp"), ("song.gp5", "gp5")]:
        # Guitar Pro 3-5 binary header; unique content per file (checksum dedup would 409).
        data = b"\x18FICHIER" + uuid.uuid4().hex.encode() + b"\x00" * 100
        r = _upload(client, admin["headers"], library["id"], name, data)
        assert r.status_code == 201, r.text
        assert r.json()["source_files"][0]["format"] == fmt
        assert r.json()["status"] == "ready"
    assert len(enqueued_conversions) == 0


def test_upload_musicxml_ready_without_conversion(client, admin, library, enqueued_conversions):
    """MusicXML is read directly by alphaTab: ready at upload, never enqueued for
    conversion, and title/composer are pre-filled from the document itself."""
    r = _upload(client, admin["headers"], library["id"], "etude.musicxml", MUSICXML_BYTES)
    assert r.status_code == 201, r.text
    score = r.json()
    assert score["source_files"][0]["format"] == "musicxml"
    assert score["status"] == "ready"
    assert score["title"] == "Etude in C"
    assert score["composer"] == "Jane Composer"
    assert score["derived_files"] == []
    assert enqueued_conversions == []


def test_upload_mxl_compressed_musicxml_detected_via_container(client, admin, library):
    """A .mxl zip must be detected as MusicXML via its container rootfile — not as
    mscz (both formats ship a META-INF/container.xml)."""
    r = _upload(client, admin["headers"], library["id"], "etude.mxl", mxl_bytes())
    assert r.status_code == 201, r.text
    assert r.json()["source_files"][0]["format"] == "musicxml"
    assert r.json()["status"] == "ready"


def test_upload_mxl_with_musescore_style_container(client, admin, library):
    """Regression: MuseScore-written .mxl containers declare no media-type, only
    full-path="score.xml" — detection must still see MusicXML, not mscz."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "META-INF/container.xml",
            '<container><rootfiles><rootfile full-path="score.xml">'
            "</rootfile></rootfiles></container>",
        )
        zf.writestr("score.xml", MUSICXML_BYTES)
    r = _upload(client, admin["headers"], library["id"], "etude.mxl", buf.getvalue())
    assert r.status_code == 201, r.text
    assert r.json()["source_files"][0]["format"] == "musicxml"


def test_upload_non_musicxml_xml_rejected(client, admin, library):
    """An unrelated XML document is not a score: the root-element sniff rejects it,
    and a plain-text file renamed .musicxml is rejected too (extension trust only
    applies to binary content)."""
    r = _upload(client, admin["headers"], library["id"], "random.xml", b"<foo><bar/></foo>")
    assert r.status_code == 415
    r = _upload(client, admin["headers"], library["id"], "fake.musicxml", b"plain text")
    assert r.status_code == 415


def test_upload_alphatex_ready_without_conversion(client, admin, library, enqueued_conversions):
    """alphaTex is plain text read directly by alphaTab: ready at upload, never
    enqueued, title/composer pre-filled from the \\title/\\music meta commands."""
    r = _upload(client, admin["headers"], library["id"], "etude.alphatex", ALPHATEX_BYTES)
    assert r.status_code == 201, r.text
    score = r.json()
    assert score["source_files"][0]["format"] == "alphatex"
    assert score["status"] == "ready"
    assert score["title"] == "Etude alphaTex"
    assert score["composer"] == "Jane Composer"
    assert score["derived_files"] == []
    assert enqueued_conversions == []


def test_upload_capx_detected_via_score_xml_entry(client, admin, library):
    """A .capx zip holds its CapXML in a score.xml entry — detected as Capella, not
    confused with a compressed MusicXML .mxl (which also has a score.xml entry)."""
    r = _upload(client, admin["headers"], library["id"], "etude.capx", capx_bytes())
    assert r.status_code == 201, r.text
    assert r.json()["source_files"][0]["format"] == "capella"
    assert r.json()["status"] == "ready"


def test_upload_raw_capxml_detected(client, admin, library):
    """Raw CapXML (no zip) is detected via its distinctive <gallery>/<pageObjects>
    markers, not as generic XML."""
    r = _upload(client, admin["headers"], library["id"], "etude.xml", CAPXML_BYTES)
    assert r.status_code == 201, r.text
    assert r.json()["source_files"][0]["format"] == "capella"


def test_upload_plain_text_rejected(client, admin, library):
    """Arbitrary text is not alphaTex: without a known backslash meta command the
    upload is rejected, even with an .alphatex extension."""
    r = _upload(client, admin["headers"], library["id"], "notes.txt", b"just some text")
    assert r.status_code == 415
    r = _upload(client, admin["headers"], library["id"], "fake.alphatex", b"plain text")
    assert r.status_code == 415


def test_duplicate_upload_detected_via_checksum(client, admin, library, uploaded_pdf):
    r = _upload(client, admin["headers"], library["id"], "etude-copy.pdf", PDF_BYTES)
    assert r.status_code == 409
    assert uploaded_pdf["id"] in r.json()["detail"]


def test_fake_extension_rejected_by_magic(client, admin, library):
    r = _upload(client, admin["headers"], library["id"], "fake.pdf", b"plain text, not a pdf")
    assert r.status_code == 415


def test_upload_too_large_rejected(client, admin, library, monkeypatch):
    from lemoncello.config import settings

    monkeypatch.setattr(settings, "max_upload_bytes", 10)
    r = _upload(client, admin["headers"], library["id"], "big.pdf", PDF_BYTES)
    assert r.status_code == 413


def test_upload_returns_readable_error_when_storage_unwritable(
    client, admin, library, tmp_path, monkeypatch
):
    """Regression: DATA_DIR not writable must give a readable 500, not a bare
    'Internal Server Error' (manual-test bug: /data missing → PermissionError)."""
    from lemoncello.config import settings

    blocker = tmp_path / "blocker"
    blocker.write_text("i am a file, not a directory")
    monkeypatch.setattr(settings, "data_dir", str(blocker))
    r = _upload(client, admin["headers"], library["id"], "x.pdf", PDF_BYTES)
    assert r.status_code == 500
    assert "Cannot write to storage directory" in r.json()["detail"]


def test_upload_title_override(client, admin, library):
    r = _upload(client, admin["headers"], library["id"], "file.pdf", PDF_BYTES, title="My Title")
    assert r.status_code == 201
    assert r.json()["title"] == "My Title"


def test_get_and_update_score(client, admin, library, uploaded_pdf):
    score_id = uploaded_pdf["id"]
    r = client.get(f"/scores/{score_id}", headers=admin["headers"])
    assert r.status_code == 200
    r = client.patch(
        f"/scores/{score_id}",
        json={"composer": "J. S. Bach", "tags": ["baroque"], "difficulty": 3},
        headers=admin["headers"],
    )
    assert r.status_code == 200
    body = r.json()
    assert body["composer"] == "J. S. Bach"
    assert body["tags"] == ["baroque"]
    assert body["difficulty"] == 3


def test_listing_pagination_sorting_filters(client, admin, library):
    for i, name in enumerate(["Charlie", "Alpha", "Bravo"]):
        r = _upload(
            client, admin["headers"], library["id"], f"{name}.pdf", PDF_BYTES + str(i).encode()
        )
        assert r.status_code == 201
    first_score_id = client.get(
        f"/libraries/{library['id']}/scores", headers=admin["headers"]
    ).json()["items"][0]["id"]
    client.patch(
        f"/scores/{first_score_id}",
        json={"genre": "Classical", "tags": ["etude"], "instruments": ["piano"]},
        headers=admin["headers"],
    )

    r = client.get(
        f"/libraries/{library['id']}/scores",
        headers=admin["headers"],
        params={"sort": "title", "order": "asc"},
    )
    titles = [i["title"] for i in r.json()["items"]]
    assert titles == sorted(titles)
    assert r.json()["total"] == 3

    r = client.get(
        f"/libraries/{library['id']}/scores",
        headers=admin["headers"],
        params={"sort": "title", "order": "desc"},
    )
    assert [i["title"] for i in r.json()["items"]] == sorted(titles, reverse=True)

    r = client.get(
        f"/libraries/{library['id']}/scores",
        headers=admin["headers"],
        params={"page": 1, "page_size": 2},
    )
    assert len(r.json()["items"]) == 2 and r.json()["total"] == 3
    r = client.get(
        f"/libraries/{library['id']}/scores",
        headers=admin["headers"],
        params={"page": 2, "page_size": 2},
    )
    assert len(r.json()["items"]) == 1

    # Single genre/tag/instrument filter, substring (ilike) like the title/composer
    # search — not an exact array match.
    r = client.get(
        f"/libraries/{library['id']}/scores", headers=admin["headers"], params={"meta": "etude"}
    )
    assert r.json()["total"] == 1
    r = client.get(
        f"/libraries/{library['id']}/scores", headers=admin["headers"], params={"meta": "nope"}
    )
    assert r.json()["total"] == 0
    # substring, case-insensitive: "ETU" matches tag "etude"
    r = client.get(
        f"/libraries/{library['id']}/scores", headers=admin["headers"], params={"meta": "ETU"}
    )
    assert r.json()["total"] == 1

    r = client.get(
        f"/libraries/{library['id']}/scores",
        headers=admin["headers"],
        params={"meta": "piano"},
    )
    assert r.json()["total"] == 1 and r.json()["items"][0]["id"] == first_score_id
    # substring on instruments: "pia" matches "piano"
    r = client.get(
        f"/libraries/{library['id']}/scores", headers=admin["headers"], params={"meta": "pia"}
    )
    assert r.json()["total"] == 1
    r = client.get(
        f"/libraries/{library['id']}/scores",
        headers=admin["headers"],
        params={"meta": "violin"},
    )
    assert r.json()["total"] == 0

    # genre is covered by the same filter
    r = client.get(
        f"/libraries/{library['id']}/scores",
        headers=admin["headers"],
        params={"meta": "class"},
    )
    assert r.json()["total"] == 1 and r.json()["items"][0]["id"] == first_score_id

    r = client.get(
        f"/libraries/{library['id']}/scores", headers=admin["headers"], params={"q": "alpha"}
    )
    assert r.json()["total"] == 1
    assert r.json()["items"][0]["title"] == "Alpha"


def test_global_scores_listing_scoped_to_visible_libraries(
    client, admin, make_user, set_level, library
):
    other = set_level(make_user("other@example.com"), "standard")
    other_lib = client.post(
        "/libraries", json={"name": "Other lib"}, headers=other["headers"]
    ).json()
    _upload(client, admin["headers"], library["id"], "a.pdf", PDF_BYTES)
    _upload(client, other["headers"], other_lib["id"], "b.pdf", PDF_BYTES + b"x")

    # M7: unrestricted libraries are visible to everyone by default.
    r = client.get("/scores", headers=other["headers"])
    assert r.json()["total"] == 2

    r = client.get("/scores", headers=admin["headers"])
    assert r.json()["total"] == 2

    # Restrict the admin's library: `other` loses access to it (no grant) — M7.
    r = client.patch(
        f"/admin/libraries/{library['id']}/visibility",
        json={"is_restricted": True},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    r = client.get("/scores", headers=other["headers"])
    assert r.json()["total"] == 1
    assert r.json()["items"][0]["title"] == "b"
    r = client.get("/scores", headers=other["headers"], params={"library_id": library["id"]})
    assert r.status_code == 403
    # the admin still sees everything
    r = client.get("/scores", headers=admin["headers"], params={"library_id": library["id"]})
    assert r.status_code == 200


def test_global_scores_listing_filters(client, admin, make_user, set_level, library):
    """Home-page global search: the q/meta filters of GET /scores apply across all
    visible libraries and never leak scores of a restricted library without a grant."""
    other = set_level(make_user("other@example.com"), "standard")
    other_lib = client.post(
        "/libraries", json={"name": "Other lib"}, headers=other["headers"]
    ).json()
    r = _upload(client, admin["headers"], library["id"], "Alpha.pdf", PDF_BYTES)
    assert r.status_code == 201, r.text
    alpha = r.json()
    client.patch(
        f"/scores/{alpha['id']}",
        json={"genre": "Classical", "tags": ["etude"], "instruments": ["piano"]},
        headers=admin["headers"],
    )
    _upload(client, other["headers"], other_lib["id"], "Beta.pdf", PDF_BYTES + b"x")

    # q and meta match across libraries for a non-admin user.
    r = client.get("/scores", headers=other["headers"], params={"q": "alph"})
    assert r.json()["total"] == 1
    assert r.json()["items"][0]["title"] == "Alpha"
    r = client.get("/scores", headers=other["headers"], params={"meta": "etude"})
    assert r.json()["total"] == 1
    r = client.get("/scores", headers=other["headers"], params={"meta": "pia"})
    assert r.json()["total"] == 1

    # Restrict the admin's library: the filters must not leak its scores anymore (M7).
    r = client.patch(
        f"/admin/libraries/{library['id']}/visibility",
        json={"is_restricted": True},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    r = client.get("/scores", headers=other["headers"], params={"q": "alph"})
    assert r.json()["total"] == 0
    r = client.get("/scores", headers=other["headers"], params={"meta": "etude"})
    assert r.json()["total"] == 0
    # ... while the admin still finds them.
    r = client.get("/scores", headers=admin["headers"], params={"q": "alph"})
    assert r.json()["total"] == 1


def test_download_source_file(client, admin, make_user, library, uploaded_pdf):
    # any user can read (and download) an unrestricted library by default — M7
    member = make_user("member@example.com")
    assert member["level"] == "guest"
    file_id = uploaded_pdf["source_files"][0]["id"]
    r = client.get(
        f"/scores/{uploaded_pdf['id']}/files/{file_id}/download", headers=member["headers"]
    )
    assert r.status_code == 200
    assert r.content == PDF_BYTES


def test_delete_score_removes_folder_and_rows(client, admin, library, data_dir, uploaded_pdf):
    from lemoncello.db import SessionLocal
    from lemoncello.models import Score, SourceFile

    score_id = uploaded_pdf["id"]
    score_dir = pathlib.Path(data_dir) / "libraries" / library["id"] / "scores" / score_id
    assert score_dir.is_dir()

    r = client.delete(f"/scores/{score_id}", headers=admin["headers"])
    assert r.status_code == 204
    assert not score_dir.exists()
    assert client.get(f"/scores/{score_id}", headers=admin["headers"]).status_code == 404

    db = SessionLocal()
    try:
        assert db.get(Score, score_id) is None
        assert (
            db.execute(
                __import__("sqlalchemy").select(SourceFile).where(SourceFile.score_id == score_id)
            ).scalar_one_or_none()
            is None
        )
    finally:
        db.close()


def test_delete_library_removes_folder(client, admin, library, data_dir, uploaded_pdf):
    lib_dir = pathlib.Path(data_dir) / "libraries" / library["id"]
    assert lib_dir.is_dir()
    r = client.delete(f"/libraries/{library['id']}", headers=admin["headers"])
    assert r.status_code == 204
    assert not lib_dir.exists()
