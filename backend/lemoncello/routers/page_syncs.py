"""Audio <-> PDF page sync markers (M8): which PDF page starts at which position of an
audio track. Readable by any user with access to the score, writable at standard level
(like audio-track management). Deleting an audio track cascades to its markers, so no
orphan marker can pollute the database.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from lemoncello.deps import get_current_user, get_db
from lemoncello.models import AudioTrack, PageSync, Score, User, UserLevel
from lemoncello.routers.scores import get_score_with_access
from lemoncello.schemas import PageSyncOut, PageSyncUpsert

router = APIRouter(tags=["page-syncs"])


def _get_track(score: Score, track_id: uuid.UUID, db: Session) -> AudioTrack:
    track = db.get(AudioTrack, track_id)
    if track is None or track.score_id != score.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audio track not found")
    return track


@router.get("/scores/{score_id}/page-syncs", response_model=list[PageSyncOut])
def list_page_syncs(
    score_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    audio_track_id: uuid.UUID | None = None,
) -> list[PageSyncOut]:
    """All sync markers of a score, optionally filtered by audio track (read access)."""
    score = get_score_with_access(score_id, None, user, db)
    query = db.query(PageSync).filter(PageSync.score_id == score.id)
    if audio_track_id is not None:
        query = query.filter(PageSync.audio_track_id == audio_track_id)
    syncs = query.order_by(PageSync.audio_track_id, PageSync.page_number).all()
    return [PageSyncOut.model_validate(s) for s in syncs]


@router.put("/scores/{score_id}/page-syncs", response_model=PageSyncOut)
def upsert_page_sync(
    score_id: uuid.UUID,
    body: PageSyncUpsert,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PageSyncOut:
    """Create or replace the marker of (audio track, page): an existing marker for the
    same key is moved to ``body.time_seconds``. Standard+ only."""
    score = get_score_with_access(score_id, UserLevel.standard, user, db)
    track = _get_track(score, body.audio_track_id, db)
    sync = db.get(PageSync, (score.id, body.page_number, track.id))
    if sync is None:
        sync = PageSync(
            score_id=score.id,
            page_number=body.page_number,
            audio_track_id=track.id,
            time_seconds=body.time_seconds,
            set_by=user.id,
        )
        db.add(sync)
    else:
        sync.time_seconds = body.time_seconds
        sync.set_by = user.id
    db.commit()
    db.refresh(sync)
    return PageSyncOut.model_validate(sync)


@router.delete(
    "/scores/{score_id}/page-syncs/{audio_track_id}/{page_number}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_page_sync(
    score_id: uuid.UUID,
    audio_track_id: uuid.UUID,
    page_number: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Remove one marker (standard+). 404 when the marker does not exist."""
    score = get_score_with_access(score_id, UserLevel.standard, user, db)
    track = _get_track(score, audio_track_id, db)
    sync = db.get(PageSync, (score.id, page_number, track.id))
    if sync is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sync marker not found")
    db.delete(sync)
    db.commit()
