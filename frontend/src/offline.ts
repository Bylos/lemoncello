import { useCallback, useEffect, useState } from "react";

import { api, getToken } from "./api";

import type { DownloadOptions, Library, Score, SoundfontInfo } from "./types";

/**
 * M12 — read-only offline downloads, one score at a time.
 *
 * Per-user isolation (M12 validation criterion): every piece of offline data is
 * namespaced by the `sub` claim of the JWT (the user id) — both the IndexedDB
 * database and the Cache API cache are named `lemoncello-offline-<user id>`.
 * Another account signing in on the same device therefore never sees the
 * previous user's packages (the service worker keys its cache on the JWT it
 * reads from the Authorization header of each request).
 *
 * User decision (documented deviation from the roadmap's "purged at logout"
 * criterion): logout does NOT delete the offline data — it stays on the device,
 * locked to the account. The profile page offers a manual "delete all offline
 * scores" button for shared devices.
 *
 * Two storage layers:
 * - IndexedDB (per user): the package manifest, plus the JSON API responses the
 *   app needs to render a downloaded score offline (`api()` falls back to them
 *   on network failure — see api.ts).
 * - Cache API (per user, filled by the page at download time): the binary
 *   files (score files, audio tracks, thumbnails, covers). The service worker
 *   (src/sw.ts) serves them network-first with cache fallback, so online
 *   modifications are picked up automatically and the copy is readable offline.
 */

export const PACKAGES_EVENT = "lemoncello-offline-packages-changed";

const STORE_PREFIX = "lemoncello-offline-";
/** Shared database holding the background-download queue (read by the SW on
 * `sync` events); each record carries the per-user db/cache name it belongs to. */
const PENDING_DB = "lemoncello-offline-pending";
export const SYNC_TAG = "lemoncello-offline-download";

export interface OfflinePackage {
  scoreId: string;
  libraryId: string;
  storedAt: number;
  jsonPaths: string[];
  blobUrls: string[];
}

interface PendingRecord {
  id: string;
  dbName: string;
  cacheName: string;
  token: string;
  scoreId: string;
  libraryId: string;
  json: { path: string; url: string }[];
  blobs: string[];
}

/** Blob endpoints the service worker may serve from the per-user offline cache. */
const OFFLINE_BLOB_RE =
  /^\/scores\/[^/]+\/(files\/[^/]+\/download|audio-tracks\/[^/]+\/download|thumbnail)$|^\/libraries\/[^/]+\/cover$/;

export function isOfflineBlobPath(pathname: string): boolean {
  return OFFLINE_BLOB_RE.test(pathname);
}

// --- JWT helpers -----------------------------------------------------------

/** `sub` claim of the JWT (the user id) — used to namespace all offline data. */
export function userIdFromToken(token: string | null): string | null {
  if (!token) return null;
  const part = token.split(".")[1];
  if (!part) return null;
  try {
    const b64 = part.replace(/-/g, "+").replace(/_/g, "/");
    const json = decodeURIComponent(
      atob(b64)
        .split("")
        .map((c) => "%" + c.charCodeAt(0).toString(16).padStart(2, "hex"))
        .join(""),
    );
    const payload = JSON.parse(json) as { sub?: unknown };
    return typeof payload.sub === "string" ? payload.sub : null;
  } catch {
    return null;
  }
}

/** Name shared by the per-user IndexedDB database and Cache API cache. */
export function offlineStoreName(): string | null {
  const sub = userIdFromToken(getToken());
  return sub ? STORE_PREFIX + sub : null;
}

// --- IndexedDB helpers -----------------------------------------------------

function openDb(name: string): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(name, 1);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains("packages"))
        db.createObjectStore("packages", { keyPath: "scoreId" });
      if (!db.objectStoreNames.contains("json")) db.createObjectStore("json", { keyPath: "path" });
      if (name === PENDING_DB && !db.objectStoreNames.contains("pending"))
        db.createObjectStore("pending", { keyPath: "id" });
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

