import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, apiBlob, ApiError, isNetworkError } from "../api";
import { useAuth } from "../auth";
import { offlineLibrary, offlineScores, useOfflinePackages, useOnlineStatus } from "../offline";
import EnrichmentPanel from "../EnrichmentPanel";
import type {
  DownloadOption,
  DownloadOptions,
  Library,
  PaginatedScores,
  Score,
} from "../types";
import {
  playerRoute,
  SOURCE_BADGES,
  SourceBadges,
  StatusBadge,
  OfflineToggle,
} from "../scoreUi";

const SORTS = ["title", "composer", "created_at", "status"] as const;

type Sort = (typeof SORTS)[number];

/** Notation formats (.mscz + everything alphaTab imports natively): the file itself
 * is rendered with audio in the notation player, but audio tracks can still be
 * attached as alternative audio sources (played with page markers in the page
 * layout, mixer hidden) — see the audio-source selector of the notation player. */

/** Fetch a file with the Bearer token and trigger the browser download. */
async function downloadFile(scoreId: string, fileId: string, filename: string) {
  const blob = await apiBlob(`/scores/${scoreId}/files/${fileId}/download`);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function formatSize(bytes: number | null): string {
  if (bytes == null) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** Contextual menu (⋮) of a score card / list row. Visible to every library member:
 * the Download entry works for guests too (read-only includes downloads, M7);
 * Edit metadata / Delete score stay gated on the standard level.
 *
 * M8 download with format choice: the submenu lists the downloadable files (the
 * cached pdf_export is never proposed). A pure PDF source's own item is labelled
 * "Download PDF (size)" and downloads directly. */
function ScoreMenu({
  score,
  canManage,
  onEdit,
  onDelete,
}: {
  score: Score;
  canManage: boolean;
  onEdit: () => void;
  onDelete: () => void;
}) {
  const srcFmt = score.source_files[0]?.format ?? "";
  const online = useOnlineStatus();
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [view, setView] = useState<"main" | "download">("main");
  const [options, setOptions] = useState<DownloadOption[] | null>(null);
  const [err, setErr] = useState<string | null>(null);

  // M12: offline, the ⋮ menu disappears entirely (read-only view) — only the
  // offline toggle icon remains on the card.
  if (!online) return null;

  const close = () => {
    setOpen(false);
    setView("main");
  };

  const onDownload = async () => {
    setErr(null);
    try {
      const res = await api<DownloadOptions>(`/scores/${score.id}/download-options`);
      // A cached pdf_export is never proposed in the menu.
      setOptions(res.options.filter((o) => o.format !== "pdf_export"));
      setView("download");
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : t("common.downloadFailed"));
    }
  };

  const downloadOption = async (o: DownloadOption) => {
    close();
    setErr(null);
    try {
      await downloadFile(score.id, o.file_id, o.filename);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : t("common.downloadFailed"));
    }
  };

  return (
    <span className="menu-anchor" onClick={(e) => e.stopPropagation()}>
      <button
        className="ghost menu-btn"
        title={t("common.actions")}
        onClick={() => (open ? close() : setOpen(true))}
      >
        ⋮
      </button>
      {open && (
        <span
          className={view === "download" ? "menu menu-wide" : "menu"}
          onClick={(e) => e.stopPropagation()}
        >
          {view === "main" && (
            <>
              {canManage && (
                <button
                  onClick={() => {
                    close();
                    onEdit();
                  }}
                >
                  {t("scores.editMetadata")}
                </button>
              )}
              <button onClick={onDownload}>{t("scores.download")}</button>
              {canManage && (
                <button
                  className="danger"
                  onClick={() => {
                    close();
                    onDelete();
                  }}
                >
                  {t("scores.deleteScore")}
                </button>
              )}
            </>
          )}
          {view === "download" && options && (
            <>
              <button onClick={() => setView("main")}>{t("common.back")}</button>
              {options.map((o) => (
                <button key={o.file_id} onClick={() => downloadOption(o)}>
                  {srcFmt === "pdf" && o.kind === "source" && o.format === "pdf"
                    ? t("scores.downloadPdf")
                    : o.label}
                  {o.size_bytes != null && (
                    <span className="muted"> ({formatSize(o.size_bytes)})</span>
                  )}
                </button>
              ))}
            </>
          )}
        </span>
      )}
      {open && <div className="menu-backdrop" onClick={close} />}
      {err && <p className="error small">{err}</p>}
    </span>
  );
}

