import { defineConfig, type ProxyOptions } from "vite";
import react from "@vitejs/plugin-react";

// The frontend and the API share URL prefixes (/libraries/...): a browser
// navigation (Accept: text/html) to a SPA route like /libraries/:id must NOT be
// proxied to the API (it would answer 401 {"detail": "Not authenticated"} and the
// browser would render that raw JSON as the page). Serve index.html instead;
// XHR/fetch calls (Accept: */* or application/json) are proxied normally.
const spaNavigationBypass: ProxyOptions["bypass"] = (req) => {
  if (req.headers.accept?.includes("text/html")) return "/index.html";
  return undefined;
};

const apiProxy = {
  target: "http://localhost:8000",
  bypass: spaNavigationBypass,
};

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/auth": apiProxy,
      "/libraries": apiProxy,
      "/scores": apiProxy,
    },
  },
});
