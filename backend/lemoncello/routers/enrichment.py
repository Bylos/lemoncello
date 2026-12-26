"""Metadata enrichment (M10): MusicBrainz-backed suggestions for the score's
``title``, ``composer`` and (Recordings only) ``genre`` fields, plus the album
cover as custom thumbnail — search, field-by-field preview, apply.

Modern (Recording) flow, single step: the search sends every piece of
information already known about the song — the title (user field, editable in
the UI, up to the first comma of the input) plus the known artist (hint typed
after the comma, user's ``composer`` field, or composer extracted from the
original file), resolved server-side to its MBID via MusicBrainz's fuzzy
artist search and applied as an ``arid:`` constraint (a raw ``artistname:``
phrase would need the exact punctuation: « Blink 182 » matches nothing while
the artist is « blink‐182 »), with fallbacks (title alone, then free text).
The results come back **sorted by artist, then by recording**, tagged by
variant (album/single/live/remix/...) with the album name, so the user can
pick the right version. Classical (Work) flow: single verbatim work search.

Preview (GET ``.../enrichment/preview``) shows the proposed values field by
field plus the album name, the release-group genres and the canonical cover
URL. Apply (POST ``.../enrichment/apply``) re-fetches the entity by mbid (client
values are never trusted) and enforces the no-silent-overwrite rule on fields
and on the custom thumbnail. Standard+ level only (metadata-edit permission);
``instruments`` stays manual; no external link is stored.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from lemoncello import musicbrainz
from lemoncello.deps import get_current_user, get_db
from lemoncello.models import Score, User, UserLevel
from lemoncello.routers.scores import (
    fetch_url_thumbnail,
    get_score_with_access,
    has_custom_thumbnail,
)
from lemoncello.schemas import (
    EnrichmentApplyIn,
    EnrichmentApplyOut,
    EnrichmentCandidate,
    EnrichmentFieldPreview,
    EnrichmentPreviewOut,
    EnrichmentSearchOut,
    ScoreOut,
)

router = APIRouter(tags=["enrichment"])

_ENRICHMENT_FIELDS = ("title", "composer", "genre")


def _field_action(current: str | None, proposed: str | None) -> str:
    """What applying the proposed value would do to the field."""
    if not proposed:
        return "none"
    if not current:
        return "fill"
    if current.strip() == proposed.strip():
        return "same"
    return "overwrite"


def _preview_fields(score: Score, proposed: dict) -> dict:
    return {
        field: EnrichmentFieldPreview(
            current=getattr(score, field),
            proposed=proposed.get(field),
            action=_field_action(getattr(score, field), proposed.get(field)),
        )
        for field in _ENRICHMENT_FIELDS
    }


def _mb_error(e: musicbrainz.MusicBrainzError) -> HTTPException:
    return HTTPException(status_code=e.status_code, detail=str(e))


def _known_artist(score: Score) -> str | None:
    """Every artist name already known for this score: the user's ``composer``
    field first, then the composer extracted from the original file (stored in
    ``metadata.extracted`` by the upload/conversion pipeline)."""
    if score.composer and score.composer.strip():
        return score.composer.strip()
    extracted = (score.metadata_json or {}).get("extracted") or {}
    artist = extracted.get("composer")
    return artist.strip() if isinstance(artist, str) and artist.strip() else None


@router.get("/scores/{score_id}/enrichment/search", response_model=EnrichmentSearchOut)
def search_enrichment(
    score_id: uuid.UUID,
    query: str = Query(min_length=1, max_length=200),
    entity_type: musicbrainz.EntityType = "work",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EnrichmentSearchOut:
    """Search MusicBrainz Works (classical, verbatim query) or Recordings
    (modern). For Recordings the search sends all the information already
    known about the song — the title (up to the first comma of the input) plus
    the known artist (hint typed after the comma, user ``composer`` field, or
    composer extracted from the original file), resolved server-side to its
    MBID via MusicBrainz's fuzzy artist search and applied as an ``arid:``
    constraint, with fallbacks (title alone, then free text) when a step
    returns nothing. Candidates come back tagged by variant
    (album/single/live/remix/...), sorted by artist then recording title, each
    with its album name to verify the source; ``artist_filter`` echoes the
    canonical name of the artist the search was constrained to."""
    score = get_score_with_access(score_id, UserLevel.standard, user, db)
    known_artist = _known_artist(score) if entity_type == "recording" else None
    try:
        found, used_artist = musicbrainz.search(entity_type, query, known_artist)
    except musicbrainz.MusicBrainzError as e:
        raise _mb_error(e) from None
    return EnrichmentSearchOut(
        query=query,
        entity_type=entity_type,
        artist_filter=used_artist,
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

    Recordings also expose the album name, the release-group genres and the
    canonical cover URL, so the user can verify the source before applying.
    The entity type is shown with the proposed values so a Work's composer and
    a Recording's performer are never silently confused.
    """
    score = get_score_with_access(score_id, UserLevel.standard, user, db)
    try:
        entity = musicbrainz.fetch_entity(entity_type, mbid)
    except musicbrainz.MusicBrainzError as e:
        raise _mb_error(e) from None
    cover_action = None
    if entity_type == "recording":
        if not entity.get("cover_url"):
            cover_action = "none"
        else:
            cover_action = "overwrite" if has_custom_thumbnail(score) else "fill"
    return EnrichmentPreviewOut(
        mbid=mbid,
        entity_type=entity_type,
        title=entity["title"],
        composer=entity["composer"],
        disambiguation=entity.get("disambiguation"),
        variant=entity.get("variant"),
        album=entity.get("album"),
        album_date=entity.get("album_date"),
        genre=entity.get("genre"),
        cover_url=entity.get("cover_url"),
        cover_action=cover_action,
        fields=_preview_fields(
            score,
            {
                "title": entity["title"],
                "composer": entity["composer"],
                "genre": entity.get("genre"),
            },
        ),
    )


