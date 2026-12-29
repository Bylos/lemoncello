import { useState, type MouseEvent } from "react";

import { useTranslation } from "react-i18next";

import { downloadScore, removeScore, useOfflinePackages } from "./offline";

import { useIsStandalone } from "./pwa";

import type { Score } from "./types";

/** Only pending/processing get a badge: no badge means ready (failed shows its error). */
export function StatusBadge({ status }: { status: string }) {
  const { t } = useTranslation();
  if (status !== "pending" && status !== "processing") return null;
  return <span className={`badge badge-${status}`}>{t(`status.${status}`)}</span>;
}

/** Automatic source-type badge: brand color of the matching app — Adobe (Acrobat)
 * red for PDF, MuseScore blue, Guitar Pro orange, MusicXML green, alphaTex violet,
 * Capella teal. Always shown, never removable: it is derived from the source file,
 * not stored in the score's tags. A small music note is added next to the PDF badge
 * while the score has audio tracks. */
export const SOURCE_BADGES: Record<string, { label: string; color: string }> = {
  mscz: { label: "MuseScore", color: "#0065bf" },
  gp: { label: "Guitar Pro", color: "#f58220" },
  gpx: { label: "Guitar Pro", color: "#f58220" },
  gp5: { label: "Guitar Pro", color: "#f58220" },
  musicxml: { label: "MusicXML", color: "#2f9e44" },
  alphatex: { label: "alphaTex", color: "#7c3aed" },
  capella: { label: "Capella", color: "#0f766e" },
  pdf: { label: "PDF", color: "#fa0f00" },
};

export function SourceBadges({ score }: { score: Score }) {
  const { t } = useTranslation();
  const fmt = score.source_files[0]?.format ?? "";
  const badge = SOURCE_BADGES[fmt];
  if (!badge) return null;
  return (
    <span className="source-badges">
      <span
        className="chip source-chip"
        style={{ background: badge.color }}
        title={t("scoreUi.sourceBadgeTitle", { label: badge.label })}
      >
        {badge.label}
      </span>
      {fmt === "pdf" && score.audio_tracks.length > 0 && (
        <span
          className="chip source-chip source-chip-audio"
          style={{ background: badge.color }}
          title={t("scoreUi.audioTrackAttached")}
        >
          ♪
        </span>
      )}
    </span>
  );
}

/** Formats imported natively by alphaTab — they never go through the MuseScore
 * conversion and are playable from the source file: Guitar Pro (GP3-GP8, tablature
 * kept), MusicXML (.musicxml/.xml/.mxl), alphaTex (plain text) and Capella (.capx). */
export const ALPHATAB_NATIVE_FORMATS = new Set([
  "gp",
  "gpx",
  "gp5",
  "musicxml",
  "alphatex",
  "capella",
]);

/** Ready scores with a derived .mxl (converted .mscz) or a native Guitar Pro source
 * file open in the notation player. */
export function isPlayable(s: Score): boolean {
  if (s.status !== "ready") return false;
  if (s.derived_files.some((f) => f.kind === "musicxml")) return true;
  return ALPHATAB_NATIVE_FORMATS.has(s.source_files[0]?.format ?? "");
}

/** Routing by type (M3/M4): a PDF source opens the PDF player; a converted notation
 * score opens the notation player; a score with only a derived PDF export (e.g. a
 * still-pending .mscz cannot happen — pending has no export yet) also uses the PDF. */
export function playerRoute(s: Score): string | null {
  const src = s.source_files[0]?.format;
  if (src === "pdf") return `/scores/${s.id}/pdf`;
  if (isPlayable(s)) return `/scores/${s.id}/play`;
  if (s.derived_files.some((f) => f.kind === "pdf_export")) return `/scores/${s.id}/pdf`;
  return null;
}

/** M12 offline toggle: a small icon on each score card showing whether the score
 * is available offline. Click toggles the state — downloads the package when
 * online, removes it from the local cache when downloaded (also while offline:
 * the card then disappears from the offline library view). While a download is
 * running the button stays disabled and shows the progress percentage instead
 * of the arrow. */
export function OfflineToggle({ score }: { score: Score }) {
  const { t } = useTranslation();
  const { packages, refresh } = useOfflinePackages();
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const isDownloaded = packages.has(score.id);
  // M12: the offline toggle only exists in the installed PWA, never in a plain
  // browser tab (same rule as the « Install » menu entry, which is browser-only).
  const standalone = useIsStandalone();
  if (!standalone) return null;

  const toggle = async (e: MouseEvent) => {
    e.stopPropagation();
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setProgress(null);
    try {
      if (isDownloaded) await removeScore(score.id);
      else await downloadScore(score.id, (pct) => setProgress(pct));
      refresh();
    } catch {
      window.alert(t("offline.downloadFailed"));
    } finally {
      setBusy(false);
      setProgress(null);
    }
  };

  const downloading = busy && !isDownloaded;
  const pct = progress !== null ? Math.floor(progress) : null;
  const label = isDownloaded
    ? t("offline.removeTitle")
    : downloading && pct !== null
      ? t("offline.downloading", { pct })
      : t("offline.downloadTitle");
  return (
    <button
      className={`ghost menu-btn offline-toggle${isDownloaded ? " is-offline" : ""}${downloading ? " is-busy" : ""}`}
      title={label}
      aria-label={label}
      onClick={toggle}
      disabled={busy}
    >
      {downloading && pct !== null ? (
        <span className="offline-pct">{pct}%</span>
      ) : (
        <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
          <path
            d="M8 2v8m0 0l-3-3m3 3l3-3M3 13h10"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.6"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      )}
    </button>
  );
}
