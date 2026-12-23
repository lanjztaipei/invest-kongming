import Decimal from "decimal.js";
import {
  Briefcase,
  Calculator,
  Edit3,
  Loader2,
  Plus,
  Trash2,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  deleteHolding,
  deleteHoldingLot,
  fetchHolding,
  getErrorMessage,
} from "../api";
import { ConfirmDialog } from "../components/common/ConfirmDialog";
import { LotFormModal } from "../components/holdings/LotFormModal";
import { UpsertHoldingModal } from "../components/holdings/UpsertHoldingModal";
import { useApp } from "../context/useApp";
import type { HoldingResponse, StoredLot } from "../types/api";
import { FEE_PRESET_MAP, feeScheduleFromHolding } from "../utils/fees";
import {
  formatCurrency,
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

  const [deleteHoldingConfirmOpen, setDeleteHoldingConfirmOpen] =
    useState(false);
  const [deletingHolding, setDeletingHolding] = useState(false);

  const [deleteLotTarget, setDeleteLotTarget] = useState<StoredLot | null>(
    null,
  );
  const [deletingLot, setDeletingLot] = useState(false);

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

  const loadHoldingDetail = useCallback(
    async (sym: string, signal?: AbortSignal) => {
      setLoadingHolding(true);
      setLoadError(null);
      try {
        const res = await fetchHolding(sym, signal);
        if (!signal?.aborted) {
          setHolding(res);
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        if (!signal?.aborted) {
          setLoadError(getErrorMessage(err, `無法載入 ${sym} 持股資料`));
          setHolding(null);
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

    const effectiveBudget = new Decimal(holding.budget).minus(
      holding.open_buy_fees,
    );
    const remainingCash = effectiveBudget.minus(invested);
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
      remainingCash: remainingCash.toFixed(2),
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
      const nextSymbols = await refreshSymbols();
      const nextSym = nextSymbols[0] ?? null;
      setSelectedSymbol(nextSym);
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
      notify("success", `已刪除 ${holding.symbol} 持股紀錄`);
    } catch (err) {
      notify("error", "刪除持股失敗", getErrorMessage(err));
    } finally {
      setDeletingLot(false);
    }
  };

  const jumpToCalculator = (sym: string) => {
    setActiveSymbol(sym);
    setActiveTab("calculator");
  };

  return (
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
                尚無持股標的，請點擊「新增標的」建立第一檔分批接刀部位。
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
              請從左側選取既有標的，或新增一檔美股開始管理已成交持股明細。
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
                    參數（間隔 {formatPercent(holding.grid_step_pct)} / 追蹤{" "}
                    {formatPercent(holding.trail_buffer_pct)} / 滑點{" "}
                    {formatPercent(holding.stop_limit_slippage_pct)} / 深度{" "}
                    {formatPercent(holding.max_depth_pct)}）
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
                    有效總預算
                  </div>
                  <div className="tabular-nums mt-1 font-mono text-base font-bold text-slate-900">
                    {formatCurrency(stats.effectiveBudget)}
                  </div>
                  <div className="tabular-nums mt-0.5 font-mono text-[11px] text-slate-500">
                    總預算 {formatCurrency(holding.budget)} − 買費{" "}
                    {formatCurrency(holding.open_buy_fees)}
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
                    利用率 {formatPercent(stats.utilization)}
                  </div>
                </div>

                <div className="rounded-xl bg-slate-50/90 p-3.5">
                  <div className="text-[11px] font-medium text-slate-500">
                    剩餘可用現金
                  </div>
                  <div className="tabular-nums mt-1 font-mono text-base font-bold text-emerald-700">
                    {formatCurrency(stats.remainingCash)}
                  </div>
                  <div className="tabular-nums mt-0.5 font-mono text-[11px] text-slate-500">
                    供後續接刀層數分配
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
              </div>
            </section>

            {/* Lots CRUD Table */}
            <section className="rounded-2xl border border-slate-200 bg-white shadow-2xs">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
                <div>
                  <h3 className="text-sm font-bold text-slate-900">
                    已成交持股明細（Lots）
                  </h3>
                  <p className="mt-0.5 text-xs text-slate-500">
                    新增或維護已成交之底倉（<code className="font-mono">base</code>）與接刀網格（<code className="font-mono">grid</code>），系統將自動推算剩餘可掛層數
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
                  <table className="w-full min-w-[700px] border-collapse text-left text-xs">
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
                            <td className="tabular-nums px-3 py-3.5 text-right font-mono text-slate-500">
                              {formatCurrency(lot.buy_fee)}
                            </td>
                            <td className="px-3 py-3.5 font-mono text-slate-500">
                              {lot.filled_at ?? "—"}
                            </td>
                            <td className="px-3 py-3.5 text-slate-600">
                              {lot.note ?? "—"}
                            </td>
                            <td className="px-5 py-3.5 text-right">
                              <div className="flex items-center justify-end gap-1.5">
                                <button
                                  type="button"
                                  onClick={() =>
                                    setLotModal({
                                      open: true,
                                      mode: "edit",
                                      lot,
                                    })
                                  }
                                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 transition-colors hover:bg-slate-50"
                                >
                                  編輯
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setDeleteLotTarget(lot)}
                                  className="rounded-lg border border-rose-200 bg-white px-2.5 py-1 text-[11px] font-medium text-rose-700 transition-colors hover:bg-rose-50"
                                >
                                  刪除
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
          </>
        )}
      </div>

      {/* Modals */}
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
          mode={lotModal.mode}
          symbol={holding.symbol}
          initialLot={lotModal.lot}
          hasOtherBaseLot={
            hasBaseLot &&
            (lotModal.mode === "create" || lotModal.lot?.type !== "base")
          }
          feeSchedule={feeScheduleFromHolding(holding)}
          onSaved={handleLotSaved}
          onClose={() =>
            setLotModal({ open: false, mode: "create", lot: null })
          }
        />
      )}

      <ConfirmDialog
        open={deleteHoldingConfirmOpen}
        title={`確定刪除標的 ${holding?.symbol ?? ""}？`}
        description="將永久移除該標的的策略參數與所有持股明細（lots），無法復原。"
        confirmLabel="確認刪除"
        tone="danger"
        loading={deletingHolding}
        onConfirm={() => {
          void handleConfirmDeleteHolding();
        }}
        onCancel={() => setDeleteHoldingConfirmOpen(false)}
      />

      <ConfirmDialog
        open={deleteLotTarget !== null}
        title="確定刪除此筆持股明細？"
        description={
          deleteLotTarget
            ? `即將刪除 ${holding?.symbol ?? ""} ${deleteLotTarget.type.toUpperCase()}（${formatPrice(deleteLotTarget.price)} × ${formatShares(deleteLotTarget.shares)} 股）。`
            : ""
        }
        confirmLabel="確認刪除"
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
