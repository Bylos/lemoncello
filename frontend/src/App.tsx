import { lazy, Suspense, useEffect, useState, type ReactElement } from "react";
import { useTranslation } from "react-i18next";
import { Link, Navigate, Route, Routes, useNavigate } from "react-router-dom";
import { api } from "./api";

import { useAuth } from "./auth";

import { useOnlineStatus } from "./offline";
import Login from "./pages/Login";
import OidcCallback from "./pages/OidcCallback";
import Libraries from "./pages/Libraries";
import LibraryDetail from "./pages/LibraryDetail";
// The notation/PDF players pull in alphaTab + pdfjs (~2 MB): load them lazily so the
// login page and the rest of the app never execute their module init (a WebKit/iOS
// quirk there would otherwise blank every page, login included).
const Player = lazy(() => import("./pages/Player"));
const PdfPlayer = lazy(() => import("./pages/PdfPlayer"));

import Admin from "./pages/Admin";
import Profile from "./pages/Profile";

import { InstallHelpModal, useInstallPrompt } from "./pwa";

function RequireAuth({ children }: { children: ReactElement }) {
  const { user, loading } = useAuth();
  const { t } = useTranslation();
  if (loading) return <p className="center">{t("common.loading")}</p>;
  if (!user) return <Navigate to="/login" replace />;
  return children;
}

/** Admin-only route (M7): a non-admin gets an explicit 403 page, not a redirect. */
function RequireAdmin({ children }: { children: ReactElement }) {
  const { user, loading } = useAuth();
  const { t } = useTranslation();
  if (loading) return <p className="center">{t("common.loading")}</p>;
  if (!user) return <Navigate to="/login" replace />;
  if (user.level !== "admin")
    return (
      <main className="page">
        <p className="error">{t("app.adminOnly")}</p>
      </main>
    );
  return children;
}

/** The user name in the top bar is a button opening a contextual menu (M7):
 * Profile, Administration (admin only), Sign out. */
function UserMenu() {
  const { user, logout } = useAuth();
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const install = useInstallPrompt();
  if (!user) return null;
  return (
    <span className="menu-anchor">
      <button className="ghost user" onClick={() => setOpen((o) => !o)}>
        {user.display_name} ▾
      </button>
      {open && (
        <span className="menu">
          <button
            onClick={() => {
              setOpen(false);
              navigate("/profile");
            }}
          >
            {t("app.profile")}
          </button>
          {user.level === "admin" && (
            <button
              onClick={() => {
                setOpen(false);
                navigate("/admin");
              }}
            >
              {t("app.administration")}
            </button>
          )}
          {install.available && (
            <button
              onClick={() => {
                setOpen(false);
                void install.open();
              }}
            >
              {t("pwa.installMenu")}
            </button>
          )}
          <button
            onClick={() => {
              setOpen(false);
              logout();
            }}
          >
            {t("app.signOut")}
          </button>
        </span>
      )}
      {open && <div className="menu-backdrop" onClick={() => setOpen(false)} />}
      <InstallHelpModal open={install.showHelp} onClose={install.closeHelp} />
    </span>
  );
}

/** App version from the public GET /health (single source on the backend:
 * importlib.metadata), shown in white, normal weight, right after the site title. */
function BrandVersion() {
  const [version, setVersion] = useState<string | null>(null);
  useEffect(() => {
    // Ask the browser to re-check sw.js on every app start: the new SW then
    // activates (skipWaiting) and reloads open windows (see public/sw.ts) — this
    // is what makes the PWA pick up a new version on browsers that don't run
    // the update check reliably (e.g. Murena).
    if (import.meta.env.PROD && navigator.serviceWorker?.controller) {
      void navigator.serviceWorker
        .getRegistration()
        .then((reg) => reg?.update())
        .catch(() => {});
    }
    api<{ version: string }>("/health")
      .then((r) => {
        setVersion(r.version);
        // M12 fix: if the API is newer than this bundle, ask the service worker
        // to update — the new SW activates (skipWaiting) and force-reloads open
        // windows, so the fresh frontend is served even on browsers that don't
        // handle controllerchange in an installed PWA.
        if (
          import.meta.env.PROD &&
          r.version !== import.meta.env.VITE_APP_VERSION &&
          navigator.serviceWorker?.controller
        ) {
          void navigator.serviceWorker
            .getRegistration()
            .then((reg) => reg?.update())
            .catch(() => {});
        }
      })
      .catch(() => setVersion(null));
  }, []);
  if (!version) return null;
  return <span className="brand-version">v{version}</span>;
}

export default function App() {
  const { user } = useAuth();
  const { t } = useTranslation();
  // M12: "offline mode" indicator in the top bar, just left of the user name.
  const online = useOnlineStatus();
  return (
    <div className="app">
      {user && (
        <header className="topbar">
          <Link to="/" className="brand" title={t("app.homeTitle")}>
            <img className="brand-logo" src="/logo.svg" alt="" />
            <span>
              Lemoncello
              <BrandVersion />
            </span>
          </Link>
          <span className="spacer" />
          {!online && <span className="badge badge-offline">{t("offline.banner")}</span>}
          <UserMenu />
        </header>
      )}
      <Suspense fallback={<p className="center">{t("common.loading")}</p>}>
      <Routes>
        <Route path="/login" element={user ? <Navigate to="/" replace /> : <Login />} />
        <Route path="/auth/callback" element={<OidcCallback />} />
        <Route
          path="/"
          element={
            <RequireAuth>
              <Libraries />
            </RequireAuth>
          }
        />
        <Route
          path="/libraries/:id"
          element={
            <RequireAuth>
              <LibraryDetail />
            </RequireAuth>
          }
        />
        <Route
          path="/scores/:id/play"
          element={
            <RequireAuth>
              <Player />
            </RequireAuth>
          }
        />
        <Route
          path="/scores/:id/pdf"
          element={
            <RequireAuth>
              <PdfPlayer />
            </RequireAuth>
          }
        />
        <Route
          path="/admin"
          element={
            <RequireAdmin>
              <Admin />
            </RequireAdmin>
          }
        />
        <Route
          path="/profile"
          element={
            <RequireAuth>
              <Profile />
            </RequireAuth>
          }
        />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      </Suspense>
    </div>
  );
}
