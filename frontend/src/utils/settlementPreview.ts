import Decimal from "decimal.js";
import type { DecimalString, FeeSchedule, LotType } from "../types/api";
import { estimateOrderFee, isZeroFeeSchedule } from "./fees";

const CalcDecimal = Decimal.clone({
  precision: 40,
  rounding: Decimal.ROUND_HALF_EVEN,
});

function roundPrice(val: Decimal): Decimal {
  return val.toDecimalPlaces(2, Decimal.ROUND_HALF_EVEN);
}

function roundRatio(val: Decimal): Decimal {
  return val.toDecimalPlaces(6, Decimal.ROUND_HALF_EVEN);
}

/**
 * Mirrors backend `floor_int`: quantize to 10 decimal places with ROUND_HALF_EVEN,
 * then take floor to avoid floating/repeating-decimal boundary artifacts.
 */
function floorInt(val: Decimal): number {
  return val
    .toDecimalPlaces(10, Decimal.ROUND_HALF_EVEN)
    .toDecimalPlaces(0, Decimal.ROUND_FLOOR)
    .toNumber();
}

export interface SettlementPreviewInput {
  lotType: LotType;
  lotPrice: DecimalString;
  lotShares: number;
  lotBuyFee?: DecimalString;
  exitPrice: string;
  retainSharesOverride: string;
  exitFeeOverride?: string;
  baseRatio: DecimalString;
  realizedProfit: DecimalString;
  realizedFees?: DecimalString;
  baseProfitPool: DecimalString;
  feeSchedule?: FeeSchedule;
  existingBaseShares: number | null;
  existingBasePrice: DecimalString | null;
}

export interface SettlementPreviewResult {
  exitPrice: DecimalString;
  realizedGain: DecimalString;
  grossGain: DecimalString;
  buyFee: DecimalString;
  sellFee: DecimalString;
  autoEstimatedSellFee: DecimalString;
  totalFee: DecimalString;
  netGain: DecimalString;
  feeDragPct: DecimalString | null;
  profitToBasePool: DecimalString;
  availableBasePool: DecimalString;
  autoRetainShares: number;
  retainShares: number;
  sellShares: number;
  newRealizedProfit: DecimalString;
  newRealizedFees: DecimalString;
  newBaseProfitPool: DecimalString;
  newBaseShares: number | null;
  newBasePrice: DecimalString | null;
  createsNewBaseLot: boolean;
}

export type SettlementPreviewOutcome =
  | { ok: true; preview: SettlementPreviewResult }
  | { ok: false; error: string };

