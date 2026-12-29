import { readFileSync } from "node:fs";

import { defineConfig, type ProxyOptions } from "vite";
import react from "@vitejs/plugin-react";

import { VitePWA } from "vite-plugin-pwa";

// The frontend and the API share URL prefixes (/libraries/...): a browser
// navigation (Accept: text/html) to a SPA route like /libraries/:id must NOT be
// proxied to the API (it would answer 401 {"detail": "Not authenticated"} and the
// browser would render that raw JSON as the page). Serve index.html instead;
// XHR/fetch calls (Accept: */* or application/json) are proxied normally.
const spaNavigationBypass: ProxyOptions["bypass"] = (req) => {
  // The SSO flow is a full-page navigation to API routes that answer with redirects
  // (to the IdP, then back to the SPA): those must reach the API, not index.html.
  if (req.url?.startsWith("/auth/oidc/")) return undefined;
  if (req.headers.accept?.includes("text/html")) return "/index.html";
  return undefined;
};

const apiProxy = {
  target: "http://localhost:8000",
  bypass: spaNavigationBypass,
};

// The same API proxy map for `vite dev` (server) and `vite preview` (preview).
// M11: `pnpm preview` serves the PRODUCTION build (service worker active —
// localhost is a secure context) and must proxy the API exactly like dev, so
// the PWA flow (install, offline shell, updates, alphaTab/PDF.js under the SW)
// can be tested end to end locally on a prod build.
const spaProxy: Record<string, ProxyOptions> = {
  "/admin": apiProxy,
  "/auth": apiProxy,
  "/health": apiProxy,
  "/libraries": apiProxy,
  "/scores": apiProxy,
  "/soundfont": apiProxy,
  "/soundfonts": apiProxy,
};

// The backend version (single source: pyproject.toml), embedded in the bundle so
// the app can detect at boot when the API is newer than the served frontend and
// trigger a service-worker update (M12 fix — see App.tsx BrandVersion).
// Version priority: LEMONCELLO_VERSION env (Docker spa stage — the build context
// contains only frontend/, no pyproject.toml), then ../pyproject.toml (repo checkout),
// then a harmless default.
const appVersion =
  process.env.LEMONCELLO_VERSION ??
  (() => {
    try {
      return readFileSync(new URL("../pyproject.toml", import.meta.url), "utf8").match(
        /^version = "(.+)"/m,
      )?.[1];
    } catch {
      return undefined;
    }
  })() ??
  "0.0.0";

export default defineConfig({
  define: {
    "import.meta.env.VITE_APP_VERSION": JSON.stringify(appVersion),
  },
  plugins: [
    react(),
    // M11/M12 — installable PWA shell + read-only offline packages. The service
    // worker is hand-rolled (public/sw.ts, injectManifest — no workbox imports, no new
    // dependency): it precaches the app shell, falls back to index.html on SPA
    // navigations (denylist: OIDC chain + API docs), keeps soundfonts CacheFirst,
    // and serves M12 offline package files network-first from a per-user cache.
    // JSON API calls always pass through to the network (the offline JSON fallback
    // lives in the page, src/api.ts + src/offline.ts), so the SW never serves stale
    // auth/scores.
    VitePWA({
      strategies: "injectManifest",
      // v2 convention: the TS service worker lives in public/sw.ts and is
      // built to dist/sw.js (the SW filename served by nginx stays sw.js).
      filename: "sw.ts",
      // autoUpdate (user decision, after manual tests): the new SW calls
      // skipWaiting + clients.claim and the injected script reloads open tabs on
      // controllerchange — a deployed change applies on the next navigation with
      // no manual step. The update toast was removed accordingly (src/pwa.tsx).
      registerType: "autoUpdate",
      // "inline" (not "auto"): with "auto", importing virtual:pwa-register switches
      // injection off — and src/pwa.tsx no longer imports it (no toast), so the
      // registration must be forced inline or the SW would never register.
      injectRegister: "inline",
      includeAssets: ["logo.svg", "icons/*.png"],
      manifest: {
        name: "Lemoncello",
        short_name: "Lemoncello",
        description: "Self-hosted score library, reader and playback server",
        theme_color: "#14161a",
        background_color: "#14161a",
        display: "standalone",
        start_url: "/",
        scope: "/",
        icons: [
          { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" },
          { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png" },
          {
            src: "/icons/icon-maskable-512.png",
            sizes: "512x512",
            type: "image/png",
            purpose: "maskable",
          },
        ],
      },
      injectManifest: {
        // Precache the whole shell, alphaTab/PDF.js assets included (the alphaTab
        // worker, worklet and Bravura font are copied to public/assets by
        // scripts/copy-alphatab-assets.mjs; they must work under the SW in prod).
        globPatterns: ["**/*.{js,css,html,svg,png,ico,webmanifest,woff2,woff,otf,wasm,mjs}"],
        maximumFileSizeToCacheInBytes: 6 * 1024 * 1024,
      },
      // No service worker in `pnpm dev` (the SW is exercised via `pnpm preview`,
      // where localhost is a secure context).
      devOptions: { enabled: false },
    }),
  ],
  // alphaTab is already ESM and references its alphaSynth WASM worker via
  // new Worker(new URL("./alphaTab.worker.mjs", import.meta.url)): the dep
  // optimizer must NOT pre-bundle it, or the worker file 404s in dev mode
  // ("The file does not exist at .../deps/alphaTab.worker.mjs?worker_file...").
  optimizeDeps: {
    exclude: ["@coderline/alphatab"],
  },
  build: {
    assetsInlineLimit: (filePath) => {
      // alphaTab's audio worklet is referenced via
      // `new URL("./alphaTab.worklet.mjs", import.meta.url)` and passed to
      // `audioWorklet.addModule()`. Vite does not recognize that pattern as a
      // worker, so it treats the file as a plain asset — and inlines it as a
      // data: URL (it is ~1.5 KB, under the default 4 KB limit). The worklet
      // starts with `import "./alphaTab.core.mjs"`, which can never resolve
      // from a data: URL: "Audio Worklet operation failed: TypeError: ... module
      // './alphaTab.core.mjs'". Emit it as a real file instead; alphaTab.core.mjs
      // is copied to public/assets/ by scripts/copy-alphatab-assets.mjs so the
      // relative import resolves next to the emitted worklet.
      if (filePath.includes("alphatab")) return false;
      return undefined;
    },
  },
  server: {
    port: 5173,
    proxy: spaProxy,
  },
  preview: {
    proxy: spaProxy,
  },
});
