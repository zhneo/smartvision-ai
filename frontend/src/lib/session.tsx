// Текущий пользователь, выбранный магазин и сведения о системе.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, setUnauthorizedHandler, type Me, type StoreAccess, type SystemInfo } from "./api";
import { setTimeZone } from "./format";

interface Session {
  me: Me;
  system: SystemInfo | undefined;
  /** null — все доступные магазины (если их несколько) */
  storeId: string | null;
  store: StoreAccess | null;
  setStoreId: (id: string | null) => void;
  /** Может ли пользователь управлять выбранным магазином (коды Telegram и т.п.) */
  canManage: boolean;
}

const SessionContext = createContext<Session | null>(null);
const STORE_KEY = "sv.store";

export function useMe() {
  return useQuery({
    queryKey: ["me"],
    queryFn: () => api<Me>("/api/v1/auth/me"),
    retry: false,
    staleTime: 60_000,
  });
}

export function SessionProvider({ me, children }: { me: Me; children: ReactNode }) {
  const client = useQueryClient();
  const system = useQuery({
    queryKey: ["system"],
    queryFn: () => api<SystemInfo>("/api/v1/system"),
    staleTime: 60_000,
  });

  const [storeId, setStoreIdState] = useState<string | null>(() => {
    const saved = localStorage.getItem(STORE_KEY);
    if (saved && me.stores.some((s) => s.id === saved)) return saved;
    return me.stores.length === 1 ? me.stores[0].id : null;
  });

  useEffect(() => {
    if (system.data) setTimeZone(system.data.timezone);
  }, [system.data]);

  useEffect(() => {
    setUnauthorizedHandler(() => client.setQueryData(["me"], null));
  }, [client]);

  const value = useMemo<Session>(() => {
    const store = me.stores.find((s) => s.id === storeId) ?? null;
    return {
      me,
      system: system.data,
      storeId,
      store,
      setStoreId: (id) => {
        if (id) localStorage.setItem(STORE_KEY, id);
        else localStorage.removeItem(STORE_KEY);
        setStoreIdState(id);
      },
      canManage: store ? store.role === "owner" || store.role === "admin" : false,
    };
  }, [me, storeId, system.data]);

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) throw new Error("useSession вне SessionProvider");
  return session;
}