/** Thumbnail fetched with the Bearer token (an <img src> cannot send it → 401).
 * `thumbId` in the deps: a custom thumbnail upload changes thumbnail_file_id,
 * which must trigger a refetch of the image. `hasThumb` is computed from the
 * derived rows (not the raw thumbnail_file_id): a dangling FK must not trigger
 * a request that 404s. */
function ScoreThumb({ scoreId, thumbId, hasThumb }: { scoreId: string; thumbId: string | null; hasThumb: boolean }) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!hasThumb) return;
    let active = true;
    let objUrl: string | null = null;
    (async () => {
      try {
        // apiBlob (not raw fetch): offline it falls back to the downloaded cache.
        const blob = await apiBlob(`/scores/${scoreId}/thumbnail?v=${thumbId ?? "none"}`);
        objUrl = URL.createObjectURL(blob);
        if (active) setUrl(objUrl);
      } catch {
        if (active) setUrl(null);
      }
    })();
    return () => {
      active = false;
      if (objUrl) URL.revokeObjectURL(objUrl);
    };
  }, [scoreId, thumbId, hasThumb]);
  if (!url) return null;
  return <img className="score-thumb" src={url} alt="" />;
}

interface MetadataValues {
  title: string;
  composer: string;
  genre: string;
  instruments: string;
  tags: string;
  difficulty: string;
}

const EMPTY_METADATA: MetadataValues = {
  title: "",
  composer: "",
  genre: "",
  instruments: "",
  tags: "",
  difficulty: "",
};

function metadataFromScore(s: Score): MetadataValues {
  return {
    title: s.title,
    composer: s.composer ?? "",
    genre: s.genre ?? "",
    instruments: s.instruments.join(", "),
    tags: s.tags.join(", "),
    difficulty: s.difficulty ? String(s.difficulty) : "",
  };
}

function toMetadataPayload(v: MetadataValues) {
  const split = (s: string) =>
    s
      .split(",")
      .map((x) => x.trim())
      .filter(Boolean);
  return {
    title: v.title,
    composer: v.composer || null,
    genre: v.genre || null,
    instruments: split(v.instruments),
    tags: split(v.tags),
    difficulty: v.difficulty ? Number(v.difficulty) : null,
  };
}

function MetadataFields({
  values,
  onChange,
}: {
  values: MetadataValues;
  onChange: (v: MetadataValues) => void;
}) {
  const { t } = useTranslation();
  const set =
    (k: keyof MetadataValues) => (e: React.ChangeEvent<HTMLInputElement>) =>
      onChange({ ...values, [k]: e.target.value });
  return (
    <>
      <label>
        {t("common.title")}
        <input value={values.title} onChange={set("title")} />
      </label>
      <label>
        {t("scores.composerAuthor")}
        <input value={values.composer} onChange={set("composer")} />
      </label>
      <label>
        {t("common.genre")}
        <input value={values.genre} onChange={set("genre")} />
      </label>
      <label>
        {t("scores.instrumentsComma")}
        <input value={values.instruments} onChange={set("instruments")} />
      </label>
      <label>
        {t("scores.tagsComma")}
        <input value={values.tags} onChange={set("tags")} />
      </label>
      <label>
        {t("scores.difficulty")}
        <input value={values.difficulty} onChange={set("difficulty")} inputMode="numeric" />
      </label>
    </>
  );
}

