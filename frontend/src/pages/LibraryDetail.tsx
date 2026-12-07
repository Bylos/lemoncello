import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, ApiError, getToken } from "../api";
import type { Library, PaginatedScores, Score } from "../types";

const SORTS = ["title", "composer", "created_at", "duration_seconds", "status"] as const;
type Sort = (typeof SORTS)[number];

/** Only ready scores with a derived .mxl open in the notation player (M3). */
function isPlayable(s: Score): boolean {
  return s.status === "ready" && s.derived_files.some((f) => f.kind === "musicxml");
}

/** Thumbnail fetched with the Bearer token (an <img src> cannot send it → 401).
 * `thumbId` in the deps: a custom thumbnail upload changes thumbnail_file_id,
 * which must trigger a refetch of the image. */
function ScoreThumb({ scoreId, thumbId }: { scoreId: string; thumbId: string | null }) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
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
  }, [scoreId, thumbId]);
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
        Composer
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
  onClose,
}: {
  score: Score;
  libraryId: string;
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
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [error, setError] = useState<string | null>(null);
  const pageSize = 12;

  const { data: library } = useQuery({
    queryKey: ["library", id],
    queryFn: () => api<Library>(`/libraries/${id}`),
  });

  const { data: scores } = useQuery({
    queryKey: ["scores", id, view, sort, order, tag, q, page],
    queryFn: () =>
      api<PaginatedScores>(
        `/libraries/${id}/scores?view=${view}&sort=${sort}&order=${order}` +
          `&page=${page}&page_size=${pageSize}` +
          (tag ? `&tag=${encodeURIComponent(tag)}` : "") +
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

  const [menuFor, setMenuFor] = useState<string | null>(null);
  const [editing, setEditing] = useState<Score | null>(null);

  const deleteScore = useMutation({
    mutationFn: (scoreId: string) => api(`/scores/${scoreId}`, { method: "DELETE" }),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["scores", id] });
      queryClient.invalidateQueries({ queryKey: ["library", id] });
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Delete failed"),
  });

  const canManage = library?.role === "manager" || library?.role === "owner" || !library?.role;
  const canUpload = canManage;
  const total = scores?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <main className="page">
      <div className="page-head">
        <div>
          <Link to="/" className="muted small">
            ← Libraries
          </Link>
          <h2>{library?.name ?? "…"}</h2>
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
              className={isPlayable(s) ? "card score-card card-link" : "card score-card"}
              onClick={isPlayable(s) ? () => navigate(`/scores/${s.id}/play`) : undefined}
            >
              <ScoreThumb scoreId={s.id} thumbId={s.thumbnail_file_id} />
              <div className="card-title-row">
                <h4>{s.title}</h4>
                {canManage && (
                  <span className="menu-anchor">
                    <button
                      className="ghost menu-btn"
                      title="Actions"
                      onClick={(e) => {
                        e.stopPropagation();
                        setMenuFor(menuFor === s.id ? null : s.id);
                      }}
                    >
                      ⋮
                    </button>
                    {menuFor === s.id && (
                      <span className="menu" onClick={(e) => e.stopPropagation()}>
                        <button
                          onClick={() => {
                            setMenuFor(null);
                            setEditing(s);
                          }}
                        >
                          Edit metadata
                        </button>
                        <button
                          className="danger"
                          onClick={() => {
                            setMenuFor(null);
                            if (window.confirm(`Delete score "${s.title}"?`))
                              deleteScore.mutate(s.id);
                          }}
                        >
                          Delete score
                        </button>
                      </span>
                    )}
                  </span>
                )}
              </div>
              <p className="muted small">
                {s.composer ?? "—"} · <span className={`badge badge-${s.status}`}>{s.status}</span>
                {s.duration_seconds ? ` · ${Math.round(s.duration_seconds)}s` : ""}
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
              <th>Duration</th>
              <th>File</th>
            </tr>
          </thead>
          <tbody>
            {(scores?.items ?? []).map((s) => (
              <tr key={s.id}>
                <td>
                  {isPlayable(s) ? (
                    <Link className="title-link" to={`/scores/${s.id}/play`}>
                      {s.title}
                    </Link>
                  ) : (
                    s.title
                  )}
                </td>
                <td>{s.composer ?? "—"}</td>
                <td>
                  <span className={`badge badge-${s.status}`}>{s.status}</span>
                  {canManage && (s.status === "failed" || s.status === "processing") && (
                    <button className="ghost" onClick={() => retry.mutate(s.id)}>
                      Retry
                    </button>
                  )}
                </td>
                <td>{s.duration_seconds ? `${Math.round(s.duration_seconds)}s` : "—"}</td>
                <td className="small">{s.source_files[0]?.filename_original ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {total === 0 && <p className="muted">No score matches.</p>}
      {menuFor && <div className="menu-backdrop" onClick={() => setMenuFor(null)} />}
      {editing && id && (
        <EditScoreDialog score={editing} libraryId={id} onClose={() => setEditing(null)} />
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
