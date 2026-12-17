"""Calculator API request and response schemas."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.core.fees import FeePreset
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
    base_ratio: DecimalInput = Decimal("0.30")
    grid_step_atr_mult: DecimalInput = Decimal("0.6")
    trail_buffer_atr_mult: DecimalInput = Decimal("0.15")
    stop_limit_slippage_atr_mult: DecimalInput = Decimal("0.05")
    take_profit_atr_mult: DecimalInput = Decimal("0.5")
    max_depth_atr_mult: DecimalInput = Decimal("6")
    realized_profit: DecimalInput = Decimal("0")
    realized_fees: DecimalInput = Decimal("0")
    base_profit_pool: DecimalInput = Decimal("0")
    fee_preset: FeePreset = "zero"
    fee_per_share: DecimalInput | None = None
    fee_rate_pct: DecimalInput | None = None
    fee_min: DecimalInput | None = None
    fee_max_pct: DecimalInput | None = None
    atr_14_pct: DecimalInput
    atr_50_pct: DecimalInput
    holdings: list[LotInputSchema] = Field(default_factory=list)
    current_price: DecimalInput | None = None


class FeeScheduleSchema(BaseModel):
    preset: FeePreset
    per_share: str
    rate_pct: str
    min_fee: str
    max_pct: str | None


class ReverseBuySchema(BaseModel):
    buy_trigger_price: str
    buy_trail_pct: str
    buy_max_price: str
    buy_stop_limit_price: str
    shares: int


class ComputedLotSchema(BaseModel):
    id: str | None
    type: Literal["base", "grid"]
    price: str
    shares: int
    filled_at: str | None
    note: str | None
    buy_fee: str
    take_profit_price: str | None
    take_profit_trail_pct: str | None
    take_profit_reached: bool | None
    expected_profit: str | None
    estimated_sell_fee: str | None
    expected_net_profit: str | None
    fee_drag_pct: str | None
    projected_base_pool: str | None
    retain_shares: int
    sell_shares: int
    reverse_buy: ReverseBuySchema | None


class ReverseSellSchema(BaseModel):
    sell_trigger_price: str
    sell_trail_pct: str
    expected_profit: str
    estimated_sell_fee: str
    expected_net_profit: str
    fee_drag_pct: str | None
    projected_base_pool: str
    retain_shares: int
    sell_shares: int


class FutureGridLevelSchema(BaseModel):
    level: int
    buy_trigger_price: str
    buy_trail_pct: str
    buy_max_price: str
    buy_stop_limit_price: str
    buy_shares: int
    estimated_buy_fee: str
    cumulative_investment: str
    take_profit_price: str
    breached: bool | None
    reverse_sell: ReverseSellSchema


class StrategyParamsSummarySchema(BaseModel):
    effective_atr_pct: str
    grid_step_pct: str
    trail_buffer_pct: str
    stop_limit_slippage_pct: str
    take_profit_pct: str
    total_grid_levels: int
    remaining_grid_levels: int
    max_safe_drop_pct: str


class StrategyDashboardSchema(BaseModel):
    total_shares: int
    base_shares: int
    grid_shares: int
    average_cost: str | None
    budget: str
    realized_profit: str
    realized_fees: str
    open_buy_fees: str
    total_fees_paid: str
    net_realized_profit: str
    realized_fee_drag_pct: str | None
    effective_budget: str
    base_profit_pool: str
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
