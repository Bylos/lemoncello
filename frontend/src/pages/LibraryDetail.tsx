import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, apiBlob, ApiError, getToken } from "../api";
import { useAuth } from "../auth";
import type {
  DownloadOption,
  DownloadOptions,
  Library,
  PaginatedScores,
  Score,
} from "../types";

const SORTS = ["title", "composer", "created_at", "status"] as const;

/** Only pending/processing get a badge: no badge means ready (failed shows its error). */
function StatusBadge({ status }: { status: string }) {
  if (status !== "pending" && status !== "processing") return null;
  return <span className={`badge badge-${status}`}>{status}</span>;
}

/** Automatic source-type badge: brand color of the matching app — Adobe (Acrobat)
 * red for PDF, MuseScore blue, Guitar Pro orange. Always shown, never removable:
 * it is derived from the source file, not stored in the score's tags. A small music
 * note is added next to the PDF badge while the score has audio tracks. */
const SOURCE_BADGES: Record<string, { label: string; color: string }> = {
  mscz: { label: "MuseScore", color: "#0065bf" },
  gp: { label: "Guitar Pro", color: "#f58220" },
  gpx: { label: "Guitar Pro", color: "#f58220" },
  gp5: { label: "Guitar Pro", color: "#f58220" },
  pdf: { label: "PDF", color: "#fa0f00" },
};

function SourceBadges({ score }: { score: Score }) {
  const fmt = score.source_files[0]?.format ?? "";
  const badge = SOURCE_BADGES[fmt];
  if (!badge) return null;
  return (
    <span className="source-badges">
      <span
        className="chip source-chip"
        style={{ background: badge.color }}
        title={`Source: ${badge.label} (automatic tag)`}
      >
        {badge.label}
      </span>
      {fmt === "pdf" && score.audio_tracks.length > 0 && (
        <span
          className="chip source-chip source-chip-audio"
          style={{ background: badge.color }}
          title="Audio track attached"
        >
          ♪
        </span>
      )}
    </span>
  );
}
type Sort = (typeof SORTS)[number];

/** Guitar Pro formats (GP3-GP8) are imported natively by alphaTab, tablature kept —
 * they never go through the MuseScore conversion and are playable from the source file. */
const ALPHATAB_NATIVE_FORMATS = new Set(["gp", "gpx", "gp5"]);

/** Notation formats (.mscz + Guitar Pro): the file itself is rendered with audio in the
 * notation player, so attaching audio tracks (a PDF-player feature) makes no sense. */
const NOTATION_FORMATS = new Set(["mscz", ...ALPHATAB_NATIVE_FORMATS]);

/** Ready scores with a derived .mxl (converted .mscz) or a native Guitar Pro source
 * file open in the notation player. */
function isPlayable(s: Score): boolean {
  if (s.status !== "ready") return false;
  if (s.derived_files.some((f) => f.kind === "musicxml")) return true;
  return ALPHATAB_NATIVE_FORMATS.has(s.source_files[0]?.format ?? "");
}

/** Routing by type (M3/M4): a PDF source opens the PDF player; a converted notation
 * score opens the notation player; a score with only a derived PDF export (e.g. a
 * still-pending .mscz cannot happen — pending has no export yet) also uses the PDF. */
