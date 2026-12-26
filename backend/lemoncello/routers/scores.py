"""Scores: upload of source files, metadata CRUD, paginated listing, conversion control."""

import hashlib
import io
import re
import shutil
import urllib.request
import uuid
import zipfile
from pathlib import Path
from typing import Literal

import magic
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from pydantic import ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from lemoncello import storage, worker
from lemoncello.config import settings
from lemoncello.conversion import (
    ALPHATAB_NATIVE_FORMATS,
    CONVERTIBLE_FORMATS,
    CUSTOM_THUMBNAIL_PREFIX,
    PDF_EXPORTABLE_FORMATS,
    extract_embedded_metadata,
    replace_derived,
)
from lemoncello.deps import (
    get_current_user,
    get_db,
    require_library_access,
)
from lemoncello.images import THUMBNAIL_HEIGHT, save_image_bytes, sniff_image_mime
from lemoncello.models import (
    DerivedFile,
    DerivedKind,
    Library,
    LibraryUserGrant,
    PlaybackSetting,
    Score,
    ScoreStatus,
    SourceFile,
    SourceFormat,
    User,
    UserLevel,
)
from lemoncello.rescan import has_convertible_source, rescan_scores
from lemoncello.schemas import (
    AudioTrackOut,
    DownloadOption,
    DownloadOptionsOut,
    PaginatedScores,
    PdfExportOut,
    PlaybackSettings,
    RescanOut,
    ScoreOut,
    ScorePdfOut,
    ScorePlayerOut,
    ScoreUpdate,
)

router = APIRouter(tags=["scores"])

_CHUNK_SIZE = 1024 * 1024

# Real MIME types (python-magic) accepted per format.
_MIME_FORMATS: dict[str, SourceFormat] = {
    "application/pdf": SourceFormat.pdf,
    "audio/mpeg": SourceFormat.mp3,
    "audio/ogg": SourceFormat.ogg,
    "application/ogg": SourceFormat.ogg,
    "audio/midi": SourceFormat.midi,
    "audio/x-midi": SourceFormat.midi,
    "application/x-midi": SourceFormat.midi,
    "audio/mid": SourceFormat.midi,
}

# Formats whose container is a ZIP, distinguished by their content.
_ZIP_FORMATS = {SourceFormat.mscz, SourceFormat.gpx}
# Formats python-magic cannot identify: accepted only with a matching extension.
# GP3/GP4 are the same binary family as GP ("gp"); GP5 and the ZIP-based GP6+ (.gp/.gpx)
# have their own handling above. .mxl/.musicxml are accepted by extension when the
# header is not a readable archive (large files) — same limitation as large .mscz.
_OPAQUE_FORMATS = {
    "gp": SourceFormat.gp,
    "gp3": SourceFormat.gp,
    "gp4": SourceFormat.gp,
    "gp5": SourceFormat.gp5,
    "mxl": SourceFormat.musicxml,
    "musicxml": SourceFormat.musicxml,
    "capx": SourceFormat.capella,
}

# MIME types libmagic reports for XML documents: XML-based score formats (MusicXML,
# raw Capella CapXML) are only distinguishable from any other XML by sniffing their
# root markers (detect_format).
_XML_MIMES = frozenset(
    {
        "text/xml",
        "application/xml",
        "application/vnd.recordare.musicxml+xml",
        "application/vnd.recordare.musicxml",
    }
)

# alphaTex is plain text whose meta commands start a line with a backslash
# (\\title "...", \\tempo 120, ...): sniffing a known command identifies the format
# without accepting arbitrary text files.
_ALPHATEX_META_RE = re.compile(
    rb"(?m)^[ \t]*\\(title|subtitle|artist|album|words|music|copyright|instructions"
    rb"|notices|tab|tempo|capo|tuning|track|staff|instrument|clef|key|timesignature)\b"
)


