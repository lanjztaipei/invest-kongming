import { ArrowRight, CheckCircle2, Sparkles, X } from "lucide-react";
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { getErrorMessage, settleHoldingLot } from "../../api";
import type {
  HoldingResponse,
  SettleLotResponse,
  StoredLot,
} from "../../types/api";
import { feeScheduleFromHolding, getFeeDragInfo } from "../../utils/fees";
import {
  formatCurrency,
  formatPercent,
  formatPrice,
  formatShares,
} from "../../utils/format";
import {
  computeSettlementPreview,
  suggestTakeProfitPrice,
} from "../../utils/settlementPreview";

export interface SettleLotModalProps {
  open: boolean;
  holding: HoldingResponse | null;
  lot: StoredLot | null;
  onSettled: (response: SettleLotResponse) => void;
  onClose: () => void;
}

export function SettleLotModal({
  open,
  holding,
  lot,
  onSettled,
  onClose,
}: SettleLotModalProps) {
  const [exitPrice, setExitPrice] = useState("");
  const [retainOverride, setRetainOverride] = useState("");
  const [exitFeeOverride, setExitFeeOverride] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const existingBaseLot = useMemo(
    () => holding?.lots.find((item) => item.type === "base") ?? null,
    [holding],
  );

  const holdingFeeSchedule = useMemo(
    () => (holding ? feeScheduleFromHolding(holding) : undefined),
    [holding],
  );

  useEffect(() => {
    if (!open || !holding || !lot) {
      return;
    }
    setSubmitError(null);
    setRetainOverride("");
    setExitFeeOverride("");
    setExitPrice(
      suggestTakeProfitPrice(
        lot.price,
        holding.take_profit_atr_mult,
        holding.atr_14_pct,
      ),
    );
  }, [open, holding, lot]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !submitting) {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, submitting, onClose]);

  const previewOutcome = useMemo(() => {
    if (!holding || !lot) {
      return null;
    }
    return computeSettlementPreview({
      lotType: lot.type,
      lotPrice: lot.price,
      lotShares: lot.shares,
      lotBuyFee: lot.buy_fee,
      exitPrice,
      retainSharesOverride: retainOverride,
      exitFeeOverride,
      baseRatio: holding.base_ratio,
      realizedProfit: holding.realized_profit,
      realizedFees: holding.realized_fees,
      baseProfitPool: holding.base_profit_pool,
      feeSchedule: holdingFeeSchedule,
      existingBaseShares: existingBaseLot?.shares ?? null,
      existingBasePrice: existingBaseLot?.price ?? null,
    });
  }, [
    holding,
    lot,
    exitPrice,
    retainOverride,
    exitFeeOverride,
    holdingFeeSchedule,
    existingBaseLot,
  ]);

  if (!open || !holding || !lot) {
    return null;
  }

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setSubmitError(null);
    if (!previewOutcome || !previewOutcome.ok) {
      setSubmitError(previewOutcome?.error ?? "請輸入有效的結算參數");
      return;
    }

    setSubmitting(true);
    try {
      const trimmedRetain = retainOverride.trim();
      const trimmedExitFee = exitFeeOverride.trim();
      const response = await settleHoldingLot(holding.symbol, lot.id, {
        exit_price: exitPrice.trim(),
        retain_shares: trimmedRetain === "" ? null : Number(trimmedRetain),
        exit_fee: trimmedExitFee === "" ? null : trimmedExitFee,
      });
      onSettled(response);
    } catch (err) {
      setSubmitError(getErrorMessage(err, "執行停利結算失敗"));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="settle-lot-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-[2px]"
      onClick={() => {
        if (!submitting) onClose();
      }}
    >
      <div
        className="max-h-[92vh] w-full max-w-xl overflow-y-auto rounded-2xl border border-slate-200 bg-white p-6 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-slate-100 pb-4">
          <div>
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700">
              <Sparkles className="h-3 w-3" />
              <span>少賣留股併入底倉</span>
            </span>
            <h2
              id="settle-lot-title"
              className="mt-1.5 text-base font-bold text-slate-900"
            >
              {holding.symbol} 網格停利結算（Settle Grid Lot）
            </h2>
          </div>
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            aria-label="關閉對話框"
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Target Lot Summary */}
        <div className="mt-4 grid grid-cols-2 gap-3 rounded-xl border border-slate-200/80 bg-slate-50/80 p-3.5 text-xs sm:grid-cols-4">
          <div>
            <div className="text-slate-500">結算網格成本價</div>
            <div className="tabular-nums mt-0.5 font-mono text-sm font-bold text-slate-900">
              {formatPrice(lot.price)}
            </div>
          </div>
          <div>
            <div className="text-slate-500">持有股數</div>
            <div className="tabular-nums mt-0.5 font-mono text-sm font-bold text-slate-900">
              {formatShares(lot.shares)} 股
            </div>
          </div>
          <div>
            <div className="text-slate-500">原買入手續費</div>
            <div className="tabular-nums mt-0.5 font-mono text-sm font-semibold text-slate-800">
              {formatCurrency(lot.buy_fee)}
            </div>
          </div>
          <div>
            <div className="text-slate-500">底倉池 / 撥入比例</div>
            <div className="tabular-nums mt-0.5 font-mono text-sm font-semibold text-indigo-700">
              {formatCurrency(holding.base_profit_pool)} /{" "}
              {formatPercent(holding.base_ratio, 0)}
            </div>
          </div>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-4 space-y-4">
          <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-3">
            <div>
              <label
                htmlFor="settle-exit-price"
                className="block text-xs font-medium text-slate-700"
              >
                實際出場價 ($){" "}
                <span className="font-mono text-[10px] text-slate-400">
                  exit_price
                </span>
              </label>
              <input
                id="settle-exit-price"
                type="number"
                step="0.01"
                required
                value={exitPrice}
                onChange={(e) => setExitPrice(e.target.value)}
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-sm font-semibold text-slate-900 focus:border-emerald-500 focus:bg-white focus:outline-none"
              />
              <p className="mt-1 text-[11px] text-slate-500">
                已帶入參考停利價
              </p>
            </div>

            <div>
              <label
                htmlFor="settle-retain-shares"
                className="block text-xs font-medium text-slate-700"
              >
                自訂留股（留空＝自動）
              </label>
              <input
                id="settle-retain-shares"
                type="number"
                step="1"
                min="0"
                max={lot.shares}
                placeholder="自動試算"
                value={retainOverride}
                onChange={(e) => setRetainOverride(e.target.value)}
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-sm text-slate-900 focus:border-emerald-500 focus:bg-white focus:outline-none"
              />
              <div className="mt-1.5 flex items-center gap-2 text-[11px]">
                <button
                  type="button"
                  onClick={() => setRetainOverride("")}
                  className="font-medium text-sky-700 hover:underline"
                >
                  自動建議
                </button>
                <span className="text-slate-300">|</span>
                <button
                  type="button"
                  onClick={() => setRetainOverride("0")}
                  className="font-medium text-slate-600 hover:underline"
                >
                  全賣（0 股）
                </button>
              </div>
            </div>

            <div>
              <label
                htmlFor="settle-exit-fee"
                className="block text-xs font-medium text-slate-700"
              >
                賣出手續費 ($){" "}
                <span className="font-mono text-[10px] text-slate-400">
                  exit_fee
                </span>
              </label>
              <input
                id="settle-exit-fee"
                type="number"
                step="0.01"
                min="0"
                placeholder={
                  previewOutcome?.ok
                    ? `自動 ${previewOutcome.preview.autoEstimatedSellFee}`
                    : "自動預估"
                }
                value={exitFeeOverride}
                onChange={(e) => setExitFeeOverride(e.target.value)}
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-sm text-slate-900 focus:border-emerald-500 focus:bg-white focus:outline-none"
              />
              <div className="mt-1.5 flex items-center gap-2 text-[11px]">
                <button
                  type="button"
                  onClick={() => setExitFeeOverride("")}
                  className="font-medium text-sky-700 hover:underline"
                >
                  自動預估
                </button>
                <span className="text-slate-300">|</span>
                <button
                  type="button"
                  onClick={() => setExitFeeOverride("0")}
                  className="font-medium text-slate-600 hover:underline"
                >
                  設為 $0
                </button>
              </div>
            </div>
          </div>

          {/* Live Settlement Preview */}
          {previewOutcome && previewOutcome.ok ? (() => {
            const pv = previewOutcome.preview;
            const dragInfo = getFeeDragInfo(
              pv.feeDragPct,
              pv.netGain,
              pv.totalFee,
            );
            return (
              <div className="rounded-2xl border border-emerald-200 bg-emerald-50/60 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5 text-xs font-bold text-emerald-900">
                    <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                    <span>結算結果即時預覽（Settlement Preview）</span>
                  </span>
                  <div className="flex items-center gap-2">
                    <span
                      className={`rounded px-2 py-0.5 font-mono text-[11px] font-semibold ${dragInfo.badgeClass}`}
                    >
                      手續費侵蝕 {dragInfo.pctText}（{dragInfo.label}）
                    </span>
                    <span className="font-mono text-[11px] text-emerald-700">
                      最大可留 {pv.autoRetainShares} 股
                    </span>
                  </div>
                </div>

                {/* Split Highlight */}
                <div className="mt-3 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                  <div className="rounded-xl bg-white p-3 shadow-2xs">
                    <div className="text-[11px] text-slate-500">本次毛利</div>
                    <div className="tabular-nums mt-1 font-mono text-sm font-bold text-slate-800">
                      {formatCurrency(pv.grossGain, { signed: true })}
                    </div>
                  </div>
                  <div className="rounded-xl bg-white p-3 shadow-2xs">
                    <div className="text-[11px] text-slate-500">來回總手續費</div>
                    <div className="tabular-nums mt-1 font-mono text-sm font-bold text-rose-700">
                      -{formatCurrency(pv.totalFee)}
                    </div>
                    <div className="tabular-nums mt-0.5 font-mono text-[10px] text-slate-400">
                      買 {formatCurrency(pv.buyFee)} + 賣{" "}
                      {formatCurrency(pv.sellFee)}
                    </div>
                  </div>
                  <div className="rounded-xl bg-white p-3 shadow-2xs">
                    <div className="text-[11px] text-slate-500">本次淨獲利</div>
                    <div
                      className={`tabular-nums mt-1 font-mono text-sm font-bold ${
                        Number(pv.netGain) <= 0
                          ? "text-rose-700"
                          : "text-emerald-700"
                      }`}
                    >
                      {formatCurrency(pv.netGain, { signed: true })}
                    </div>
                  </div>
                  <div className="rounded-xl border border-indigo-200 bg-indigo-50/70 p-3 shadow-2xs">
                    <div className="text-[11px] text-indigo-700">
                      賣出 / 留股併底倉
                    </div>
                    <div className="tabular-nums mt-1 font-mono text-sm font-bold text-indigo-900">
                      賣 {formatShares(pv.sellShares)} / 留 +
                      {formatShares(pv.retainShares)}
                    </div>
                  </div>
                </div>

                {/* Before -> After Breakdown */}
                <dl className="mt-3.5 space-y-2 border-t border-emerald-200/70 pt-3 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <dt className="text-slate-600">累計已實現毛利</dt>
                    <dd className="tabular-nums flex items-center gap-1.5 font-mono text-slate-900">
                      <span className="text-slate-500">
                        {formatCurrency(holding.realized_profit)}
                      </span>
                      <ArrowRight className="h-3 w-3 text-slate-400" />
                      <strong className="text-emerald-800">
                        {formatCurrency(pv.newRealizedProfit)}
                      </strong>
                    </dd>
                  </div>

                  <div className="flex items-center justify-between gap-2">
                    <dt className="text-slate-600">累計已結算手續費</dt>
                    <dd className="tabular-nums flex items-center gap-1.5 font-mono text-slate-900">
                      <span className="text-slate-500">
                        {formatCurrency(holding.realized_fees)}
                      </span>
                      <ArrowRight className="h-3 w-3 text-slate-400" />
                      <strong className="text-rose-700">
                        {formatCurrency(pv.newRealizedFees)}
                      </strong>
                    </dd>
                  </div>

                  <div className="flex items-center justify-between gap-2">
                    <dt className="text-slate-600">
                      底倉獲利池（依淨利撥入{" "}
                      {formatCurrency(pv.profitToBasePool, { signed: true })}）
                    </dt>
                    <dd className="tabular-nums flex items-center gap-1.5 font-mono text-slate-900">
                      <span className="text-slate-500">
                        {formatCurrency(holding.base_profit_pool)}
                      </span>
                      <ArrowRight className="h-3 w-3 text-slate-400" />
                      <strong className="text-indigo-800">
                        {formatCurrency(pv.newBaseProfitPool)}
                      </strong>
                    </dd>
                  </div>

                  <div className="flex items-center justify-between gap-2">
                    <dt className="text-slate-600">底倉部位（Base Lot）</dt>
                    <dd className="tabular-nums flex items-center gap-1.5 font-mono text-slate-900">
                      <span className="text-slate-500">
                        {existingBaseLot
                          ? `${formatShares(existingBaseLot.shares)} 股 @ ${formatPrice(existingBaseLot.price)}`
                          : "尚無底倉"}
                      </span>
                      <ArrowRight className="h-3 w-3 text-slate-400" />
                      <strong className="text-slate-900">
                        {pv.newBaseShares !== null
                          ? `${formatShares(pv.newBaseShares)} 股 @ ${formatPrice(pv.newBasePrice)}`
                          : "無異動"}
                      </strong>
                    </dd>
                  </div>
                </dl>

                <p className="mt-2.5 text-[11px] text-emerald-800/80">
                  結算確認後將以 PostgreSQL 原子交易寫入歷史結算帳本（settlement_records）、更新淨獲利池並合併留股至底倉。
                </p>
              </div>
            );
          })() : (
            previewOutcome && (
              <div
                role="alert"
                className="rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900"
              >
                {previewOutcome.error}
              </div>
            )
          )}

          {submitError && (
            <div
              role="alert"
              className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-900"
            >
              {submitError}
            </div>
          )}

          <div className="flex items-center justify-end gap-2.5 border-t border-slate-100 pt-4">
            <button
              type="button"
              disabled={submitting}
              onClick={onClose}
              className="rounded-lg border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={submitting || !previewOutcome?.ok}
              className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white shadow-2xs transition-colors hover:bg-emerald-700 disabled:opacity-50"
            >
              {submitting ? "原子結算中…" : "確認執行停利結算"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
