import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "./api";
import type {
  EnrichmentCandidate,
  EnrichmentPreviewOut,
  EnrichmentSearchOut,
  Score,
} from "./types";

type EntityType = "work" | "recording";

/** M10 metadata enrichment (MusicBrainz) inside the score edition dialog:
 * search Works (classical) or Recordings (modern), preview the proposed
 * title/composer values field by field, then apply. A non-empty field is
 * only overwritten after an explicit confirmation. The parent gates this
 * panel on the standard level (metadata-edit permission). */
export default function EnrichmentPanel({
  score,
  onApplied,
}: {
  score: Score;
  onApplied: (updated: Score) => void;
}) {
  const { t } = useTranslation();
  const [query, setQuery] = useState([score.title, score.composer].filter(Boolean).join(" "));
  const [entityType, setEntityType] = useState<EntityType>("work");
  const [candidates, setCandidates] = useState<EnrichmentCandidate[] | null>(null);
  const [selectedMbid, setSelectedMbid] = useState<string | null>(null);
  const [preview, setPreview] = useState<EnrichmentPreviewOut | null>(null);
  const [applyTitle, setApplyTitle] = useState(false);
  const [applyComposer, setApplyComposer] = useState(false);
  const [confirmOverwrite, setConfirmOverwrite] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [applied, setApplied] = useState(false);

  // The composer column is a functional artist/composer field: label it
  // "Composer" for a Work, "Artist" for a Recording, so the two are never
  // silently confused.
  const composerLabel =
    entityType === "work"
      ? t("scores.enrichment.composerLabel")
      : t("scores.enrichment.artistLabel");

  const search = async () => {
    setBusy(true);
    setErr(null);
    setApplied(false);
    setCandidates(null);
    setSelectedMbid(null);
    setPreview(null);
    try {
      const res = await api<EnrichmentSearchOut>(
        `/scores/${score.id}/enrichment/search?query=${encodeURIComponent(query)}&entity_type=${entityType}`,
      );
      setCandidates(res.candidates);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : t("scores.enrichment.searchFailed"));
    } finally {
      setBusy(false);
    }
  };

  const select = async (mbid: string) => {
    setBusy(true);
    setErr(null);
    setSelectedMbid(mbid);
    setPreview(null);
    setConfirmOverwrite(false);
    try {
      const res = await api<EnrichmentPreviewOut>(
        `/scores/${score.id}/enrichment/preview?mbid=${encodeURIComponent(mbid)}&entity_type=${entityType}`,
      );
      setPreview(res);
      // Preselect the fields that would actually change something.
      setApplyTitle(["fill", "overwrite"].includes(res.fields.title.action));
      setApplyComposer(["fill", "overwrite"].includes(res.fields.composer.action));
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : t("scores.enrichment.searchFailed"));
    } finally {
      setBusy(false);
    }
  };

  const needsConfirm =
    preview != null &&
    ((applyTitle && preview.fields.title.action === "overwrite") ||
      (applyComposer && preview.fields.composer.action === "overwrite"));

  const apply = async () => {
    if (!selectedMbid || !preview) return;
    setBusy(true);
    setErr(null);
    try {
      const updated = await api<Score>(`/scores/${score.id}/enrichment/apply`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          mbid: selectedMbid,
          entity_type: entityType,
          apply_title: applyTitle,
          apply_composer: applyComposer,
          confirm_overwrite: confirmOverwrite,
        }),
      });
      onApplied(updated);
      setApplied(true);
      setPreview(null);
      setSelectedMbid(null);
      setCandidates(null);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : t("scores.enrichment.applyFailed"));
    } finally {
      setBusy(false);
    }
  };

  const actionLabel = (action: string) => {
    switch (action) {
      case "fill":
        return t("scores.enrichment.actionFill");
      case "overwrite":
        return t("scores.enrichment.actionOverwrite");
      case "same":
        return t("scores.enrichment.actionSame");
      default:
        return t("scores.enrichment.actionNone");
    }
  };

  const fieldRow = (
    field: "title" | "composer",
    label: string,
    applyField: boolean,
    setApplyField: (v: boolean) => void,
  ) => {
    if (!preview) return null;
    const f = preview.fields[field];
    const disabled = f.action === "none" || f.action === "same";
    return (
      <div className="enrichment-field" key={field}>
        <label className="enrichment-field-check">
          <input
            type="checkbox"
            checked={applyField && !disabled}
            disabled={disabled}
            onChange={(e) => setApplyField(e.target.checked)}
          />
          {t("scores.enrichment.applyField", { field: label })}
        </label>
        <div className="small">
          <span className="muted">{t("scores.enrichment.current")}:</span> {f.current ?? "—"}{" "}
          <span className="muted">→</span>{" "}
          <span className="muted">{t("scores.enrichment.proposed")}:</span> {f.proposed ?? "—"}{" "}
          <span className="chip">{actionLabel(f.action)}</span>
        </div>
      </div>
    );
  };

  return (
    <div className="enrichment-panel">
      <h4>{t("scores.enrichment.title")}</h4>
      {err && <p className="error small">{err}</p>}
      {applied && <p className="small">{t("scores.enrichment.applied")}</p>}
      <div className="enrichment-search">
        <input
          value={query}
          placeholder={t("scores.enrichment.queryPlaceholder")}
          onChange={(e) => setQuery(e.target.value)}
        />
        <select
          value={entityType}
          onChange={(e) => setEntityType(e.target.value as EntityType)}
        >
          <option value="work">{t("scores.enrichment.work")}</option>
          <option value="recording">{t("scores.enrichment.recording")}</option>
        </select>
        <button onClick={search} disabled={busy || !query.trim()}>
          {busy ? t("scores.enrichment.searching") : t("scores.enrichment.search")}
        </button>
      </div>
      {candidates && candidates.length === 0 && (
        <p className="muted small">{t("scores.enrichment.noResults")}</p>
      )}
      {candidates && candidates.length > 0 && (
        <div className="enrichment-candidates">
          {candidates.map((c) => (
            <button
              key={c.mbid}
              className={
                c.mbid === selectedMbid
                  ? "enrichment-candidate selected"
                  : "enrichment-candidate"
              }
              onClick={() => select(c.mbid)}
              disabled={busy}
            >
              <span className="chip enrichment-type-chip">
                {t(`scores.enrichment.${c.entity_type}`)}
              </span>{" "}
              {c.title}
              {c.composer && <span className="muted small"> — {c.composer}</span>}
            </button>
          ))}
        </div>
      )}
      {preview && (
        <div className="enrichment-preview">
          <p className="small muted">
            {t("scores.enrichment.preview")} — {t(`scores.enrichment.${preview.entity_type}`)}
          </p>
          {fieldRow("title", t("common.title"), applyTitle, setApplyTitle)}
          {fieldRow("composer", composerLabel, applyComposer, setApplyComposer)}
          {needsConfirm && (
            <label className="enrichment-field-check small">
              <input
                type="checkbox"
                checked={confirmOverwrite}
                onChange={(e) => setConfirmOverwrite(e.target.checked)}
              />
              {t("scores.enrichment.confirmOverwrite")}
            </label>
          )}
          <div className="modal-actions">
            <button
              onClick={apply}
              disabled={
                busy || (!applyTitle && !applyComposer) || (needsConfirm && !confirmOverwrite)
              }
            >
              {busy ? t("scores.enrichment.applying") : t("scores.enrichment.apply")}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
