import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { AlphaTabApi, model, PlayerMode, ScrollMode, Settings, synth } from "@coderline/alphatab";

type Track = model.Track;
type PositionChangedEventArgs = synth.PositionChangedEventArgs;
const PlayerState = synth.PlayerState;
import { api, apiBlob, ApiError } from "../api";
import { useAuth } from "../auth";
import type {
  PlaybackSettings,
  ScorePlayerOut,
  SoundfontInfo,
  TrackPlaybackSettings,
} from "../types";

function fmtTime(ms: number): string {
  const s = Math.max(0, Math.round(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

interface MixerRow {
  index: number;
  name: string;
  mute: boolean;
  solo: boolean;
  volume: number;
}

/** A score is playable in the notation player only with a derived .mxl (M2 pipeline). */
function playableInNotationPlayer(p: ScorePlayerOut | undefined): boolean {
  return !!p?.playable && !!p.musicxml_file_id;
}

export default function Player() {
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const { data: player, isLoading, error } = useQuery({
    queryKey: ["player", id],
    queryFn: () => api<ScorePlayerOut>(`/scores/${id}/player`),
    enabled: !!id,
    refetchOnWindowFocus: false,
    staleTime: Infinity,
  });
  const { data: saved } = useQuery({
    queryKey: ["playback-settings", id],
    queryFn: () => api<PlaybackSettings>(`/scores/${id}/playback-settings`),
    enabled: !!id,
    // The api instance is built once from `saved`: any refetch (window focus) would
    // change its identity, re-run the init effect and recreate alphaTab mid-session.
    refetchOnWindowFocus: false,
    staleTime: Infinity,
  });
  const { data: soundfonts } = useQuery({
    queryKey: ["soundfonts"],
    queryFn: () => api<SoundfontInfo[]>("/soundfonts"),
  });
  // Preferred soundfont comes from the user's own preferences; fall back to the default.
  const preferred = useMemo(() => {
    const p = user?.preferences?.soundfont;
    return typeof p === "string" ? p : null;
  }, [user]);
  const [soundfontName, setSoundfontName] = useState<string | null>(null);
  const activeSoundfont = useMemo(() => {
    const list = soundfonts ?? [];
    if (soundfontName && list.some((s) => s.name === soundfontName)) return soundfontName;
    if (preferred && list.some((s) => s.name === preferred)) return preferred;
    return list.find((s) => s.is_default)?.name ?? list[0]?.name ?? null;
  }, [soundfonts, soundfontName, preferred]);

  const containerRef = useRef<HTMLDivElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const pageRef = useRef<HTMLElement>(null);
  const apiRef = useRef<AlphaTabApi | null>(null);
  const saveTimer = useRef<number | undefined>(undefined);
  const zoomTimer = useRef<number | undefined>(undefined);
  const mxlBytesRef = useRef<Uint8Array | null>(null);
  const soundfontBytesRef = useRef<Uint8Array | null>(null);
  // Refs mirror state so debounced saves always read the latest values.
  const tracksRef = useRef<MixerRow[]>([]);
  const tempoRef = useRef(1);
  const zoomRef = useRef(1);

  const [loaded, setLoaded] = useState(false);
  const [synthReady, setSynthReady] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [pos, setPos] = useState(0);
  const [end, setEnd] = useState(0);
  const [tempo, setTempo] = useState(1);
  const [zoom, setZoom] = useState(1);
  const [zoomInput, setZoomInput] = useState(1);
  const [tracks, setTracks] = useState<MixerRow[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [soundfontMissing, setSoundfontMissing] = useState(false);
  const [soundfontError, setSoundfontError] = useState<string | null>(null);
  const [trackFilter, setTrackFilter] = useState<number | "all">("all");
  const trackFilterRef = useRef<number | "all">("all");
  const [fullscreen, setFullscreen] = useState(false);

  useEffect(() => {
    const onFs = () => setFullscreen(!!document.fullscreenElement);
    document.addEventListener("fullscreenchange", onFs);
    return () => document.removeEventListener("fullscreenchange", onFs);
  }, []);

  const toggleFullscreen = () => {
    if (document.fullscreenElement) document.exitFullscreen();
    else pageRef.current?.requestFullscreen();
  };

  const playable = playableInNotationPlayer(player);

  const persist = () => {
    if (!id) return;
    window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => {
      const trackSettings: Record<string, TrackPlaybackSettings> = {};
      for (const r of tracksRef.current) {
        if (r.mute || r.solo || r.volume !== 1) {
          trackSettings[String(r.index)] = { mute: r.mute, solo: r.solo, volume: r.volume };
        }
      }
      api<PlaybackSettings>(`/scores/${id}/playback-settings`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          tracks: trackSettings,
          tempo: tempoRef.current,
          zoom: zoomRef.current,
        }),
      }).catch(() => {
        /* saving playback settings is best-effort */
      });
    }, 500);
  };

  // Apply the saved playback settings to the local state once loaded.
  useEffect(() => {
    if (!saved) return;
    setZoom(saved.zoom);
    setZoomInput(saved.zoom);
    zoomRef.current = saved.zoom;
    setTempo(saved.tempo);
    tempoRef.current = saved.tempo;
  }, [saved]);

  // Create the alphaTab instance once the routing info, the saved playback
  // settings and the soundfont selection are all available. The zoom is part of
  // the deps: changing it recreates the api with the new display.scale (the scale
  // applied at construction is the reliable path; live updateSettings+render via
  // the worker renderer proved flaky in the browser).
  useEffect(() => {
    if (!playable || !player?.musicxml_file_id || saved === undefined) return;
    if (!containerRef.current || !scrollRef.current) return;
    if (soundfonts !== undefined && !activeSoundfont) {
      setSoundfontMissing(true);
      // still create the api so the score renders silently
    }

    const settings = new Settings();
    settings.core.enableLazyLoading = true;
    settings.player.enablePlayer = true;
    // playerMode defaults to Disabled: without it _hasCursor is false and no cursor
    // is ever created. We play through alphaSynth (no backing track / external media).
    settings.player.playerMode = PlayerMode.EnabledSynthesizer;
    settings.player.scrollElement = scrollRef.current;
    settings.player.scrollMode = ScrollMode.OffScreen;
    settings.player.enableCursor = true;
    settings.player.enableAnimatedBeatCursor = true;
    settings.player.enableElementHighlighting = true;
    // Click on the score seeks playback to the start of the clicked beat.
    settings.player.enableSeekToClick = true;
    settings.display.scale = zoomRef.current;

    const at = new AlphaTabApi(containerRef.current, settings);
    apiRef.current = at;

    // playerStateChanged is api-level; positionChanged lives on api.player, which is
    // null until the alphaSynth worker is up — wire it from playerReady.
    at.playerStateChanged.on((e) => setPlaying(e.state === PlayerState.Playing));
    at.error.on((e) => setLoadError(String((e as Error)?.message ?? e)));
    // In alphaTab 1.9 api.playerReady is actually readyForPlayback (fires only once
    // soundfont AND midi are loaded) — waiting for it to load the soundfont would
    // deadlock. Instead, poll until api.player exists (worker up), then wire the
    // player events and load the soundfont; playerReady then just enables the UI.
    at.playerReady.on(() => setSynthReady(true));
    let wired = false;
    const wireTimer = window.setInterval(() => {
      const p = at.player;
      if (!p || wired) return;
      wired = true;
      window.clearInterval(wireTimer);
      p.positionChanged.on((e: PositionChangedEventArgs) => {
        setPos(e.currentTime);
        setEnd(e.endTime);
      });
      p.soundFontLoadFailed.on((e) =>
        setSoundfontError(`Soundfont failed to load: ${(e as Error)?.message ?? e}`),
      );
      (async () => {
        try {
          if (!soundfontBytesRef.current) {
            const sf = activeSoundfont
              ? await apiBlob(`/soundfonts/${encodeURIComponent(activeSoundfont)}`)
              : await apiBlob("/soundfont");
            soundfontBytesRef.current = new Uint8Array(await sf.arrayBuffer());
          }
          at.loadSoundFont(soundfontBytesRef.current, false);
          setSoundfontMissing(false);
          setSoundfontError(null);
        } catch {
          setSoundfontMissing(true);
        }
      })();
    }, 200);
    at.midiLoaded.on((e: PositionChangedEventArgs) => setEnd(e.endTime));
    at.scoreLoaded.on((score) => {
      setLoaded(true);
      // api.load() without track indexes renders only the FIRST track: always apply
      // the current instrument filter explicitly (also re-applied after a zoom-triggered
      // api recreation, since scoreLoaded fires again on the new instance).
      const allTracks = score.tracks;
      const want = trackFilterRef.current;
      if (want === "all") at.renderTracks(allTracks);
      else {
        const t = allTracks.find((x) => x.index === want);
        if (t) at.renderTracks([t]);
      }
      const rows: MixerRow[] = score.tracks.map((t: Track) => {
        const s = saved.tracks[String(t.index)];
        return {
          index: t.index,
          name: t.name || `Track ${t.index + 1}`,
          mute: s?.mute ?? false,
          solo: s?.solo ?? false,
          volume: s?.volume ?? 1,
        };
      });
      setTracks(rows);
      tracksRef.current = rows;
      for (const t of score.tracks) {
        const s = saved.tracks[String(t.index)];
        if (!s) continue;
        if (s.mute) at.changeTrackMute([t], true);
        if (s.solo) at.changeTrackSolo([t], true);
        if (s.volume !== 1) at.changeTrackVolume([t], s.volume);
      }
      at.playbackSpeed = saved.tempo;
    });

    (async () => {
      try {
        // Cache the bytes: the api is recreated on zoom change and must not refetch.
        if (!mxlBytesRef.current) {
          const mxl = await apiBlob(`/scores/${id}/files/${player.musicxml_file_id}/download`);
          mxlBytesRef.current = new Uint8Array(await mxl.arrayBuffer());
        }
        at.load(mxlBytesRef.current);
      } catch (e) {
        setLoadError(e instanceof ApiError ? e.message : "Cannot load the score file");
      }
      // The soundfont is loaded from the playerReady handler above (api.loadSoundFont
      // is a no-op before the player worker exists).
    })();

    return () => {
      window.clearTimeout(saveTimer.current);
      window.clearInterval(wireTimer);
      at.destroy();
      apiRef.current = null;
    };
    // activeSoundfont is read at creation time; later changes hot-swap via onSoundfont.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playable, player?.musicxml_file_id, saved, id, zoom]);

  const togglePlay = () => {
    const at = apiRef.current;
    if (!at?.player) return;
    at.player.playPause();
  };

  const stop = () => {
    const at = apiRef.current;
    if (!at?.player) return;
    at.player.stop();
    setPos(0);
  };

  const seek = (ms: number) => {
    setPos(ms);
    if (apiRef.current) apiRef.current.timePosition = ms;
  };

  const onTempo = (v: number) => {
    setTempo(v);
    tempoRef.current = v;
    if (apiRef.current) apiRef.current.playbackSpeed = v;
    persist();
  };

  const onZoom = (v: number) => {
    // zoomInput tracks the slider immediately; the committed `zoom` (which recreates
    // the alphaTab api with the new display.scale) is debounced to avoid rebuilding
    // the score on every pixel of the drag.
    setZoomInput(v);
    zoomRef.current = v;
    persist();
    window.clearTimeout(zoomTimer.current);
    zoomTimer.current = window.setTimeout(() => setZoom(v), 250);
  };

  const onSoundfont = async (name: string) => {
    setSoundfontName(name);
    setSoundfontError(null);
    // Persist the per-user preference, then hot-swap the soundfont in alphaSynth.
    api("/auth/me", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ preferences: { soundfont: name } }),
    }).catch(() => {});
    try {
      const sf = await apiBlob(`/soundfonts/${encodeURIComponent(name)}`);
      soundfontBytesRef.current = new Uint8Array(await sf.arrayBuffer());
      apiRef.current?.loadSoundFont(soundfontBytesRef.current, false);
      setSoundfontMissing(false);
    } catch {
      setSoundfontMissing(true);
    }
  };

  const onTrackFilter = (value: string) => {
    const v: number | "all" = value === "all" ? "all" : Number(value);
    setTrackFilter(v);
    trackFilterRef.current = v;
    const at = apiRef.current;
    const all = at?.score?.tracks ?? [];
    if (!at || all.length === 0) return;
    at.renderTracks(v === "all" ? all : [all[Number(v)]]);
  };

  const updateTrack = (index: number, patch: Partial<Omit<MixerRow, "index" | "name">>) => {
    const next = tracksRef.current.map((r) => (r.index === index ? { ...r, ...patch } : r));
    tracksRef.current = next;
    setTracks(next);
    const at = apiRef.current;
    const t = at?.score?.tracks.find((x) => x.index === index);
    if (at && t) {
      if (patch.mute !== undefined) at.changeTrackMute([t], patch.mute);
      if (patch.solo !== undefined) at.changeTrackSolo([t], patch.solo);
      if (patch.volume !== undefined) at.changeTrackVolume([t], patch.volume);
    }
    persist();
  };

  // Back link: to the score's library when known, to the root otherwise.
  const backTo = player ? `/libraries/${player.library_id}` : "/";
  const backLabel = player ? `← ${player.library_name}` : "← Libraries";

  if (isLoading) return <main className="page"><p className="center">Loading…</p></main>;
  if (error || !player) {
    return (
      <main className="page">
        <p className="error">
          {error instanceof ApiError ? error.message : "Cannot load this score"}
        </p>
        <p><Link to={backTo}>{backLabel}</Link></p>
      </main>
    );
  }
  if (!playable) {
    // Routing by type: a PDF/audio/MIDI score must never open the notation player.
    const reason =
      player.source_format === "pdf"
        ? "PDF scores are played in the PDF player."
        : player.status === "pending" || player.status === "processing"
          ? "This score is still being converted — it becomes playable once ready."
          : player.status === "failed"
            ? "The conversion of this score failed — retry it from the library page."
            : "Only converted notation scores (.mscz/.gp/.gpx/.gp5 → .mxl) open in the notation player.";
    return (
      <main className="page">
        <div className="page-title">
          <h2>{player.title}</h2>
          <Link to={backTo} className="muted small">{backLabel}</Link>
        </div>
        <p className="muted">{reason}</p>
        {player.source_format === "pdf" && (
          <p><Link to={`/scores/${player.score_id}/pdf`}>Open in the PDF player →</Link></p>
        )}
      </main>
    );
  }

  return (
    <main className="page player-page" ref={pageRef}>
      <div className="page-head">
        <div className="page-title">
          <h2>{player.title}</h2>
          <Link to={backTo} className="muted small">{backLabel}</Link>
        </div>
      </div>
      {loadError && <p className="error">{loadError}</p>}
      {soundfontMissing && (
        <p className="error small">
          No soundfont configured (SOUNDFONTS_DIR/SOUNDFONT_PATH) — the score renders but stays silent.
        </p>
      )}
      {soundfontError && <p className="error small">{soundfontError}</p>}
      <div className="transport">
        <button
          className="icon-btn"
          onClick={togglePlay}
          disabled={!loaded || !synthReady}
          title={playing ? "Pause" : "Play"}
        >
          {playing ? (
            <svg viewBox="0 0 16 16" width="16" height="16" aria-label="Pause">
              <rect x="3" y="2" width="4" height="12" fill="currentColor" />
              <rect x="9" y="2" width="4" height="12" fill="currentColor" />
            </svg>
          ) : (
            <svg viewBox="0 0 16 16" width="16" height="16" aria-label="Play">
              <path d="M4 2 L14 8 L4 14 Z" fill="currentColor" />
            </svg>
          )}
        </button>
        <button className="icon-btn ghost" onClick={stop} disabled={!loaded} title="Stop">
          <svg viewBox="0 0 16 16" width="16" height="16" aria-label="Stop">
            <rect x="3" y="3" width="10" height="10" fill="currentColor" />
          </svg>
        </button>
        <span className="time">{fmtTime(pos)}</span>
        <input
          type="range"
          min={0}
          max={Math.max(end, 1)}
          step={100}
          value={pos}
          onChange={(e) => seek(Number(e.target.value))}
          disabled={!loaded}
        />
        <span className="time">{fmtTime(end)}</span>
        <label className="small">
          Tempo
          <input
            type="range"
            min={0.5}
            max={1.5}
            step={0.05}
            value={tempo}
            onChange={(e) => onTempo(Number(e.target.value))}
          />
          <span>{tempo.toFixed(2)}×</span>
        </label>
        <label className="small">
          Zoom
          <input
            type="range"
            min={0.5}
            max={2}
            step={0.05}
            value={zoomInput}
            onChange={(e) => onZoom(Number(e.target.value))}
          />
          <span>{Math.round(zoomInput * 100)}%</span>
        </label>
        {tracks.length > 1 && (
          <label className="small">
            Instrument
            <select
              value={trackFilter}
              onChange={(e) => onTrackFilter(e.target.value)}
            >
              <option value="all">All instruments</option>
              {tracks.map((t) => (
                <option key={t.index} value={t.index}>
                  {t.name}
                </option>
              ))}
            </select>
          </label>
        )}
        {(soundfonts?.length ?? 0) > 0 && (
          <label className="small">
            Soundfont
            <select value={activeSoundfont ?? ""} onChange={(e) => onSoundfont(e.target.value)}>
              {soundfonts!.map((s) => (
                <option key={s.name} value={s.name}>
                  {s.name}
                  {s.is_default ? " (default)" : ""}
                </option>
              ))}
            </select>
          </label>
        )}
        <span className="spacer" />
        <button
          className="icon-btn ghost"
          onClick={toggleFullscreen}
          title={fullscreen ? "Exit full screen" : "Full screen"}
        >
          {fullscreen ? (
            <svg viewBox="0 0 16 16" width="16" height="16" aria-label="Exit full screen">
              <path d="M6 2v4H2M10 2v4h4M6 14v-4H2M10 14v-4h4" fill="none" stroke="currentColor" strokeWidth="1.6" />
            </svg>
          ) : (
            <svg viewBox="0 0 16 16" width="16" height="16" aria-label="Full screen">
              <path d="M2 6V2h4M10 2h4v4M14 10v4h-4M6 14H2v-4" fill="none" stroke="currentColor" strokeWidth="1.6" />
            </svg>
          )}
        </button>
      </div>
      <div className="player-body">
        <div className="player-scroll" ref={scrollRef}>
          <div ref={containerRef} className="at-container" />
        </div>
        <aside className="mixer">
          <h3>Mixer</h3>
          {tracks.map((t) => (
            <div key={t.index} className="mixer-row">
              <span className="mixer-name" title={t.name}>{t.name}</span>
              <span className="mixer-controls">
                <button
                  className={t.mute ? "toggle toggle-mute active" : "toggle toggle-mute"}
                  title="Mute"
                  onClick={() => updateTrack(t.index, { mute: !t.mute })}
                >
                  M
                </button>
                <button
                  className={t.solo ? "toggle toggle-solo active" : "toggle toggle-solo"}
                  title="Solo"
                  onClick={() => updateTrack(t.index, { solo: !t.solo })}
                >
                  S
                </button>
                <input
                  type="range"
                  min={0}
                  max={2}
                  step={0.05}
                  value={t.volume}
                  onChange={(e) => updateTrack(t.index, { volume: Number(e.target.value) })}
                />
                <span className="small">{Math.round(t.volume * 100)}%</span>
              </span>
            </div>
          ))}
        </aside>
      </div>
    </main>
  );
}
