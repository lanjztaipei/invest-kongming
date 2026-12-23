"""Core buy-only percentage grid strategy unit tests (golden cases & geometric depth)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from app.core.decimal_utils import round_trail_pct
from app.core.errors import ValidationError
from app.core.strategy import HoldingLotInput, StrategyInput, compute_strategy


def test_gc01_new_position_n10() -> None:
    result = compute_strategy(
        StrategyInput(
            symbol="aapl",
            budget=Decimal("10000"),
            initial_price=Decimal("100"),
            base_ratio=Decimal("0.3"),
            grid_step_pct=Decimal("0.015"),
            trail_buffer_pct=Decimal("0.0025"),
            stop_limit_slippage_pct=Decimal("0.00125"),
            max_depth_pct=Decimal("0.15"),
        )
    )

    assert result.symbol == "AAPL"
    assert result.mode == "new"
    assert result.initial_base_shares == 30
    assert result.filled_grid_count == 0
    assert result.capital_growth_rate is not None
    assert abs(result.capital_growth_rate - Decimal("0.1279448730054994")) < Decimal("1e-14")

    params_summary = result.params_summary
    assert params_summary.grid_step_pct == Decimal("0.015000")
    assert params_summary.trail_buffer_pct == Decimal("0.002500")
    assert params_summary.stop_limit_slippage_pct == Decimal("0.001250")
    assert params_summary.max_depth_pct == Decimal("0.150000")
    assert params_summary.total_grid_levels == 10
    assert params_summary.remaining_grid_levels == 10
    assert params_summary.max_safe_drop_pct == Decimal("0.140270")

    dashboard = result.dashboard
    assert dashboard.effective_budget == Decimal("10000.00")
    assert dashboard.invested_capital == Decimal("3000.00")
    assert dashboard.anchor_price == Decimal("100.00")
    assert dashboard.total_shares == 30
    assert dashboard.base_shares == 30
    assert dashboard.grid_shares == 0
    assert dashboard.average_cost == Decimal("100.00")
    assert dashboard.remaining_cash == Decimal("7000.00")
    assert dashboard.utilization_pct == Decimal("0.300000")
    assert dashboard.remaining_coverage_pct == Decimal("0.140270")
    assert dashboard.warnings == ()

    assert len(result.holdings) == 1
    base_lot = result.holdings[0]
    assert base_lot.id is None
    assert base_lot.type == "base"
    assert base_lot.price == Decimal("100.00")
    assert base_lot.shares == 30
    assert base_lot.buy_fee == Decimal("0.00")

    expected_grid = [
        (1, Decimal("98.50"), Decimal("98.75"), Decimal("98.87"), 3, Decimal("3295.87")),
        (2, Decimal("97.02"), Decimal("97.26"), Decimal("97.38"), 5, Decimal("3781.58")),
        (3, Decimal("95.57"), Decimal("95.81"), Decimal("95.93"), 5, Decimal("4260.02")),
        (4, Decimal("94.13"), Decimal("94.37"), Decimal("94.49"), 6, Decimal("4825.51")),
        (5, Decimal("92.72"), Decimal("92.95"), Decimal("93.07"), 7, Decimal("5475.36")),
        (6, Decimal("91.33"), Decimal("91.56"), Decimal("91.67"), 7, Decimal("6115.47")),
        (7, Decimal("89.96"), Decimal("90.18"), Decimal("90.29"), 9, Decimal("6926.12")),
        (8, Decimal("88.61"), Decimal("88.83"), Decimal("88.94"), 10, Decimal("7813.33")),
        (9, Decimal("87.28"), Decimal("87.50"), Decimal("87.61"), 12, Decimal("8862.00")),
        (10, Decimal("85.97"), Decimal("86.18"), Decimal("86.29"), 13, Decimal("9981.01")),
    ]
    assert len(result.future_grid) == len(expected_grid)
    for grid_level, expected in zip(result.future_grid, expected_grid, strict=True):
        level, buy_trigger, buy_max, buy_stop_limit, buy_shares, cumulative_investment = expected
        assert grid_level.level == level
        assert grid_level.buy_trigger_price == buy_trigger
        assert grid_level.buy_trail_pct == Decimal("0.002500")
        assert grid_level.buy_max_price == buy_max
        assert grid_level.buy_stop_limit_price == buy_stop_limit
        assert grid_level.buy_shares == buy_shares
        assert grid_level.cumulative_investment == cumulative_investment
        assert grid_level.breached is None


def test_geometric_log_floor_total_grid_levels() -> None:
    # 1. Standard case: grid_step_pct=2%, max_depth_pct=20%
    # ln(0.80)/ln(0.98) = 11.045... -> 11 levels, safe drop = 1 - 0.98^11 = 0.199269 <= 0.20
    res_std = compute_strategy(
        StrategyInput(
            symbol="AAPL",
            budget=Decimal("10000"),
            initial_price=Decimal("100"),
            grid_step_pct=Decimal("0.02"),
            trail_buffer_pct=Decimal("0.005"),
            stop_limit_slippage_pct=Decimal("0.002"),
            max_depth_pct=Decimal("0.20"),
        )
    )
    assert res_std.params_summary.total_grid_levels == 11
    assert res_std.params_summary.max_safe_drop_pct == Decimal("0.199269")
    assert res_std.params_summary.max_safe_drop_pct <= Decimal("0.200000")

    # 2. Exact boundary: 1 - 0.90^2 = 0.19 -> exactly 2 levels (no off-by-one)
    res_exact = compute_strategy(
        StrategyInput(
            symbol="AAPL",
            budget=Decimal("10000"),
            initial_price=Decimal("100"),
            grid_step_pct=Decimal("0.10"),
            trail_buffer_pct=Decimal("0.005"),
            stop_limit_slippage_pct=Decimal("0.002"),
            max_depth_pct=Decimal("0.19"),
        )
    )
    assert res_exact.params_summary.total_grid_levels == 2
    assert res_exact.params_summary.max_safe_drop_pct == Decimal("0.190000")

    # 3. max_depth_pct < grid_step_pct -> floors to 0, clamped to min 1 level
    res_min = compute_strategy(
        StrategyInput(
            symbol="AAPL",
            budget=Decimal("10000"),
            initial_price=Decimal("100"),
            grid_step_pct=Decimal("0.05"),
            trail_buffer_pct=Decimal("0.005"),
            stop_limit_slippage_pct=Decimal("0.002"),
            max_depth_pct=Decimal("0.02"),
        )
    )
    assert res_min.params_summary.total_grid_levels == 1
    assert res_min.params_summary.max_safe_drop_pct == Decimal("0.050000")


def test_gc02_two_level_grid() -> None:
    result = compute_strategy(
        StrategyInput(
            symbol="MSFT",
            budget=Decimal("10000"),
            initial_price=Decimal("100"),
            base_ratio=Decimal("0.3"),
            grid_step_pct=Decimal("0.03"),
            trail_buffer_pct=Decimal("0.004"),
            stop_limit_slippage_pct=Decimal("0.002"),
            max_depth_pct=Decimal("0.06"),
        )
    )

    assert result.mode == "new"
    assert result.initial_base_shares == 30
    assert result.capital_growth_rate is not None
    assert abs(result.capital_growth_rate - Decimal("0.8257418583505537")) < Decimal("1e-14")

    params_summary = result.params_summary
    assert params_summary.grid_step_pct == Decimal("0.030000")
    assert params_summary.trail_buffer_pct == Decimal("0.004000")
    assert params_summary.total_grid_levels == 2
    assert params_summary.remaining_grid_levels == 2
    assert params_summary.max_safe_drop_pct == Decimal("0.059100")

    expected_grid = [
        (1, Decimal("97.00"), Decimal("97.39"), 25, Decimal("5429.85")),
        (2, Decimal("94.09"), Decimal("94.47"), 48, Decimal("9955.20")),
    ]
    assert len(result.future_grid) == 2
    for grid_level, expected in zip(result.future_grid, expected_grid, strict=True):
        level, buy_trigger, buy_max, buy_shares, cumulative_investment = expected
        assert grid_level.level == level
        assert grid_level.buy_trigger_price == buy_trigger
        assert grid_level.buy_max_price == buy_max
        assert grid_level.buy_shares == buy_shares
        assert grid_level.cumulative_investment == cumulative_investment


def test_gc03_high_price_initial_base_shares_rollover() -> None:
    result = compute_strategy(
        StrategyInput(
            symbol="NVDA",
            budget=Decimal("1000"),
            initial_price=Decimal("500"),
            base_ratio=Decimal("0.9"),
            grid_step_pct=Decimal("0.03"),
            trail_buffer_pct=Decimal("0.004"),
            stop_limit_slippage_pct=Decimal("0.002"),
            max_depth_pct=Decimal("0.06"),
        )
    )

    assert result.mode == "new"
    assert result.initial_base_shares == 1
    assert result.dashboard.invested_capital == Decimal("500.00")
    assert result.dashboard.remaining_cash == Decimal("500.00")

    expected_grid = [
        (1, Decimal("485.00"), Decimal("486.94"), 0, Decimal("500.00")),
        (2, Decimal("470.45"), Decimal("472.33"), 1, Decimal("971.39")),
    ]
    assert len(result.future_grid) == 2
    for grid_level, expected in zip(result.future_grid, expected_grid, strict=True):
        level, buy_trigger, buy_max, buy_shares, cumulative_investment = expected
        assert grid_level.level == level
        assert grid_level.buy_trigger_price == buy_trigger
        assert grid_level.buy_max_price == buy_max
        assert grid_level.buy_shares == buy_shares
        assert grid_level.cumulative_investment == cumulative_investment


def test_gc04_rebalance_fixed_anchor_buy_only() -> None:
    result = compute_strategy(
        StrategyInput(
            symbol="AAPL",
            budget=Decimal("10000"),
            initial_price=Decimal("100"),
            base_ratio=Decimal("0.3"),
            grid_step_pct=Decimal("0.03"),
            trail_buffer_pct=Decimal("0.004"),
            stop_limit_slippage_pct=Decimal("0.002"),
            max_depth_pct=Decimal("0.06"),
            holdings=(
                HoldingLotInput(id="lot-1", type="base", price=Decimal("100"), shares=30),
                HoldingLotInput(id="lot-2", type="grid", price=Decimal("96.5"), shares=25),
            ),
            current_price=Decimal("93.60"),
        )
    )

    assert result.mode == "rebalance"
    assert result.initial_base_shares is None
    assert result.filled_grid_count == 1
    assert result.params_summary.total_grid_levels == 2
    assert result.params_summary.remaining_grid_levels == 1

    dashboard = result.dashboard
    assert dashboard.invested_capital == Decimal("5412.50")
    assert dashboard.anchor_price == Decimal("100.00")
    assert dashboard.total_shares == 55
    assert dashboard.base_shares == 30
    assert dashboard.grid_shares == 25
    assert dashboard.average_cost == Decimal("98.41")
    assert dashboard.remaining_cash == Decimal("4587.50")
    assert dashboard.utilization_pct == Decimal("0.541250")
    assert dashboard.remaining_coverage_pct == Decimal("0.030000")
    assert dashboard.warnings == ()

    assert len(result.holdings) == 2
    assert result.holdings[0].id == "lot-1"
    assert result.holdings[1].id == "lot-2"

    assert len(result.future_grid) == 1
    level_2 = result.future_grid[0]
    assert level_2.level == 2
    assert level_2.buy_trigger_price == Decimal("94.09")
    assert level_2.buy_max_price == Decimal("94.47")
    assert level_2.buy_stop_limit_price == Decimal("94.66")
    assert level_2.buy_shares == 48
    assert level_2.cumulative_investment == Decimal("9937.85")
    assert level_2.breached is True


def test_gc05a_no_position() -> None:
    result = compute_strategy(
        StrategyInput(
            symbol="NVDA",
            budget=Decimal("100"),
            initial_price=Decimal("500"),
            base_ratio=Decimal("0.3"),
            grid_step_pct=Decimal("0.015"),
            trail_buffer_pct=Decimal("0.0025"),
            stop_limit_slippage_pct=Decimal("0.00125"),
            max_depth_pct=Decimal("0.15"),
        )
    )
    assert result.mode == "new"
    assert result.initial_base_shares == 0
    assert result.capital_growth_rate is None
    assert result.holdings == ()
    assert result.future_grid == ()
    dashboard = result.dashboard
    assert dashboard.invested_capital == Decimal("0.00")
    assert dashboard.anchor_price is None
    assert dashboard.total_shares == 0
    assert dashboard.average_cost is None
    assert dashboard.remaining_cash == Decimal("100.00")
    assert dashboard.utilization_pct == Decimal("0.000000")
    assert [warning.code for warning in dashboard.warnings] == ["NO_POSITION"]


def test_gc05b_budget_exhausted() -> None:
    result = compute_strategy(
        StrategyInput(
            symbol="AAPL",
            budget=Decimal("10000"),
            initial_price=Decimal("100"),
            base_ratio=Decimal("0.3"),
            grid_step_pct=Decimal("0.03"),
            trail_buffer_pct=Decimal("0.004"),
            stop_limit_slippage_pct=Decimal("0.002"),
            max_depth_pct=Decimal("0.06"),
            holdings=(HoldingLotInput(id="lot-1", type="base", price=Decimal("100"), shares=100),),
        )
    )
    assert result.mode == "rebalance"
    assert result.capital_growth_rate is None
    assert result.future_grid == ()
    dashboard = result.dashboard
    assert dashboard.invested_capital == Decimal("10000.00")
    assert dashboard.remaining_cash == Decimal("0.00")
    assert dashboard.utilization_pct == Decimal("1.000000")
    assert [warning.code for warning in dashboard.warnings] == ["BUDGET_EXHAUSTED"]


def test_gc05c_grid_full() -> None:
    result = compute_strategy(
        StrategyInput(
            symbol="AAPL",
            budget=Decimal("10000"),
            initial_price=Decimal("100"),
            base_ratio=Decimal("0.3"),
            grid_step_pct=Decimal("0.03"),
            trail_buffer_pct=Decimal("0.004"),
            stop_limit_slippage_pct=Decimal("0.002"),
            max_depth_pct=Decimal("0.06"),
            holdings=(
                HoldingLotInput(id="lot-1", type="base", price=Decimal("100"), shares=30),
                HoldingLotInput(id="lot-2", type="grid", price=Decimal("97"), shares=25),
                HoldingLotInput(id="lot-3", type="grid", price=Decimal("94.09"), shares=48),
            ),
        )
    )
    assert result.filled_grid_count == 2
    assert result.params_summary.remaining_grid_levels == 0
    assert result.future_grid == ()
    assert result.dashboard.remaining_coverage_pct == Decimal("0.000000")
    assert [warning.code for warning in result.dashboard.warnings] == ["GRID_FULL"]


def test_gc05g_budget_exhausted_and_grid_full() -> None:
    result = compute_strategy(
        StrategyInput(
            symbol="AAPL",
            budget=Decimal("10000"),
            initial_price=Decimal("100"),
            base_ratio=Decimal("0.3"),
            grid_step_pct=Decimal("0.03"),
            trail_buffer_pct=Decimal("0.004"),
            stop_limit_slippage_pct=Decimal("0.002"),
            max_depth_pct=Decimal("0.06"),
            holdings=(
                HoldingLotInput(id="lot-1", type="base", price=Decimal("100"), shares=30),
                HoldingLotInput(id="lot-2", type="grid", price=Decimal("97"), shares=25),
                HoldingLotInput(id="lot-3", type="grid", price=Decimal("94.09"), shares=60),
            ),
        )
    )
    assert result.future_grid == ()
    assert [warning.code for warning in result.dashboard.warnings] == [
        "BUDGET_EXHAUSTED",
        "GRID_FULL",
    ]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"symbol": "INVALID SYMBOL!"},
        {"symbol": "TOOLONGSYMBOL1"},
        {"budget": Decimal("0")},
        {"initial_price": Decimal("-1")},
        {"base_ratio": Decimal("0")},
        {"base_ratio": Decimal("1.01")},
        {"grid_step_pct": Decimal("0")},
        {"grid_step_pct": Decimal("1")},
        {"trail_buffer_pct": Decimal("-0.01")},
        {"trail_buffer_pct": Decimal("1")},
        {"stop_limit_slippage_pct": Decimal("-0.01")},
        {"stop_limit_slippage_pct": Decimal("1")},
        {"max_depth_pct": Decimal("0")},
        {"max_depth_pct": Decimal("1")},
        {"grid_step_pct": Decimal("0.005"), "max_depth_pct": Decimal("0.50")},  # > 100 levels
        {"current_price": Decimal("0")},
        {
            "holdings": (
                HoldingLotInput(type="base", price=Decimal("100"), shares=10),
                HoldingLotInput(type="base", price=Decimal("95"), shares=5),
            )
        },
        {"holdings": (HoldingLotInput(type="grid", price=Decimal("100"), shares=0),)},
    ],
)
def test_strategy_validation_rejects_invalid_inputs(kwargs: dict[str, Any]) -> None:
    base_params: dict[str, Any] = {
        "symbol": "AAPL",
        "budget": Decimal("10000"),
        "initial_price": Decimal("100"),
        "base_ratio": Decimal("0.3"),
        "grid_step_pct": Decimal("0.02"),
        "trail_buffer_pct": Decimal("0.005"),
        "stop_limit_slippage_pct": Decimal("0.002"),
        "max_depth_pct": Decimal("0.20"),
    }
    base_params.update(kwargs)
    with pytest.raises(ValidationError):
        compute_strategy(StrategyInput(**base_params))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (Decimal("0.002567"), Decimal("0.0026")),
        (Decimal("0.002549"), Decimal("0.0025")),
        (Decimal("0.00255"), Decimal("0.0026")),
        (Decimal("0.00245"), Decimal("0.0024")),
        (Decimal("0.00004"), Decimal("0.0000")),
        (Decimal("0"), Decimal("0.0000")),
    ],
)
def test_round_trail_pct_bankers_rounding(raw: Decimal, expected: Decimal) -> None:
    assert round_trail_pct(raw) == expected


def test_trail_buffer_rounded_before_downstream_calculations() -> None:
    # trail_buffer_pct = 0.00255 -> banker's rounding to 0.0026 (0.26%)
    result = compute_strategy(
        StrategyInput(
            symbol="AAPL",
            budget=Decimal("100000"),
            initial_price=Decimal("1000"),
            base_ratio=Decimal("0.3"),
            grid_step_pct=Decimal("0.03"),
            trail_buffer_pct=Decimal("0.00255"),
            stop_limit_slippage_pct=Decimal("0.001275"),
            max_depth_pct=Decimal("0.06"),
            holdings=(
                HoldingLotInput(id="lot-1", type="base", price=Decimal("1000"), shares=30),
                HoldingLotInput(id="lot-2", type="grid", price=Decimal("970"), shares=25),
            ),
        )
    )

    assert result.params_summary.trail_buffer_pct == Decimal("0.002600")
    assert len(result.future_grid) == 1
    level_2 = result.future_grid[0]
    assert level_2.level == 2
    assert level_2.buy_trigger_price == Decimal("940.90")
    assert level_2.buy_trail_pct == Decimal("0.002600")
    assert level_2.buy_max_price == Decimal("943.35")
    assert level_2.buy_shares == 48
    assert level_2.cumulative_investment == Decimal("99471.91")


def test_trail_buffer_rounded_affects_buy_shares_denominator() -> None:
    result = compute_strategy(
        StrategyInput(
            symbol="AAPL",
            budget=Decimal("2043.32"),
            initial_price=Decimal("100"),
            base_ratio=Decimal("0.3"),
            grid_step_pct=Decimal("0.03"),
            trail_buffer_pct=Decimal("0.00255"),
            stop_limit_slippage_pct=Decimal("0.001"),
            max_depth_pct=Decimal("0.06"),
            holdings=(
                HoldingLotInput(id="lot-1", type="base", price=Decimal("100"), shares=10),
                HoldingLotInput(id="lot-2", type="grid", price=Decimal("100"), shares=1),
            ),
        )
    )

    assert result.params_summary.trail_buffer_pct == Decimal("0.002600")
    assert len(result.future_grid) == 1
    assert result.future_grid[0].level == 2
    assert result.future_grid[0].buy_trigger_price == Decimal("94.09")
    assert result.future_grid[0].buy_shares == 9
