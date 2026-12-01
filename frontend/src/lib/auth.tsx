import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, onTokenChange, refreshAccessToken, setAccessToken } from "./api";
import type { User, Workspace } from "./types";
import { storageGet, storageSet } from "./utils";

interface AuthState {
  status: "loading" | "authenticated" | "anonymous";
  user: User | null;
  login: (email: string, password: string) => Promise<void>;
  register: (data: { email: string; password: string; full_name: string; workspace_name: string }) => Promise<void>;
  logout: () => Promise<void>;
  reloadUser: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthState["status"]>("loading");
  const [user, setUser] = useState<User | null>(null);
  const queryClient = useQueryClient();

  const loadUser = useCallback(async () => {
    const me = await api<User>("/api/users/me");
    setUser(me);
    setStatus("authenticated");
  }, []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const token = await refreshAccessToken();
      if (cancelled) return;
      if (!token) {
        setStatus("anonymous");
        return;
      }
      try {
        await loadUser();
      } catch {
        if (!cancelled) setStatus("anonymous");
      }
    })();
    const off = onTokenChange((token) => {
      if (!token) {
        setUser(null);
        setStatus((s) => (s === "loading" ? s : "anonymous"));
      }
    });
    return () => {
      cancelled = true;
      off();
    };
  }, [loadUser]);

  const value = useMemo<AuthState>(
    () => ({
      status,
      user,
      login: async (email, password) => {
        const res = await api<{ access_token: string }>("/api/auth/login", { method: "POST", body: { email, password } });
        setAccessToken(res.access_token);
        queryClient.clear();
        await loadUser();
      },
      register: async (data) => {
        const res = await api<{ access_token: string }>("/api/auth/register", { method: "POST", body: data });
        setAccessToken(res.access_token);
        queryClient.clear();
        await loadUser();
      },
      logout: async () => {
        try {
          await api("/api/auth/logout", { method: "POST" });
        } finally {
          setAccessToken(null);
          setUser(null);
          setStatus("anonymous");
          queryClient.clear();
        }
      },
      reloadUser: loadUser,
    }),
    [status, user, loadUser, queryClient],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}

interface WorkspaceState {
  workspaces: Workspace[];
  current: Workspace | null;
  isLoading: boolean;
  error: Error | null;
  select: (id: string) => void;
  canEdit: boolean;
  isAdmin: boolean;
  isOwner: boolean;
}

const WorkspaceContext = createContext<WorkspaceState | null>(null);
const WS_KEY = "researchpilot.workspace";

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  const [selected, setSelected] = useState<string | null>(() => storageGet(WS_KEY));
  const query = useQuery({
    queryKey: ["workspaces"],
    queryFn: () => api<Workspace[]>("/api/workspaces"),
    enabled: status === "authenticated",
  });
  const workspaces = useMemo(() => query.data ?? [], [query.data]);
  const current = workspaces.find((w) => w.id === selected) ?? workspaces[0] ?? null;
  const role = current?.role ?? "viewer";
  const value = useMemo<WorkspaceState>(
    () => ({
      workspaces,
      current,
      isLoading: query.isLoading,
      error: query.error,
      select: (id: string) => {
        setSelected(id);
        storageSet(WS_KEY, id);
      },
      canEdit: role !== "viewer",
      isAdmin: role === "admin" || role === "owner",
      isOwner: role === "owner",
    }),
    [workspaces, current, query.isLoading, query.error, role],
  );
  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export function useWorkspace(): WorkspaceState {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) throw new Error("useWorkspace must be used inside WorkspaceProvider");
  return ctx;
}

/** Workspace-scoped API path helper. */
// eslint-disable-next-line react-refresh/only-export-components
export function useWsPath(): (path: string) => string {
  const { current } = useWorkspace();
  return useCallback((path: string) => `/api/workspaces/${current?.id ?? "_"}${path}`, [current?.id]);
}