function UploadDialog({ libraryId, onClose }: { libraryId: string; onClose: () => void }) {
  const queryClient = useQueryClient();
  const { t } = useTranslation();
  const [file, setFile] = useState<File | null>(null);
  const [thumbFile, setThumbFile] = useState<File | null>(null);
  const [meta, setMeta] = useState<MetadataValues>({ ...EMPTY_METADATA });
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const submit = async () => {
    if (!file) {
      setErr(t("scores.chooseFile"));
      return;
    }
    setSaving(true);
    setErr(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      for (const [k, v] of Object.entries(toMetadataPayload(meta))) {
        if (v === null || (Array.isArray(v) && v.length === 0)) continue;
        fd.append(k, Array.isArray(v) ? v.join(", ") : String(v));
      }
      const score = await api<Score>(`/libraries/${libraryId}/scores/upload`, {
        method: "POST",
        body: fd,
      });
      if (thumbFile) {
        const tfd = new FormData();
        tfd.append("file", thumbFile);
        await api<Score>(`/scores/${score.id}/thumbnail`, { method: "PUT", body: tfd });
      }
      queryClient.invalidateQueries({ queryKey: ["scores", libraryId] });
      queryClient.invalidateQueries({ queryKey: ["library", libraryId] });
      onClose();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : t("common.uploadFailed"));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <h3>{t("scores.uploadScore")}</h3>
        {err && <p className="error small">{err}</p>}
        <label>
          {t("common.file")}
          <input type="file" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </label>
        {file && <p className="small muted">{file.name}</p>}
        <MetadataFields values={meta} onChange={setMeta} />
        <label>
          {t("scores.thumbnailOptional")}
          <input
            type="file"
            accept="image/png,image/jpeg,image/webp,image/gif"
            onChange={(e) => setThumbFile(e.target.files?.[0] ?? null)}
          />
        </label>
        {thumbFile && (
          <p className="small muted">{t("scores.thumbnailName", { name: thumbFile.name })}</p>
        )}
        <div className="modal-actions">
          <button onClick={submit} disabled={saving || !file}>
            {saving ? t("common.uploading") : t("common.upload")}
          </button>
          <button className="ghost" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </div>
      </div>
    </div>
  );
}

