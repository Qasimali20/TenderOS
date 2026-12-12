import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";

import { api, auth } from "@/api/client";
import { Spinner } from "@/components/ui";
import type { Me } from "@/types";

export interface Registration {
  organization_name: string; organization_type: "supplier" | "authority"; name: string; email: string; password: string;
}

interface Auth {
  me: Me | null;
  loading: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  register: (body: Registration) => Promise<void>;
  /** Enter a private copy of the sample scenario in a role; resolves to the page to open. */
  enterDemo: (persona: DemoPersona) => Promise<string>;
  signOut: () => void;
}

export type DemoPersona = "officer" | "evaluator" | "approver" | "supplier" | "supplier_b" | "supplier_c";
const DEMO_WORKSPACE = "tenderos.demo-workspace";

export interface Session {
  me: Me;
  can: (permission: string) => boolean;
  isSupplier: boolean;
  isAuthority: boolean;
  signOut: () => void;
}

const AuthContext = createContext<Auth | null>(null);

/** Authentication state for every page, public pages included. */
export function useAuth(): Auth {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside SessionProvider");
  return value;
}

/** The signed-in user. Only for pages rendered under <RequireSession>. */
export function useSession(): Session {
  const { me, signOut } = useAuth();
  if (!me) throw new Error("useSession requires a signed-in user");
  return useMemo(() => {
    const permissions = new Set(me.permissions);
    return {
      me, signOut, can: (p: string) => permissions.has(p),
      isSupplier: me.organization_type === "supplier", isAuthority: me.organization_type === "authority",
    };
  }, [me, signOut]);
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [token, setToken] = useState<string | null>(auth.token);

  const accept = useCallback((result: { token: string; user: Me }) => {
    auth.set(result.token);
    queryClient.clear();
    queryClient.setQueryData(["me", result.token], result.user);
    setToken(result.token);
  }, [queryClient]);

  const signOut = useCallback(() => {
    auth.clear();
    queryClient.clear();
    setToken(null);
  }, [queryClient]);

  useEffect(() => {
    window.addEventListener("tenderos:signed-out", signOut);
    return () => window.removeEventListener("tenderos:signed-out", signOut);
  }, [signOut]);

  const me = useQuery({ queryKey: ["me", token], queryFn: () => api.get<Me>("/me"), enabled: !!token, retry: false, staleTime: Infinity });

  const value = useMemo<Auth>(() => ({
    me: token ? me.data ?? null : null,
    loading: !!token && me.isLoading,
    signIn: async (email, password) => accept(await api.post("/auth/login", { email, password })),
    register: async (body) => accept(await api.post("/auth/register", body)),
    enterDemo: async (persona) => {
      // Returning visitors keep the same private copy, so switching role shows the same scenario from the other side.
      const workspace = localStorage.getItem(DEMO_WORKSPACE);
      const result = await api.post<{ token: string; user: Me; workspace: string; landing: string }>(
        "/demo/sign-in", workspace ? { persona, workspace } : { persona });
      localStorage.setItem(DEMO_WORKSPACE, result.workspace);
      accept(result);
      return result.landing;
    },
    signOut,
  }), [token, me.data, me.isLoading, accept, signOut]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function RequireSession({ children }: { children: ReactNode }) {
  const { me, loading } = useAuth();
  const location = useLocation();
  if (loading) return <div className="grid h-screen place-items-center"><Spinner label="Opening workspace" /></div>;
  if (!me) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  return <>{children}</>;
}
