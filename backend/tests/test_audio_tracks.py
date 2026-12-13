"""M4 PDF player backend: audio tracks CRUD + download, and the pdf-player routing."""

import uuid
from pathlib import Path

import pytest
from conftest import MIDI_BYTES, MP3_BYTES, OGG_BYTES, PDF_BYTES, mscz_bytes


def _upload(client, headers, library_id, filename, content, mime="application/octet-stream"):
    return client.post(
        f"/libraries/{library_id}/scores/upload",
        files={"file": (filename, content, mime)},
        headers=headers,
    )


def _add_guest(client, admin, library, make_user):
    # M7: a freshly registered user is already a guest and sees unrestricted libraries.
    return make_user()


@pytest.fixture
def pdf_score(client, admin, library):
    r = _upload(client, admin["headers"], library["id"], "etude.pdf", PDF_BYTES, "application/pdf")
    assert r.status_code == 201, r.text
    return r.json()


def _add_track(client, headers, score_id, filename, content, mime, **form):
    data = {k: v for k, v in form.items()}
    return client.post(
        f"/scores/{score_id}/audio-tracks",
        files={"file": (filename, content, mime)},
        data=data,
        headers=headers,
    )


# --- create ---


def test_add_mp3_track(client, admin, library, pdf_score):
    r = _add_track(
        client,
        admin["headers"],
        pdf_score["id"],
        "play-along.mp3",
        MP3_BYTES,
        "audio/mpeg",
        label="Play-along",
        is_default="true",
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["label"] == "Play-along"
    assert body["format"] == "mp3"
    assert body["is_default"] is True
    # The score listing exposes the audio tracks too.
    score = client.get(f"/scores/{pdf_score['id']}", headers=admin["headers"]).json()
    assert [t["id"] for t in score["audio_tracks"]] == [body["id"]]


def test_add_ogg_and_midi_tracks(client, admin, pdf_score):
    r = _add_track(client, admin["headers"], pdf_score["id"], "full.ogg", OGG_BYTES, "audio/ogg")
    assert r.status_code == 201, r.text
    assert r.json()["format"] == "ogg"
    r = _add_track(
        client,
        admin["headers"],
        pdf_score["id"],
        "backing.mid",
        MIDI_BYTES,
        "audio/midi",
        midi_channel_map='{"0": "Piano", "9": "Drums"}',
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["format"] == "midi"
    assert body["midi_channel_map"] == {"0": "Piano", "9": "Drums"}


def test_add_track_rejects_non_audio(client, admin, pdf_score):
    r = _add_track(
        client, admin["headers"], pdf_score["id"], "notes.pdf", PDF_BYTES, "application/pdf"
    )
    assert r.status_code == 415, r.text


def test_add_track_rejects_bad_channel_map(client, admin, pdf_score):
    r = _add_track(
        client,
        admin["headers"],
        pdf_score["id"],
        "backing.mid",
        MIDI_BYTES,
        "audio/midi",
        midi_channel_map="not json",
    )
    assert r.status_code == 422, r.text
    # channel map on a non-MIDI track is rejected
    r = _add_track(
        client,
        admin["headers"],
        pdf_score["id"],
        "a.mp3",
        MP3_BYTES,
        "audio/mpeg",
        midi_channel_map='{"0": "Piano"}',
    )
    assert r.status_code == 422, r.text


def test_add_track_permissions(client, admin, library, pdf_score, make_user):
    guest = _add_guest(client, admin, library, make_user)
    r = _add_track(client, guest["headers"], pdf_score["id"], "a.mp3", MP3_BYTES, "audio/mpeg")
    assert r.status_code == 403, r.text
    r = client.post(f"/scores/{pdf_score['id']}/audio-tracks")
    assert r.status_code == 401, r.text
    stranger = make_user()
    r = _add_track(client, stranger["headers"], pdf_score["id"], "a.mp3", MP3_BYTES, "audio/mpeg")
    assert r.status_code == 403, r.text


# --- default exclusivity ---


def test_default_track_is_exclusive(client, admin, pdf_score):
    first = _add_track(
        client,
        admin["headers"],
        pdf_score["id"],
        "a.mp3",
        MP3_BYTES,
        "audio/mpeg",
        label="A",
        is_default="true",
    ).json()
    second = _add_track(
        client,
        admin["headers"],
        pdf_score["id"],
        "b.mp3",
        MP3_BYTES,
        "audio/mpeg",
        label="B",
        is_default="true",
    ).json()
    tracks = client.get(f"/scores/{pdf_score['id']}/audio-tracks", headers=admin["headers"]).json()
    by_id = {t["id"]: t for t in tracks}
    assert by_id[first["id"]]["is_default"] is False
    assert by_id[second["id"]]["is_default"] is True
    # PATCHing the first one back to default flips the second.
    r = client.patch(
        f"/scores/{pdf_score['id']}/audio-tracks/{first['id']}",
        json={"is_default": True},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    tracks = client.get(f"/scores/{pdf_score['id']}/audio-tracks", headers=admin["headers"]).json()
    by_id = {t["id"]: t for t in tracks}
    assert by_id[first["id"]]["is_default"] is True
    assert by_id[second["id"]]["is_default"] is False


# --- patch / delete / download ---


def test_patch_label_and_delete_removes_file(client, admin, library, pdf_score, data_dir):
    track = _add_track(
        client, admin["headers"], pdf_score["id"], "a.mp3", MP3_BYTES, "audio/mpeg", label="A"
    ).json()
    r = client.patch(
        f"/scores/{pdf_score['id']}/audio-tracks/{track['id']}",
        json={"label": "Full mix"},
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["label"] == "Full mix"

    path = Path(data_dir) / "libraries" / library["id"] / "scores" / pdf_score["id"] / "audio"
    files = list(path.glob("*.mp3"))
    assert len(files) == 1
    r = client.delete(
        f"/scores/{pdf_score['id']}/audio-tracks/{track['id']}", headers=admin["headers"]
    )
    assert r.status_code == 204, r.text
    assert list(path.glob("*.mp3")) == []
    r = client.get(f"/scores/{pdf_score['id']}/audio-tracks", headers=admin["headers"])
    assert r.json() == []


def test_download_audio_track(client, admin, library, pdf_score, make_user):
    guest = _add_guest(client, admin, library, make_user)
    track = _add_track(
        client, admin["headers"], pdf_score["id"], "a.mp3", MP3_BYTES, "audio/mpeg", label="Mix"
    ).json()
    r = client.get(
        f"/scores/{pdf_score['id']}/audio-tracks/{track['id']}/download",
        headers=guest["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.content == MP3_BYTES
    r = client.get(f"/scores/{pdf_score['id']}/audio-tracks/{track['id']}/download")
    assert r.status_code == 401, r.text
    # M7: a restricted library without a grant -> 403 for a stranger
    client.patch(
        f"/admin/libraries/{library['id']}/visibility",
        json={"is_restricted": True},
        headers=admin["headers"],
    )
    stranger = make_user()
    r = client.get(
        f"/scores/{pdf_score['id']}/audio-tracks/{track['id']}/download",
        headers=stranger["headers"],
    )
    assert r.status_code == 403, r.text
    # unknown track id
    r = client.get(
        f"/scores/{pdf_score['id']}/audio-tracks/{uuid.uuid4()}/download",
        headers=admin["headers"],
    )
    assert r.status_code == 404, r.text


# --- pdf-player routing ---


def test_pdf_player_source_pdf(client, admin, library, pdf_score):
    r = client.get(f"/scores/{pdf_score['id']}/pdf-player", headers=admin["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["has_pdf"] is True
    assert body["source_format"] == "pdf"
    assert body["pdf_file_id"] == pdf_score["source_files"][0]["id"]
    assert body["audio_tracks"] == []
    assert body["library_id"] == library["id"]
    assert body["library_name"] == library["name"]


def test_pdf_player_falls_back_to_derived_pdf_export(client, admin, library, data_dir):
    mscz = _upload(client, admin["headers"], library["id"], "sonata.mscz", mscz_bytes()).json()
    assert mscz["status"] == "pending"
    r = client.get(f"/scores/{mscz['id']}/pdf-player", headers=admin["headers"])
    body = r.json()
    assert body["has_pdf"] is False
    assert body["pdf_file_id"] is None
    # Add a derived pdf_export on disk: it becomes the displayed file.
    from lemoncello.db import SessionLocal
    from lemoncello.models import DerivedFile, DerivedKind

    score_dir = Path(data_dir) / "libraries" / library["id"] / "scores" / mscz["id"]
    pdf = score_dir / "score.pdf"
    pdf.write_bytes(PDF_BYTES)
    db = SessionLocal()
    try:
        db.add(
            DerivedFile(
                score_id=uuid.UUID(mscz["id"]),
                kind=DerivedKind.pdf_export,
                storage_path=str(pdf),
                generator_version="fake-mscore",
            )
        )
        db.commit()
    finally:
        db.close()
    body = client.get(f"/scores/{mscz['id']}/pdf-player", headers=admin["headers"]).json()
    assert body["has_pdf"] is True
    score = client.get(f"/scores/{mscz['id']}", headers=admin["headers"]).json()
    pdf_export_id = next(f["id"] for f in score["derived_files"] if f["kind"] == "pdf_export")
    assert body["pdf_file_id"] == pdf_export_id


def test_pdf_player_includes_audio_tracks_and_permissions(
    client, admin, library, pdf_score, make_user
):
    _add_track(
        client, admin["headers"], pdf_score["id"], "a.mp3", MP3_BYTES, "audio/mpeg", label="Mix"
    )
    guest = _add_guest(client, admin, library, make_user)
    body = client.get(f"/scores/{pdf_score['id']}/pdf-player", headers=guest["headers"]).json()
    assert [t["label"] for t in body["audio_tracks"]] == ["Mix"]
    # M7: a restricted library without a grant -> 403 for a stranger
    client.patch(
        f"/admin/libraries/{library['id']}/visibility",
        json={"is_restricted": True},
        headers=admin["headers"],
    )
    stranger = make_user()
    r = client.get(f"/scores/{pdf_score['id']}/pdf-player", headers=stranger["headers"])
    assert r.status_code == 403, r.text
    r = client.get(f"/scores/{pdf_score['id']}/pdf-player")
    assert r.status_code == 401, r.text


# --- multiple music files attached to one PDF (source selection) ---


def test_pdf_score_with_several_audio_tracks_lists_all_and_downloads_each(client, admin, pdf_score):
    """A PDF with several music files attached: pdf-player exposes every track (label,
    format, default flag) so the player can offer a source selector, and each track
    downloads its own bytes."""
    tracks = [
        ("play-along.mp3", MP3_BYTES, "audio/mpeg", "Play-along", True),
        ("full.ogg", OGG_BYTES, "audio/ogg", "Full mix", False),
        ("backing.mid", MIDI_BYTES, "audio/midi", "MIDI backing", False),
    ]
    ids = []
    for filename, content, mime, label, is_default in tracks:
        r = _add_track(
            client,
            admin["headers"],
            pdf_score["id"],
            filename,
            content,
            mime,
            label=label,
            is_default="true" if is_default else "false",
        )
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])

    body = client.get(f"/scores/{pdf_score['id']}/pdf-player", headers=admin["headers"]).json()
    listed = body["audio_tracks"]
    assert [(t["label"], t["format"]) for t in listed] == [
        ("Play-along", "mp3"),
        ("Full mix", "ogg"),
        ("MIDI backing", "midi"),
    ]
    assert [t["is_default"] for t in listed] == [True, False, False]
    assert [t["id"] for t in listed] == ids

    # MP3/OGG download their own bytes; the MIDI track answers 409 until the worker
    # has rendered its MP3 (see test_midi_track_download_serves_converted_mp3).
    for track_id, content in zip(ids[:2], [MP3_BYTES, OGG_BYTES], strict=True):
        r = client.get(
            f"/scores/{pdf_score['id']}/audio-tracks/{track_id}/download",
            headers=admin["headers"],
        )
        assert r.status_code == 200, r.text
        assert r.content == content
    r = client.get(
        f"/scores/{pdf_score['id']}/audio-tracks/{ids[2]}/download",
        headers=admin["headers"],
    )
    assert r.status_code == 409, r.text


def test_midi_track_upload_enqueues_mp3_conversion_and_reports_not_ready(
    client, admin, pdf_score, enqueued_conversions
):
    """A MIDI audio track is rendered to MP3 by the worker (alphaTab cannot import raw
    MIDI): the upload enqueues the conversion and reports ready=False until done."""
    r = _add_track(
        client, admin["headers"], pdf_score["id"], "backing.mid", MIDI_BYTES, "audio/midi"
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["format"] == "midi"
    assert body["ready"] is False
    assert f"audio:{body['id']}" in enqueued_conversions
    # while pending, the download endpoint answers 409 (conversion in progress)
    r = client.get(
        f"/scores/{pdf_score['id']}/audio-tracks/{body['id']}/download",
        headers=admin["headers"],
    )
    assert r.status_code == 409, r.text


def test_midi_track_download_serves_converted_mp3(client, admin, pdf_score, data_dir, library):
    """Once the worker has produced the MP3, the download endpoint serves it."""
    from lemoncello.db import SessionLocal
    from lemoncello.models import AudioTrack

    track = _add_track(
        client, admin["headers"], pdf_score["id"], "backing.mid", MIDI_BYTES, "audio/midi"
    ).json()
    audio_dir = Path(data_dir) / "libraries" / library["id"] / "scores" / pdf_score["id"] / "audio"
    mp3 = next(audio_dir.glob("*.midi")).with_suffix(".mp3")
    mp3.write_bytes(b"ID3 fake mp3")
    db = SessionLocal()
    try:
        row = db.get(AudioTrack, uuid.UUID(track["id"]))
        row.converted_storage_path = str(mp3)
        db.commit()
    finally:
        db.close()
    # the track now reports ready
    body = client.get(f"/scores/{pdf_score['id']}/pdf-player", headers=admin["headers"]).json()
    listed = next(t for t in body["audio_tracks"] if t["id"] == track["id"])
    assert listed["ready"] is True
    r = client.get(
        f"/scores/{pdf_score['id']}/audio-tracks/{track['id']}/download",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.content == b"ID3 fake mp3"


def test_retry_midi_track(client, admin, library, pdf_score, make_user, enqueued_conversions):
    midi = _add_track(
        client, admin["headers"], pdf_score["id"], "b.mid", MIDI_BYTES, "audio/midi"
    ).json()
    mp3 = _add_track(
        client, admin["headers"], pdf_score["id"], "a.mp3", MP3_BYTES, "audio/mpeg"
    ).json()
    # only MIDI tracks are convertible
    r = client.post(
        f"/scores/{pdf_score['id']}/audio-tracks/{mp3['id']}/retry", headers=admin["headers"]
    )
    assert r.status_code == 409, r.text
    # manager+ only
    guest = _add_guest(client, admin, library, make_user)
    r = client.post(
        f"/scores/{pdf_score['id']}/audio-tracks/{midi['id']}/retry", headers=guest["headers"]
    )
    assert r.status_code == 403, r.text
    # a retry re-enqueues the conversion and reports not-ready
    n = len(enqueued_conversions)
    r = client.post(
        f"/scores/{pdf_score['id']}/audio-tracks/{midi['id']}/retry", headers=admin["headers"]
    )
    assert r.status_code == 200, r.text
    assert r.json()["ready"] is False
    assert len(enqueued_conversions) == n + 1


def _fake_mscore(tmp_path, monkeypatch, body: str):
    from lemoncello.config import settings

    mscore = tmp_path / "fake-mscore"
    mscore.write_text(body)
    mscore.chmod(0o755)
    monkeypatch.setattr(settings, "mscore_path", str(mscore))


def test_convert_audio_track_success(client, admin, pdf_score, tmp_path, monkeypatch):
    from lemoncello.conversion import convert_audio_track
    from lemoncello.db import SessionLocal
    from lemoncello.models import AudioTrack

    fake_body = (
        '#!/bin/sh\nout=""\n'
        'while [ $# -gt 0 ]; do case "$1" in -o) out="$2"; shift 2;; *) shift;; esac; done\n'
        '[ -n "$out" ] && printf "ID3fake" > "$out"\n'
    )
    _fake_mscore(tmp_path, monkeypatch, fake_body)
    track = _add_track(
        client, admin["headers"], pdf_score["id"], "b.mid", MIDI_BYTES, "audio/midi"
    ).json()
    convert_audio_track(uuid.UUID(track["id"]))
    db = SessionLocal()
    try:
        row = db.get(AudioTrack, uuid.UUID(track["id"]))
        assert row.converted_storage_path is not None
        assert Path(row.converted_storage_path).read_bytes() == b"ID3fake"
        assert row.conversion_error is None
    finally:
        db.close()
    r = client.get(
        f"/scores/{pdf_score['id']}/audio-tracks/{track['id']}/download",
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.content == b"ID3fake"


def test_convert_audio_track_failure_sets_readable_error(
    client, admin, pdf_score, tmp_path, monkeypatch
):
    from lemoncello.conversion import convert_audio_track
    from lemoncello.db import SessionLocal
    from lemoncello.models import AudioTrack

    # fake mscore that exits 0 but produces no output (MuseScore fails silently)
    _fake_mscore(tmp_path, monkeypatch, "#!/bin/sh\nexit 0\n")
    track = _add_track(
        client, admin["headers"], pdf_score["id"], "b.mid", MIDI_BYTES, "audio/midi"
    ).json()
    convert_audio_track(uuid.UUID(track["id"]))
    db = SessionLocal()
    try:
        row = db.get(AudioTrack, uuid.UUID(track["id"]))
        assert row.converted_storage_path is None
        assert row.conversion_error and "no output" in row.conversion_error
    finally:
        db.close()
    body = client.get(f"/scores/{pdf_score['id']}/pdf-player", headers=admin["headers"]).json()
    listed = next(t for t in body["audio_tracks"] if t["id"] == track["id"])
    assert listed["ready"] is False
    assert listed["error"] and "no output" in listed["error"]
    r = client.get(
        f"/scores/{pdf_score['id']}/audio-tracks/{track['id']}/download",
        headers=admin["headers"],
    )
    assert r.status_code == 409 and "conversion failed" in r.json()["detail"]


def test_audio_file_as_additional_source_of_pdf_score(client, admin, pdf_score):
    """An MP3 can also be attached as a source file of an existing PDF score; the
    pdf-player routing is unaffected (source PDF still displayed)."""
    r = client.post(
        f"/scores/{pdf_score['id']}/source_files",
        files={"file": ("theme.mp3", MP3_BYTES, "audio/mpeg")},
        headers=admin["headers"],
    )
    assert r.status_code == 201, r.text
    score = r.json()
    assert any(f["format"] == "mp3" for f in score["source_files"])
    body = client.get(f"/scores/{pdf_score['id']}/pdf-player", headers=admin["headers"]).json()
    assert body["has_pdf"] is True
    assert body["pdf_file_id"] == pdf_score["source_files"][0]["id"]
