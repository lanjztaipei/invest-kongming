import Decimal from "decimal.js";
import type {
  CalculatorComputeRequest,
  FeePreset,
  HoldingResponse,
  LotInput,
  MarketDataResponse,
  UpsertHoldingRequest,
} from "../types/api";
import { FEE_PRESET_MAP } from "./fees";

export interface HoldingFormState {
  symbol: string;
  budget: string;
  initial_price: string;
  /** Stored as human percentage string in form, e.g. "30" for 0.30 */
  base_ratio_pct: string;
  /** Stored as human percentage string in form, e.g. "2" for 0.02 */
  grid_step_pct_input: string;
  /** Stored as human percentage string in form, e.g. "0.5" for 0.005 */
  trail_buffer_pct_input: string;
  /** Stored as human percentage string in form, e.g. "0.2" for 0.002 */
  stop_limit_slippage_pct_input: string;
  /** Stored as human percentage string in form, e.g. "20" for 0.20 */
  max_depth_pct_input: string;
  fee_preset: FeePreset;
  fee_per_share: string;
  /** Stored as human percentage string in form, e.g. "0.15" for 0.0015 */
  fee_rate_pct_input: string;
  fee_min: string;
  /** Stored as human percentage string in form, e.g. "1" for 0.01, or "" for no cap */
  fee_max_pct_input: string;
}

export interface CalculatorFormState extends HoldingFormState {
  current_price: string;
}

export const DEFAULT_CALCULATOR_FORM: CalculatorFormState = {
  symbol: "AAPL",
  budget: "20000",
  initial_price: "220.00",
  base_ratio_pct: "30",
  grid_step_pct_input: "2",
  trail_buffer_pct_input: "0.5",
  stop_limit_slippage_pct_input: "0.2",
  max_depth_pct_input: "20",
  fee_preset: "zero",
  fee_per_share: "0",
  fee_rate_pct_input: "0",
  fee_min: "0.00",
  fee_max_pct_input: "",
  current_price: "",
};

export function feePresetPatch(preset: FeePreset): Pick<
  CalculatorFormState,
  "fee_preset" | "fee_per_share" | "fee_rate_pct_input" | "fee_min" | "fee_max_pct_input"
> {
  const meta = FEE_PRESET_MAP[preset];
  return {
    fee_preset: preset,
    fee_per_share: meta.per_share,
    fee_rate_pct_input: meta.rate_pct_input,
    fee_min: meta.min_fee,
    fee_max_pct_input: meta.max_pct_input,
  };
}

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

/**
 * Computes one-click suggested percentage parameters from read-only market ATR reference:
 * - grid_step_pct = 0.60 * max(atr_14_pct, atr_50_pct)
 * - trail_buffer_pct = 0.15 * atr_14_pct (2 decimal places in %, matching IBKR 0.01% step)
 * - stop_limit_slippage_pct = 0.05 * atr_14_pct
 * - max_depth_pct = 1 - (1 - grid_step_pct)^10 (rounded up to 0.01% so geometric log floor yields 10 levels)
 */
export function suggestParamsFromAtr(
  atr14Pct: string,
  atr50Pct: string,
): Pick<
  CalculatorFormState,
  | "grid_step_pct_input"
  | "trail_buffer_pct_input"
  | "stop_limit_slippage_pct_input"
  | "max_depth_pct_input"
> | null {
  try {
    const a14 = new Decimal(atr14Pct);
    const a50 = new Decimal(atr50Pct);
    if (!a14.isFinite() || !a50.isFinite() || a14.lte(0) || a50.lte(0)) {
      return null;
    }
    const effectiveAtr = Decimal.max(a14, a50);
    const gridStepPct = Decimal.min(
      new Decimal("0.5"),
      effectiveAtr.times("0.6"),
    ).toDecimalPlaces(4, Decimal.ROUND_HALF_EVEN);
    const trailPct = Decimal.min(
      new Decimal("0.5"),
      a14.times("0.15"),
    ).toDecimalPlaces(4, Decimal.ROUND_HALF_EVEN);
    const slippagePct = Decimal.min(
      new Decimal("0.5"),
      a14.times("0.05"),
    ).toDecimalPlaces(4, Decimal.ROUND_HALF_EVEN);

    const exactTenLevelDepth = new Decimal(1).minus(
      new Decimal(1).minus(gridStepPct).pow(10),
    );
    const maxDepthPct = Decimal.min(
      new Decimal("0.95"),
      exactTenLevelDepth.toDecimalPlaces(4, Decimal.ROUND_CEIL),
    );

    return {
      grid_step_pct_input: gridStepPct.times(100).toString(),
      trail_buffer_pct_input: trailPct.times(100).toString(),
      stop_limit_slippage_pct_input: slippagePct.times(100).toString(),
      max_depth_pct_input: maxDepthPct.times(100).toString(),
    };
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
    current_price: currentPrice,
  };
}

