import { useEffect, useMemo, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, apiBlob, ApiError, isNetworkError } from "../api";
import { useAuth } from "../auth";

import { offlineLibraries, useOnlineStatus } from "../offline";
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
        // apiBlob (not raw fetch): offline it falls back to the downloaded cache.
        const blob = await apiBlob(`/libraries/${libraryId}/cover?v=${nonce}`);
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
  const { t } = useTranslation();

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
      setError(err instanceof ApiError ? err.message : t("common.saveFailed"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <form className="modal" onClick={(e) => e.stopPropagation()} onSubmit={submit}>
        <h3>{library ? t("libraries.editLibrary") : t("libraries.newLibrary")}</h3>
        <label>
          {t("common.name")}
          <input
            required
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={t("common.name")}
          />
        </label>
        <label>
          {t("libraries.descriptionOptional")}
          <input
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder={t("libraries.descriptionOptional")}
          />
        </label>
        <label>
          {t("libraries.coverImageOptional")}
          <input
            type="file"
            accept="image/png,image/jpeg,image/webp,image/gif"
            onChange={(e) => setCoverFile(e.target.files?.[0] ?? null)}
          />
        </label>
        {coverFile && (
          <p className="small muted">{t("libraries.newCover", { name: coverFile.name })}</p>
        )}
        {error && <p className="error">{error}</p>}
        <div className="modal-actions">
          <button type="submit" disabled={saving}>
            {saving ? t("common.saving") : library ? t("common.save") : t("common.create")}
          </button>
          <button type="button" className="ghost" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </div>
      </form>
    </div>
  );
}

export default function Libraries() {
  const { user } = useAuth();
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  // M12: offline, the catalog comes from the downloaded packages (only
  // libraries with at least one downloaded score), not from the API.
  const online = useOnlineStatus();
  const [dialog, setDialog] = useState<Library | "new" | null>(null);
  const [menuFor, setMenuFor] = useState<string | null>(null);
  const [coverNonce, setCoverNonce] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const { data: libraries, isLoading } = useQuery({
    // online is part of the key so the catalog refetches when the status flips.
    queryKey: ["libraries", online ? "online" : "offline"],
    queryFn: async () => {
      // M12: offline, only libraries with at least one downloaded score —
      // decided by the flag, not by waiting for the network to fail (the SW
      // may answer the cached full list, which would show empty libraries).
      if (!online) return offlineLibraries();
      try {
        return await api<Library[]>("/libraries");
      } catch (err) {
        if (isNetworkError(err)) return offlineLibraries();
        throw err;
      }
    },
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
  // M12: the global search is API-backed; it is disabled while offline.
  const searching = online && (q.trim() !== "" || meta.trim() !== "");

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
    onError: (err) => setError(err instanceof ApiError ? err.message : t("common.deleteFailed")),
  });

  // M7: write actions on libraries require the standard level or above.
  const canManage = user?.level === "standard" || user?.level === "admin";

  return (
    <main className="page">
      <div className="page-head">
        <div className="page-title">
          <h2>{t("libraries.title")}</h2>
          {canManage && online && (
            <button
              className="ghost add-btn"
              title={t("libraries.newLibrary")}
              onClick={() => setDialog("new")}
            >
              +
            </button>
          )}
        </div>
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
        {searching && (
          <button
            className="ghost"
            title={t("common.clearFilters")}
            aria-label={t("common.clearFilters")}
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
          {globalLoading && <p className="muted">{t("common.loading")}</p>}
          <table className="score-table">
            <thead>
              <tr>
                <th>{t("common.title")}</th>
                <th>{t("libraries.library")}</th>
                <th>{t("common.type")}</th>
                <th>{t("common.artist")}</th>
                <th>{t("common.genre")}</th>
                <th>{t("common.instruments")}</th>
                <th>{t("common.status")}</th>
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
          {globalScores && total === 0 && <p className="muted">{t("common.noScoreMatches")}</p>}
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
        </>
      ) : (
        <>
          {isLoading && <p>{t("common.loading")}</p>}
          <div className="grid">
            {(libraries ?? []).map((lib) => (
              <div key={lib.id} className="card lib-card">
                <div className="card-title-row">
                  <Link to={`/libraries/${lib.id}`} className="lib-title-link">
                    <h3>{lib.name}</h3>
                  </Link>
                  {canManage && online && (
                    <span className="menu-anchor">
                      <button
                        className="ghost menu-btn"
                        title={t("common.actions")}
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
                            {t("libraries.editLibrary")}
                          </button>
                          <button
                            className="danger"
                            onClick={() => {
                              setMenuFor(null);
                              if (window.confirm(t("libraries.deleteConfirm", { name: lib.name })))
                                deleteLibrary.mutate(lib.id);
                            }}
                          >
                            {t("libraries.deleteLibrary")}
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
                  {t("libraries.scoreCount", { count: lib.score_count })}
                  {lib.is_restricted ? t("libraries.restricted") : ""}
                </p>
              </div>
            ))}
          </div>
          {libraries && libraries.length === 0 && (
            <p className="muted">{online ? t("common.noLibraryYet") : t("offline.none")}</p>
          )}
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
