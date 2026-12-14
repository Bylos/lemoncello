"""M8 on-demand PDF export: POST /scores/{id}/export-pdf + the worker-side export_pdf
(MuseScore headless -> pdf_export derived file, directly downloadable)."""

import uuid
from pathlib import Path

import pytest
from conftest import PDF_BYTES, corrupt_mscz_bytes, mscz_bytes


def _upload(client, headers, library_id, filename, content, mime="application/octet-stream"):
    return client.post(
        f"/libraries/{library_id}/scores/upload",
        files={"file": (filename, content, mime)},
        headers=headers,
    )


@pytest.fixture
def mscz_score(client, admin, library):
    r = _upload(client, admin["headers"], library["id"], "sonata.mscz", mscz_bytes())
    assert r.status_code == 201, r.text
    return r.json()


def _run_export(score_id):
    from lemoncello.conversion import export_pdf

    export_pdf(uuid.UUID(score_id))


def _get_score(client, headers, score_id):
    r = client.get(f"/scores/{score_id}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


# --- endpoint ---


def test_export_pdf_queues_task_and_then_produces_downloadable_pdf(
    client, admin, library, mscz_score, fake_toolchain, enqueued_conversions, data_dir
):
    enqueued_conversions.clear()  # the upload itself enqueued a conversion
    r = client.post(f"/scores/{mscz_score['id']}/export-pdf", headers=admin["headers"])
    assert r.status_code == 202, r.text
    assert r.json() == {"status": "queued", "file_id": None}
    assert enqueued_conversions == [f"pdf:{mscz_score['id']}"]

    # The worker runs the task: a pdf_export derived file appears, on disk too.
    _run_export(mscz_score["id"])
    score = _get_score(client, admin["headers"], mscz_score["id"])
    pdf_rows = [d for d in score["derived_files"] if d["kind"] == "pdf_export"]
    assert len(pdf_rows) == 1
    file_id = pdf_rows[0]["id"]
    score_dir = Path(data_dir) / "libraries" / library["id"] / "scores" / mscz_score["id"]
    assert (score_dir / "score.pdf").is_file()
    assert "pdf_export_error" not in score["metadata"]

    # It shows up in download-options and downloads through the files endpoint.
    opts = client.get(
        f"/scores/{mscz_score['id']}/download-options", headers=admin["headers"]
    ).json()
    assert any(o["format"] == "pdf_export" and o["file_id"] == file_id for o in opts["options"])
    assert opts["pdf_file_id"] == file_id
    r = client.get(f"/scores/{mscz_score['id']}/files/{file_id}/download", headers=admin["headers"])
    assert r.status_code == 200 and r.content.startswith(b"%PDF")

    # Second call: always re-queues (each click regenerates and overwrites the cache).
    enqueued_conversions.clear()
    r = client.post(f"/scores/{mscz_score['id']}/export-pdf", headers=admin["headers"])
    assert r.status_code == 202, r.text
    assert r.json() == {"status": "queued", "file_id": None}
    assert enqueued_conversions == [f"pdf:{mscz_score['id']}"]
    # The task replaces the previous pdf_export row (overwrite, no duplicates).
    _run_export(mscz_score["id"])
    score = _get_score(client, admin["headers"], mscz_score["id"])
    pdf_rows = [d for d in score["derived_files"] if d["kind"] == "pdf_export"]
    assert len(pdf_rows) == 1
    assert (score_dir / "score.pdf").is_file()


def test_export_pdf_rejects_non_notation_source(client, admin, library):
    r = _upload(client, admin["headers"], library["id"], "etude.pdf", PDF_BYTES, "application/pdf")
    assert r.status_code == 201, r.text
    pdf_score = r.json()
    r = client.post(f"/scores/{pdf_score['id']}/export-pdf", headers=admin["headers"])
    assert r.status_code == 409, r.text


def test_export_pdf_permissions(client, admin, library, mscz_score, make_user):
    r = client.post(f"/scores/{mscz_score['id']}/export-pdf")
    assert r.status_code == 401, r.text
    guest = make_user()  # sees unrestricted libraries; export is a read-side derivation
    r = client.post(f"/scores/{mscz_score['id']}/export-pdf", headers=guest["headers"])
    assert r.status_code == 202, r.text
    # restricted library without a grant -> 403
    client.patch(
        f"/admin/libraries/{library['id']}/visibility",
        json={"is_restricted": True},
        headers=admin["headers"],
    )
    r = client.post(f"/scores/{mscz_score['id']}/export-pdf", headers=guest["headers"])
    assert r.status_code == 403, r.text


def test_export_pdf_failure_records_readable_error(client, admin, library, fake_toolchain):
    r = _upload(client, admin["headers"], library["id"], "corrupt.mscz", corrupt_mscz_bytes())
    assert r.status_code == 201, r.text
    score_id = r.json()["id"]
    _run_export(score_id)
    score = _get_score(client, admin["headers"], score_id)
    assert "no output" in score["metadata"]["pdf_export_error"]
    assert not [d for d in score["derived_files"] if d["kind"] == "pdf_export"]
    # the score status is untouched (export failure != conversion failure)
    assert score["status"] == "pending"


def test_export_pdf_guitar_pro_source(client, admin, library, fake_toolchain, data_dir):
    """Guitar Pro sources are exportable too (MuseScore renders GP -> PDF; note the
    tablature is flattened in that server-side rendering)."""
    r = _upload(client, admin["headers"], library["id"], "riff.gp", b"\x00" * 100)
    assert r.status_code == 201, r.text
    score = r.json()
    assert score["source_files"][0]["format"] == "gp"
    r = client.post(f"/scores/{score['id']}/export-pdf", headers=admin["headers"])
    assert r.status_code == 202, r.text
    _run_export(score["id"])
    score = _get_score(client, admin["headers"], score["id"])
    assert [d["kind"] for d in score["derived_files"]] == ["pdf_export"]


# --- PUT /scores/{id}/pdf-export: cache a client-rendered PDF (overwrite) ---


def test_cache_pdf_export_stores_and_overwrites(client, admin, library, mscz_score, data_dir):
    r = client.put(
        f"/scores/{mscz_score['id']}/pdf-export",
        files={"file": ("score.pdf", PDF_BYTES, "application/pdf")},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    score = r.json()
    pdf_rows = [d for d in score["derived_files"] if d["kind"] == "pdf_export"]
    assert len(pdf_rows) == 1
    file_id = pdf_rows[0]["id"]
    score_dir = Path(data_dir) / "libraries" / library["id"] / "scores" / mscz_score["id"]
    assert (score_dir / "score.pdf").read_bytes() == PDF_BYTES
    # downloadable through the files endpoint
    r = client.get(f"/scores/{mscz_score['id']}/files/{file_id}/download", headers=admin["headers"])
    assert r.status_code == 200 and r.content == PDF_BYTES

    # a second upload overwrites: still exactly one pdf_export row, new file id
    r = client.put(
        f"/scores/{mscz_score['id']}/pdf-export",
        files={"file": ("score.pdf", b"%PDF-1.4 second\n%%EOF", "application/pdf")},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    score = r.json()
    pdf_rows = [d for d in score["derived_files"] if d["kind"] == "pdf_export"]
    assert len(pdf_rows) == 1
    assert pdf_rows[0]["id"] != file_id
    assert (score_dir / "score.pdf").read_bytes() == b"%PDF-1.4 second\n%%EOF"


def test_cache_pdf_export_validation_and_permissions(client, admin, library, mscz_score, make_user):
    # not a PDF -> 415
    r = client.put(
        f"/scores/{mscz_score['id']}/pdf-export",
        files={"file": ("x.png", b"\x89PNG\r\n", "image/png")},
        headers=admin["headers"],
    )
    assert r.status_code == 415, r.text
    # unauthenticated -> 401
    r = client.put(
        f"/scores/{mscz_score['id']}/pdf-export",
        files={"file": ("score.pdf", PDF_BYTES, "application/pdf")},
    )
    assert r.status_code == 401, r.text
    # guest on an unrestricted library may cache the export (render window is open to all)
    guest = make_user()
    r = client.put(
        f"/scores/{mscz_score['id']}/pdf-export",
        files={"file": ("score.pdf", PDF_BYTES, "application/pdf")},
        headers=guest["headers"],
    )
    assert r.status_code == 200, r.text
    # restricted library without a grant -> 403
    client.patch(
        f"/admin/libraries/{library['id']}/visibility",
        json={"is_restricted": True},
        headers=admin["headers"],
    )
    r = client.put(
        f"/scores/{mscz_score['id']}/pdf-export",
        files={"file": ("score.pdf", PDF_BYTES, "application/pdf")},
        headers=guest["headers"],
    )
    assert r.status_code == 403, r.text
