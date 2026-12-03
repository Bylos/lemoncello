import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { api, ApiError } from "../api";
import type { Library, PaginatedScores, Score } from "../types";

const SORTS = ["title", "composer", "created_at", "duration_seconds", "status"] as const;
type Sort = (typeof SORTS)[number];

export default function LibraryDetail() {
  const { id } = useParams<{ id: string }>();
  const queryClient = useQueryClient();
  const fileInput = useRef<HTMLInputElement>(null);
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
  });

  const upload = useMutation({
    mutationFn: async (file: File) => {
      const fd = new FormData();
      fd.append("file", file);
      await api<Score>(`/libraries/${id}/scores/upload`, { method: "POST", body: fd });
    },
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["scores", id] });
      queryClient.invalidateQueries({ queryKey: ["library", id] });
      if (fileInput.current) fileInput.current.value = "";
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Upload failed"),
  });

  const canUpload = library?.role === "manager" || library?.role === "owner" || !library?.role;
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
          <button onClick={() => fileInput.current?.click()}>Upload score</button>
        )}
        <input
          ref={fileInput}
          type="file"
          hidden
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) upload.mutate(f);
          }}
        />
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
            <div key={s.id} className="card score-card">
              <h4>{s.title}</h4>
              <p className="muted small">
                {s.composer ?? "—"} · {s.status}
                {s.duration_seconds ? ` · ${Math.round(s.duration_seconds)}s` : ""}
              </p>
              {s.tags.length > 0 && (
                <p className="small">
                  {s.tags.map((t) => (
                    <span key={t} className="chip">
                      {t}
                    </span>
                  ))}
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
                <td>{s.title}</td>
                <td>{s.composer ?? "—"}</td>
                <td>{s.status}</td>
                <td>{s.duration_seconds ? `${Math.round(s.duration_seconds)}s` : "—"}</td>
                <td className="small">{s.source_files[0]?.filename_original ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {total === 0 && <p className="muted">No score matches.</p>}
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
