import Decimal from "decimal.js";
import type {
  CalculatorComputeRequest,
  HoldingResponse,
  LotInput,
  MarketDataResponse,
} from "../types/api";

export interface CalculatorFormState {
  symbol: string;
  budget: string;
  initial_price: string;
  /** Stored as human percentage string in form, e.g. "30" for 0.30 */
  base_ratio_pct: string;
  grid_step_atr_mult: string;
  trail_buffer_atr_mult: string;
  stop_limit_slippage_atr_mult: string;
  take_profit_atr_mult: string;
  max_depth_atr_mult: string;
  realized_profit: string;
  base_profit_pool: string;
  /** Stored as human percentage string in form, e.g. "1.85" for 0.018500 */
  atr_14_pct_input: string;
  /** Stored as human percentage string in form, e.g. "1.72" for 0.017200 */
  atr_50_pct_input: string;
  current_price: string;
}

export const DEFAULT_CALCULATOR_FORM: CalculatorFormState = {
  symbol: "AAPL",
  budget: "20000",
  initial_price: "220.00",
  base_ratio_pct: "30",
  grid_step_atr_mult: "0.6",
  trail_buffer_atr_mult: "0.15",
  stop_limit_slippage_atr_mult: "0.05",
  take_profit_atr_mult: "0.5",
  max_depth_atr_mult: "6",
  realized_profit: "0",
  base_profit_pool: "0",
  atr_14_pct_input: "2.00",
  atr_50_pct_input: "1.90",
  current_price: "",
};

export function ratioToPctInput(
  ratio: string | null | undefined,
  fallback = "",
): string {
  if (!ratio) {
    return fallback;
  }
  try {
    const val = new Decimal(ratio);
    if (!val.isFinite()) {
      return fallback;
    }
    return val.times(100).toDecimalPlaces(4).toString();
  } catch {
    return fallback;
  }
}

export function pctInputToRatio(pctInput: string): string | null {
  const trimmed = pctInput.trim();
  if (!trimmed) {
    return null;
  }
  try {
    const val = new Decimal(trimmed);
    if (!val.isFinite()) {
      return null;
    }
    return val.div(100).toFixed(6);
  } catch {
    return null;
  }
}

export function formFromHolding(
  holding: HoldingResponse,
  currentPrice = "",
): CalculatorFormState {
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
    base_profit_pool: holding.base_profit_pool,
    atr_14_pct_input: ratioToPctInput(holding.atr_14_pct, "2.00"),
    atr_50_pct_input: ratioToPctInput(holding.atr_50_pct, "1.90"),
    current_price: currentPrice,
  };
}

export function applyMarketDataToHoldingForm(
  holding: HoldingResponse,
  market: MarketDataResponse | null,
  options: { overrideManualAtr?: boolean } = {},
): CalculatorFormState {
  if (!market) {
    return formFromHolding(holding);
  }
  const baseForm = formFromHolding(holding, market.close);
  if (holding.atr_source === "manual" && !options.overrideManualAtr) {
    return baseForm;
  }
  return {
    ...baseForm,
    atr_14_pct_input: ratioToPctInput(market.atr_14_pct, "2.00"),
    atr_50_pct_input: ratioToPctInput(market.atr_50_pct, "1.90"),
  };
}

function isValidDecimalString(value: string): boolean {
  const trimmed = value.trim();
  if (!trimmed) {
    return false;
  }
  try {
    return new Decimal(trimmed).isFinite();
  } catch {
    return false;
  }
}

export function buildComputeRequest(
  form: CalculatorFormState,
  holdings: LotInput[],
  simulateNewMode: boolean,
): { request: CalculatorComputeRequest | null; error: string | null } {
  const symbol = form.symbol.trim().toUpperCase();
  if (!symbol) {
    return { request: null, error: "請輸入美股代號（例如 AAPL、NVDA）" };
  }
  if (!isValidDecimalString(form.budget)) {
    return { request: null, error: "請輸入有效的總預算（budget）" };
  }
  if (!isValidDecimalString(form.initial_price)) {
    return { request: null, error: "請輸入有效的初始基準價（initial_price）" };
  }

  const baseRatio = pctInputToRatio(form.base_ratio_pct);
  const atr14 = pctInputToRatio(form.atr_14_pct_input);
  const atr50 = pctInputToRatio(form.atr_50_pct_input);
  if (!baseRatio || !atr14 || !atr50) {
    return {
      request: null,
      error: "請輸入有效的底倉比例與 ATR14% / ATR50% 數值",
    };
  }

  const multFields: Array<[string, string]> = [
    ["grid_step_atr_mult", form.grid_step_atr_mult],
    ["trail_buffer_atr_mult", form.trail_buffer_atr_mult],
    ["stop_limit_slippage_atr_mult", form.stop_limit_slippage_atr_mult],
    ["take_profit_atr_mult", form.take_profit_atr_mult],
    ["max_depth_atr_mult", form.max_depth_atr_mult],
    ["realized_profit", form.realized_profit],
    ["base_profit_pool", form.base_profit_pool],
  ];
  for (const [label, raw] of multFields) {
    if (!isValidDecimalString(raw)) {
      return { request: null, error: `欄位 ${label} 須為合法數值` };
    }
  }

  const trimmedCurrentPrice = form.current_price.trim();
  if (trimmedCurrentPrice && !isValidDecimalString(trimmedCurrentPrice)) {
    return { request: null, error: "目前市價（current_price）須為合法數值" };
  }

  return {
    error: null,
    request: {
      symbol,
      budget: form.budget.trim(),
      initial_price: form.initial_price.trim(),
      base_ratio: baseRatio,
      grid_step_atr_mult: form.grid_step_atr_mult.trim(),
      trail_buffer_atr_mult: form.trail_buffer_atr_mult.trim(),
      stop_limit_slippage_atr_mult: form.stop_limit_slippage_atr_mult.trim(),
      take_profit_atr_mult: form.take_profit_atr_mult.trim(),
      max_depth_atr_mult: form.max_depth_atr_mult.trim(),
      realized_profit: form.realized_profit.trim(),
      base_profit_pool: form.base_profit_pool.trim(),
      atr_14_pct: atr14,
      atr_50_pct: atr50,
      holdings: simulateNewMode ? [] : holdings,
      current_price: trimmedCurrentPrice || null,
    },
  };
}
