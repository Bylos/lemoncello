"""Pydantic schemas for API requests and responses."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from lemoncello.i18n import SUPPORTED_LANGUAGES
from lemoncello.models import (
    AudioFormat,
    DerivedKind,
    ScoreStatus,
    SourceFormat,
    UserLevel,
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
    level: UserLevel
    preferences: dict
    # True for local accounts (password_hash set) — only they can change their
    # password from the profile page. Read from the User.is_local property.
    is_local: bool


class ProfileUpdate(BaseModel):
    """Profile page (M7): change the visible display name and merge per-user UI
    preferences (e.g. {"soundfont": "GeneralUserGS.sf2"}). Both fields optional."""

    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    preferences: dict | None = None


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class PasswordChange(BaseModel):
    """Profile page: change the password of a LOCAL account (old password confirmed)."""

    current_password: str
    new_password: str = Field(min_length=8, max_length=128)


class AuthConfig(BaseModel):
    """Public auth capabilities (GET /auth/config): drives the login page —
    create-account form while no local account exists (bootstrap admin),
    SSO button when OIDC is configured (labelled with the OIDC_NAME display
    name, plus a "Back to <name>" link to the OIDC_HOST portal — shown only
    when OIDC_HOST is set, no fallback to the issuer), and the local form is
    hidden in OIDC-only mode
    (HIDE_LOCAL_LOGIN=true). The issuer is public by design: starting the SSO
    flow redirects the browser to it anyway. `language` is the instance-wide UI
    language (admin setting) so the SPA can translate itself before authentication.
    """

    oidc_enabled: bool
    oidc_name: str
    oidc_host: str | None
    oidc_issuer: str | None
    registration_open: bool
    local_login_visible: bool
    language: str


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
    is_restricted: bool = False  # M7: only granted users (and admins) see it
    score_count: int = 0
    has_cover: bool = False  # a cover image is stored in the library folder


# --- admin (M7) ---


class AdminUserCreate(BaseModel):
    """Create a local user from the admin page (any level)."""

    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(min_length=1, max_length=100)
    level: UserLevel = UserLevel.guest


class AdminUserUpdate(BaseModel):
    level: UserLevel


class AdminUserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    display_name: str
    level: UserLevel
    has_password: bool  # local account (NULL password_hash = 100% OIDC account)
    has_oidc: bool  # linked to an OIDC identity
    created_at: datetime


class LibraryGrantOut(BaseModel):
    user_id: uuid.UUID
    email: str
    display_name: str


class LibraryVisibilityOut(BaseModel):
    """One row of the admin library x user visibility matrix."""

    library_id: uuid.UUID
    name: str
    is_restricted: bool
    grants: list[LibraryGrantOut] = []


class VisibilityUpdate(BaseModel):
    is_restricted: bool


class LanguageOut(BaseModel):
    """The instance-wide UI language (admin settings)."""

    language: str


class LanguageUpdate(BaseModel):
    language: str

    @field_validator("language")
    @classmethod
    def supported_language(cls, v: str) -> str:
        if v not in SUPPORTED_LANGUAGES:
            supported = ", ".join(SUPPORTED_LANGUAGES)
            raise ValueError(f"Unsupported language '{v}' (supported: {supported})")
        return v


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
    midi_channel_map: dict | None = None
    # False while a MIDI track is still being rendered to MP3 by the worker.
    ready: bool = True
    # Readable error when the MIDI -> MP3 rendering failed (corrupt file, no MuseScore…).
    error: str | None = None

    @classmethod
    def from_track(cls, t) -> AudioTrackOut:
        return cls(
            id=t.id,
            label=t.label,
            format=t.format,
            is_default=t.is_default,
            midi_channel_map=t.midi_channel_map,
            ready=t.format != AudioFormat.midi or t.converted_storage_path is not None,
            error=t.conversion_error,
        )


class AudioTrackUpdate(BaseModel):
    """PATCH body for an audio track (manager+)."""

    label: str | None = Field(default=None, min_length=1, max_length=200)
    is_default: bool | None = None
    midi_channel_map: dict | None = None


class PageSyncOut(BaseModel):
    """One audio <-> PDF page sync marker (M8)."""

    model_config = ConfigDict(from_attributes=True)

    page_number: int
    audio_track_id: uuid.UUID
    time_seconds: float
    set_by: uuid.UUID | None
    updated_at: datetime


class PageSyncUpsert(BaseModel):
    """PUT body for a sync marker: the marker is keyed by (audio_track_id, page_number);
    an existing marker for the same key is replaced (moved to the new time)."""

    audio_track_id: uuid.UUID
    page_number: int = Field(ge=1)
    time_seconds: float = Field(ge=0)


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
    audio_tracks: list[AudioTrackOut] = []


class RescanOut(BaseModel):
    scores: int
    enqueued: int


# --- download with format choice (M8) ---


class DownloadOption(BaseModel):
    """One downloadable file of a score: a source file or a derived file (.mxl,
    PDF export). Downloaded through GET /scores/{id}/files/{file_id}/download."""

    file_id: uuid.UUID
    kind: Literal["source", "derived"]
    # Source format (.mscz/.gp/…) or derived kind (musicxml/pdf_export).
    format: str
    # Human-readable format label, e.g. "MuseScore (.mscz)", "PDF export".
    label: str
    # Filename proposed for the download (original name for sources).
    filename: str
    size_bytes: int | None = None


class DownloadOptionsOut(BaseModel):
    """GET /scores/{id}/download-options: every file available for the score."""

    score_id: uuid.UUID
    title: str
    options: list[DownloadOption] = []


class PdfExportOut(BaseModel):
    """POST /scores/{id}/export-pdf (M8 on-demand PDF export): always ``queued`` —
    the Celery task regenerates the PDF and overwrites any cached ``pdf_export``."""

    status: Literal["queued"]
    file_id: uuid.UUID | None = None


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
    """Routing info for the player page. ``playable`` is True for ready scores with
    either a derived .mxl (converted .mscz) or a source file alphaTab imports
    natively (Guitar Pro, MusicXML, alphaTex or Capella); ``play_file_id`` is the
    file the player must load (the derived .mxl when present, otherwise the native
    source file)."""

    score_id: uuid.UUID
    title: str
    status: ScoreStatus
    source_format: SourceFormat | None
    playable: bool
    play_file_id: uuid.UUID | None
    duration_seconds: int | None
    library_id: uuid.UUID
    library_name: str


class ScorePdfOut(BaseModel):
    """Routing info for the PDF player page (M4): the PDF file to display (the source
    PDF when present, otherwise the derived PDF export) plus the associated audio
    tracks. A notation score without a PDF export has ``has_pdf`` False."""

    score_id: uuid.UUID
    title: str
    status: ScoreStatus
    source_format: SourceFormat | None
    has_pdf: bool
    pdf_file_id: uuid.UUID | None
    audio_tracks: list[AudioTrackOut] = []
    library_id: uuid.UUID
    library_name: str


class SoundfontOut(BaseModel):
    """A soundfont file detected in SOUNDFONTS_DIR."""

    name: str
    size_bytes: int
    is_default: bool


class PaginatedScores(BaseModel):
    items: list[ScoreOut]
    total: int
    page: int
    page_size: int


# --- metadata enrichment (M10) ---

EnrichmentEntityType = Literal["work", "recording"]
EnrichmentVariant = Literal["album", "single", "ep", "compilation", "live", "remix", "other"]


class EnrichmentCandidate(BaseModel):
    """One MusicBrainz search match (a Work or a Recording)."""

    mbid: str
    entity_type: EnrichmentEntityType
    title: str
    # Artist credit for Recordings; None for Works until the preview lookup
    # fetches the explicit composer relationship.
    composer: str | None
    artist_mbid: str | None = None
    disambiguation: str | None = None
    # Recording variant tag: album (original), single, ep, compilation, live,
    # remix, other — used to rank originals first.
    variant: EnrichmentVariant | None = None
    # The release (album) the recording appears on, to help the user verify
    # the source; None for Works.
    album: str | None = None
    album_date: str | None = None
    score: int | None


class EnrichmentSearchOut(BaseModel):
    query: str
    entity_type: EnrichmentEntityType
    # The canonical name of the artist the recording search was constrained
    # to (resolved via MusicBrainz's fuzzy artist search from a hint typed
    # after a comma, the user's composer field, or the file-extracted
    # composer); None for Works or when the search fell back to the title
    # alone.
    artist_filter: str | None = None
    candidates: list[EnrichmentCandidate]


class EnrichmentFieldPreview(BaseModel):
    """Field-by-field preview: current value, proposed value and what applying
    would do — fill an empty field, overwrite a non-empty one (needs explicit
    confirmation), keep an identical value, or nothing (no proposal)."""

    current: str | None
    proposed: str | None
    action: Literal["fill", "overwrite", "same", "none"]


class EnrichmentPreviewOut(BaseModel):
    mbid: str
    entity_type: EnrichmentEntityType
    title: str | None
    composer: str | None
    disambiguation: str | None = None
    variant: EnrichmentVariant | None = None
    album: str | None = None
    album_date: str | None = None
    # Release-group genres (Recordings only; community tags, often absent).
    genre: str | None = None
    # Canonical Cover Art Archive front image of the release-group.
    cover_url: str | None = None
    # What applying the cover would do: fill (no custom thumbnail yet),
    # overwrite (a custom thumbnail exists — needs confirmation), none (no
    # cover available). None for Works.
    cover_action: Literal["fill", "overwrite", "none"] | None = None
    fields: dict[str, EnrichmentFieldPreview]


class EnrichmentApplyIn(BaseModel):
    """Apply a previewed suggestion. The server re-fetches the entity from
    MusicBrainz by mbid — client-proposed values are never trusted. A non-empty
    field (or an existing custom thumbnail, for the cover) is overwritten only
    with explicit confirm_overwrite."""

    mbid: str = Field(min_length=1)
    entity_type: EnrichmentEntityType
    apply_title: bool = False
    apply_composer: bool = False
    apply_genre: bool = False
    apply_cover: bool = False
    confirm_overwrite: bool = False


class EnrichmentApplyOut(BaseModel):
    """The updated score plus non-fatal notes (e.g. cover unavailable)."""

    score: ScoreOut
    notes: list[str] = []