def detect_format(head: bytes, filename: str) -> SourceFormat | None:
    """Map real file content (python-magic) to a SourceFormat, None if not recognized."""
    mime = magic.from_buffer(head, mime=True)
    if mime in _MIME_FORMATS:
        return _MIME_FORMATS[mime]
    # ZIP-based formats (mscz, gpx, mxl, capx): trust the container, not the exact
    # MIME string, which varies across libmagic versions (application/zip,
    # x-zip-compressed, octet-stream…).
    if "zip" in mime or zipfile.is_zipfile(io.BytesIO(head)):
        return _detect_zip_format(head)
    ext = Path(filename).suffix.lower().lstrip(".")
    # XML-based score formats (MusicXML, raw Capella CapXML): libmagic only reports
    # a generic XML MIME type, so sniff root markers — an unrelated .xml file must
    # not be accepted as a score.
    if mime in _XML_MIMES or ext in ("musicxml", "xml", "capx"):
        if b"score-partwise" in head or b"score-timewise" in head:
            return SourceFormat.musicxml
        if b"<gallery" in head or b"<pageObjects" in head:
            return SourceFormat.capella
        if ext == "musicxml" and mime == "application/octet-stream":
            # Binary content renamed .musicxml (e.g. a large .mxl whose central
            # directory is beyond the header): trust the extension-specific suffix.
            return SourceFormat.musicxml
        # else fall through: maybe an opaque binary with a known extension.
    # alphaTex is plain text with backslash meta commands (official extension .atex):
    # sniff a known command — arbitrary text files must not be accepted as scores.
    if mime.startswith("text/") or ext in ("alphatex", "atex"):
        if _ALPHATEX_META_RE.search(head):
            return SourceFormat.alphatex
        if mime.startswith("text/"):
            return None
    if mime == "application/octet-stream":
        return _OPAQUE_FORMATS.get(ext)
    return None


def _detect_zip_format(head: bytes) -> SourceFormat | None:
    try:
        with zipfile.ZipFile(io.BytesIO(head)) as zf:
            names = set(zf.namelist())
            container = (
                zf.read("META-INF/container.xml") if "META-INF/container.xml" in names else b""
            )
            score_xml = b""
            if "score.xml" in names:
                with zf.open("score.xml") as entry:
                    score_xml = entry.read(4096)
    except zipfile.BadZipFile:
        return None
    # Unambiguous container declarations first.
    if b"vnd.recordare.musicxml" in container:
        return SourceFormat.musicxml
    if any(n.endswith(".mscz") for n in names) or b".mscz" in container:
        return SourceFormat.mscz
    if any(n.endswith("score.gpif") or n.startswith("Content/") for n in names):
        return SourceFormat.gpx
    # A score.xml entry is either a compressed MusicXML (.mxl — MuseScore writes a
    # container without media-type) or a Capella .capx: sniff the document root to
    # tell them apart (MusicXML root is score-partwise, CapXML root is <score>).
    if score_xml:
        if b"score-partwise" in score_xml or b"score-timewise" in score_xml:
            return SourceFormat.musicxml
        if b"<score" in score_xml:
            return SourceFormat.capella
    if container and (b'.musicxml"' in container or b'.xml"' in container):
        return SourceFormat.musicxml
    if "META-INF/container.xml" in names:
        # Legacy fallback: any other container.xml zip was classified as mscz.
        return SourceFormat.mscz
    return None


def save_upload(file: UploadFile, dest: Path) -> tuple[str, int]:
    """Stream the upload to dest, returning (sha256 hex, size in bytes)."""
    digest = hashlib.sha256()
    size = 0
    with dest.open("wb") as out:
        while True:
            chunk = file.file.read(_CHUNK_SIZE)
            if not chunk:
                break
            size += len(chunk)
            if size > settings.max_upload_bytes:
                out.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail=f"File exceeds the {settings.max_upload_bytes} bytes limit",
                )
            digest.update(chunk)
            out.write(chunk)
    return digest.hexdigest(), size


def _check_duplicate(db: Session, library_id: uuid.UUID, checksum: str) -> Score | None:
    return db.execute(
        select(Score)
        .join(SourceFile, SourceFile.score_id == Score.id)
        .where(Score.library_id == library_id, SourceFile.checksum_sha256 == checksum)
    ).scalar_one_or_none()


def _score_out(score: Score) -> ScoreOut:
    return ScoreOut.model_validate(score)


def _ensure_score_dir(score_path: Path) -> None:
    """Create the score folder, raising a readable 500 if storage is not writable."""
    try:
        score_path.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Cannot write to storage directory '{score_path}': {e}. "
            "Check that DATA_DIR exists and is writable by the app user.",
        ) from None


def _split_csv(value: str | None) -> list[str]:
    if not value:
        return []
    return [x.strip() for x in value.split(",") if x.strip()]


