"""Holdings CRUD, settlement ledger, and portfolio fee summary API schemas."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from app.core.fees import FeePreset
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
    grid_step_atr_mult: str
    trail_buffer_atr_mult: str
    stop_limit_slippage_atr_mult: str
    take_profit_atr_mult: str
    max_depth_atr_mult: str
    realized_profit: str
    realized_fees: str
    open_buy_fees: str
    total_fees_paid: str
    net_realized_profit: str
    realized_fee_drag_pct: str | None = None
    base_profit_pool: str
    fee_preset: FeePreset
    fee_per_share: str
    fee_rate_pct: str
    fee_min: str
    fee_max_pct: str | None = None
    atr_14_pct: str | None = None
    atr_50_pct: str | None = None
    atr_source: Literal["fetched", "manual"] | None = None
    atr_date: str | None = None
    lots: list[StoredLotSchema]


class HoldingsListResponse(BaseModel):
    symbols: list[str]


class UpsertHoldingRequest(BaseModel):
    budget: DecimalInput
    initial_price: DecimalInput
    base_ratio: DecimalInput = Decimal("0.30")
    grid_step_atr_mult: DecimalInput = Decimal("0.6")
    trail_buffer_atr_mult: DecimalInput = Decimal("0.15")
    stop_limit_slippage_atr_mult: DecimalInput = Decimal("0.05")
    take_profit_atr_mult: DecimalInput = Decimal("0.5")
    max_depth_atr_mult: DecimalInput = Decimal("6")
    realized_profit: DecimalInput | None = None
    realized_fees: DecimalInput | None = None
    base_profit_pool: DecimalInput | None = None
    fee_preset: FeePreset | None = None
    fee_per_share: DecimalInput | None = None
    fee_rate_pct: DecimalInput | None = None
    fee_min: DecimalInput | None = None
    fee_max_pct: DecimalInput | None = None
    atr_14_pct: DecimalInput | None = None
    atr_50_pct: DecimalInput | None = None
    atr_source: Literal["fetched", "manual"] | None = None
    atr_date: str | None = None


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


class SettleLotRequest(BaseModel):
    exit_price: DecimalInput
    retain_shares: StrictIntInput | None = None
    exit_fee: DecimalInput | None = None
    note: str | None = None


class SettlementSummarySchema(BaseModel):
    settlement_id: str
    lot_id: str
    exit_price: str
    realized_gain: str
    gross_gain: str
    buy_fee: str
    sell_fee: str
    total_fee: str
    net_gain: str
    fee_drag_pct: str | None = None
    retain_shares: int
    sell_shares: int
    realized_profit: str
    realized_fees: str
    base_profit_pool: str


class SettleLotResponse(BaseModel):
    settlement: SettlementSummarySchema
    holding: HoldingResponse


class SettlementRecordSchema(BaseModel):
    id: str
    symbol: str
    source_lot_id: str | None = None
    entry_price: str
    exit_price: str
    shares: int
    sell_shares: int
    retain_shares: int
    gross_gain: str
    buy_fee: str
    sell_fee: str
    total_fee: str
    net_gain: str
    fee_drag_pct: str | None = None
    filled_at: str | None = None
    settled_at: str
    note: str | None = None


class SymbolFeeSummarySchema(BaseModel):
    symbol: str
    fee_preset: FeePreset
    settlement_count: int
    gross_realized_profit: str
    realized_fees: str
    open_buy_fees: str
    total_fees_paid: str
    net_realized_profit: str
    realized_fee_drag_pct: str | None = None


class HoldingSettlementsResponse(BaseModel):
    symbol: str
    summary: SymbolFeeSummarySchema
    settlements: list[SettlementRecordSchema]


class PortfolioFeeSummaryResponse(BaseModel):
    symbol_count: int
    settlement_count: int
    total_gross_realized_profit: str
    total_realized_fees: str
    total_open_buy_fees: str
    total_fees_paid: str
    total_net_realized_profit: str
    overall_realized_fee_drag_pct: str | None = None
    by_symbol: list[SymbolFeeSummarySchema]
    recent_settlements: list[SettlementRecordSchema]
