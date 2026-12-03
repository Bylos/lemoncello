import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api";
import { useAuth } from "../auth";
import type { Library } from "../types";

export default function Libraries() {
  const { user, logout } = useAuth();
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState<string | null>(null);

  const { data: libraries, isLoading } = useQuery({
    queryKey: ["libraries"],
    queryFn: () => api<Library[]>("/libraries"),
  });

  const create = useMutation({
    mutationFn: async () => {
      await api<Library>("/libraries", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, description: description || null }),
      });
    },
    onSuccess: () => {
      setName("");
      setDescription("");
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["libraries"] });
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Creation failed"),
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    create.mutate();
  }

  return (
    <main className="page">
      <div className="page-head">
        <h2>Libraries</h2>
        <button className="ghost" onClick={logout}>
          Sign out
        </button>
      </div>
      {isLoading && <p>Loading…</p>}
      <div className="grid">
        {(libraries ?? []).map((lib) => (
          <Link to={`/libraries/${lib.id}`} key={lib.id} className="card lib-card">
            <h3>{lib.name}</h3>
            <p className="muted">{lib.description ?? ""}</p>
            <p className="muted small">
              {lib.score_count} score{lib.score_count === 1 ? "" : "s"}
              {lib.role ? ` · role: ${lib.role}` : ""}
              {user?.is_admin && !lib.role ? " · admin" : ""}
            </p>
          </Link>
        ))}
      </div>
      {libraries && libraries.length === 0 && <p className="muted">No library yet.</p>}
      <form className="card form-row" onSubmit={submit}>
        <h3>New library</h3>
        <input
          placeholder="Name"
          required
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <input
          placeholder="Description (optional)"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
        />
        {error && <p className="error">{error}</p>}
        <button type="submit" disabled={create.isPending}>
          Create
        </button>
      </form>
    </main>
  );
}
