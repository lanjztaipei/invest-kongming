import { describe, expect, it } from "vitest";
import type { FeeSchedule } from "../types/api";
import { estimateOrderFee, getFeeDragInfo } from "./fees";
import { computeSettlementPreview } from "./settlementPreview";

describe("fees utilities", () => {
  it("matches backend IBKR Tiered, IBKR Fixed, Percentage, and 1% cap rules", () => {
    const tiered: FeeSchedule = {
      preset: "ibkr_tiered",
      per_share: "0.0035",
      rate_pct: "0.000000",
      min_fee: "0.35",
      max_pct: "0.010000",
    };
    expect(estimateOrderFee(10, "100.00", tiered)).toBe("0.35");
    expect(estimateOrderFee(500, "100.00", tiered)).toBe("1.75");
    expect(estimateOrderFee(10, "2.00", tiered)).toBe("0.20");
    expect(estimateOrderFee(0, "100.00", tiered)).toBe("0.00");

    const pct: FeeSchedule = {
      preset: "percentage",
      per_share: "0",
      rate_pct: "0.001500",
      min_fee: "15.00",
      max_pct: null,
    };
    expect(estimateOrderFee(10, "200.00", pct)).toBe("15.00");
    expect(estimateOrderFee(100, "200.00", pct)).toBe("30.00");
  });

  it("classifies fee drag into healthy (<5%), warn (5%-15%), danger (>15% or net<=0)", () => {
    expect(getFeeDragInfo("0.032000", "96.80", "3.20").tone).toBe("healthy");
    expect(getFeeDragInfo("0.050000", "95.00", "5.00").tone).toBe("warn");
    expect(getFeeDragInfo("0.150000", "85.00", "15.00").tone).toBe("warn");
    expect(getFeeDragInfo("0.151000", "84.90", "15.10").tone).toBe("danger");
    expect(getFeeDragInfo("1.200000", "-2.00", "12.00").label).toBe("負淨利");
    expect(getFeeDragInfo("0.000000", "100.00", "0.00").tone).toBe("neutral");
  });

  it("computes net profit, auto sell fee, and net base pool in settlement preview", () => {
    const fixed: FeeSchedule = {
      preset: "ibkr_fixed",
      per_share: "0.005",
      rate_pct: "0.000000",
      min_fee: "1.00",
      max_pct: "0.010000",
    };
    const outcome = computeSettlementPreview({
      lotType: "grid",
      lotPrice: "190.00",
      lotShares: 10,
      lotBuyFee: "1.00",
      exitPrice: "200.00",
      retainSharesOverride: "",
      exitFeeOverride: "",
      baseRatio: "0.30",
      realizedProfit: "0.00",
      realizedFees: "0.00",
      baseProfitPool: "180.00",
      feeSchedule: fixed,
      existingBaseShares: 15,
      existingBasePrice: "200.00",
    });

    expect(outcome.ok).toBe(true);
    if (!outcome.ok) return;
    expect(outcome.preview.grossGain).toBe("100.00");
    expect(outcome.preview.buyFee).toBe("1.00");
    expect(outcome.preview.sellFee).toBe("1.00");
    expect(outcome.preview.totalFee).toBe("2.00");
    expect(outcome.preview.netGain).toBe("98.00");
    expect(outcome.preview.feeDragPct).toBe("0.020000");
    expect(outcome.preview.retainShares).toBe(1);
    expect(outcome.preview.sellShares).toBe(9);
    expect(outcome.preview.newBaseProfitPool).toBe("9.40");
    expect(outcome.preview.newRealizedFees).toBe("2.00");
  });
});