function playerRoute(s: Score): string | null {
  const src = s.source_files[0]?.format;
  if (src === "pdf") return `/scores/${s.id}/pdf`;
  if (isPlayable(s)) return `/scores/${s.id}/play`;
  if (s.derived_files.some((f) => f.kind === "pdf_export")) return `/scores/${s.id}/pdf`;
  return null;
}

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
  const [open, setOpen] = useState(false);
  const [view, setView] = useState<"main" | "download">("main");
  const [options, setOptions] = useState<DownloadOption[] | null>(null);
  const [err, setErr] = useState<string | null>(null);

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
      setErr(e instanceof ApiError ? e.message : "Download failed");
    }
  };

  const downloadOption = async (o: DownloadOption) => {
    close();
    setErr(null);
    try {
      await downloadFile(score.id, o.file_id, o.filename);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Download failed");
    }
  };

  return (
    <span className="menu-anchor" onClick={(e) => e.stopPropagation()}>
      <button
        className="ghost menu-btn"
        title="Actions"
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
                  Edit metadata
                </button>
              )}
              <button onClick={onDownload}>Download ▸</button>
              {canManage && (
                <button
                  className="danger"
                  onClick={() => {
                    close();
                    onDelete();
                  }}
                >
                  Delete score
                </button>
              )}
            </>
          )}
          {view === "download" && options && (
            <>
              <button onClick={() => setView("main")}>← Back</button>
              {options.map((o) => (
                <button key={o.file_id} onClick={() => downloadOption(o)}>
                  {srcFmt === "pdf" && o.kind === "source" && o.format === "pdf"
                    ? "Download PDF"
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
        const res = await fetch(`/scores/${scoreId}/thumbnail?v=${thumbId ?? "none"}`, {
          headers: { Authorization: `Bearer ${getToken() ?? ""}` },
          cache: "no-store",
        });
        if (!res.ok) {
          if (active) setUrl(null);
          return;
        }
        objUrl = URL.createObjectURL(await res.blob());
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
  arranger: string;
  genre: string;
  instruments: string;
  tags: string;
  difficulty: string;
}

const EMPTY_METADATA: MetadataValues = {
  title: "",
  composer: "",
  arranger: "",
  genre: "",
  instruments: "",
  tags: "",
  difficulty: "",
};

function metadataFromScore(s: Score): MetadataValues {
  return {
    title: s.title,
    composer: s.composer ?? "",
    arranger: s.arranger ?? "",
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
    arranger: v.arranger || null,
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
  const set =
    (k: keyof MetadataValues) => (e: React.ChangeEvent<HTMLInputElement>) =>
      onChange({ ...values, [k]: e.target.value });
  return (
    <>
      <label>
        Title
        <input value={values.title} onChange={set("title")} />
      </label>
      <label>
        Composer / Author
        <input value={values.composer} onChange={set("composer")} />
      </label>
      <label>
        Arranger
        <input value={values.arranger} onChange={set("arranger")} />
      </label>
      <label>
        Genre
        <input value={values.genre} onChange={set("genre")} />
      </label>
      <label>
        Instruments (comma-separated)
        <input value={values.instruments} onChange={set("instruments")} />
      </label>
      <label>
        Tags (comma-separated)
        <input value={values.tags} onChange={set("tags")} />
      </label>
      <label>
        Difficulty (1-5)
        <input value={values.difficulty} onChange={set("difficulty")} inputMode="numeric" />
      </label>
    </>
  );
}

function UploadDialog({ libraryId, onClose }: { libraryId: string; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [thumbFile, setThumbFile] = useState<File | null>(null);
  const [meta, setMeta] = useState<MetadataValues>({ ...EMPTY_METADATA });
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const submit = async () => {
    if (!file) {
      setErr("Choose a file");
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
      setErr(e instanceof ApiError ? e.message : "Upload failed");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <h3>Upload score</h3>
        {err && <p className="error small">{err}</p>}
        <label>
          File
          <input type="file" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </label>
        {file && <p className="small muted">{file.name}</p>}
        <MetadataFields values={meta} onChange={setMeta} />
        <label>
          Thumbnail (PNG/JPEG/WebP/GIF, optional)
          <input
            type="file"
            accept="image/png,image/jpeg,image/webp,image/gif"
            onChange={(e) => setThumbFile(e.target.files?.[0] ?? null)}
          />
        </label>
        {thumbFile && <p className="small muted">Thumbnail: {thumbFile.name}</p>}
        <div className="modal-actions">
          <button onClick={submit} disabled={saving || !file}>
            {saving ? "Uploading…" : "Upload"}
          </button>
          <button className="ghost" onClick={onClose}>
            Cancel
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
      setErr(e instanceof ApiError ? e.message : "Save failed");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <h3>Edit metadata</h3>
        {err && <p className="error small">{err}</p>}
        <MetadataFields values={meta} onChange={setMeta} />
        <label>
          Thumbnail (PNG/JPEG/WebP/GIF)
          <input
            type="file"
            accept="image/png,image/jpeg,image/webp,image/gif"
            onChange={(e) => setThumbFile(e.target.files?.[0] ?? null)}
          />
        </label>
        {thumbFile && <p className="small muted">New thumbnail: {thumbFile.name}</p>}
        {canManage && !NOTATION_FORMATS.has(score.source_files[0]?.format ?? "") && (
          <AudioTracksEditor score={score} libraryId={libraryId} />
        )}
        <div className="modal-actions">
          <button onClick={save} disabled={saving}>
            {saving ? "Saving…" : "Save"}
          </button>
          <button className="ghost" onClick={onClose}>
            Cancel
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
  const [uploadOpen, setUploadOpen] = useState(false);
  const [view, setView] = useState<"grid" | "list">("grid");
  const [sort, setSort] = useState<Sort>("title");
  const [order, setOrder] = useState<"asc" | "desc">("asc");
  const [tag, setTag] = useState("");
  const [instrument, setInstrument] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [error, setError] = useState<string | null>(null);
  const pageSize = 12;

  const { data: library } = useQuery({
    queryKey: ["library", id],
    queryFn: () => api<Library>(`/libraries/${id}`),
  });

  const { data: scores } = useQuery({
    queryKey: ["scores", id, view, sort, order, tag, instrument, q, page],
    queryFn: () =>
      api<PaginatedScores>(
        `/libraries/${id}/scores?view=${view}&sort=${sort}&order=${order}` +
          `&page=${page}&page_size=${pageSize}` +
          (tag ? `&tag=${encodeURIComponent(tag)}` : "") +
          (instrument ? `&instrument=${encodeURIComponent(instrument)}` : "") +
          (q ? `&q=${encodeURIComponent(q)}` : ""),
      ),
    // Poll while conversions are running so statuses move to ready/failed on their own.
    refetchInterval: (query) =>
      (query.state.data?.items ?? []).some((s) => s.status === "pending" || s.status === "processing")
        ? 3000
        : false,
  });

  const retry = useMutation({
    mutationFn: (scoreId: string) =>
      api<Score>(`/scores/${scoreId}/retry`, { method: "POST" }),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["scores", id] });
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Retry failed"),
  });

  const rescan = useMutation({
    mutationFn: () => api<{ scores: number; enqueued: number }>(`/libraries/${id}/rescan`, { method: "POST" }),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["scores", id] });
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Rescan failed"),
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
    onError: (err) => setError(err instanceof ApiError ? err.message : "Delete failed"),
  });

  // M7: write actions (upload/edit/delete/rescan) require the standard level or above.
  const { user } = useAuth();
  const canManage = user?.level === "standard" || user?.level === "admin";
  const canUpload = canManage;
  const total = scores?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <main className="page">
      <div className="page-head">
        <div>
          <div className="page-title">
            <h2>{library?.name ?? "…"}</h2>
            <Link to="/" className="muted small">
              ← Libraries
            </Link>
          </div>
          <p className="muted">{library?.description}</p>
        </div>
        {canUpload && (
          <div className="page-head-actions">
            <button onClick={() => setUploadOpen(true)}>Upload score</button>
            <button className="ghost" onClick={() => rescan.mutate()} disabled={rescan.isPending}>
              Rescan library
            </button>
          </div>
        )}
      </div>
      {error && <p className="error">{error}</p>}
      <div className="toolbar">
        <input
          placeholder="Search title/composer"
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setPage(1);
          }}
        />
        <input
          placeholder="Tag filter"
          value={tag}
          onChange={(e) => {
            setTag(e.target.value);
            setPage(1);
          }}
        />
        <input
          placeholder="Instrument filter"
          value={instrument}
          onChange={(e) => {
            setInstrument(e.target.value);
            setPage(1);
          }}
        />
        <select
          value={sort}
          onChange={(e) => setSort(e.target.value as Sort)}
        >
          {SORTS.map((s) => (
            <option key={s} value={s}>
              sort: {s}
            </option>
          ))}
        </select>
        <select value={order} onChange={(e) => setOrder(e.target.value as "asc" | "desc")}>
          <option value="asc">asc</option>
          <option value="desc">desc</option>
        </select>
        <span className="spacer" />
        <button className={view === "grid" ? "tab active" : "tab"} onClick={() => setView("grid")}>
          Grid
        </button>
        <button className={view === "list" ? "tab active" : "tab"} onClick={() => setView("list")}>
          List
        </button>
      </div>
      {view === "grid" ? (
        <div className="grid">
          {(scores?.items ?? []).map((s) => (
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
                <ScoreMenu
                  score={s}
                  canManage={canManage}
                  onEdit={() => setEditing(s)}
                  onDelete={() => {
                    if (window.confirm(`Delete score "${s.title}"?`)) deleteScore.mutate(s.id);
                  }}
                />
              </div>
              <p className="muted small composer-line">
                <span>
                  {s.composer ?? "—"}
                  {(s.status === "pending" || s.status === "processing") && (
                    <> · <StatusBadge status={s.status} /></>
                  )}
                </span>
                <SourceBadges score={s} />
              </p>
              {s.status === "failed" && typeof s.metadata.error === "string" && (
                <p className="error small">{s.metadata.error}</p>
              )}
              {s.tags.length > 0 && (
                <p className="small">
                  {s.tags.map((t) => (
                    <span key={t} className="chip">
                      {t}
                    </span>
                  ))}
                </p>
              )}
              {canManage && (s.status === "failed" || s.status === "processing") && (
                <p className="small">
                  <button className="ghost" onClick={() => retry.mutate(s.id)}>
                    Retry conversion
                  </button>
                </p>
              )}
            </div>
          ))}
        </div>
      ) : (
        <table className="score-table">
          <thead>
            <tr>
              <th>Title</th>
              <th>Composer</th>
              <th>Status</th>
              <th>File</th>
            </tr>
          </thead>
          <tbody>
            {(scores?.items ?? []).map((s) => (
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
                  <span className="composer-line">
                    <span>{s.composer ?? "—"}</span>
                    <SourceBadges score={s} />
                  </span>
                </td>
                <td>
                  <StatusBadge status={s.status} />
                  {canManage && (s.status === "failed" || s.status === "processing") && (
                    <button className="ghost" onClick={() => retry.mutate(s.id)}>
                      Retry
                    </button>
                  )}
                </td>
                <td className="small">
                  {s.source_files[0]?.filename_original ?? "—"}{" "}
                  <ScoreMenu
                    score={s}
                    canManage={canManage}
                    onEdit={() => setEditing(s)}
                    onDelete={() => {
                      if (window.confirm(`Delete score "${s.title}"?`)) deleteScore.mutate(s.id);
                    }}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {total === 0 && <p className="muted">No score matches.</p>}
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
          ← Prev
        </button>
        <span>
          page {page} / {pages} ({total} scores)
        </span>
        <button disabled={page >= pages} onClick={() => setPage(page + 1)}>
          Next →
        </button>
      </div>
    </main>
  );
}

/** Manager+ editor for the audio tracks attached to a PDF score (M4 PDF player):
 * upload MP3/OGG/MIDI, set the default track, delete. Hidden for notation formats
 * (.mscz / Guitar Pro), whose file is rendered with audio directly by alphaTab. */
function AudioTracksEditor({ score, libraryId }: { score: Score; libraryId: string }) {
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [label, setLabel] = useState("");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["scores", libraryId] });
    queryClient.invalidateQueries({ queryKey: ["library", libraryId] });
    // The PDF player reads its own query key: refresh it too so a newly attached
    // audio track appears without a manual page reload.
    queryClient.invalidateQueries({ queryKey: ["pdf-player", score.id] });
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
      setErr(e instanceof ApiError ? e.message : "Upload failed");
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
      setErr(e instanceof ApiError ? e.message : "Failed");
    }
  };

  const remove = async (trackId: string) => {
    try {
      await api(`/scores/${score.id}/audio-tracks/${trackId}`, { method: "DELETE" });
      refresh();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Failed");
    }
  };

  const retryConversion = async (trackId: string) => {
    try {
      await api(`/scores/${score.id}/audio-tracks/${trackId}/retry`, { method: "POST" });
      refresh();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Retry failed");
    }
  };

  return (
    <div className="audio-tracks-editor">
      <h4>Audio tracks</h4>
      {err && <p className="error small">{err}</p>}
      {score.audio_tracks.length === 0 && (
        <p className="muted small">No audio track attached to this score.</p>
      )}
      {score.audio_tracks.map((t) => (
        <div key={t.id} className="audio-track-row">
          <span className="small">
            {t.label} <span className="muted">({t.format})</span>
            {t.is_default && <span className="chip">default</span>}
          </span>
          <span>
            {t.format === "midi" && !t.ready && (
              <button className="ghost small" onClick={() => retryConversion(t.id)}>
                Retry conversion
              </button>
            )}
            {!t.is_default && (
              <button className="ghost small" onClick={() => setDefault(t.id)}>
                Set default
              </button>
            )}
            <button className="ghost small danger" onClick={() => remove(t.id)}>
              Delete
            </button>
          </span>
        </div>
      ))}
      <label className="small">
        Add MP3 / OGG / MIDI
        <input
          type="file"
          accept="audio/mpeg,audio/ogg,.mp3,.ogg,.mid,.midi"
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        />
      </label>
      {file && (
        <>
          <input
            placeholder="Label (optional)"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
          />
          <button onClick={upload} disabled={saving}>
            {saving ? "Uploading…" : "Add track"}
          </button>
        </>
      )}
    </div>
  );
}
