import Decimal from "decimal.js";
import {
  Briefcase,
  Calculator,
  CheckCircle2,
  Edit3,
  History,
  Loader2,
  Plus,
  Receipt,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  deleteHolding,
  deleteHoldingLot,
  fetchHolding,
  fetchHoldingSettlements,
  fetchPortfolioFeeSummary,
  getErrorMessage,
} from "../api";
import { ConfirmDialog } from "../components/common/ConfirmDialog";
import { LotFormModal } from "../components/holdings/LotFormModal";
import { SettleLotModal } from "../components/holdings/SettleLotModal";
import { UpsertHoldingModal } from "../components/holdings/UpsertHoldingModal";
import { useApp } from "../context/useApp";
import type {
  HoldingResponse,
  PortfolioFeeSummaryResponse,
  SettleLotResponse,
  SettlementRecord,
  SettlementSummary,
  StoredLot,
} from "../types/api";
import {
  FEE_PRESET_MAP,
  feeScheduleFromHolding,
  getFeeDragInfo,
} from "../utils/fees";
import {
  formatCurrency,
  formatDateTime,
  formatPercent,
  formatPrice,
  formatShares,
} from "../utils/format";

export function HoldingsPage() {
  const {
    symbols,
    activeSymbol,
    setActiveSymbol,
    setActiveTab,
    sessionVersion,
    bootstrapLoading,
    refreshSymbols,
    notify,
  } = useApp();

  const [selectedSymbol, setSelectedSymbol] = useState<string | null>(
    activeSymbol,
  );
  const [holding, setHolding] = useState<HoldingResponse | null>(null);
  const [settlements, setSettlements] = useState<SettlementRecord[]>([]);
  const [portfolioSummary, setPortfolioSummary] =
    useState<PortfolioFeeSummaryResponse | null>(null);
  const [loadingHolding, setLoadingHolding] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [holdingModal, setHoldingModal] = useState<{
    open: boolean;
    mode: "create" | "edit";
  }>({ open: false, mode: "create" });

  const [lotModal, setLotModal] = useState<{
    open: boolean;
    mode: "create" | "edit";
    lot: StoredLot | null;
  }>({ open: false, mode: "create", lot: null });

  const [settleTarget, setSettleTarget] = useState<StoredLot | null>(null);
  const [recentSettlement, setRecentSettlement] = useState<{
    symbol: string;
    summary: SettlementSummary;
  } | null>(null);

  const [deleteHoldingConfirmOpen, setDeleteHoldingConfirmOpen] =
    useState(false);
  const [deletingHolding, setDeletingHolding] = useState(false);

  const [deleteLotTarget, setDeleteLotTarget] = useState<StoredLot | null>(
    null,
  );
  const [deletingLot, setDeletingLot] = useState(false);

  // Clear post-settlement receipt banner on Demo session reset
  useEffect(() => {
    setRecentSettlement(null);
  }, [sessionVersion]);

  // Keep selectedSymbol synced with valid symbols
  useEffect(() => {
    if (bootstrapLoading) {
      return;
    }
    if (selectedSymbol && symbols.includes(selectedSymbol)) {
      return;
    }
    if (activeSymbol && symbols.includes(activeSymbol)) {
      setSelectedSymbol(activeSymbol);
      return;
    }
    setSelectedSymbol(symbols[0] ?? null);
  }, [symbols, activeSymbol, selectedSymbol, bootstrapLoading]);

  const loadPortfolioSummary = useCallback(async (signal?: AbortSignal) => {
    try {
      const summary = await fetchPortfolioFeeSummary(50, signal);
      if (!signal?.aborted) {
        setPortfolioSummary(summary);
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
    }
  }, []);

  useEffect(() => {
    if (bootstrapLoading) {
      return;
    }
    const controller = new AbortController();
    void loadPortfolioSummary(controller.signal);
    return () => controller.abort();
  }, [bootstrapLoading, sessionVersion, symbols, loadPortfolioSummary]);

  const loadHoldingDetail = useCallback(
    async (sym: string, signal?: AbortSignal) => {
      setLoadingHolding(true);
      setLoadError(null);
      try {
        const [res, hist] = await Promise.all([
          fetchHolding(sym, signal),
          fetchHoldingSettlements(sym, signal).catch((err) => {
            if (err instanceof DOMException && err.name === "AbortError") {
              throw err;
            }
            return null;
          }),
        ]);
        if (!signal?.aborted) {
          setHolding(res);
          setSettlements(hist?.settlements ?? []);
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        if (!signal?.aborted) {
          setLoadError(getErrorMessage(err, `無法載入 ${sym} 持股資料`));
          setHolding(null);
          setSettlements([]);
        }
      } finally {
        if (!signal?.aborted) {
          setLoadingHolding(false);
        }
      }
    },
    [],
  );

  useEffect(() => {
    if (bootstrapLoading) {
      return;
    }
    if (!selectedSymbol || !symbols.includes(selectedSymbol)) {
      setHolding(null);
      setSettlements([]);
      return;
    }
    const controller = new AbortController();
    void loadHoldingDetail(selectedSymbol, controller.signal);
    return () => controller.abort();
  }, [selectedSymbol, symbols, sessionVersion, bootstrapLoading, loadHoldingDetail]);

  const stats = useMemo(() => {
    if (!holding) {
      return null;
    }
    let totalShares = 0;
    let baseShares = 0;
    let gridShares = 0;
    let invested = new Decimal(0);

    for (const lot of holding.lots) {
      totalShares += lot.shares;
      if (lot.type === "base") {
        baseShares += lot.shares;
      } else {
        gridShares += lot.shares;
      }
      invested = invested.plus(new Decimal(lot.price).times(lot.shares));
    }

    // Scheme A strict cashflow: budget + gross_realized_profit - total_fees_paid
    const effectiveBudget = new Decimal(holding.budget)
      .plus(holding.realized_profit)
      .minus(holding.total_fees_paid);
    const avgCost =
      totalShares > 0 ? invested.div(totalShares).toFixed(2) : null;
    const utilization = effectiveBudget.gt(0)
      ? invested.div(effectiveBudget).toFixed(6)
      : "0";

    return {
      totalShares,
      baseShares,
      gridShares,
      invested: invested.toFixed(2),
      effectiveBudget: effectiveBudget.toFixed(2),
      avgCost,
      utilization,
    };
  }, [holding]);

  const hasBaseLot = useMemo(
    () => holding?.lots.some((lot) => lot.type === "base") ?? false,
    [holding],
  );

  const handleSelectSymbol = (sym: string) => {
    setSelectedSymbol(sym);
    setActiveSymbol(sym);
    setRecentSettlement(null);
  };

  const handleHoldingSaved = async (
    saved: HoldingResponse,
    isCreate: boolean,
  ) => {
    setHoldingModal({ open: false, mode: "create" });
    setHolding(saved);
    setSelectedSymbol(saved.symbol);
    setActiveSymbol(saved.symbol);
    await refreshSymbols(saved.symbol);
    void loadPortfolioSummary();
    notify(
      "success",
      isCreate
        ? `已建立標的 ${saved.symbol}`
        : `已更新 ${saved.symbol} 策略參數`,
      isCreate && saved.lots.length > 0
        ? `系統已依初始底倉比例自動建立 ${saved.lots[0]?.shares ?? 0} 股底倉。`
        : undefined,
    );
  };

  const handleConfirmDeleteHolding = async () => {
    if (!holding) return;
    setDeletingHolding(true);
    const targetSym = holding.symbol;
    try {
      await deleteHolding(targetSym);
      setDeleteHoldingConfirmOpen(false);
      setHolding(null);
      setRecentSettlement(null);
      const nextSymbols = await refreshSymbols();
      const nextSym = nextSymbols[0] ?? null;
      setSelectedSymbol(nextSym);
      void loadPortfolioSummary();
      notify("success", `已刪除標的 ${targetSym}`, "該標的設定與持股明細已清除。");
    } catch (err) {
      notify("error", `刪除 ${targetSym} 失敗`, getErrorMessage(err));
    } finally {
      setDeletingHolding(false);
    }
  };

  const handleLotSaved = (updated: HoldingResponse, isCreate: boolean) => {
    setLotModal({ open: false, mode: "create", lot: null });
    setHolding(updated);
    void loadPortfolioSummary();
    notify(
      "success",
      isCreate
        ? `已新增 ${updated.symbol} 持股明細`
        : `已更新 ${updated.symbol} 持股明細`,
    );
  };

  const handleConfirmDeleteLot = async () => {
    if (!holding || !deleteLotTarget) return;
    setDeletingLot(true);
    try {
      const updated = await deleteHoldingLot(holding.symbol, deleteLotTarget.id);
      setHolding(updated);
      setDeleteLotTarget(null);
      void loadPortfolioSummary();
      notify("success", `已刪除 ${holding.symbol} 持股紀錄`);
    } catch (err) {
      notify("error", "刪除持股失敗", getErrorMessage(err));
    } finally {
      setDeletingLot(false);
    }
  };

  const handleLotSettled = (response: SettleLotResponse) => {
    setSettleTarget(null);
    setHolding(response.holding);
    setRecentSettlement({
      symbol: response.holding.symbol,
      summary: response.settlement,
    });
    void loadHoldingDetail(response.holding.symbol);
    void loadPortfolioSummary();
    notify(
      "success",
      `${response.holding.symbol} 停利結算完成`,
      `淨獲利 ${formatCurrency(response.settlement.net_gain, { signed: true })}（毛利 ${formatCurrency(response.settlement.gross_gain)} · 手續費 -${formatCurrency(response.settlement.total_fee)}）· 賣 ${response.settlement.sell_shares} 股、留 ${response.settlement.retain_shares} 股`,
    );
  };

  const jumpToCalculator = (sym: string) => {
    setActiveSymbol(sym);
    setActiveTab("calculator");
  };

  const portfolioDragInfo = useMemo(() => {
    if (!portfolioSummary) return null;
    return getFeeDragInfo(
      portfolioSummary.overall_realized_fee_drag_pct,
      portfolioSummary.total_net_realized_profit,
      portfolioSummary.total_realized_fees,
    );
  }, [portfolioSummary]);

  return (
    <div className="space-y-5">
      {/* Cross-Symbol Portfolio Fee & Profit Overview */}
      {portfolioSummary && portfolioSummary.symbol_count > 0 && portfolioDragInfo && (
        <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-2xs sm:px-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-slate-900 text-white">
                <Receipt className="h-4 w-4" />
              </span>
              <div>
                <h2 className="text-xs font-bold text-slate-900">
                  全投資組合手續費與網格獲利統計（跨 {portfolioSummary.symbol_count} 檔標的 ·{" "}
                  {portfolioSummary.settlement_count} 筆結算）
                </h2>
                <p className="text-[11px] text-slate-500">
                  已結算網格毛利{" "}
                  <strong className="tabular-nums font-mono text-slate-800">
                    {formatCurrency(portfolioSummary.total_gross_realized_profit)}
                  </strong>
                  {" − "}已結算手續費{" "}
                  <strong className="tabular-nums font-mono text-rose-700">
                    {formatCurrency(portfolioSummary.total_realized_fees)}
                  </strong>
                  {" ＝ "}淨獲利{" "}
                  <strong className="tabular-nums font-mono text-emerald-700">
                    {formatCurrency(portfolioSummary.total_net_realized_profit, {
                      signed: true,
                    })}
                  </strong>
                  <span className="mx-1.5 text-slate-300">|</span>
                  未平倉買入費{" "}
                  <strong className="tabular-nums font-mono text-slate-700">
                    {formatCurrency(portfolioSummary.total_open_buy_fees)}
                  </strong>
                  （總支出{" "}
                  <strong className="tabular-nums font-mono text-slate-800">
                    {formatCurrency(portfolioSummary.total_fees_paid)}
                  </strong>
                  ）
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2.5">
              <span
                className={`rounded-full px-2.5 py-1 font-mono text-xs font-semibold ${portfolioDragInfo.badgeClass}`}
              >
                網格費損率 {portfolioDragInfo.pctText}（{portfolioDragInfo.label}）
              </span>
            </div>
          </div>

          {new Decimal(portfolioSummary.total_gross_realized_profit).gt(0) && (() => {
            const gross = new Decimal(portfolioSummary.total_gross_realized_profit);
            const feePct = Math.min(
              100,
              Math.max(
                0,
                new Decimal(portfolioSummary.total_realized_fees)
                  .div(gross)
                  .times(100)
                  .toNumber(),
              ),
            );
            const netPct = Math.max(0, 100 - feePct);
            return (
              <div className="mt-3 flex h-2 w-full overflow-hidden rounded-full bg-slate-100">
                <div
                  className="h-full bg-emerald-500"
                  style={{ width: `${netPct}%` }}
                  title={`淨獲利佔比 ${netPct.toFixed(2)}%`}
                />
                <div
                  className={`h-full ${
                    portfolioDragInfo.tone === "danger"
                      ? "bg-rose-500"
                      : "bg-amber-500"
                  }`}
                  style={{ width: `${feePct}%` }}
                  title={`已結算手續費侵蝕 ${feePct.toFixed(2)}%`}
                />
              </div>
            );
          })()}
        </section>
      )}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
      {/* Left Sidebar: Saved Tickers */}
      <aside className="lg:col-span-3">
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-2xs">
          <div className="flex items-center justify-between gap-2 border-b border-slate-100 pb-3">
            <div>
              <h1 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <Briefcase className="h-4 w-4 text-sky-600" />
                <span>持股標的清單</span>
              </h1>
              <p className="mt-0.5 text-xs text-slate-500">
                共 {symbols.length} 檔追蹤標的
              </p>
            </div>
            <button
              type="button"
              onClick={() => setHoldingModal({ open: true, mode: "create" })}
              className="inline-flex items-center gap-1 rounded-lg bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-white shadow-2xs transition-colors hover:bg-slate-800"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>新增標的</span>
            </button>
          </div>

          <div className="mt-3 space-y-1.5">
            {bootstrapLoading ? (
              <div className="flex items-center gap-2 py-4 text-xs text-slate-500">
                <Loader2 className="h-4 w-4 animate-spin" />
                <span>載入標的清單中…</span>
              </div>
            ) : symbols.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50 p-4 text-center text-xs text-slate-500">
                尚無持股標的，請點擊「新增標的」建立第一檔 VAG Grid 部位。
              </div>
            ) : (
              symbols.map((sym) => {
                const isSelected = sym === selectedSymbol;
                return (
                  <button
                    key={sym}
                    type="button"
                    onClick={() => handleSelectSymbol(sym)}
                    className={`flex w-full items-center justify-between rounded-xl border px-3.5 py-2.5 text-left transition-all ${
                      isSelected
                        ? "border-sky-600 bg-sky-50/80 text-sky-950 shadow-2xs"
                        : "border-transparent bg-slate-50/70 text-slate-700 hover:border-slate-200 hover:bg-white"
                    }`}
                  >
                    <span className="font-mono text-sm font-bold">{sym}</span>
                    {isSelected && (
                      <span className="h-2 w-2 rounded-full bg-sky-600" />
                    )}
                  </button>
                );
              })
            )}
          </div>
        </div>
      </aside>

      {/* Right Workspace: Selected Holding Details & Lots */}
      <div className="space-y-5 lg:col-span-9">
        {recentSettlement && (
          <div
            role="status"
            className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-emerald-200 bg-emerald-50/90 px-5 py-4 text-sm text-emerald-950 shadow-2xs"
          >
            <div className="flex items-start gap-3">
              <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600" />
              <div>
                <div className="font-bold">
                  {recentSettlement.symbol} 停利結算已完成（出場價{" "}
                  {formatPrice(recentSettlement.summary.exit_price)}）
                </div>
                <p className="mt-0.5 text-xs text-emerald-800">
                  本次毛利{" "}
                  <strong className="font-mono">
                    {formatCurrency(recentSettlement.summary.gross_gain, {
                      signed: true,
                    })}
                  </strong>
                  ，來回手續費{" "}
                  <strong className="font-mono text-rose-700">
                    -{formatCurrency(recentSettlement.summary.total_fee)}
                  </strong>
                  ，淨獲利{" "}
                  <strong className="font-mono">
                    {formatCurrency(recentSettlement.summary.net_gain, {
                      signed: true,
                    })}
                  </strong>
                  ；賣出{" "}
                  <strong className="font-mono">
                    {formatShares(recentSettlement.summary.sell_shares)} 股
                  </strong>
                  、少賣留股{" "}
                  <strong className="font-mono">
                    +{formatShares(recentSettlement.summary.retain_shares)} 股
                  </strong>
                  ，最新底倉獲利池{" "}
                  <strong className="font-mono">
                    {formatCurrency(recentSettlement.summary.base_profit_pool)}
                  </strong>
                  。
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => jumpToCalculator(recentSettlement.symbol)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-800"
              >
                <Calculator className="h-3.5 w-3.5" />
                <span>前往策略試算重新排程</span>
              </button>
              <button
                type="button"
                onClick={() => setRecentSettlement(null)}
                aria-label="關閉結算摘要"
                className="rounded-lg p-1 text-emerald-700 hover:bg-emerald-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>
        )}

        {loadError && (
          <div
            role="alert"
            className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900"
          >
            {loadError}
          </div>
        )}

        {loadingHolding ? (
          <div className="flex min-h-[280px] flex-col items-center justify-center rounded-2xl border border-slate-200 bg-white p-8 shadow-2xs">
            <Loader2 className="h-6 w-6 animate-spin text-sky-600" />
            <p className="mt-2.5 text-sm text-slate-500">載入持股明細中…</p>
          </div>
        ) : !holding || !stats ? (
          <div className="flex min-h-[280px] flex-col items-center justify-center rounded-2xl border border-slate-200 bg-white p-8 text-center shadow-2xs">
            <Briefcase className="h-8 w-8 text-slate-300" />
            <p className="mt-3 text-sm font-semibold text-slate-700">
              尚未選取或建立持股標的
            </p>
            <p className="mt-1 text-xs text-slate-500">
              請從左側選取既有標的，或新增一檔美股開始管理持股與停利結算。
            </p>
            <button
              type="button"
              onClick={() => setHoldingModal({ open: true, mode: "create" })}
              className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-4 py-2 text-xs font-medium text-white hover:bg-slate-800"
            >
              <Plus className="h-4 w-4" />
              <span>新增第一個標的</span>
            </button>
          </div>
        ) : (
          <>
            {/* Holding Summary Card */}
            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs">
              <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-4">
                <div>
                  <div className="flex flex-wrap items-center gap-2.5">
                    <h2 className="font-mono text-2xl font-bold tracking-tight text-slate-900">
                      {holding.symbol}
                    </h2>
                    <span className="rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-0.5 font-mono text-[11px] font-semibold text-indigo-700">
                      費率：{FEE_PRESET_MAP[holding.fee_preset].shortLabel}
                    </span>
                    {holding.atr_14_pct && holding.atr_50_pct && (
                      <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 font-mono text-[11px] font-medium text-slate-600">
                        ATR14 {formatPercent(holding.atr_14_pct)} · ATR50{" "}
                        {formatPercent(holding.atr_50_pct)}
                        {holding.atr_date ? ` (${holding.atr_date})` : ""}
                      </span>
                    )}
                  </div>
                  <p className="mt-1 text-xs text-slate-500">
                    固定錨點{" "}
                    <strong className="tabular-nums font-mono text-slate-800">
                      {formatPrice(holding.initial_price)}
                    </strong>
                    <span className="mx-1.5 text-slate-300">|</span>
                    底倉比例{" "}
                    <strong className="tabular-nums font-mono text-slate-800">
                      {formatPercent(holding.base_ratio, 0)}
                    </strong>
                    <span className="mx-1.5 text-slate-300">|</span>
                    倍數（Step {holding.grid_step_atr_mult}x / Trail{" "}
                    {holding.trail_buffer_atr_mult}x / Slip{" "}
                    {holding.stop_limit_slippage_atr_mult}x / TP{" "}
                    {holding.take_profit_atr_mult}x / Depth{" "}
                    {holding.max_depth_atr_mult}x）
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => jumpToCalculator(holding.symbol)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white shadow-2xs transition-colors hover:bg-sky-700"
                  >
                    <Calculator className="h-3.5 w-3.5" />
                    <span>前往策略試算</span>
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      setHoldingModal({ open: true, mode: "edit" })
                    }
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-50"
                  >
                    <Edit3 className="h-3.5 w-3.5" />
                    <span>編輯參數</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setDeleteHoldingConfirmOpen(true)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-white px-3 py-1.5 text-xs font-medium text-rose-700 transition-colors hover:bg-rose-50"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    <span>刪除標的</span>
                  </button>
                </div>
              </div>

              {/* 4 KPI Metrics */}
              <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className="rounded-xl bg-slate-50/90 p-3.5">
                  <div className="text-[11px] font-medium text-slate-500">
                    有效總預算（方案 A）
                  </div>
                  <div className="tabular-nums mt-1 font-mono text-base font-bold text-slate-900">
                    {formatCurrency(stats.effectiveBudget)}
                  </div>
                  <div className="tabular-nums mt-0.5 font-mono text-[11px] text-slate-500">
                    基礎 {formatCurrency(holding.budget)} − 總費{" "}
                    {formatCurrency(holding.total_fees_paid)}
                  </div>
                </div>

                <div className="rounded-xl bg-slate-50/90 p-3.5">
                  <div className="text-[11px] font-medium text-slate-500">
                    已投入資金（利用率）
                  </div>
                  <div className="tabular-nums mt-1 font-mono text-base font-bold text-slate-900">
                    {formatCurrency(stats.invested)}
                  </div>
                  <div className="tabular-nums mt-0.5 font-mono text-[11px] text-sky-700">
                    利用率 {formatPercent(stats.utilization)} · 買費{" "}
                    {formatCurrency(holding.open_buy_fees)}
                  </div>
                </div>

                <div className="rounded-xl bg-slate-50/90 p-3.5">
                  <div className="text-[11px] font-medium text-slate-500">
                    總持股（底倉 / 網格）
                  </div>
                  <div className="tabular-nums mt-1 font-mono text-base font-bold text-slate-900">
                    {formatShares(stats.totalShares)} 股
                  </div>
                  <div className="tabular-nums mt-0.5 font-mono text-[11px] text-slate-500">
                    底 {formatShares(stats.baseShares)} / 網{" "}
                    {formatShares(stats.gridShares)} · 均價{" "}
                    {formatPrice(stats.avgCost)}
                  </div>
                </div>

                <div className="rounded-xl bg-slate-50/90 p-3.5">
                  {(() => {
                    const dragInfo = getFeeDragInfo(
                      holding.realized_fee_drag_pct,
                      holding.net_realized_profit,
                      holding.realized_fees,
                    );
                    return (
                      <>
                        <div className="flex items-center justify-between gap-1 text-[11px] font-medium text-slate-500">
                          <span>已實現淨利 / 費損</span>
                          {new Decimal(holding.realized_profit).gt(0) && (
                            <span
                              className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${dragInfo.badgeClass}`}
                            >
                              費 {dragInfo.pctText}
                            </span>
                          )}
                        </div>
                        <div
                          className={`tabular-nums mt-1 font-mono text-base font-bold ${
                            new Decimal(holding.net_realized_profit).lt(0)
                              ? "text-rose-700"
                              : "text-emerald-700"
                          }`}
                        >
                          {formatCurrency(holding.net_realized_profit, {
                            signed: true,
                          })}
                        </div>
                        <div className="tabular-nums mt-0.5 font-mono text-[11px] text-slate-500">
                          毛 {formatCurrency(holding.realized_profit)} · 費{" "}
                          {formatCurrency(holding.realized_fees)} · 池{" "}
                          <span className="text-indigo-700">
                            {formatCurrency(holding.base_profit_pool)}
                          </span>
                        </div>
                      </>
                    );
                  })()}
                </div>
              </div>
            </section>

            {/* Lots CRUD & Settlement Table */}
            <section className="rounded-2xl border border-slate-200 bg-white shadow-2xs">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
                <div>
                  <h3 className="text-sm font-bold text-slate-900">
                    已成交持股明細（Lots）
                  </h3>
                  <p className="mt-0.5 text-xs text-slate-500">
                    對已達標之 <code className="font-mono">grid</code> 部位點擊「停利結算」，可即時試算並將少賣留股併入底倉
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() =>
                    setLotModal({ open: true, mode: "create", lot: null })
                  }
                  className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white shadow-2xs transition-colors hover:bg-slate-800"
                >
                  <Plus className="h-3.5 w-3.5" />
                  <span>新增持股 (Lot)</span>
                </button>
              </div>

              {holding.lots.length === 0 ? (
                <div className="px-5 py-10 text-center text-sm text-slate-500">
                  此標的目前尚無任何持股紀錄，可點擊「新增持股」手動補登成交明細。
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[740px] border-collapse text-left text-xs">
                    <thead>
                      <tr className="border-b border-slate-200 bg-slate-50/80 text-[11px] font-semibold text-slate-500">
                        <th className="px-5 py-3">類型</th>
                        <th className="px-3 py-3 text-right">成交價</th>
                        <th className="px-3 py-3 text-right">股數</th>
                        <th className="px-3 py-3 text-right">投入成本</th>
                        <th className="px-3 py-3 text-right">買入費</th>
                        <th className="px-3 py-3">成交日</th>
                        <th className="px-3 py-3">備註</th>
                        <th className="px-5 py-3 text-right">操作</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {holding.lots.map((lot) => {
                        const cost = new Decimal(lot.price)
                          .times(lot.shares)
                          .toFixed(2);
                        const isBase = lot.type === "base";
                        return (
                          <tr
                            key={lot.id}
                            className="transition-colors hover:bg-slate-50/70"
                          >
                            <td className="px-5 py-3.5">
                              <span
                                className={`rounded px-2 py-0.5 font-mono text-[10px] font-bold uppercase ${
                                  isBase
                                    ? "bg-slate-900 text-white"
                                    : "bg-sky-100 text-sky-800"
                                }`}
                              >
                                {lot.type}
                              </span>
                            </td>
                            <td className="tabular-nums px-3 py-3.5 text-right font-mono font-semibold text-slate-900">
                              {formatPrice(lot.price)}
                            </td>
                            <td className="tabular-nums px-3 py-3.5 text-right font-mono font-semibold text-slate-900">
                              {formatShares(lot.shares)}
                            </td>
                            <td className="tabular-nums px-3 py-3.5 text-right font-mono text-slate-700">
                              {formatCurrency(cost)}
                            </td>
                            <td className="tabular-nums px-3 py-3.5 text-right font-mono text-slate-600">
                              {formatCurrency(lot.buy_fee)}
                            </td>
                            <td className="px-3 py-3.5 font-mono text-slate-500">
                              {lot.filled_at ?? "—"}
                            </td>
                            <td className="px-3 py-3.5 text-slate-700">
                              {lot.note || "—"}
                            </td>
                            <td className="px-5 py-3.5">
                              <div className="flex items-center justify-end gap-1.5">
                                {!isBase && (
                                  <button
                                    type="button"
                                    onClick={() => setSettleTarget(lot)}
                                    className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1.5 text-[11px] font-semibold text-white shadow-2xs transition-colors hover:bg-emerald-700"
                                  >
                                    <Sparkles className="h-3 w-3" />
                                    <span>停利結算</span>
                                  </button>
                                )}
                                <button
                                  type="button"
                                  onClick={() =>
                                    setLotModal({
                                      open: true,
                                      mode: "edit",
                                      lot,
                                    })
                                  }
                                  aria-label="編輯持股"
                                  className="rounded-lg border border-slate-200 bg-white p-1.5 text-slate-600 transition-colors hover:bg-slate-50 hover:text-slate-900"
                                >
                                  <Edit3 className="h-3.5 w-3.5" />
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setDeleteLotTarget(lot)}
                                  aria-label="刪除持股"
                                  className="rounded-lg border border-slate-200 bg-white p-1.5 text-rose-600 transition-colors hover:border-rose-200 hover:bg-rose-50"
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </button>
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            {/* Historical Settlement Ledger */}
            <section className="rounded-2xl border border-slate-200 bg-white shadow-2xs">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-5 py-4">
                <div>
                  <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                    <History className="h-4 w-4 text-emerald-600" />
                    <span>
                      {holding.symbol} 歷史停利結算明細（Settlement Ledger）
                    </span>
                  </h3>
                  <p className="mt-0.5 text-xs text-slate-500">
                    完整記錄每筆網格結算之毛利、買入＋賣出手續費、淨獲利與費損侵蝕比例
                  </p>
                </div>
                <span className="rounded-full bg-slate-100 px-2.5 py-0.5 font-mono text-xs font-semibold text-slate-700">
                  {settlements.length} 筆
                </span>
              </div>

              {settlements.length === 0 ? (
                <div className="px-5 py-8 text-center text-xs text-slate-500">
                  此標的尚無歷史停利結算紀錄。
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[780px] border-collapse text-left text-xs">
                    <thead>
                      <tr className="border-b border-slate-200 bg-slate-50/80 text-[11px] font-semibold text-slate-500">
                        <th className="px-5 py-3">結算時間 / 備註</th>
                        <th className="px-3 py-3 text-right">買入 → 出場</th>
                        <th className="px-3 py-3 text-right">賣出 / 留股</th>
                        <th className="px-3 py-3 text-right">毛利</th>
                        <th className="px-3 py-3 text-right">總手續費 (買+賣)</th>
                        <th className="px-3 py-3 text-right">淨獲利</th>
                        <th className="px-5 py-3 text-right">費損侵蝕率</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {settlements.map((rec) => {
                        const dragInfo = getFeeDragInfo(
                          rec.fee_drag_pct,
                          rec.net_gain,
                          rec.total_fee,
                        );
                        return (
                          <tr
                            key={rec.id}
                            className="transition-colors hover:bg-slate-50/70"
                          >
                            <td className="px-5 py-3">
                              <div className="font-mono text-[11px] text-slate-700">
                                {formatDateTime(rec.settled_at)}
                              </div>
                              {rec.note && (
                                <div className="mt-0.5 text-[11px] text-slate-500">
                                  {rec.note}
                                </div>
                              )}
                            </td>
                            <td className="tabular-nums px-3 py-3 text-right font-mono text-slate-800">
                              {formatPrice(rec.entry_price)} →{" "}
                              <span className="font-semibold text-emerald-700">
                                {formatPrice(rec.exit_price)}
                              </span>
                            </td>
                            <td className="tabular-nums px-3 py-3 text-right font-mono">
                              <span className="text-rose-700">
                                賣 {formatShares(rec.sell_shares)}
                              </span>
                              <span className="mx-1 text-slate-300">/</span>
                              <span className="text-indigo-700">
                                留 {formatShares(rec.retain_shares)}
                              </span>
                            </td>
                            <td className="tabular-nums px-3 py-3 text-right font-mono text-slate-700">
                              {formatCurrency(rec.gross_gain, { signed: true })}
                            </td>
                            <td className="tabular-nums px-3 py-3 text-right font-mono">
                              <div className="font-semibold text-rose-700">
                                -{formatCurrency(rec.total_fee)}
                              </div>
                              <div className="text-[10px] text-slate-400">
                                {formatCurrency(rec.buy_fee)} +{" "}
                                {formatCurrency(rec.sell_fee)}
                              </div>
                            </td>
                            <td
                              className={`tabular-nums px-3 py-3 text-right font-mono font-bold ${
                                new Decimal(rec.net_gain).lte(0)
                                  ? "text-rose-700"
                                  : "text-emerald-700"
                              }`}
                            >
                              {formatCurrency(rec.net_gain, { signed: true })}
                            </td>
                            <td className="px-5 py-3 text-right">
                              <span
                                className={`inline-block rounded px-2 py-0.5 font-mono text-[11px] font-semibold ${dragInfo.badgeClass}`}
                              >
                                {dragInfo.pctText}
                              </span>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </>
        )}
      </div>
      </div>

      {/* Modals & Dialogs */}
      <UpsertHoldingModal
        open={holdingModal.open}
        mode={holdingModal.mode}
        initialHolding={holdingModal.mode === "edit" ? holding : null}
        onSaved={(saved, isCreate) => {
          void handleHoldingSaved(saved, isCreate);
        }}
        onClose={() => setHoldingModal({ open: false, mode: "create" })}
      />

      {holding && (
        <LotFormModal
          open={lotModal.open}
          symbol={holding.symbol}
          mode={lotModal.mode}
          initialLot={lotModal.lot}
          hasOtherBaseLot={
            lotModal.mode === "create"
              ? hasBaseLot
              : holding.lots.some(
                  (item) =>
                    item.type === "base" && item.id !== lotModal.lot?.id,
                )
          }
          feeSchedule={feeScheduleFromHolding(holding)}
          onSaved={handleLotSaved}
          onClose={() => setLotModal({ open: false, mode: "create", lot: null })}
        />
      )}

      <SettleLotModal
        open={settleTarget !== null}
        holding={holding}
        lot={settleTarget}
        onSettled={handleLotSettled}
        onClose={() => setSettleTarget(null)}
      />

      <ConfirmDialog
        open={deleteHoldingConfirmOpen}
        title={`刪除標的 ${holding?.symbol ?? ""}？`}
        description={`這將永久刪除 ${holding?.symbol ?? ""} 的所有策略參數與 ${holding?.lots.length ?? 0} 筆持股明細，此操作無法復原。`}
        confirmLabel="確認刪除標的"
        cancelLabel="取消"
        tone="danger"
        loading={deletingHolding}
        onConfirm={() => {
          void handleConfirmDeleteHolding();
        }}
        onCancel={() => setDeleteHoldingConfirmOpen(false)}
      />

      <ConfirmDialog
        open={deleteLotTarget !== null}
        title="刪除此筆持股紀錄？"
        description={
          deleteLotTarget
            ? `確定要刪除這筆 ${deleteLotTarget.type.toUpperCase()} 部位（${formatShares(deleteLotTarget.shares)} 股 @ ${formatPrice(deleteLotTarget.price)}）嗎？此動作不會自動調整累計已實現獲利。`
            : ""
        }
        confirmLabel="確認刪除"
        cancelLabel="取消"
        tone="danger"
        loading={deletingLot}
        onConfirm={() => {
          void handleConfirmDeleteLot();
        }}
        onCancel={() => setDeleteLotTarget(null)}
      />
    </div>
  );
}
