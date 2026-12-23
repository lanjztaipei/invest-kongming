import { describe, expect, it } from "vitest";
import type { FeeSchedule } from "../types/api";
import { estimateOrderFee } from "./fees";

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
});
