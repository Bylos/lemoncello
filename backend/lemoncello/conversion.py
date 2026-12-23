"""Conversion pipeline: MuseScore 4 headless subprocess -> .mxl + first-page thumbnail.

No PDF export is stored anymore (M8: downloads offer the source file, the .mxl and
the custom alphaTab PDF export — a MuseScore PDF cannot be configured per instrument /
notation mode and would flatten Guitar Pro tablature). A PDF is still rendered to a
temporary file solely to produce the thumbnail, then deleted.

MuseScore always runs as a subprocess (GPL containment), never linked as a library.
The MuseScore 4 CLI fails silently on unreadable input (no output file, sometimes
exit code 0): always check the output file exists instead of trusting the exit code.
"""

import contextlib
import logging
import os
import re
import subprocess
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from sqlalchemy import select

from lemoncello import storage
from lemoncello.config import settings
from lemoncello.db import SessionLocal
from lemoncello.models import (
    DerivedFile,
    DerivedKind,
    Score,
    ScoreStatus,
    SourceFile,
    SourceFormat,
)

logger = logging.getLogger("lemoncello.conversion")

# Formats converted through MuseScore. Only .mscz needs it: converting Guitar Pro
# files to MusicXML flattens the tablature into standard notation, while alphaTab
# imports GP, MusicXML, alphaTex and Capella natively (see ALPHATAB_NATIVE_FORMATS).
# The other formats (gp/gpx/gp5, musicxml, alphatex, capella, pdf, midi, mp3, ogg)
# go straight to `ready` at upload time.
CONVERTIBLE_FORMATS = frozenset({SourceFormat.mscz})

# Formats read directly by alphaTab — never converted through MuseScore: Guitar Pro
# (GP3-GP8: .gp/.gp3/.gp4 -> "gp", .gp5, .gpx), tablature included, MusicXML
# (.musicxml/.xml/.mxl), alphaTex (plain text with \ commands) and Capella
# (.capx zip with a score.xml CapXML document, or raw CapXML).
ALPHATAB_NATIVE_FORMATS = frozenset(
    {
        SourceFormat.gp,
        SourceFormat.gpx,
        SourceFormat.gp5,
        SourceFormat.musicxml,
        SourceFormat.alphatex,
        SourceFormat.capella,
    }
)

# Source formats MuseScore can read for on-demand PDF export (M8): .mscz natively,
# Guitar Pro and MusicXML via its importers. Note: a Guitar Pro source exported
# through MuseScore loses its tablature (flattened to standard notation) — alphaTab
# playback keeps it. alphaTex and Capella are alphaTab-only (MuseScore cannot read
# them), so they are deliberately NOT in this set — the browser print button still
# works for them since it prints the alphaTab rendering. Kept explicit (not derived
# from ALPHATAB_NATIVE_FORMATS) so future alphaTab-only formats are not accidentally
# exposed to the MuseScore export.
PDF_EXPORTABLE_FORMATS = frozenset(
    {
        SourceFormat.mscz,
        SourceFormat.gp,
        SourceFormat.gpx,
        SourceFormat.gp5,
        SourceFormat.musicxml,
    }
)

CUSTOM_THUMBNAIL_PREFIX = "custom"

_VERSION_CACHE: dict[str, str | None] = {}


class ConversionError(Exception):
    """Readable failure message, stored on the score (status `failed`)."""


# Environment variables that must NOT leak into the tool subprocesses: when the worker
# is started from an environment that bundles its own libraries (e.g. a VSCode
# terminal), LD_LIBRARY_PATH points at a foreign libstdc++/Qt that breaks the
# AppImage ("version `GLIBCXX_3.4.29' not found"). AppImages set their own paths.
_SANITIZE_ENV = ("LD_LIBRARY_PATH", "LD_PRELOAD")


def _tool_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k not in _SANITIZE_ENV}


def _fuse_available() -> bool:
    return os.path.exists("/dev/fuse")


def mscore_argv(*args: str) -> list[str]:
    """argv for a MuseScore headless run: xvfb-run -a <mscore> <args>.

    An AppImage mounts itself through FUSE; in an unprivileged LXC /dev/fuse is
    absent and the binary dies with "Cannot mount AppImage" — fall back to
    --appimage-extract-and-run, which extracts to a temp dir and runs without FUSE.
    """

    cmd = ["xvfb-run", "-a", settings.mscore_path]
    if settings.mscore_path.endswith(".AppImage") and not _fuse_available():
        cmd.append("--appimage-extract-and-run")
    cmd.extend(args)
    return cmd


