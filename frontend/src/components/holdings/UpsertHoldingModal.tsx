import { Download, Loader2, Wand2, X } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { fetchMarketData, getErrorMessage, upsertHolding } from "../../api";
import type { FeePreset, HoldingResponse, MarketDataResponse } from "../../types/api";
import {
  feePresetPatch,
  pctInputToRatio,
  ratioToPctInput,
  suggestParamsFromAtr,
} from "../../utils/calculatorForm";
import { FEE_PRESET_MAP, FEE_PRESET_OPTIONS } from "../../utils/fees";
import { formatPercent } from "../../utils/format";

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
  grid_step_pct_input: string;
  trail_buffer_pct_input: string;
  stop_limit_slippage_pct_input: string;
  max_depth_pct_input: string;
  fee_preset: FeePreset;
  fee_per_share: string;
  fee_rate_pct_input: string;
  fee_min: string;
  fee_max_pct_input: string;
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
      grid_step_pct_input: ratioToPctInput(holding.grid_step_pct, "2"),
      trail_buffer_pct_input: ratioToPctInput(holding.trail_buffer_pct, "0.5"),
      stop_limit_slippage_pct_input: ratioToPctInput(
        holding.stop_limit_slippage_pct,
        "0.2",
      ),
      max_depth_pct_input: ratioToPctInput(holding.max_depth_pct, "20"),
      fee_preset: holding.fee_preset,
      fee_per_share: holding.fee_per_share,
      fee_rate_pct_input: ratioToPctInput(holding.fee_rate_pct, "0"),
      fee_min: holding.fee_min,
      fee_max_pct_input: ratioToPctInput(holding.fee_max_pct, ""),
    };
  }
  return {
    symbol: "",
    budget: "20000",
    initial_price: "",
    base_ratio_pct: "30",
    grid_step_pct_input: "2",
    trail_buffer_pct_input: "0.5",
    stop_limit_slippage_pct_input: "0.2",
    max_depth_pct_input: "20",
    ...feePresetPatch("ibkr_tiered"),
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
  const [marketRef, setMarketRef] = useState<MarketDataResponse | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setForm(buildInitialState(mode, initialHolding));
      setError(null);
      setMarketRef(null);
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
      setError("請先輸入美股代號再查詢參考行情");
      return;
    }
    setFetchingMarket(true);
    setError(null);
    try {
      const market = await fetchMarketData(sym);
      setMarketRef(market);
      updateField({
        symbol: market.symbol,
        initial_price:
          mode === "create" || !form.initial_price
            ? market.close
            : form.initial_price,
      });
    } catch (err) {
      setError(getErrorMessage(err, `無法抓取 ${sym} 參考行情資料`));
    } finally {
      setFetchingMarket(false);
    }
  };

  const handleApplyAtrSuggestion = () => {
    if (!marketRef) return;
    const suggestion = suggestParamsFromAtr(
      marketRef.atr_14_pct,
      marketRef.atr_50_pct,
    );
    if (suggestion) {
      updateField(suggestion);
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
    const gridStepPct = pctInputToRatio(form.grid_step_pct_input);
    const trailBufferPct = pctInputToRatio(form.trail_buffer_pct_input);
    const stopLimitSlippagePct = pctInputToRatio(
      form.stop_limit_slippage_pct_input,
    );
    const maxDepthPct = pctInputToRatio(form.max_depth_pct_input);

    if (
      !baseRatio ||
      !gridStepPct ||
      !trailBufferPct ||
      !stopLimitSlippagePct ||
      !maxDepthPct
    ) {
      setError("請輸入有效的底倉比例與各項接刀百分比參數");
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
        grid_step_pct: gridStepPct,
        trail_buffer_pct: trailBufferPct,
        stop_limit_slippage_pct: stopLimitSlippagePct,
        max_depth_pct: maxDepthPct,
        fee_preset: form.fee_preset,
        ...(form.fee_preset !== "zero"
          ? {
              fee_per_share: form.fee_per_share.trim() || "0",
              fee_rate_pct: feeRatePct,
              fee_min: form.fee_min.trim() || "0",
              fee_max_pct: feeMaxPct,
            }
          : {}),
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
                : `編輯 ${form.symbol} 接刀參數`}
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              {mode === "create"
                ? "新建標的若尚無持股，系統將依初始底倉比例自動建立底倉（base lot）。"
                : "調整策略參數不會更動既有持股明細（lots），僅更新百分比與費率設定。"}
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
          {/* Symbol + Optional Market Reference Fetch */}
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
              <span>查詢參考收盤價 / ATR</span>
            </button>
          </div>

          {marketRef && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50/80 px-3.5 py-2.5 text-xs text-emerald-900">
              <span>
                {marketRef.symbol}（{marketRef.trading_date} 收盤 $
                {marketRef.close} · 參考 ATR14{" "}
                {formatPercent(marketRef.atr_14_pct)} / ATR50{" "}
                {formatPercent(marketRef.atr_50_pct)}）
              </span>
              <button
                type="button"
                onClick={handleApplyAtrSuggestion}
                className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-indigo-700"
              >
                <Wand2 className="h-3 w-3" />
                <span>一鍵帶入建議百分比</span>
              </button>
            </div>
          )}

          {/* Core Capital & Anchor */}
          <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-3">
            <div>
              <label
                htmlFor="holding-budget"
                className="block text-xs font-medium text-slate-700"
              >
                投入總預算 ($){" "}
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
                初始底倉比例 (%){" "}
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

          {/* Direct Percentage Parameters */}
          <div className="grid grid-cols-2 gap-3.5 sm:grid-cols-4">
            <div>
              <label
                htmlFor="holding-grid-step"
                className="block text-xs font-medium text-slate-700"
              >
                接刀間隔 (%)
              </label>
              <input
                id="holding-grid-step"
                type="number"
                step="any"
                required
                value={form.grid_step_pct_input}
                onChange={(e) =>
                  updateField({ grid_step_pct_input: e.target.value })
                }
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-sm text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label
                htmlFor="holding-trail-pct"
                className="block text-xs font-medium text-slate-700"
              >
                追蹤反彈 (%)
              </label>
              <input
                id="holding-trail-pct"
                type="number"
                step="any"
                required
                value={form.trail_buffer_pct_input}
                onChange={(e) =>
                  updateField({ trail_buffer_pct_input: e.target.value })
                }
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-sm text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label
                htmlFor="holding-slippage-pct"
                className="block text-xs font-medium text-slate-700"
              >
                止損限價滑點 (%)
              </label>
              <input
                id="holding-slippage-pct"
                type="number"
                step="any"
                required
                value={form.stop_limit_slippage_pct_input}
                onChange={(e) =>
                  updateField({ stop_limit_slippage_pct_input: e.target.value })
                }
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-sm text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label
                htmlFor="holding-max-depth"
                className="block text-xs font-medium text-slate-700"
              >
                最大接刀深度 (%)
              </label>
              <input
                id="holding-max-depth"
                type="number"
                step="any"
                required
                value={form.max_depth_pct_input}
                onChange={(e) =>
                  updateField({ max_depth_pct_input: e.target.value })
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
                買入手續費方案（Fee Schedule）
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
