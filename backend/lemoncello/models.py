"""SQLAlchemy models for the Lemoncello v1 schema."""

import enum
import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, CITEXT, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from lemoncello.db import Base


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


def _now() -> datetime:
    return datetime.now(UTC)


class UserLevel(enum.StrEnum):
    """Global permission level (M7), supersedes the per-library roles of M1:
    guest = read-only, standard = guest + create/upload/edit, admin = standard +
    access to the admin page and all libraries."""

    guest = "guest"
    standard = "standard"
    admin = "admin"


class ScoreStatus(enum.StrEnum):
    pending = "pending"
    processing = "processing"
    ready = "ready"
    failed = "failed"


class SourceFormat(enum.StrEnum):
    mscz = "mscz"
    gp = "gp"
    gpx = "gpx"
    gp5 = "gp5"
    musicxml = "musicxml"
    alphatex = "alphatex"
    capella = "capella"
    pdf = "pdf"
    midi = "midi"
    mp3 = "mp3"
    ogg = "ogg"


class DerivedKind(enum.StrEnum):
    musicxml = "musicxml"
    pdf_export = "pdf_export"
    thumbnail = "thumbnail"
    waveform = "waveform"


class AudioFormat(enum.StrEnum):
    mp3 = "mp3"
    ogg = "ogg"
    midi = "midi"


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(CITEXT, unique=True, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    level: Mapped[UserLevel] = mapped_column(
        Enum(UserLevel, name="user_level"), nullable=False, default=UserLevel.guest
    )
    oidc_subject: Mapped[str | None] = mapped_column(Text, unique=True, nullable=True)
    preferences: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=_now
    )

    grants: Mapped[list[LibraryUserGrant]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    @property
    def is_local(self) -> bool:
        """Local account (has a password) — as opposed to a 100% OIDC account."""
        return self.password_hash is not None


class Library(Base):
    __tablename__ = "libraries"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    cover_file_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # M7 visibility: when True, only users with an explicit grant row (and admins)
    # see this library. Default False: every library is visible to every user.
    is_restricted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=_now
    )

    grants: Mapped[list[LibraryUserGrant]] = relationship(
        back_populates="library", cascade="all, delete-orphan"
    )
    scores: Mapped[list[Score]] = relationship(
        back_populates="library", cascade="all, delete-orphan"
    )


class LibraryUserGrant(Base):
    """Explicit visibility grant on a restricted library (M7). Composite PK
    (library_id, user_id); cascades when the library or the user is deleted."""

    __tablename__ = "library_user_grants"
    __table_args__ = (Index("ix_library_user_grants_user", "user_id"),)

    library_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("libraries.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )

    library: Mapped[Library] = relationship(back_populates="grants")
    user: Mapped[User] = relationship(back_populates="grants")


class Score(Base):
    __tablename__ = "scores"
    __table_args__ = (
        Index("ix_scores_library_title", "library_id", "title"),
        Index("ix_scores_library_status", "library_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    library_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("libraries.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    composer: Mapped[str | None] = mapped_column(Text, nullable=True)
    arranger: Mapped[str | None] = mapped_column(Text, nullable=True)
    genre: Mapped[str | None] = mapped_column(Text, nullable=True)
    instruments: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    difficulty: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    thumbnail_file_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    status: Mapped[ScoreStatus] = mapped_column(
        Enum(ScoreStatus, name="score_status"), nullable=False, default=ScoreStatus.pending
    )
    metadata_json: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=_now
    )

    library: Mapped[Library] = relationship(back_populates="scores")
    source_files: Mapped[list[SourceFile]] = relationship(
        back_populates="score", cascade="all, delete-orphan"
    )
    derived_files: Mapped[list[DerivedFile]] = relationship(
        back_populates="score", cascade="all, delete-orphan"
    )
    audio_tracks: Mapped[list[AudioTrack]] = relationship(
        back_populates="score", cascade="all, delete-orphan"
    )
    page_syncs: Mapped[list[PageSync]] = relationship(
        back_populates="score", cascade="all, delete-orphan"
    )


class SourceFile(Base):
    __tablename__ = "source_files"
    __table_args__ = (
        Index("ix_source_files_score", "score_id"),
        Index("ix_source_files_checksum", "checksum_sha256"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    score_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("scores.id", ondelete="CASCADE"), nullable=False
    )
    format: Mapped[SourceFormat] = mapped_column(
        Enum(SourceFormat, name="source_format"), nullable=False
    )
    storage_path: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    filename_original: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    score: Mapped[Score] = relationship(back_populates="source_files")


class DerivedFile(Base):
    __tablename__ = "derived_files"
    __table_args__ = (Index("ix_derived_files_score", "score_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    score_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("scores.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[DerivedKind] = mapped_column(
        Enum(DerivedKind, name="derived_kind"), nullable=False
    )
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    generator_version: Mapped[str | None] = mapped_column(Text, nullable=True)

    score: Mapped[Score] = relationship(back_populates="derived_files")


class PlaybackSetting(Base):
    """Per-user, per-score playback settings (mute/solo/volume per track, tempo, zoom).

    Composite PK (score_id, user_id): one settings row per user per score.
    """

    __tablename__ = "playback_settings"

    score_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("scores.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    settings: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=_now
    )


class AudioTrack(Base):
    __tablename__ = "audio_tracks"
    __table_args__ = (Index("ix_audio_tracks_score", "score_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    score_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("scores.id", ondelete="CASCADE"), nullable=False
    )
    label: Mapped[str] = mapped_column(Text, nullable=False)
    format: Mapped[AudioFormat] = mapped_column(
        Enum(AudioFormat, name="audio_format"), nullable=False
    )
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    # MIDI tracks are rendered to MP3 by the worker (MuseScore headless subprocess):
    # alphaTab cannot import raw MIDI files, so playback goes through the <audio>
    # element like MP3/OGG. NULL while the conversion is pending/failed.
    converted_storage_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    conversion_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    midi_channel_map: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    score: Mapped[Score] = relationship(back_populates="audio_tracks")
    page_syncs: Mapped[list[PageSync]] = relationship(
        back_populates="audio_track", cascade="all, delete-orphan"
    )


class PageSync(Base):
    """Audio <-> PDF page sync markers (M8): for a score and an audio track, which PDF
    page starts at which audio position. Composite PK (score_id, page_number,
    audio_track_id): one marker per page per track, always replaceable. Rows cascade
    when the score or the audio track is deleted, so removing a track never leaves
    orphan markers behind."""

    __tablename__ = "page_syncs"
    __table_args__ = (Index("ix_page_syncs_track", "audio_track_id"),)

    score_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("scores.id", ondelete="CASCADE"), primary_key=True
    )
    page_number: Mapped[int] = mapped_column(Integer, primary_key=True)
    audio_track_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("audio_tracks.id", ondelete="CASCADE"), primary_key=True
    )
    time_seconds: Mapped[float] = mapped_column(Float, nullable=False)
    set_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=_now
    )

    score: Mapped[Score] = relationship(back_populates="page_syncs")
    audio_track: Mapped[AudioTrack] = relationship(back_populates="page_syncs")


class AppSetting(Base):
    """Instance-wide key/value settings (e.g. the UI language), editable by
    admins from the admin page. Keys are stable identifiers, not user input."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=_now
    )
