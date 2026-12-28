/// <reference lib="webworker" />
/**
 * M12 service worker (injectManifest — hand-rolled, no workbox imports so the
 * build needs no new dependency).
 *
 * M11 behavior preserved: precache the app shell (self.__WB_MANIFEST), SPA
 * navigation fallback to index.html (denylist: OIDC chain + API docs), sound-
 * fonts CacheFirst, skipWaiting + clients.claim (autoUpdate: open tabs reload
 * on controllerchange via the injected register script).
 *
 * M12 addition — read-only offline packages: binary file requests (score files,
 * audio tracks, thumbnails, library covers) are served from the per-user cache
 * `lemoncello-offline-<sub>` (sub = user id, read from the JWT in the
 * Authorization header) with a network-first strategy: online, fresh files are
 * fetched and the cache refreshed (automatic updates); offline, the downloaded
 * copy is served. Requests NOT in the cache are passed through and never
 * cached, so a merely viewed score never becomes "available offline".
 *
 * Background downloads: the page queues a pending record (shared IndexedDB
 * `lemoncello-offline-pending`) before downloading; on a `sync` event the worker
 * completes any pending package and notifies open tabs.
 */

declare const self: ServiceWorkerGlobalScope;

// workbox injectManifest replaces the single `self.__WB_MANIFEST` literal below
// with the precache manifest at build time — keep exactly one occurrence.
const wbManifest = (self as unknown as Record<string, { url: string; revision: string | null }[]>)[
  "__WB_MANIFEST"
];

const NAV_DENYLIST = /^\/(auth\/oidc|docs|openapi\.json|redoc|health)(\/|$)/;
const SOUNDFONTS_CACHE = "lemoncello-soundfonts";
const STORE_PREFIX = "lemoncello-offline-";
const PENDING_DB = "lemoncello-offline-pending";
const SYNC_TAG = "lemoncello-offline-download";

const OFFLINE_BLOB_RE =
  /^\/scores\/[^/]+\/(files\/[^/]+\/download|audio-tracks\/[^/]+\/download|thumbnail)$|^\/libraries\/[^/]+\/cover$/;

function manifestHash(): string {
  const s = JSON.stringify(wbManifest);
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
  return (h >>> 0).toString(36);
}

const PRECACHE = `lemoncello-precache-${manifestHash()}`;

/** `sub` claim of the Bearer JWT carried by the request, or null. */
function userIdFromRequest(request: Request): string | null {
  const auth = request.headers.get("Authorization") ?? "";
  const token = auth.startsWith("Bearer ") ? auth.slice(7) : null;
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

// --- IndexedDB helpers (pending-download queue) ------------------------------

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

function openDb(name: string): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(name, 1);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains("pending")) db.createObjectStore("pending", { keyPath: "id" });
      if (!db.objectStoreNames.contains("packages"))
        db.createObjectStore("packages", { keyPath: "scoreId" });
      if (!db.objectStoreNames.contains("json")) db.createObjectStore("json", { keyPath: "path" });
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

async function idbAll<T>(db: IDBDatabase, store: string): Promise<T[]> {
  return reqToPromise(db.transaction(store, "readonly").objectStore(store).getAll());
}

async function idbPut(db: IDBDatabase, store: string, value: unknown): Promise<void> {
  await reqToPromise(db.transaction(store, "readwrite").objectStore(store).put(value));
}

async function idbDel(db: IDBDatabase, store: string, key: string): Promise<void> {
  await reqToPromise(db.transaction(store, "readwrite").objectStore(store).delete(key));
}

/** Complete every pending package (page closed mid-download, or retry after a
 * failure): fetch JSON + blobs with the stored token, write the per-user
 * stores, then tell open tabs the package set changed. */
async function processPending(): Promise<void> {
  let records: PendingRecord[] = [];
  const pendingDb = await openDb(PENDING_DB);
  try {
    records = await idbAll<PendingRecord>(pendingDb, "pending");
  } finally {
    pendingDb.close();
  }
  for (const r of records) {
    try {
      const db = await openDb(r.dbName);
      try {
        for (const j of r.json) {
          const res = await fetch(j.url, { headers: { Authorization: `Bearer ${r.token}` } });
          if (res.ok)
            await idbPut(db, "json", { path: j.path, body: await res.json(), storedAt: Date.now() });
        }
        const cache = await caches.open(r.cacheName);
        for (const u of r.blobs) {
          const res = await fetch(u, { headers: { Authorization: `Bearer ${r.token}` } });
          if (res.ok) await cache.put(u, res);
        }
        await idbPut(db, "packages", {
          scoreId: r.scoreId,
          libraryId: r.libraryId,
          storedAt: Date.now(),
          jsonPaths: r.json.map((j) => j.path),
          blobUrls: r.blobs,
        });
      } finally {
        db.close();
      }
      const again = await openDb(PENDING_DB);
      try {
        await idbDel(again, "pending", r.id);
      } finally {
        again.close();
      }
    } catch {
      // keep the record: the next sync event retries
    }
  }
  const clients = await self.clients.matchAll({ includeUncontrolled: true });
  for (const c of clients) c.postMessage({ type: "offline-sync-done" });
}

// --- Lifecycle ---------------------------------------------------------------

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(PRECACHE)
      .then((cache) => cache.addAll(wbManifest.map((e) => e.url)))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const names = await caches.keys();
      // Old precaches are dropped; per-user offline caches are kept on purpose
      // (logout does not purge them — user decision, see offline.ts).
      await Promise.all(
        names
          .filter((n) => n.startsWith("lemoncello-precache-") && n !== PRECACHE)
          .map((n) => caches.delete(n)),
      );
      await self.clients.claim();
    })(),
  );
});

// --- Fetch routing -----------------------------------------------------------

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // SPA navigations get the precached shell, except the denylist (OIDC chain,
  // API docs) which must reach the server.
  if (req.mode === "navigate") {
    if (NAV_DENYLIST.test(url.pathname)) return;
    event.respondWith(
      caches.open(PRECACHE).then((cache) => cache.match("index.html").then((hit) => hit ?? fetch(req))),
    );
    return;
  }

  // Soundfonts are immutable API files: CacheFirst (M11 rule, unchanged).
  if (url.pathname.startsWith("/soundfont")) {
    event.respondWith(
      (async () => {
        const cache = await caches.open(SOUNDFONTS_CACHE);
        const cached = await cache.match(req);
        if (cached) return cached;
        const fresh = await fetch(req);
        if (fresh.ok) await cache.put(req, fresh.clone());
        return fresh;
      })(),
    );
    return;
  }

  // M12: downloaded binaries — network-first from the per-user cache, cache
  // fallback when offline. Not downloaded → plain network, never cached.
  if (OFFLINE_BLOB_RE.test(url.pathname)) {
    const sub = userIdFromRequest(req);
    if (!sub) return;
    const cacheName = STORE_PREFIX + sub;
    event.respondWith(
      (async () => {
        const cache = await caches.open(cacheName);
        const cached = await cache.match(req);
        if (!cached) return fetch(req);
        try {
          const fresh = await fetch(req);
          if (fresh.ok) await cache.put(req, fresh.clone());
          return fresh;
        } catch {
          return cached;
        }
      })(),
    );
    return;
  }

  // Everything else (all JSON API calls): network pass-through.
});

// --- Background downloads ----------------------------------------------------

self.addEventListener("sync", (event) => {
  // SyncEvent is not in the TS webworker lib this project compiles against.
  const syncEvent = event as unknown as { tag: string; waitUntil(p: Promise<unknown>): void };
  if (syncEvent.tag === SYNC_TAG) syncEvent.waitUntil(processPending());
});
