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
