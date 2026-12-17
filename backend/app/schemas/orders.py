"""Request and response schemas for Human-in-the-Loop order review and broker routes."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.brokers.base import (
    BrokerMode,
    BrokerName,
    OrderSide,
    OrderSourceKind,
    OrderStatus,
    OrderType,
    QueueInitialStatus,
)
from app.schemas.common import DecimalInput, StrictIntInput, WarningSchema


class BrokerHealthResponse(BaseModel):
    broker: BrokerName
    connected: bool
    mode: BrokerMode
    stage_only: bool
    message: str


class OrderDraftRequest(BaseModel):
    symbol: str
    side: OrderSide
    order_type: OrderType
    source_kind: OrderSourceKind
    shares: StrictIntInput
    trigger_price: DecimalInput | None = None
    stop_price: DecimalInput | None = None
    limit_price: DecimalInput | None = None
    trail_pct: DecimalInput | None = None
    outside_rth: bool = True
    source_lot_id: str | None = None
    grid_level: StrictIntInput | None = None
    order_group_id: str | None = None
    parent_order_id: str | None = None
    client_ref: str | None = None
    parent_client_ref: str | None = None
    estimated_fee: DecimalInput | None = None


class OrderPreviewRequest(BaseModel):
    orders: list[OrderDraftRequest] = Field(min_length=1)


class OrderPreviewItemSchema(BaseModel):
    symbol: str
    side: OrderSide
    order_type: OrderType
    source_kind: OrderSourceKind
    source_lot_id: str | None = None
    grid_level: int | None = None
    shares: int
    trigger_price: str | None = None
    stop_price: str | None = None
    limit_price: str | None = None
    trail_pct: str | None = None
    outside_rth: bool
    reference_price: str
    estimated_notional: str
    estimated_fee: str
    warnings: list[WarningSchema]


class OrderPreviewResponse(BaseModel):
    previews: list[OrderPreviewItemSchema]
    total_estimated_notional: str
    total_estimated_fee: str


class QueueOrdersRequest(BaseModel):
    orders: list[OrderDraftRequest] = Field(min_length=1)
    initial_status: QueueInitialStatus = "pending_review"


class OrderIdsRequest(BaseModel):
    order_ids: list[str] = Field(min_length=1)


class SubmitOrdersRequest(BaseModel):
    order_ids: list[str] = Field(min_length=1)
    idempotency_key: str


class RejectOrderRequest(BaseModel):
    reason: str


class SimulateFillRequest(BaseModel):
    filled_price: DecimalInput | None = None
    filled_shares: StrictIntInput | None = None
    actual_fee: DecimalInput | None = None


class OrderResponse(BaseModel):
    id: str
    order_group_id: str | None = None
    parent_order_id: str | None = None
    broker_name: BrokerName
    broker_order_id: str | None = None
    idempotency_key: str | None = None
    symbol: str
    side: OrderSide
    order_type: OrderType
    source_kind: OrderSourceKind
    source_lot_id: str | None = None
    grid_level: int | None = None
    shares: int
    trigger_price: str | None = None
    stop_price: str | None = None
    limit_price: str | None = None
    trail_pct: str | None = None
    outside_rth: bool
    estimated_notional: str | None = None
    estimated_fee: str | None = None
    status: OrderStatus
    filled_price: str | None = None
    filled_shares: int | None = None
    actual_fee: str | None = None
    rejection_reason: str | None = None
    created_at: str
    reviewed_at: str | None = None
    submitted_at: str | None = None
    filled_at: str | None = None
    cancelled_at: str | None = None
    updated_at: str


class OrdersListResponse(BaseModel):
    orders: list[OrderResponse]


class SubmitOrdersResponse(BaseModel):
    idempotency_key: str
    idempotent_replay: bool
    orders: list[OrderResponse]
