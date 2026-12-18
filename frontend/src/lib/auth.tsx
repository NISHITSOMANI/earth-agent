import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import { api, ApiError, type Quota, type User } from "./api";

interface AuthState {
  user: User | null;
  quota: Quota | null;
  /** True until the first /me check has finished. */
  loading: boolean;
  refresh: () => Promise<void>;
  login: (email: string, password: string) => Promise<void>;
  signup: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [quota, setQuota] = useState<Quota | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    try {
      const me = await api.me();
      setUser(me.user);
      setQuota(me.quota ?? null);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        setUser(null);
        setQuota(null);
      } else {
        // Leave state as it was: a network blip is not a sign-out.
        throw error;
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh().catch(() => setLoading(false));
  }, [refresh]);

  const value = useMemo<AuthState>(
    () => ({
      user,
      quota,
      loading,
      refresh,
      login: async (email, password) => {
        await api.login(email, password);
        await refresh();
      },
      signup: async (email, password) => {
        await api.signup(email, password);
        await refresh();
      },
      logout: async () => {
        await api.logout();
        setUser(null);
        setQuota(null);
      },
    }),
    [user, quota, loading, refresh],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const context = useContext(AuthContext);
  if (context === null) throw new Error("useAuth must be used inside <AuthProvider>");
  return context;
}