@router.post("/scores/{score_id}/enrichment/apply", response_model=EnrichmentApplyOut)
def apply_enrichment(
    score_id: uuid.UUID,
    payload: EnrichmentApplyIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EnrichmentApplyOut:
    """Apply a previewed suggestion to the score.

    The entity is re-fetched from MusicBrainz by mbid (client-proposed values
    are never trusted). Empty fields are filled; a non-empty field — or an
    existing custom thumbnail for the cover — is overwritten only with
    explicit ``confirm_overwrite``, otherwise 409 lists the conflicts before
    any side effect. Identical values and empty proposals are skipped. Applied
    fields are recorded in ``user_fields`` like a manual edit. Non-fatal
    problems (e.g. no cover available) are returned as notes.
    """
    score = get_score_with_access(score_id, UserLevel.standard, user, db)
    requested = [
        field
        for field, flag in (
            ("title", payload.apply_title),
            ("composer", payload.apply_composer),
            ("genre", payload.apply_genre),
        )
        if flag
    ]
    if not requested and not payload.apply_cover:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Select at least one field to apply",
        )
    try:
        entity = musicbrainz.fetch_entity(payload.entity_type, payload.mbid)
    except musicbrainz.MusicBrainzError as e:
        raise _mb_error(e) from None
    proposed = {
        "title": entity["title"],
        "composer": entity["composer"],
        "genre": entity.get("genre"),
    }

    changes: dict[str, str] = {}
    conflicts: list[str] = []
    for field in requested:
        value = proposed[field]
        action = _field_action(getattr(score, field), value)
        if action in ("none", "same"):
            continue
        if action == "overwrite" and not payload.confirm_overwrite:
            conflicts.append(field)
        else:
            # "fill" or confirmed "overwrite": value is non-empty here.
            changes[field] = value

    notes: list[str] = []
    cover_url = entity.get("cover_url") if payload.apply_cover else None
    if payload.apply_cover:
        if not cover_url:
            notes.append("No cover art available for this release-group")
        elif has_custom_thumbnail(score) and not payload.confirm_overwrite:
            conflicts.append("cover")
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
    if cover_url:
        try:
            fetch_url_thumbnail(
                db,
                score,
                cover_url,
                f"coverartarchive:{entity.get('release_group_mbid') or payload.mbid}",
            )
        except HTTPException as e:
            notes.append(f"Cover not applied: {e.detail}")
    db.commit()
    db.refresh(score)
    return EnrichmentApplyOut(score=ScoreOut.model_validate(score), notes=notes)
