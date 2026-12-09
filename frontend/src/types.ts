export interface User {
  id: string;
  email: string;
  display_name: string;
  is_admin: boolean;
  preferences: Record<string, unknown>;
}

/** Public auth capabilities (GET /auth/config): drives the SSO button and the
 * create-account tab on the login page. */
export interface AuthConfig {
  oidc_enabled: boolean;
  allow_local_registration: boolean;
}

export interface Library {
  id: string;
  name: string;
  description: string | null;
  created_at: string;
  updated_at: string;
  role: string | null;
  score_count: number;
  has_cover: boolean;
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
  musicxml_file_id: string | null;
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
