# M12 verification guide — Read-only offline downloads

M12 delivers explicit, per-score, read-only offline packages on top of the M11 PWA
shell: a toggle icon on each score card downloads the score (files, audio, thumbnail,
metadata, parent library) into a per-user store; offline, the app stays navigable over
the downloaded content only. PWA installation and the service worker still require a
secure context (user HTTPS in production, `localhost` for dev/preview).

## What M12 delivers

### Frontend (`frontend/`)

- `src/offline.ts` — the offline core:
  - Per-user namespacing by the JWT `sub`: IndexedDB `lemoncello-offline-<user id>`
    (stores `packages`, `json`) and Cache API cache of the same name. The pending
    background-download queue lives in a shared `lemoncello-offline-pending` DB.
  - `downloadScore()` assembles one package: JSON (`/auth/me`, `/soundfonts`,
    `/libraries`, `/libraries/{id}`, `/scores/{id}`, `/scores/{id}/player`,
    `/scores/{id}/pdf-player`, `/scores/{id}/playback-settings`,
    `/scores/{id}/page-syncs`) + binaries (every `download-options` file, ready
    audio tracks, thumbnail, library cover). The package is queued for background
    sync **before** the inline download, so a closed tab is completed by the SW.
  - `removeScore()` (manual package deletion), `clearAllOffline()` (profile button),
    `useOnlineStatus()`, `useOfflinePackages()`.
- `public/sw.ts` (injectManifest, hand-rolled — no workbox imports, no new dependency;
  built to `dist/sw.js`): precaches the shell (`self.__WB_MANIFEST`), SPA navigation
  fallback with the M11 denylist, soundfonts CacheFirst, `skipWaiting`/`clients.claim`
  (autoUpdate unchanged), plus the M12 fetch handler: downloaded binary URLs are
  served **network-first** from the per-user cache (fresh online, cached offline);
  URLs not in the cache pass through and are never cached. A `sync` event completes
  pending packages and notifies open tabs (`offline-sync-done`).
- `src/api.ts` — GET requests fall back to the IndexedDB copy on network failure
  (`isNetworkError`); successful GETs refresh tracked copies (automatic updates);
  a 401 with a token present drops it and redirects to `/login` (reconnection flow).
- `src/auth.tsx` — boot keeps the session on network failure via the cached profile
  (`lemoncello_user` in localStorage); only a real 401 clears it.
- UI: `OfflineToggle` on every score card (grid + list); offline, the ⋮ menu is
  hidden and only the toggle remains — clicking it removes the package, the card
  disappears, and an emptied library navigates back to `/`; the top bar shows a
  « Mode hors ligne » badge left of the user name; home/library pages read from the
  offline store when the API is unreachable (only libraries with downloaded scores,
  only downloaded scores inside); empty offline cache → « Aucune partition disponible
  hors ligne »; the profile page has a « delete all offline scores » button.
  - `vite.config.ts`: `strategies: "injectManifest"`, `filename: "sw.ts"` (v2
    convention: source in `public/sw.ts`); `tsconfig.json` includes `public/sw.ts`.
  - `offline.*` strings in all 12 locales.

### User decision (deviation from the roadmap, documented)

The roadmap's "purged at logout" criterion is deliberately **not** applied: logout
keeps the offline data on the device, still locked to the account (per-user
namespacing). The profile-page button provides the manual wipe for shared devices.

### Docs

- README feature bullet (M12 moved out of « Future versions »), `architecture.md`
  §2.8 delivered design, this guide.

## Verification commands

All from the repository root unless noted.

### Step 0 — quality gate

```bash
uv run ruff check && uv run ruff format --check && uv run pytest
# expect: All checks passed! / files already formatted / 354 passed, 1 deselected
cd frontend && pnpm build
# expect: i18n OK (12 locales in sync), tsc clean, vite build OK,
# PWA injectManifest: precache ~26 entries, dist/sw.js generated (contains
# lemoncello-offline- and skipWaiting), dist/manifest.webmanifest unchanged
```

### Step 1 — build artifacts

```bash
cd frontend && pnpm build
grep -c "lemoncello-offline-" dist/sw.js     # > 0 (per-user cache + sync logic)
grep -c skipWaiting dist/sw.js               # present (autoUpdate)
ls dist/sw.js dist/manifest.webmanifest
```

### Step 2 — production preview (localhost = secure context)

`pnpm dev` registers no service worker (M11 rule, unchanged) — test on a prod build:

```bash
# terminal 1 — the API
uv run uvicorn lemoncello.api:app --host 127.0.0.1 --port 8000
# terminal 2 — the production build
cd frontend && pnpm build && pnpm preview --host 127.0.0.1 --port 4173
# open http://127.0.0.1:4173 in Chrome/Edge
```

