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

// The precache manifest contains duplicates (includeAssets + globPatterns overlap
// on logo.svg / icons / manifest.webmanifest) and Cache.addAll REJECTS duplicate
// requests — which aborted the whole SW install on Chromium. Dedupe first.
const precacheUrls = [...new Set(wbManifest.map((e) => e.url))];

function manifestHash(): string {
  const s = JSON.stringify(precacheUrls);
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
  return (h >>> 0).toString(36);
}

const PRECACHE = `lemoncello-precache-${manifestHash()}`;

// Pathnames of the precached app shell, normalized to absolute paths. Served
// cache-first: an offline PWA reload must get a COMPLETE shell (html + hashed
// js/css + icons + manifest), otherwise the page renders black. Hashed asset
// names make stale entries impossible across versions — the precache name itself
// changes with the manifest.
const PRECACHE_PATHS = new Set(precacheUrls.map((u) => new URL(u, self.location.origin).pathname));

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

async function idbGet<T>(db: IDBDatabase, store: string, key: string): Promise<T | undefined> {
  return reqToPromise(db.transaction(store, "readonly").objectStore(store).get(key));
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
    (async () => {
      // Resilient precache: cache each entry individually — one failed asset
      // (slow network, transient 404) must NOT abort the whole install, or no
      // service worker would be installed at all and offline reloads would
      // show the browser error page. Only index.html is mandatory.
      const cache = await caches.open(PRECACHE);
      const results = await Promise.allSettled(
        precacheUrls.map((u) => cache.add(u)),
      );
      const failed = results.filter((r) => r.status === "rejected").length;
      if (failed > 0)
        console.warn(`[sw] ${failed} precache entries failed; they are fetched from the network when online`);
      if (!(await cache.match("index.html")))
        throw new Error("index.html could not be precached — aborting SW install");
      await self.skipWaiting();
    })(),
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
      // autoUpdate, browser-independent: the inline register script of
      // vite-plugin-pwa v2 only calls register() — no controllerchange reload —
      // so the worker itself reloads every open window once the new precache is
      // active (skipWaiting made this SW activate immediately). Without this,
      // browsers that don't fire/handle controllerchange in an installed PWA
      // (e.g. Murena) keep serving the previous bundle until the cache is
      // manually cleared. Skipped while offline: a forced navigation with no
      // network would show the browser's offline error page.
      if (self.navigator.onLine) {
        const clients = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
        for (const client of clients) {
          try {
            await (client as WindowClient).navigate(client.url);
          } catch {
            // a client that cannot be navigated is simply reloaded on its next load
          }
        }
      }
    })(),
  );
});

// --- Fetch routing -----------------------------------------------------------

// Network attempt bounded by a timeout: in airplane mode some platforms
// (Windows/Edge) let DNS hang ~20 s before rejecting — every offline request
// would block that long before the local fallback could run. 3 s is generous
// for a LAN API and turns the hang into a fast local answer.
const NETWORK_TIMEOUT_MS = 3000;

// Circuit breaker: navigator.onLine stays TRUE in airplane mode on some
// platforms (Windows/Edge — Firefox reports false), so after one failed or
// timed-out network attempt the network is treated as down for a short
// window. Otherwise every offline request would pay the full timeout again
// (3 s each, hence the "slow" offline mode on Edge).
let networkDownUntil = 0;

function fetchWithTimeout(req: Request, ms: number): Promise<Response> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new TypeError("network timeout")), ms);
    fetch(req).then(
      (res) => {
        clearTimeout(timer);
        networkDownUntil = 0;
        resolve(res);
      },
      (err) => {
        clearTimeout(timer);
        networkDownUntil = Date.now() + 10_000;
        reject(err);
      },
    );
  });
}

function offlineResponse(): Response {
  return new Response(null, { status: 504, statusText: "Offline", headers: { [OFFLINE_HEADER]: "1" } });
}

// Every response the worker serves from a LOCAL source (precache, per-user
// cache, IndexedDB) carries this header, so the page can tell "served from
// the offline store" apart from a real network answer and keep its online
// status accurate (a 504 is already detectable by status alone).
const OFFLINE_HEADER = "X-Lemoncello-Offline";

function markOffline(res: Response): Response {
  const headers = new Headers(res.headers);
  headers.set(OFFLINE_HEADER, "1");
  return new Response(res.body, { status: res.status, statusText: res.statusText, headers });
}

/** Cached JSON of a downloaded package, served as an API response. The store
 * key is the full path including the query string (same as api()'s fallback). */
