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

export default defineConfig({
  plugins: [
    react(),
    // M11 — installable PWA shell: manifest + static service worker, no business
    // logic (no IndexedDB, no score package — that is M12). The SW precaches only
    // the app shell; API calls pass through untouched (default network-only), so
    // the SW can never serve stale auth/scores. Soundfonts are immutable files
    // served by the API: CacheFirst is safe for them.
    VitePWA({
      strategies: "generateSW",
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
      workbox: {
        // Precache the whole shell, alphaTab/PDF.js assets included (the alphaTab
        // worker, worklet and Bravura font are copied to public/assets by
        // scripts/copy-alphatab-assets.mjs; they must work under the SW in prod).
        globPatterns: ["**/*.{js,css,html,svg,png,ico,webmanifest,woff2,woff,otf,wasm,mjs}"],
        maximumFileSizeToCacheInBytes: 6 * 1024 * 1024,
        navigateFallback: "/index.html",
        // Navigations that must reach the server, never the SPA shell:
        // the OIDC redirect chain and the API docs. Everything else that is a
        // navigation gets the shell, exactly like the dev proxy / nginx rule.
        navigateFallbackDenylist: [/^\/(auth\/oidc|docs|openapi\.json|redoc|health)(\/|$)/],
        runtimeCaching: [
          {
            urlPattern: ({ url }) => url.pathname.startsWith("/soundfont"),
            handler: "CacheFirst",
            options: {
              cacheName: "lemoncello-soundfonts",
              expiration: { maxEntries: 10, maxAgeSeconds: 30 * 24 * 60 * 60 },
            },
          },
        ],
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
