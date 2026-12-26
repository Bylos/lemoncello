export type UserLevel = "guest" | "standard" | "admin";

export interface User {
  id: string;
  email: string;
  display_name: string;
  /** Global permission level (M7): guest read-only, standard + create/upload/edit,
   * admin + admin page and all libraries. */
  level: UserLevel;
  preferences: Record<string, unknown>;
  /** Local account (has a password) — only local accounts can change their
   * password from the profile page. */
  is_local: boolean;
}

/** Public auth capabilities (GET /auth/config): drives the login page — create-account
 * form while no local account exists (bootstrap admin), SSO button when OIDC is
 * configured (labelled with oidc_name, plus a "Back to" link to oidc_host — shown
 * only when oidc_host is set, no fallback to the issuer), local form hidden in
 * OIDC-only mode. `language` is the instance-wide UI language (admin setting)
 * the SPA reads before authentication to translate itself. */
export interface AuthConfig {
  oidc_enabled: boolean;
  oidc_name: string;
  oidc_host: string | null;
  oidc_issuer: string | null;
  registration_open: boolean;
  local_login_visible: boolean;
  language: string;
}

export interface Library {
  id: string;
  name: string;
  description: string | null;
  created_at: string;
  updated_at: string;
  /** M7: when true, only users with an explicit grant (and admins) see the library. */
  is_restricted: boolean;
  score_count: number;
  has_cover: boolean;
}

/** Admin page (M7): one row of GET /admin/users. */
export interface AdminUser {
  id: string;
  email: string;
  display_name: string;
  level: UserLevel;
  has_password: boolean;
  has_oidc: boolean;
  created_at: string;
}

export interface GrantUser {
  user_id: string;
  email: string;
  display_name: string;
}

/** Admin page (M7): one row of GET /admin/libraries — the visibility matrix. */
export interface LibraryVisibility {
  library_id: string;
  name: string;
  is_restricted: boolean;
  grants: GrantUser[];
}

export interface SourceFile {
  id: string;
  format: string;
  filename_original: string;
  size_bytes: number;
  checksum_sha256: string;
  uploaded_at: string;
}

export interface DerivedFile {
  id: string;
  kind: string;
  storage_path: string;
  generated_at: string;
  generator_version: string | null;
}

export interface Score {
  id: string;
  library_id: string;
  title: string;
  composer: string | null;
  arranger: string | null;
  genre: string | null;
  instruments: string[];
  tags: string[];
  duration_seconds: number | null;
  difficulty: number | null;
  thumbnail_file_id: string | null;
  status: string;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  source_files: SourceFile[];
  derived_files: DerivedFile[];
  audio_tracks: AudioTrack[];
}

export interface PaginatedScores {
  items: Score[];
  total: number;
  page: number;
  page_size: number;
}

export interface TrackPlaybackSettings {
  mute: boolean;
  solo: boolean;
  volume: number;
}

export interface PlaybackSettings {
  tracks: Record<string, TrackPlaybackSettings>;
  tempo: number;
  zoom: number;
}

export interface ScorePlayerOut {
  score_id: string;
  title: string;
  status: string;
  source_format: string | null;
  playable: boolean;
  /** File alphaTab loads: the derived .mxl (converted .mscz) or the Guitar Pro source. */
  play_file_id: string | null;
  duration_seconds: number | null;
  library_id: string;
  library_name: string;
}

export interface AudioTrack {
  id: string;
  label: string;
  format: "mp3" | "ogg" | "midi";
  is_default: boolean;
  midi_channel_map: Record<string, string> | null;
  /** False while a MIDI track is still being rendered to MP3 by the worker. */
  ready: boolean;
  /** Readable error when the MIDI -> MP3 rendering failed. */
  error: string | null;
}

/** M8 page sync marker: which PDF page starts at which position of an audio track. */
export interface PageSync {
  page_number: number;
  audio_track_id: string;
  time_seconds: number;
  set_by: string | null;
  updated_at: string;
}

export interface ScorePdfOut {
  score_id: string;
  title: string;
  status: string;
  source_format: string | null;
  has_pdf: boolean;
  pdf_file_id: string | null;
  audio_tracks: AudioTrack[];
  library_id: string;
  library_name: string;
}

export interface SoundfontInfo {
  name: string;
  size_bytes: number;
  is_default: boolean;
}

/** M8 download with format choice: one downloadable file of a score (a source
 * file or a derived .mxl / PDF export), fetched via download-options. */
export interface DownloadOption {
  file_id: string;
  kind: "source" | "derived";
  format: string;
  label: string;
  filename: string;
  size_bytes: number | null;
}

/** M8: GET /scores/{id}/download-options. */
export interface DownloadOptions {
  score_id: string;
  title: string;
  options: DownloadOption[];
}

/** M10 recording variant tag, used to rank original versions first. */
export type EnrichmentVariant =
  | "album"
  | "single"
  | "ep"
  | "compilation"
  | "live"
  | "remix"
  | "other";

/** M10 metadata enrichment: one MusicBrainz search match (a Work or a Recording). */
export interface EnrichmentCandidate {
  mbid: string;
  entity_type: "work" | "recording";
  title: string;
  /** Artist credit for recordings; null for works until the preview lookup. */
  composer: string | null;
  artist_mbid: string | null;
  disambiguation: string | null;
  variant: EnrichmentVariant | null;
  /** The release (album) the recording appears on — helps verify the source. */
  album: string | null;
  album_date: string | null;
  score: number | null;
}

/** M10: GET /scores/{id}/enrichment/search. */
export interface EnrichmentSearchOut {
  query: string;
  entity_type: "work" | "recording";
  /** The canonical name of the artist the recording search was constrained
   * to (resolved server-side via MusicBrainz's fuzzy artist search from a
   * hint typed after a comma, the user composer field, or the composer
   * extracted from the original file); null for works or when the search
   * fell back to the title alone. */
  artist_filter: string | null;
  candidates: EnrichmentCandidate[];
}

/** M10 field-by-field preview: what applying the proposed value would do. */
export interface EnrichmentFieldPreview {
  current: string | null;
  proposed: string | null;
  action: "fill" | "overwrite" | "same" | "none";
}

/** M10: GET /scores/{id}/enrichment/preview. */
export interface EnrichmentPreviewOut {
  mbid: string;
  entity_type: "work" | "recording";
  title: string | null;
  composer: string | null;
  disambiguation: string | null;
  variant: EnrichmentVariant | null;
  album: string | null;
  album_date: string | null;
  /** Release-group genres (recordings only; often absent). */
  genre: string | null;
  /** Canonical Cover Art Archive front image of the release-group. */
  cover_url: string | null;
  /** fill | overwrite (custom thumbnail exists) | none (no cover); null for works. */
  cover_action: "fill" | "overwrite" | "none" | null;
  fields: Record<string, EnrichmentFieldPreview>;
}

/** M10: POST /scores/{id}/enrichment/apply — the updated score plus notes. */
export interface EnrichmentApplyOut {
  score: Score;
  notes: string[];
}
