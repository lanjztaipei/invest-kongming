import {
  Briefcase,
  Calculator,
  ClipboardCheck,
  Compass,
  RotateCcw,
} from "lucide-react";
import { useState } from "react";
import type { NavTab } from "../../context/appContextDef";
import { useApp } from "../../context/useApp";
import { ConfirmDialog } from "../common/ConfirmDialog";

interface NavItem {
  id: NavTab;
  label: string;
  enLabel: string;
  Icon: typeof Calculator;
}

const NAV_ITEMS: NavItem[] = [
  { id: "calculator", label: "策略試算", enLabel: "Calculator", Icon: Calculator },
  { id: "holdings", label: "持股與結算", enLabel: "Holdings", Icon: Briefcase },
  {
    id: "orders",
    label: "下單審查佇列",
    enLabel: "Order Queue",
    Icon: ClipboardCheck,
  },
];

export function TopNav() {
  const {
    activeTab,
    setActiveTab,
    meta,
    brokerHealth,
    pendingOrdersCount,
    resettingDemo,
    handleDemoReset,
  } = useApp();
  const [confirmResetOpen, setConfirmResetOpen] = useState(false);

  const isDemo = meta?.app_mode === "demo";
  const modeLabel =
    meta === null
      ? "Connecting…"
      : isDemo
        ? "Cloud Demo (Mock)"
        : meta.broker === "ibkr"
          ? "Self-Hosted (IBKR)"
          : "Self-Hosted (Mock)";

  const modeBadgeClass =
    meta === null
      ? "border-slate-200 bg-slate-100 text-slate-600"
      : isDemo
        ? "border-sky-200 bg-sky-50 text-sky-800"
        : "border-emerald-200 bg-emerald-50 text-emerald-800";

  const modeDotClass =
    meta === null
      ? "bg-slate-400"
      : isDemo
        ? "bg-sky-500"
        : brokerHealth?.connected
          ? "bg-emerald-500"
          : "bg-amber-500";

  const onConfirmReset = async () => {
    const ok = await handleDemoReset();
    if (ok) {
      setConfirmResetOpen(false);
    }
  };

  return (
    <>
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur-xs">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6 lg:px-8">
          {/* Brand */}
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-slate-900 text-white shadow-xs">
              <Compass className="h-5 w-5" />
            </div>
            <div className="leading-tight">
              <div className="flex items-center gap-2">
                <span className="text-base font-bold tracking-tight text-slate-900">
                  Invest Kongming
                </span>
                <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-semibold text-slate-600">
                  孔明
                </span>
              </div>
              <p className="text-[11px] font-medium text-slate-500">
                VAG Grid Decision &amp; Order Review Desk
              </p>
            </div>
          </div>

          {/* Primary Navigation */}
          <nav
            aria-label="主導覽"
            className="order-3 flex w-full items-center gap-1 rounded-xl border border-slate-200 bg-slate-100/80 p-1 sm:order-2 sm:w-auto"
          >
            {NAV_ITEMS.map(({ id, label, Icon }) => {
              const isActive = activeTab === id;
              return (
                <button
                  key={id}
                  type="button"
                  onClick={() => setActiveTab(id)}
                  className={`flex flex-1 items-center justify-center gap-2 rounded-lg px-3.5 py-1.5 text-sm font-medium transition-all sm:flex-initial ${
                    isActive
                      ? "bg-white text-slate-900 shadow-xs ring-1 ring-slate-200/80"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  <Icon
                    className={`h-4 w-4 ${isActive ? "text-sky-600" : "text-slate-400"}`}
                  />
                  <span>{label}</span>
                  {id === "orders" && pendingOrdersCount > 0 && (
                    <span className="tabular-nums rounded-full bg-amber-100 px-1.5 py-0.5 text-[11px] font-semibold text-amber-800">
                      {pendingOrdersCount}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>

          {/* Runtime Mode Badge & Demo Reset */}
          <div className="order-2 flex items-center gap-2.5 sm:order-3">
            <span
              title={brokerHealth?.message ?? "執行模式狀態"}
              className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-semibold ${modeBadgeClass}`}
            >
              <span className={`h-2 w-2 rounded-full ${modeDotClass}`} />
              <span>{modeLabel}</span>
            </span>

            {meta?.demo_reset_enabled && (
              <button
                type="button"
                disabled={resettingDemo}
                onClick={() => setConfirmResetOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 shadow-2xs transition-colors hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900 disabled:opacity-50"
              >
                <RotateCcw
                  className={`h-3.5 w-3.5 ${resettingDemo ? "animate-spin" : ""}`}
                />
                <span>重置範例資料</span>
              </button>
            )}
          </div>
        </div>
      </header>

      <ConfirmDialog
        open={confirmResetOpen}
        title="重置 Demo 範例資料？"
        description="這將清空您目前工作階段中的所有持股異動與訂單紀錄，並還原為 5 檔預設美股／ETF（AAPL、GOOGL、MSFT、NVDA、GLDM）。其他訪客的資料不受影響。"
        confirmLabel="確認重置"
        cancelLabel="保留現狀"
        tone="warning"
        loading={resettingDemo}
        onConfirm={() => {
          void onConfirmReset();
        }}
        onCancel={() => setConfirmResetOpen(false)}
      />
    </>
  );
}
