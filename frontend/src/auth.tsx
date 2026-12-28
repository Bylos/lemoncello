import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { api, ApiError, getToken, setToken } from "./api";
import type { User } from "./types";

interface AuthContextValue {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, displayName: string) => Promise<void>;
  /** Complete an OIDC sign-in: the API handed us a JWT in the URL fragment. */
  loginWithToken: (token: string) => Promise<void>;
  /** Re-fetch /auth/me (e.g. after the profile page changed the display name). */
  refreshUser: () => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

// M12: last known profile, cached on every successful /auth/me. Offline, the
// session boot cannot reach the API — a network failure keeps the session from
// this cache (only a real 401 clears it, via api()'s reconnection flow).
const USER_KEY = "lemoncello_user";

function cacheUserProfile(user: User): void {
  try {
    localStorage.setItem(USER_KEY, JSON.stringify(user));
  } catch {
    // storage unavailable: the session just won't survive an offline boot
  }
}

function cachedUserProfile(): User | null {
  try {
    const raw = localStorage.getItem(USER_KEY);
    return raw ? (JSON.parse(raw) as User) : null;
  } catch {
    return null;
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!getToken()) {
      setLoading(false);
      return;
    }
    api<User>("/auth/me")
      .then((u) => {
        setUser(u);
        cacheUserProfile(u);
      })
      .catch((err) => {
        // M12: a network failure offline must NOT log the user out — fall back
        // to the cached profile. A real 401 (expired token) clears the session.
        if (err instanceof ApiError && err.status === 401) setToken(null);
        else {
          const cached = cachedUserProfile();
          if (cached) setUser(cached);
          else setToken(null);
        }
      })
      .finally(() => setLoading(false));
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const res = await api<{ access_token: string }>("/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    setToken(res.access_token);
    { const u = await api<User>("/auth/me"); setUser(u); cacheUserProfile(u); }
  }, []);

  const register = useCallback(
    async (email: string, password: string, displayName: string) => {
      await api<User>("/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password, display_name: displayName }),
      });
      await login(email, password);
    },
    [login],
  );

  const loginWithToken = useCallback(async (token: string) => {
    setToken(token);
    { const u = await api<User>("/auth/me"); setUser(u); cacheUserProfile(u); }
  }, []);

  const refreshUser = useCallback(async () => {
    { const u = await api<User>("/auth/me"); setUser(u); cacheUserProfile(u); }
  }, []);

  const logout = useCallback(() => {
    setToken(null);
    setUser(null);
  }, []);

  const value = useMemo(
    () => ({ user, loading, login, register, loginWithToken, refreshUser, logout }),
    [user, loading, login, register, loginWithToken, refreshUser, logout],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
