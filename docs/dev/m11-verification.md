# M11 verification guide — Installable PWA shell

M11 delivers an installable application shell, independent of the business model:
web app manifest, icons, and a **static** service worker, plus application update
management and an in-app install affordance. No score package and no business
IndexedDB schema exist at this stage (that is M12). PWA installation and the
service worker require a **secure context**: user-provided HTTPS in production,
`localhost` for development. The reverse proxy and TLS remain the user's
responsibility — the project adds no proxy or TLS configuration.

## What M11 delivers

### Frontend (`frontend/`)

- `vite-plugin-pwa` 2.x (Workbox 7, `generateSW`, `registerType: "autoUpdate"` —
  **user decision after manual tests**: open tabs reload automatically when the
  new SW activates, so no update toast is needed)
  configured in `vite.config.ts`:
  - **Manifest** (`dist/manifest.webmanifest`, injected `<link rel="manifest">`):
    `display: "standalone"`, `start_url`/`scope: "/"`, `theme_color` and
    `background_color` `#14161a` (the app dark background), icons
    `icon-192.png`, `icon-512.png`, `icon-maskable-512.png`.
  - **Icons** generated from `public/logo.svg` by
    `scripts/generate-pwa-icons.mjs` (sharp; wired into `predev`/`prebuild` like
    `copy-alphatab-assets.mjs`, outputs committed under `public/icons/`):
    192/512 PNG for the installability criteria, a maskable 512 (logo at 80% on
    the full-bleed background so OS masks never crop it), and
    `apple-touch-icon.png` (180×180) referenced from `index.html` together with
    the `apple-mobile-web-app-*` / `mobile-web-app-capable` meta tags.
  - **Service worker** (`dist/sw.js` + hash-named `workbox-*.js`): precaches the
    whole shell (27 entries, ~9 MB — including the alphaTab worker/worklet,
    `pdf.worker.min.mjs` and the Bravura font, so alphaTab/PDF.js assets and
    their workers are served by the SW in production); `navigateFallback:
    /index.html` with a denylist for the navigations that must reach the server
    (`/auth/oidc/*`, `/docs`, `/openapi.json`, `/redoc`, `/health`); one
    runtime rule: `/soundfont*` → CacheFirst (immutable files served by the
    API). **API calls are never cached** (no runtime rule → network pass-through),
    so the SW can never serve stale auth/scores/business data. `skipWaiting` +
    `clients.claim` (autoUpdate): when the browser picks up a new `sw.js`, the new
    SW activates immediately and the injected script reloads open tabs on
    `controllerchange`.
  - `devOptions.enabled: false`: no SW in `pnpm dev`; the SW is exercised via
    `pnpm preview` / production (localhost is a secure context).
- `src/pwa.tsx`:
  - No toast component (user decision): with `registerType: "autoUpdate"` open
    tabs reload by themselves when the new SW activates, and the offline-ready
    toast was removed too — the SW registration is done by the inline script
    injected at build time (`injectRegister: "auto"`), no hook needed.
  - `useInstallPrompt` + `InstallHelpModal` — a « Install » entry in the **user
    menu** (just above « Sign out »), shown only in production builds when the app
    runs in a browser tab (`display-mode: standalone|minimal-ui|fullscreen|window-controls-overlay`
    all false and `navigator.standalone !== true`); it disappears once the app
    is installed (`appinstalled` / standalone display-mode). On Chromium-based
    browsers (Chrome/Edge/Opera) the captured `beforeinstallprompt` event makes
    the click trigger the native install dialog; anywhere else (Safari iOS/macOS,
    Firefox, or criteria not met) the click opens a modal with the detected
    browser's manual steps (iOS: Share → « Add to Home Screen »; macOS Safari:
    File → « Add to Dock »; Firefox Windows: the « Add tab to taskbar » button
    on the URL bar; Firefox Linux/macOS: PWAsForFirefox; Chromium: install icon
    in the address bar / browser menu; generic fallback).
  - UI strings under `pwa.*` in all 12 locales (dynamic domain `pwa.help.*`
    declared in `scripts/check-i18n-keys.mjs`).

