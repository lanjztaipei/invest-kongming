import { AlertCircle, RefreshCw } from "lucide-react";
import type { ReactNode } from "react";
import { useApp } from "../../context/useApp";
import { ToastContainer } from "../common/ToastContainer";
import { TopNav } from "./TopNav";

export function AppShell({ children }: { children: ReactNode }) {
  const {
    bootstrapError,
    bootstrapLoading,
    refreshBootstrap,
    toasts,
    dismissToast,
  } = useApp();

  return (
    <div className="flex min-h-screen flex-col bg-slate-50 text-slate-900">
      <TopNav />

      <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-6 sm:px-6 lg:px-8">
        {bootstrapError && (
          <div
            role="alert"
            className="mb-6 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900"
          >
            <div className="flex items-center gap-2.5">
              <AlertCircle className="h-5 w-5 shrink-0 text-rose-600" />
              <span>{bootstrapError}</span>
            </div>
            <button
              type="button"
              disabled={bootstrapLoading}
              onClick={() => {
                void refreshBootstrap();
              }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-white px-3 py-1.5 text-xs font-medium text-rose-800 transition-colors hover:bg-rose-100/60 disabled:opacity-50"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${bootstrapLoading ? "animate-spin" : ""}`}
              />
              <span>重新連線</span>
            </button>
          </div>
        )}

        {children}
      </main>

      <footer className="border-t border-slate-200/80 bg-white">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-2 px-4 py-3 text-xs text-slate-500 sm:px-6 lg:px-8">
          <span>Invest Kongming（孔明）· Volatility-Adaptive Grid (VAG Grid)</span>
          <span>
            每日建議維護作業視窗：20:00–21:00 ET（台灣冬令 09:00–10:00 / 夏令 08:00–09:00）
          </span>
        </div>
      </footer>

      <ToastContainer toasts={toasts} onDismiss={dismissToast} />
    </div>
  );
}
