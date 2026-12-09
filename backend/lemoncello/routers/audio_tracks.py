"""Audio tracks associated with a score (M4 PDF player): MP3/OGG played by the native
<audio> element, MIDI played by alphaTab for per-track mute/solo (midi_channel_map).

Files live in the score folder under ``audio/`` and are removed with it when the
score is deleted (the DB rows cascade).
"""

import json
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from lemoncello import storage, worker
from lemoncello.deps import get_current_user, get_db
from lemoncello.models import AudioFormat, AudioTrack, LibraryRole, Score, SourceFormat, User
from lemoncello.routers.scores import detect_format, get_score_with_access, save_upload
from lemoncello.schemas import AudioTrackOut, AudioTrackUpdate

router = APIRouter(tags=["audio-tracks"])

_AUDIO_FORMATS = {
    SourceFormat.mp3: AudioFormat.mp3,
    SourceFormat.ogg: AudioFormat.ogg,
    SourceFormat.midi: AudioFormat.midi,
}


def _parse_channel_map(raw: str | None, fmt: AudioFormat) -> dict | None:
    """The midi_channel_map form field is a JSON object; only meaningful for MIDI tracks."""
    if raw is None or not raw.strip():
        return None
    if fmt != AudioFormat.midi:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="midi_channel_map is only valid for a MIDI audio track",
        )
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="midi_channel_map must be a JSON object",
        ) from None
    if not isinstance(value, dict):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="midi_channel_map must be a JSON object",
        )
    return value


def _track_out(track: AudioTrack) -> AudioTrackOut:
    """ready=False while a MIDI track is still being rendered to MP3 by the worker."""
    return AudioTrackOut.from_track(track)


def _unset_other_defaults(db: Session, score: Score, except_id: uuid.UUID) -> None:
    for other in score.audio_tracks:
        if other.id != except_id and other.is_default:
            other.is_default = False


def _audio_dir(score: Score) -> Path:
    audio_dir = storage.score_dir(score.library_id, score.id) / "audio"
    try:
        audio_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Cannot write to storage directory '{audio_dir}': {e}. "
            "Check that DATA_DIR exists and is writable by the app user.",
        ) from None
    return audio_dir


@router.post(
    "/scores/{score_id}/audio-tracks",
    response_model=AudioTrackOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_audio_track(
    score_id: uuid.UUID,
    file: UploadFile = File(...),
    label: str | None = Form(default=None),
    is_default: bool = Form(default=False),
    midi_channel_map: str | None = Form(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AudioTrackOut:
    """Attach an audio file (MP3/OGG/MIDI) to a score. Manager+ only."""
    score = get_score_with_access(score_id, LibraryRole.manager, user, db)
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Missing filename"
        )
    head = await file.read(1024 * 1024)
    detected = detect_format(head, file.filename)
    if detected is None or detected not in _AUDIO_FORMATS:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported audio type: expected MP3, OGG or MIDI",
        )
    fmt = _AUDIO_FORMATS[detected]
    await file.seek(0)
    channel_map = _parse_channel_map(midi_channel_map, fmt)

    track_id = uuid.uuid4()
    dest = _audio_dir(score) / f"{track_id}.{fmt.value}"
    part = Path(f"{dest}.part")
    try:
        save_upload(file, part)
        part.rename(dest)
    except HTTPException:
        part.unlink(missing_ok=True)
        raise
    except Exception:
        part.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Upload failed"
        ) from None

    track = AudioTrack(
        id=track_id,
        score_id=score.id,
        label=(label or Path(file.filename).stem)[:200],
        format=fmt,
        storage_path=str(dest),
        is_default=is_default,
        midi_channel_map=channel_map,
    )
    db.add(track)
    if is_default:
        _unset_other_defaults(db, score, track.id)
    db.commit()
    db.refresh(track)
    if fmt == AudioFormat.midi:
        # alphaTab cannot import raw MIDI: render it to MP3 via the worker, then it
        # plays through the native <audio> element like MP3/OGG tracks.
        worker.enqueue_audio_conversion(track.id)
    return _track_out(track)


@router.get("/scores/{score_id}/audio-tracks", response_model=list[AudioTrackOut])
def list_audio_tracks(
    score_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[AudioTrackOut]:
    score = get_score_with_access(score_id, None, user, db)
    return [_track_out(t) for t in score.audio_tracks]


def _get_track(score: Score, track_id: uuid.UUID, db: Session) -> AudioTrack:
    track = db.get(AudioTrack, track_id)
    if track is None or track.score_id != score.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audio track not found")
    return track


@router.patch("/scores/{score_id}/audio-tracks/{track_id}", response_model=AudioTrackOut)
def update_audio_track(
    score_id: uuid.UUID,
    track_id: uuid.UUID,
    payload: AudioTrackUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AudioTrackOut:
    """Rename a track, set it as default (exclusive) or set its midi_channel_map. Manager+."""
    score = get_score_with_access(score_id, LibraryRole.manager, user, db)
    track = _get_track(score, track_id, db)
    data = payload.model_dump(exclude_unset=True)
    if (
        "midi_channel_map" in data
        and data["midi_channel_map"] is not None
        and track.format != AudioFormat.midi
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="midi_channel_map is only valid for a MIDI audio track",
        )
    for field, value in data.items():
        setattr(track, field, value)
    if payload.is_default:
        _unset_other_defaults(db, score, track.id)
    db.commit()
    db.refresh(track)
    return _track_out(track)


@router.delete("/scores/{score_id}/audio-tracks/{track_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_audio_track(
    score_id: uuid.UUID,
    track_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    score = get_score_with_access(score_id, LibraryRole.manager, user, db)
    track = _get_track(score, track_id, db)
    path = Path(track.storage_path)
    db.delete(track)
    db.commit()
    path.unlink(missing_ok=True)


@router.post("/scores/{score_id}/audio-tracks/{track_id}/retry", response_model=AudioTrackOut)
def retry_audio_track(
    score_id: uuid.UUID,
    track_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AudioTrackOut:
    """Re-queue the MIDI -> MP3 rendering of a track (manager+). Useful for tracks
    uploaded before the conversion was wired, or after a failed conversion."""
    score = get_score_with_access(score_id, LibraryRole.manager, user, db)
    track = _get_track(score, track_id, db)
    if track.format != AudioFormat.midi:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Only MIDI tracks need conversion"
        )
    if track.converted_storage_path and Path(track.converted_storage_path).is_file():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Track is already ready")
    track.conversion_error = None
    db.commit()
    db.refresh(track)
    worker.enqueue_audio_conversion(track.id)
    return _track_out(track)


@router.get("/scores/{score_id}/audio-tracks/{track_id}/download")
def download_audio_track(
    score_id: uuid.UUID,
    track_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    """Serve the playable audio file (the browser <audio> element fetches it with the
    Bearer token). Any library member. MIDI tracks are served as their MP3 rendering
    once the worker has produced it (409 while pending)."""
    score = get_score_with_access(score_id, None, user, db)
    track = _get_track(score, track_id, db)
    if track.format == AudioFormat.midi:
        if track.conversion_error:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"MIDI->MP3 conversion failed: {track.conversion_error}",
            )
        if not track.converted_storage_path:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="MIDI track is still being converted to MP3 — retry in a moment",
            )
        path = Path(track.converted_storage_path)
        ext = "mp3"
    else:
        path = Path(track.storage_path)
        ext = track.format.value
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Audio file missing on disk"
        )
    safe_label = "".join(c for c in track.label if c not in '/\\:"*<>?|') or "audio"
    return FileResponse(path, filename=f"{safe_label}.{ext}")