function reqToPromise<T>(req: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function idbGet<T>(db: IDBDatabase, store: string, key: string): Promise<T | undefined> {
  return reqToPromise(db.transaction(store, "readonly").objectStore(store).get(key));
}

async function idbPut(db: IDBDatabase, store: string, value: unknown): Promise<void> {
  await reqToPromise(db.transaction(store, "readwrite").objectStore(store).put(value));
}

async function idbDel(db: IDBDatabase, store: string, key: string): Promise<void> {
  await reqToPromise(db.transaction(store, "readwrite").objectStore(store).delete(key));
}

async function idbAll<T>(db: IDBDatabase, store: string): Promise<T[]> {
  return reqToPromise(db.transaction(store, "readonly").objectStore(store).getAll());
}

async function withUserDb<T>(fn: (db: IDBDatabase) => Promise<T>): Promise<T | undefined> {
  const name = offlineStoreName();
  if (!name) return undefined;
  const db = await openDb(name);
  try {
    return await fn(db);
  } finally {
    db.close();
  }
}

// --- JSON store (used by api() as the offline fallback for GET requests) ---

export async function offlineJsonGet(path: string): Promise<unknown | undefined> {
  return withUserDb(async (db) => {
    const rec = await idbGet<{ path: string; body: unknown }>(db, "json", path);
    return rec?.body;
  });
}

/** Refresh a stored JSON response after a successful online GET (automatic
 * updates of online modifications for the offline copy). Only paths that are
 * part of a downloaded package are tracked, so arbitrary GETs are never cached. */
export async function offlineJsonPutIfTracked(path: string, body: unknown): Promise<void> {
  await withUserDb(async (db) => {
    const rec = await idbGet<{ path: string }>(db, "json", path);
    if (rec) await idbPut(db, "json", { path, body, storedAt: Date.now() });
  });
}

// --- Package queries -------------------------------------------------------

export async function listPackages(): Promise<OfflinePackage[]> {
  return (await withUserDb((db) => idbAll<OfflinePackage>(db, "packages"))) ?? [];
}

/** Libraries visible offline: only those with at least one downloaded score,
 * with score_count = number of downloaded scores (the online count needs the API). */
export async function offlineLibraries(): Promise<Library[]> {
  const packages = await listPackages();
  const raw = (await offlineJsonGet("/libraries")) as Library[] | undefined;
  if (!raw) return [];
  const counts = new Map<string, number>();
  for (const p of packages) counts.set(p.libraryId, (counts.get(p.libraryId) ?? 0) + 1);
  return raw
    .filter((l) => counts.has(l.id))
    .map((l) => ({ ...l, score_count: counts.get(l.id) ?? 0 }));
}

export async function offlineLibrary(id: string): Promise<Library | undefined> {
  return (await offlineJsonGet(`/libraries/${id}`)) as Library | undefined;
}

/** Downloaded scores of a library, as full Score objects, sorted by title. */
export async function offlineScores(libraryId: string): Promise<Score[]> {
  const packages = (await listPackages()).filter((p) => p.libraryId === libraryId);
  const out: Score[] = [];
  for (const p of packages) {
    const s = (await offlineJsonGet(`/scores/${p.scoreId}`)) as Score | undefined;
    if (s) out.push(s);
  }
  out.sort((a, b) => a.title.localeCompare(b.title));
  return out;
}

// --- Background-download queue (shared with the service worker) ------------

async function enqueuePending(record: PendingRecord): Promise<void> {
  const db = await openDb(PENDING_DB);
  try {
    await idbPut(db, "pending", record);
  } finally {
    db.close();
  }
}

async function cancelPending(id: string): Promise<void> {
  const db = await openDb(PENDING_DB);
  try {
    await idbDel(db, "pending", id);
  } finally {
    db.close();
  }
}

/** Content-Length of a URL via a HEAD request, or null when unknown. */
async function headContentLength(
  url: string,
  headers: Record<string, string>,
): Promise<number | null> {
  try {
    const res = await fetch(url, { method: "HEAD", headers });
    if (!res.ok) return null;
    const len = Number(res.headers.get("content-length"));
    return Number.isFinite(len) && len > 0 ? len : null;
  } catch {
    return null;
  }
}

/** Fetch a URL while counting the body bytes as they stream through. The returned
 * Response keeps a fully readable body (for res.json() / cache.put()). */
async function fetchCounting(
  url: string,
  headers: Record<string, string>,
  onChunk: (received: number) => void,
): Promise<Response> {
  const res = await fetch(url, { headers });
  if (!res.body) return res;
  let received = 0;
  const stream = res.body.pipeThrough(
    new TransformStream<Uint8Array, Uint8Array>({
      transform(chunk, controller) {
        received += chunk.byteLength;
        onChunk(received);
        controller.enqueue(chunk);
      },
    }),
  );
  return new Response(stream, {
    status: res.status,
    statusText: res.statusText,
    headers: res.headers,
  });
}

/** The steps a download performs — executed inline by the page when online, or
 * by the service worker on a background `sync` event if the tab was closed
 * mid-download. Idempotent: same keys are written.
 *
 * `onProgress` (page-side only; the SW passes none) receives a percentage 0-100:
 * a HEAD pre-pass gives the exact byte total up front, so the percentage is
 * byte-accurate and monotonic. Items without a known size are estimated at the
 * average known size; if no size is known at all, progress falls back to the
 * item count. */
export async function performDownload(
  record: PendingRecord,
  onProgress?: (pct: number) => void,
): Promise<void> {
  const db = await openDb(record.dbName);
  try {
    const headers = { Authorization: `Bearer ${record.token}` };
    const totalItems = record.json.length + record.blobs.length;
    let totalBytes = 0;
    let unknownItems = 0;
    if (onProgress) {
      for (const u of [...record.json.map((j) => j.url), ...record.blobs]) {
        const len = await headContentLength(u, headers);
        if (len === null) unknownItems++;
        else totalBytes += len;
      }
    }
    // Estimate for the items whose size the HEAD pass could not determine.
    const estimate =
      unknownItems > 0 && totalBytes > 0 ? (totalBytes / (totalItems - unknownItems)) * unknownItems : 0;
    const grandTotal = totalBytes + estimate;
    let doneBytes = 0;
    let doneItems = 0;
    const report = (received: number) => {
      if (!onProgress) return;
      const pct =
        grandTotal > 0
          ? ((doneBytes + received) / grandTotal) * 100
          : totalItems > 0
            ? (doneItems / totalItems) * 100
            : 100;
      onProgress(Math.min(99, pct));
    };
    for (const j of record.json) {
      const res = await fetchCounting(j.url, headers, report);
      if (res.ok) await idbPut(db, "json", { path: j.path, body: await res.json(), storedAt: Date.now() });
      doneBytes += Number(res.headers.get("content-length")) || 0;
      doneItems++;
      report(0);
    }
    const cache = await caches.open(record.cacheName);
    for (const u of record.blobs) {
      const res = await fetchCounting(u, headers, report);
      if (res.ok) await cache.put(u, res);
      doneBytes += Number(res.headers.get("content-length")) || 0;
      doneItems++;
      report(0);
    }
    await idbPut(db, "packages", {
      scoreId: record.scoreId,
      libraryId: record.libraryId,
      storedAt: Date.now(),
      jsonPaths: record.json.map((j) => j.path),
      blobUrls: record.blobs,
    });
    onProgress?.(100);
  } finally {
    db.close();
  }
}

function notifyPackagesChanged(): void {
  window.dispatchEvent(new CustomEvent(PACKAGES_EVENT));
}

// --- Download / remove / clear ----------------------------------------------

/** Download one score for offline reading: metadata JSON + every downloadable
 * file + audio tracks + thumbnail + the parent library (name/cover), so the
 * score and its library remain navigable offline. */
export async function downloadScore(
  scoreId: string,
  onProgress?: (pct: number) => void,
): Promise<void> {
  const token = getToken();
  const storeName = offlineStoreName();
  if (!token || !storeName) throw new Error("not authenticated");

  const score = await api<Score>(`/scores/${scoreId}`);
  const libId = score.library_id;
  const lib = await api<Library>(`/libraries/${libId}`);

  // Exact request paths the app uses — api() falls back to these when offline.
  const json: { path: string; url: string }[] = [
    { path: "/auth/me", url: "/auth/me" },
    { path: "/soundfonts", url: "/soundfonts" },
    { path: "/libraries", url: "/libraries" },
    { path: `/libraries/${libId}`, url: `/libraries/${libId}` },
    { path: `/scores/${scoreId}`, url: `/scores/${scoreId}` },
    { path: `/scores/${scoreId}/player`, url: `/scores/${scoreId}/player` },
    { path: `/scores/${scoreId}/pdf-player`, url: `/scores/${scoreId}/pdf-player` },
    { path: `/scores/${scoreId}/playback-settings`, url: `/scores/${scoreId}/playback-settings` },
    { path: `/scores/${scoreId}/page-syncs`, url: `/scores/${scoreId}/page-syncs` },
    { path: `/scores/${scoreId}/audio-tracks`, url: `/scores/${scoreId}/audio-tracks` },
  ];

  const blobs: string[] = [];
  const options = await api<DownloadOptions>(`/scores/${scoreId}/download-options`);
  for (const o of options.options) blobs.push(`/scores/${scoreId}/files/${o.file_id}/download`);
  for (const track of score.audio_tracks)
    if (track.ready) blobs.push(`/scores/${scoreId}/audio-tracks/${track.id}/download`);
  if (score.derived_files.some((f) => f.kind === "thumbnail")) blobs.push(`/scores/${scoreId}/thumbnail`);
  if (lib.has_cover) blobs.push(`/libraries/${libId}/cover`);
  // The preferred soundfont too, so offline playback works: the player fetches
  // /soundfonts/<name> — resolve the name exactly like Player.tsx (preference
  // from the cached profile, else the default/first soundfont).
  try {
    const soundfonts = await api<SoundfontInfo[]>("/soundfonts");
    if (soundfonts.length > 0) {
      let preferred: string | null = null;
      try {
        const cachedUser = JSON.parse(localStorage.getItem("lemoncello_user") ?? "null") as {
          preferences?: { soundfont?: string };
        } | null;
        preferred = cachedUser?.preferences?.soundfont ?? null;
      } catch {
        // no cached profile: fall back to the default soundfont
      }
      const name = soundfonts.some((s) => s.name === preferred) ? (preferred as string) : soundfonts[0].name;
      blobs.push(`/soundfonts/${encodeURIComponent(name)}`);
    }
  } catch {
    // soundfont list unavailable: the package is still usable, just without audio
  }

  const record: PendingRecord = {
    id: scoreId,
    dbName: storeName,
    cacheName: storeName,
    token,
    scoreId,
    libraryId: libId,
    json,
    blobs,
  };
  // Queue first: if the tab closes mid-download, the SW completes it on sync.
  await enqueuePending(record);
  try {
    const reg = await navigator.serviceWorker?.getRegistration();
    const sync = (reg as unknown as { sync?: { register(tag: string): Promise<void> } })?.sync;
    await sync?.register(SYNC_TAG);
  } catch {
    // Background Sync unsupported (e.g. Firefox): the inline download still runs.
  }
  await performDownload(record, onProgress);
  await cancelPending(scoreId);
  notifyPackagesChanged();
}

/** Manual package deletion: removes the manifest, the stored JSON and the
 * cached files of one score. */
export async function removeScore(scoreId: string): Promise<void> {
  await withUserDb(async (db) => {
    const pkg = await idbGet<OfflinePackage>(db, "packages", scoreId);
    if (!pkg) return;
    const cache = await caches.open(offlineStoreName() ?? "");
    for (const u of pkg.blobUrls) await cache.delete(u);
    for (const p of pkg.jsonPaths) await idbDel(db, "json", p);
    await idbDel(db, "packages", scoreId);
  });
  await cancelPending(scoreId);
  notifyPackagesChanged();
}

/** Profile-page action: delete ALL offline data of the current user. */
export async function clearAllOffline(): Promise<void> {
  const name = offlineStoreName();
  if (name) {
    indexedDB.deleteDatabase(name);
    await caches.delete(name);
    // Drop this user's entries from the shared background-download queue.
    const db = await openDb(PENDING_DB);
    try {
      const records = await idbAll<PendingRecord>(db, "pending");
      for (const r of records) if (r.dbName === name) await idbDel(db, "pending", r.id);
    } finally {
      db.close();
    }
  }
  notifyPackagesChanged();
}

// --- Connectivity status ------------------------------------------------------

// navigator.onLine alone is unreliable (some mobile browsers keep reporting
// true in airplane mode), so it is combined with the outcome of real fetches:
// any network-level failure marks the app offline until a fetch succeeds again.
const ONLINE_STATUS_EVENT = "lemoncello-online-status";
let fetchFailed = false;

/** Called by api()/apiBlob() on every fetch outcome. */
export function reportNetworkResult(ok: boolean): void {
  const failed = !ok;
  if (failed !== fetchFailed) {
    fetchFailed = failed;
    window.dispatchEvent(new Event(ONLINE_STATUS_EVENT));
  }
}

export function useOnlineStatus(): boolean {
  const [online, setOnline] = useState(navigator.onLine && !fetchFailed);
  useEffect(() => {
    const update = () => setOnline(navigator.onLine && !fetchFailed);
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    window.addEventListener(ONLINE_STATUS_EVENT, update);
    return () => {
      window.removeEventListener("online", update);
      window.removeEventListener("offline", update);
      window.removeEventListener(ONLINE_STATUS_EVENT, update);
    };
  }, []);
  return online;
}

/** Page-side offline fallback for binaries (covers, thumbnails, score files,
 * audio): reads the per-user cache directly — works even when the service
 * worker does not control this page yet. Query strings are ignored when
 * matching (the UI adds ?v=… cache-busters). */
export async function offlineBlobGet(path: string): Promise<Blob | null> {
  const name = offlineStoreName();
  if (!name || !(await caches.has(name))) return null;
  const cache = await caches.open(name);
  const res = (await cache.match(path)) ?? (await cache.match(path, { ignoreSearch: true }));
  return res ? await res.blob() : null;
}

// --- React hooks ------------------------------------------------------------

/** Live view of the downloaded packages (refreshes on local changes and when
 * the service worker reports a completed background download). */
export function useOfflinePackages(): {
  packages: Map<string, OfflinePackage>;
  refresh: () => void;
} {
  const [packages, setPackages] = useState<Map<string, OfflinePackage>>(new Map());
  const refresh = useCallback(() => {
    void listPackages().then((pkgs) => setPackages(new Map(pkgs.map((p) => [p.scoreId, p]))));
  }, []);
  useEffect(() => {
    refresh();
    const onChange = () => refresh();
    window.addEventListener(PACKAGES_EVENT, onChange);
    const onMessage = (e: MessageEvent) => {
      if (e.data?.type === "offline-sync-done") refresh();
    };
    navigator.serviceWorker?.addEventListener("message", onMessage);
    return () => {
      window.removeEventListener(PACKAGES_EVENT, onChange);
      navigator.serviceWorker?.removeEventListener("message", onMessage);
    };
  }, [refresh]);
  return { packages, refresh };
}
