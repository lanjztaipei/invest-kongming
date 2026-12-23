"""Stateless buy-only grid planning calculator and TWS Basket CSV export routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response

from app.core.decimal_utils import fmt_price, fmt_ratio
from app.core.fees import resolve_fee_schedule
from app.core.strategy import HoldingLotInput, StrategyInput, compute_strategy
from app.core.tws_basket_csv import TwsBasketOrderInput, render_tws_basket_csv
from app.dependencies import get_clock
from app.providers.base import Clock
from app.schemas.calculator import (
    CalculatorComputeRequest,
    CalculatorComputeResponse,
    ComputedLotSchema,
    ExportTwsCsvRequest,
    FeeScheduleSchema,
    FutureGridLevelSchema,
    StrategyDashboardSchema,
    StrategyParamsSummarySchema,
)
from app.schemas.common import WarningSchema

router = APIRouter(prefix="/calculator", tags=["calculator"])


@router.post("/compute", response_model=CalculatorComputeResponse)
def calculator_compute(payload: CalculatorComputeRequest) -> CalculatorComputeResponse:
    provided_fields = payload.model_fields_set
    fee_schedule = (
        resolve_fee_schedule(
            preset=payload.fee_preset,
            per_share=payload.fee_per_share,
            rate_pct=payload.fee_rate_pct,
            min_fee=payload.fee_min,
            max_pct=payload.fee_max_pct,
        )
        if "fee_max_pct" in provided_fields
        else resolve_fee_schedule(
            preset=payload.fee_preset,
            per_share=payload.fee_per_share,
            rate_pct=payload.fee_rate_pct,
            min_fee=payload.fee_min,
        )
    )
    strategy_input = StrategyInput(
        symbol=payload.symbol,
        budget=payload.budget,
        initial_price=payload.initial_price,
        base_ratio=payload.base_ratio,
        grid_step_pct=payload.grid_step_pct,
        trail_buffer_pct=payload.trail_buffer_pct,
        stop_limit_slippage_pct=payload.stop_limit_slippage_pct,
        max_depth_pct=payload.max_depth_pct,
        fee_schedule=fee_schedule,
        holdings=tuple(
            HoldingLotInput(
                id=lot.id,
                type=lot.type,
                price=lot.price,
                shares=lot.shares,
                filled_at=lot.filled_at,
                note=lot.note,
                buy_fee=lot.buy_fee,
            )
            for lot in payload.holdings
        ),
        current_price=payload.current_price,
    )
    result = compute_strategy(strategy_input)

    params_summary = result.params_summary
    dashboard = result.dashboard
    resolved_fee = result.fee_schedule
    return CalculatorComputeResponse(
        symbol=result.symbol,
        mode=result.mode,
        fee_schedule=FeeScheduleSchema(
            preset=resolved_fee.preset,
            per_share=format(resolved_fee.per_share, "f"),
            rate_pct=fmt_ratio(resolved_fee.rate_pct),
            min_fee=fmt_price(resolved_fee.min_fee),
            max_pct=fmt_ratio(resolved_fee.max_pct) if resolved_fee.max_pct is not None else None,
        ),
        params_summary=StrategyParamsSummarySchema(
            grid_step_pct=fmt_ratio(params_summary.grid_step_pct),
            trail_buffer_pct=fmt_ratio(params_summary.trail_buffer_pct),
            stop_limit_slippage_pct=fmt_ratio(params_summary.stop_limit_slippage_pct),
            max_depth_pct=fmt_ratio(params_summary.max_depth_pct),
            total_grid_levels=params_summary.total_grid_levels,
            remaining_grid_levels=params_summary.remaining_grid_levels,
            max_safe_drop_pct=fmt_ratio(params_summary.max_safe_drop_pct),
        ),
        dashboard=StrategyDashboardSchema(
            total_shares=dashboard.total_shares,
            base_shares=dashboard.base_shares,
            grid_shares=dashboard.grid_shares,
            average_cost=(
                fmt_price(dashboard.average_cost) if dashboard.average_cost is not None else None
            ),
            budget=fmt_price(dashboard.budget),
            open_buy_fees=fmt_price(dashboard.open_buy_fees),
            effective_budget=fmt_price(dashboard.effective_budget),
            invested_capital=fmt_price(dashboard.invested_capital),
            remaining_cash=fmt_price(dashboard.remaining_cash),
            utilization_pct=fmt_ratio(dashboard.utilization_pct),
            remaining_coverage_pct=fmt_ratio(dashboard.remaining_coverage_pct),
            anchor_price=(
                fmt_price(dashboard.anchor_price) if dashboard.anchor_price is not None else None
            ),
            warnings=[
                WarningSchema(code=warning.code, message=warning.message)
                for warning in dashboard.warnings
            ],
        ),
        holdings=[
            ComputedLotSchema(
                id=lot.id,
                type=lot.type,
                price=fmt_price(lot.price),
                shares=lot.shares,
                filled_at=lot.filled_at,
                note=lot.note,
                buy_fee=fmt_price(lot.buy_fee),
            )
            for lot in result.holdings
        ],
        future_grid=[
            FutureGridLevelSchema(
                level=grid_level.level,
                buy_trigger_price=fmt_price(grid_level.buy_trigger_price),
                buy_trail_pct=fmt_ratio(grid_level.buy_trail_pct),
                buy_max_price=fmt_price(grid_level.buy_max_price),
                buy_stop_limit_price=fmt_price(grid_level.buy_stop_limit_price),
                buy_shares=grid_level.buy_shares,
                estimated_buy_fee=fmt_price(grid_level.estimated_buy_fee),
                cumulative_investment=fmt_price(grid_level.cumulative_investment),
                breached=grid_level.breached,
            )
            for grid_level in result.future_grid
        ],
    )


@router.post("/export-tws-csv")
def export_tws_basket_csv(
    payload: ExportTwsCsvRequest,
    clock: Clock = Depends(get_clock),
) -> Response:
    csv_inputs = [
        TwsBasketOrderInput(
            symbol=item.symbol,
            order_type=item.order_type,
            shares=item.shares,
            trigger_price=item.trigger_price,
            stop_price=item.stop_price,
            limit_price=item.limit_price,
            trail_pct=item.trail_pct,
        )
        for item in payload.orders
    ]
    rendered = render_tws_basket_csv(
        csv_inputs,
        export_date=clock.now().date(),
        time_in_force=payload.time_in_force,
        reference_price=payload.reference_price,
        account=payload.account,
    )
    return Response(
        content=rendered.csv_text.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{rendered.filename}"',
            "Cache-Control": "no-store",
            "X-Row-Count": str(rendered.row_count),
        },
    )
