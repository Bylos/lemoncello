import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { Document, Page, pdfjs } from "react-pdf";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import "react-pdf/dist/Page/AnnotationLayer.css";
import "react-pdf/dist/Page/TextLayer.css";
import { api, apiBlob, ApiError } from "../api";
import { useSettingsPanel } from "../useSettingsPanel";
import type { PageSync, ScorePdfOut } from "../types";

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;

type FitMode = "width" | "height" | "page" | "custom";

/** Padding of .pdf-scroll (0.75rem on each side) subtracted from the available size. */
const PDF_SCROLL_PADDING = 24;

function fmtTime(ms: number): string {
  const s = Math.max(0, Math.round(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export default function PdfPlayer() {
  const { id } = useParams<{ id: string }>();
  const { t } = useTranslation();
  const { data: info, isLoading, error } = useQuery({
    queryKey: ["pdf-player", id],
    queryFn: () => api<ScorePdfOut>(`/scores/${id}/pdf-player`),
    enabled: !!id,
    refetchOnWindowFocus: false,
    staleTime: Infinity,
    // Poll while a MIDI track is still being rendered to MP3 by the worker, so the
    // track list (and its playable file) refreshes without a manual reload. Stop when
    // the conversion failed (error is set).
    refetchInterval: (query) =>
      query.state.data?.audio_tracks.some((t) => t.format === "midi" && !t.ready && !t.error)
        ? 3000
        : false,
  });

  // M8 page sync markers of this score (all audio tracks); the marker button and the
  // automatic page turning use the ones of the active track.
  const queryClient = useQueryClient();
  const { data: syncs = [] } = useQuery({
    queryKey: ["page-syncs", id],
    queryFn: () => api<PageSync[]>(`/scores/${id}/page-syncs`),
    enabled: !!id,
    refetchOnWindowFocus: false,
    staleTime: Infinity,
  });

  const [numPages, setNumPages] = useState(0);
  const [page, setPage] = useState(1);
  const [fitMode, setFitMode] = useState<FitMode>("width");
  const [customScale, setCustomScale] = useState(1);
  // Natural page size at scale 1, from the Page onLoadSuccess (getViewport).
  const [pageSize, setPageSize] = useState<{ width: number; height: number } | null>(null);
  const [pdfData, setPdfData] = useState<Blob | null>(null);
  const [pdfError, setPdfError] = useState<string | null>(null);

  const scrollRef = useRef<HTMLDivElement>(null);
  const pageRef = useRef<HTMLElement>(null);
  const [containerSize, setContainerSize] = useState({ w: 0, h: 0 });
  const [fullscreen, setFullscreen] = useState(false);
  // Settings panel (fit, audio track): same open/close behavior as the notation
  // player's panel — see useSettingsPanel.
  const { open: settingsOpen, toggle: toggleSettings } = useSettingsPanel();

  // Audio transport state (ms), driven by the hidden <audio> element — same layout as
  // the .mxl notation player. MIDI tracks are served as their MP3 rendering (the worker
  // converts them; alphaTab cannot import raw MIDI files).
  const tracks = info?.audio_tracks ?? [];
  const [trackId, setTrackId] = useState<string | null>(null);
  const activeTrack =
    tracks.find((t) => t.id === trackId) ?? tracks.find((t) => t.is_default) ?? tracks[0] ?? null;
  const audioRef = useRef<HTMLAudioElement>(null);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  const [pos, setPos] = useState(0);
  const [end, setEnd] = useState(0);
  const controlsEnabled = !!activeTrack;
  const playEnabled = controlsEnabled && (activeTrack?.ready ?? false);

  // Markers of the active audio track, ordered by audio position.
  const trackSyncs = useMemo(
    () =>
      syncs
        .filter((s) => s.audio_track_id === activeTrack?.id)
        .sort((a, b) => a.time_seconds - b.time_seconds),
    [syncs, activeTrack?.id],
  );
  // Marker of the page currently displayed (null when the page has none).
  const pageMarker = trackSyncs.find((s) => s.page_number === page) ?? null;

  // Track the scroll container size so fit modes recompute on window resize / fullscreen.
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const update = () => setContainerSize({ w: el.clientWidth, h: el.clientHeight });
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, [pdfData, fullscreen]);

  useEffect(() => {
    const onFs = () => setFullscreen(!!document.fullscreenElement);
    document.addEventListener("fullscreenchange", onFs);
    return () => document.removeEventListener("fullscreenchange", onFs);
  }, []);

  const toggleFullscreen = () => {
    if (document.fullscreenElement) document.exitFullscreen();
    else pageRef.current?.requestFullscreen();
  };

  // Effective scale: fit modes derive it from the natural page size and the container;
  // "custom" uses the manual zoom slider.
  const scale = useMemo(() => {
    if (fitMode === "custom" || !pageSize || containerSize.w === 0) return customScale;
    const availW = containerSize.w - PDF_SCROLL_PADDING;
    const availH = containerSize.h - PDF_SCROLL_PADDING;
    const sW = availW / pageSize.width;
    const sH = availH / pageSize.height;
    if (fitMode === "width") return sW;
    if (fitMode === "height") return sH;
    return Math.min(sW, sH); // "page"
  }, [fitMode, customScale, pageSize, containerSize]);

  // The PDF bytes are fetched with the Bearer token (blob), then handed to PDF.js.
  useEffect(() => {
    if (!info?.has_pdf || !info.pdf_file_id) return;
    let cancelled = false;
    setPdfData(null);
    setPdfError(null);
    apiBlob(`/scores/${id}/files/${info.pdf_file_id}/download`)
      .then((b) => {
        if (!cancelled) setPdfData(b);
      })
      .catch((e) => {
        if (!cancelled)
          setPdfError(e instanceof ApiError ? e.message : t("pdf.cannotLoadPdf"));
      });
    return () => {
      cancelled = true;
    };
  }, [id, info?.has_pdf, info?.pdf_file_id]);

  // Fetch the playable audio file as a blob (the <audio> src cannot send the Bearer
  // token) and hand the object URL to the hidden <audio> element. For a MIDI track this
  // is the MP3 rendering; while it is pending the API answers 409 and audioUrl stays
  // null until the polling above marks the track ready.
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

  // Reset the transport when the selected track changes.
  useEffect(() => {
    setPlaying(false);
    setPos(0);
    setEnd(0);
    manualOverrideRef.current = false;
    lastTargetRef.current = null;
  }, [activeTrack?.id]);

  const goTo = useCallback(
    (p: number) => setPage((prev) => Math.min(Math.max(1, p), Math.max(numPages, 1)) || prev),
    [numPages],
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

  // Automatic page turning (M8): follow the markers of the active audio track — the
  // current page becomes the latest marker whose time is <= the audio position.
  useEffect(() => {
    if (!activeTrack) return;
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
      setPage(Math.min(target, Math.max(numPages, 1)));
  }, [pos, trackSyncs, activeTrack, page, numPages]);

  // Manual page turning: keyboard (arrows / Space / PgUp / PgDn / Home / End).
  useEffect(() => {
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
          manualGoTo(numPages);
          break;
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [page, numPages, manualGoTo]);

  // "This page starts here": pause the audio, confirm, then upsert the marker of
  // (active track, current page) at the current audio position. An existing marker for
  // the page is replaced, with a distinct confirmation message.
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
      const saved = await api<PageSync>(`/scores/${id}/page-syncs`, {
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
            !(
              s.audio_track_id === saved.audio_track_id &&
              s.page_number === saved.page_number
            ),
        ),
        saved,
      ]);
    } catch (e) {
      window.alert(e instanceof ApiError ? e.message : t("pdf.cannotSaveMarker"));
    }
  };

  const togglePlay = () => {
    const a = audioRef.current;
    if (!activeTrack || !a) return;
    if (a.paused) void a.play();
    else a.pause();
  };

  const stop = () => {
    if (!activeTrack) return;
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current.currentTime = 0;
    }
    setPlaying(false);
    setPos(0);
  };

  const seek = (ms: number) => {
    setPos(ms);
    if (audioRef.current) audioRef.current.currentTime = ms / 1000;
  };

  // Back link: to the score's library when known, to the root otherwise.
  const backTo = info ? `/libraries/${info.library_id}` : "/";
  const backLabel = info ? `← ${info.library_name}` : t("common.backToLibraries");

  if (isLoading)
    return (
      <main className="page">
        <p className="center">{t("common.loading")}</p>
      </main>
    );
  if (error || !info) {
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
  if (!info.has_pdf || !info.pdf_file_id) {
    return (
      <main className="page">
        <div className="page-title">
          <h2>{info.title}</h2>
          <Link to={backTo} className="muted small">
            {backLabel}
          </Link>
        </div>
        <p className="muted">{t("pdf.noPdfYet")}</p>
      </main>
    );
  }

  return (
    <main className="page pdf-page" ref={pageRef}>
      <div className="page-head">
        <div className="page-title">
          <h2>{info.title}</h2>
          <Link to={backTo} className="muted small">{backLabel}</Link>
        </div>
      </div>
      {/* Hidden audio element for MP3/OGG tracks (MIDI goes through the alphaTab engine). */}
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
        <span>
          {t("pdf.pageInfo", { page, pages: Math.max(numPages, 1) })}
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
        <button className="ghost" disabled={page >= numPages} onClick={() => manualGoTo(page + 1)}>
          {t("common.next")}
        </button>
        {/* Single settings button toggling the settings panel (fit, audio track),
            placed before fullscreen like in the notation player. */}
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
      {pdfError && <p className="error">{pdfError}</p>}
      <div className="player-body">
      {/* Sheet music reads left-to-right worldwide: keep the PDF surface LTR
          even when the UI language is RTL (Arabic). */}
      <div className="pdf-scroll" ref={scrollRef} dir="ltr">
        {pdfData && (
          <div className="pdf-page-wrap">
            <div
              className="pdf-zone left"
              title={t("common.previousPage")}
              onClick={() => manualGoTo(page - 1)}
            />
            {/* suspense={false}: react-pdf v11's default suspense path calls React.use(),
                which only exists in React 19 (this app is React 18) — it crashed the whole
                tree with "import_react3.use is not a function". The classic loading/error
                props are used instead. */}
            <Document
              file={pdfData}
              suspense={false}
              loading={<p className="muted pdf-loading">{t("pdf.loadingPdf")}</p>}
              onLoadSuccess={({ numPages: n }) => {
                setNumPages(n);
                setPage((p) => Math.min(Math.max(1, p), n));
              }}
              onLoadError={(e) => setPdfError(e.message)}
            >
              <Page
                pageNumber={page}
                scale={scale}
                suspense={false}
                loading={<p className="muted pdf-loading">{t("pdf.rendering")}</p>}
                onLoadSuccess={(pdfPage) => setPageSize(pdfPage.getViewport({ scale: 1 }))}
              />
            </Document>
            <div
              className="pdf-zone right"
              title={t("common.nextPage")}
              onClick={() => manualGoTo(page + 1)}
            />
          </div>
        )}
      </div>
        {settingsOpen && (
          <aside className="settings-panel">
            <h3>{t("common.settings")}</h3>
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
            {fitMode === "custom" ? (
              <label className="small">
                {t("common.zoom")}
                <span className="settings-zoom-row">
                  <input
                    type="range"
                    min={0.2}
                    max={2.5}
                    step={0.1}
                    value={customScale}
                    onChange={(e) => setCustomScale(Number(e.target.value))}
                  />
                  <span>{Math.round(scale * 100)}%</span>
                </span>
              </label>
            ) : (
              <p className="small muted settings-scale">{Math.round(scale * 100)}%</p>
            )}
            <label className="small">
              {t("pdf.audioTrack")}
              <select
                value={activeTrack?.id ?? ""}
                onChange={(e) => setTrackId(e.target.value)}
                disabled={!controlsEnabled}
              >
                {!controlsEnabled ? (
                  <option value="">{t("pdf.noAudioTrackFound")}</option>
                ) : (
                  tracks.map((track) => (
                    <option key={track.id} value={track.id}>
                      {track.label}
                      {track.is_default ? t("common.defaultSuffix") : ""}
                      {track.format === "midi" && !track.ready && !track.error
                        ? t("pdf.converting")
                        : ""}
                      {track.format === "midi" && track.error ? t("pdf.conversionFailed") : ""}
                    </option>
                  ))
                )}
              </select>
            </label>
          </aside>
        )}
      </div>
    </main>
  );
}
