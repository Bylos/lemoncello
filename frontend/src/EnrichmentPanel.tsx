import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "./api";
import type {
  EnrichmentApplyOut,
  EnrichmentCandidate,
  EnrichmentPreviewOut,
  EnrichmentSearchOut,
  Score,
} from "./types";

type EntityType = "work" | "recording";

/** M10 metadata enrichment (MusicBrainz) inside the score edition dialog.
 *
 * One search step for both flows, using every piece of information already
 * known about the song:
 * - Works (classical): verbatim query, prefilled with the current title +
 *   composer.
 * - Recordings (modern): the title (editable, prefilled with the score's
 *   title) plus the known artist — the server constrains the search with
 *   `artistname:` using the user's composer field, falling back to the
 *   composer extracted from the original file. Results come back sorted by
 *   artist, then by recording title (original versions first at equal
 *   title), tagged by variant (album/single/live/remix/…) with the album
 *   name, and are grouped by artist in the list so the user can pick the
 *   right version.
 *
 * The preview additionally proposes the release-group genre and the canonical
 * cover image for recordings. A non-empty field is only overwritten after an
 * explicit confirmation. The parent gates this panel on the standard level
 * (metadata-edit permission). */
export default function EnrichmentPanel({
  score,
  onApplied,
}: {
  score: Score;
  onApplied: (updated: Score) => void;
}) {
  const { t } = useTranslation();
  const [entityType, setEntityType] = useState<EntityType>("recording");

  // Work flow query (verbatim) and recording flow title.
  const [query, setQuery] = useState([score.title, score.composer].filter(Boolean).join(" "));
  const [titleQuery, setTitleQuery] = useState(score.title ?? "");

  // Shared result state.
  const [artistFilter, setArtistFilter] = useState<string | null>(null);
  const [candidates, setCandidates] = useState<EnrichmentCandidate[] | null>(null);
  const [selectedMbid, setSelectedMbid] = useState<string | null>(null);
  const [preview, setPreview] = useState<EnrichmentPreviewOut | null>(null);
  const [applyTitle, setApplyTitle] = useState(false);
  const [applyComposer, setApplyComposer] = useState(false);
  const [applyGenre, setApplyGenre] = useState(false);
  const [applyCover, setApplyCover] = useState(false);
  const [confirmOverwrite, setConfirmOverwrite] = useState(false);
  const [notes, setNotes] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [applied, setApplied] = useState(false);
  const [coverHidden, setCoverHidden] = useState(false);

  // The composer column is a functional artist/composer field: label it
  // "Composer" for a Work, "Artist" for a Recording, so the two are never
  // silently confused.
  const composerLabel =
    entityType === "work"
      ? t("scores.enrichment.composerLabel")
      : t("scores.enrichment.artistLabel");

  const resetResults = () => {
    setCandidates(null);
    setArtistFilter(null);
    setSelectedMbid(null);
    setPreview(null);
    setConfirmOverwrite(false);
    setNotes([]);
    setApplied(false);
    setErr(null);
    setCoverHidden(false);
  };

  const changeEntityType = (next: EntityType) => {
    setEntityType(next);
    resetResults();
  };

  const search = async () => {
    const q = entityType === "work" ? query : titleQuery;
    setBusy(true);
    resetResults();
    try {
      const res = await api<EnrichmentSearchOut>(
        `/scores/${score.id}/enrichment/search?query=${encodeURIComponent(q)}` +
          `&entity_type=${entityType}`,
      );
      setCandidates(res.candidates);
      setArtistFilter(res.artist_filter);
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
    setCoverHidden(false);
    try {
      const res = await api<EnrichmentPreviewOut>(
        `/scores/${score.id}/enrichment/preview?mbid=${encodeURIComponent(mbid)}&entity_type=${entityType}`,
      );
      setPreview(res);
      // Preselect the fields that would actually change something.
      setApplyTitle(["fill", "overwrite"].includes(res.fields.title.action));
      setApplyComposer(["fill", "overwrite"].includes(res.fields.composer.action));
      setApplyGenre(
        res.fields.genre != null && ["fill", "overwrite"].includes(res.fields.genre.action),
      );
      setApplyCover(res.cover_action === "fill" || res.cover_action === "overwrite");
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : t("scores.enrichment.searchFailed"));
    } finally {
      setBusy(false);
    }
  };

  const needsConfirm =
    preview != null &&
    ((applyTitle && preview.fields.title.action === "overwrite") ||
      (applyComposer && preview.fields.composer.action === "overwrite") ||
      (applyGenre &&
        preview.fields.genre != null &&
        preview.fields.genre.action === "overwrite") ||
      (applyCover && preview.cover_action === "overwrite"));

  const apply = async () => {
    if (!selectedMbid || !preview) return;
    setBusy(true);
    setErr(null);
    try {
      const res = await api<EnrichmentApplyOut>(`/scores/${score.id}/enrichment/apply`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          mbid: selectedMbid,
          entity_type: entityType,
          apply_title: applyTitle,
          apply_composer: applyComposer,
          apply_genre: applyGenre,
          apply_cover: applyCover,
          confirm_overwrite: confirmOverwrite,
        }),
      });
      onApplied(res.score);
      setNotes(res.notes);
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

  // The "other" variant maps to the key variant_misc: a key ending in
  // "_other" would be mistaken for a CLDR plural form by the i18n key
  // checker (which strips that suffix). Keep the template literal inside
  // t() so the checker can verify every variant key exists.
  const variantChip = (variant: string | null) =>
    variant ? (
      <span className="chip enrichment-type-chip">
        {t(`scores.enrichment.variant_${variant === "other" ? "misc" : variant}`)}
      </span>
    ) : null;

  const fieldRow = (
    field: "title" | "composer" | "genre",
    label: string,
    applyField: boolean,
    setApplyField: (v: boolean) => void,
  ) => {
    if (!preview) return null;
    const f = preview.fields[field];
    if (f == null) return null;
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

  const anyApply = applyTitle || applyComposer || applyGenre || applyCover;

  // Candidate rows grouped by artist: the API sorts by artist then title, so
  // a header is rendered whenever the artist changes. Credit strings of the
  // same artist vary (« Blink 182 », « blink-182 », « blink‐182 »): separators
  // are normalized for grouping, like the API's sort key, so one artist forms
  // a single group.
  const normalizeArtist = (s: string | null) =>
    (s ?? "").toLowerCase().replace(/[\s\-‐‑‒–—]+/g, "-");

  const candidateRows = () => {
    if (!candidates) return null;
    let lastArtistKey = "";
    return candidates.map((c) => {
      const artistKey = normalizeArtist(c.composer);
      const showHeader = entityType === "recording" && artistKey !== lastArtistKey;
      lastArtistKey = artistKey;
      return (
        <div key={c.mbid}>
          {showHeader && c.composer && (
            <p className="enrichment-artist-group small">{c.composer}</p>
          )}
          <button
            className={
              c.mbid === selectedMbid
                ? "enrichment-candidate selected"
                : "enrichment-candidate"
            }
            onClick={() => select(c.mbid)}
            disabled={busy}
          >
            {variantChip(c.variant) ?? (
              <span className="chip enrichment-type-chip">
                {t(`scores.enrichment.${c.entity_type}`)}
              </span>
            )}{" "}
            {c.title}
            {c.disambiguation && <span className="muted small"> — {c.disambiguation}</span>}
            {c.album && (
              <span className="muted small">
                {" "}
                · {t("scores.enrichment.album")}: {c.album}
                {c.album_date ? ` (${c.album_date})` : ""}
              </span>
            )}
          </button>
        </div>
      );
    });
  };

  return (
    <div className="enrichment-panel">
      <h4>{t("scores.enrichment.title")}</h4>
      {err && <p className="error small">{err}</p>}
      {applied && <p className="small">{t("scores.enrichment.applied")}</p>}
      {notes.map((n, i) => (
        <p className="muted small" key={i}>
          {n}
        </p>
      ))}

      <div className="enrichment-search">
        <select
          value={entityType}
          onChange={(e) => changeEntityType(e.target.value as EntityType)}
        >
          <option value="work">{t("scores.enrichment.work")}</option>
          <option value="recording">{t("scores.enrichment.recording")}</option>
        </select>
        <input
          value={entityType === "work" ? query : titleQuery}
          placeholder={
            entityType === "work"
              ? t("scores.enrichment.queryPlaceholder")
              : t("scores.enrichment.titlePlaceholder")
          }
          onChange={(e) =>
            entityType === "work" ? setQuery(e.target.value) : setTitleQuery(e.target.value)
          }
        />
        <button
          onClick={search}
          disabled={
            busy || !(entityType === "work" ? query : titleQuery).trim()
          }
        >
          {busy ? t("scores.enrichment.searching") : t("scores.enrichment.search")}
        </button>
      </div>
      {entityType === "recording" && artistFilter && (
        <p className="muted small">
          {t("scores.enrichment.artistFilter", { name: artistFilter })}
        </p>
      )}

      {candidates && candidates.length === 0 && (
        <p className="muted small">{t("scores.enrichment.noResults")}</p>
      )}
      {candidates && candidates.length > 0 && (
        <div className="enrichment-candidates">{candidateRows()}</div>
      )}

      {preview && (
        <div className="enrichment-preview">
          <p className="small muted">
            {t("scores.enrichment.preview")} — {t(`scores.enrichment.${preview.entity_type}`)}
            {preview.variant
              ? ` · ${t(`scores.enrichment.variant_${preview.variant === "other" ? "misc" : preview.variant}`)}`
              : ""}
          </p>
          {preview.album && (
            <p className="small muted">
              {t("scores.enrichment.album")}: {preview.album}
              {preview.album_date ? ` (${preview.album_date})` : ""}
            </p>
          )}
          {preview.disambiguation && (
            <p className="small muted">{preview.disambiguation}</p>
          )}
          {preview.cover_url && !coverHidden && (
            <img
              className="enrichment-cover"
              src={preview.cover_url}
              alt={t("scores.enrichment.coverLabel")}
              onError={() => setCoverHidden(true)}
            />
          )}
          {fieldRow("title", t("common.title"), applyTitle, setApplyTitle)}
          {fieldRow("composer", composerLabel, applyComposer, setApplyComposer)}
          {entityType === "recording" &&
            fieldRow("genre", t("common.genre"), applyGenre, setApplyGenre)}
          {entityType === "recording" && preview.cover_action != null && (
            <div className="enrichment-field">
              <label className="enrichment-field-check">
                <input
                  type="checkbox"
                  checked={applyCover && preview.cover_action !== "none"}
                  disabled={preview.cover_action === "none"}
                  onChange={(e) => setApplyCover(e.target.checked)}
                />
                {t("scores.enrichment.applyField", {
                  field: t("scores.enrichment.coverLabel"),
                })}
              </label>
              <div className="small">
                {preview.cover_action === "none" ? (
                  <span className="muted">{t("scores.enrichment.noCover")}</span>
                ) : (
                  <span className="chip">{actionLabel(preview.cover_action)}</span>
                )}
              </div>
            </div>
          )}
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
              disabled={busy || !anyApply || (needsConfirm && !confirmOverwrite)}
            >
              {busy ? t("scores.enrichment.applying") : t("scores.enrichment.apply")}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
