"""Metadata enrichment (M10): MusicBrainz-backed suggestions for the score's
``title`` and ``composer`` fields — search, field-by-field preview, apply.

Flow: GET ``.../enrichment/search`` (candidates) → GET ``.../enrichment/preview``
(one candidate, proposed values + per-field action) → POST ``.../enrichment/apply``
(the server re-fetches the entity by mbid and enforces the no-silent-overwrite
rule). Standard+ level only (metadata-edit permission). ``genre`` and
``instruments`` stay manual: this flow never touches them, adds no external
link and imports no file.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from lemoncello import musicbrainz
from lemoncello.deps import get_current_user, get_db
from lemoncello.models import Score, User, UserLevel
from lemoncello.routers.scores import get_score_with_access
from lemoncello.schemas import (
    EnrichmentApplyIn,
    EnrichmentCandidate,
    EnrichmentFieldPreview,
    EnrichmentPreviewOut,
    EnrichmentSearchOut,
    ScoreOut,
)

router = APIRouter(tags=["enrichment"])

_ENRICHMENT_FIELDS = ("title", "composer")


def _field_action(current: str | None, proposed: str | None) -> str:
    """What applying the proposed value would do to the field."""
    if not proposed:
        return "none"
    if not current:
        return "fill"
    if current.strip() == proposed.strip():
        return "same"
    return "overwrite"


def _preview_fields(score: Score, title: str | None, composer: str | None) -> dict:
    proposed = {"title": title, "composer": composer}
    return {
        field: EnrichmentFieldPreview(
            current=getattr(score, field),
            proposed=proposed[field],
            action=_field_action(getattr(score, field), proposed[field]),
        )
        for field in _ENRICHMENT_FIELDS
    }


def _mb_error(e: musicbrainz.MusicBrainzError) -> HTTPException:
    return HTTPException(status_code=e.status_code, detail=str(e))


@router.get("/scores/{score_id}/enrichment/search", response_model=EnrichmentSearchOut)
def search_enrichment(
    score_id: uuid.UUID,
    query: str = Query(min_length=1, max_length=200),
    entity_type: musicbrainz.EntityType = "work",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EnrichmentSearchOut:
    """Search MusicBrainz Works (classical) or Recordings (modern).

    The query is passed to MusicBrainz verbatim — its search syntax works
    (e.g. ``moonlight sonata`` or ``composer:beethoven AND work:sonata``).
    """
    get_score_with_access(score_id, UserLevel.standard, user, db)
    try:
        found = musicbrainz.search(entity_type, query)
    except musicbrainz.MusicBrainzError as e:
        raise _mb_error(e) from None
    return EnrichmentSearchOut(
        query=query,
        entity_type=entity_type,
        candidates=[EnrichmentCandidate(**c) for c in found],
    )


@router.get("/scores/{score_id}/enrichment/preview", response_model=EnrichmentPreviewOut)
def preview_enrichment(
    score_id: uuid.UUID,
    mbid: str = Query(min_length=1),
    entity_type: musicbrainz.EntityType = "work",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EnrichmentPreviewOut:
    """Preview one candidate against the score's current values, field by field.

    The entity type is shown with the proposed values so a Work's composer and
    a Recording's performer are never silently confused.
    """
    score = get_score_with_access(score_id, UserLevel.standard, user, db)
    try:
        entity = musicbrainz.fetch_entity(entity_type, mbid)
    except musicbrainz.MusicBrainzError as e:
        raise _mb_error(e) from None
    return EnrichmentPreviewOut(
        mbid=mbid,
        entity_type=entity_type,
        title=entity["title"],
        composer=entity["composer"],
        fields=_preview_fields(score, entity["title"], entity["composer"]),
    )


@router.post("/scores/{score_id}/enrichment/apply", response_model=ScoreOut)
def apply_enrichment(
    score_id: uuid.UUID,
    payload: EnrichmentApplyIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ScoreOut:
    """Apply a previewed suggestion to the score's title/composer fields.

    The entity is re-fetched from MusicBrainz by mbid (client-proposed values
    are never trusted). Empty fields are filled; a non-empty field is
    overwritten only with explicit ``confirm_overwrite``, otherwise 409
    lists the conflicting fields. Identical values and empty proposals are
    skipped. Applied fields are recorded in ``user_fields`` like a manual edit.
    """
    score = get_score_with_access(score_id, UserLevel.standard, user, db)
    requested = [
        field
        for field, flag in (
            ("title", payload.apply_title),
            ("composer", payload.apply_composer),
        )
        if flag
    ]
    if not requested:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Select at least one field to apply",
        )
    try:
        entity = musicbrainz.fetch_entity(payload.entity_type, payload.mbid)
    except musicbrainz.MusicBrainzError as e:
        raise _mb_error(e) from None
    proposed = {"title": entity["title"], "composer": entity["composer"]}

    changes: dict[str, str] = {}
    conflicts: list[str] = []
    for field in requested:
        value = proposed[field]
        action = _field_action(getattr(score, field), value)
        if action == "none" or action == "same":
            continue
        if action == "overwrite" and not payload.confirm_overwrite:
            conflicts.append(field)
        else:
            # "fill" or confirmed "overwrite": value is non-empty here.
            changes[field] = value
    if conflicts:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Field(s) {', '.join(conflicts)} already have a value — "
                "re-apply with explicit overwrite confirmation"
            ),
        )

    user_fields = set(score.metadata_json.get("user_fields") or [])
    for field, value in changes.items():
        setattr(score, field, value)
        user_fields.add(field)
    if changes:
        score.metadata_json = {**score.metadata_json, "user_fields": sorted(user_fields)}
    db.commit()
    db.refresh(score)
    return ScoreOut.model_validate(score)
