import { createContext } from "react";
import type { AppMetaResponse } from "../types/api";

export type NavTab = "calculator" | "holdings";

export type ToastTone = "success" | "error" | "warning" | "info";

export interface ToastMessage {
  id: string;
  tone: ToastTone;
  title: string;
  description?: string;
}

export interface AppContextValue {
  activeTab: NavTab;
  setActiveTab: (tab: NavTab) => void;
  meta: AppMetaResponse | null;
  symbols: string[];
  activeSymbol: string | null;
  setActiveSymbol: (symbol: string | null) => void;
  sessionVersion: number;
  bootstrapLoading: boolean;
  bootstrapError: string | null;
  resettingDemo: boolean;
  toasts: ToastMessage[];
  notify: (tone: ToastTone, title: string, description?: string) => void;
  dismissToast: (id: string) => void;
  refreshBootstrap: () => Promise<void>;
  refreshSymbols: (preferredSymbol?: string | null) => Promise<string[]>;
  handleDemoReset: () => Promise<boolean>;
}

export const AppContext = createContext<AppContextValue | null>(null);