async function offlineJsonResponse(req: Request, url: URL): Promise<Response | null> {
  const sub = userIdFromRequest(req);
  if (!sub) return null;
  try {
    const db = await openDb(STORE_PREFIX + sub);
    try {
      const rec = await idbGet<{ path: string; body: unknown }>(db, "json", url.pathname + url.search);
      if (rec) {
        return new Response(JSON.stringify(rec.body), {
          headers: { "Content-Type": "application/json", [OFFLINE_HEADER]: "1" },
        });
      }
    } finally {
      db.close();
    }
  } catch {
    // no per-user store: fall through
  }
  return null;
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  // Fast path: when the platform reports offline (or the circuit breaker is
  // open), never touch the network.
  const offline = !self.navigator.onLine || Date.now() < networkDownUntil;

  // SPA navigations get the precached shell, except the denylist (OIDC chain,
  // API docs) which must reach the server.
  // Some PWA launches / browsers use destination "document" instead of mode
  // "navigate" — handle both so the offline shell is always served.
  if (req.mode === "navigate" || req.destination === "document") {
    if (NAV_DENYLIST.test(url.pathname)) return;
    event.respondWith(
      (async () => {
        // Network-first while online (also makes the browser re-check sw.js on
        // every navigation); offline or on timeout, the precached shell — try
        // both relative and absolute keys, then any cache, so a deep-link
        // navigation never shows the browser offline error page.
        if (!offline) {
          try {
            return await fetchWithTimeout(req, NETWORK_TIMEOUT_MS);
          } catch {
            // fall through to the precache
          }
        }
        const cache = await caches.open(PRECACHE);
        const hit =
          (await cache.match("index.html")) ??
          (await cache.match("/index.html")) ??
          (await caches.match("/index.html"));
        return hit ? markOffline(hit) : offlineResponse();
      })(),
    );
    return;
  }

  // App-shell assets (hashed JS/CSS, icons, manifest, logo): precache-first,
  // network fallback while online.
  if (PRECACHE_PATHS.has(url.pathname)) {
    event.respondWith(
      (async () => {
        const cache = await caches.open(PRECACHE);
        const cached = (await cache.match(req)) ?? (await cache.match(req, { ignoreSearch: true }));
        // Cache-first hit while online: a plain cache hit, NOT proof of
        // offline (assets don't drive the online flag, but keep it honest).
        if (cached) return offline ? markOffline(cached) : cached;
        try {
          const fresh = await fetchWithTimeout(req, NETWORK_TIMEOUT_MS);
          if (fresh.ok) await cache.put(req, fresh.clone());
          return fresh;
        } catch {
          return offlineResponse();
        }
      })(),
    );
    return;
  }

  // Soundfonts are immutable API files: CacheFirst (M11 rule), then the
  // per-user copy downloaded with an offline package, then 504.
  if (url.pathname.startsWith("/soundfont")) {
    event.respondWith(
      (async () => {
        const cache = await caches.open(SOUNDFONTS_CACHE);
        const cached = await cache.match(req);
        // CacheFirst hit: only an offline marker when we actually are offline —
        // the player loads the soundfont via apiBlob, so an unconditional
        // marker would wrongly show the "offline" badge while online.
        if (cached) return offline ? markOffline(cached) : cached;
        if (!offline) {
          try {
            const fresh = await fetchWithTimeout(req, NETWORK_TIMEOUT_MS);
            if (fresh.ok) await cache.put(req, fresh.clone());
            return fresh;
          } catch {
            // offline fallback below
          }
        }
        const sub = userIdFromRequest(req);
        if (sub) {
          const userCache = await caches.open(STORE_PREFIX + sub);
          const hit =
            (await userCache.match(req)) ?? (await userCache.match(req, { ignoreSearch: true }));
          if (hit) return markOffline(hit);
        }
        return offlineResponse();
      })(),
    );
    return;
  }

  // M12: downloaded binaries — network-first from the per-user cache while
  // online, cache copy when offline. Not downloaded → plain network
  // (504 offline), never cached.
  if (OFFLINE_BLOB_RE.test(url.pathname)) {
    const sub = userIdFromRequest(req);
    if (!sub) return;
    const cacheName = STORE_PREFIX + sub;
    event.respondWith(
      (async () => {
        const cache = await caches.open(cacheName);
        // The UI appends ?v=… cache-busters to thumbnail/cover URLs: match with
        // ignoreSearch as a fallback so those still hit the downloaded copy.
        const cached = (await cache.match(req)) ?? (await cache.match(req, { ignoreSearch: true }));
        if (!cached) {
          if (offline) return offlineResponse();
          try {
            return await fetchWithTimeout(req, NETWORK_TIMEOUT_MS);
          } catch {
            return offlineResponse();
          }
        }
        if (offline) return markOffline(cached);
        try {
          const fresh = await fetchWithTimeout(req, NETWORK_TIMEOUT_MS);
          if (fresh.ok) {
            await cache.put(req, fresh.clone());
            return fresh;
          }
          // 401/403/5xx (e.g. expired JWT): the downloaded copy is better
          // than an error while the app is still open. The server IS
          // reachable, so no offline marker.
          return cached;
        } catch {
          return markOffline(cached);
        }
      })(),
    );
    return;
  }

  // Everything else: JSON API GETs. Offline (or network timeout), serve the
  // downloaded copy from the per-user IndexedDB so the page gets an instant
  // answer instead of waiting for the network to fail; otherwise 504.
  event.respondWith(
    (async () => {
      if (!offline) {
        try {
          return await fetchWithTimeout(req, NETWORK_TIMEOUT_MS);
        } catch {
          // fall through to the offline store
        }
      }
      return (await offlineJsonResponse(req, url)) ?? offlineResponse();
    })(),
  );
});

// --- Background downloads ----------------------------------------------------

self.addEventListener("sync", (event) => {
  // SyncEvent is not in the TS webworker lib this project compiles against.
  const syncEvent = event as unknown as { tag: string; waitUntil(p: Promise<unknown>): void };
  if (syncEvent.tag === SYNC_TAG) syncEvent.waitUntil(processPending());
});
