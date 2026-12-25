import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth";

/**
 * Landing page for the OIDC flow: the API redirects here after the callback with
 * the session JWT in the URL fragment (`/auth/callback#token=...`), which is never
 * sent back to a server. On failure the API sends `#error=...` instead.
 */
export default function OidcCallback() {
  const { loginWithToken } = useAuth();
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const done = useRef(false);

  useEffect(() => {
    if (done.current) return;
    done.current = true;
    const params = new URLSearchParams(window.location.hash.slice(1));
    const token = params.get("token");
    const oidcError = params.get("error");
    if (token) {
      loginWithToken(token)
        .then(() => navigate("/", { replace: true }))
        .catch(() => setError(t("oidc.sessionError")));
    } else if (oidcError) {
      navigate(`/login?oidc_error=${encodeURIComponent(oidcError)}`, { replace: true });
    } else {
      navigate("/login", { replace: true });
    }
  }, [loginWithToken, navigate, t]);

  return (
    <div className="login-page">
      <div className="card login-card">
        {error ? <p className="error">{error}</p> : <p className="center">{t("oidc.signingIn")}</p>}
      </div>
    </div>
  );
}