### Deployment

- `scripts/docker-nginx-site.conf` and the nginx heredoc in `scripts/install.sh`:
  `location = /sw.js` and `location = /manifest.webmanifest` served with
  `Cache-Control: no-cache` — the browser's SW update check relies on a fresh
  `sw.js` (its HTTP cache is otherwise bypassed for at most 24 h).
  `workbox-*.js` is hash-named and keeps the default caching.

### Docs

- README: the PWA moves from « Future versions » to the feature list, with the
  HTTPS prerequisite stated. `docs/dev/architecture.md` §3.6 now says the
  user-provided HTTPS requirement applies from M11.

## Verification commands

All from the repository root unless noted.

### Step 0 — quality gate

```bash
uv run ruff check && uv run ruff format --check && uv run pytest
# expect: All checks passed! / 74 files already formatted / 354 passed, 1 deselected
cd frontend && pnpm build
# expect: i18n OK (12 locales in sync, 247 base keys), tsc clean, vite build OK,
# PWA: precache 27 entries, dist/sw.js + dist/workbox-*.js + dist/manifest.webmanifest generated
```

### Step 1 — build artifacts

```bash
cd frontend && pnpm build
ls dist/sw.js dist/manifest.webmanifest dist/workbox-*.js dist/icons/
cat dist/manifest.webmanifest   # standalone, icons 192/512/maskable, theme #14161a
grep -o 'denylist:\[[^]]*\]' dist/sw.js   # /^\/(auth\/oidc|docs|openapi\.json|redoc|health)(\/|$)/
grep -c skipWaiting dist/sw.js            # present (autoUpdate)
```

### Step 2 — production preview (localhost = secure context)

`pnpm dev` does NOT register the service worker (M11 disables it in dev:
`devOptions.enabled: false`, and the install button is gated on production
builds) — PWA features are tested on a production build via `pnpm preview`,
which also proxies the API to `127.0.0.1:8000` exactly like dev:

```bash
# terminal 1 — the API (same as for `pnpm dev`)
uv run uvicorn lemoncello.api:app --host 127.0.0.1 --port 8000
# terminal 2 — the production build
cd frontend && pnpm build && pnpm preview --host 127.0.0.1 --port 4173
# open http://127.0.0.1:4173 in Chrome/Edge
```

> WSL/DrvFs reminder: file watchers do not fire on `/mnt/c`. After any code
> change: rebuild, restart `pnpm preview`, and hard-refresh the browser
> (Ctrl+Shift+R), otherwise stale modules are served from cache.

1. **Manifest**: DevTools → Application → Manifest — name Lemoncello,
   display standalone, the 3 icons listed, theme color shown. No console error.
2. **Service worker**: DevTools → Application → Service Workers — `sw.js`
   registered and activated; Cache Storage shows the precache (shell + assets,
   including `alphaTab.worker-*.js`, `pdf.worker.min-*.mjs`, Bravura fonts).
3. **Install**: open the user menu (top right) → the « Install » entry appears
   (logged in, browser mode, app not installed). Click → the native install
   dialog opens (Chromium). Install → the app opens in a standalone window
   without browser chrome; the menu entry disappears (`appinstalled` +
   display-mode). On Firefox/Safari, clicking opens the modal with the matching
   instructions.
4. **Offline shell**: with the app open, DevTools → Network → Offline, then
   reload → the app shell still loads (login page renders); API calls fail
   gracefully (the UI shows its usual loading/error states — business data is
   NOT cached at M11, by design).
5. **alphaTab/PDF.js under the SW**: log in, open a converted score → notation
   renders and **audio plays** (alphaSynth WASM worker + soundfont served via
   the API CacheFirst rule); open a PDF score → PDF.js renders pages and its
   worker loads (no 404/failed worker in the console).
