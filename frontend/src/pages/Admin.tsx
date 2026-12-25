import { useState, type FormEvent } from "react";

import { useTranslation } from "react-i18next";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError } from "../api";

import { useAuth } from "../auth";

import { applyLanguage, LANGUAGE_NAMES, SUPPORTED_LANGUAGES } from "../i18n";

import type { AdminUser, LibraryVisibility, UserLevel } from "../types";

const LEVELS: UserLevel[] = ["guest", "standard", "admin"];

function levelBadgeClass(level: UserLevel): string {
  return level === "admin" ? "badge badge-failed" : level === "standard" ? "badge badge-ready" : "badge";
}

/** Create a local user at any level (the admin page is not bound by the public
 * registration gate). */
function CreateUserForm() {
  const queryClient = useQueryClient();
  const { t } = useTranslation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [level, setLevel] = useState<UserLevel>("guest");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await api<AdminUser>("/admin/users", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email,
          password,
          display_name: displayName,
          level,
        }),
      });
      setEmail("");
      setPassword("");
      setDisplayName("");
      setLevel("guest");
      queryClient.invalidateQueries({ queryKey: ["admin-users"] });
      queryClient.invalidateQueries({ queryKey: ["admin-libraries"] });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("admin.creationFailed"));
    } finally {
      setSaving(false);
    }
  };

  return (
    <form className="card admin-create-form" onSubmit={submit}>
      <h3>{t("admin.createLocalUser")}</h3>
      {error && <p className="error small">{error}</p>}
      <table className="form-table">
        <tbody>
          <tr>
            <td>
              <label htmlFor="cu-email">{t("common.email")}</label>
            </td>
            <td>
              <input
                id="cu-email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </td>
          </tr>
          <tr>
            <td>
              <label htmlFor="cu-password">{t("admin.passwordMin8")}</label>
            </td>
            <td>
              <input
                id="cu-password"
                type="password"
                required
                minLength={8}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </td>
          </tr>
          <tr>
            <td>
              <label htmlFor="cu-name">{t("common.displayName")}</label>
            </td>
            <td>
              <input
                id="cu-name"
                required
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
              />
            </td>
          </tr>
          <tr>
            <td>
              <label htmlFor="cu-level">{t("common.level")}</label>
            </td>
            <td>
              <select
                id="cu-level"
                value={level}
                onChange={(e) => setLevel(e.target.value as UserLevel)}
              >
                {LEVELS.map((l) => (
                  <option key={l} value={l}>
                    {t(`levels.${l}`)}
                  </option>
                ))}
              </select>
            </td>
          </tr>
        </tbody>
      </table>
      <div className="modal-actions">
        <button type="submit" disabled={saving}>
          {saving ? t("admin.creating") : t("admin.createUser")}
        </button>
      </div>
    </form>
  );
}

