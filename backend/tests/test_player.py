"""M3 notation player backend: /scores/{id}/player routing, per-user playback_settings,
and the /soundfont endpoint."""

import uuid
from pathlib import Path

import pytest
from conftest import ALPHATEX_BYTES, MUSICXML_BYTES, PDF_BYTES, capx_bytes, mscz_bytes
from sqlalchemy import select


def _upload(client, headers, library_id, filename, content):
    return client.post(
        f"/libraries/{library_id}/scores/upload",
        files={"file": (filename, content, "application/octet-stream")},
        headers=headers,
    )


def _add_guest(client, admin, library, make_user):
    # M7: a freshly registered user is already a guest and sees unrestricted libraries.
    return make_user()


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


def _make_ready_with_musicxml(score, library, data_dir):
    """Mark an uploaded score ready with a derived musicxml file on disk (no worker)."""
    from lemoncello.db import SessionLocal
    from lemoncello.models import DerivedFile, DerivedKind, Score, ScoreStatus

    score_dir = Path(data_dir) / "libraries" / library["id"] / "scores" / score["id"]
    mxl = score_dir / "score.mxl"
    mxl.write_bytes(b"PK\x03\x04 fake mxl")
    db = SessionLocal()
    try:
        db.add(
            DerivedFile(
                score_id=uuid.UUID(score["id"]),
                kind=DerivedKind.musicxml,
                storage_path=str(mxl),
                generator_version="fake-mscore",
            )
        )
        db.get(Score, uuid.UUID(score["id"])).status = ScoreStatus.ready
        db.commit()
    finally:
        db.close()


# --- /scores/{id}/player ---


