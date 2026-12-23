import { useEffect, useMemo, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, ApiError, getToken } from "../api";
import { useAuth } from "../auth";
import type { Library, PaginatedScores } from "../types";
import { playerRoute, SOURCE_BADGES, SourceBadges, StatusBadge } from "../scoreUi";

/** Cover fetched with the Bearer token (an <img src> cannot send it → 401).
 * `nonce` changes after each cover upload so the image refetches. */
function LibCover({ libraryId, nonce }: { libraryId: string; nonce: number }) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    let objUrl: string | null = null;
    (async () => {
      try {
        const res = await fetch(`/libraries/${libraryId}/cover?v=${nonce}`, {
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
  }, [libraryId, nonce]);
  return url ? <img src={url} alt="" /> : null;
}

/** Create/edit dialog: name, description and optional cover image upload. */
function LibraryDialog({
  library,
  onClose,
  onSaved,
}: {
  library: Library | null; // null = create mode
  onClose: () => void;
  onSaved: () => void;
}) {
  const [name, setName] = useState(library?.name ?? "");
  const [description, setDescription] = useState(library?.description ?? "");
  const [coverFile, setCoverFile] = useState<File | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      let lib = library;
      if (lib) {
        lib = await api<Library>(`/libraries/${lib.id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name, description: description || null }),
        });
      } else {
        lib = await api<Library>("/libraries", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name, description: description || null }),
        });
      }
      if (coverFile && lib) {
        const fd = new FormData();
        fd.append("file", coverFile);
        await api<Library>(`/libraries/${lib.id}/cover`, { method: "PUT", body: fd });
      }
      onSaved();
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <form className="modal" onClick={(e) => e.stopPropagation()} onSubmit={submit}>
        <h3>{library ? "Edit library" : "New library"}</h3>
        <label>
          Name
          <input
            required
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Name"
          />
        </label>
        <label>
          Description (optional)
          <input
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Description (optional)"
          />
        </label>
        <label>
          Cover image (PNG/JPEG/WebP/GIF, optional)
          <input
            type="file"
            accept="image/png,image/jpeg,image/webp,image/gif"
            onChange={(e) => setCoverFile(e.target.files?.[0] ?? null)}
          />
        </label>
        {coverFile && <p className="small muted">New cover: {coverFile.name}</p>}
        {error && <p className="error">{error}</p>}
        <div className="modal-actions">
          <button type="submit" disabled={saving}>
            {saving ? "Saving…" : library ? "Save" : "Create"}
          </button>
          <button type="button" className="ghost" onClick={onClose}>
            Cancel
          </button>
        </div>
      </form>
    </div>
  );
}

export default function Libraries() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [dialog, setDialog] = useState<Library | "new" | null>(null);
  const [menuFor, setMenuFor] = useState<string | null>(null);
  const [coverNonce, setCoverNonce] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const { data: libraries, isLoading } = useQuery({
    queryKey: ["libraries"],
    queryFn: () => api<Library[]>("/libraries"),
  });

  // Global search (home page): the same two filters as the library detail page, but
  // scoped by the API (GET /scores) to every library visible to the user. While any
  // filter is non-empty the library tiles are hidden and the matching scores are
  // listed instead; clearing the filters (manually or via the cross button) brings
  // the tiles back.
  const [q, setQ] = useState("");
  const [meta, setMeta] = useState("");
  const [page, setPage] = useState(1);
  const pageSize = 12;
  const searching = q.trim() !== "" || meta.trim() !== "";

  const { data: globalScores, isLoading: globalLoading } = useQuery({
    queryKey: ["global-scores", q, meta, page],
    queryFn: () =>
      api<PaginatedScores>(
        `/scores?sort=title&order=asc&page=${page}&page_size=${pageSize}` +
          (q ? `&q=${encodeURIComponent(q)}` : "") +
          (meta ? `&meta=${encodeURIComponent(meta)}` : ""),
      ),
    enabled: searching,
    // Same polling as the library page: statuses move to ready/failed on their own.
    refetchInterval: (query) =>
      (query.state.data?.items ?? []).some(
        (s) => s.status === "pending" || s.status === "processing",
      )
        ? 3000
        : false,
  });

  const libraryNames = useMemo(() => {
    const names = new Map<string, string>();
    for (const lib of libraries ?? []) names.set(lib.id, lib.name);
    return names;
  }, [libraries]);

  const clearFilters = () => {
    setQ("");
    setMeta("");
    setPage(1);
  };

  const total = globalScores?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / pageSize));

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["libraries"] });
    setCoverNonce((n) => n + 1);
  };

  const deleteLibrary = useMutation({
    mutationFn: (id: string) => api(`/libraries/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      setError(null);
      refresh();
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Delete failed"),
  });

  // M7: write actions on libraries require the standard level or above.
  const canManage = user?.level === "standard" || user?.level === "admin";

  return (
    <main className="page">
      <div className="page-head">
        <div className="page-title">
          <h2>Libraries</h2>
          {canManage && (
            <button className="ghost add-btn" title="New library" onClick={() => setDialog("new")}>
              +
            </button>
          )}
        </div>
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
          placeholder="Filter genre / tag / instrument"
          value={meta}
          onChange={(e) => {
            setMeta(e.target.value);
            setPage(1);
          }}
        />
        {searching && (
          <button
            className="ghost"
            title="Clear filters"
            aria-label="Clear filters"
            onClick={clearFilters}
          >
            <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
              <path
                d="M3 3 L13 13 M13 3 L3 13"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinecap="round"
              />
            </svg>
          </button>
        )}
      </div>
      {searching ? (
        <>
          {globalLoading && <p className="muted">Loading…</p>}
          <table className="score-table">
            <thead>
              <tr>
                <th>Title</th>
                <th>Library</th>
                <th>Type</th>
                <th>Artist</th>
                <th>Genre</th>
                <th>Instruments</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {(globalScores?.items ?? []).map((s) => (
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
                  <td className="small">{libraryNames.get(s.library_id) ?? "—"}</td>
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
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {globalScores && total === 0 && <p className="muted">No score matches.</p>}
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
        </>
      ) : (
        <>
          {isLoading && <p>Loading…</p>}
          <div className="grid">
            {(libraries ?? []).map((lib) => (
              <div key={lib.id} className="card lib-card">
                <div className="card-title-row">
                  <Link to={`/libraries/${lib.id}`} className="lib-title-link">
                    <h3>{lib.name}</h3>
                  </Link>
                  {canManage && (
                    <span className="menu-anchor">
                      <button
                        className="ghost menu-btn"
                        title="Actions"
                        onClick={() => setMenuFor(menuFor === lib.id ? null : lib.id)}
                      >
                        ⋮
                      </button>
                      {menuFor === lib.id && (
                        <span className="menu">
                          <button
                            onClick={() => {
                              setMenuFor(null);
                              setDialog(lib);
                            }}
                          >
                            Edit library
                          </button>
                          <button
                            className="danger"
                            onClick={() => {
                              setMenuFor(null);
                              if (window.confirm(`Delete library "${lib.name}"?`))
                                deleteLibrary.mutate(lib.id);
                            }}
                          >
                            Delete Library
                          </button>
                        </span>
                      )}
                    </span>
                  )}
                </div>
                <Link to={`/libraries/${lib.id}`} className="lib-cover-link">
                  <div className="lib-cover">
                    {lib.has_cover && <LibCover libraryId={lib.id} nonce={coverNonce} />}
                  </div>
                </Link>
                <p className="muted">{lib.description ?? ""}</p>
                <p className="muted small">
                  {lib.score_count} score{lib.score_count === 1 ? "" : "s"}
                  {lib.is_restricted ? " · restricted" : ""}
                </p>
              </div>
            ))}
          </div>
          {libraries && libraries.length === 0 && <p className="muted">No library yet.</p>}
        </>
      )}
      {menuFor && <div className="menu-backdrop" onClick={() => setMenuFor(null)} />}
      {dialog !== null && (
        <LibraryDialog
          library={dialog === "new" ? null : dialog}
          onClose={() => setDialog(null)}
          onSaved={refresh}
        />
      )}
    </main>
  );
}