> WSL/DrvFs reminder: file watchers do not fire on `/mnt/c`. After any code change:
> rebuild, restart `pnpm preview`, hard-refresh (Ctrl+Shift+R).

1. **SW active**: DevTools → Application → Service Workers — `sw.js` activated;
   Cache Storage shows the precache. Log in, open a library.
2. **Download a score** (the toggle icon is visible **only in the installed PWA** —
   in a plain browser tab it is hidden, exactly opposite to the « Install » menu
   entry; install the app first via the user menu, or emulate standalone with
   DevTools → Application → display-mode): click the offline toggle icon on a score
   card → the icon
   becomes highlighted. DevTools → Application → Cache Storage →
   `lemoncello-offline-<user id>` appears with the score files; IndexedDB →
   `lemoncello-offline-<user id>` shows the `packages` + `json` entries.
3. **Offline reading**: DevTools → Network → Offline, then reload:
   - the shell loads, the top bar shows the « Offline mode » badge, the session is
     kept (user name still shown);
   - home shows only the library(ies) containing downloaded scores; opening the
     library shows only the downloaded score(s);
   - open the downloaded score → notation/PDF player renders and plays (files from
     the SW cache, JSON from IndexedDB); the ⋮ menu is gone, only the toggle icon
     remains; upload/edit buttons are hidden;
   - a deep link to a non-downloaded score shows the offline-unavailable state.
4. **Automatic updates**: back online (Network → Offline off), open the downloaded
   score once → the SW refetches the files (network-first) and `api()` refreshes
   the stored JSON; edit the score title online, reload the page, go offline again
   → the new title is shown.
5. **Manual deletion**: online, click the toggle on a downloaded score → the
   package, JSON and cached files are removed. Offline, click the toggle on the
   last downloaded score of a library → the card disappears and the app navigates
   back home (the library disappears); with an empty cache, home shows
   « Aucune partition disponible hors ligne ».
6. **Session flows**: offline with a valid token, reload → still logged in. Expire
   the JWT (or wait), go back online → the next API call 401s and the app lands on
   the login page. Log out offline → nothing is purged: log back in as the same
   user → the packages are still there; log in as another user → no offline data
   is visible. Profile page → « Delete all offline scores » → IndexedDB + cache
   gone.
7. **Background download**: start a download on a large score and close the tab
   immediately; reopen later (online) → the `sync` event completes the package
   (visible in Cache Storage / IndexedDB without any click).

### Step 3 — deployment configs unchanged

`scripts/install.sh` / `scripts/docker-nginx-site.conf` still serve `sw.js` and
`manifest.webmanifest` with `Cache-Control: no-cache` — the filename is unchanged.

## Validation criteria mapping

- [x] A user can explicitly download one score and read its files and visible
      annotations offline — step 2.2/2.3 (annotations do not exist yet — M13;
      the package structure leaves room for them).
- [x] Downloaded data is isolated between users and purged at logout — **deviation,
      user decision**: isolation enforced via the JWT `sub` namespacing (step 2.6,
      second account sees nothing); logout does NOT purge, the profile button wipes
      manually. Documented in `architecture.md` §2.8 and the CHANGELOG.
- [x] An expired JWT triggers the online reconnection flow — step 2.6 (401 → token
      dropped → `/login`).
- [x] Manual package deletion removes the downloaded data — step 2.5.
- [x] Online modifications are automatically reflected in the downloaded data, and
      a background download can complete and be read offline — step 2.4/2.7.
- [x] No offline modification is introduced (read-only: write UI hidden offline,
      writes fail server-side anyway) and the complete global quality gate remains
      green — step 0.

## Notes and limits

- **PWA auto-update (fix)**: vite-plugin-pwa v2's inline register script only calls
  `register()` — there is no `controllerchange` reload in the page. The service
  worker itself therefore reloads every open window on `activate` (after
  `skipWaiting` + `clients.claim`, `clients.matchAll({type:"window"})` +
  `client.navigate(...)`), which makes the autoUpdate browser-independent (observed
  broken on Murena /e/OS: the old bundle kept being served until the cache was
  cleared). Additionally, the bundle embeds the app version (`VITE_APP_VERSION` from
  `pyproject.toml`) and, at boot, compares it with `GET /health`: on mismatch it
  calls `registration.update()`, so the next SW activation reloads the app onto the
  fresh bundle.
- Background Sync is Chromium-only; on Firefox the inline download still works, a
  tab closed mid-download is simply not resumed automatically.
- `navigator.onLine` can lie; data-level offline handling keys on actual fetch
  failures (api fallback + query fallbacks), the badge uses online/offline events.
- The per-user cache is keyed on the JWT `sub`; the SW reads it from the
  `Authorization` header, so cached files are never served to another account.
- Translations of the new `offline.*` strings are AI-generated, like the rest of the
  dictionaries, and need review.
