import { describe, expect, it } from "vitest";
import type { HoldingResponse, MarketDataResponse } from "../types/api";
import {
  applyMarketDataToHoldingForm,
  buildComputeRequest,
  DEFAULT_CALCULATOR_FORM,
  formFromHolding,
  pctInputToRatio,
  ratioToPctInput,
  suggestParamsFromAtr,
} from "./calculatorForm";

describe("calculatorForm utilities", () => {
  it("converts ratios and percentage inputs without floating point drift", () => {
    expect(ratioToPctInput("0.018500")).toBe("1.85");
    expect(ratioToPctInput("0.30")).toBe("30");
    expect(pctInputToRatio("1.85")).toBe("0.018500");
    expect(pctInputToRatio("30")).toBe("0.300000");
    expect(pctInputToRatio("")).toBeNull();
  });

  it("maps HoldingResponse into CalculatorFormState with direct percentage params", () => {
    const holding: HoldingResponse = {
      symbol: "AAPL",
      budget: "20000.00",
      initial_price: "228.50",
      base_ratio: "0.30",
      grid_step_pct: "0.015000",
      trail_buffer_pct: "0.004000",
      stop_limit_slippage_pct: "0.001500",
      max_depth_pct: "0.150000",
      open_buy_fees: "1.05",
      fee_preset: "ibkr_tiered",
      fee_per_share: "0.0035",
      fee_rate_pct: "0.000000",
      fee_min: "0.35",
      fee_max_pct: "0.010000",
      lots: [],
    };
    const form = formFromHolding(holding, "230.00");
    expect(form.symbol).toBe("AAPL");
    expect(form.base_ratio_pct).toBe("30");
    expect(form.grid_step_pct_input).toBe("1.5");
    expect(form.trail_buffer_pct_input).toBe("0.4");
    expect(form.stop_limit_slippage_pct_input).toBe("0.15");
    expect(form.max_depth_pct_input).toBe("15");
    expect(form.fee_preset).toBe("ibkr_tiered");
    expect(form.fee_per_share).toBe("0.0035");
    expect(form.fee_min).toBe("0.35");
    expect(form.fee_max_pct_input).toBe("1");
    expect(form.current_price).toBe("230.00");
  });

  it("builds compute request without ATR and respects simulateNewMode flag", () => {
    const lots = [{ id: "lot-1", type: "base" as const, price: "220.00", shares: 27 }];
    const rebalance = buildComputeRequest(DEFAULT_CALCULATOR_FORM, lots, false);
    expect(rebalance.error).toBeNull();
    expect(rebalance.request?.holdings).toHaveLength(1);
    expect(rebalance.request?.grid_step_pct).toBe("0.020000");
    expect(rebalance.request?.trail_buffer_pct).toBe("0.005000");
    expect(rebalance.request?.stop_limit_slippage_pct).toBe("0.002000");
    expect(rebalance.request?.max_depth_pct).toBe("0.200000");

    const simulatedNew = buildComputeRequest(DEFAULT_CALCULATOR_FORM, lots, true);
    expect(simulatedNew.error).toBeNull();
    expect(simulatedNew.request?.holdings).toHaveLength(0);
  });

  it("applies market close as current_price without overwriting manual percentage params", () => {
    const baseHolding: HoldingResponse = {
      symbol: "NVDA",
      budget: "30000.00",
      initial_price: "142.00",
      base_ratio: "0.30",
      grid_step_pct: "0.030000",
      trail_buffer_pct: "0.007500",
      stop_limit_slippage_pct: "0.002500",
      max_depth_pct: "0.300000",
      open_buy_fees: "1.05",
      fee_preset: "ibkr_tiered",
      fee_per_share: "0.0035",
      fee_rate_pct: "0.000000",
      fee_min: "0.35",
      fee_max_pct: "0.010000",
      lots: [],
    };
    const cachedMarket: MarketDataResponse = {
      symbol: "NVDA",
      trading_date: "2026-12-15",
      close: "119.22",
      atr_14_pct: "0.078952",
      atr_50_pct: "0.072051",
      cache_hit: true,
      warnings: [],
    };

    const noCache = applyMarketDataToHoldingForm(baseHolding, null);
    expect(noCache.current_price).toBe("");
    expect(noCache.grid_step_pct_input).toBe("3");

    const withMarket = applyMarketDataToHoldingForm(baseHolding, cachedMarket);
    expect(withMarket.current_price).toBe("119.22");
    expect(withMarket.grid_step_pct_input).toBe("3");
    expect(withMarket.max_depth_pct_input).toBe("30");
  });

  it("computes one-click ATR percentage suggestions yielding 10-level compound depth", () => {
    const suggestion = suggestParamsFromAtr("0.025000", "0.020000");
    expect(suggestion).toEqual({
      grid_step_pct_input: "1.5",
      trail_buffer_pct_input: "0.38",
      stop_limit_slippage_pct_input: "0.12",
      max_depth_pct_input: "14.03",
    });

    expect(suggestParamsFromAtr("0", "0.02")).toBeNull();
    expect(suggestParamsFromAtr("bad", "0.02")).toBeNull();
  });
});