function UsersTable() {
  const queryClient = useQueryClient();
  const { user: currentUser } = useAuth();
  const { t } = useTranslation();
  const [error, setError] = useState<string | null>(null);
  const { data: users, isLoading } = useQuery({
    queryKey: ["admin-users"],
    queryFn: () => api<AdminUser[]>("/admin/users"),
  });

  const changeLevel = useMutation({
    mutationFn: ({ id, level }: { id: string; level: UserLevel }) =>
      api<AdminUser>(`/admin/users/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ level }),
      }),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["admin-users"] });
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : t("admin.levelChangeFailed")),
  });

  const deleteUser = useMutation({
    mutationFn: (id: string) => api(`/admin/users/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["admin-users"] });
      queryClient.invalidateQueries({ queryKey: ["admin-libraries"] });
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : t("common.deleteFailed")),
  });

  return (
    <section>
      <h3>{t("admin.users")}</h3>
      {error && <p className="error small">{error}</p>}
      {isLoading && <p>{t("common.loading")}</p>}
      <table className="score-table">
        <thead>
          <tr>
            <th>{t("admin.user")}</th>
            <th>{t("common.email")}</th>
            <th>{t("admin.accounts")}</th>
            <th>{t("common.level")}</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {(users ?? []).map((u) => (
            <tr key={u.id}>
              <td>{u.display_name}</td>
              <td className="small">{u.email}</td>
              <td className="small">
                {u.has_password && <span className="chip">{t("admin.localChip")}</span>}
                {u.has_oidc && <span className="chip">SSO</span>}
              </td>
              <td>
                <select
                  value={u.level}
                  onChange={(e) =>
                    changeLevel.mutate({ id: u.id, level: e.target.value as UserLevel })
                  }
                >
                  {LEVELS.map((l) => (
                    <option key={l} value={l}>
                      {t(`levels.${l}`)}
                    </option>
                  ))}
                </select>{" "}
                <span className={levelBadgeClass(u.level)}>{t(`levels.${u.level}`)}</span>
              </td>
              <td>
                <button
                  className="ghost small danger"
                  disabled={u.id === currentUser?.id}
                  title={
                    u.id === currentUser?.id
                      ? t("admin.cannotDeleteSelf")
                      : t("admin.deleteUserConfirm", { email: u.email })
                  }
                  onClick={() => {
                    if (window.confirm(t("admin.deleteUserConfirm", { email: u.email })))
                      deleteUser.mutate(u.id);
                  }}
                >
                  {t("common.delete")}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

/** Library x user visibility matrix (M7): restrict a library to an explicit grant
 * list; admins always see every library regardless. */
function VisibilityMatrix() {
  const queryClient = useQueryClient();
  const { t } = useTranslation();
  const [error, setError] = useState<string | null>(null);
  const { data: libraries } = useQuery({
    queryKey: ["admin-libraries"],
    queryFn: () => api<LibraryVisibility[]>("/admin/libraries"),
  });
  const { data: users } = useQuery({
    queryKey: ["admin-users"],
    queryFn: () => api<AdminUser[]>("/admin/users"),
  });

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["admin-libraries"] });
    queryClient.invalidateQueries({ queryKey: ["libraries"] });
  };

  const setRestricted = async (libraryId: string, isRestricted: boolean) => {
    try {
      await api<LibraryVisibility>(`/admin/libraries/${libraryId}/visibility`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ is_restricted: isRestricted }),
      });
      setError(null);
      refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("admin.visibilityChangeFailed"));
    }
  };

  const toggleGrant = async (libraryId: string, userId: string, granted: boolean) => {
    try {
      await api(`/admin/libraries/${libraryId}/grants/${userId}`, {
        method: granted ? "PUT" : "DELETE",
      });
      setError(null);
      refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("admin.grantChangeFailed"));
    }
  };

  return (
    <section>
      <h3>{t("admin.libraryVisibility")}</h3>
      <p className="muted small">{t("admin.visibilityHelp")}</p>
      {error && <p className="error small">{error}</p>}
      {(libraries ?? []).map((lib) => {
        const grantedIds = new Set(lib.grants.map((g) => g.user_id));
        return (
          <div key={lib.library_id} className="card visibility-row">
            <div className="card-title-row">
              <h4>{lib.name}</h4>
              <label className="small">
                <input
                  type="checkbox"
                  checked={lib.is_restricted}
                  onChange={(e) => setRestricted(lib.library_id, e.target.checked)}
                />{" "}
                {t("admin.restrictedToUsersBelow")}
              </label>
            </div>
            {lib.is_restricted && (
              <div className="visibility-grants">
                {(users ?? []).map((u) => (
                  <label key={u.id} className="small">
                    <input
                      type="checkbox"
                      checked={grantedIds.has(u.id)}
                      onChange={(e) => toggleGrant(lib.library_id, u.id, e.target.checked)}
                    />{" "}
                    {u.display_name} <span className="muted">({u.email})</span>
                  </label>
                ))}
                {lib.grants.length === 0 && (
                  <p className="muted small">{t("admin.noGrantsYet")}</p>
                )}
              </div>
            )}
          </div>
        );
      })}
      {libraries && libraries.length === 0 && <p className="muted">{t("common.noLibraryYet")}</p>}
    </section>
  );
}

/** Instance-wide UI language (frontend i18n): stored server-side (app_settings),
 * applied immediately for this admin and picked up by every user at their next
 * page load via the public GET /auth/config. */
function LanguageSettings() {
  const queryClient = useQueryClient();
  const { t, i18n } = useTranslation();
  const [error, setError] = useState<string | null>(null);
  const { data } = useQuery({
    queryKey: ["admin-language"],
    queryFn: () => api<{ language: string }>("/admin/settings/language"),
  });
  const current = data?.language ?? i18n.language;

  const change = async (language: string) => {
    try {
      await api("/admin/settings/language", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ language }),
      });
      setError(null);
      await applyLanguage(language);
      queryClient.invalidateQueries({ queryKey: ["admin-language"] });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("admin.languageChangeFailed"));
    }
  };

  return (
    <section>
      <h3>{t("admin.languageTitle")}</h3>
      <p className="muted small">{t("admin.languageHelp")}</p>
      {error && <p className="error small">{error}</p>}
      <label className="small">
        {t("admin.languageLabel")}{" "}
        <select value={current} onChange={(e) => void change(e.target.value)}>
          {SUPPORTED_LANGUAGES.map((l) => (
            <option key={l} value={l}>
              {LANGUAGE_NAMES[l]}
            </option>
          ))}
        </select>
      </label>
    </section>
  );
}

export default function Admin() {
  const { t } = useTranslation();
  return (
    <main className="page">
      <div className="page-head">
        <div className="page-title">
          <h2>{t("app.administration")}</h2>
        </div>
      </div>
      <UsersTable />
      <CreateUserForm />
      <VisibilityMatrix />
      <LanguageSettings />
    </main>
  );
}
