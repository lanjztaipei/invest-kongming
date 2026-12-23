"""Calculator API request and response schemas."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.core.fees import FeePreset
from app.core.strategy import (
    DEFAULT_BASE_RATIO,
    DEFAULT_GRID_STEP_PCT,
    DEFAULT_MAX_DEPTH_PCT,
    DEFAULT_STOP_LIMIT_SLIPPAGE_PCT,
    DEFAULT_TRAIL_BUFFER_PCT,
)
from app.core.tws_basket_csv import OrderType, TimeInForce
from app.schemas.common import DecimalInput, StrictIntInput, WarningSchema


class LotInputSchema(BaseModel):
    id: str | None = None
    type: Literal["base", "grid"]
    price: DecimalInput
    shares: StrictIntInput
    filled_at: str | None = None
    note: str | None = None
    buy_fee: DecimalInput = Decimal("0")


class CalculatorComputeRequest(BaseModel):
    symbol: str
    budget: DecimalInput
    initial_price: DecimalInput
    base_ratio: DecimalInput = DEFAULT_BASE_RATIO
    grid_step_pct: DecimalInput = DEFAULT_GRID_STEP_PCT
    trail_buffer_pct: DecimalInput = DEFAULT_TRAIL_BUFFER_PCT
    stop_limit_slippage_pct: DecimalInput = DEFAULT_STOP_LIMIT_SLIPPAGE_PCT
    max_depth_pct: DecimalInput = DEFAULT_MAX_DEPTH_PCT
    fee_preset: FeePreset = "zero"
    fee_per_share: DecimalInput | None = None
    fee_rate_pct: DecimalInput | None = None
    fee_min: DecimalInput | None = None
    fee_max_pct: DecimalInput | None = None
    holdings: list[LotInputSchema] = Field(default_factory=list)
    current_price: DecimalInput | None = None


class FeeScheduleSchema(BaseModel):
    preset: FeePreset
    per_share: str
    rate_pct: str
    min_fee: str
    max_pct: str | None


class ComputedLotSchema(BaseModel):
    id: str | None
    type: Literal["base", "grid"]
    price: str
    shares: int
    filled_at: str | None
    note: str | None
    buy_fee: str


class FutureGridLevelSchema(BaseModel):
    level: int
    buy_trigger_price: str
    buy_trail_pct: str
    buy_max_price: str
    buy_stop_limit_price: str
    buy_shares: int
    estimated_buy_fee: str
    cumulative_investment: str
    breached: bool | None


class StrategyParamsSummarySchema(BaseModel):
    grid_step_pct: str
    trail_buffer_pct: str
    stop_limit_slippage_pct: str
    max_depth_pct: str
    total_grid_levels: int
    remaining_grid_levels: int
    max_safe_drop_pct: str


class StrategyDashboardSchema(BaseModel):
    total_shares: int
    base_shares: int
    grid_shares: int
    average_cost: str | None
    budget: str
    open_buy_fees: str
    effective_budget: str
    invested_capital: str
    remaining_cash: str
    utilization_pct: str
    remaining_coverage_pct: str
    anchor_price: str | None
    warnings: list[WarningSchema]


class CalculatorComputeResponse(BaseModel):
    symbol: str
    mode: Literal["new", "rebalance"]
    fee_schedule: FeeScheduleSchema
    params_summary: StrategyParamsSummarySchema
    dashboard: StrategyDashboardSchema
    holdings: list[ComputedLotSchema]
    future_grid: list[FutureGridLevelSchema]


class TwsExportOrderSchema(BaseModel):
    symbol: str
    order_type: OrderType
    shares: StrictIntInput
    trigger_price: DecimalInput | None = None
    stop_price: DecimalInput | None = None
    limit_price: DecimalInput | None = None
    trail_pct: DecimalInput | None = None


class ExportTwsCsvRequest(BaseModel):
    orders: list[TwsExportOrderSchema] = Field(min_length=1)
    reference_price: DecimalInput | None = None
    time_in_force: TimeInForce = "GTC"
    account: str | None = None