export function computeSettlementPreview(
  input: SettlementPreviewInput,
): SettlementPreviewOutcome {
  if (input.lotType !== "grid") {
    return { ok: false, error: "僅支援對 grid 網格持股執行停利結算" };
  }

  const trimmedExit = input.exitPrice.trim();
  if (!trimmedExit) {
    return { ok: false, error: "請輸入實際出場價（exit_price）" };
  }

  let exitPrice: Decimal;
  let lotPrice: Decimal;
  let baseRatio: Decimal;
  let realizedProfit: Decimal;
  let realizedFees: Decimal;
  let baseProfitPool: Decimal;
  let buyFee: Decimal;

  try {
    exitPrice = new CalcDecimal(trimmedExit);
    lotPrice = new CalcDecimal(input.lotPrice);
    baseRatio = new CalcDecimal(input.baseRatio);
    realizedProfit = new CalcDecimal(input.realizedProfit);
    realizedFees = new CalcDecimal(input.realizedFees ?? "0");
    baseProfitPool = new CalcDecimal(input.baseProfitPool);
    buyFee = roundPrice(new CalcDecimal(input.lotBuyFee ?? "0"));
  } catch {
    return { ok: false, error: "請輸入合法的數值格式" };
  }

  if (!exitPrice.isFinite() || exitPrice.lte(0)) {
    return { ok: false, error: "實際出場價必須大於 0" };
  }
  if (exitPrice.lte(lotPrice)) {
    return {
      ok: false,
      error: `停利出場價必須高於買入成交價（$${lotPrice.toFixed(2)}）`,
    };
  }
  if (!buyFee.isFinite() || buyFee.lt(0)) {
    return { ok: false, error: "買入手續費必須大於或等於 0" };
  }

  const trimmedRetain = input.retainSharesOverride.trim();
  let parsedRetainOverride: number | null = null;
  if (trimmedRetain !== "") {
    if (!/^\d+$/.test(trimmedRetain)) {
      return { ok: false, error: "自訂留股數必須為非負整數" };
    }
    const parsed = Number(trimmedRetain);
    if (!Number.isSafeInteger(parsed) || parsed > input.lotShares) {
      return {
        ok: false,
        error: `自訂留股數須介於 0 與 ${input.lotShares} 之間`,
      };
    }
    parsedRetainOverride = parsed;
  }

  const trimmedExitFee = (input.exitFeeOverride ?? "").trim();
  let explicitExitFee: Decimal | null = null;
  if (trimmedExitFee !== "") {
    try {
      const parsedFee = new CalcDecimal(trimmedExitFee);
      if (!parsedFee.isFinite() || parsedFee.lt(0)) {
        return { ok: false, error: "賣出手續費必須為大於或等於 0 的數值" };
      }
      explicitExitFee = roundPrice(parsedFee);
    } catch {
      return { ok: false, error: "賣出手續費須為合法數值" };
    }
  }

  const lotSharesDec = new CalcDecimal(input.lotShares);
  const grossGain = lotSharesDec.times(exitPrice.minus(lotPrice));
  const schedule = input.feeSchedule;

  // Determine sellFee (explicit override or auto-estimated mirroring backend 2-pass)
  let sellFee: Decimal;
  if (explicitExitFee !== null) {
    sellFee = explicitExitFee;
  } else if (schedule && !isZeroFeeSchedule(schedule)) {
    if (parsedRetainOverride !== null) {
      sellFee = new CalcDecimal(
        estimateOrderFee(
          input.lotShares - parsedRetainOverride,
          exitPrice.toFixed(2),
          schedule,
        ),
      );
    } else {
      const estFull = new CalcDecimal(
        estimateOrderFee(input.lotShares, exitPrice.toFixed(2), schedule),
      );
      const prelimNet = grossGain.minus(buyFee).minus(estFull);
      const prelimPool = baseProfitPool.plus(
        prelimNet.gt(0) ? prelimNet.times(baseRatio) : new CalcDecimal(0),
      );
      const prelimRetain = Math.min(
        input.lotShares,
        Math.max(0, floorInt(prelimPool.div(exitPrice))),
      );
      sellFee = new CalcDecimal(
        estimateOrderFee(
          input.lotShares - prelimRetain,
          exitPrice.toFixed(2),
          schedule,
        ),
      );
    }
  } else {
    sellFee = new CalcDecimal("0.00");
  }

  const totalFee = buyFee.plus(sellFee);
  const netGain = grossGain.minus(totalFee);
  const profitToBasePool = netGain.gt(0)
    ? netGain.times(baseRatio)
    : new CalcDecimal(0);
  const availableBasePool = baseProfitPool.plus(profitToBasePool);

  const rawMaxRetain = floorInt(availableBasePool.div(exitPrice));
  const autoRetainShares = Math.min(input.lotShares, Math.max(0, rawMaxRetain));

  let retainShares = autoRetainShares;
  if (parsedRetainOverride !== null) {
    const needed = new CalcDecimal(parsedRetainOverride).times(exitPrice);
    if (needed.gt(availableBasePool)) {
      return {
        ok: false,
        error: `自訂留股 ${parsedRetainOverride} 股需 $${roundPrice(needed).toFixed(2)}，超過可用底倉獲利池 $${roundPrice(availableBasePool).toFixed(2)}（最多可留 ${autoRetainShares} 股）`,
      };
    }
    retainShares = parsedRetainOverride;
  }

  const sellShares = input.lotShares - retainShares;
  const autoEstimatedSellFee =
    schedule && !isZeroFeeSchedule(schedule)
      ? estimateOrderFee(sellShares, exitPrice.toFixed(2), schedule)
      : "0.00";
  const newRealizedProfit = roundPrice(realizedProfit.plus(grossGain));
  const newRealizedFees = roundPrice(realizedFees.plus(totalFee));
  const newBaseProfitPool = roundPrice(
    availableBasePool.minus(new CalcDecimal(retainShares).times(exitPrice)),
  );
  const feeDragPct = grossGain.gt(0)
    ? roundRatio(totalFee.div(grossGain)).toFixed(6)
    : null;

  let newBaseShares: number | null = input.existingBaseShares;
  let newBasePrice: DecimalString | null = input.existingBasePrice;
  let createsNewBaseLot = false;

  if (retainShares > 0) {
    if (
      input.existingBaseShares !== null &&
      input.existingBasePrice !== null
    ) {
      const existingSharesDec = new CalcDecimal(input.existingBaseShares);
      const existingPriceDec = new CalcDecimal(input.existingBasePrice);
      const retainDec = new CalcDecimal(retainShares);
      const mergedShares = input.existingBaseShares + retainShares;
      const mergedPrice = roundPrice(
        existingSharesDec
          .times(existingPriceDec)
          .plus(retainDec.times(exitPrice))
          .div(mergedShares),
      );
      newBaseShares = mergedShares;
      newBasePrice = mergedPrice.toFixed(2);
    } else {
      newBaseShares = retainShares;
      newBasePrice = roundPrice(exitPrice).toFixed(2);
      createsNewBaseLot = true;
    }
  }

  const roundedGross = roundPrice(grossGain).toFixed(2);
  return {
    ok: true,
    preview: {
      exitPrice: roundPrice(exitPrice).toFixed(2),
      realizedGain: roundedGross,
      grossGain: roundedGross,
      buyFee: roundPrice(buyFee).toFixed(2),
      sellFee: roundPrice(sellFee).toFixed(2),
      autoEstimatedSellFee,
      totalFee: roundPrice(totalFee).toFixed(2),
      netGain: roundPrice(netGain).toFixed(2),
      feeDragPct,
      profitToBasePool: roundPrice(profitToBasePool).toFixed(2),
      availableBasePool: roundPrice(availableBasePool).toFixed(2),
      autoRetainShares,
      retainShares,
      sellShares,
      newRealizedProfit: newRealizedProfit.toFixed(2),
      newRealizedFees: newRealizedFees.toFixed(2),
      newBaseProfitPool: newBaseProfitPool.toFixed(2),
      newBaseShares,
      newBasePrice,
      createsNewBaseLot,
    },
  };
}

export function suggestTakeProfitPrice(
  lotPrice: DecimalString,
  takeProfitAtrMult: DecimalString,
  atr14Pct: DecimalString | null,
): string {
  try {
    const price = new CalcDecimal(lotPrice);
    if (!atr14Pct) {
      return roundPrice(price.times("1.02")).toFixed(2);
    }
    const mult = new CalcDecimal(takeProfitAtrMult);
    const atr = new CalcDecimal(atr14Pct);
    const tpPct = mult.times(atr);
    const suggested = roundPrice(price.times(new CalcDecimal(1).plus(tpPct)));
    return suggested.gt(price)
      ? suggested.toFixed(2)
      : roundPrice(price.plus("0.01")).toFixed(2);
  } catch {
    return "";
  }
}
