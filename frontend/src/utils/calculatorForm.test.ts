import { describe, expect, it } from "vitest";
import type { HoldingResponse, MarketDataResponse } from "../types/api";
import {
  applyMarketDataToHoldingForm,
  buildComputeRequest,
  DEFAULT_CALCULATOR_FORM,
  formFromHolding,
  pctInputToRatio,
  ratioToPctInput,
} from "./calculatorForm";

describe("calculatorForm utilities", () => {
  it("converts ratios and percentage inputs without floating point drift", () => {
    expect(ratioToPctInput("0.018500")).toBe("1.85");
    expect(ratioToPctInput("0.30")).toBe("30");
    expect(pctInputToRatio("1.85")).toBe("0.018500");
    expect(pctInputToRatio("30")).toBe("0.300000");
    expect(pctInputToRatio("")).toBeNull();
  });

  it("maps HoldingResponse into CalculatorFormState", () => {
    const holding: HoldingResponse = {
      symbol: "AAPL",
      budget: "20000.00",
      initial_price: "228.50",
      base_ratio: "0.30",
      grid_step_atr_mult: "0.6",
      trail_buffer_atr_mult: "0.15",
      stop_limit_slippage_atr_mult: "0.05",
      take_profit_atr_mult: "0.5",
      max_depth_atr_mult: "6",
      realized_profit: "485.60",
      base_profit_pool: "145.68",
      atr_14_pct: "0.018500",
      atr_50_pct: "0.017200",
      atr_source: "fetched",
      atr_date: "2026-11-20",
      lots: [],
    };
    const form = formFromHolding(holding, "230.00");
    expect(form.symbol).toBe("AAPL");
    expect(form.base_ratio_pct).toBe("30");
    expect(form.trail_buffer_atr_mult).toBe("0.15");
    expect(form.stop_limit_slippage_atr_mult).toBe("0.05");
    expect(form.atr_14_pct_input).toBe("1.85");
    expect(form.atr_50_pct_input).toBe("1.72");
    expect(form.current_price).toBe("230.00");
  });

  it("builds compute request and respects simulateNewMode flag", () => {
    const lots = [{ id: "lot-1", type: "base" as const, price: "220.00", shares: 27 }];
    const rebalance = buildComputeRequest(DEFAULT_CALCULATOR_FORM, lots, false);
    expect(rebalance.error).toBeNull();
    expect(rebalance.request?.holdings).toHaveLength(1);
    expect(rebalance.request?.trail_buffer_atr_mult).toBe("0.15");
    expect(rebalance.request?.stop_limit_slippage_atr_mult).toBe("0.05");
    expect(rebalance.request?.atr_14_pct).toBe("0.020000");

    const simulatedNew = buildComputeRequest(DEFAULT_CALCULATOR_FORM, lots, true);
    expect(simulatedNew.error).toBeNull();
    expect(simulatedNew.request?.holdings).toHaveLength(0);
  });

  it("applies cached market data to fetched holdings while preserving manual ATR unless overridden", () => {
    const baseHolding: HoldingResponse = {
      symbol: "NVDA",
      budget: "30000.00",
      initial_price: "142.00",
      base_ratio: "0.30",
      grid_step_atr_mult: "0.6",
      trail_buffer_atr_mult: "0.15",
      stop_limit_slippage_atr_mult: "0.05",
      take_profit_atr_mult: "0.5",
      max_depth_atr_mult: "6",
      realized_profit: "1120.50",
      base_profit_pool: "196.15",
      atr_14_pct: "0.039500",
      atr_50_pct: "0.036800",
      atr_source: "fetched",
      atr_date: "2026-11-20",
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

    // Cache miss -> keeps saved holding params and empty current_price
    const noCache = applyMarketDataToHoldingForm(baseHolding, null);
    expect(noCache.current_price).toBe("");
    expect(noCache.atr_14_pct_input).toBe("3.95");
    expect(noCache.atr_50_pct_input).toBe("3.68");

    // Cache hit on fetched holding -> auto-applies close and latest ATR
    const autoApplied = applyMarketDataToHoldingForm(baseHolding, cachedMarket);
    expect(autoApplied.current_price).toBe("119.22");
    expect(autoApplied.initial_price).toBe("142.00");
    expect(autoApplied.atr_14_pct_input).toBe("7.8952");
    expect(autoApplied.atr_50_pct_input).toBe("7.2051");

    // Cache hit on manual ATR holding -> applies close but keeps manual ATR by default
    const manualHolding: HoldingResponse = {
      ...baseHolding,
      atr_source: "manual",
      atr_date: null,
    };
    const preservedManual = applyMarketDataToHoldingForm(
      manualHolding,
      cachedMarket,
    );
    expect(preservedManual.current_price).toBe("119.22");
    expect(preservedManual.atr_14_pct_input).toBe("3.95");
    expect(preservedManual.atr_50_pct_input).toBe("3.68");

    // Explicit market lookup overrides manual ATR
    const overridden = applyMarketDataToHoldingForm(
      manualHolding,
      cachedMarket,
      { overrideManualAtr: true },
    );
    expect(overridden.atr_14_pct_input).toBe("7.8952");
    expect(overridden.atr_50_pct_input).toBe("7.2051");
  });
});
