import type { ReactElement } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./auth";
import Login from "./pages/Login";
import Libraries from "./pages/Libraries";
import LibraryDetail from "./pages/LibraryDetail";
import Player from "./pages/Player";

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
          <span className="brand">
            <img className="brand-logo" src="/logo.svg" alt="" />
            Lemoncello
          </span>
          <span className="spacer" />
          <span className="user">{user.display_name}</span>
          <button className="ghost" onClick={logout}>
            Sign out
          </button>
        </header>
      )}
      <Routes>
        <Route path="/login" element={user ? <Navigate to="/" replace /> : <Login />} />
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
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </div>
  );
}
