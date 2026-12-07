"""Pydantic schemas for API requests and responses."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from lemoncello.models import (
    AudioFormat,
    DerivedKind,
    LibraryRole,
    ScoreStatus,
    SourceFormat,
)

# --- auth ---


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(min_length=1, max_length=100)


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    display_name: str
    is_admin: bool
    preferences: dict


class UserPreferencesUpdate(BaseModel):
    """Merged into users.preferences (per-user UI preferences, e.g. selected soundfont)."""

    preferences: dict


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


# --- libraries ---


class LibraryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None


class LibraryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None


class LibraryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None
    created_at: datetime
    updated_at: datetime
    role: LibraryRole | None = None  # caller's role, None for admins
    score_count: int = 0
    has_cover: bool = False  # a cover image is stored in the library folder


class MemberUpdate(BaseModel):
    role: LibraryRole


class MemberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: uuid.UUID
    email: str
    display_name: str
    role: LibraryRole


# --- scores ---


class SourceFileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    format: SourceFormat
    filename_original: str
    size_bytes: int
    checksum_sha256: str
    uploaded_at: datetime


class DerivedFileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: DerivedKind
    storage_path: str
    generated_at: datetime
    generator_version: str | None


class AudioTrackOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    label: str
    format: AudioFormat
    is_default: bool


class ScoreUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    composer: str | None = None
    arranger: str | None = None
    genre: str | None = None
    instruments: list[str] | None = None
    tags: list[str] | None = None
    difficulty: int | None = Field(default=None, ge=1, le=5)
    metadata: dict | None = None


class ScoreOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    library_id: uuid.UUID
    title: str
    composer: str | None
    arranger: str | None
    genre: str | None
    instruments: list[str]
    tags: list[str]
    duration_seconds: int | None
    difficulty: int | None
    thumbnail_file_id: uuid.UUID | None
    status: ScoreStatus
    metadata: dict = Field(default_factory=dict, validation_alias="metadata_json")
    created_at: datetime
    updated_at: datetime
    source_files: list[SourceFileOut] = []
    derived_files: list[DerivedFileOut] = []


class RescanOut(BaseModel):
    scores: int
    enqueued: int


# --- player (M3) ---


class TrackPlaybackSettings(BaseModel):
    """Per-track mixer state. ``tracks`` keys are the alphaTab track indexes as strings."""

    mute: bool = False
    solo: bool = False
    volume: float = Field(default=1.0, ge=0.0, le=2.0)


class PlaybackSettings(BaseModel):
    """Per-user, per-score playback settings, stored in playback_settings.settings."""

    tracks: dict[str, TrackPlaybackSettings] = Field(default_factory=dict)
    tempo: float = Field(default=1.0, ge=0.25, le=4.0)
    zoom: float = Field(default=1.0, ge=0.25, le=4.0)


class ScorePlayerOut(BaseModel):
    """Routing info for the player page: only scores with a derived .mxl are playable
    in the notation player."""

    score_id: uuid.UUID
    title: str
    status: ScoreStatus
    source_format: SourceFormat | None
    playable: bool
    musicxml_file_id: uuid.UUID | None
    duration_seconds: int | None


class SoundfontOut(BaseModel):
    """A soundfont file detected in SOUNDFONTS_DIR (or the single SOUNDFONT_PATH)."""

    name: str
    size_bytes: int
    is_default: bool


class PaginatedScores(BaseModel):
    items: list[ScoreOut]
    total: int
    page: int
    page_size: int
