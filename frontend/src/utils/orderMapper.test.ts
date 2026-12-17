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
      effective_atr_pct: "0.018500",
      grid_step_pct: "0.011100",
      trail_buffer_pct: "0.001900",
      stop_limit_slippage_pct: "0.000925",
      take_profit_pct: "0.009250",
      total_grid_levels: 10,
      remaining_grid_levels: 8,
      max_safe_drop_pct: "0.105623",
    },
    dashboard: {
      total_shares: 36,
      base_shares: 26,
      grid_shares: 10,
      average_cost: "227.79",
      budget: "20000.00",
      realized_profit: "485.60",
      realized_fees: "1.40",
      open_buy_fees: "0.70",
      total_fees_paid: "2.10",
      net_realized_profit: "484.20",
      realized_fee_drag_pct: "0.002883",
      effective_budget: "20483.50",
      base_profit_pool: "145.68",
      invested_capital: "8200.60",
      remaining_cash: "12285.00",
      utilization_pct: "0.400310",
      remaining_coverage_pct: "0.085430",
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
        take_profit_price: null,
        take_profit_trail_pct: null,
        take_profit_reached: null,
        expected_profit: null,
        estimated_sell_fee: null,
        expected_net_profit: null,
        fee_drag_pct: null,
        projected_base_pool: null,
        retain_shares: 0,
        sell_shares: 0,
        reverse_buy: null,
      },
      {
        id: "lot-g1",
        type: "grid",
        price: "225.96",
        shares: 10,
        filled_at: "2026-10-28",
        note: "第 1 層",
        buy_fee: "0.35",
        take_profit_price: "228.05",
        take_profit_trail_pct: "0.001900",
        take_profit_reached: false,
        expected_profit: "18.74",
        estimated_sell_fee: "0.35",
        expected_net_profit: "18.04",
        fee_drag_pct: "0.037353",
        projected_base_pool: "151.30",
        retain_shares: 0,
        sell_shares: 10,
        reverse_buy: {
          buy_trigger_price: "225.52",
          buy_trail_pct: "0.001900",
          buy_max_price: "225.95",
          buy_stop_limit_price: "226.38",
          shares: 10,
        },
      },
    ],
    future_grid: [
      {
        level: 2,
        buy_trigger_price: "223.45",
        buy_trail_pct: "0.001900",
        buy_max_price: "223.87",
        buy_stop_limit_price: "224.30",
        buy_shares: 11,
        estimated_buy_fee: "0.35",
        cumulative_investment: "10660.00",
        take_profit_price: "225.52",
        breached: false,
        reverse_sell: {
          sell_trigger_price: "225.52",
          sell_trail_pct: "0.001900",
          expected_profit: "20.41",
          estimated_sell_fee: "0.35",
          expected_net_profit: "19.71",
          fee_drag_pct: "0.034297",
          projected_base_pool: "151.80",
          retain_shares: 0,
          sell_shares: 11,
        },
      },
      {
        level: 3,
        buy_trigger_price: "220.97",
        buy_trail_pct: "0.001900",
        buy_max_price: "221.39",
        buy_stop_limit_price: "221.81",
        buy_shares: 0,
        estimated_buy_fee: "0.00",
        cumulative_investment: "10660.00",
        take_profit_price: "223.01",
        breached: false,
        reverse_sell: {
          sell_trigger_price: "223.01",
          sell_trail_pct: "0.001900",
          expected_profit: "0.00",
          estimated_sell_fee: "0.00",
          expected_net_profit: "0.00",
          fee_drag_pct: null,
          projected_base_pool: "145.68",
          retain_shares: 0,
          sell_shares: 0,
        },
      },
    ],
    ...overrides,
  };
}

describe("orderMapper utilities", () => {
  it("maps rebalance holding take-profit bracket and future grid bracket, skipping base lot and 0-share levels", () => {
    const res = makeSampleResponse();
    const bundles = buildOrderCandidates(res);

    expect(bundles).toHaveLength(2);

    const tpBundle = bundles[0]!;
    expect(tpBundle.key).toBe("holding-tp-lot-g1");
    expect(tpBundle.drafts).toHaveLength(2);
    expect(tpBundle.drafts[0]).toMatchObject({
      side: "SELL",
      order_type: "TRAIL",
      source_kind: "holding_take_profit",
      source_lot_id: "lot-g1",
      trigger_price: "228.05",
      trail_pct: "0.001900",
      client_ref: "tp-lot-g1",
    });
    expect(tpBundle.drafts[1]).toMatchObject({
      side: "BUY",
      order_type: "STP_LMT",
      source_kind: "reverse_buy",
      source_lot_id: "lot-g1",
      stop_price: "225.95",
      limit_price: "226.38",
      parent_client_ref: "tp-lot-g1",
    });

    const gridBundle = bundles[1]!;
    expect(gridBundle.key).toBe("future-grid-L2");
    expect(gridBundle.drafts).toHaveLength(2);
    expect(gridBundle.drafts[0]).toMatchObject({
      side: "BUY",
      order_type: "STP_LMT",
      source_kind: "future_grid_buy",
      grid_level: 2,
      stop_price: "223.87",
      limit_price: "224.30",
      client_ref: "grid-L2",
    });
    expect(gridBundle.drafts[1]).toMatchObject({
      side: "SELL",
      order_type: "TRAIL",
      source_kind: "reverse_sell",
      grid_level: 2,
      trigger_price: "225.52",
      parent_client_ref: "grid-L2",
    });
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
          take_profit_price: null,
          take_profit_trail_pct: null,
          take_profit_reached: null,
          expected_profit: null,
          estimated_sell_fee: null,
          expected_net_profit: null,
          fee_drag_pct: null,
          projected_base_pool: null,
          retain_shares: 0,
          sell_shares: 0,
          reverse_buy: null,
        },
      ],
      future_grid: [],
    });

    const drafts = collectSelectedDrafts(res, new Set(["initial-base"]), {
      outsideRth: false,
    });
    expect(drafts).toEqual([
      {
        symbol: "AAPL",
        side: "BUY",
        order_type: "LMT",
        source_kind: "initial_base",
        shares: 26,
        limit_price: "228.50",
        outside_rth: false,
        client_ref: "init-base",
        estimated_fee: "0.35",
      },
    ]);
  });

  it("falls back from TRAIL to LMT when trail_pct is zero", () => {
    const base = makeSampleResponse();
    base.future_grid[0]!.reverse_sell.sell_trail_pct = "0.000000";
    const drafts = collectSelectedDrafts(base, new Set(["future-grid-L2"]));
    expect(drafts[1]).toMatchObject({
      side: "SELL",
      order_type: "LMT",
      limit_price: "225.52",
      source_kind: "reverse_sell",
    });
  });

  it("omits reverse_sell child order when 100% of grid shares are retained", () => {
    const base = makeSampleResponse();
    base.future_grid[0]!.reverse_sell.sell_shares = 0;
    base.future_grid[0]!.reverse_sell.retain_shares = 11;
    const drafts = collectSelectedDrafts(base, new Set(["future-grid-L2"]));
    expect(drafts).toHaveLength(1);
    expect(drafts[0]).toMatchObject({
      side: "BUY",
      source_kind: "future_grid_buy",
      shares: 11,
    });
  });
});