def generator_version() -> str | None:
    """MuseScore version string, cached per binary path (feeds generator_version)."""
    if settings.mscore_path not in _VERSION_CACHE:
        version = None
        try:
            proc = subprocess.run(
                mscore_argv("--version"),
                capture_output=True,
                text=True,
                timeout=60,
                env=_tool_env(),
            )
            # The AppImage runtime can print noise on stderr (e.g. a libsystemd
            # path) after the version on stdout: pick the first line that looks
            # like a version instead of blindly taking the last line.
            lines = (proc.stdout + proc.stderr).strip().splitlines()
            version = next((ln.strip() for ln in lines if re.search(r"\d+\.\d+", ln)), None)
        except Exception:
            logger.warning("could not determine MuseScore version", exc_info=True)
        _VERSION_CACHE[settings.mscore_path] = version
    return _VERSION_CACHE[settings.mscore_path]


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _find_text(root: ET.Element, *path: str) -> str | None:
    node: ET.Element | None = root
    for part in path:
        node = next((c for c in node if _local(c.tag) == part), None) if node is not None else None
        if node is None:
            return None
    text = (node.text or "").strip() if node is not None else ""
    return text or None


def _extract_metadata(mxl: Path) -> dict:
    """Title, composer and duration from the compressed MusicXML."""
    with zipfile.ZipFile(mxl) as zf:
        names = zf.namelist()
        # A .mxl is a ZIP: the MusicXML document is score.xml / *.musicxml, never
        # META-INF/container.xml (which also ends with .xml).
        candidates = [n for n in names if n.endswith(".musicxml")] or [
            n for n in names if n.endswith(".xml") and "META-INF" not in n
        ]
        if not candidates:
            raise ConversionError("no MusicXML document found inside the .mxl")
        root = ET.fromstring(zf.read(candidates[0]))

    title = _find_text(root, "work", "work-title") or _find_text(root, "movement-title")
    composer = None
    for el in root.iter():
        if _local(el.tag) == "creator" and el.get("type") == "composer":
            composer = (el.text or "").strip() or None
            break
    # Instruments from the part-list: <score-part><part-name> (fallback to
    # <score-instrument><instrument-name>), deduplicated, order preserved.
    instruments: list[str] = []
    part_list = next((c for c in root if _local(c.tag) == "part-list"), None)
    if part_list is not None:
        for sp in part_list:
            if _local(sp.tag) != "score-part":
                continue
            name = _find_text(sp, "part-name") or _find_text(
                sp, "score-instrument", "instrument-name"
            )
            if name and name not in instruments:
                instruments.append(name)
    return {
        "title": title,
        "composer": composer,
        "instruments": instruments,
    }


def _to_float(text: str | None) -> float | None:
    with contextlib.suppress(ValueError):
        return float((text or "").strip())
    return None


def _run_mscore(src: Path, out: Path) -> None:
    out.unlink(missing_ok=True)
    cmd = mscore_argv("-o", str(out), str(src))
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=settings.conversion_timeout_seconds,
            env=_tool_env(),
        )
    except subprocess.TimeoutExpired:
        raise ConversionError(
            f"MuseScore timed out after {settings.conversion_timeout_seconds}s"
        ) from None
    except OSError as e:
        raise ConversionError(f"cannot run MuseScore at '{settings.mscore_path}': {e}") from None
    if not out.is_file() or out.stat().st_size == 0:
        # MuseScore 4 CLI fails silently on unreadable input: check the output file,
        # not the exit code.
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()
        detail = f": {tail[-1]}" if tail else ""
        raise ConversionError(f"MuseScore produced no output (corrupt or unreadable file){detail}")


def replace_derived(
    db, score: Score, kind: DerivedKind, path: Path, version: str, protect_custom: bool = False
) -> DerivedFile:
    """Replace the derived file of `kind`: remove old rows/files, insert the new one."""
    for old in list(score.derived_files):
        if old.kind != kind:
            continue
        if protect_custom and (old.generator_version or "").startswith(CUSTOM_THUMBNAIL_PREFIX):
            return old
        # Same-path replacement (e.g. re-export overwriting score.pdf): never delete
        # the new file that was just written to the same path.
        old_path = Path(old.storage_path)
        if old_path != path:
            old_path.unlink(missing_ok=True)
        db.delete(old)
    row = DerivedFile(
        score_id=score.id, kind=kind, storage_path=str(path), generator_version=version
    )
    db.add(row)
    db.flush()
    return row


def _primary_source_file(db, score: Score) -> SourceFile | None:
    return (
        db.execute(
            select(SourceFile)
            .where(SourceFile.score_id == score.id)
            .order_by(SourceFile.uploaded_at)
        )
        .scalars()
        .first()
    )


