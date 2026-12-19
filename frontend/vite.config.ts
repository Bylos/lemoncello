import { defineConfig, type ProxyOptions } from "vite";
import react from "@vitejs/plugin-react";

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

export default defineConfig({
  plugins: [react()],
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
    proxy: {
      "/admin": apiProxy,
      "/auth": apiProxy,
      "/health": apiProxy,
      "/libraries": apiProxy,
      "/scores": apiProxy,
      "/soundfont": apiProxy,
      "/soundfonts": apiProxy,
    },
  },
});
