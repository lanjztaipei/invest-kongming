import { describe, expect, it } from "vitest";
import type { CalculatorComputeResponse } from "../types/api";
import { buildOrderCandidates, collectSelectedDrafts } from "./orderMapper";

function makeSampleResponse(
  overrides: Partial<CalculatorComputeResponse> = {},
): CalculatorComputeResponse {
  return {
    symbol: "AAPL",
    mode: "rebalance",
    fee_schedule: {
      preset: "ibkr_tiered",
      per_share: "0.0035",
      rate_pct: "0.000000",
      min_fee: "0.35",
      max_pct: "0.010000",
    },
    params_summary: {
      grid_step_pct: "0.015000",
      trail_buffer_pct: "0.004000",
      stop_limit_slippage_pct: "0.001500",
      max_depth_pct: "0.150000",
      total_grid_levels: 10,
      remaining_grid_levels: 8,
      max_safe_drop_pct: "0.140270",
    },
    dashboard: {
      total_shares: 36,
      base_shares: 26,
      grid_shares: 10,
      average_cost: "227.79",
      budget: "20000.00",
      open_buy_fees: "0.70",
      effective_budget: "19999.30",
      invested_capital: "8200.60",
      remaining_cash: "11798.70",
      utilization_pct: "0.410044",
      remaining_coverage_pct: "0.113909",
      anchor_price: "228.50",
      warnings: [],
    },
    holdings: [
      {
        id: "lot-base",
        type: "base",
        price: "228.50",
        shares: 26,
        filled_at: "2026-10-15",
        note: "初始底倉",
        buy_fee: "0.35",
      },
      {
        id: "lot-g1",
        type: "grid",
        price: "225.07",
        shares: 10,
        filled_at: "2026-10-28",
        note: "第 1 層",
        buy_fee: "0.35",
      },
    ],
    future_grid: [
      {
        level: 2,
        buy_trigger_price: "221.70",
        buy_trail_pct: "0.004000",
        buy_max_price: "222.59",
        buy_stop_limit_price: "222.92",
        buy_shares: 11,
        estimated_buy_fee: "0.35",
        cumulative_investment: "10644.18",
        breached: false,
      },
      {
        level: 3,
        buy_trigger_price: "218.37",
        buy_trail_pct: "0.004000",
        buy_max_price: "219.24",
        buy_stop_limit_price: "219.57",
        buy_shares: 0,
        estimated_buy_fee: "0.00",
        cumulative_investment: "10644.18",
        breached: false,
      },
    ],
    ...overrides,
  };
}

describe("orderMapper utilities", () => {
  it("maps only independent future_grid_buy orders in rebalance mode, skipping existing lots and 0-share levels", () => {
    const res = makeSampleResponse();
    const bundles = buildOrderCandidates(res);

    expect(bundles).toHaveLength(1);
    const gridBundle = bundles[0]!;
    expect(gridBundle.key).toBe("future-grid-L2");
    expect(gridBundle.drafts).toEqual([
      {
        symbol: "AAPL",
        side: "BUY",
        order_type: "STP_LMT",
        source_kind: "future_grid_buy",
        grid_level: 2,
        shares: 11,
        trigger_price: "221.70",
        stop_price: "222.59",
        limit_price: "222.92",
        trail_pct: "0.004000",
        estimated_fee: "0.35",
      },
    ]);
  });

  it("maps initial_base LMT order in new position mode", () => {
    const res = makeSampleResponse({
      mode: "new",
      holdings: [
        {
          id: null,
          type: "base",
          price: "228.50",
          shares: 26,
          filled_at: null,
          note: null,
          buy_fee: "0.35",
        },
      ],
      future_grid: [],
    });

    const drafts = collectSelectedDrafts(res, new Set(["initial-base"]));
    expect(drafts).toEqual([
      {
        symbol: "AAPL",
        side: "BUY",
        order_type: "LMT",
        source_kind: "initial_base",
        shares: 26,
        limit_price: "228.50",
        estimated_fee: "0.35",
      },
    ]);
  });
});