def _meta_tag(xml: str, name: str) -> str | None:
    m = re.search(rf'<metaTag\s+name="{name}"\s*>(.*?)</metaTag>', xml, re.S)
    if not m:
        return None
    return m.group(1).strip() or None


def _pdf_info_string(data: bytes, key: str) -> str | None:
    m = re.search(rf"/{key}\s*\((.*?)\)".encode(), data, re.S)
    if not m:
        return None
    return m.group(1).decode("latin-1").strip() or None


def _musicxml_bytes(path: Path) -> bytes:
    """Raw MusicXML document bytes: the file itself, or the rootfile declared in the
    container of a compressed .mxl (falls back to the first .xml/.musicxml entry)."""
    if not zipfile.is_zipfile(path):
        return path.read_bytes()
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        rootfile = None
        if "META-INF/container.xml" in names:
            m = re.search(rb'full-path="([^"]+)"', zf.read("META-INF/container.xml"))
            if m:
                rootfile = m.group(1).decode("utf-8", "replace")
        if rootfile and rootfile in names:
            return zf.read(rootfile)
        for name in names:
            if name.endswith((".musicxml", ".xml")):
                return zf.read(name)
    return b""


def _alphatex_meta(text: str, command: str) -> str | None:
    """Value of an alphaTex meta command, e.g. \\title "..." -> the quoted text."""
    m = re.search(rf'(?m)^[ \t]*\\{command}[ \t]+"([^"]*)"', text)
    return (m.group(1).strip() or None) if m else None


def extract_embedded_metadata(path: Path, fmt: SourceFormat) -> dict:
    """Best-effort metadata read directly from the source file (no MuseScore needed):
    .mscz metaTags, .gpx score.gpif, MusicXML movement-title/creator, alphaTex
    \\title/\\music meta commands, PDF /Info. Capella CapXML exposes no usable
    title/composer metadata (its info block only carries author/comment)."""
    meta: dict = {}
    try:
        if fmt == SourceFormat.mscz:
            with zipfile.ZipFile(path) as zf:
                names = [n for n in zf.namelist() if n.endswith(".mscx")]
                if names:
                    xml = zf.read(names[0]).decode("utf-8", "replace")
                    meta["title"] = _meta_tag(xml, "workTitle")
                    meta["composer"] = _meta_tag(xml, "composer")
        elif fmt == SourceFormat.gpx:
            with zipfile.ZipFile(path) as zf:
                if "score.gpif" in zf.namelist():
                    root = ET.fromstring(zf.read("score.gpif"))
                    meta["title"] = _find_text(root, "Score", "WorkTitle")
                    meta["composer"] = _find_text(root, "Artist") or _find_text(
                        root, "Score", "Composer"
                    )
        elif fmt == SourceFormat.musicxml:
            root = ET.fromstring(_musicxml_bytes(path))
            meta["title"] = _find_text(root, "movement-title") or _find_text(
                root, "work", "work-title"
            )
            creators = [c for c in root.iter() if _local(c.tag) == "creator"]
            composer = next((c for c in creators if c.get("type") == "composer"), None)
            if composer is None and creators:
                composer = creators[0]
            if composer is not None:
                meta["composer"] = (composer.text or "").strip() or None
        elif fmt == SourceFormat.alphatex:
            text = path.read_bytes().decode("utf-8", "replace")
            meta["title"] = _alphatex_meta(text, "title")
            meta["composer"] = _alphatex_meta(text, "music") or _alphatex_meta(text, "artist")
        elif fmt == SourceFormat.pdf:
            data = path.read_bytes()[:65536]
            meta["title"] = _pdf_info_string(data, "Title")
            meta["composer"] = _pdf_info_string(data, "Author")
    except Exception:
        logger.debug("embedded metadata peek failed for %s", path, exc_info=True)
    return {k: v for k, v in meta.items() if v}


def _run_conversion(db, score: Score, source: SourceFile) -> None:
    src = Path(source.storage_path)
    if not src.is_file():
        raise ConversionError(f"source file missing on disk: {src}")
    out_dir = storage.score_dir(score.library_id, score.id)
    out_dir.mkdir(parents=True, exist_ok=True)
    version = generator_version() or "unknown"

    mxl = out_dir / "score.mxl"
    _run_mscore(src, mxl)
    # No automatic thumbnail for MuseScore files (like Guitar Pro / PDF): only a
    # user-uploaded custom thumbnail sets scores.thumbnail_file_id.

    meta = _extract_metadata(mxl)
    replace_derived(db, score, DerivedKind.musicxml, mxl, version)
    # (no DerivedKind.thumbnail row is created — see note above)

    # Never overwrite fields the user explicitly provided (at upload or via PATCH).
    user_fields = set(score.metadata_json.get("user_fields") or [])
    if meta["title"] and "title" not in user_fields:
        score.title = meta["title"]
    if meta["composer"] and "composer" not in user_fields:
        score.composer = meta["composer"]
    if "instruments" not in user_fields:
        score.instruments = meta.get("instruments") or []
    extracted = dict(score.metadata_json.get("extracted") or {})
    extracted.update({k: v for k, v in meta.items() if v is not None})
    metadata = dict(score.metadata_json)
    metadata["extracted"] = extracted
    metadata.pop("error", None)
    score.metadata_json = metadata
    score.status = ScoreStatus.ready
    db.commit()


