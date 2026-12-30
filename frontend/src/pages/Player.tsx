import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { AlphaTabApi, LayoutMode, model, PlayerMode, ScrollMode, Settings, synth } from "@coderline/alphatab";
import { applyDisplayMode, pickMode, type DisplayMode, type StaveCaps } from "../alphatabDisplay";
import { useSettingsPanel } from "../useSettingsPanel";

import { drawPageSeparators, printScoreToPdf, surfacePages, type SurfacePage } from "../printScore";

type Track = model.Track;
type PositionChangedEventArgs = synth.PositionChangedEventArgs;
const PlayerState = synth.PlayerState;
import { api, apiBlob, ApiError } from "../api";
import { useAuth } from "../auth";
import type {
  AudioTrack,
  PageSync,
  PlaybackSettings,
  ScorePlayerOut,
  SoundfontInfo,
  TrackPlaybackSettings,
} from "../types";

/** Full A4 page aspect (297mm / 210mm) for the paged notation view. */
const A4_ASPECT = 297 / 210;
/** Padding of .player-scroll (0.75rem on each side) subtracted from the available size. */
const PAGE_PADDING = 24;
/** Extra top margin inside the displayed A4 page, in (unscaled) surface px. */
const PAGE_TOP_MARGIN = 24;

type FitMode = "width" | "height" | "page" | "custom";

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
  // Audio files attached to the score (any member can read them); the first entry
  // of the source selector is always "Original file" (alphaTab synthesis). Unlike
  // the "player"/"playback-settings" queries (which feed the api-creation effect
  // and must stay stable), this one may refetch on window focus: a track attached
  // from the score edition dialog then appears in the selector without a reload.
  const { data: audioTracks = [] } = useQuery({
    queryKey: ["audio-tracks", id],
    queryFn: () => api<AudioTrack[]>(`/scores/${id}/audio-tracks`),
    enabled: !!id,
    // Poll while a MIDI track is still being rendered to MP3 by the worker.
    refetchInterval: (query) =>
      query.state.data?.some((t) => t.format === "midi" && !t.ready && !t.error) ? 3000 : false,
  });
  // Page sync markers of this score (all audio tracks); the marker button and the
  // automatic page turning use the ones of the active track.
  const queryClient = useQueryClient();
  const { data: syncs = [] } = useQuery({
    queryKey: ["page-syncs", id],
    queryFn: () => api<PageSync[]>(`/scores/${id}/page-syncs`),
    enabled: !!id,
    refetchOnWindowFocus: false,
    staleTime: Infinity,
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
    if (list.length > 0) return list.find((s) => s.is_default)?.name ?? list[0].name;
    // Offline with no cached soundfont list: the preference from the cached
    // profile still names the soundfont that was downloaded with the package
    // (downloadScore caches /soundfonts/<preferred>).
    return preferred;
  }, [soundfonts, soundfontName, preferred]);

  const containerRef = useRef<HTMLDivElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const pageRef = useRef<HTMLElement>(null);
  const apiRef = useRef<AlphaTabApi | null>(null);
  const saveTimer = useRef<number | undefined>(undefined);
  const zoomTimer = useRef<number | undefined>(undefined);
  const scoreBytesRef = useRef<Uint8Array | null>(null);
  const soundfontBytesRef = useRef<Uint8Array | null>(null);
  // Refs mirror state so debounced saves and event handlers always read the latest values.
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
  // Layout engine: "page" renders real A4 pages (paged viewport, page turning);
  // "parchment" keeps the continuous scroll with page-style rows sized by the file's
  // own layout (variable widths, ragged right edge).
  const [layoutMode, setLayoutMode] = useState<"page" | "parchment">("page");
  // Fit mode of the A4 page in "page" layout (same options as the PDF viewer).
  const [fitMode, setFitMode] = useState<FitMode>("width");
  // Current A4 page (1-based) and the pages of the alphaTab surface (start offset +
  // real content bottom, computed after every render, breaks only between systems).
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState<SurfacePage[]>([]);
  const [containerSize, setContainerSize] = useState({ w: 0, h: 0 });
  // Audio source: "" = "Original file" (alphaTab synthesis, cursor + mixer);
  // a track id = plain audio playback with page markers (mixer hidden).
  const [audioSource, setAudioSource] = useState("");
  const audioRef = useRef<HTMLAudioElement>(null);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  // Settings panel (audio source / layout / fit / notation / mixer / soundfont):
  // same open/close behavior as the former mixer panel — see useSettingsPanel.
  const { open: settingsOpen, toggle: toggleSettings } = useSettingsPanel();

  const pageMode = layoutMode === "page";
  const activeTrack = useMemo(
    () => (audioSource ? (audioTracks.find((tr) => tr.id === audioSource) ?? null) : null),
    [audioSource, audioTracks],
  );
  const audioMode = !!activeTrack;
  // Markers of the active audio track, ordered by audio position.
  const trackSyncs = useMemo(
    () =>
      syncs
        .filter((s) => s.audio_track_id === activeTrack?.id)
        .sort((a, b) => a.time_seconds - b.time_seconds),
    [syncs, activeTrack?.id],
  );
  const pageMarker = trackSyncs.find((s) => s.page_number === page) ?? null;
  const pageStarts = useMemo(() => pages.map((p) => p.start), [pages]);
  const pageCount = pages.length;
  // Fixed layout width of the alphaTab canvas in page mode (alphaTab renders at scale
  // 1): the number of bars per line never changes with the fit mode. The fit modes
  // and the zoom only apply a CSS scale on the whole canvas (see pageScale).
  const layoutWidth = useMemo(() => {
    if (!pageMode || containerSize.w === 0) return 0;
    return Math.max(containerSize.w - PAGE_PADDING, 100);
  }, [pageMode, containerSize]);
  // CSS scale applied to the whole canvas: the A4 page on screen is
  // layoutWidth * pageScale wide. "width" = natural size (scale 1), "height" and
  // "page" shrink the page to fit the container height, "custom" = zoom slider.
  const pageScale = useMemo(() => {
    if (!pageMode || layoutWidth === 0) return 1;
    const availH = containerSize.h - PAGE_PADDING;
    const heightScale = availH / (layoutWidth * A4_ASPECT);
    if (fitMode === "height") return Math.max(heightScale, 0.1);
    if (fitMode === "page") return Math.max(Math.min(1, heightScale), 0.1);
    if (fitMode === "custom") return Math.min(Math.max(zoom, 0.2), 2.5);
    return 1; // "width"
  }, [pageMode, layoutWidth, containerSize.h, fitMode, zoom]);
  // On-screen A4 page size in CSS px.
  const pageWidth = layoutWidth * pageScale;
  // Refs mirrored for the alphaTab event handlers (wired once at api creation).
  const pageModeRef = useRef(pageMode);
  const audioModeRef = useRef(audioMode);
  const pageStartsRef = useRef<number[]>([]);
  const pageScaleRef = useRef(1);
  useEffect(() => {
    pageModeRef.current = pageMode;
    audioModeRef.current = audioMode;
    pageStartsRef.current = pageStarts;
    pageScaleRef.current = pageScale;
  }, [pageMode, audioMode, pageStarts, pageScale]);
  // Real content height of the current page in surface px (bottom of its last
  // system minus the page start). The page window itself stays one A4 capacity
  // (grown on the last page if needed), but the CONTENT is clipped at this height:
  // the first system of the next page starts before start+C (that is what triggered
  // the break), and must not peek at the bottom of the current page.
  const pageContentHeight = useMemo(() => {
    const cur = pages[page - 1];
    return cur ? cur.end - cur.start : layoutWidth * A4_ASPECT;
  }, [pages, page, layoutWidth]);
  const pageWindowHeight = Math.max(layoutWidth * A4_ASPECT, pageContentHeight);

  useEffect(() => {
    const onFs = () => setFullscreen(!!document.fullscreenElement);
    document.addEventListener("fullscreenchange", onFs);
    return () => document.removeEventListener("fullscreenchange", onFs);
  }, []);

  const playable = playableInNotationPlayer(player);

  // Measure the scroll container when the player page mounts, on window resize and
  // on fullscreen changes — NOT with a ResizeObserver on the element itself, so that
  // opening/closing the settings panel (which narrows .player-scroll) does not change
  // the layout width: the number of bars per line must stay constant. `playable` is
  // in the deps because the scroll element only exists once the player page is actually
  // mounted (the loading/error early-returns render no .player-scroll).
  useEffect(() => {
    if (!pageMode) return;
    const el = scrollRef.current;
    if (!el) return;
    const measure = () => setContainerSize({ w: el.clientWidth, h: el.clientHeight });
    measure();
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, [pageMode, fullscreen, playable]);

  const toggleFullscreen = () => {
    if (document.fullscreenElement) document.exitFullscreen();
    else pageRef.current?.requestFullscreen();
  };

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
  // settings and the soundfont selection are all available. The zoom (parchment)
  // or the layout width (page layout) is part of the deps: changing it recreates
  // the api (the scale applied at construction is the reliable path; live
  // updateSettings+render via the worker renderer proved flaky in the browser).
  // In page mode the canvas always renders at scale 1 into the fixed layoutWidth;
  // the fit/zoom only scales the canvas via CSS (pageScale), without recreating
  // the api — the number of bars per line stays constant.
  useEffect(() => {
    if (!playable || !player?.play_file_id || saved === undefined) return;
    if (!containerRef.current || !scrollRef.current) return;
    if (pageMode && layoutWidth < 50) return;
    if (soundfonts !== undefined && !activeSoundfont) {
      setSoundfontMissing(true);
      // still create the api so the score renders silently
    }

    const settings = new Settings();
    if (pageMode) {
      // Paged A4 view: render at scale 1 into a fixed-width container (the page
      // width IS the zoom), without lazy loading so every system is in the DOM
      // and the page breaks can be computed; scrolling is handled by the paged
      // viewport, not by alphaTab.
      settings.core.enableLazyLoading = false;
      settings.display.scale = 1;
      settings.player.scrollMode = ScrollMode.Off;
    } else {
      settings.core.enableLazyLoading = true;
      settings.display.scale = zoomRef.current;
      settings.player.scrollMode = ScrollMode.OffScreen;
    }
    settings.player.enablePlayer = true;
    // playerMode defaults to Disabled: without it _hasCursor is false and no cursor
    // is ever created. We play through alphaSynth (no backing track / external media).
    settings.player.playerMode = PlayerMode.EnabledSynthesizer;
    settings.player.scrollElement = scrollRef.current;
    settings.player.enableCursor = true;
    settings.player.enableAnimatedBeatCursor = true;
    settings.player.enableElementHighlighting = true;
    // Click on the score seeks playback to the start of the clicked beat. In page mode
    // the canvas is CSS-scaled, which breaks alphaTab's built-in coordinate mapping, so
    // the seek is handled by our own onCanvasClick (coordinates divided by pageScale).
    settings.player.enableSeekToClick = !pageMode;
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
    at.renderFinished.on(() => {
      if (!containerRef.current) return;
      if (pageModeRef.current) {
        // Real A4 pages (full 210x297 aspect): recompute the pages after every render,
        // using the known fixed layout width for the page capacity (the SVG's own width
        // may not match it under the CSS scale). Breaks only ever happen between
        // systems, never inside one; each page also records its real content bottom so
        // the viewport can grow past one A4 capacity on the last page instead of
        // clipping its last system (the print clone never clips: its page divs are
        // auto-height).
        const pgs = surfacePages(containerRef.current, A4_ASPECT, layoutWidth);
        pageStartsRef.current = pgs.map((p) => p.start);
        setPages(pgs);
        setPage((prev) => Math.min(Math.max(1, prev), Math.max(pgs.length, 1)));
      } else {
        // Show A4 page boundaries in the preview (the print clone built by
        // printScoreToPdf cuts between systems only, never inside one).
        drawPageSeparators(containerRef.current);
      }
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
        // Page layout + "Original file": advance the displayed A4 page with the
        // playback cursor (beat Y -> page containing it).
        if (pageModeRef.current && !audioModeRef.current) {
          const lookup = at.tickCache;
          const bounds = at.renderer.boundsLookup;
          if (lookup && bounds && at.score) {
            const trackSet = new Set(at.score.tracks.map((tr) => tr.index));
            const r = lookup.findBeat(trackSet, e.currentTick);
            const bb = r?.beat ? bounds.findBeat(r.beat) : null;
            const y = bb?.realBounds.y;
            if (y != null) {
              const starts = pageStartsRef.current;
              let target = 1;
              for (let i = 0; i < starts.length; i++) {
                if (starts[i] <= y + 1) target = i + 1;
              }
              setPage((prev) => (prev === target ? prev : target));
            }
          }
        }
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
  }, [playable, player?.play_file_id, saved, id, zoom, layoutMode, layoutWidth]);

  // Fetch the playable audio file of the selected track as a blob (the <audio> src
  // cannot send the Bearer token) and hand the object URL to the hidden <audio>
  // element. For a MIDI track this is the MP3 rendering; while it is pending the API
  // answers 409 and audioUrl stays null until the polling above marks the track ready.
  const trackKey = activeTrack ? `${activeTrack.id}:${activeTrack.ready}` : null;
  useEffect(() => {
    if (!activeTrack || !activeTrack.ready) {
      setAudioUrl(null);
      return;
    }
    let obj: string | null = null;
    let active = true;
    apiBlob(`/scores/${id}/audio-tracks/${activeTrack.id}/download`)
      .then((b) => {
        if (!active) return;
        obj = URL.createObjectURL(b);
        setAudioUrl(obj);
      })
      .catch(() => {});
    return () => {
      active = false;
      if (obj) URL.revokeObjectURL(obj);
    };
  }, [id, trackKey]);

  useEffect(() => {
    if (audioRef.current && audioUrl) audioRef.current.src = audioUrl;
  }, [audioUrl]);

  // Reset the transport when the selected audio track changes.
  useEffect(() => {
    setPlaying(false);
    setPos(0);
    setEnd(0);
    manualOverrideRef.current = false;
    lastTargetRef.current = null;
  }, [activeTrack?.id]);

  const goTo = useCallback(
    (p: number) => setPage((prev) => Math.min(Math.max(1, p), Math.max(pageCount, 1)) || prev),
    [pageCount],
  );

  // Manual page turning overrides the automatic one until the audio reaches the next
  // marker (entering a new "segment" resets the override).
  const manualOverrideRef = useRef(false);
  const lastTargetRef = useRef<number | null>(null);
  const manualGoTo = useCallback(
    (p: number) => {
      manualOverrideRef.current = true;
      goTo(p);
    },
    [goTo],
  );

  // Automatic page turning with an audio track selected: follow the markers of the
  // active track — the current page becomes the latest marker whose time is <= the
  // audio position. (With "Original file" the page follows the alphaTab cursor in the
  // positionChanged handler instead.)
  useEffect(() => {
    if (!pageMode || !audioMode || !activeTrack) return;
    const posSec = pos / 1000;
    let target: number | null = null;
    for (const sm of trackSyncs) {
      if (sm.time_seconds <= posSec) target = sm.page_number;
    }
    if (target !== lastTargetRef.current) {
      lastTargetRef.current = target;
      manualOverrideRef.current = false;
    }
    if (target !== null && target !== page && !manualOverrideRef.current)
      setPage(Math.min(target, Math.max(pageCount, 1)));
  }, [pos, trackSyncs, audioMode, activeTrack, page, pageCount, pageMode]);

  // Manual page turning: keyboard (arrows / Space / PgUp / PgDn / Home / End).
  useEffect(() => {
    if (!pageMode) return;
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" || target.tagName === "SELECT" || target.tagName === "TEXTAREA")
      )
        return;
      switch (e.key) {
        case "ArrowRight":
        case "PageDown":
        case " ":
          manualGoTo(page + 1);
          e.preventDefault();
          break;
        case "ArrowLeft":
        case "PageUp":
          manualGoTo(page - 1);
          e.preventDefault();
          break;
        case "Home":
          manualGoTo(1);
          break;
        case "End":
          manualGoTo(pageCount);
          break;
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pageMode, page, pageCount, manualGoTo]);

  const togglePlay = () => {
    if (audioMode) {
      const a = audioRef.current;
      if (!activeTrack || !a) return;
      if (a.paused) void a.play();
      else a.pause();
      return;
    }
    const at = apiRef.current;
    if (!at?.player) return;
    at.player.playPause();
  };

  const stop = () => {
    if (audioMode) {
      if (!activeTrack) return;
      if (audioRef.current) {
        audioRef.current.pause();
        audioRef.current.currentTime = 0;
      }
      setPlaying(false);
      setPos(0);
      return;
    }
    const at = apiRef.current;
    if (!at?.player) return;
    at.player.stop();
    setPos(0);
  };

  const seek = (ms: number) => {
    setPos(ms);
    if (audioMode) {
      if (audioRef.current) audioRef.current.currentTime = ms / 1000;
    } else if (apiRef.current) apiRef.current.timePosition = ms;
  };

  // Click on the score (page mode only; the canvas is CSS-scaled there, so alphaTab's
  // built-in seek-to-click is disabled): map the click back to unscaled surface
  // coordinates and seek to the clicked beat.
  const onCanvasClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!pageModeRef.current || audioModeRef.current) return;
    const at = apiRef.current;
    const surface = containerRef.current?.querySelector(".at-surface");
    const lookup = at?.renderer.boundsLookup;
    if (!at || !surface || !lookup) return;
    const rect = surface.getBoundingClientRect();
    const s = pageScaleRef.current || 1;
    const x = (e.clientX - rect.left) / s;
    const y = (e.clientY - rect.top) / s;
    const beat = lookup.getBeatAtPos(x, y);
    // absolutePlaybackStart, not playbackStart: the latter is relative to the bar
    // and would send the cursor back to the start of the piece.
    if (beat) at.tickPosition = beat.absolutePlaybackStart;
  };

  const onTempo = (v: number) => {
    setTempo(v);
    tempoRef.current = v;
    if (apiRef.current) apiRef.current.playbackSpeed = v;
    persist();
  };

  const onZoom = (v: number) => {
    // zoomInput tracks the slider immediately; the committed `zoom` (which recreates
    // the alphaTab api with the new display.scale in parchment mode, or the new page
    // width in page mode) is debounced to avoid rebuilding the score on every pixel
    // of the drag. In page mode the slider switches the fit to "custom".
    setZoomInput(v);
    zoomRef.current = v;
    if (pageModeRef.current) setFitMode("custom");
    persist();
    window.clearTimeout(zoomTimer.current);
    zoomTimer.current = window.setTimeout(() => setZoom(v), 250);
  };

  // Selecting an audio track forces the page layout (page markers only exist there)
  // and hides the mixer; selecting "Original file" restores the alphaTab synthesis.
  const onAudioSource = (value: string) => {
    if (value && value !== audioSource) apiRef.current?.player?.pause();
    if (audioRef.current) audioRef.current.pause();
    setAudioSource(value);
    if (value) setLayoutMode("page");
  };

  const onLayout = (value: "page" | "parchment") => {
    // Parchment and an audio track are mutually exclusive: choosing parchment
    // switches the source back to "Original file" (last action wins).
    if (value === "parchment" && audioSource) setAudioSource("");
    setLayoutMode(value);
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

  // "This page starts here": pause the audio, confirm, then upsert the marker of
  // (active track, current A4 page) at the current audio position. An existing
  // marker for the page is replaced, with a distinct confirmation message.
  const markCurrentPage = async () => {
    if (!activeTrack || !id) return;
    audioRef.current?.pause();
    const msg = pageMarker
      ? t("pdf.markerReplaceConfirm", {
          page,
          time: fmtTime(pageMarker.time_seconds * 1000),
          track: activeTrack.label,
          newTime: fmtTime(pos),
        })
      : t("pdf.markerAddConfirm", {
          page,
          time: fmtTime(pos),
          track: activeTrack.label,
        });
    if (!window.confirm(msg)) return;
    try {
      const savedSync = await api<PageSync>(`/scores/${id}/page-syncs`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          audio_track_id: activeTrack.id,
          page_number: page,
          time_seconds: pos / 1000,
        }),
      });
      queryClient.setQueryData<PageSync[]>(["page-syncs", id], (old = []) => [
        ...old.filter(
          (s) =>
            !(s.audio_track_id === savedSync.audio_track_id && s.page_number === savedSync.page_number),
        ),
        savedSync,
      ]);
    } catch (e) {
      window.alert(e instanceof ApiError ? e.message : t("pdf.cannotSaveMarker"));
    }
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

  const controlsEnabled = audioMode ? !!activeTrack : loaded;
  const playEnabled = audioMode ? !!activeTrack && (activeTrack?.ready ?? false) : loaded && synthReady;
  // Display offset of the current page's top in ABSOLUTE surface coordinates (page
  // mode renders at scale 1): the page breaks are computed in absolute coords
  // (pageBottom = start + capacity), so the displayed window must stay in the same
  // space — normalizing it would make consecutive pages overlap and clip the
  // boundary system. The inner top margin is a white padding on the page wrap, not
  // a content shift.
  const pageOffset = pageMode ? (pages[page - 1]?.start ?? 0) : 0;
  // Effective display scale: in page mode with a fit mode (width/height/page) the
  // slider cursor follows the applied scale, not the raw custom-zoom value; in custom
  // mode (and in parchment) it follows the slider.
  const displayScale = pageMode && fitMode !== "custom" ? pageScale : zoomInput;

  return (
    <main
      className={`page player-page${audioMode ? " audio-mode" : ""}`}
      ref={pageRef}
    >
      <div className="page-head">
        <div className="page-title">
          <h2>{player.title}</h2>
          <Link to={backTo} className="muted small">{backLabel}</Link>
        </div>
      </div>
      {loadError && <p className="error">{loadError}</p>}
      {soundfontMissing && !audioMode && (
        <p className="error small">{t("player.noSoundfont")}</p>
      )}
      {soundfontError && !audioMode && <p className="error small">{soundfontError}</p>}
      {/* Hidden audio element for an explicitly selected audio track (MP3/OGG, or
          MIDI served as its MP3 rendering). "Original file" plays through alphaSynth. */}
      <audio
        ref={audioRef}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={() => setPlaying(false)}
        onTimeUpdate={(e) => setPos(e.currentTarget.currentTime * 1000)}
        onLoadedMetadata={(e) => setEnd((e.currentTarget.duration || 0) * 1000)}
      />
      <div className="transport">
        <button
          className="icon-btn"
          onClick={togglePlay}
          disabled={!playEnabled}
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
          disabled={!controlsEnabled}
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
          disabled={!controlsEnabled}
        />
        <span className="time">{fmtTime(end)}</span>
        <span className="spacer" />
        {/* Right-hand button block, same layout as the PDF viewer: marker, page
            navigation, settings, then the player-specific print, fullscreen. */}
        {audioMode && (
          <button
            className={`icon-btn ghost${pageMarker ? " sync-active" : ""}`}
            onClick={markCurrentPage}
            disabled={!controlsEnabled}
            title={
              pageMarker
                ? t("pdf.markerSyncedTitle", { time: fmtTime(pageMarker.time_seconds * 1000) })
                : t("pdf.markerTitle", { page, time: fmtTime(pos) })
            }
            aria-label={t("pdf.markerAria")}
          >
            <svg viewBox="0 0 16 16" width="16" height="16">
              <path
                d="M4 2h8v12l-4-3-4 3z"
                fill={pageMarker ? "currentColor" : "none"}
                stroke="currentColor"
                strokeWidth="1.4"
                strokeLinejoin="round"
              />
            </svg>
          </button>
        )}
        {pageMode && (
          <>
            {/* Editable current page number: type a page to jump to it directly. */}
            <span className="page-nav">
              <input
                type="number"
                min={1}
                max={Math.max(pageCount, 1)}
                value={page}
                aria-label={t("pdf.pageInfo", { page, pages: Math.max(pageCount, 1) })}
                onChange={(e) => manualGoTo(Number(e.target.value) || 1)}
              />
              <span className="muted small">/ {Math.max(pageCount, 1)}</span>
              {pageMarker && (
                <span
                  className="sync-dot"
                  title={t("pdf.syncedAt", { time: fmtTime(pageMarker.time_seconds * 1000) })}
                />
              )}
            </span>
            <button className="ghost" disabled={page <= 1} onClick={() => manualGoTo(page - 1)}>
              {t("common.prev")}
            </button>
            <button
              className="ghost"
              disabled={page >= pageCount}
              onClick={() => manualGoTo(page + 1)}
            >
              {t("common.next")}
            </button>
          </>
        )}
        {/* Single settings button toggling the settings panel (audio source, layout,
            fit, notation, mixer, soundfont). Button order in the bar: marker,
            settings, print, fullscreen. */}
        <button
          className="icon-btn ghost settings-toggle"
          onClick={toggleSettings}
          title={t("common.settings")}
          aria-label={t("common.settings")}
          aria-expanded={settingsOpen}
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
      </div>
      <div className="player-body">
        {/* Music notation (standard + tablature) is written left-to-right
            worldwide, including in RTL locales: the rendering surface stays LTR
            even when the UI language is RTL (Arabic), otherwise alphaTab's
            absolutely-positioned layout and the scroll origin get mirrored. */}
        <div className={`player-scroll${pageMode ? " paged" : ""}`} ref={scrollRef} dir="ltr">
          {pageMode ? (
            <div
              className="at-page-wrap"
              style={{ paddingTop: Math.round(PAGE_TOP_MARGIN * pageScale) }}
            >
              {/* Tap zones turn the page only when an audio track drives the playback
                  (markers); with "Original file" the click seeks the alphaTab cursor
                  instead, so the zones must not intercept the click. */}
              <div
                className="at-zone left"
                style={{ pointerEvents: audioMode ? "auto" : "none" }}
                title={t("common.previousPage")}
                onClick={() => manualGoTo(page - 1)}
              />
              <div
                className="at-page-viewport"
                style={{
                  width: Math.round(pageWidth),
                  // one A4 page, grown on the last page if its content exceeds one
                  // capacity (never clipped — like the auto-height print pages)
                  height: Math.round(pageWindowHeight * pageScale),
                }}
              >
                {/* The content is clipped at the bottom of the page's own last
                    system: the next page's first system starts before start+C and
                    must not show at the bottom of this page. */}
                <div
                  className="at-page-clip"
                  style={{ height: Math.round(pageContentHeight * pageScale) }}
                >
                  <div
                    className="at-page-translate"
                    style={{
                      transform: `translateY(${-pageOffset * pageScale}px) scale(${pageScale})`,
                      transformOrigin: "top left",
                    }}
                  >
                    <div
                      ref={containerRef}
                      className="at-container"
                      dir="ltr"
                      style={{ width: layoutWidth }}
                      onClick={onCanvasClick}
                    />
                  </div>
                </div>
              </div>
              <div
                className="at-zone right"
                style={{ pointerEvents: audioMode ? "auto" : "none" }}
                title={t("common.nextPage")}
                onClick={() => manualGoTo(page + 1)}
              />
            </div>
          ) : (
            <div ref={containerRef} className="at-container" dir="ltr" />
          )}
        </div>
        {settingsOpen && (
          <aside className="settings-panel">
            <h3>{t("common.settings")}</h3>
            {audioTracks.length > 0 && (
              <label className="small">
                {t("player.audioSource")}
                <select value={audioSource} onChange={(e) => onAudioSource(e.target.value)}>
                  <option value="">{t("player.originalFile")}</option>
                  {audioTracks.map((track) => (
                    <option key={track.id} value={track.id}>
                      {track.label}
                      {track.is_default ? t("common.defaultSuffix") : ""}
                      {track.format === "midi" && !track.ready && !track.error
                        ? t("pdf.converting")
                        : ""}
                      {track.format === "midi" && track.error ? t("pdf.conversionFailed") : ""}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <label className="small">
              {t("player.layout")}
              <select
                value={layoutMode}
                onChange={(e) => onLayout(e.target.value as "page" | "parchment")}
              >
                <option value="page">{t("player.layoutPage")}</option>
                <option value="parchment" disabled={audioSource !== ""}>
                  {t("player.layoutParchment")}
                </option>
              </select>
            </label>
            {pageMode && (
              <label className="small">
                {t("pdf.fit")}
                <select
                  value={fitMode}
                  onChange={(e) => setFitMode(e.target.value as FitMode)}
                  title={t("pdf.pageDisplaySize")}
                >
                  <option value="width">{t("pdf.fitWidth")}</option>
                  <option value="height">{t("pdf.fitHeight")}</option>
                  <option value="page">{t("pdf.fitPage")}</option>
                  <option value="custom">{t("pdf.fitCustom")}</option>
                </select>
              </label>
            )}
            {/* Zoom slider, exactly like the PDF viewer: only in "custom" fit mode
                (in parchment there is no fit mode, so the slider is always shown);
                otherwise just the effective scale as text. */}
            {pageMode && fitMode !== "custom" ? (
              <p className="small muted settings-scale">{Math.round(displayScale * 100)}%</p>
            ) : (
              <label className="small">
                {t("common.zoom")}
                <span className="settings-zoom-row">
                  <input
                    type="range"
                    min={0.2}
                    max={2.5}
                    step={0.05}
                    value={displayScale}
                    onChange={(e) => onZoom(Number(e.target.value))}
                  />
                  <span>{Math.round(displayScale * 100)}%</span>
                </span>
              </label>
            )}
            {/* Tempo slider in the panel, only for "Original file" (alphaSynth
                playback): hidden when an audio track drives the transport. */}
            {!audioMode && (
              <label className="small">
                {t("player.tempo")}
                <span className="settings-zoom-row">
                  <input
                    type="range"
                    min={0.5}
                    max={1.5}
                    step={0.05}
                    value={tempo}
                    onChange={(e) => onTempo(Number(e.target.value))}
                  />
                  <span>{tempo.toFixed(2)}×</span>
                </span>
              </label>
            )}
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
            {/* The mixer stays visible whatever the audio source: in audio-track
                mode the synth is paused, so the sliders are inert but the panel
                keeps a stable layout. Only the soundfont stays synth-only. */}
            <>
                <h4>{t("player.mixer")}</h4>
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
                {!audioMode && (soundfonts?.length ?? 0) > 0 && (
                  <label className="small">
                    {t("player.soundfont")}
                    <select
                      value={activeSoundfont ?? ""}
                      onChange={(e) => onSoundfont(e.target.value)}
                    >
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
        </aside>
        )}
      </div>
    </main>
  );
}
