import { Download, Loader2, X } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { fetchMarketData, getErrorMessage, upsertHolding } from "../../api";
import type { AtrSource, FeePreset, HoldingResponse } from "../../types/api";
import {
  feePresetPatch,
  pctInputToRatio,
  ratioToPctInput,
} from "../../utils/calculatorForm";
import { FEE_PRESET_MAP, FEE_PRESET_OPTIONS } from "../../utils/fees";

export interface UpsertHoldingModalProps {
  open: boolean;
  mode: "create" | "edit";
  initialHolding: HoldingResponse | null;
  onSaved: (holding: HoldingResponse, isCreate: boolean) => void;
  onClose: () => void;
}

interface FormState {
  symbol: string;
  budget: string;
  initial_price: string;
  base_ratio_pct: string;
  grid_step_atr_mult: string;
  trail_buffer_atr_mult: string;
  stop_limit_slippage_atr_mult: string;
  take_profit_atr_mult: string;
  max_depth_atr_mult: string;
  realized_profit: string;
  realized_fees: string;
  base_profit_pool: string;
  fee_preset: FeePreset;
  fee_per_share: string;
  fee_rate_pct_input: string;
  fee_min: string;
  fee_max_pct_input: string;
  atr_14_pct_input: string;
  atr_50_pct_input: string;
  atr_source: AtrSource | null;
  atr_date: string | null;
}

function buildInitialState(
  mode: "create" | "edit",
  holding: HoldingResponse | null,
): FormState {
  if (mode === "edit" && holding) {
    return {
      symbol: holding.symbol,
      budget: holding.budget,
      initial_price: holding.initial_price,
      base_ratio_pct: ratioToPctInput(holding.base_ratio, "30"),
      grid_step_atr_mult: holding.grid_step_atr_mult,
      trail_buffer_atr_mult: holding.trail_buffer_atr_mult,
      stop_limit_slippage_atr_mult: holding.stop_limit_slippage_atr_mult,
      take_profit_atr_mult: holding.take_profit_atr_mult,
      max_depth_atr_mult: holding.max_depth_atr_mult,
      realized_profit: holding.realized_profit,
      realized_fees: holding.realized_fees,
      base_profit_pool: holding.base_profit_pool,
      fee_preset: holding.fee_preset,
      fee_per_share: holding.fee_per_share,
      fee_rate_pct_input: ratioToPctInput(holding.fee_rate_pct, "0"),
      fee_min: holding.fee_min,
      fee_max_pct_input: ratioToPctInput(holding.fee_max_pct, ""),
      atr_14_pct_input: ratioToPctInput(holding.atr_14_pct, ""),
      atr_50_pct_input: ratioToPctInput(holding.atr_50_pct, ""),
      atr_source: holding.atr_source,
      atr_date: holding.atr_date,
    };
  }
  return {
    symbol: "",
    budget: "20000",
    initial_price: "",
    base_ratio_pct: "30",
    grid_step_atr_mult: "0.6",
    trail_buffer_atr_mult: "0.15",
    stop_limit_slippage_atr_mult: "0.05",
    take_profit_atr_mult: "0.5",
    max_depth_atr_mult: "6",
    realized_profit: "0",
    realized_fees: "0",
    base_profit_pool: "0",
    ...feePresetPatch("ibkr_tiered"),
    atr_14_pct_input: "",
    atr_50_pct_input: "",
    atr_source: null,
    atr_date: null,
  };
}

