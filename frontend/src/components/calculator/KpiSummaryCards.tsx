import Decimal from "decimal.js";
import {
  AlertTriangle,
  Layers,
  PiggyBank,
  ShieldCheck,
  Wallet,
} from "lucide-react";
import type { CalculatorComputeResponse } from "../../types/api";
import { FEE_PRESET_MAP } from "../../utils/fees";
import {
  formatCurrency,
  formatPercent,
  formatPrice,
  formatShares,
} from "../../utils/format";

export interface KpiSummaryCardsProps {
  result: CalculatorComputeResponse;
}

export function KpiSummaryCards({ result }: KpiSummaryCardsProps) {
  const { dashboard, params_summary: summary, mode, fee_schedule } = result;
  const utilizationNum = Math.min(
    100,
    Math.max(0, new Decimal(dashboard.utilization_pct).times(100).toNumber()),
  );
  const remainingCashDecimal = new Decimal(dashboard.remaining_cash);
  const openBuyFeesDec = new Decimal(dashboard.open_buy_fees);

  return (
    <div className="space-y-4">
      {/* Strategy Warnings */}
      {dashboard.warnings.length > 0 && (
        <div className="space-y-2">
          {dashboard.warnings.map((warning) => (
            <div
              key={warning.code}
              role="alert"
              className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900"
            >
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
              <div>
                <span className="font-mono text-xs font-bold">
                  {warning.code}
                </span>
                <span className="mx-1.5 text-amber-400">·</span>
                <span>{warning.message}</span>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* 4 Primary KPI Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {/* Card 1: Capital Utilization */}
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-2xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500">
              資金利用率
            </span>
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-sky-50 text-sky-600">
              <PiggyBank className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-2 flex items-baseline justify-between gap-2">
            <span className="tabular-nums font-mono text-2xl font-bold text-slate-900">
              {formatPercent(dashboard.utilization_pct)}
            </span>
            <span className="shrink-0 whitespace-nowrap rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] font-medium text-slate-600">
              {mode === "new" ? "mode: new" : "mode: rebalance"}
            </span>
          </div>
          <div className="mt-2.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
            <div
              className={`h-full rounded-full transition-all ${
                utilizationNum >= 95 ? "bg-amber-500" : "bg-sky-600"
              }`}
              style={{ width: `${utilizationNum}%` }}
            />
          </div>
          <div className="mt-2.5 flex items-center justify-between text-xs text-slate-500">
            <span>
              已投入{" "}
              <strong className="tabular-nums font-mono text-slate-800">
                {formatCurrency(dashboard.invested_capital)}
              </strong>
            </span>
            <span
              className={
                remainingCashDecimal.isNegative()
                  ? "font-medium text-rose-600"
                  : ""
              }
            >
              餘額{" "}
              <strong className="tabular-nums font-mono text-slate-800">
                {formatCurrency(dashboard.remaining_cash)}
              </strong>
            </span>
          </div>
        </div>

        {/* Card 2: Safe Drop Coverage */}
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-2xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500">
              剩餘安全跌幅覆蓋
            </span>
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-emerald-50 text-emerald-600">
              <ShieldCheck className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-2 flex items-baseline justify-between gap-2">
            <span className="tabular-nums font-mono text-2xl font-bold text-emerald-700">
              {formatPercent(dashboard.remaining_coverage_pct)}
            </span>
            <span className="tabular-nums font-mono text-xs text-slate-500">
              剩 {summary.remaining_grid_levels} / {summary.total_grid_levels} 層
            </span>
          </div>
          <p className="mt-3 text-xs text-slate-500">
            滿倉複利安全跌幅{" "}
            <strong className="tabular-nums font-mono text-slate-800">
              {formatPercent(summary.max_safe_drop_pct)}
            </strong>
          </p>
          <p className="mt-1 text-xs text-slate-500">
            目標上限{" "}
            <strong className="tabular-nums font-mono text-slate-800">
              {formatPercent(summary.max_depth_pct)}
            </strong>
            <span className="mx-1.5 text-slate-300">|</span>
            間距{" "}
            <strong className="tabular-nums font-mono text-slate-800">
              {formatPercent(summary.grid_step_pct)}
            </strong>
          </p>
        </div>

        {/* Card 3: Position & Anchor */}
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-2xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500">
              總持股與成本結構
            </span>
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600">
              <Layers className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-2 flex items-baseline justify-between gap-2">
            <span className="tabular-nums font-mono text-2xl font-bold text-slate-900">
              {formatShares(dashboard.total_shares)}
              <span className="ml-1 font-sans text-xs font-medium text-slate-500">
                股
              </span>
            </span>
            <span className="tabular-nums font-mono text-xs text-slate-500">
              均價 {formatPrice(dashboard.average_cost)}
            </span>
          </div>
          <p className="mt-3 text-xs text-slate-500">
            底倉{" "}
            <strong className="tabular-nums font-mono text-slate-800">
              {formatShares(dashboard.base_shares)}
            </strong>{" "}
            股<span className="mx-1.5 text-slate-300">|</span>
            網格{" "}
            <strong className="tabular-nums font-mono text-slate-800">
              {formatShares(dashboard.grid_shares)}
            </strong>{" "}
            股
          </p>
          <p className="mt-1 text-xs text-slate-500">
            固定錨點{" "}
            <strong className="tabular-nums font-mono text-slate-800">
              {formatPrice(dashboard.anchor_price)}
            </strong>
          </p>
        </div>

        {/* Card 4: Effective Budget & Buy Fees */}
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-2xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500">
              有效總預算與買入費
            </span>
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-amber-50 text-amber-600">
              <Wallet className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-2 flex items-baseline justify-between gap-2">
            <span className="tabular-nums font-mono text-2xl font-bold text-slate-900">
              {formatCurrency(dashboard.effective_budget)}
            </span>
            <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-medium text-slate-600">
              {FEE_PRESET_MAP[fee_schedule.preset].shortLabel}
            </span>
          </div>
          <p className="mt-3 text-xs text-slate-500">
            投入總預算{" "}
            <strong className="tabular-nums font-mono text-slate-800">
              {formatCurrency(dashboard.budget)}
            </strong>
          </p>
          <p className="mt-1 text-xs text-slate-500">
            已付／預估買入費{" "}
            <strong
              className={`tabular-nums font-mono ${
                openBuyFeesDec.gt(0) ? "text-rose-700" : "text-slate-700"
              }`}
            >
              {formatCurrency(dashboard.open_buy_fees)}
            </strong>
          </p>
        </div>
      </div>

      {/* Strategy Params Summary Strip */}
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-xl border border-slate-200/80 bg-white px-4 py-2.5 text-xs text-slate-600 shadow-2xs">
        <span className="font-semibold text-slate-800">接刀策略參數</span>
        <span>
          <span className="font-mono text-slate-400">grid_step_pct</span>{" "}
          <strong className="tabular-nums font-mono text-slate-900">
            {formatPercent(summary.grid_step_pct)}
          </strong>
        </span>
        <span>
          <span className="font-mono text-slate-400">trail_buffer_pct</span>{" "}
          <strong className="tabular-nums font-mono text-slate-900">
            {formatPercent(summary.trail_buffer_pct)}
          </strong>
        </span>
        <span>
          <span className="font-mono text-slate-400">
            stop_limit_slippage_pct
          </span>{" "}
          <strong className="tabular-nums font-mono text-slate-900">
            {formatPercent(summary.stop_limit_slippage_pct)}
          </strong>
        </span>
        <span>
          <span className="font-mono text-slate-400">max_depth_pct</span>{" "}
          <strong className="tabular-nums font-mono text-slate-900">
            {formatPercent(summary.max_depth_pct)}
          </strong>
        </span>
        <span>
          <span className="font-mono text-slate-400">total_grid_levels</span>{" "}
          <strong className="tabular-nums font-mono text-slate-900">
            {summary.total_grid_levels}
          </strong>
        </span>
      </div>
    </div>
  );
}
