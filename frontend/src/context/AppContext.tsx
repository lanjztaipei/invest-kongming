import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  fetchAppMeta,
  getErrorMessage,
  listHoldingSymbols,
  resetDemoSession,
} from "../api";
import type { AppMetaResponse } from "../types/api";
import {
  AppContext,
  type AppContextValue,
  type NavTab,
  type ToastMessage,
  type ToastTone,
} from "./appContextDef";

const TAB_PATH_MAP: Record<NavTab, string> = {
  calculator: "/",
  holdings: "/holdings",
};

function resolveTabFromPath(pathname: string): NavTab {
  if (pathname.startsWith("/holdings")) {
    return "holdings";
  }
  return "calculator";
}

function createToastId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `toast-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [activeTab, setActiveTabState] = useState<NavTab>(() =>
    resolveTabFromPath(window.location.pathname),
  );
  const [meta, setMeta] = useState<AppMetaResponse | null>(null);
  const [symbols, setSymbols] = useState<string[]>([]);
  const [activeSymbol, setActiveSymbol] = useState<string | null>(null);
  const [sessionVersion, setSessionVersion] = useState<number>(0);
  const [bootstrapLoading, setBootstrapLoading] = useState<boolean>(true);
  const [bootstrapError, setBootstrapError] = useState<string | null>(null);
  const [resettingDemo, setResettingDemo] = useState<boolean>(false);
  const [toasts, setToasts] = useState<ToastMessage[]>([]);

  const toastTimersRef = useRef<Map<string, number>>(new Map());

  const dismissToast = useCallback((id: string) => {
    const timer = toastTimersRef.current.get(id);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      toastTimersRef.current.delete(id);
    }
    setToasts((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const notify = useCallback(
    (tone: ToastTone, title: string, description?: string) => {
      const id = createToastId();
      setToasts((prev) => [...prev.slice(-3), { id, tone, title, description }]);
      const duration = tone === "error" ? 6500 : 4200;
      const timer = window.setTimeout(() => {
        toastTimersRef.current.delete(id);
        setToasts((prev) => prev.filter((item) => item.id !== id));
      }, duration);
      toastTimersRef.current.set(id, timer);
    },
    [],
  );

  useEffect(() => {
    const timers = toastTimersRef.current;
    return () => {
      timers.forEach((timer) => window.clearTimeout(timer));
      timers.clear();
    };
  }, []);

  const setActiveTab = useCallback((tab: NavTab) => {
    setActiveTabState(tab);
    const nextPath = TAB_PATH_MAP[tab];
    if (window.location.pathname !== nextPath) {
      window.history.pushState({ tab }, "", nextPath);
    }
  }, []);

  useEffect(() => {
    const handlePopState = () => {
      setActiveTabState(resolveTabFromPath(window.location.pathname));
    };
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, []);

  const refreshSymbols = useCallback(
    async (preferredSymbol?: string | null): Promise<string[]> => {
      const res = await listHoldingSymbols();
      setSymbols(res.symbols);
      setActiveSymbol((current) => {
        if (preferredSymbol && res.symbols.includes(preferredSymbol)) {
          return preferredSymbol;
        }
        if (current && res.symbols.includes(current)) {
          return current;
        }
        return res.symbols[0] ?? null;
      });
      return res.symbols;
    },
    [],
  );

  const refreshBootstrap = useCallback(async () => {
    setBootstrapLoading(true);
    setBootstrapError(null);
    try {
      const [metaRes, holdingsRes] = await Promise.all([
        fetchAppMeta(),
        listHoldingSymbols(),
      ]);
      setMeta(metaRes);
      setSymbols(holdingsRes.symbols);
      setActiveSymbol((current) => {
        if (current && holdingsRes.symbols.includes(current)) {
          return current;
        }
        return holdingsRes.symbols[0] ?? null;
      });
    } catch (err) {
      setBootstrapError(getErrorMessage(err, "無法載入系統狀態"));
    } finally {
      setBootstrapLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshBootstrap();
  }, [refreshBootstrap]);

  const handleDemoReset = useCallback(async (): Promise<boolean> => {
    setResettingDemo(true);
    try {
      const res = await resetDemoSession();
      setSymbols(res.symbols);
      setActiveSymbol(res.symbols[0] ?? null);
      setSessionVersion((v) => v + 1);
      notify(
        "success",
        "已重置範例資料",
        `已還原 ${res.symbols.length} 檔預設美股／ETF（${res.symbols.join("、")}）。`,
      );
      return true;
    } catch (err) {
      notify("error", "重置範例資料失敗", getErrorMessage(err));
      return false;
    } finally {
      setResettingDemo(false);
    }
  }, [notify]);

  const value = useMemo<AppContextValue>(
    () => ({
      activeTab,
      setActiveTab,
      meta,
      symbols,
      activeSymbol,
      setActiveSymbol,
      sessionVersion,
      bootstrapLoading,
      bootstrapError,
      resettingDemo,
      toasts,
      notify,
      dismissToast,
      refreshBootstrap,
      refreshSymbols,
      handleDemoReset,
    }),
    [
      activeTab,
      setActiveTab,
      meta,
      symbols,
      activeSymbol,
      setActiveSymbol,
      sessionVersion,
      bootstrapLoading,
      bootstrapError,
      resettingDemo,
      toasts,
      notify,
      dismissToast,
      refreshBootstrap,
      refreshSymbols,
      handleDemoReset,
    ],
  );

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}
