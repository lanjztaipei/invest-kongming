"""Tests for Phase 1 fee estimation, Scheme A cashflow, fee drag, and calculator API."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from app.core.errors import ValidationError
from app.core.fees import (
    FeeSchedule,
    compute_fee_drag_pct,
    estimate_order_fee,
    is_high_fee_drag,
    resolve_fee_schedule,
    validate_fee_amount,
    validate_fee_schedule,
)
from app.core.strategy import (
    HoldingLotInput,
    StrategyInput,
    compute_initial_base_shares,
    compute_settlement,
    compute_strategy,
)


def test_fee_presets_and_ibkr_cap_rule() -> None:
    zero = resolve_fee_schedule(preset="zero")
    assert zero.is_zero
    assert estimate_order_fee(shares=100, price=Decimal("200"), schedule=zero) == Decimal("0.00")

    tiered = resolve_fee_schedule(preset="ibkr_tiered")
    # Small order hits $0.35 minimum
    assert estimate_order_fee(shares=10, price=Decimal("100"), schedule=tiered) == Decimal("0.35")
    # Large share count exceeds minimum: 500 * 0.0035 = 1.75
    assert estimate_order_fee(shares=500, price=Decimal("100"), schedule=tiered) == Decimal("1.75")
    # Penny notional: 1% cap overrides $0.35 min (10 * $2 = $20 -> 1% = $0.20)
    assert estimate_order_fee(shares=10, price=Decimal("2"), schedule=tiered) == Decimal("0.20")

    fixed = resolve_fee_schedule(preset="ibkr_fixed")
    assert estimate_order_fee(shares=50, price=Decimal("100"), schedule=fixed) == Decimal("1.00")
    assert estimate_order_fee(shares=300, price=Decimal("100"), schedule=fixed) == Decimal("1.50")
    # 1% cap overrides $1.00 min (5 * $10 = $50 -> 1% = $0.50)
    assert estimate_order_fee(shares=5, price=Decimal("10"), schedule=fixed) == Decimal("0.50")

    pct = resolve_fee_schedule(preset="percentage")
    # Default 0.15%, min $15.00
    assert estimate_order_fee(shares=10, price=Decimal("200"), schedule=pct) == Decimal("15.00")
    # Notional $20,000 * 0.0015 = $30.00 > $15 min
    assert estimate_order_fee(shares=100, price=Decimal("200"), schedule=pct) == Decimal("30.00")

    # Custom combined per_share + rate_pct + explicit max_pct=None
    custom = resolve_fee_schedule(
        preset="custom",
        per_share=Decimal("0.01"),
        rate_pct=Decimal("0.001"),
        min_fee=Decimal("2.00"),
        max_pct=None,
    )
    # 100 * 0.01 + 100 * 100 * 0.001 = 1 + 10 = 11.00
    assert estimate_order_fee(shares=100, price=Decimal("100"), schedule=custom) == Decimal("11.00")
    assert estimate_order_fee(shares=0, price=Decimal("100"), schedule=custom) == Decimal("0.00")


def test_fee_validation_guards() -> None:
    with pytest.raises(ValidationError):
        resolve_fee_schedule(preset="unknown")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        resolve_fee_schedule(preset="zero", min_fee=Decimal("1.00"))
    with pytest.raises(ValidationError):
        validate_fee_schedule(FeeSchedule(preset="custom", per_share=Decimal("-0.01")))
    with pytest.raises(ValidationError):
        validate_fee_schedule(FeeSchedule(preset="custom", rate_pct=Decimal("1.0")))
    with pytest.raises(ValidationError):
        validate_fee_schedule(FeeSchedule(preset="custom", min_fee=Decimal("-1")))
    with pytest.raises(ValidationError):
        validate_fee_schedule(FeeSchedule(preset="custom", max_pct=Decimal("0")))
    with pytest.raises(ValidationError):
        validate_fee_schedule(FeeSchedule(preset="custom", max_pct=Decimal("1.5")))
    with pytest.raises(ValidationError):
        validate_fee_schedule(FeeSchedule(preset="custom", min_fee=Decimal("NaN")))
    with pytest.raises(ValidationError):
        validate_fee_amount(Decimal("-0.01"), "buy_fee")
    with pytest.raises(ValidationError):
        estimate_order_fee(shares=-1, price=Decimal("100"), schedule=FeeSchedule())
    with pytest.raises(ValidationError):
        estimate_order_fee(shares=True, price=Decimal("100"), schedule=FeeSchedule())


def test_fee_drag_helpers() -> None:
    assert compute_fee_drag_pct(
        total_fee=Decimal("2.00"), gross_profit=Decimal("20.00")
    ) == Decimal("0.100000")
    assert compute_fee_drag_pct(total_fee=Decimal("2.00"), gross_profit=Decimal("0.00")) is None
    assert compute_fee_drag_pct(total_fee=Decimal("2.00"), gross_profit=Decimal("-5.00")) is None

    assert not is_high_fee_drag(total_fee=Decimal("0.00"), gross_profit=Decimal("0.00"))
    assert not is_high_fee_drag(total_fee=Decimal("15.00"), gross_profit=Decimal("100.00"))
    assert is_high_fee_drag(total_fee=Decimal("15.01"), gross_profit=Decimal("100.00"))
    assert is_high_fee_drag(total_fee=Decimal("1.00"), gross_profit=Decimal("0.00"))
    assert is_high_fee_drag(total_fee=Decimal("1.00"), gross_profit=Decimal("-2.00"))


def test_scheme_a_new_mode_cashflow_and_future_grid_budget_cap() -> None:
    fixed = resolve_fee_schedule(preset="ibkr_fixed")
    result = compute_strategy(
        StrategyInput(
            symbol="AAPL",
            budget=Decimal("10000"),
            initial_price=Decimal("100"),
            base_ratio=Decimal("0.30"),
            grid_step_atr_mult=Decimal("0.6"),
            trail_buffer_atr_mult=Decimal("0.1"),
            take_profit_atr_mult=Decimal("0.5"),
            max_depth_atr_mult=Decimal("6"),
            atr_14_pct=Decimal("0.025"),
            atr_50_pct=Decimal("0.02"),
            fee_schedule=fixed,
        )
    )

    dash = result.dashboard
    # 30 base shares @ $100 = $3,000, buy_fee = $1.00
    assert result.initial_base_shares == 30
    assert result.holdings[0].buy_fee == Decimal("1.00")
    assert dash.open_buy_fees == Decimal("1.00")
    assert dash.realized_fees == Decimal("0.00")
    assert dash.total_fees_paid == Decimal("1.00")
    assert dash.effective_budget == Decimal("9999.00")
    assert dash.invested_capital == Decimal("3000.00")
    assert dash.remaining_cash == Decimal("6999.00")
    assert dash.net_realized_profit == Decimal("0.00")
    assert dash.realized_fee_drag_pct is None

    # Every future grid level includes buy fee and final cumulative_investment <= effective_budget
    assert len(result.future_grid) == 10
    for level in result.future_grid:
        assert level.buy_shares > 0
        assert level.estimated_buy_fee == Decimal("1.00")
        assert level.reverse_sell.estimated_sell_fee == Decimal("1.00")
        assert (
            level.reverse_sell.expected_net_profit
            == level.reverse_sell.expected_profit
            - level.estimated_buy_fee
            - level.reverse_sell.estimated_sell_fee
        )
        assert level.reverse_sell.fee_drag_pct is not None
    assert result.future_grid[-1].cumulative_investment <= dash.effective_budget

    # Level 1 has small shares (~3 shares, gross profit ~$3.32) with $2.00 round-trip fee -> >15% drag!
    # HIGH_FEE_DRAG is advisory, so future_grid is still produced!
    warning_codes = [w.code for w in dash.warnings]
    assert "HIGH_FEE_DRAG" in warning_codes


def test_scheme_a_rebalance_cashflow_and_high_fee_drag_and_full_retain() -> None:
    tiered = resolve_fee_schedule(preset="ibkr_tiered")
    result = compute_strategy(
        StrategyInput(
            symbol="NVDA",
            budget=Decimal("10000"),
            initial_price=Decimal("100"),
            base_ratio=Decimal("0.30"),
            grid_step_atr_mult=Decimal("0.6"),
            trail_buffer_atr_mult=Decimal("0.1"),
            take_profit_atr_mult=Decimal("1.0"),
            max_depth_atr_mult=Decimal("1.8"),
            atr_14_pct=Decimal("0.05"),
            atr_50_pct=Decimal("0.05"),
            realized_profit=Decimal("200.00"),
            realized_fees=Decimal("10.00"),
            base_profit_pool=Decimal("500.00"),  # enough to retain all 2 shares of grid lot
            fee_schedule=tiered,
            holdings=(
                HoldingLotInput(
                    id="b1",
                    type="base",
                    price=Decimal("100"),
                    shares=30,
                    buy_fee=Decimal("0.35"),
                ),
                HoldingLotInput(
                    id="g1",
                    type="grid",
                    price=Decimal("95"),
                    shares=2,
                    buy_fee=Decimal("0.35"),
                ),
            ),
        )
    )

    dash = result.dashboard
    assert dash.realized_fees == Decimal("10.00")
    assert dash.open_buy_fees == Decimal("0.70")
    assert dash.total_fees_paid == Decimal("10.70")
    assert dash.net_realized_profit == Decimal("190.00")
    assert dash.realized_fee_drag_pct == Decimal("0.050000")
    # effective_budget = 10000 + 200 - 10.70 = 10189.30
    assert dash.effective_budget == Decimal("10189.30")
    assert dash.invested_capital == Decimal("3190.00")
    assert dash.remaining_cash == Decimal("6999.30")

    grid_lot = result.holdings[1]
    # All 2 shares retained -> sell_shares == 0 -> estimated_sell_fee == 0.00!
    assert grid_lot.retain_shares == 2
    assert grid_lot.sell_shares == 0
    assert grid_lot.estimated_sell_fee == Decimal("0.00")
    assert grid_lot.buy_fee == Decimal("0.35")
    assert grid_lot.expected_profit is not None
    assert grid_lot.expected_net_profit == grid_lot.expected_profit - Decimal("0.35")


def test_scheme_a_fees_exceeding_budget_triggers_exhausted_without_zero_division() -> None:
    result = compute_strategy(
        StrategyInput(
            symbol="AAPL",
            budget=Decimal("100"),
            initial_price=Decimal("50"),
            atr_14_pct=Decimal("0.02"),
            atr_50_pct=Decimal("0.02"),
            realized_profit=Decimal("0"),
            realized_fees=Decimal("120"),
            holdings=(),
        )
    )
    assert result.initial_base_shares == 0
    assert result.dashboard.effective_budget == Decimal("-20.00")
    assert result.dashboard.utilization_pct == Decimal("0.000000")
    codes = [w.code for w in result.dashboard.warnings]
    assert codes == ["NO_POSITION", "BUDGET_EXHAUSTED"]
    assert result.future_grid == ()


def test_compute_initial_base_shares_respects_buy_fee() -> None:
    # Budget $100, base_ratio 1.0, initial_price $50 -> raw 2 shares ($100),
    # but with $1.00 IBKR Fixed fee, 2 shares + $1 = $101 > $100, so drops to 1 share!
    fixed = resolve_fee_schedule(preset="ibkr_fixed")
    shares = compute_initial_base_shares(
        budget=Decimal("100"),
        realized_profit=Decimal("0"),
        base_ratio=Decimal("1"),
        initial_price=Decimal("50"),
        fee_schedule=fixed,
    )
    assert shares == 1


def test_settlement_scheme_a_exact_cash_conservation_and_net_pool() -> None:
    # Scenario: budget $10,000
    # Base: 15 @ $200 ($3,000), buy_fee $1.00
    # Grid L1: 10 @ $190 ($1,900), buy_fee $1.00
    # Cash before settle = 10000 - 3000 - 1 - 1900 - 1 = $5,098
    # Settle L1 @ $200 with base_profit_pool = $180, exit_fee = $1.00
    calc = compute_settlement(
        lot_type="grid",
        lot_price=Decimal("190.00"),
        lot_shares=10,
        exit_price=Decimal("200.00"),
        retain_shares=None,
        base_ratio=Decimal("0.30"),
        realized_profit=Decimal("0.00"),
        realized_fees=Decimal("0.00"),
        base_profit_pool=Decimal("180.00"),
        existing_base_shares=15,
        existing_base_price=Decimal("200.00"),
        buy_fee=Decimal("1.00"),
        exit_fee=Decimal("1.00"),
    )
    # Gross gain = 10 * 10 = $100, total_fee = $2, net_gain = $98
    # Available base pool = 180 + 98 * 0.30 = 209.40 -> retain 1 share ($200), remaining pool = $9.40
    assert calc.gross_gain == Decimal("100.00")
    assert calc.realized_gain == Decimal("100.00")
    assert calc.buy_fee == Decimal("1.00")
    assert calc.sell_fee == Decimal("1.00")
    assert calc.total_fee == Decimal("2.00")
    assert calc.net_gain == Decimal("98.00")
    assert calc.fee_drag_pct == Decimal("0.020000")
    assert calc.retain_shares == 1
    assert calc.sell_shares == 9
    assert calc.new_realized_profit == Decimal("100.00")
    assert calc.new_realized_fees == Decimal("2.00")
    assert calc.new_base_profit_pool == Decimal("9.40")
    assert calc.new_base_shares == 16
    assert calc.new_base_price == Decimal("200.00")

    # Verify Scheme A post-settlement cash conservation to the exact penny!
    # Real broker cash: 5098 + (9 * 200 - 1) = $6,897.00
    post_strategy = compute_strategy(
        StrategyInput(
            symbol="AAPL",
            budget=Decimal("10000.00"),
            initial_price=Decimal("200.00"),
            atr_14_pct=Decimal("0.02"),
            atr_50_pct=Decimal("0.02"),
            realized_profit=calc.new_realized_profit,
            realized_fees=calc.new_realized_fees,
            base_profit_pool=calc.new_base_profit_pool,
            holdings=(
                HoldingLotInput(
                    id="b1",
                    type="base",
                    price=calc.new_base_price,
                    shares=calc.new_base_shares,
                    buy_fee=Decimal("1.00"),  # retained share incurred no new buy order
                ),
            ),
        )
    )
    assert post_strategy.dashboard.total_fees_paid == Decimal("3.00")
    assert post_strategy.dashboard.effective_budget == Decimal("10097.00")
    assert post_strategy.dashboard.invested_capital == Decimal("3200.00")
    assert post_strategy.dashboard.remaining_cash == Decimal("6897.00")


def test_settlement_when_fees_exceed_gross_gain_preserves_base_pool() -> None:
    calc = compute_settlement(
        lot_type="grid",
        lot_price=Decimal("100.00"),
        lot_shares=2,
        exit_price=Decimal("102.00"),  # gross gain $4.00
        retain_shares=None,
        base_ratio=Decimal("0.30"),
        realized_profit=Decimal("50.00"),
        realized_fees=Decimal("2.00"),
        base_profit_pool=Decimal("25.00"),
        existing_base_shares=10,
        existing_base_price=Decimal("100.00"),
        buy_fee=Decimal("15.00"),
        exit_fee=Decimal("15.00"),  # total fee $30.00 -> net loss -$26.00
    )
    assert calc.gross_gain == Decimal("4.00")
    assert calc.total_fee == Decimal("30.00")
    assert calc.net_gain == Decimal("-26.00")
    assert calc.fee_drag_pct == Decimal("7.500000")
    # Existing pool $25.00 is NOT reduced below $25.00 by a fee loss
    assert calc.new_base_profit_pool == Decimal("25.00")
    assert calc.new_realized_profit == Decimal("54.00")
    assert calc.new_realized_fees == Decimal("32.00")


def test_calculator_api_fee_presets_and_validation(make_client: Any) -> None:
    client = make_client()

    # 1. IBKR Fixed preset (omit fee_max_pct -> retains 1% cap)
    resp = client.post(
        "/api/v1/calculator/compute",
        json={
            "symbol": "AAPL",
            "budget": "20000",
            "initial_price": "200",
            "base_ratio": "0.3",
            "grid_step_atr_mult": "0.6",
            "trail_buffer_atr_mult": "0.15",
            "take_profit_atr_mult": "0.5",
            "max_depth_atr_mult": "3",
            "atr_14_pct": "0.025",
            "atr_50_pct": "0.025",
            "realized_profit": "100.00",
            "realized_fees": "4.00",
            "fee_preset": "ibkr_fixed",
            "holdings": [
                {"id": "b1", "type": "base", "price": "200", "shares": 30, "buy_fee": "1.00"},
                {"id": "g1", "type": "grid", "price": "197", "shares": 15, "buy_fee": "1.00"},
            ],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["fee_schedule"] == {
        "preset": "ibkr_fixed",
        "per_share": "0.005",
        "rate_pct": "0.000000",
        "min_fee": "1.00",
        "max_pct": "0.010000",
    }
    assert body["dashboard"]["realized_fees"] == "4.00"
    assert body["dashboard"]["open_buy_fees"] == "2.00"
    assert body["dashboard"]["total_fees_paid"] == "6.00"
    assert body["dashboard"]["net_realized_profit"] == "96.00"
    assert body["dashboard"]["realized_fee_drag_pct"] == "0.040000"
    assert body["dashboard"]["effective_budget"] == "20094.00"
    assert body["holdings"][1]["buy_fee"] == "1.00"
    assert body["holdings"][1]["estimated_sell_fee"] == "1.00"
    assert body["holdings"][1]["fee_drag_pct"] is not None
    assert body["future_grid"][0]["estimated_buy_fee"] == "1.00"

    # 2. Percentage preset with explicit fee_max_pct=None & custom overrides -> HIGH_FEE_DRAG
    resp_pct = client.post(
        "/api/v1/calculator/compute",
        json={
            "symbol": "AAPL",
            "budget": "10000",
            "initial_price": "100",
            "atr_14_pct": "0.02",
            "atr_50_pct": "0.02",
            "fee_preset": "percentage",
            "fee_rate_pct": "0.002",
            "fee_min": "15.00",
            "fee_max_pct": None,
        },
    )
    assert resp_pct.status_code == 200
    pct_body = resp_pct.json()
    assert pct_body["fee_schedule"]["max_pct"] is None
    assert pct_body["fee_schedule"]["rate_pct"] == "0.002000"
    assert pct_body["fee_schedule"]["min_fee"] == "15.00"
    assert any(w["code"] == "HIGH_FEE_DRAG" for w in pct_body["dashboard"]["warnings"])

    # 3. Invalid negative realized_fees returns 422
    resp_bad = client.post(
        "/api/v1/calculator/compute",
        json={
            "symbol": "AAPL",
            "budget": "10000",
            "initial_price": "100",
            "atr_14_pct": "0.02",
            "atr_50_pct": "0.02",
            "realized_fees": "-1.00",
        },
    )
    assert resp_bad.status_code == 422
    assert resp_bad.json()["code"] == "VALIDATION_ERROR"
