import { useEffect, useState, type FormEvent } from "react";

import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";

import { api } from "../api";

import { useAuth } from "../auth";

import { useOnlineStatus } from "../offline";

import { ApiError } from "../api";

import type { AuthConfig } from "../types";

/** Login page. Three modes driven by GET /auth/config:
 * - registration_open (no local account yet): the create-account form is shown
 *   INSTEAD of the login form — the first local account becomes the admin.
 * - local_login_visible=false (OIDC-only mode): only the SSO button is shown.
 * - otherwise: the plain local login form. */
export default function Login() {
  const { login, register } = useAuth();
  const { t } = useTranslation();
  // M12: show the offline badge on the login page too (no topbar when logged out).
  const online = useOnlineStatus();
  const [searchParams] = useSearchParams();
  const [config, setConfig] = useState<AuthConfig | null>(null);
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [error, setError] = useState<string | null>(
    searchParams.get("oidc_error") ?? null,
  );
  const [busy, setBusy] = useState(false);

  // Target of the "Back to" link: the OIDC_HOST portal only — no fallback to
  // the issuer, and no link at all when OIDC_HOST is unset.
  const oidcBackUrl = config?.oidc_host || null;

  useEffect(() => {
    api<AuthConfig>("/auth/config")
      .then((c) => {
        setConfig(c);
        if (c.registration_open) setMode("register");
      })
      .catch(() => setConfig(null));
  }, []);

  // While the config loads, show the plain login form; it flips to the
  // create-account form on an empty server.
  const registrationOpen = config?.registration_open ?? false;
  const localLoginVisible = config?.local_login_visible ?? true;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (mode === "register" && password !== confirmPassword) {
      setError(t("login.passwordsDontMatch"));
      return;
    }
    setBusy(true);
    try {
      if (mode === "login") await login(email, password);
      else await register(email, password, displayName || email.split("@")[0]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.somethingWentWrong"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login-page">
      {!online && <span className="badge badge-offline">{t("offline.banner")}</span>}
      <form className="card login-card" onSubmit={submit}>
        <img className="login-logo" src="/logo.svg" alt="Lemoncello" />
        <h1>Lemoncello</h1>
        {registrationOpen && (
          <p className="small muted">{t("login.createFirstAccount")}</p>
        )}
        {localLoginVisible && (
          <>
            {mode === "register" && registrationOpen && (
              <input
                placeholder={t("common.displayName")}
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
              />
            )}
            <input
              type="email"
              placeholder={t("common.email")}
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
            <input
              type="password"
              placeholder={t("login.passwordPlaceholder")}
              required
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            {mode === "register" && registrationOpen && (
              <input
                type="password"
                placeholder={t("login.confirmPassword")}
                required
                minLength={8}
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
              />
            )}
            {error && <p className="error">{error}</p>}
            <button type="submit" disabled={busy}>
              {busy ? "…" : mode === "login" ? t("login.signIn") : t("login.createAccount")}
            </button>
          </>
        )}
        {config?.oidc_enabled && (
          <>
            {localLoginVisible && (
              <div className="sso-divider">
                <span>{t("login.or")}</span>
              </div>
            )}
            {/* Full-page navigation to the API route: in dev the Vite proxy forwards
                /auth/oidc/* to the backend, in production the reverse proxy does. */}
            <a className="sso-button" href="/auth/oidc/login">
              {t("login.signInWith", { name: config.oidc_name })}
            </a>
            {oidcBackUrl && (
              <a className="sso-back" href={oidcBackUrl}>
                {t("login.backTo", { name: config.oidc_name })}
              </a>
            )}
          </>
        )}
      </form>
    </div>
  );
}
