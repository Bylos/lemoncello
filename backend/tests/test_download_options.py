"""M8 download part: GET /scores/{id}/download-options listing and permissions,
plus the round-trip through GET /scores/{id}/files/{file_id}/download."""

import uuid
from pathlib import Path

import pytest
from conftest import PDF_BYTES, mscz_bytes


def _upload(client, headers, library_id, filename, content, mime="application/octet-stream"):
    return client.post(
        f"/libraries/{library_id}/scores/upload",
        files={"file": (filename, content, mime)},
        headers=headers,
    )


@pytest.fixture
def pdf_score(client, admin, library):
    r = _upload(client, admin["headers"], library["id"], "etude.pdf", PDF_BYTES, "application/pdf")
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def mscz_score(client, admin, library):
    r = _upload(client, admin["headers"], library["id"], "sonata.mscz", mscz_bytes())
    assert r.status_code == 201, r.text
    return r.json()


def _add_derived(score, library, data_dir, kind, filename, content=b"fake"):
    """Add a derived file row + the file on disk, without running the worker."""
    from lemoncello.db import SessionLocal
    from lemoncello.models import DerivedFile

    path = Path(data_dir) / "libraries" / library["id"] / "scores" / score["id"] / filename
    path.write_bytes(content)
    db = SessionLocal()
    try:
        db.add(
            DerivedFile(
                score_id=uuid.UUID(score["id"]),
                kind=kind,
                storage_path=str(path),
                generator_version="fake-mscore",
            )
        )
        db.commit()
    finally:
        db.close()
    return path


def _mark_ready(score):
    from lemoncello.db import SessionLocal
    from lemoncello.models import Score, ScoreStatus

    db = SessionLocal()
    try:
        db.get(Score, uuid.UUID(score["id"])).status = ScoreStatus.ready
        db.commit()
    finally:
        db.close()


