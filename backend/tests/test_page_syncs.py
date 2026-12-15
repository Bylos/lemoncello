"""M8: page_syncs - audio <-> PDF page sync markers: CRUD, permissions, cascade on track delete."""

import uuid

import pytest
from conftest import MP3_BYTES, PDF_BYTES


def _upload_pdf_score(client, headers, library_id, content=PDF_BYTES):
    r = client.post(
        f"/libraries/{library_id}/scores/upload",
        files={"file": ("etude.pdf", content, "application/pdf")},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _add_mp3_track(client, headers, score_id, label="Play-along"):
    r = client.post(
        f"/scores/{score_id}/audio-tracks",
        files={"file": ("play.mp3", MP3_BYTES, "audio/mpeg")},
        data={"label": label},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def pdf_score(client, admin, library):
    return _upload_pdf_score(client, admin["headers"], library["id"])


@pytest.fixture
def track(client, admin, pdf_score):
    return _add_mp3_track(client, admin["headers"], pdf_score["id"])


# --- CRUD ---


def test_upsert_and_list(client, admin, pdf_score, track):
    r = client.put(
        f"/scores/{pdf_score['id']}/page-syncs",
        json={"audio_track_id": track["id"], "page_number": 2, "time_seconds": 61.5},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["page_number"] == 2
    assert body["audio_track_id"] == track["id"]
    assert body["time_seconds"] == 61.5
    assert body["set_by"] == admin["id"]

    r = client.get(f"/scores/{pdf_score['id']}/page-syncs", headers=admin["headers"])
    assert r.status_code == 200, r.text
    assert [s["page_number"] for s in r.json()] == [2]

    # Filter by audio track.
    r = client.get(
        f"/scores/{pdf_score['id']}/page-syncs?audio_track_id={track['id']}",
        headers=admin["headers"],
    )
    assert len(r.json()) == 1
    r = client.get(
        f"/scores/{pdf_score['id']}/page-syncs?audio_track_id={uuid.uuid4()}",
        headers=admin["headers"],
    )
    assert r.json() == []


def test_upsert_replaces_existing_marker(client, admin, pdf_score, track):
    for t in (10.0, 75.25):
        r = client.put(
            f"/scores/{pdf_score['id']}/page-syncs",
            json={"audio_track_id": track["id"], "page_number": 3, "time_seconds": t},
            headers=admin["headers"],
        )
        assert r.status_code == 200, r.text
    syncs = client.get(f"/scores/{pdf_score['id']}/page-syncs", headers=admin["headers"]).json()
    assert len(syncs) == 1  # one marker per (track, page): replaced, not duplicated
    assert syncs[0]["time_seconds"] == 75.25


def test_delete_marker(client, admin, pdf_score, track):
    client.put(
        f"/scores/{pdf_score['id']}/page-syncs",
        json={"audio_track_id": track["id"], "page_number": 1, "time_seconds": 0.0},
        headers=admin["headers"],
    )
    r = client.delete(
        f"/scores/{pdf_score['id']}/page-syncs/{track['id']}/1", headers=admin["headers"]
    )
    assert r.status_code == 204, r.text
    assert (
        client.get(f"/scores/{pdf_score['id']}/page-syncs", headers=admin["headers"]).json() == []
    )
    # Deleting a missing marker is a 404.
    r = client.delete(
        f"/scores/{pdf_score['id']}/page-syncs/{track['id']}/1", headers=admin["headers"]
    )
    assert r.status_code == 404, r.text


def test_validation_and_unknown_track(client, admin, pdf_score, track, library):
    # page_number must be >= 1, time_seconds >= 0.
    r = client.put(
        f"/scores/{pdf_score['id']}/page-syncs",
        json={"audio_track_id": track["id"], "page_number": 0, "time_seconds": 1.0},
        headers=admin["headers"],
    )
    assert r.status_code == 422, r.text
    r = client.put(
        f"/scores/{pdf_score['id']}/page-syncs",
        json={"audio_track_id": track["id"], "page_number": 1, "time_seconds": -1.0},
        headers=admin["headers"],
    )
    assert r.status_code == 422, r.text
    # A track of another score is rejected.
    # Distinct bytes: the upload deduplicates on the SHA-256 checksum.
    other = _upload_pdf_score(
        client, admin["headers"], library["id"], content=PDF_BYTES + b"% variant"
    )
    other_track = _add_mp3_track(client, admin["headers"], other["id"])
    r = client.put(
        f"/scores/{pdf_score['id']}/page-syncs",
        json={"audio_track_id": other_track["id"], "page_number": 1, "time_seconds": 1.0},
        headers=admin["headers"],
    )
    assert r.status_code == 404, r.text


# --- permissions ---


def test_read_allowed_for_guest_write_requires_standard(
    client, admin, library, pdf_score, track, make_user, set_level
):
    guest = make_user()  # freshly registered users are guests (M7)
    r = client.get(f"/scores/{pdf_score['id']}/page-syncs", headers=guest["headers"])
    assert r.status_code == 200, r.text
    r = client.put(
        f"/scores/{pdf_score['id']}/page-syncs",
        json={"audio_track_id": track["id"], "page_number": 1, "time_seconds": 5.0},
        headers=guest["headers"],
    )
    assert r.status_code == 403, r.text
    # Promoted to standard: write is allowed.
    set_level(guest, "standard")
    r = client.put(
        f"/scores/{pdf_score['id']}/page-syncs",
        json={"audio_track_id": track["id"], "page_number": 1, "time_seconds": 5.0},
        headers=guest["headers"],
    )
    assert r.status_code == 200, r.text


def test_no_access_to_restricted_library(client, admin, make_user):
    r = client.post(
        "/libraries",
        json={"name": f"Restricted-{uuid.uuid4()}"},
        headers=admin["headers"],
    )
    assert r.status_code == 201, r.text
    restricted = r.json()
    client.patch(
        f"/admin/libraries/{restricted['id']}/visibility",
        json={"is_restricted": True},
        headers=admin["headers"],
    )
    score = _upload_pdf_score(client, admin["headers"], restricted["id"])
    track = _add_mp3_track(client, admin["headers"], score["id"])
    outsider = make_user()  # no grant on the restricted library
    r = client.get(f"/scores/{score['id']}/page-syncs", headers=outsider["headers"])
    assert r.status_code == 403, r.text
    r = client.put(
        f"/scores/{score['id']}/page-syncs",
        json={"audio_track_id": track["id"], "page_number": 1, "time_seconds": 5.0},
        headers=outsider["headers"],
    )
    assert r.status_code == 403, r.text


def test_unauthenticated(client, pdf_score):
    r = client.get(f"/scores/{pdf_score['id']}/page-syncs")
    assert r.status_code == 401, r.text


# --- cascade on audio-track delete ---


def test_delete_audio_track_cascades_to_its_markers(client, admin, pdf_score, track):
    for page in (1, 2):
        client.put(
            f"/scores/{pdf_score['id']}/page-syncs",
            json={"audio_track_id": track["id"], "page_number": page, "time_seconds": page * 30.0},
            headers=admin["headers"],
        )
    assert (
        len(client.get(f"/scores/{pdf_score['id']}/page-syncs", headers=admin["headers"]).json())
        == 2
    )
    r = client.delete(
        f"/scores/{pdf_score['id']}/audio-tracks/{track['id']}", headers=admin["headers"]
    )
    assert r.status_code == 204, r.text
    # No orphan markers left behind.
    assert (
        client.get(f"/scores/{pdf_score['id']}/page-syncs", headers=admin["headers"]).json() == []
    )
