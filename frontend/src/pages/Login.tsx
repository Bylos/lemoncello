import { useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";
import { ApiError } from "../api";
import type { AuthConfig } from "../types";

export default function Login() {
  const { login, register } = useAuth();
  const [searchParams] = useSearchParams();
  const [config, setConfig] = useState<AuthConfig | null>(null);
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [error, setError] = useState<string | null>(
    searchParams.get("oidc_error") ?? null,
  );
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<AuthConfig>("/auth/config")
      .then((c) => {
        setConfig(c);
        if (!c.allow_local_registration) setMode("login");
      })
      .catch(() => setConfig(null));
  }, []);

  const registrationOpen = config?.allow_local_registration ?? true;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (mode === "login") await login(email, password);
      else await register(email, password, displayName || email.split("@")[0]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login-page">
      <form className="card login-card" onSubmit={submit}>
        <img className="login-logo" src="/logo.svg" alt="Lemoncello" />
        <h1>Lemoncello</h1>
        {registrationOpen && (
          <div className="tabs">
            <button
              type="button"
              className={mode === "login" ? "tab active" : "tab"}
              onClick={() => setMode("login")}
            >
              Sign in
            </button>
            <button
              type="button"
              className={mode === "register" ? "tab active" : "tab"}
              onClick={() => setMode("register")}
            >
              Create account
            </button>
          </div>
        )}
        {mode === "register" && registrationOpen && (
          <input
            placeholder="Display name"
            value={displayName}
            onChange={(e) => setDisplayName(e.target.value)}
          />
        )}
        <input
          type="email"
          placeholder="Email"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <input
          type="password"
          placeholder="Password (min 8 characters)"
          required
          minLength={8}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        {error && <p className="error">{error}</p>}
        <button type="submit" disabled={busy}>
          {busy ? "…" : mode === "login" ? "Sign in" : "Create account"}
        </button>
        {config?.oidc_enabled && (
          <>
            <div className="sso-divider">
              <span>or</span>
            </div>
            {/* Full-page navigation to the API route: in dev the Vite proxy forwards
                /auth/oidc/* to the backend, in production the reverse proxy does. */}
            <a className="sso-button" href="/auth/oidc/login">
              Sign in with SSO
            </a>
          </>
        )}
      </form>
    </div>
  );
}