@router.post(
    "/libraries/{library_id}/scores/upload",
    response_model=ScoreOut,
    status_code=status.HTTP_201_CREATED,
)
async def upload_score(
    library_id: uuid.UUID,
    file: UploadFile,
    title: str | None = Form(default=None),
    composer: str | None = Form(default=None),
    arranger: str | None = Form(default=None),
    genre: str | None = Form(default=None),
    instruments: str | None = Form(default=None),
    tags: str | None = Form(default=None),
    difficulty: int | None = Form(default=None),
    ctx: tuple[User, Session, Library] = Depends(
        require_library_access(min_level=UserLevel.standard)
    ),
) -> ScoreOut:
    user, db, library = ctx
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Missing filename"
        )

    # Peek at the first bytes for real MIME-type detection.
    head = await file.read(_CHUNK_SIZE)
    fmt = detect_format(head, file.filename)
    if fmt is None:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported or mismatched file type",
        )
    await file.seek(0)

    user_fields = [
        name
        for name, value in (
            ("title", title),
            ("composer", composer),
            ("arranger", arranger),
            ("genre", genre),
            ("instruments", instruments),
            ("tags", tags),
            ("difficulty", difficulty),
        )
        if value not in (None, "", [], 0)
    ]
    score = Score(
        library_id=library.id,
        title=title or Path(file.filename).stem,
        composer=composer or None,
        arranger=arranger or None,
        genre=genre or None,
        instruments=_split_csv(instruments),
        tags=_split_csv(tags),
        difficulty=difficulty,
        metadata_json={"user_fields": user_fields},
        # Notation formats go through the conversion worker; the others are ready as-is.
        status=(ScoreStatus.pending if fmt in CONVERTIBLE_FORMATS else ScoreStatus.ready),
    )
    db.add(score)
    db.flush()

    score_path = storage.score_dir(library.id, score.id)
    try:
        _ensure_score_dir(score_path)
    except HTTPException:
        db.rollback()
        raise
    dest = score_path / f"original.{fmt.value}"
    part = score_path / f"original.{fmt.value}.part"
    try:
        checksum, size = save_upload(file, part)
        existing = _check_duplicate(db, library.id, checksum)
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Duplicate of score {existing.id} (SHA-256 match)",
            )
        part.rename(dest)
        # Pre-fill from the file itself what the user left empty; the conversion
        # worker fills the rest later without ever overwriting user-provided fields.
        embedded = extract_embedded_metadata(dest, fmt)
        if "title" not in user_fields and embedded.get("title"):
            score.title = embedded["title"]
        if "composer" not in user_fields and embedded.get("composer") and not score.composer:
            score.composer = embedded["composer"]
    except HTTPException:
        shutil.rmtree(score_path, ignore_errors=True)
        db.rollback()
        raise
    except Exception:
        shutil.rmtree(score_path, ignore_errors=True)
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Upload failed"
        ) from None

    source_file = SourceFile(
        score_id=score.id,
        format=fmt,
        storage_path=str(dest),
        checksum_sha256=checksum,
        filename_original=file.filename,
        size_bytes=size,
        uploaded_by=user.id,
    )
    db.add(source_file)
    db.commit()
    db.refresh(score)
    if fmt in CONVERTIBLE_FORMATS:
        worker.enqueue_conversion(score.id)
    return _score_out(score)


@router.post(
    "/scores/{score_id}/source_files", response_model=ScoreOut, status_code=status.HTTP_201_CREATED
)
async def add_source_file(
    score_id: uuid.UUID,
    file: UploadFile,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ScoreOut:
    score = db.get(Score, score_id)
    if score is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Score not found")
    # Reuse the library access check with the score's library.
    dep = require_library_access(min_level=UserLevel.standard)
    _, db, _library = dep(score.library_id, user, db)

    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Missing filename"
        )
    head = await file.read(_CHUNK_SIZE)
    fmt = detect_format(head, file.filename)
    if fmt is None:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported or mismatched file type",
        )
    await file.seek(0)

    score_path = storage.score_dir(score.library_id, score.id)
    _ensure_score_dir(score_path)
    dest = score_path / f"original.{fmt.value}"
    if dest.exists():
        dest = score_path / f"{uuid.uuid4().hex}.{fmt.value}"
    part = Path(f"{dest}.part")
    checksum, size = save_upload(file, part)
    existing = _check_duplicate(db, score.library_id, checksum)
    if existing is not None:
        part.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Duplicate of score {existing.id} (SHA-256 match)",
        )
    part.rename(dest)
    db.add(
        SourceFile(
            score_id=score.id,
            format=fmt,
            storage_path=str(dest),
            checksum_sha256=checksum,
            filename_original=file.filename,
            size_bytes=size,
            uploaded_by=user.id,
        )
    )
    if score.status in (ScoreStatus.pending, ScoreStatus.failed):
        score.status = ScoreStatus.pending if fmt in CONVERTIBLE_FORMATS else ScoreStatus.ready
    db.commit()
    db.refresh(score)
    if fmt in CONVERTIBLE_FORMATS:
        worker.enqueue_conversion(score.id)
    return _score_out(score)


