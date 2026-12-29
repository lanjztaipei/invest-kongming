import { describe, expect, it } from "vitest";
import { parseCsvFilename } from "./calculator";

describe("TWS Basket CSV export helpers", () => {
  it("extracts attachment filename from Content-Disposition header", () => {
    expect(
      parseCsvFilename(
        'attachment; filename="kongming-basket-GLDM-20261223.csv"',
      ),
    ).toBe("kongming-basket-GLDM-20261223.csv");
    expect(
      parseCsvFilename("attachment; filename=kongming-basket-MULTI-20261223.csv"),
    ).toBe("kongming-basket-MULTI-20261223.csv");
    expect(parseCsvFilename(null)).toBe("kongming-basket.csv");
    expect(parseCsvFilename("inline")).toBe("kongming-basket.csv");
  });
});
