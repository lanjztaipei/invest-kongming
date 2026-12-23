import Decimal from "decimal.js";
import type { DecimalString, FeePreset, FeeSchedule, HoldingResponse } from "../types/api";

const FeeDecimal = Decimal.clone({
  precision: 40,
  rounding: Decimal.ROUND_HALF_EVEN,
});

export interface FeePresetMeta {
  preset: FeePreset;
  label: string;
  shortLabel: string;
  description: string;
  per_share: string;
  /** Human percentage string for form inputs, e.g. "0.15" for 0.15% */
  rate_pct_input: string;
  min_fee: string;
  /** Human percentage string for form inputs, e.g. "1" for 1%, or "" for no cap */
  max_pct_input: string;
}

export const FEE_PRESET_MAP: Record<FeePreset, FeePresetMeta> = {
  zero: {
    preset: "zero",
    label: "免手續費（Firstrade / Schwab）",
    shortLabel: "免手續費",
    description: "$0 佣金",
    per_share: "0",
    rate_pct_input: "0",
    min_fee: "0.00",
    max_pct_input: "",
  },
  ibkr_tiered: {
    preset: "ibkr_tiered",
    label: "IBKR 階梯式（Tiered）",
    shortLabel: "IBKR Tiered",
    description: "$0.0035/股 · 低消 $0.35 · 上限 1%",
    per_share: "0.0035",
    rate_pct_input: "0",
    min_fee: "0.35",
    max_pct_input: "1",
  },
  ibkr_fixed: {
    preset: "ibkr_fixed",
    label: "IBKR 固定式（Fixed）",
    shortLabel: "IBKR Fixed",
    description: "$0.005/股 · 低消 $1.00 · 上限 1%",
    per_share: "0.005",
    rate_pct_input: "0",
    min_fee: "1.00",
    max_pct_input: "1",
  },
  percentage: {
    preset: "percentage",
    label: "百分比／複委託",
    shortLabel: "複委託 (%)",
    description: "預設 0.15% · 低消 $15（可自訂）",
    per_share: "0",
    rate_pct_input: "0.15",
    min_fee: "15.00",
    max_pct_input: "",
  },
  custom: {
    preset: "custom",
    label: "自訂費率（Custom）",
    shortLabel: "自訂",
    description: "自由組合每股 / 比例 / 低消 / 上限",
    per_share: "0",
    rate_pct_input: "0",
    min_fee: "0.00",
    max_pct_input: "",
  },
};

export const FEE_PRESET_OPTIONS: readonly FeePresetMeta[] = [
  FEE_PRESET_MAP.zero,
  FEE_PRESET_MAP.ibkr_tiered,
  FEE_PRESET_MAP.ibkr_fixed,
  FEE_PRESET_MAP.percentage,
  FEE_PRESET_MAP.custom,
];

export function feeScheduleFromHolding(holding: HoldingResponse): FeeSchedule {
  return {
    preset: holding.fee_preset,
    per_share: holding.fee_per_share,
    rate_pct: holding.fee_rate_pct,
    min_fee: holding.fee_min,
    max_pct: holding.fee_max_pct,
  };
}

export function isZeroFeeSchedule(schedule: FeeSchedule): boolean {
  try {
    return (
      new FeeDecimal(schedule.per_share).eq(0) &&
      new FeeDecimal(schedule.rate_pct).eq(0) &&
      new FeeDecimal(schedule.min_fee).eq(0)
    );
  } catch {
    return true;
  }
}

/**
 * Mirrors backend `estimate_order_fee`:
 * raw = shares * per_share + notional * rate_pct
 * fee = max(raw, min_fee)
 * if max_pct != null: fee = min(fee, notional * max_pct)
 */
export function estimateOrderFee(
  shares: number,
  price: DecimalString | number,
  schedule: FeeSchedule,
): DecimalString {
  if (!Number.isInteger(shares) || shares <= 0 || isZeroFeeSchedule(schedule)) {
    return "0.00";
  }
  try {
    const p = new FeeDecimal(price);
    if (!p.isFinite() || p.lte(0)) {
      return "0.00";
    }
    const perShare = new FeeDecimal(schedule.per_share);
    const ratePct = new FeeDecimal(schedule.rate_pct);
    const minFee = new FeeDecimal(schedule.min_fee);
    const sharesDec = new FeeDecimal(shares);
    const notional = sharesDec.times(p);
    const raw = sharesDec.times(perShare).plus(notional.times(ratePct));
    let fee = Decimal.max(raw, minFee);
    if (schedule.max_pct !== null && schedule.max_pct.trim() !== "") {
      const cap = notional.times(new FeeDecimal(schedule.max_pct));
      fee = Decimal.min(fee, cap);
    }
    return fee.toDecimalPlaces(2, Decimal.ROUND_HALF_EVEN).toFixed(2);
  } catch {
    return "0.00";
  }
}