export function UpsertHoldingModal({
  open,
  mode,
  initialHolding,
  onSaved,
  onClose,
}: UpsertHoldingModalProps) {
  const [form, setForm] = useState<FormState>(() =>
    buildInitialState(mode, initialHolding),
  );
  const [fetchingMarket, setFetchingMarket] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [marketNotice, setMarketNotice] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setForm(buildInitialState(mode, initialHolding));
      setError(null);
      setMarketNotice(null);
    }
  }, [open, mode, initialHolding]);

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

  if (!open) {
    return null;
  }

  const updateField = (patch: Partial<FormState>) => {
    setForm((prev) => ({ ...prev, ...patch }));
  };

  const handleFetchMarket = async () => {
    const sym = form.symbol.trim().toUpperCase();
    if (!sym) {
      setError("請先輸入美股代號再抓取行情");
      return;
    }
    setFetchingMarket(true);
    setError(null);
    setMarketNotice(null);
    try {
      const market = await fetchMarketData(sym);
      updateField({
        symbol: market.symbol,
        initial_price: mode === "create" || !form.initial_price ? market.close : form.initial_price,
        atr_14_pct_input: ratioToPctInput(market.atr_14_pct, ""),
        atr_50_pct_input: ratioToPctInput(market.atr_50_pct, ""),
        atr_source: "fetched",
        atr_date: market.trading_date,
      });
      setMarketNotice(
        `已帶入 ${market.symbol}（${market.trading_date} 收盤 $${market.close}）`,
      );
    } catch (err) {
      setError(getErrorMessage(err, `無法抓取 ${sym} 行情資料`));
    } finally {
      setFetchingMarket(false);
    }
  };

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);

    const sym = form.symbol.trim().toUpperCase();
    if (!sym) {
      setError("請輸入美股代號");
      return;
    }

    const baseRatio = pctInputToRatio(form.base_ratio_pct);
    if (!baseRatio) {
      setError("請輸入有效的底倉比例（base_ratio）");
      return;
    }

    const hasAtr14 = form.atr_14_pct_input.trim() !== "";
    const hasAtr50 = form.atr_50_pct_input.trim() !== "";
    if (hasAtr14 !== hasAtr50) {
      setError("ATR14% 與 ATR50% 必須同時填寫或同時留空");
      return;
    }

    const atr14 = hasAtr14 ? pctInputToRatio(form.atr_14_pct_input) : null;
    const atr50 = hasAtr50 ? pctInputToRatio(form.atr_50_pct_input) : null;
    if (hasAtr14 && (!atr14 || !atr50)) {
      setError("請輸入有效的 ATR14% 與 ATR50% 數值");
      return;
    }

    const feeRatePct =
      form.fee_preset === "zero"
        ? "0.000000"
        : pctInputToRatio(form.fee_rate_pct_input || "0");
    if (!feeRatePct) {
      setError("請輸入有效的手續費比例（rate_pct）");
      return;
    }
    const trimmedMaxPct = form.fee_max_pct_input.trim();
    const feeMaxPct =
      form.fee_preset === "zero" || trimmedMaxPct === ""
        ? null
        : pctInputToRatio(trimmedMaxPct);
    if (form.fee_preset !== "zero" && trimmedMaxPct !== "" && !feeMaxPct) {
      setError("請輸入有效的手續費上限（max_pct）");
      return;
    }

    setSubmitting(true);
    try {
      const saved = await upsertHolding(sym, {
        budget: form.budget.trim(),
        initial_price: form.initial_price.trim(),
        base_ratio: baseRatio,
        grid_step_atr_mult: form.grid_step_atr_mult.trim(),
        trail_buffer_atr_mult: form.trail_buffer_atr_mult.trim(),
        stop_limit_slippage_atr_mult: form.stop_limit_slippage_atr_mult.trim(),
        take_profit_atr_mult: form.take_profit_atr_mult.trim(),
        max_depth_atr_mult: form.max_depth_atr_mult.trim(),
        realized_profit: form.realized_profit.trim() || "0",
        realized_fees: form.realized_fees.trim() || "0",
        base_profit_pool: form.base_profit_pool.trim() || "0",
        fee_preset: form.fee_preset,
        ...(form.fee_preset !== "zero"
          ? {
              fee_per_share: form.fee_per_share.trim() || "0",
              fee_rate_pct: feeRatePct,
              fee_min: form.fee_min.trim() || "0",
              fee_max_pct: feeMaxPct,
            }
          : {}),
        atr_14_pct: atr14,
        atr_50_pct: atr50,
        atr_source: atr14 && atr50 ? (form.atr_source ?? "manual") : null,
        atr_date: atr14 && atr50 ? form.atr_date : null,
      });
      onSaved(saved, mode === "create");
    } catch (err) {
      setError(getErrorMessage(err, "儲存標的參數失敗"));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="upsert-holding-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-[2px]"
      onClick={() => {
        if (!submitting) onClose();
      }}
    >
      <div
        className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-slate-200 bg-white p-6 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-slate-100 pb-4">
          <div>
            <h2
              id="upsert-holding-title"
              className="text-base font-bold text-slate-900"
            >
              {mode === "create"
                ? "新增追蹤標的（Create Holding）"
                : `編輯 ${form.symbol} 策略參數`}
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              {mode === "create"
                ? "新建標的若尚無持股，系統將依 initial_base_shares 自動建立初始底倉（base lot）。"
                : "調整策略參數不會更動既有持股明細（lots），僅更新策略設定與累計獲利參數。"}
            </p>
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

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-4 space-y-4">
          {/* Symbol + Market Fetch */}
          <div className="flex flex-wrap items-end gap-2.5">
            <div className="min-w-[160px] flex-1">
              <label
                htmlFor="holding-symbol"
                className="block text-xs font-medium text-slate-700"
              >
                美股代號 <span className="font-mono text-slate-400">symbol</span>
              </label>
              <input
                id="holding-symbol"
                type="text"
                required
                maxLength={10}
                disabled={mode === "edit"}
                value={form.symbol}
                onChange={(e) =>
                  updateField({ symbol: e.target.value.toUpperCase() })
                }
                placeholder="例如 TSLA、QQQ"
                className="mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-sm font-semibold text-slate-900 uppercase focus:border-sky-500 focus:bg-white focus:outline-none disabled:bg-slate-100 disabled:text-slate-500"
              />
            </div>
            <button
              type="button"
              disabled={fetchingMarket || !form.symbol.trim()}
              onClick={() => void handleFetchMarket()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-sky-200 bg-sky-50 px-3.5 py-2 text-xs font-semibold text-sky-800 transition-colors hover:bg-sky-100 disabled:opacity-50"
            >
              {fetchingMarket ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Download className="h-3.5 w-3.5" />
              )}
              <span>
                {mode === "create"
                  ? "抓取最新收盤價與 ATR"
                  : "同步最新行情 ATR"}
              </span>
            </button>
          </div>

          {marketNotice && (
            <p className="rounded-lg bg-emerald-50 px-3 py-2 text-xs font-medium text-emerald-800">
              {marketNotice}
            </p>
          )}

          {/* Core Strategy Params */}
          <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-3">
            <div>
              <label
                htmlFor="holding-budget"
                className="block text-xs font-medium text-slate-700"
              >
                基礎總預算 ($){" "}
                <span className="font-mono text-[10px] text-slate-400">
                  budget
                </span>
              </label>
              <input
                id="holding-budget"
                type="number"
                step="any"
                required
                value={form.budget}
                onChange={(e) => updateField({ budget: e.target.value })}
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-sm text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>

            <div>
              <label
                htmlFor="holding-initial-price"
                className="block text-xs font-medium text-slate-700"
              >
                固定錨點基準價 ($){" "}
                <span className="font-mono text-[10px] text-slate-400">
                  initial_price
                </span>
              </label>
              <input
                id="holding-initial-price"
                type="number"
                step="0.01"
                required
                value={form.initial_price}
                onChange={(e) => updateField({ initial_price: e.target.value })}
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-sm text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>

            <div>
              <label
                htmlFor="holding-base-ratio"
                className="block text-xs font-medium text-slate-700"
              >
                底倉比例 (%){" "}
                <span className="font-mono text-[10px] text-slate-400">
                  base_ratio
                </span>
              </label>
              <input
                id="holding-base-ratio"
                type="number"
                step="any"
                required
                value={form.base_ratio_pct}
                onChange={(e) =>
                  updateField({ base_ratio_pct: e.target.value })
                }
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-sm text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>
          </div>

          {/* ATR Multipliers */}
          <div className="grid grid-cols-2 gap-3.5 sm:grid-cols-5">
            <div>
              <label
                htmlFor="holding-grid-step"
                className="block text-xs font-medium text-slate-700"
              >
                網格間距倍數
              </label>
              <input
                id="holding-grid-step"
                type="number"
                step="any"
                required
                value={form.grid_step_atr_mult}
                onChange={(e) =>
                  updateField({ grid_step_atr_mult: e.target.value })
                }
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-sm text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label
                htmlFor="holding-trail-mult"
                className="block text-xs font-medium text-slate-700"
              >
                追蹤緩衝倍數
              </label>
              <input
                id="holding-trail-mult"
                type="number"
                step="any"
                required
                value={form.trail_buffer_atr_mult}
                onChange={(e) =>
                  updateField({ trail_buffer_atr_mult: e.target.value })
                }
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-sm text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label
                htmlFor="holding-stop-limit-mult"
                className="block text-xs font-medium text-slate-700"
              >
                限價滑點倍數
              </label>
              <input
                id="holding-stop-limit-mult"
                type="number"
                step="any"
                required
                value={form.stop_limit_slippage_atr_mult}
                onChange={(e) =>
                  updateField({ stop_limit_slippage_atr_mult: e.target.value })
                }
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-sm text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label
                htmlFor="holding-tp-mult"
                className="block text-xs font-medium text-slate-700"
              >
                停利間距倍數
              </label>
              <input
                id="holding-tp-mult"
                type="number"
                step="any"
                required
                value={form.take_profit_atr_mult}
                onChange={(e) =>
                  updateField({ take_profit_atr_mult: e.target.value })
                }
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-sm text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label
                htmlFor="holding-max-depth"
                className="block text-xs font-medium text-slate-700"
              >
                最大深度倍數
              </label>
              <input
                id="holding-max-depth"
                type="number"
                step="any"
                required
                value={form.max_depth_atr_mult}
                onChange={(e) =>
                  updateField({ max_depth_atr_mult: e.target.value })
                }
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-sm text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>
          </div>

          {/* Profit Pools & Optional ATR */}
          <div className="grid grid-cols-2 gap-3.5 sm:grid-cols-5">
            <div>
              <label
                htmlFor="holding-realized"
                className="block text-xs font-medium text-slate-700"
              >
                累計毛利 ($)
              </label>
              <input
                id="holding-realized"
                type="number"
                step="0.01"
                value={form.realized_profit}
                onChange={(e) =>
                  updateField({ realized_profit: e.target.value })
                }
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-sm text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label
                htmlFor="holding-realized-fees"
                className="block text-xs font-medium text-slate-700"
              >
                已結算費用 ($)
              </label>
              <input
                id="holding-realized-fees"
                type="number"
                step="0.01"
                min="0"
                value={form.realized_fees}
                onChange={(e) =>
                  updateField({ realized_fees: e.target.value })
                }
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-sm text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label
                htmlFor="holding-pool"
                className="block text-xs font-medium text-slate-700"
              >
                底倉獲利池 ($)
              </label>
              <input
                id="holding-pool"
                type="number"
                step="0.01"
                value={form.base_profit_pool}
                onChange={(e) =>
                  updateField({ base_profit_pool: e.target.value })
                }
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-sm text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label
                htmlFor="holding-atr14"
                className="block text-xs font-medium text-slate-700"
              >
                ATR14%（選填）
              </label>
              <input
                id="holding-atr14"
                type="number"
                step="any"
                placeholder="如 1.85"
                value={form.atr_14_pct_input}
                onChange={(e) =>
                  updateField({
                    atr_14_pct_input: e.target.value,
                    atr_source: "manual",
                    atr_date: null,
                  })
                }
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-sm text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label
                htmlFor="holding-atr50"
                className="block text-xs font-medium text-slate-700"
              >
                ATR50%（選填）
              </label>
              <input
                id="holding-atr50"
                type="number"
                step="any"
                placeholder="如 1.72"
                value={form.atr_50_pct_input}
                onChange={(e) =>
                  updateField({
                    atr_50_pct_input: e.target.value,
                    atr_source: "manual",
                    atr_date: null,
                  })
                }
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-sm text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>
          </div>

          {/* Broker Fee Schedule */}
          <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label
                htmlFor="holding-fee-preset"
                className="text-xs font-semibold text-slate-800"
              >
                券商手續費方案（Fee Schedule）
              </label>
              <span className="text-[11px] text-slate-500">
                {FEE_PRESET_MAP[form.fee_preset].description}
              </span>
            </div>
            <select
              id="holding-fee-preset"
              value={form.fee_preset}
              onChange={(e) =>
                updateField(feePresetPatch(e.target.value as FeePreset))
              }
              className="mt-2 w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-900 focus:border-sky-500 focus:outline-none"
            >
              {FEE_PRESET_OPTIONS.map((opt) => (
                <option key={opt.preset} value={opt.preset}>
                  {opt.label}
                </option>
              ))}
            </select>

            {form.fee_preset !== "zero" && (
              <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div>
                  <label
                    htmlFor="holding-fee-per-share"
                    className="block text-[11px] font-medium text-slate-600"
                  >
                    每股費用 ($)
                  </label>
                  <input
                    id="holding-fee-per-share"
                    type="number"
                    step="any"
                    min="0"
                    value={form.fee_per_share}
                    onChange={(e) =>
                      updateField({ fee_per_share: e.target.value })
                    }
                    className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label
                    htmlFor="holding-fee-rate-pct"
                    className="block text-[11px] font-medium text-slate-600"
                  >
                    比例費率 (%)
                  </label>
                  <input
                    id="holding-fee-rate-pct"
                    type="number"
                    step="any"
                    min="0"
                    value={form.fee_rate_pct_input}
                    onChange={(e) =>
                      updateField({ fee_rate_pct_input: e.target.value })
                    }
                    className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label
                    htmlFor="holding-fee-min"
                    className="block text-[11px] font-medium text-slate-600"
                  >
                    最低低消 ($)
                  </label>
                  <input
                    id="holding-fee-min"
                    type="number"
                    step="0.01"
                    min="0"
                    value={form.fee_min}
                    onChange={(e) => updateField({ fee_min: e.target.value })}
                    className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label
                    htmlFor="holding-fee-max-pct"
                    className="block text-[11px] font-medium text-slate-600"
                  >
                    費率上限 (%)
                  </label>
                  <input
                    id="holding-fee-max-pct"
                    type="number"
                    step="any"
                    min="0"
                    placeholder="無上限"
                    value={form.fee_max_pct_input}
                    onChange={(e) =>
                      updateField({ fee_max_pct_input: e.target.value })
                    }
                    className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-900 focus:border-sky-500 focus:outline-none"
                  />
                </div>
              </div>
            )}
          </div>

          {error && (
            <div
              role="alert"
              className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-900"
            >
              {error}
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
              disabled={submitting}
              className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white shadow-2xs hover:bg-slate-800 disabled:opacity-50"
            >
              {submitting
                ? "儲存中…"
                : mode === "create"
                  ? "建立標的"
                  : "儲存更新"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
