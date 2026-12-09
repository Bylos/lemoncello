import type { ReactElement } from "react";
import { Link, Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./auth";
import Login from "./pages/Login";
import OidcCallback from "./pages/OidcCallback";
import Libraries from "./pages/Libraries";
import LibraryDetail from "./pages/LibraryDetail";
import Player from "./pages/Player";
import PdfPlayer from "./pages/PdfPlayer";

function RequireAuth({ children }: { children: ReactElement }) {
  const { user, loading } = useAuth();
  if (loading) return <p className="center">Loading…</p>;
  if (!user) return <Navigate to="/login" replace />;
  return children;
}

export default function App() {
  const { user, logout } = useAuth();
  return (
    <div className="app">
      {user && (
        <header className="topbar">
          <Link to="/" className="brand" title="Lemoncello — home">
            <img className="brand-logo" src="/logo.svg" alt="" />
            Lemoncello
          </Link>
          <span className="spacer" />
          <span className="user">{user.display_name}</span>
          <button className="ghost" onClick={logout}>
            Sign out
          </button>
        </header>
      )}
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
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </div>
  );
}
