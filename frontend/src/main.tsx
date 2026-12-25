import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import App from "./App";
import { AuthProvider } from "./auth";
import { initI18n } from "./i18n";
import "./styles.css";

const queryClient = new QueryClient();

// Pick the instance UI language (public GET /auth/config) before the first
// render so no page ever flashes in the wrong language. Rendering still
// happens if the init fails (e.g. API unreachable): English fallback.
void initI18n().finally(() => {
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <AuthProvider>
            <App />
          </AuthProvider>
        </BrowserRouter>
      </QueryClientProvider>
    </StrictMode>,
  );
});