def convert_score(score_id: uuid.UUID) -> None:
    """Convert one score to its derived files. Runs in the Celery worker (own session)."""
    db = SessionLocal()
    try:
        score = db.get(Score, score_id)
        if score is None:
            logger.error("convert_score: score %s not found", score_id)
            return
        source = _primary_source_file(db, score)
        if source is None or SourceFormat(source.format) not in CONVERTIBLE_FORMATS:
            score.status = ScoreStatus.ready
            db.commit()
            return
        score.status = ScoreStatus.processing
        db.commit()
        try:
            _run_conversion(db, score, source)
        except ConversionError as e:
            score.status = ScoreStatus.failed
            metadata = dict(score.metadata_json)
            metadata["error"] = str(e)
            score.metadata_json = metadata
            db.commit()
            logger.warning("conversion of score %s failed: %s", score_id, e)
        except Exception as e:
            score.status = ScoreStatus.failed
            metadata = dict(score.metadata_json)
            metadata["error"] = f"internal conversion error: {e}"
            score.metadata_json = metadata
            db.commit()
            logger.exception("conversion of score %s crashed", score_id)
    finally:
        db.close()


def export_pdf(score_id: uuid.UUID) -> None:
    """Render the primary source file to a PDF with MuseScore headless (subprocess,
    GPL containment) and store it as the ``pdf_export`` derived file — the M8
    on-demand PDF export, directly downloadable through the files endpoint. Runs in
    the Celery worker (own session). A failure is recorded in
    ``metadata.pdf_export_error`` without touching the score status."""

    db = SessionLocal()
    try:
        score = db.get(Score, score_id)
        if score is None:
            logger.error("export_pdf: score %s not found", score_id)
            return
        source = _primary_source_file(db, score)

        def _fail(msg: str) -> None:
            metadata = dict(score.metadata_json)
            metadata["pdf_export_error"] = msg
            score.metadata_json = metadata
            db.commit()
            logger.warning("PDF export of score %s failed: %s", score_id, msg)

        if source is None or SourceFormat(source.format) not in PDF_EXPORTABLE_FORMATS:
            fmt = source.format.value if source else None
            _fail(
                f"PDF export is not available for {fmt!r} sources "
                "(MuseScore cannot read this format)"
            )
            return
        src = Path(source.storage_path)
        if not src.is_file():
            _fail(f"source file missing on disk: {src}")
            return
        out_dir = storage.score_dir(score.library_id, score.id)
        out_dir.mkdir(parents=True, exist_ok=True)
        pdf = out_dir / "score.pdf"
        version = generator_version() or "unknown"
        try:
            _run_mscore(src, pdf)
        except ConversionError as e:
            _fail(str(e))
            return
        replace_derived(db, score, DerivedKind.pdf_export, pdf, version)
        metadata = dict(score.metadata_json)
        metadata.pop("pdf_export_error", None)
        score.metadata_json = metadata
        db.commit()
    finally:
        db.close()


def convert_audio_track(track_id: uuid.UUID) -> None:
    """Render a MIDI audio track to MP3 with MuseScore headless (subprocess, GPL
    containment). alphaTab cannot import raw MIDI files, so MIDI tracks are played
    through the native <audio> element once converted. Runs in the Celery worker."""
    from lemoncello.models import AudioFormat, AudioTrack

    db = SessionLocal()
    try:
        track = db.get(AudioTrack, track_id)
        if track is None or track.format != AudioFormat.midi:
            return
        src = Path(track.storage_path)
        if not src.is_file():
            logger.error("convert_audio_track: file missing on disk: %s", src)
            return
        out = src.with_suffix(".mp3")
        try:
            _run_mscore(src, out)
        except ConversionError as e:
            logger.warning("MIDI->MP3 conversion of track %s failed: %s", track_id, e)
            track.conversion_error = str(e)
            track.converted_storage_path = None
            db.commit()
            return
        track.converted_storage_path = str(out)
        track.conversion_error = None
        db.commit()
    finally:
        db.close()
