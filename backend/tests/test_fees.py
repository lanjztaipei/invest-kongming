"""Tests for buy-side fee estimation, cashflow, holdings fee schedule, and order fee tracking."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from app.core.errors import ValidationError
from app.core.fees import (
    FeeSchedule,
    estimate_order_fee,
    resolve_fee_schedule,
    validate_fee_amount,
    validate_fee_schedule,
)
from app.core.strategy import (
    HoldingLotInput,
    StrategyInput,
    compute_initial_base_shares,
    compute_strategy,
)
from tests.conftest import ClientFactory


def test_fee_presets_and_ibkr_cap_rule() -> None:
    zero = resolve_fee_schedule(preset="zero")
    assert zero.is_zero
    assert estimate_order_fee(shares=100, price=Decimal("200"), schedule=zero) == Decimal("0.00")

    tiered = resolve_fee_schedule(preset="ibkr_tiered")
    assert estimate_order_fee(shares=10, price=Decimal("100"), schedule=tiered) == Decimal("0.35")
    assert estimate_order_fee(shares=500, price=Decimal("100"), schedule=tiered) == Decimal("1.75")
    assert estimate_order_fee(shares=10, price=Decimal("2"), schedule=tiered) == Decimal("0.20")

    fixed = resolve_fee_schedule(preset="ibkr_fixed")
    assert estimate_order_fee(shares=50, price=Decimal("100"), schedule=fixed) == Decimal("1.00")
    assert estimate_order_fee(shares=300, price=Decimal("100"), schedule=fixed) == Decimal("1.50")
    assert estimate_order_fee(shares=5, price=Decimal("10"), schedule=fixed) == Decimal("0.50")

    pct = resolve_fee_schedule(preset="percentage")
    assert estimate_order_fee(shares=10, price=Decimal("200"), schedule=pct) == Decimal("15.00")
    assert estimate_order_fee(shares=100, price=Decimal("200"), schedule=pct) == Decimal("30.00")

    custom = resolve_fee_schedule(
        preset="custom",
        per_share=Decimal("0.01"),
        rate_pct=Decimal("0.001"),
        min_fee=Decimal("2.00"),
        max_pct=None,
    )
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


def test_buy_fee_new_mode_cashflow_and_future_grid_budget_cap() -> None:
    fixed = resolve_fee_schedule(preset="ibkr_fixed")
    result = compute_strategy(
        StrategyInput(
            symbol="AAPL",
            budget=Decimal("10000"),
            initial_price=Decimal("100"),
            base_ratio=Decimal("0.30"),
            grid_step_pct=Decimal("0.015"),
            trail_buffer_pct=Decimal("0.0025"),
            stop_limit_slippage_pct=Decimal("0.00125"),
            max_depth_pct=Decimal("0.15"),
            fee_schedule=fixed,
        )
    )

    dash = result.dashboard
    assert result.initial_base_shares == 30
    assert result.holdings[0].buy_fee == Decimal("1.00")
    assert dash.open_buy_fees == Decimal("1.00")
    assert dash.effective_budget == Decimal("9999.00")
    assert dash.invested_capital == Decimal("3000.00")
    assert dash.remaining_cash == Decimal("6999.00")
    assert dash.warnings == ()

    assert len(result.future_grid) == 10
    for level in result.future_grid:
        assert level.buy_shares > 0
        assert level.estimated_buy_fee == Decimal("1.00")
    assert result.future_grid[-1].cumulative_investment <= dash.effective_budget


def test_buy_fee_rebalance_cashflow_deducts_open_buy_fees() -> None:
    tiered = resolve_fee_schedule(preset="ibkr_tiered")
    result = compute_strategy(
        StrategyInput(
            symbol="NVDA",
            budget=Decimal("10000"),
            initial_price=Decimal("100"),
            base_ratio=Decimal("0.30"),
            grid_step_pct=Decimal("0.03"),
            trail_buffer_pct=Decimal("0.005"),
            stop_limit_slippage_pct=Decimal("0.002"),
            max_depth_pct=Decimal("0.10"),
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
                    price=Decimal("97"),
                    shares=10,
                    buy_fee=Decimal("0.35"),
                ),
            ),
        )
    )

    dash = result.dashboard
    assert dash.open_buy_fees == Decimal("0.70")
    assert dash.effective_budget == Decimal("9999.30")
    assert dash.invested_capital == Decimal("3970.00")
    assert dash.remaining_cash == Decimal("6029.30")
    assert len(result.future_grid) == 2


def test_compute_initial_base_shares_respects_buy_fee() -> None:
    fixed = resolve_fee_schedule(preset="ibkr_fixed")
    shares = compute_initial_base_shares(
        budget=Decimal("100"),
        base_ratio=Decimal("1"),
        initial_price=Decimal("50"),
        fee_schedule=fixed,
    )
    assert shares == 1


def test_open_buy_fees_exceeding_budget_triggers_exhausted() -> None:
    result = compute_strategy(
        StrategyInput(
            symbol="AAPL",
            budget=Decimal("100"),
            initial_price=Decimal("50"),
            holdings=(
                HoldingLotInput(
                    id="b1",
                    type="base",
                    price=Decimal("50"),
                    shares=1,
                    buy_fee=Decimal("120"),
                ),
            ),
        )
    )
    assert result.dashboard.effective_budget == Decimal("-20.00")
    assert result.dashboard.utilization_pct == Decimal("1.000000")
    assert [w.code for w in result.dashboard.warnings] == ["BUDGET_EXHAUSTED"]
    assert result.future_grid == ()


def test_calculator_api_fee_presets_and_validation(make_client: Any) -> None:
    client = make_client()

    resp = client.post(
        "/api/v1/calculator/compute",
        json={
            "symbol": "AAPL",
            "budget": "20000",
            "initial_price": "200",
            "base_ratio": "0.3",
            "grid_step_pct": "0.015",
            "trail_buffer_pct": "0.004",
            "stop_limit_slippage_pct": "0.0015",
            "max_depth_pct": "0.08",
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
    assert body["dashboard"]["open_buy_fees"] == "2.00"
    assert body["dashboard"]["effective_budget"] == "19998.00"
    assert body["holdings"][1]["buy_fee"] == "1.00"
    assert body["future_grid"][0]["estimated_buy_fee"] == "1.00"

    resp_pct = client.post(
        "/api/v1/calculator/compute",
        json={
            "symbol": "AAPL",
            "budget": "10000",
            "initial_price": "100",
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

    resp_bad = client.post(
        "/api/v1/calculator/compute",
        json={
            "symbol": "AAPL",
            "budget": "10000",
            "initial_price": "100",
            "holdings": [
                {"id": "b1", "type": "base", "price": "100", "shares": 10, "buy_fee": "-1.00"}
            ],
        },
    )
    assert resp_bad.status_code == 422
    assert resp_bad.json()["code"] == "VALIDATION_ERROR"


def test_holdings_fee_schedule_crud_and_auto_base_buy_fee(make_client: ClientFactory) -> None:
    client = make_client()

    resp = client.put(
        "/api/v1/holdings/AAPL",
        json={
            "budget": "10000",
            "initial_price": "100",
            "base_ratio": "0.30",
            "fee_preset": "ibkr_fixed",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["fee_preset"] == "ibkr_fixed"
    assert body["fee_per_share"] == "0.005"
    assert body["fee_min"] == "1.00"
    assert body["fee_max_pct"] == "0.010000"
    assert body["open_buy_fees"] == "1.00"
    assert body["lots"][0]["shares"] == 30
    assert body["lots"][0]["buy_fee"] == "1.00"

    # Update params omitting fee fields -> preserves existing fee schedule
    resp_keep = client.put(
        "/api/v1/holdings/AAPL",
        json={
            "budget": "12000",
            "initial_price": "100",
            "base_ratio": "0.30",
        },
    )
    assert resp_keep.status_code == 200
    assert resp_keep.json()["fee_preset"] == "ibkr_fixed"
    assert resp_keep.json()["fee_min"] == "1.00"

    # Switch to percentage preset with custom min and explicit fee_max_pct=None
    resp_pct = client.put(
        "/api/v1/holdings/AAPL",
        json={
            "budget": "12000",
            "initial_price": "100",
            "base_ratio": "0.30",
            "fee_preset": "percentage",
            "fee_rate_pct": "0.002",
            "fee_min": "10.00",
            "fee_max_pct": None,
        },
    )
    assert resp_pct.status_code == 200
    pct_body = resp_pct.json()
    assert pct_body["fee_preset"] == "percentage"
    assert pct_body["fee_rate_pct"] == "0.002000"
    assert pct_body["fee_min"] == "10.00"
    assert pct_body["fee_max_pct"] is None

    # Add grid lot with explicit buy_fee, then edit buy_fee
    add_resp = client.post(
        "/api/v1/holdings/AAPL/lots",
        json={
            "type": "grid",
            "price": "95.00",
            "shares": 10,
            "buy_fee": "1.25",
            "filled_at": "2026-11-10",
            "note": "L1 加碼",
        },
    )
    assert add_resp.status_code == 200
    lot_id = add_resp.json()["id"]
    assert add_resp.json()["holding"]["open_buy_fees"] == "2.25"

    upd_resp = client.put(
        f"/api/v1/holdings/AAPL/lots/{lot_id}",
        json={
            "type": "grid",
            "price": "95.00",
            "shares": 10,
            "buy_fee": "0.50",
            "filled_at": "2026-11-10",
            "note": "L1 加碼 (實填)",
        },
    )
    assert upd_resp.status_code == 200
    assert upd_resp.json()["open_buy_fees"] == "1.50"


def test_orders_preview_queue_and_simulate_fill_fee_tracking(make_client: ClientFactory) -> None:
    client = make_client(app_mode="demo")

    preview_resp = client.post(
        "/api/v1/orders/preview",
        json={
            "orders": [
                {
                    "symbol": "AAPL",
                    "side": "BUY",
                    "order_type": "LMT",
                    "source_kind": "initial_base",
                    "shares": 10,
                    "limit_price": "225.00",
                },
                {
                    "symbol": "MSFT",
                    "side": "BUY",
                    "order_type": "LMT",
                    "source_kind": "initial_base",
                    "shares": 5,
                    "limit_price": "415.00",
                },
                {
                    "symbol": "UNTRACKED",
                    "side": "BUY",
                    "order_type": "LMT",
                    "source_kind": "initial_base",
                    "shares": 5,
                    "limit_price": "100.00",
                    "estimated_fee": "2.50",
                },
            ]
        },
    )
    assert preview_resp.status_code == 200
    preview = preview_resp.json()
    assert preview["previews"][0]["estimated_fee"] == "0.35"
    assert preview["previews"][1]["estimated_fee"] == "1.00"
    assert preview["previews"][2]["estimated_fee"] == "2.50"
    assert preview["total_estimated_fee"] == "3.85"

    queue_resp = client.post(
        "/api/v1/orders/queue",
        json={
            "orders": [
                {
                    "symbol": "AAPL",
                    "side": "BUY",
                    "order_type": "LMT",
                    "source_kind": "initial_base",
                    "shares": 10,
                    "limit_price": "225.00",
                },
                {
                    "symbol": "MSFT",
                    "side": "BUY",
                    "order_type": "LMT",
                    "source_kind": "initial_base",
                    "shares": 5,
                    "limit_price": "415.00",
                },
            ]
        },
    )
    assert queue_resp.status_code == 200
    orders = queue_resp.json()["orders"]
    assert orders[0]["estimated_fee"] == "0.35"
    assert orders[0]["actual_fee"] is None
    assert orders[1]["estimated_fee"] == "1.00"

    submit_resp = client.post(
        "/api/v1/orders/submit",
        json={
            "order_ids": [orders[0]["id"], orders[1]["id"]],
            "idempotency_key": "fee-test-batch-1",
        },
    )
    assert submit_resp.status_code == 200

    fill1 = client.post(f"/api/v1/orders/{orders[0]['id']}/simulate-fill", json={})
    assert fill1.status_code == 200
    assert fill1.json()["actual_fee"] == "0.35"

    fill2 = client.post(
        f"/api/v1/orders/{orders[1]['id']}/simulate-fill",
        json={"filled_price": "414.50", "actual_fee": "1.12"},
    )
    assert fill2.status_code == 200
    assert fill2.json()["actual_fee"] == "1.12"

    bad_preview = client.post(
        "/api/v1/orders/preview",
        json={
            "orders": [
                {
                    "symbol": "AAPL",
                    "side": "BUY",
                    "order_type": "LMT",
                    "source_kind": "initial_base",
                    "shares": 5,
                    "limit_price": "220.00",
                    "estimated_fee": "-0.50",
                }
            ]
        },
    )
    assert bad_preview.status_code == 422