def _options(client, headers, score_id):
    r = client.get(f"/scores/{score_id}/download-options", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


# --- option listing per score type ---


def test_pdf_score_has_single_pdf_option(client, admin, library, pdf_score):
    body = _options(client, admin["headers"], pdf_score["id"])
    assert body["score_id"] == pdf_score["id"]
    assert len(body["options"]) == 1
    opt = body["options"][0]
    assert opt["kind"] == "source"
    assert opt["format"] == "pdf"
    assert opt["label"] == "PDF"
    assert opt["filename"] == "etude.pdf"
    assert opt["size_bytes"] == len(PDF_BYTES)
    # one-click PDF download targets the source PDF
    source_file_id = pdf_score["source_files"][0]["id"]
    assert body["pdf_file_id"] == source_file_id
    assert opt["file_id"] == source_file_id


def test_mscz_lists_source_and_derived_files_when_present(
    client, admin, library, mscz_score, data_dir
):
    """A converted .mscz has the source + the derived .mxl. A legacy pdf_export
    row (scores converted before M8 stopped storing a default PDF) is still
    listed — but the conversion pipeline no longer produces one."""
    from lemoncello.models import DerivedKind

    _mark_ready(mscz_score)
    _add_derived(mscz_score, library, data_dir, DerivedKind.musicxml, "score.mxl", b"PK fake")
    _add_derived(mscz_score, library, data_dir, DerivedKind.pdf_export, "score.pdf", b"%PDF fake")

    body = _options(client, admin["headers"], mscz_score["id"])
    by_format = {o["format"]: o for o in body["options"]}
    assert set(by_format) == {"mscz", "musicxml", "pdf_export"}
    assert by_format["mscz"]["kind"] == "source"
    assert by_format["mscz"]["label"] == "MuseScore (.mscz)"
    assert by_format["mscz"]["filename"] == "sonata.mscz"
    assert by_format["musicxml"]["kind"] == "derived"
    assert by_format["musicxml"]["label"] == "MusicXML (.mxl)"
    assert by_format["musicxml"]["filename"] == "score.mxl"
    assert by_format["musicxml"]["size_bytes"] == len(b"PK fake")
    assert by_format["pdf_export"]["label"] == "PDF export"
    # no source PDF: the one-click PDF button targets the derived PDF export
    assert body["pdf_file_id"] == by_format["pdf_export"]["file_id"]


def test_gp_score_lists_only_its_source(client, admin, library):
    r = _upload(client, admin["headers"], library["id"], "riff.gp", b"\x00" * 100)
    assert r.status_code == 201, r.text
    score = r.json()
    assert score["source_files"][0]["format"] == "gp"

    body = _options(client, admin["headers"], score["id"])
    assert len(body["options"]) == 1
    opt = body["options"][0]
    assert opt["format"] == "gp"
    assert opt["label"] == "Guitar Pro (.gp)"
    # a native Guitar Pro score has no PDF export yet
    assert body["pdf_file_id"] is None


def test_thumbnail_is_not_a_download_option(client, admin, library, pdf_score, data_dir):
    from lemoncello.models import DerivedKind

    _add_derived(pdf_score, library, data_dir, DerivedKind.thumbnail, "thumb.png", b"PNG")
    body = _options(client, admin["headers"], pdf_score["id"])
    assert [o["format"] for o in body["options"]] == ["pdf"]


# --- permissions ---


def test_download_options_requires_auth(client, pdf_score):
    r = client.get(f"/scores/{pdf_score['id']}/download-options")
    assert r.status_code == 401, r.text


def test_download_options_guest_and_standard_allowed(
    client, admin, library, pdf_score, make_user, set_level
):
    # Freshly registered users are guests and see unrestricted libraries (M7).
    guest = make_user()
    assert guest["level"] == "guest"
    assert _options(client, guest["headers"], pdf_score["id"])["options"]
    standard = set_level(make_user(), "standard")
    assert _options(client, standard["headers"], pdf_score["id"])["options"]


def test_download_options_restricted_library(client, admin, library, pdf_score, make_user):
    user = make_user()
    r = client.patch(
        f"/admin/libraries/{library['id']}/visibility",
        json={"is_restricted": True},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    # no grant: 403, admin unaffected
    r = client.get(f"/scores/{pdf_score['id']}/download-options", headers=user["headers"])
    assert r.status_code == 403, r.text
    assert (
        client.get(
            f"/scores/{pdf_score['id']}/download-options", headers=admin["headers"]
        ).status_code
        == 200
    )
    # with an explicit grant: visible again
    r = client.put(
        f"/admin/libraries/{library['id']}/grants/{user['id']}", headers=admin["headers"]
    )
    assert r.status_code == 200, r.text
    assert (
        client.get(
            f"/scores/{pdf_score['id']}/download-options", headers=user["headers"]
        ).status_code
        == 200
    )


def test_download_options_unknown_score(client, admin):
    r = client.get(f"/scores/{uuid.uuid4()}/download-options", headers=admin["headers"])
    assert r.status_code == 404, r.text


# --- round-trip: every option downloads through the files endpoint ---


def test_every_option_downloads(client, admin, library, mscz_score, data_dir):
    from lemoncello.models import DerivedKind

    _mark_ready(mscz_score)
    mxl = _add_derived(mscz_score, library, data_dir, DerivedKind.musicxml, "score.mxl", b"PK fake")
    pdf = _add_derived(
        mscz_score, library, data_dir, DerivedKind.pdf_export, "score.pdf", b"%PDF fake"
    )

    body = _options(client, admin["headers"], mscz_score["id"])
    assert len(body["options"]) == 3
    expected = {
        "sonata.mscz": mscz_bytes(),
        "score.mxl": mxl.read_bytes(),
        "score.pdf": pdf.read_bytes(),
    }
    for opt in body["options"]:
        r = client.get(
            f"/scores/{mscz_score['id']}/files/{opt['file_id']}/download",
            headers=admin["headers"],
        )
        assert r.status_code == 200, r.text
        assert r.content == expected[opt["filename"]]