def test_player_info_ready_mscz_is_playable(client, admin, library, uploaded_mscz, data_dir):
    _make_ready_with_musicxml(uploaded_mscz, library, data_dir)
    r = client.get(f"/scores/{uploaded_mscz['id']}/player", headers=admin["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["playable"] is True
    assert body["play_file_id"] is not None
    assert body["source_format"] == "mscz"
    assert body["status"] == "ready"
    assert body["title"] == "sonata"
    assert body["library_id"] == library["id"]
    assert body["library_name"] == library["name"]


def test_player_info_pending_mscz_not_playable(client, admin, library, uploaded_mscz):
    r = client.get(f"/scores/{uploaded_mscz['id']}/player", headers=admin["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["playable"] is False
    assert body["play_file_id"] is None
    assert body["status"] == "pending"


def test_player_info_pdf_never_playable_in_notation_player(client, admin, library, uploaded_pdf):
    r = client.get(f"/scores/{uploaded_pdf['id']}/player", headers=admin["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["playable"] is False
    assert body["play_file_id"] is None
    assert body["source_format"] == "pdf"
    assert body["status"] == "ready"


def test_player_info_guitar_pro_is_playable_from_source_file(
    client, admin, library, enqueued_conversions
):
    """GP files are read directly by alphaTab (tablature kept): ready at upload, never
    converted, and the player loads the source file (no derived .mxl)."""
    data = b"\x18FICHIER" + uuid.uuid4().hex.encode() + b"\x00" * 100
    r = _upload(client, admin["headers"], library["id"], "riff.gp5", data)
    assert r.status_code == 201, r.text
    score = r.json()
    assert score["status"] == "ready"
    assert enqueued_conversions == []
    r = client.get(f"/scores/{score['id']}/player", headers=admin["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["playable"] is True
    assert body["source_format"] == "gp5"
    assert body["status"] == "ready"
    # The player loads the GP source file itself, not a derived file.
    assert body["play_file_id"] == score["source_files"][0]["id"]
    assert score["derived_files"] == []


def test_player_info_musicxml_is_playable_from_source_file(
    client, admin, library, enqueued_conversions
):
    """MusicXML files are read directly by alphaTab: ready at upload, never converted,
    and the player loads the source file (no derived .mxl)."""
    r = _upload(client, admin["headers"], library["id"], "etude.musicxml", MUSICXML_BYTES)
    assert r.status_code == 201, r.text
    score = r.json()
    assert score["status"] == "ready"
    assert enqueued_conversions == []
    r = client.get(f"/scores/{score['id']}/player", headers=admin["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["playable"] is True
    assert body["source_format"] == "musicxml"
    assert body["status"] == "ready"
    # The player loads the MusicXML source file itself, not a derived file.
    assert body["play_file_id"] == score["source_files"][0]["id"]
    assert score["derived_files"] == []


def test_player_info_alphatex_is_playable_from_source_file(
    client, admin, library, enqueued_conversions
):
    """alphaTex is read directly by alphaTab: ready at upload, never converted, and
    the player loads the source file."""
    r = _upload(client, admin["headers"], library["id"], "etude.alphatex", ALPHATEX_BYTES)
    assert r.status_code == 201, r.text
    score = r.json()
    assert score["status"] == "ready"
    assert enqueued_conversions == []
    r = client.get(f"/scores/{score['id']}/player", headers=admin["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["playable"] is True
    assert body["source_format"] == "alphatex"
    assert body["play_file_id"] == score["source_files"][0]["id"]
    assert score["derived_files"] == []


def test_player_info_capella_is_playable_from_source_file(
    client, admin, library, enqueued_conversions
):
    """Capella .capx is read directly by alphaTab: ready at upload, never converted,
    and the player loads the source file."""
    r = _upload(client, admin["headers"], library["id"], "etude.capx", capx_bytes())
    assert r.status_code == 201, r.text
    score = r.json()
    assert score["status"] == "ready"
    assert enqueued_conversions == []
    r = client.get(f"/scores/{score['id']}/player", headers=admin["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["playable"] is True
    assert body["source_format"] == "capella"
    assert body["play_file_id"] == score["source_files"][0]["id"]
    assert score["derived_files"] == []


def test_player_info_forbidden_without_grant(client, admin, library, make_user, uploaded_pdf):
    # M7: reads are open on unrestricted libraries; 403 comes from a restricted
    # library without an explicit grant.
    client.patch(
        f"/admin/libraries/{library['id']}/visibility",
        json={"is_restricted": True},
        headers=admin["headers"],
    )
    stranger = make_user()
    r = client.get(f"/scores/{uploaded_pdf['id']}/player", headers=stranger["headers"])
    assert r.status_code == 403


def test_player_info_unknown_score_404(client, admin):
    r = client.get(f"/scores/{uuid.uuid4()}/player", headers=admin["headers"])
    assert r.status_code == 404


# --- playback settings ---


def test_playback_settings_default_empty_for_member(
    client, admin, library, make_user, uploaded_pdf
):
    guest = _add_guest(client, admin, library, make_user)
    r = client.get(f"/scores/{uploaded_pdf['id']}/playback-settings", headers=guest["headers"])
    assert r.status_code == 200, r.text
    assert r.json() == {"tracks": {}, "tempo": 1.0, "zoom": 1.0}


def test_put_and_get_playback_settings(client, admin, library, uploaded_pdf):
    payload = {
        "tracks": {"0": {"mute": True, "solo": False, "volume": 0.5}},
        "tempo": 1.25,
        "zoom": 1.5,
    }
    r = client.put(
        f"/scores/{uploaded_pdf['id']}/playback-settings",
        json=payload,
        headers=admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["tempo"] == 1.25
    r = client.get(f"/scores/{uploaded_pdf['id']}/playback-settings", headers=admin["headers"])
    assert r.status_code == 200
    assert r.json() == payload


def test_playback_settings_upsert_replaces_previous(client, admin, library, uploaded_pdf):
    client.put(
        f"/scores/{uploaded_pdf['id']}/playback-settings",
        json={"tempo": 0.5},
        headers=admin["headers"],
    )
    client.put(
        f"/scores/{uploaded_pdf['id']}/playback-settings",
        json={"tempo": 2.0},
        headers=admin["headers"],
    )
    r = client.get(f"/scores/{uploaded_pdf['id']}/playback-settings", headers=admin["headers"])
    assert r.json()["tempo"] == 2.0


def test_playback_settings_isolated_per_user(client, admin, library, make_user, uploaded_pdf):
    guest = _add_guest(client, admin, library, make_user)
    client.put(
        f"/scores/{uploaded_pdf['id']}/playback-settings",
        json={"tempo": 1.5, "tracks": {"1": {"mute": True, "solo": True, "volume": 0.2}}},
        headers=admin["headers"],
    )
    r = client.get(f"/scores/{uploaded_pdf['id']}/playback-settings", headers=guest["headers"])
    assert r.json() == {"tracks": {}, "tempo": 1.0, "zoom": 1.0}
    client.put(
        f"/scores/{uploaded_pdf['id']}/playback-settings",
        json={"tempo": 0.75},
        headers=guest["headers"],
    )
    r = client.get(f"/scores/{uploaded_pdf['id']}/playback-settings", headers=admin["headers"])
    assert r.json()["tempo"] == 1.5


def test_playback_settings_guest_member_can_write(client, admin, library, make_user, uploaded_pdf):
    guest = _add_guest(client, admin, library, make_user)
    r = client.put(
        f"/scores/{uploaded_pdf['id']}/playback-settings",
        json={"tracks": {"0": {"solo": True}}},
        headers=guest["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["tracks"]["0"]["solo"] is True


def test_playback_settings_forbidden_without_grant(client, admin, library, make_user, uploaded_pdf):
    # M7: restricted library without a grant -> 403 even for reads/writes of own settings
    client.patch(
        f"/admin/libraries/{library['id']}/visibility",
        json={"is_restricted": True},
        headers=admin["headers"],
    )
    stranger = make_user()
    assert (
        client.get(
            f"/scores/{uploaded_pdf['id']}/playback-settings", headers=stranger["headers"]
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"/scores/{uploaded_pdf['id']}/playback-settings",
            json={"tempo": 1.0},
            headers=stranger["headers"],
        ).status_code
        == 403
    )


def test_playback_settings_unknown_score_404(client, admin):
    score_id = uuid.uuid4()
    assert (
        client.get(f"/scores/{score_id}/playback-settings", headers=admin["headers"]).status_code
        == 404
    )
    assert (
        client.put(
            f"/scores/{score_id}/playback-settings", json={}, headers=admin["headers"]
        ).status_code
        == 404
    )


def test_playback_settings_unauthenticated_401(client, uploaded_pdf):
    assert client.get(f"/scores/{uploaded_pdf['id']}/playback-settings").status_code == 401
    assert client.put(f"/scores/{uploaded_pdf['id']}/playback-settings", json={}).status_code == 401


@pytest.mark.parametrize(
    "payload",
    [
        {"tempo": 99.0},
        {"tempo": 0.01},
        {"tracks": {"0": {"volume": -1.0}}},
        {"tracks": {"0": {"mute": "maybe"}}},
        {"zoom": 100.0},
    ],
)
def test_playback_settings_invalid_payload_422(client, admin, library, uploaded_pdf, payload):
    r = client.put(
        f"/scores/{uploaded_pdf['id']}/playback-settings", json=payload, headers=admin["headers"]
    )
    assert r.status_code == 422, r.text


def test_playback_settings_cascade_on_score_delete(client, admin, library, uploaded_pdf):
    client.put(
        f"/scores/{uploaded_pdf['id']}/playback-settings",
        json={"tempo": 1.5},
        headers=admin["headers"],
    )
    assert (
        client.delete(f"/scores/{uploaded_pdf['id']}", headers=admin["headers"]).status_code == 204
    )
    from lemoncello.db import SessionLocal
    from lemoncello.models import PlaybackSetting

    db = SessionLocal()
    try:
        assert (
            db.execute(
                select(PlaybackSetting).where(
                    PlaybackSetting.score_id == uuid.UUID(uploaded_pdf["id"])
                )
            ).scalar_one_or_none()
            is None
        )
    finally:
        db.close()


# --- /soundfont ---


def test_soundfont_requires_auth(client):
    assert client.get("/soundfont").status_code == 401


def test_soundfont_404_when_not_configured(client, admin, monkeypatch):
    from lemoncello.config import settings

    monkeypatch.setattr(settings, "soundfonts_dir", None)
    r = client.get("/soundfont", headers=admin["headers"])
    assert r.status_code == 404
    assert "SOUNDFONTS_DIR" in r.json()["detail"]


def test_soundfont_404_when_dir_has_no_soundfont(client, admin, monkeypatch, tmp_path):
    from lemoncello.config import settings

    monkeypatch.setattr(settings, "soundfonts_dir", str(tmp_path))  # empty dir
    assert client.get("/soundfont", headers=admin["headers"]).status_code == 404


def test_soundfont_serves_file_when_configured(
    client, admin, library, make_user, monkeypatch, tmp_path
):
    from lemoncello.config import settings

    d = tmp_path / "soundfonts"
    d.mkdir()
    (d / "test.sf2").write_bytes(b"RIFF fake soundfont")
    monkeypatch.setattr(settings, "soundfonts_dir", str(d))  # ignore any ambient .env
    r = client.get("/soundfont", headers=admin["headers"])
    assert r.status_code == 200, r.text
    assert r.content == b"RIFF fake soundfont"
    # Any library member (guest) can fetch it for alphaSynth.
    guest = _add_guest(client, admin, library, make_user)
    assert client.get("/soundfont", headers=guest["headers"]).status_code == 200
