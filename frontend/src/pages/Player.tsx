import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { AlphaTabApi, LayoutMode, model, PlayerMode, ScrollMode, Settings, synth } from "@coderline/alphatab";
import { applyDisplayMode, pickMode, type DisplayMode, type StaveCaps } from "../alphatabDisplay";

import { drawPageSeparators, printScoreToPdf } from "../printScore";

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

/** Playable in the notation player with a file alphaTab loads: the derived .mxl
 * (converted .mscz) or a natively-imported source file (Guitar Pro GP3-GP8,
 * tablature preserved, MusicXML, alphaTex or Capella). */
function playableInNotationPlayer(p: ScorePlayerOut | undefined): boolean {
  return !!p?.playable && !!p.play_file_id;
}

export default function Player() {
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const { t } = useTranslation();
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
  const scoreBytesRef = useRef<Uint8Array | null>(null);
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
  // Selected instruments (eye toggles in the mixer): when the selection is non-empty,
  // only the selected tracks are rendered (their eye buttons highlighted yellow, plain
  // eye); the others show an eye-slash. Empty selection = normal display, all visible.
  const [selectedTracks, setSelectedTracks] = useState<ReadonlySet<number>>(new Set());
  const selectedTracksRef = useRef<ReadonlySet<number>>(new Set());
  // Default: both staves as authored by the file. "tab"/"standard" apply only to the
  // staves that support them (see StaveCaps) and never raise an error.
  const [displayMode, setDisplayMode] = useState<DisplayMode>("both");
  const displayModeRef = useRef<DisplayMode>("both");
  const staveCapsRef = useRef(new WeakMap<object, StaveCaps>());
  const [staveAvail, setStaveAvail] = useState<StaveCaps>({ tab: true, std: true });
  const [fullscreen, setFullscreen] = useState(false);
  // Collapsible second row of the transport bar (notation / instrument / soundfont),
  // expanded by default.
  const [showOptions, setShowOptions] = useState(true);
  // Layout engine: "page" (default) justifies every system (row) to the full width —
  // one very dense bar stretches the whole row; "parchment" keeps page-style rows but
  // sizes each bar by the file's own layout (variable widths, ragged right edge).
  const [layoutMode, setLayoutMode] = useState<"page" | "parchment">("page");
  // Mixer visibility. Wide screens: side panel on the right, open by default.
  // Narrow screens (tablet/phone, <= 1024px): panel stacked above the score,
  // closed by default — the fixed-width side panel would squeeze the score to
  // nothing on a phone. A single transport bar button toggles it in both
  // layouts; crossing the breakpoint restores the automatic default of the
  // new mode (open on wide, closed on narrow), dropping any manual toggle.
  const [isNarrow, setIsNarrow] = useState(
    () => window.matchMedia("(max-width: 1024px)").matches,
  );
  const [mixerOpenOverride, setMixerOpenOverride] = useState<boolean | null>(null);
  const mixerOpen = mixerOpenOverride ?? !isNarrow;

  useEffect(() => {
    const onFs = () => setFullscreen(!!document.fullscreenElement);
    document.addEventListener("fullscreenchange", onFs);
    return () => document.removeEventListener("fullscreenchange", onFs);
  }, []);

  useEffect(() => {
    const mq = window.matchMedia("(max-width: 1024px)");
    const onChange = (e: MediaQueryListEvent) => {
      setIsNarrow(e.matches);
      setMixerOpenOverride(null);
    };
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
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
    if (!playable || !player?.play_file_id || saved === undefined) return;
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
    settings.display.layoutMode =
      layoutMode === "parchment" ? LayoutMode.Parchment : LayoutMode.Page;
    // alphaTab paints secondary voices (voice.index !== 0) with secondaryGlyphColor,
    // which defaults to black at alpha 100/255 (~40% opacity) — gray on white.
    // Align them on the main glyph color (opaque black by default); assigned by
    // reference so a future change of mainGlyphColor in this block applies to both.
    settings.display.resources.secondaryGlyphColor =
      settings.display.resources.mainGlyphColor;

    const at = new AlphaTabApi(containerRef.current, settings);
    apiRef.current = at;

    // playerStateChanged is api-level; positionChanged lives on api.player, which is
    // null until the alphaSynth worker is up — wire it from playerReady.
    at.playerStateChanged.on((e) => setPlaying(e.state === PlayerState.Playing));
    at.error.on((e) => setLoadError(String((e as Error)?.message ?? e)));
    // Show A4 page boundaries in the preview after every render (the print clone
    // built by printScoreToPdf cuts between systems only, never inside one).
    at.renderFinished.on(() => {
      if (containerRef.current) drawPageSeparators(containerRef.current);
    });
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
        setSoundfontError(
          t("player.soundfontLoadFailed", { message: (e as Error)?.message ?? String(e) }),
        ),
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
      // Snapshot the display capabilities each stave declares in the file BEFORE
      // mutating anything (forcing tablature on a non-stringed MuseScore staff makes
      // alphaTab throw), then apply the current display mode before the first render
      // (re-applied after a zoom-triggered api recreation, since scoreLoaded fires
      // again on the new instance).
      const caps = new WeakMap<object, StaveCaps>();
      const avail: StaveCaps = { tab: false, std: false };
      for (const t of score.tracks) {
        for (const st of t.staves) {
          const c = {
            tab: st.showTablature,
            std: st.showStandardNotation || !st.showTablature,
          };
          caps.set(st, c);
          avail.tab = avail.tab || c.tab;
          avail.std = avail.std || c.std;
        }
      }
      staveCapsRef.current = caps;
      setStaveAvail(avail);
      applyDisplayMode(score, pickMode(displayModeRef.current, avail), caps);
      // String tuning inline at the left of the first system (alphaTab 1.9
      // TuningDisplayMode.Staff): each note name faces its tab line, first system only.
      // Guitar Pro files declare perTrackDisplayTuning=false for every track (tuning
      // hidden when authored), so the per-track map is cleared to actually show it.
      // Staves without tablature (percussion, standard-only) are skipped by alphaTab.
      score.stylesheet.globalDisplayTuning = true;
      score.stylesheet.tuningDisplayMode = model.TuningDisplayMode.Staff;
      score.stylesheet.perTrackDisplayTuning = null;
      // api.load() without track indexes renders only the FIRST track: always render
      // the visible tracks explicitly (also re-applied after a zoom-triggered api
      // recreation, since scoreLoaded fires again on the new instance).
      const allTracks = score.tracks;
      const sel = selectedTracksRef.current;
      at.renderTracks(sel.size === 0 ? allTracks : allTracks.filter((t) => sel.has(t.index)));
      const rows: MixerRow[] = score.tracks.map((track: Track) => {
        const s = saved.tracks[String(track.index)];
        return {
          index: track.index,
          name: track.name || t("player.trackFallback", { number: track.index + 1 }),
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
        if (!scoreBytesRef.current) {
          // .mxl (converted .mscz) or a natively-imported source file (Guitar Pro,
          // MusicXML, alphaTex, Capella) — alphaTab detects the format from the
          // bytes and imports it natively, tablature included.
          const scoreFile = await apiBlob(
            `/scores/${id}/files/${player.play_file_id}/download`,
          );
          scoreBytesRef.current = new Uint8Array(await scoreFile.arrayBuffer());
        }
        at.load(scoreBytesRef.current);
      } catch (e) {
        setLoadError(e instanceof ApiError ? e.message : t("player.cannotLoadScoreFile"));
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
  }, [playable, player?.play_file_id, saved, id, zoom, layoutMode]);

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

  const onDisplayMode = (mode: DisplayMode) => {
    setDisplayMode(mode);
    displayModeRef.current = mode;
    const at = apiRef.current;
    if (!at?.score) return;
    applyDisplayMode(at.score, pickMode(mode, staveAvail), staveCapsRef.current);
    at.render();
  };

  // Eye toggle in the mixer: adds/removes an instrument from the selection. With a
  // non-empty selection only the selected tracks are rendered (their eye buttons
  // highlighted yellow, plain eye; the others eye-slashed). Empty selection = normal
  // display with all instruments visible.
  const toggleTrackVisible = (index: number) => {
    const next = new Set(selectedTracksRef.current);
    if (next.has(index)) next.delete(index);
    else next.add(index);
    selectedTracksRef.current = next;
    setSelectedTracks(next);
    const at = apiRef.current;
    const all = at?.score?.tracks ?? [];
    if (!at || all.length === 0) return;
    at.renderTracks(next.size === 0 ? all : all.filter((t) => next.has(t.index)));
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
  const backLabel = player ? `← ${player.library_name}` : t("common.backToLibraries");

  if (isLoading)
    return (
      <main className="page">
        <p className="center">{t("common.loading")}</p>
      </main>
    );
  if (error || !player) {
    return (
      <main className="page">
        <p className="error">
          {error instanceof ApiError ? error.message : t("common.cannotLoadScore")}
        </p>
        <p>
          <Link to={backTo}>{backLabel}</Link>
        </p>
      </main>
    );
  }
  if (!playable) {
    // Routing by type: a PDF/audio/MIDI score must never open the notation player.
    const reason =
      player.source_format === "pdf"
        ? t("player.reasonPdf")
        : player.status === "pending" || player.status === "processing"
          ? t("player.reasonConverting")
          : player.status === "failed"
            ? t("player.reasonFailed")
            : t("player.reasonUnsupported");
    return (
      <main className="page">
        <div className="page-title">
          <h2>{player.title}</h2>
          <Link to={backTo} className="muted small">
            {backLabel}
          </Link>
        </div>
        <p className="muted">{reason}</p>
        {player.source_format === "pdf" && (
          <p>
            <Link to={`/scores/${player.score_id}/pdf`}>{t("player.openInPdfPlayer")}</Link>
          </p>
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
        <p className="error small">{t("player.noSoundfont")}</p>
      )}
      {soundfontError && <p className="error small">{soundfontError}</p>}
      <div className="transport">
        <button
          className="icon-btn"
          onClick={togglePlay}
          disabled={!loaded || !synthReady}
          title={playing ? t("common.pause") : t("common.play")}
        >
          {playing ? (
            <svg viewBox="0 0 16 16" width="16" height="16" aria-label={t("common.pause")}>
              <rect x="3" y="2" width="4" height="12" fill="currentColor" />
              <rect x="9" y="2" width="4" height="12" fill="currentColor" />
            </svg>
          ) : (
            <svg viewBox="0 0 16 16" width="16" height="16" aria-label={t("common.play")}>
              <path d="M4 2 L14 8 L4 14 Z" fill="currentColor" />
            </svg>
          )}
        </button>
        <button
          className="icon-btn ghost"
          onClick={stop}
          disabled={!loaded}
          title={t("common.stop")}
        >
          <svg viewBox="0 0 16 16" width="16" height="16" aria-label={t("common.stop")}>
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
          {t("player.tempo")}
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
          {t("common.zoom")}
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
        <span className="spacer" />
        <button
          className="icon-btn ghost"
          onClick={() => {
            if (containerRef.current) void printScoreToPdf(containerRef.current, apiRef.current);
          }}
          disabled={!loaded}
          title={t("player.printToPdfTitle")}
          aria-label={t("player.printToPdf")}
        >
          <svg viewBox="0 0 16 16" width="16" height="16">
            <path
              d="M4 6V2h8v4M4 13H2V7h12v6h-2M4 11h8v3H4z"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.4"
              strokeLinejoin="round"
            />
          </svg>
        </button>
        <button
          className="icon-btn ghost"
          onClick={toggleFullscreen}
          title={fullscreen ? t("common.exitFullscreen") : t("common.fullscreen")}
        >
          {fullscreen ? (
            <svg
              viewBox="0 0 16 16"
              width="16"
              height="16"
              aria-label={t("common.exitFullscreen")}
            >
              <path d="M6 2v4H2M10 2v4h4M6 14v-4H2M10 14v-4h4" fill="none" stroke="currentColor" strokeWidth="1.6" />
            </svg>
          ) : (
            <svg viewBox="0 0 16 16" width="16" height="16" aria-label={t("common.fullscreen")}>
              <path d="M2 6V2h4M10 2h4v4M14 10v4h-4M6 14H2v-4" fill="none" stroke="currentColor" strokeWidth="1.6" />
            </svg>
          )}
        </button>
        <button
          className="icon-btn ghost"
          onClick={() => setShowOptions((v) => !v)}
          title={showOptions ? t("player.hideOptions") : t("player.showOptions")}
          aria-label={t("player.displayOptions")}
        >
          <svg viewBox="0 0 16 16" width="16" height="16">
            <path
              d={showOptions ? "M4 10 L8 6 L12 10" : "M4 6 L8 10 L12 6"}
              fill="none"
              stroke="currentColor"
              strokeWidth="1.6"
            />
          </svg>
        </button>
        {/* Mixer toggle: same icon-btn ghost style as the display-options
            toggle. Single toggle for both layouts — on wide screens it
            collapses the side panel, on narrow screens the panel stacked
            above the score. */}
        <button
          className="icon-btn ghost mixer-toggle"
          onClick={() => setMixerOpenOverride(!mixerOpen)}
          title={t("player.mixer")}
          aria-label={t("player.mixer")}
          aria-expanded={mixerOpen}
        >
          <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
            <path
              d="M2 4h7.5M12.5 4H14M2 8h1.5M6.5 8H14M2 12h8.5M13.5 12H14"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.4"
              strokeLinecap="round"
            />
            <circle cx="11" cy="4" r="1.5" fill="none" stroke="currentColor" strokeWidth="1.4" />
            <circle cx="5" cy="8" r="1.5" fill="none" stroke="currentColor" strokeWidth="1.4" />
            <circle cx="12" cy="12" r="1.5" fill="none" stroke="currentColor" strokeWidth="1.4" />
          </svg>
        </button>
        {showOptions && (
          <>
            <div className="transport-break" />
            <label className="small">
          {t("player.layout")}
          <select
            value={layoutMode}
            onChange={(e) => setLayoutMode(e.target.value as "page" | "parchment")}
          >
            <option value="page">{t("player.layoutPage")}</option>
            <option value="parchment">{t("player.layoutParchment")}</option>
          </select>
        </label>
            <label className="small">
          {t("player.notation")}
          <select
            value={pickMode(displayMode, staveAvail)}
            onChange={(e) => onDisplayMode(e.target.value as DisplayMode)}
          >
            <option value="tab" disabled={!staveAvail.tab}>
              {t("player.tab")}
            </option>
            <option value="standard" disabled={!staveAvail.std}>
              {t("player.standard")}
            </option>
            <option value="both" disabled={!(staveAvail.tab && staveAvail.std)}>
              {t("player.both")}
            </option>
          </select>
        </label>
        {(soundfonts?.length ?? 0) > 0 && (
          <label className="small">
            {t("player.soundfont")}
            <select value={activeSoundfont ?? ""} onChange={(e) => onSoundfont(e.target.value)}>
              {soundfonts!.map((s) => (
                <option key={s.name} value={s.name}>
                  {s.name}
                  {s.is_default ? t("common.defaultSuffix") : ""}
                </option>
              ))}
            </select>
          </label>
        )}
          </>
        )}
      </div>
      <div className="player-body">
        {/* Music notation (standard + tablature) is written left-to-right
            worldwide, including in RTL locales: the rendering surface stays LTR
            even when the UI language is RTL (Arabic), otherwise alphaTab's
            absolutely-positioned layout and the scroll origin get mirrored. */}
        <div className="player-scroll" ref={scrollRef} dir="ltr">
          <div ref={containerRef} className="at-container" dir="ltr" />
        </div>
        {mixerOpen && (
          <aside className="mixer">
            <h3>{t("player.mixer")}</h3>
          {tracks.map((row) => (
            <div key={row.index} className="mixer-row">
              <span className="mixer-name" title={row.name}>
                {row.name}
              </span>
              <span className="mixer-controls">
                <button
                  className={
                    selectedTracks.has(row.index)
                      ? "toggle toggle-hide active"
                      : "toggle toggle-hide"
                  }
                  title={
                    selectedTracks.has(row.index)
                      ? t("player.removeFromSelection")
                      : t("player.addToSelection")
                  }
                  onClick={() => toggleTrackVisible(row.index)}
                >
                  {selectedTracks.size > 0 && !selectedTracks.has(row.index) ? (
                    <svg viewBox="0 0 16 16" width="14" height="14" aria-label={t("player.show")}>
                      <path d="M2 3l12 10M14 8s-2.5-4.5-6-4.5c-1.4 0-2.7.5-3.7 1.3M2 8s2.5 4.5 6 4.5c1.4 0 2.7-.5 3.7-1.3" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round"/>
                      <circle cx="8" cy="8" r="1.8" fill="none" stroke="currentColor" strokeWidth="1.4"/>
                    </svg>
                  ) : (
                    <svg viewBox="0 0 16 16" width="14" height="14" aria-label={t("player.hide")}>
                      <path d="M1.5 8S4 3.5 8 3.5 14.5 8 14.5 8 12 12.5 8 12.5 1.5 8 1.5 8z" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round"/>
                      <circle cx="8" cy="8" r="1.8" fill="none" stroke="currentColor" strokeWidth="1.4"/>
                    </svg>
                  )}
                </button>
                <button
                  className={row.mute ? "toggle toggle-mute active" : "toggle toggle-mute"}
                  title={t("player.mute")}
                  onClick={() => updateTrack(row.index, { mute: !row.mute })}
                >
                  M
                </button>
                <button
                  className={row.solo ? "toggle toggle-solo active" : "toggle toggle-solo"}
                  title={t("player.solo")}
                  onClick={() => updateTrack(row.index, { solo: !row.solo })}
                >
                  S
                </button>
                <input
                  type="range"
                  min={0}
                  max={2}
                  step={0.05}
                  value={row.volume}
                  onChange={(e) => updateTrack(row.index, { volume: Number(e.target.value) })}
                />
                <span className="small">{Math.round(row.volume * 100)}%</span>
              </span>
            </div>
          ))}
        </aside>
        )}
      </div>
    </main>
  );
}
