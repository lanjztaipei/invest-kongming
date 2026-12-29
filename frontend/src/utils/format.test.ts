import { describe, expect, it } from "vitest";
import {
  formatCurrency,
  formatPercent,
  formatPrice,
  formatShares,
} from "./format";

describe("format utilities", () => {
  it("formats currency and prices without float drift", () => {
    expect(formatPrice("228.50")).toBe("$228.50");
    expect(formatCurrency("20000.00")).toBe("$20,000.00");
    expect(formatCurrency("-1234.56")).toBe("-$1,234.56");
    expect(formatPrice(null)).toBe("—");
  });

  it("formats ratios as percentages accurately", () => {
    expect(formatPercent("0.018500")).toBe("1.85%");
    expect(formatPercent("0.30")).toBe("30.00%");
    expect(formatPercent("0.008500", 2)).toBe("0.85%");
    expect(formatPercent(undefined)).toBe("—");
  });

  it("formats share counts", () => {
    expect(formatShares(1250)).toBe("1,250");
    expect(formatShares(0)).toBe("0");
    expect(formatShares(null)).toBe("—");
  });
});