def _visible_library_ids(db: Session, user: User) -> list[uuid.UUID] | None:
    """None means 'all libraries' (admin). Others: unrestricted libraries plus
    restricted libraries where the user holds an explicit grant (M7)."""
    if user.level == UserLevel.admin:
        return None
    rows = (
        db.execute(
            select(Library.id).where(
                or_(
                    Library.is_restricted.is_(False),
                    select(LibraryUserGrant.library_id)
                    .where(
                        LibraryUserGrant.library_id == Library.id,
                        LibraryUserGrant.user_id == user.id,
                    )
                    .exists(),
                )
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


_SORT_FIELDS = {
    "title": Score.title,
    "composer": Score.composer,
    "created_at": Score.created_at,
    "updated_at": Score.updated_at,
    "duration_seconds": Score.duration_seconds,
    "status": Score.status,
}


def _list_scores(
    db: Session,
    user: User,
    library_id: uuid.UUID | None,
    meta: str | None,
    q: str | None,
    score_status: ScoreStatus | None,
    sort: str,
    order: str,
    page: int,
    page_size: int,
) -> PaginatedScores:
    visible = _visible_library_ids(db, user)
    if visible is not None and not visible:
        return PaginatedScores(items=[], total=0, page=page, page_size=page_size)
    stmt = select(Score)
    if visible is not None:
        stmt = stmt.where(Score.library_id.in_(visible))
    if library_id is not None:
        if visible is not None and library_id not in visible:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="No access to this library"
            )
        stmt = stmt.where(Score.library_id == library_id)
    if meta:
        # Single genre/tag/instrument filter, same substring mechanism as `q`:
        # case-insensitive ILIKE '%…%' on the genre column and on the joined
        # tags/instruments arrays.
        like = f"%{meta}%"
        stmt = stmt.where(
            or_(
                Score.genre.ilike(like),
                func.array_to_string(Score.tags, " ").ilike(like),
                func.array_to_string(Score.instruments, " ").ilike(like),
            )
        )
    if score_status is not None:
        stmt = stmt.where(Score.status == score_status)
    if q:
        stmt = stmt.where(or_(Score.title.ilike(f"%{q}%"), Score.composer.ilike(f"%{q}%")))

    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()

    sort_col = _SORT_FIELDS.get(sort, Score.title)
    stmt = stmt.order_by(sort_col.desc() if order == "desc" else sort_col.asc())
    stmt = stmt.offset((page - 1) * page_size).limit(page_size)
    items = db.execute(stmt).scalars().all()
    return PaginatedScores(
        items=[_score_out(s) for s in items], total=total, page=page, page_size=page_size
    )


@router.get("/scores", response_model=PaginatedScores)
def list_scores(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    view: Literal["list", "grid"] = Query(default="grid"),
    library_id: uuid.UUID | None = None,
    meta: str | None = None,
    q: str | None = None,
    status: ScoreStatus | None = None,
    sort: Literal[
        "title", "composer", "created_at", "updated_at", "duration_seconds", "status"
    ] = "title",
    order: Literal["asc", "desc"] = "asc",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PaginatedScores:
    return _list_scores(db, user, library_id, meta, q, status, sort, order, page, page_size)


@router.get("/libraries/{library_id}/scores", response_model=PaginatedScores)
def list_library_scores(
    library_id: uuid.UUID,
    ctx: tuple[User, Session, Library] = Depends(require_library_access()),
    view: Literal["list", "grid"] = Query(default="grid"),
    meta: str | None = None,
    q: str | None = None,
    status: ScoreStatus | None = None,
    sort: Literal[
        "title", "composer", "created_at", "updated_at", "duration_seconds", "status"
    ] = "title",
    order: Literal["asc", "desc"] = "asc",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PaginatedScores:
    user, db, _library = ctx
    return _list_scores(db, user, library_id, meta, q, status, sort, order, page, page_size)


@router.get("/scores/{score_id}", response_model=ScoreOut)
def get_score(
    score_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ScoreOut:
    score = db.get(Score, score_id)
    if score is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Score not found")
    dep = require_library_access()
    dep(score.library_id, user, db)
    return _score_out(score)


@router.patch("/scores/{score_id}", response_model=ScoreOut)
def update_score(
    score_id: uuid.UUID,
    payload: ScoreUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ScoreOut:
    score = db.get(Score, score_id)
    if score is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Score not found")
    dep = require_library_access(min_level=UserLevel.standard)
    dep(score.library_id, user, db)
    data = payload.model_dump(exclude_unset=True)
    user_fields = set(score.metadata_json.get("user_fields") or [])
    for field, value in data.items():
        if field == "metadata":
            score.metadata_json = {**(value or {}), "user_fields": sorted(user_fields)}
        else:
            setattr(score, field, value)
            user_fields.add(field)
    score.metadata_json = {**score.metadata_json, "user_fields": sorted(user_fields)}
    db.commit()
    db.refresh(score)
    return _score_out(score)


@router.delete("/scores/{score_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_score(
    score_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    score = db.get(Score, score_id)
    if score is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Score not found")
    dep = require_library_access(min_level=UserLevel.standard)
    dep(score.library_id, user, db)
    library_id = score.library_id
    db.delete(score)
    db.commit()
    shutil.rmtree(storage.score_dir(library_id, score_id), ignore_errors=True)


def get_score_with_access(
    score_id: uuid.UUID, min_level: UserLevel | None, user: User, db: Session
) -> Score:
    score = db.get(Score, score_id)
    if score is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Score not found")
    dep = require_library_access(min_level=min_level)
    dep(score.library_id, user, db)
    return score


def _has_convertible_source(score: Score) -> bool:
    return has_convertible_source(score)


@router.post("/scores/{score_id}/retry", response_model=ScoreOut)
def retry_score(
    score_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ScoreOut:
    """Manual retry of a failed (or interrupted) conversion. Standard+ only."""
    score = get_score_with_access(score_id, UserLevel.standard, user, db)
    if score.status == ScoreStatus.ready:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Score is already ready")
    score.status = ScoreStatus.pending
    metadata = dict(score.metadata_json)
    metadata.pop("error", None)
    score.metadata_json = metadata
    db.commit()
    db.refresh(score)
    if _has_convertible_source(score):
        worker.enqueue_conversion(score.id)
    return _score_out(score)


@router.post("/libraries/{library_id}/rescan", response_model=RescanOut)
def rescan_library(
    library_id: uuid.UUID,
    ctx: tuple[User, Session, Library] = Depends(
        require_library_access(min_level=UserLevel.standard)
    ),
) -> RescanOut:
    """Library-wide regeneration: derived files are a cache, delete and rebuild them.

    Custom (user-uploaded) thumbnails are preserved. Playlists/tags/metadata are
    untouched: only the derived files are regenerated.
    """
    _user, db, _library = ctx
    scores = db.execute(select(Score).where(Score.library_id == library_id)).scalars().all()
    total, enqueued = rescan_scores(db, scores)
    return RescanOut(scores=total, enqueued=enqueued)


def _set_custom_thumbnail(db: Session, score: Score, path: Path, label: str) -> None:
    """Point scores.thumbnail_file_id at a user-provided image (stored in the score folder)."""
    for old in list(score.derived_files):
        if old.kind == DerivedKind.thumbnail:
            old_path = Path(old.storage_path)
            # Same-extension replacements share the filename: never delete the new file.
            if old_path != path:
                old_path.unlink(missing_ok=True)
            db.delete(old)
    row = DerivedFile(
        score_id=score.id,
        kind=DerivedKind.thumbnail,
        storage_path=str(path),
        generator_version=f"{CUSTOM_THUMBNAIL_PREFIX}:{label}",
    )
    db.add(row)
    db.flush()
    score.thumbnail_file_id = row.id
    db.commit()
    db.refresh(score)


def has_custom_thumbnail(score: Score) -> bool:
    """True when the score's thumbnail is a user-provided custom image (not the
    generated cache) — replacing it needs explicit confirmation."""
    return any(
        f.kind == DerivedKind.thumbnail
        and (f.generator_version or "").startswith(CUSTOM_THUMBNAIL_PREFIX)
        for f in score.derived_files
    )


def fetch_url_thumbnail(db: Session, score: Score, url: str, label: str) -> None:
    """Fetch an online image URL server-side and set it as the score's custom
    thumbnail (MIME-validated, size-limited, downscaled). Raises HTTPException
    with a readable detail on failure. ``label`` identifies the source in the
    derived file's generator_version. Shared by the thumbnail endpoint and the
    M10 enrichment cover apply."""
    score_path = storage.score_dir(score.library_id, score.id)
    _ensure_score_dir(score_path)
    base = score_path / "thumbnail_custom"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "lemoncello/0.1"})
        with urllib.request.urlopen(req, timeout=settings.thumbnail_url_timeout_seconds) as r:
            data = r.read(settings.max_thumbnail_bytes + 1)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Cannot fetch thumbnail URL: {e}",
        ) from None
    mime = sniff_image_mime(data)
    dest = save_image_bytes(data, mime, base, height=THUMBNAIL_HEIGHT)
    _set_custom_thumbnail(db, score, dest, f"url:{label}")


@router.put("/scores/{score_id}/thumbnail", response_model=ScoreOut)
async def set_thumbnail(
    score_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    # File() (not Form()) so the OpenAPI schema is multipart/form-data and Swagger UI
    # renders a proper -F file upload instead of a urlencoded -d body.
    file: UploadFile | None = File(default=None),
    url: str | None = Form(default=None),
) -> ScoreOut:
    """Replace the generated first-page thumbnail with a custom one (standard+).

    Multipart form: either an image `file` (PNG/JPEG/WebP/GIF) or an online image `url`
    fetched and validated server-side.
    """
    score = get_score_with_access(score_id, UserLevel.standard, user, db)
    # Swagger "send empty value" submits url="": treat blank strings as absent.
    url = url.strip() if url else None
    has_file = file is not None and bool(file.filename)
    if has_file == bool(url):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Provide exactly one of 'file' (image upload, multipart/form-data) "
            "or 'url' (online image URL)",
        )
    score_path = storage.score_dir(score.library_id, score.id)
    _ensure_score_dir(score_path)
    base = score_path / "thumbnail_custom"

    if has_file:
        assert file is not None
        if not file.filename:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Missing filename"
            )
        data = await file.read(settings.max_thumbnail_bytes + 1)
        mime = sniff_image_mime(data)
        dest = save_image_bytes(data, mime, base, height=THUMBNAIL_HEIGHT)
        _set_custom_thumbnail(db, score, dest, f"upload:{file.filename}")
    else:
        assert url is not None
        fetch_url_thumbnail(db, score, url, url)
    return _score_out(score)


@router.get("/scores/{score_id}/thumbnail")
def get_thumbnail(
    score_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    score = get_score_with_access(score_id, None, user, db)
    derived = None
    if score.thumbnail_file_id is not None:
        derived = db.get(DerivedFile, score.thumbnail_file_id)
    if derived is None or derived.kind != DerivedKind.thumbnail:
        derived = (
            db.execute(
                select(DerivedFile)
                .where(DerivedFile.score_id == score_id, DerivedFile.kind == DerivedKind.thumbnail)
                .order_by(DerivedFile.generated_at.desc())
            )
            .scalars()
            .first()
        )
    if derived is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No thumbnail")
    path = Path(derived.storage_path)
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Thumbnail missing on disk"
        )
    return FileResponse(path)


@router.get("/scores/{score_id}/files/{file_id}/download")
def download_source_file(
    score_id: uuid.UUID,
    file_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    score = db.get(Score, score_id)
    if score is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Score not found")
    dep = require_library_access()
    dep(score.library_id, user, db)
    source_file = db.get(SourceFile, file_id)
    if source_file is not None and source_file.score_id == score_id:
        path = Path(source_file.storage_path)
        filename = source_file.filename_original
    else:
        # Derived files (musicxml, pdf_export, thumbnail) are downloadable too.
        derived = db.get(DerivedFile, file_id)
        if derived is None or derived.score_id != score_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")
        path = Path(derived.storage_path)
        filename = path.name
    if not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File missing on disk")
    return FileResponse(path, filename=filename)


# --- download with format choice (M8) ---

# Human-readable label per source format, shown in the download menu.
_SOURCE_FORMAT_LABELS: dict[str, str] = {
    SourceFormat.mscz.value: "MuseScore (.mscz)",
    SourceFormat.gp.value: "Guitar Pro (.gp)",
    SourceFormat.gpx.value: "Guitar Pro (.gpx)",
    SourceFormat.gp5.value: "Guitar Pro 5 (.gp5)",
    SourceFormat.musicxml.value: "MusicXML (.musicxml/.xml/.mxl)",
    SourceFormat.alphatex.value: "alphaTex",
    SourceFormat.capella.value: "Capella (.capx)",
    SourceFormat.pdf.value: "PDF",
    SourceFormat.midi.value: "MIDI (.mid)",
    SourceFormat.mp3.value: "MP3 audio",
    SourceFormat.ogg.value: "OGG audio",
}

# Only these derived files are score formats offered for download (a thumbnail is
# not a score format; the waveform kind is unused).
_DERIVED_FORMAT_LABELS: dict[DerivedKind, str] = {
    DerivedKind.musicxml: "MusicXML (.mxl)",
    DerivedKind.pdf_export: "PDF export",
}


@router.get("/scores/{score_id}/download-options", response_model=DownloadOptionsOut)
def get_download_options(
    score_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DownloadOptionsOut:
    """List every file available for download of this score (any library member,
    guest included): the source file(s) and the derived score formats (.mxl,
    PDF export), each with a human-readable label. The download itself goes through
    GET /scores/{score_id}/files/{file_id}/download."""
    score = get_score_with_access(score_id, None, user, db)

    options: list[DownloadOption] = []
    for sf in score.source_files:
        options.append(
            DownloadOption(
                file_id=sf.id,
                kind="source",
                format=sf.format.value,
                label=_SOURCE_FORMAT_LABELS.get(sf.format.value, sf.format.value),
                filename=sf.filename_original,
                size_bytes=sf.size_bytes,
            )
        )
    for df in score.derived_files:
        label = _DERIVED_FORMAT_LABELS.get(df.kind)
        if label is None:
            continue
        path = Path(df.storage_path)
        options.append(
            DownloadOption(
                file_id=df.id,
                kind="derived",
                format=df.kind.value,
                label=label,
                filename=path.name,
                size_bytes=path.stat().st_size if path.is_file() else None,
            )
        )

    return DownloadOptionsOut(
        score_id=score.id,
        title=score.title,
        options=options,
    )


@router.post("/scores/{score_id}/export-pdf", response_model=PdfExportOut)
def export_pdf(
    score_id: uuid.UUID,
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PdfExportOut:
    """On-demand PDF export of a notation score (M8): renders the source file to
    PDF with MuseScore headless on the worker and stores it as the ``pdf_export``
    derived file (overwriting any previous one), directly downloadable via
    ``GET /scores/{id}/files/{file_id}/download``.

    Any library member may trigger it (a derived file is a cache of files they can
    already read). Always re-queues (202 ``queued``) so each click regenerates and
    overwrites the cached PDF. 409 when MuseScore cannot read the source format
    (PDF/MIDI/audio, alphaTex, Capella).
    """
    score = get_score_with_access(score_id, None, user, db)
    source = score.source_files[0] if score.source_files else None
    if source is None or SourceFormat(source.format) not in PDF_EXPORTABLE_FORMATS:
        fmt = source.format.value if source is not None else None
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"PDF export is not available for {fmt!r} sources "
                "(MuseScore cannot read this format)"
            ),
        )
    worker.enqueue_pdf_export(score.id)
    response.status_code = status.HTTP_202_ACCEPTED
    return PdfExportOut(status="queued", file_id=None)


@router.put("/scores/{score_id}/pdf-export", response_model=ScoreOut)
async def cache_pdf_export(
    score_id: uuid.UUID,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ScoreOut:
    """Cache a client-rendered PDF (M8 render window: the browser renders the score
    with alphaTab using the chosen layout / notation / instruments, converts it to PDF
    and uploads it here) as the score's ``pdf_export`` derived file, overwriting any
    previous one. Any library member may upload (the render window is open to all
    members); python-magic validated, upload-size limited."""
    score = get_score_with_access(score_id, None, user, db)
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Missing filename"
        )
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"File exceeds the {settings.max_upload_bytes} bytes limit",
        )
    if magic.from_buffer(data, mime=True) != "application/pdf":
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="Not a PDF file"
        )
    score_path = storage.score_dir(score.library_id, score.id)
    _ensure_score_dir(score_path)
    dest = score_path / "score.pdf"
    dest.write_bytes(data)
    replace_derived(db, score, DerivedKind.pdf_export, dest, "client-render")
    metadata = dict(score.metadata_json)
    metadata.pop("pdf_export_error", None)
    score.metadata_json = metadata
    db.commit()
    db.refresh(score)
    return _score_out(score)


# --- player (M3): routing info + per-user playback settings ---


@router.get("/scores/{score_id}/player", response_model=ScorePlayerOut)
def get_player_info(
    score_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ScorePlayerOut:
    """Routing info for the player page. ``playable`` is True for ready scores with a
    derived MusicXML (.mxl, converted .mscz) or with a source file alphaTab imports
    natively — Guitar Pro (tablature preserved), MusicXML (.musicxml/.xml/.mxl),
    alphaTex or Capella (.capx); those are never converted via MuseScore.
    ``play_file_id`` is the file the player loads: the derived .mxl when present,
    otherwise the native source file. PDF scores are routed to the PDF player (M4)."""
    score = get_score_with_access(score_id, None, user, db)
    musicxml = next((f for f in score.derived_files if f.kind == DerivedKind.musicxml), None)
    source_format = score.source_files[0].format if score.source_files else None
    native_source = next(
        (f for f in score.source_files if f.format in ALPHATAB_NATIVE_FORMATS), None
    )
    ready = score.status == ScoreStatus.ready
    play_file = musicxml or native_source
    return ScorePlayerOut(
        score_id=score.id,
        title=score.title,
        status=score.status,
        source_format=source_format,
        playable=ready and play_file is not None,
        play_file_id=play_file.id if play_file is not None else None,
        duration_seconds=score.duration_seconds,
        library_id=score.library_id,
        library_name=score.library.name,
    )


@router.get("/scores/{score_id}/pdf-player", response_model=ScorePdfOut)
def get_pdf_player_info(
    score_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ScorePdfOut:
    """Routing info for the PDF player page (M4). The displayed file is the source PDF
    when the score has one, otherwise the derived PDF export (e.g. a converted .mscz);
    ``has_pdf`` is False when neither exists. Audio tracks are included for the
    player's audio transport."""
    score = get_score_with_access(score_id, None, user, db)
    source_pdf = next((f for f in score.source_files if f.format == SourceFormat.pdf), None)
    pdf_export = next((f for f in score.derived_files if f.kind == DerivedKind.pdf_export), None)
    pdf_file = source_pdf or pdf_export
    source_format = score.source_files[0].format if score.source_files else None
    return ScorePdfOut(
        score_id=score.id,
        title=score.title,
        status=score.status,
        source_format=source_format,
        has_pdf=pdf_file is not None,
        pdf_file_id=pdf_file.id if pdf_file is not None else None,
        audio_tracks=[AudioTrackOut.from_track(t) for t in score.audio_tracks],
        library_id=score.library_id,
        library_name=score.library.name,
    )


@router.get("/scores/{score_id}/playback-settings", response_model=PlaybackSettings)
def get_playback_settings(
    score_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PlaybackSettings:
    """The caller's own playback settings for this score (empty defaults if never saved)."""
    score = get_score_with_access(score_id, None, user, db)
    row = db.get(PlaybackSetting, (score.id, user.id))
    if row is None:
        return PlaybackSettings()
    try:
        return PlaybackSettings.model_validate(row.settings)
    except ValidationError:
        # Corrupt/legacy stored settings must not break the player: fall back to defaults.
        return PlaybackSettings()


@router.put("/scores/{score_id}/playback-settings", response_model=PlaybackSettings)
def put_playback_settings(
    score_id: uuid.UUID,
    payload: PlaybackSettings,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PlaybackSettings:
    """Upsert the caller's playback settings for this score (any library member)."""
    score = get_score_with_access(score_id, None, user, db)
    data = payload.model_dump(mode="json")
    row = db.get(PlaybackSetting, (score.id, user.id))
    if row is None:
        db.add(PlaybackSetting(score_id=score.id, user_id=user.id, settings=data))
    else:
        row.settings = data
    db.commit()
    return payload