function EditScoreDialog({
  score,
  libraryId,
  canManage,
  onClose,
}: {
  score: Score;
  libraryId: string;
  canManage: boolean;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const { t } = useTranslation();
  const [meta, setMeta] = useState<MetadataValues>(metadataFromScore(score));
  const [thumbFile, setThumbFile] = useState<File | null>(null);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const save = async () => {
    setSaving(true);
    setErr(null);
    try {
      await api<Score>(`/scores/${score.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(toMetadataPayload(meta)),
      });
      if (thumbFile) {
        const fd = new FormData();
        fd.append("file", thumbFile);
        await api<Score>(`/scores/${score.id}/thumbnail`, { method: "PUT", body: fd });
      }
      queryClient.invalidateQueries({ queryKey: ["scores", libraryId] });
      onClose();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : t("common.saveFailed"));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <h3>{t("scores.editMetadata")}</h3>
        {err && <p className="error small">{err}</p>}
        <MetadataFields values={meta} onChange={setMeta} />
        {canManage && (
          <EnrichmentPanel
            score={score}
            onApplied={(updated) => {
              // Reflect the applied values in the form and refresh the list
              // behind the dialog.
              setMeta(metadataFromScore(updated));
              queryClient.invalidateQueries({ queryKey: ["scores", libraryId] });
            }}
          />
        )}
        <label>
          {t("scores.thumbnail")}
          <input
            type="file"
            accept="image/png,image/jpeg,image/webp,image/gif"
            onChange={(e) => setThumbFile(e.target.files?.[0] ?? null)}
          />
        </label>
        {thumbFile && (
          <p className="small muted">{t("scores.newThumbnail", { name: thumbFile.name })}</p>
        )}
        {canManage && <AudioTracksEditor score={score} libraryId={libraryId} />}
        <div className="modal-actions">
          <button onClick={save} disabled={saving}>
            {saving ? t("common.saving") : t("common.save")}
          </button>
          <button className="ghost" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </div>
      </div>
    </div>
  );
}

export default function LibraryDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { t } = useTranslation();
  // M12: offline mode — data comes from the downloaded packages, not the API.
  const online = useOnlineStatus();
  const { packages } = useOfflinePackages();
  const [uploadOpen, setUploadOpen] = useState(false);
  const [view, setView] = useState<"grid" | "list">("grid");
  const [sort, setSort] = useState<Sort>("title");
  const [order, setOrder] = useState<"asc" | "desc">("asc");
  const [meta, setMeta] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [error, setError] = useState<string | null>(null);
  const pageSize = 12;

  const { data: library } = useQuery({
    queryKey: ["library", id, online ? "online" : "offline"],
    queryFn: async () => {
      if (!online) return (await offlineLibrary(id ?? "")) as Library;
      try {
        return await api<Library>(`/libraries/${id}`);
      } catch (err) {
        if (isNetworkError(err)) return (await offlineLibrary(id ?? "")) as Library;
        throw err;
      }
    },
  });

  const { data: scores } = useQuery({
    queryKey: ["scores", id, view, sort, order, meta, q, page],
    // M12: offline, the list comes from the offline query below.
    enabled: online,
    queryFn: async () => {
      try {
        return await api<PaginatedScores>(
          `/libraries/${id}/scores?view=${view}&sort=${sort}&order=${order}` +
            `&page=${page}&page_size=${pageSize}` +
            (meta ? `&meta=${encodeURIComponent(meta)}` : "") +
            (q ? `&q=${encodeURIComponent(q)}` : ""),
        );
      } catch (err) {
        // M12: API unreachable — fall back to the downloaded packages.
        if (isNetworkError(err) && id) {
          const items = await offlineScores(id);
          return { items, total: items.length, page: 1, page_size: pageSize };
        }
        throw err;
      }
    },
    // Poll while conversions are running so statuses move to ready/failed on their own.
    refetchInterval: (query) =>
      (query.state.data?.items ?? []).some((s) => s.status === "pending" || s.status === "processing")
        ? 3000
        : false,
  });

  // M12: offline, the score list is the downloaded packages of this library.
  const offlineQuery = useQuery({
    queryKey: ["offline-scores", id, [...packages.keys()].sort().join(",")],
    queryFn: () => offlineScores(id ?? ""),
    enabled: !online && !!id,
  });
  // M12: offline, an emptied library disappears — back to the home page.
  useEffect(() => {
    if (!online && id && offlineQuery.data && offlineQuery.data.length === 0) navigate("/");
  }, [online, id, offlineQuery.data, navigate]);

  const retry = useMutation({
    mutationFn: (scoreId: string) =>
      api<Score>(`/scores/${scoreId}/retry`, { method: "POST" }),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["scores", id] });
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : t("common.retryFailed")),
  });

  const rescan = useMutation({
    mutationFn: () => api<{ scores: number; enqueued: number }>(`/libraries/${id}/rescan`, { method: "POST" }),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["scores", id] });
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : t("common.rescanFailed")),
  });

  const [editing, setEditing] = useState<Score | null>(null);
  // Fresh score from the scores query: the edit dialog must see audio-track
  // uploads/deletes immediately (invalidation refetches `scores`), not only after
  // closing and reopening the dialog.
  const editingScore = scores?.items.find((s) => s.id === editing?.id) ?? editing;

  const deleteScore = useMutation({
    mutationFn: (scoreId: string) => api(`/scores/${scoreId}`, { method: "DELETE" }),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["scores", id] });
      queryClient.invalidateQueries({ queryKey: ["library", id] });
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : t("common.deleteFailed")),
  });

  // M7: write actions (upload/edit/delete/rescan) require the standard level or above.
  const { user } = useAuth();
  const canManage = user?.level === "standard" || user?.level === "admin";
  const canUpload = canManage;
  // M12: displayed items switch source depending on connectivity.
  const items = online ? scores?.items : offlineQuery.data;
  const total = online ? (scores?.total ?? 0) : (offlineQuery.data?.length ?? 0);
  const pages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <main className="page">
      <div className="page-head">
        <div>
          <div className="page-title">
            <h2>{library?.name ?? "…"}</h2>
            <Link to="/" className="muted small">
              {t("common.backToLibraries")}
            </Link>
          </div>
          <p className="muted">{library?.description}</p>
        </div>
        {canUpload && online && (
          <div className="page-head-actions">
            <button onClick={() => setUploadOpen(true)}>{t("scores.uploadScore")}</button>
            <button className="ghost" onClick={() => rescan.mutate()} disabled={rescan.isPending}>
              {t("scores.rescanLibrary")}
            </button>
          </div>
        )}
      </div>
      {error && <p className="error">{error}</p>}
      <div className="toolbar">
        <input
          placeholder={t("common.searchTitleComposer")}
          disabled={!online}
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setPage(1);
          }}
        />
        <input
          placeholder={t("common.filterGenreTagInstrument")}
          disabled={!online}
          value={meta}
          onChange={(e) => {
            setMeta(e.target.value);
            setPage(1);
          }}
        />
        <select
          value={sort}
          onChange={(e) => setSort(e.target.value as Sort)}
        >
          {SORTS.map((s) => (
            <option key={s} value={s}>
              {t("scores.sortBy")}: {t(`scores.sortFields.${s}`)}
            </option>
          ))}
        </select>
        <select value={order} onChange={(e) => setOrder(e.target.value as "asc" | "desc")}>
          <option value="asc">{t("scores.asc")}</option>
          <option value="desc">{t("scores.desc")}</option>
        </select>
        <span className="spacer" />
        <button className={view === "grid" ? "tab active" : "tab"} onClick={() => setView("grid")}>
          {t("scores.gridView")}
        </button>
        <button className={view === "list" ? "tab active" : "tab"} onClick={() => setView("list")}>
          {t("scores.listView")}
        </button>
      </div>
      {view === "grid" ? (
        <div className="grid">
          {(items ?? []).map((s) => (
            <div
              key={s.id}
              className={playerRoute(s) ? "card score-card card-link" : "card score-card"}
              onClick={playerRoute(s) ? () => navigate(playerRoute(s)!) : undefined}
            >
              <ScoreThumb
                scoreId={s.id}
                thumbId={s.thumbnail_file_id}
                hasThumb={s.derived_files.some((f) => f.kind === "thumbnail")}
              />
              <div className="card-title-row">
                <h4>{s.title}</h4>
                <OfflineToggle score={s} />
                <ScoreMenu
                  score={s}
                  canManage={canManage}
                  onEdit={() => setEditing(s)}
                  onDelete={() => {
                    if (window.confirm(t("scores.deleteConfirm", { title: s.title })))
                      deleteScore.mutate(s.id);
                  }}
                />
              </div>
              {s.status === "failed" && typeof s.metadata.error === "string" && (
                <p className="error small">{s.metadata.error}</p>
              )}
              {s.tags.length > 0 && (
                <p className="small">
                  {s.tags.map((tag) => (
                    <span key={tag} className="chip">
                      {tag}
                    </span>
                  ))}
                </p>
              )}
              {canManage && online && (s.status === "failed" || s.status === "processing") && (
                <p className="small">
                  <button className="ghost" onClick={() => retry.mutate(s.id)}>
                    {t("scores.retryConversion")}
                  </button>
                </p>
              )}
              {/* M12: last element of the card — pinned to the bottom by CSS
                  (margin-top:auto) so the artist + source-type line aligns
                  across all cards of the same grid row. */}
              <p className="muted small composer-line">
                <span>
                  {s.composer ?? "—"}
                  {(s.status === "pending" || s.status === "processing") && (
                    <> · <StatusBadge status={s.status} /></>
                  )}
                </span>
                <SourceBadges score={s} />
              </p>
            </div>
          ))}
        </div>
      ) : (
        <table className="score-table">
          <thead>
            <tr>
              <th>{t("common.title")}</th>
              <th>{t("common.type")}</th>
              <th>{t("common.artist")}</th>
              <th>{t("common.genre")}</th>
              <th>{t("common.instruments")}</th>
              <th>{t("common.status")}</th>
            </tr>
          </thead>
          <tbody>
            {(items ?? []).map((s) => (
              <tr key={s.id}>
                <td>
                  {playerRoute(s) ? (
                    <Link className="title-link" to={playerRoute(s)!}>
                      {s.title}
                    </Link>
                  ) : (
                    s.title
                  )}
                </td>
                <td>
                  {SOURCE_BADGES[s.source_files[0]?.format ?? ""] ? (
                    <SourceBadges score={s} />
                  ) : (
                    "—"
                  )}
                </td>
                <td className="small">{s.composer ?? "—"}</td>
                <td className="small">{s.genre ?? "—"}</td>
                <td className="small">
                  {s.instruments.length > 0 ? s.instruments.join(", ") : "—"}
                </td>
                <td>
                  <StatusBadge status={s.status} />
                  {canManage && online && (s.status === "failed" || s.status === "processing") && (
                    <button className="ghost" onClick={() => retry.mutate(s.id)}>
                      {t("scores.retry")}
                    </button>
                  )}
                  <OfflineToggle score={s} />
                  <ScoreMenu
                    score={s}
                    canManage={canManage}
                    onEdit={() => setEditing(s)}
                    onDelete={() => {
                      if (window.confirm(t("scores.deleteConfirm", { title: s.title })))
                        deleteScore.mutate(s.id);
                    }}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {total === 0 && (
        <p className="muted">{online ? t("common.noScoreMatches") : t("offline.none")}</p>
      )}
      {editing && id && (
        <EditScoreDialog
          score={editingScore ?? editing}
          libraryId={id}
          canManage={canManage}
          onClose={() => setEditing(null)}
        />
      )}
      {uploadOpen && id && <UploadDialog libraryId={id} onClose={() => setUploadOpen(false)} />}
      <div className="pager">
        <button disabled={page <= 1} onClick={() => setPage(page - 1)}>
          {t("common.prev")}
        </button>
        <span>
          {t("common.pageInfo", { page, pages, count: total })}
        </span>
        <button disabled={page >= pages} onClick={() => setPage(page + 1)}>
          {t("common.next")}
        </button>
      </div>
    </main>
  );
}

/** Standard+ editor for the audio tracks attached to a score (M4 PDF player, and the
 * notation player's audio-source selector): upload MP3/OGG/MIDI, set the default
 * track, delete. */
function AudioTracksEditor({ score, libraryId }: { score: Score; libraryId: string }) {
  const queryClient = useQueryClient();
  const { t } = useTranslation();
  const [file, setFile] = useState<File | null>(null);
  const [label, setLabel] = useState("");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["scores", libraryId] });
    queryClient.invalidateQueries({ queryKey: ["library", libraryId] });
    // The PDF player reads its own query key: refresh it too so a newly attached
    // audio track appears without a manual page reload. Same for the notation
    // player's audio-source selector, which reads ["audio-tracks", score.id].
    queryClient.invalidateQueries({ queryKey: ["pdf-player", score.id] });
    queryClient.invalidateQueries({ queryKey: ["audio-tracks", score.id] });
  };

  const upload = async () => {
    if (!file) return;
    setSaving(true);
    setErr(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      if (label) fd.append("label", label);
      await api(`/scores/${score.id}/audio-tracks`, { method: "POST", body: fd });
      setFile(null);
      setLabel("");
      refresh();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : t("common.uploadFailed"));
    } finally {
      setSaving(false);
    }
  };

  const setDefault = async (trackId: string) => {
    try {
      await api(`/scores/${score.id}/audio-tracks/${trackId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ is_default: true }),
      });
      refresh();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : t("common.failed"));
    }
  };

  const remove = async (trackId: string) => {
    try {
      await api(`/scores/${score.id}/audio-tracks/${trackId}`, { method: "DELETE" });
      refresh();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : t("common.failed"));
    }
  };

  const retryConversion = async (trackId: string) => {
    try {
      await api(`/scores/${score.id}/audio-tracks/${trackId}/retry`, { method: "POST" });
      refresh();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : t("common.retryFailed"));
    }
  };

  return (
    <div className="audio-tracks-editor">
      <h4>{t("scores.audioTracks")}</h4>
      {err && <p className="error small">{err}</p>}
      {score.audio_tracks.length === 0 && (
        <p className="muted small">{t("scores.noAudioTrack")}</p>
      )}
      {score.audio_tracks.map((track) => (
        <div key={track.id} className="audio-track-row">
          <span className="small">
            {track.label} <span className="muted">({track.format})</span>
            {track.is_default && <span className="chip">{t("common.default")}</span>}
          </span>
          <span>
            {track.format === "midi" && !track.ready && (
              <button className="ghost small" onClick={() => retryConversion(track.id)}>
                {t("scores.retryConversion")}
              </button>
            )}
            {!track.is_default && (
              <button className="ghost small" onClick={() => setDefault(track.id)}>
                {t("scores.setDefault")}
              </button>
            )}
            <button className="ghost small danger" onClick={() => remove(track.id)}>
              {t("common.delete")}
            </button>
          </span>
        </div>
      ))}
      <label className="small">
        {t("scores.addAudioTrack")}
        <input
          type="file"
          accept="audio/mpeg,audio/ogg,.mp3,.ogg,.mid,.midi"
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        />
      </label>
      {file && (
        <>
          <input
            placeholder={t("scores.labelOptional")}
            value={label}
            onChange={(e) => setLabel(e.target.value)}
          />
          <button onClick={upload} disabled={saving}>
            {saving ? t("common.uploading") : t("scores.addTrack")}
          </button>
        </>
      )}
    </div>
  );
}
