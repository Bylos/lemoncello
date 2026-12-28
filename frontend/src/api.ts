import { offlineJsonGet, offlineJsonPutIfTracked } from "./offline";

const TOKEN_KEY = "lemoncello_token";

// iOS Safari with "Block All Cookies" enabled makes ANY localStorage access throw a
// SecurityError — an uncaught throw in the auth init effect would unmount the whole
// app (blank page). Treat storage as unavailable instead of crashing.
function safeStorage(): Storage | null {
  try {
    return localStorage;
  } catch {
    return null;
  }
}

export function getToken(): string | null {
  try {
    return safeStorage()?.getItem(TOKEN_KEY) ?? null;
  } catch {
    return null;
  }
}

export function setToken(token: string | null): void {
  try {
    const s = safeStorage();
    if (!s) return;
    if (token) s.setItem(TOKEN_KEY, token);
    else s.removeItem(TOKEN_KEY);
  } catch {
    // storage unavailable (private mode / blocked cookies): stay in memory-less mode
  }
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

/** Readable message from an error response body. FastAPI validation errors
 * (422) return `detail` as a LIST of {loc, msg, type} objects — stringifying
 * that array yields "[object Object]", so format each item as "loc: msg"
 * (the "body" location prefix is dropped). Plain string details pass through. */
async function errorMessage(res: Response): Promise<string> {
  let detail: unknown = res.statusText;
  try {
    const body = await res.json();
    if (body && body.detail !== undefined) detail = body.detail;
  } catch {
    // keep statusText
  }
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (item && typeof item === "object") {
          const e = item as { loc?: unknown; msg?: unknown };
          const loc = Array.isArray(e.loc)
            ? e.loc.filter((p) => p !== "body").join(".")
            : "";
          const msg = typeof e.msg === "string" ? e.msg : JSON.stringify(item);
          return loc ? `${loc}: ${msg}` : msg;
        }
        return String(item);
      })
      .join(" ; ");
  }
  return String(detail);
}

/** fetch() rejects with a TypeError when the network is unreachable — that is
 * the offline signal (HTTP errors come back as responses, not throws). */
export function isNetworkError(err: unknown): boolean {
  return err instanceof TypeError;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers: Record<string, string> = {
    ...(init.headers as Record<string, string> | undefined),
  };
  const token = getToken();
  if (token) headers["Authorization"] = `Bearer ${token}`;
  let res: Response;
  try {
    res = await fetch(path, { ...init, headers });
  } catch (err) {
    // M12: offline, a GET falls back to the downloaded package copy (IndexedDB).
    // Writes and uncached GETs keep failing.
    if (method === "GET") {
      const cached = await offlineJsonGet(path);
      if (cached !== undefined) return cached as T;
    }
    throw err;
  }
  if (res.status === 401 && token) {
    // Expired/invalid session while online: reconnection flow — drop the token
    // and send the user back to the login page (M12 criterion).
    setToken(null);
    if (window.location.pathname !== "/login") window.location.assign("/login");
  }
  if (!res.ok) {
    throw new ApiError(res.status, await errorMessage(res));
  }
  if (res.status === 204) return undefined as T;
  const body = (await res.json()) as T;
  if (method === "GET") {
    // Refresh the offline copy of tracked responses (automatic updates of
    // online modifications for downloaded packages).
    void offlineJsonPutIfTracked(path, body).catch(() => {});
  }
  return body;
}

/** Fetch a binary resource (score file, soundfont) with the Bearer token. */
export async function apiBlob(path: string): Promise<Blob> {
  const token = getToken();
  const res = await fetch(path, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    cache: "no-store",
  });
  if (!res.ok) {
    throw new ApiError(res.status, await errorMessage(res));
  }
  return res.blob();
}
