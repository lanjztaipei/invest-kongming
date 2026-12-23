"""Holdings CRUD API schemas."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from app.core.fees import FeePreset
from app.core.strategy import (
    DEFAULT_BASE_RATIO,
    DEFAULT_GRID_STEP_PCT,
    DEFAULT_MAX_DEPTH_PCT,
    DEFAULT_STOP_LIMIT_SLIPPAGE_PCT,
    DEFAULT_TRAIL_BUFFER_PCT,
)
from app.schemas.common import DecimalInput, StrictIntInput


class StoredLotSchema(BaseModel):
    id: str
    type: Literal["base", "grid"]
    price: str
    shares: int
    buy_fee: str = "0.00"
    filled_at: str | None = None
    note: str | None = None


class HoldingResponse(BaseModel):
    symbol: str
    budget: str
    initial_price: str
    base_ratio: str
    grid_step_pct: str
    trail_buffer_pct: str
    stop_limit_slippage_pct: str
    max_depth_pct: str
    open_buy_fees: str
    fee_preset: FeePreset
    fee_per_share: str
    fee_rate_pct: str
    fee_min: str
    fee_max_pct: str | None = None
    lots: list[StoredLotSchema]


class HoldingsListResponse(BaseModel):
    symbols: list[str]


class UpsertHoldingRequest(BaseModel):
    budget: DecimalInput
    initial_price: DecimalInput
    base_ratio: DecimalInput = DEFAULT_BASE_RATIO
    grid_step_pct: DecimalInput = DEFAULT_GRID_STEP_PCT
    trail_buffer_pct: DecimalInput = DEFAULT_TRAIL_BUFFER_PCT
    stop_limit_slippage_pct: DecimalInput = DEFAULT_STOP_LIMIT_SLIPPAGE_PCT
    max_depth_pct: DecimalInput = DEFAULT_MAX_DEPTH_PCT
    fee_preset: FeePreset | None = None
    fee_per_share: DecimalInput | None = None
    fee_rate_pct: DecimalInput | None = None
    fee_min: DecimalInput | None = None
    fee_max_pct: DecimalInput | None = None


class LotMutationRequest(BaseModel):
    type: Literal["base", "grid"]
    price: DecimalInput
    shares: StrictIntInput
    buy_fee: DecimalInput = Decimal("0")
    filled_at: str | None = None
    note: str | None = None


class AddLotResponse(BaseModel):
    id: str
    holding: HoldingResponse


class DeleteHoldingResponse(BaseModel):
    deleted: bool
    symbol: str
