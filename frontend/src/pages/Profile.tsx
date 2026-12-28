import { useEffect, useState, type FormEvent } from "react";

import { useTranslation } from "react-i18next";
import { useMutation, useQuery } from "@tanstack/react-query";

import { api, ApiError } from "../api";

import { useAuth } from "../auth";
import { clearAllOffline, useOfflinePackages } from "../offline";

import type { SoundfontInfo, User } from "../types";

/** Read the typed preference keys out of the raw preferences JSON. Only keys the code
 * actually consumes are editable here (see Player.tsx): `soundfont`. */
function readPreferences(prefs: Record<string, unknown>): { soundfont: string } {
  const sf = prefs?.soundfont;
  return { soundfont: typeof sf === "string" && sf ? sf : "" };
}

/** Build the preferences JSON from the form state (the single source of truth on save). */
function buildPreferences(soundfont: string): Record<string, unknown> {
  // "" = "use the server default": stored as null, which the player treats as absent.
  return { soundfont: soundfont || null };
}

/** Profile page (M7): every authenticated user sees their level and can change their
 * visible display name and preferences. Preferences are a typed form generated from
 * the keys the code actually uses — on load the user's JSON is parsed to prefill the
 * form, on save the JSON is generated from the form. */
export default function Profile() {
  const { user, refreshUser } = useAuth();
  const { t } = useTranslation();
  const [displayName, setDisplayName] = useState(user?.display_name ?? "");
  const [soundfont, setSoundfont] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  // Change-password form (local accounts only).
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [pwError, setPwError] = useState<string | null>(null);
  const [pwSaved, setPwSaved] = useState(false);
  // M12: offline cache management (manual deletion of every downloaded score).
  const { packages, refresh: refreshPackages } = useOfflinePackages();
  const [cleared, setCleared] = useState(false);
  const clearOffline = async () => {
    if (!window.confirm(t("offline.clearAllConfirm"))) return;
    await clearAllOffline();
    refreshPackages();
    setCleared(true);
    setTimeout(() => setCleared(false), 2500);
  };

  // Prefill the form from the user's preferences JSON once the user is loaded.
  useEffect(() => {
    if (!user) return;
    setDisplayName(user.display_name);
    setSoundfont(readPreferences(user.preferences).soundfont);
  }, [user]);

  // The soundfont choices are the files detected in SOUNDFONTS_DIR (404 when none).
  const soundfontsQuery = useQuery({
    queryKey: ["soundfonts"],
    queryFn: () => api<SoundfontInfo[]>("/soundfonts"),
    retry: false,
  });
  const soundfonts = soundfontsQuery.data ?? [];
  const soundfontsAvailable = soundfontsQuery.isSuccess && soundfonts.length > 0;

  const save = useMutation({
    mutationFn: async (payload: { display_name?: string; preferences?: Record<string, unknown> }) =>
      api<User>("/auth/me", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }),
    onSuccess: async () => {
      setError(null);
      setSaved(true);
      await refreshUser(); // top bar shows the new display name immediately
      setTimeout(() => setSaved(false), 2500);
    },
    onError: (err) => {
      setSaved(false);
      setError(err instanceof ApiError ? err.message : t("common.saveFailed"));
    },
  });

  const submitName = (e: FormEvent) => {
    e.preventDefault();
    save.mutate({ display_name: displayName });
  };

  const submitPrefs = (e: FormEvent) => {
    e.preventDefault();
    save.mutate({ preferences: buildPreferences(soundfont) });
  };

  const changePassword = useMutation({
    mutationFn: async (payload: { current_password: string; new_password: string }) =>
      api<User>("/auth/me/password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }),
    onSuccess: () => {
      setPwError(null);
      setPwSaved(true);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setTimeout(() => setPwSaved(false), 2500);
    },
    onError: (err) => {
      setPwSaved(false);
      setPwError(err instanceof ApiError ? err.message : t("profile.passwordChangeFailed"));
    },
  });

  const submitPassword = (e: FormEvent) => {
    e.preventDefault();
    setPwError(null);
    if (newPassword !== confirmPassword) {
      setPwError(t("profile.passwordsDontMatch"));
      return;
    }
    changePassword.mutate({ current_password: currentPassword, new_password: newPassword });
  };

  if (!user) return null;
  return (
    <main className="page">
      <div className="page-head">
        <div className="page-title">
          <h2>{t("app.profile")}</h2>
        </div>
      </div>
      {error && <p className="error">{error}</p>}
      {saved && <p className="small">{t("common.saved")}</p>}
      <div className="card profile-card">
        <p>
          <span className="muted">{t("common.email")}:</span> {user.email}
        </p>
        <p>
          <span className="muted">{t("common.level")}:</span>{" "}
          <span className="badge">{t(`levels.${user.level}`)}</span>
        </p>
        <form onSubmit={submitName}>
          <table className="form-table">
            <tbody>
              <tr>
                <td>
                  <label htmlFor="profile-name">{t("common.displayName")}</label>
                </td>
                <td>
                  <input
                    id="profile-name"
                    value={displayName}
                    onChange={(e) => setDisplayName(e.target.value)}
                  />
                </td>
              </tr>
            </tbody>
          </table>
          <div className="modal-actions">
            <button type="submit" disabled={save.isPending}>
              {t("profile.saveName")}
            </button>
          </div>
        </form>
        <form onSubmit={submitPrefs}>
          <table className="form-table">
            <tbody>
              <tr>
                <td>
                  <label htmlFor="profile-soundfont">{t("profile.soundfontPlayer")}</label>
                </td>
                <td>
                  {soundfontsAvailable ? (
                    <select
                      id="profile-soundfont"
                      value={soundfont}
                      onChange={(e) => setSoundfont(e.target.value)}
                    >
                      <option value="">
                        {t("profile.defaultSoundfont", {
                          name: soundfonts.find((s) => s.is_default)?.name ?? soundfonts[0].name,
                        })}
                      </option>
                      {soundfonts.map((s) => (
                        <option key={s.name} value={s.name}>
                          {s.name}
                          {s.is_default ? t("common.defaultSuffix") : ""}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <p className="muted small">{t("profile.noSoundfont")}</p>
                  )}
                </td>
              </tr>
            </tbody>
          </table>
          <div className="modal-actions">
            <button type="submit" disabled={save.isPending || !soundfontsAvailable}>
              {t("profile.savePreferences")}
            </button>
          </div>
        </form>
        {user.is_local && (
          <form onSubmit={submitPassword}>
            <h3>{t("profile.changePassword")}</h3>
            {pwError && <p className="error">{pwError}</p>}
            {pwSaved && <p className="small">{t("profile.passwordChanged")}</p>}
            <table className="form-table">
              <tbody>
                <tr>
                  <td>
                    <label htmlFor="pw-current">{t("profile.currentPassword")}</label>
                  </td>
                  <td>
                    <input
                      id="pw-current"
                      type="password"
                      autoComplete="current-password"
                      required
                      value={currentPassword}
                      onChange={(e) => setCurrentPassword(e.target.value)}
                    />
                  </td>
                </tr>
                <tr>
                  <td>
                    <label htmlFor="pw-new">{t("profile.newPassword")}</label>
                  </td>
                  <td>
                    <input
                      id="pw-new"
                      type="password"
                      autoComplete="new-password"
                      required
                      minLength={8}
                      value={newPassword}
                      onChange={(e) => setNewPassword(e.target.value)}
                    />
                  </td>
                </tr>
                <tr>
                  <td>
                    <label htmlFor="pw-confirm">{t("profile.confirmNewPassword")}</label>
                  </td>
                  <td>
                    <input
                      id="pw-confirm"
                      type="password"
                      autoComplete="new-password"
                      required
                      minLength={8}
                      value={confirmPassword}
                      onChange={(e) => setConfirmPassword(e.target.value)}
                    />
                  </td>
                </tr>
              </tbody>
            </table>
            <div className="modal-actions">
              <button type="submit" disabled={changePassword.isPending}>
                {t("profile.changePassword")}
              </button>
            </div>
          </form>
        )}
      <h3>{t("offline.section")}</h3>
      <p className="muted small">{t("offline.stored", { count: packages.size })}</p>
      <div className="modal-actions">
        <button type="button" className="ghost danger" onClick={clearOffline}>
          {t("offline.clearAll")}
        </button>
        {cleared && <span className="small">{t("offline.cleared")}</span>}
      </div>
      </div>
    </main>
  );
}
