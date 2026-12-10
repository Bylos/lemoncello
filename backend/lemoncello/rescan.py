"""Library-wide regeneration of derived files (shared by the API and `lemoncello rescan`).

Derived files are a regenerable cache of the originals: a rescan deletes them and
re-queues the conversion. Custom (user-uploaded) thumbnails are preserved, and
metadata/tags/playback settings are untouched. Returns (total scores, enqueued).
"""

from pathlib import Path

from sqlalchemy.orm import Session

from lemoncello import worker
from lemoncello.conversion import CONVERTIBLE_FORMATS, CUSTOM_THUMBNAIL_PREFIX
from lemoncello.models import DerivedKind, Score, ScoreStatus, SourceFormat


def has_convertible_source(score: Score) -> bool:
    return any(SourceFormat(f.format) in CONVERTIBLE_FORMATS for f in score.source_files)


def rescan_scores(db: Session, scores: list[Score]) -> tuple[int, int]:
    """Delete the derived files of `scores` and re-queue their conversion.

    The caller is responsible for committing/permissions. Enqueues happen after the
    commit so a crash mid-rescan leaves consistent rows.
    """
    enqueued = 0
    for score in scores:
        for derived in list(score.derived_files):
            if derived.kind == DerivedKind.thumbnail and (
                derived.generator_version or ""
            ).startswith(CUSTOM_THUMBNAIL_PREFIX):
                continue
            Path(derived.storage_path).unlink(missing_ok=True)
            db.delete(derived)
        if has_convertible_source(score):
            score.status = ScoreStatus.pending
            enqueued += 1
        else:
            score.status = ScoreStatus.ready
    db.commit()
    for score in scores:
        if has_convertible_source(score):
            worker.enqueue_conversion(score.id)
    return len(scores), enqueued