export function applyMarketDataToHoldingForm(
  holding: HoldingResponse,
  market: MarketDataResponse | null,
): CalculatorFormState {
  return formFromHolding(holding, market ? market.close : "");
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

export function buildUpsertHoldingPayload(form: HoldingFormState): {
  symbol: string | null;
  payload: UpsertHoldingRequest | null;
  error: string | null;
} {
  const symbol = form.symbol.trim().toUpperCase();
  if (!symbol) {
    return { symbol: null, payload: null, error: "請輸入美股代號" };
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
    return {
      symbol: null,
      payload: null,
      error: "請確認代號、底倉比例與各項百分比為有效數值",
    };
  }

  const feeRatePct =
    form.fee_preset === "zero"
      ? "0.000000"
      : pctInputToRatio(form.fee_rate_pct_input || "0");
  if (!feeRatePct) {
    return {
      symbol: null,
      payload: null,
      error: "請輸入有效的手續費比例（rate_pct）",
    };
  }

  const trimmedMaxPct = form.fee_max_pct_input.trim();
  const feeMaxPct =
    form.fee_preset === "zero" || trimmedMaxPct === ""
      ? null
      : pctInputToRatio(trimmedMaxPct);
  if (form.fee_preset !== "zero" && trimmedMaxPct !== "" && !feeMaxPct) {
    return {
      symbol: null,
      payload: null,
      error: "請輸入有效的手續費上限（max_pct）",
    };
  }

  return {
    symbol,
    error: null,
    payload: {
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
    },
  };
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
    return {
      request: null,
      error: "請輸入有效的底倉比例與各項百分比參數（間隔、追蹤、滑點、最大深度）",
    };
  }

  let feePerShare: string | null = null;
  let feeRatePct: string | null = null;
  let feeMin: string | null = null;
  let feeMaxPct: string | null = null;

  if (form.fee_preset !== "zero") {
    if (!isValidDecimalString(form.fee_per_share)) {
      return { request: null, error: "每股手續費（fee_per_share）須為合法數值" };
    }
    const parsedRate = pctInputToRatio(form.fee_rate_pct_input || "0");
    if (!parsedRate) {
      return { request: null, error: "手續費比例（fee_rate_pct）須為合法數值" };
    }
    if (!isValidDecimalString(form.fee_min)) {
      return { request: null, error: "最低手續費（fee_min）須為合法數值" };
    }
    const trimmedMax = form.fee_max_pct_input.trim();
    if (trimmedMax !== "") {
      const parsedMax = pctInputToRatio(trimmedMax);
      if (!parsedMax) {
        return { request: null, error: "手續費上限（fee_max_pct）須為合法數值" };
      }
      feeMaxPct = parsedMax;
    } else {
      feeMaxPct = null;
    }
    feePerShare = form.fee_per_share.trim();
    feeRatePct = parsedRate;
    feeMin = form.fee_min.trim();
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
      grid_step_pct: gridStepPct,
      trail_buffer_pct: trailBufferPct,
      stop_limit_slippage_pct: stopLimitSlippagePct,
      max_depth_pct: maxDepthPct,
      fee_preset: form.fee_preset,
      ...(form.fee_preset !== "zero"
        ? {
            fee_per_share: feePerShare,
            fee_rate_pct: feeRatePct,
            fee_min: feeMin,
            fee_max_pct: feeMaxPct,
          }
        : {}),
      holdings: simulateNewMode ? [] : holdings,
      current_price: trimmedCurrentPrice || null,
    },
  };
}