6. **Update flow** (automatic, user decision): in a second terminal, change any
   source string (e.g. a label in `src/locales/fr.ts`), `pnpm build`, restart
   `pnpm preview`, go back to the first tab and reload once (or DevTools →
   Application → Service Workers → « Update ») so the browser picks up the
   new `sw.js` → the new SW installs, `skipWaiting` + `clients.claim` activate it,
   and the tab **reloads by itself** (controllerchange) → the new version is
   served (check the changed label). No toast: verified manually in Firefox and
   Edge — after Ctrl+Shift+R the menu already showed the new string.
7. **SPA deep links + SSO chain**: reload on `/libraries/<id>` → the shell is
   served by the SW (no API 401 page); `/docs` still reaches the API (denylist);
   `/auth/oidc/login` still redirects to the IdP (denylist).

### Step 3 — deployment configs

```bash
bash -n scripts/install.sh                 # syntax OK
# nginx site (Docker channel) validated with: nginx -t on a wrapper including
# scripts/docker-nginx-site.conf — the = /sw.js and = /manifest.webmanifest
# locations with Cache-Control: no-cache must appear.
# After a real deployment: curl -sI https://<host>/sw.js | grep -i cache-control
# → expect: no-cache (same for /manifest.webmanifest); /assets/* stays immutable.
```

## Validation criteria mapping

- [x] The app can be installed behind a user-provided HTTPS reverse proxy with
      the expected manifest and icons — steps 2.1/2.3 (localhost preview stands
      in for HTTPS; in production the same flow runs behind the user's proxy).
- [x] The static service worker serves the shell and assets, and an application
      update is managed correctly — steps 2.2/2.4/2.6 (autoUpdate: open tabs
      reload automatically when the new SW activates — user decision).
- [x] The documentation states the external HTTPS/reverse-proxy prerequisite and
      the unavailability of PWA features without HTTPS; no proxy or TLS
      configuration is added to the application — README feature bullet,
      `architecture.md` §2.7/§3.6, this guide's header. Only `Cache-Control:
      no-cache` for `sw.js`/manifest is added to the two nginx site configs
      (caching policy, not TLS/proxy logic).
- [x] alphaTab/PDF.js assets and workers work in the production build with the
      service worker enabled — step 2.5 (their worker/worklet/font files are
      part of the SW precache; soundfonts are CacheFirst).
- [x] No score package and no business IndexedDB schema are introduced; the
      complete global quality gate remains green — step 0; the SW has no
      IndexedDB code and no runtime rule touches API paths.

## Notes and limits

- **Secure context**: without HTTPS (production), no service worker and no
  install prompt — by platform design, not by choice. `localhost` (dev/preview)
  is a secure context, which is why step 2 works without certificates.
- **iOS**: WebKit never fires an install prompt (WONTFIX) — installation is
  manual (Share → « Add to Home Screen »; Chrome/Edge on iOS ≥ 16.4 also offer
  it); the modal shows those steps. `apple-touch-icon` + the Apple meta tags
  cover the home-screen icon and standalone mode.
- **Firefox**: no `beforeinstallprompt` ever. The built-in web-apps install
  (address-bar icon) exists on **Windows only** (Firefox ≥ 143, ≥ 150 from the
  Microsoft Store); on **Linux/macOS the icon does not exist** — the modal then
  points to the PWAsForFirefox extension (the two cases are detected from the UA:
  `pwa.help.firefoxWin` vs `pwa.help.firefoxOther`). Chrome 157+ additionally
  exposes `navigator.install()`; the app sticks to the standard
  `beforeinstallprompt` path.
- **Update visibility**: a deployed change reaches users on their next
  navigation after the browser revalidates `sw.js` (no-cache → immediate; the
  platform's 24 h HTTP-cache bypass is the worst-case floor). With
  `autoUpdate`, an already-open tab reloads itself once when the new SW
  activates (controllerchange), so the new version applies without any click.
- The « Install » menu entry is hidden in `pnpm dev` (no SW there) and never shows
  when the app already runs standalone.
- Translations of the new `pwa.*` strings are AI-generated, like the rest of the
  dictionaries, and need review.
