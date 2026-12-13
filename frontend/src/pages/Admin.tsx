import { useState, type FormEvent } from "react";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError } from "../api";

import { useAuth } from "../auth";

import type { AdminUser, LibraryVisibility, UserLevel } from "../types";

const LEVELS: UserLevel[] = ["guest", "standard", "admin"];

function levelBadgeClass(level: UserLevel): string {
  return level === "admin" ? "badge badge-failed" : level === "standard" ? "badge badge-ready" : "badge";
}

/** Create a local user at any level (the admin page is not bound by the public
 * registration gate). */
function CreateUserForm() {
  const queryClient = useQueryClient();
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
      setError(err instanceof ApiError ? err.message : "Creation failed");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form className="card admin-create-form" onSubmit={submit}>
      <h3>Create a local user</h3>
      {error && <p className="error small">{error}</p>}
      <table className="form-table">
        <tbody>
          <tr>
            <td>
              <label htmlFor="cu-email">Email</label>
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
              <label htmlFor="cu-password">Password (min 8 chars)</label>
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
              <label htmlFor="cu-name">Display name</label>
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
              <label htmlFor="cu-level">Level</label>
            </td>
            <td>
              <select
                id="cu-level"
                value={level}
                onChange={(e) => setLevel(e.target.value as UserLevel)}
              >
                {LEVELS.map((l) => (
                  <option key={l} value={l}>
                    {l}
                  </option>
                ))}
              </select>
            </td>
          </tr>
        </tbody>
      </table>
      <div className="modal-actions">
        <button type="submit" disabled={saving}>
          {saving ? "Creating…" : "Create user"}
        </button>
      </div>
    </form>
  );
}

function UsersTable() {
  const queryClient = useQueryClient();
  const { user: currentUser } = useAuth();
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
    onError: (err) => setError(err instanceof ApiError ? err.message : "Level change failed"),
  });

  const deleteUser = useMutation({
    mutationFn: (id: string) => api(`/admin/users/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["admin-users"] });
      queryClient.invalidateQueries({ queryKey: ["admin-libraries"] });
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Delete failed"),
  });

  return (
    <section>
      <h3>Users</h3>
      {error && <p className="error small">{error}</p>}
      {isLoading && <p>Loading…</p>}
      <table className="score-table">
        <thead>
          <tr>
            <th>User</th>
            <th>Email</th>
            <th>Accounts</th>
            <th>Level</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {(users ?? []).map((u) => (
            <tr key={u.id}>
              <td>{u.display_name}</td>
              <td className="small">{u.email}</td>
              <td className="small">
                {u.has_password && <span className="chip">local</span>}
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
                      {l}
                    </option>
                  ))}
                </select>{" "}
                <span className={levelBadgeClass(u.level)}>{u.level}</span>
              </td>
              <td>
                <button
                  className="ghost small danger"
                  disabled={u.id === currentUser?.id}
                  title={
                    u.id === currentUser?.id
                      ? "You cannot delete your own account"
                      : `Delete user ${u.email}? Grants and playback settings are removed.`
                  }
                  onClick={() => {
                    if (window.confirm(`Delete user ${u.email}? Grants and playback settings are removed.`))
                      deleteUser.mutate(u.id);
                  }}
                >
                  Delete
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
      setError(err instanceof ApiError ? err.message : "Visibility change failed");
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
      setError(err instanceof ApiError ? err.message : "Grant change failed");
    }
  };

  return (
    <section>
      <h3>Library visibility</h3>
      <p className="muted small">
        By default every library is visible to every user. Restrict a library to an
        explicit list of users; admins always see all libraries.
      </p>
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
                restricted to the users below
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
                  <p className="muted small">No grants yet: only admins can see this library.</p>
                )}
              </div>
            )}
          </div>
        );
      })}
      {libraries && libraries.length === 0 && <p className="muted">No library yet.</p>}
    </section>
  );
}

export default function Admin() {
  return (
    <main className="page">
      <div className="page-head">
        <div className="page-title">
          <h2>Administration</h2>
        </div>
      </div>
      <UsersTable />
      <CreateUserForm />
      <VisibilityMatrix />
    </main>
  );
}
