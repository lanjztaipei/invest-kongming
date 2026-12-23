"""Async BrokerAdapter protocol, buy-only independent order domain models, and validation."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Final, Literal, Protocol

from app.core.decimal_utils import ONE, ZERO, round_price, round_ratio
from app.core.errors import ValidationError
from app.core.fees import validate_fee_amount
from app.core.strategy import WarningItem, validate_symbol

BrokerName = Literal["mock"]
BrokerMode = Literal["mock"]
OrderSide = Literal["BUY"]
OrderType = Literal["LMT", "STP_LMT"]
OrderSourceKind = Literal["initial_base", "future_grid_buy"]
OrderStatus = Literal[
    "draft",
    "pending_review",
    "submitted",
    "filled",
    "cancelled",
    "rejected",
]
QueueInitialStatus = Literal["draft", "pending_review"]

VALID_ORDER_SIDES: Final[frozenset[str]] = frozenset({"BUY"})
VALID_ORDER_TYPES: Final[frozenset[str]] = frozenset({"LMT", "STP_LMT"})
VALID_SOURCE_KINDS: Final[frozenset[str]] = frozenset({"initial_base", "future_grid_buy"})
VALID_ORDER_STATUSES: Final[frozenset[str]] = frozenset(
    {
        "draft",
        "pending_review",
        "submitted",
        "filled",
        "cancelled",
        "rejected",
    }
)
CANCELLABLE_STATUSES: Final[frozenset[OrderStatus]] = frozenset(
    {"draft", "pending_review", "submitted"}
)
REJECTABLE_STATUSES: Final[frozenset[OrderStatus]] = frozenset(
    {"draft", "pending_review", "submitted"}
)


@dataclass(frozen=True)
class BrokerHealth:
    broker: BrokerName
    connected: bool
    mode: BrokerMode
    stage_only: bool
    message: str


@dataclass(frozen=True)
class OrderDraft:
    symbol: str
    side: OrderSide
    order_type: OrderType
    source_kind: OrderSourceKind
    shares: int
    trigger_price: Decimal | None = None
    stop_price: Decimal | None = None
    limit_price: Decimal | None = None
    trail_pct: Decimal | None = None
    grid_level: int | None = None
    estimated_fee: Decimal | None = None


@dataclass(frozen=True)
class NormalizedOrderDraft:
    symbol: str
    side: OrderSide
    order_type: OrderType
    source_kind: OrderSourceKind
    shares: int
    trigger_price: Decimal | None
    stop_price: Decimal | None
    limit_price: Decimal | None
    trail_pct: Decimal | None
    grid_level: int | None
    reference_price: Decimal
    estimated_notional: Decimal
    warnings: tuple[WarningItem, ...]
    estimated_fee: Decimal | None = None


@dataclass(frozen=True)
class OrderPreview:
    symbol: str
    side: OrderSide
    order_type: OrderType
    source_kind: OrderSourceKind
    grid_level: int | None
    shares: int
    trigger_price: Decimal | None
    stop_price: Decimal | None
    limit_price: Decimal | None
    trail_pct: Decimal | None
    reference_price: Decimal
    estimated_notional: Decimal
    warnings: tuple[WarningItem, ...]
    estimated_fee: Decimal = ZERO


@dataclass(frozen=True)
class StoredOrder:
    id: str
    broker_name: BrokerName
    broker_order_id: str | None
    idempotency_key: str | None
    symbol: str
    side: OrderSide
    order_type: OrderType
    source_kind: OrderSourceKind
    grid_level: int | None
    shares: int
    trigger_price: Decimal | None
    stop_price: Decimal | None
    limit_price: Decimal | None
    trail_pct: Decimal | None
    estimated_notional: Decimal | None
    status: OrderStatus
    filled_price: Decimal | None
    filled_shares: int | None
    rejection_reason: str | None
    created_at: datetime
    reviewed_at: datetime | None
    submitted_at: datetime | None
    filled_at: datetime | None
    cancelled_at: datetime | None
    updated_at: datetime
    estimated_fee: Decimal | None = None
    actual_fee: Decimal | None = None


@dataclass(frozen=True)
class OrderSubmissionResult:
    idempotency_key: str
    idempotent_replay: bool
    orders: tuple[StoredOrder, ...]


def _validate_optional_positive_price(value: Decimal | None, field_name: str) -> Decimal | None:
    if value is None:
        return None
    if not value.is_finite() or value <= ZERO:
        raise ValidationError(f"{field_name} 必須大於 0")
    return round_price(value)


def _validate_optional_trail_pct(value: Decimal | None) -> Decimal | None:
    if value is None:
        return None
    if not value.is_finite() or value < ZERO or value >= ONE:
        raise ValidationError("trail_pct 必須介於 [0, 1) 之間")
    return round_ratio(value)


def normalize_order_draft(draft: OrderDraft) -> NormalizedOrderDraft:
    """Validate and normalize a buy-only independent order draft (regular trading hours)."""
    symbol = validate_symbol(draft.symbol)
    if draft.side not in VALID_ORDER_SIDES:
        raise ValidationError(f"不支援的委託方向：{draft.side}（僅支援 BUY）")
    if draft.order_type not in VALID_ORDER_TYPES:
        raise ValidationError(f"不支援的委託單別：{draft.order_type}（僅支援 LMT、STP_LMT）")
    if draft.source_kind not in VALID_SOURCE_KINDS:
        raise ValidationError(
            f"不支援的掛單來源：{draft.source_kind}（僅支援 initial_base、future_grid_buy）"
        )

    if isinstance(draft.shares, bool) or not isinstance(draft.shares, int) or draft.shares < 1:
        raise ValidationError("shares 必須為 >= 1 的整數")

    if draft.grid_level is not None and (
        isinstance(draft.grid_level, bool)
        or not isinstance(draft.grid_level, int)
        or draft.grid_level < 1
    ):
        raise ValidationError("grid_level 必須為 >= 1 的整數")

    trigger_price = _validate_optional_positive_price(draft.trigger_price, "trigger_price")
    stop_price = _validate_optional_positive_price(draft.stop_price, "stop_price")
    limit_price = _validate_optional_positive_price(draft.limit_price, "limit_price")
    trail_pct = _validate_optional_trail_pct(draft.trail_pct)
    estimated_fee = (
        validate_fee_amount(draft.estimated_fee, "estimated_fee")
        if draft.estimated_fee is not None
        else None
    )

    if draft.order_type == "LMT":
        if limit_price is None:
            raise ValidationError("LMT 委託必須提供 limit_price")
        reference_price = limit_price
    else:  # STP_LMT
        if stop_price is None or limit_price is None:
            raise ValidationError("STP_LMT 委託必須同時提供 stop_price 與 limit_price")
        if limit_price < stop_price:
            raise ValidationError("買進 STP_LMT 委託的 limit_price 不可低於 stop_price")
        reference_price = stop_price

    estimated_notional = round_price(reference_price * Decimal(draft.shares))

    return NormalizedOrderDraft(
        symbol=symbol,
        side=draft.side,
        order_type=draft.order_type,
        source_kind=draft.source_kind,
        shares=draft.shares,
        trigger_price=trigger_price,
        stop_price=stop_price,
        limit_price=limit_price,
        trail_pct=trail_pct,
        grid_level=draft.grid_level,
        reference_price=reference_price,
        estimated_notional=estimated_notional,
        warnings=(),
        estimated_fee=estimated_fee,
    )


def validate_draft_batch(drafts: Sequence[OrderDraft]) -> list[NormalizedOrderDraft]:
    """Validate a non-empty batch of independent buy order drafts."""
    if not drafts:
        raise ValidationError("至少須提供一筆委託草稿")
    return [normalize_order_draft(item) for item in drafts]


class BrokerAdapter(Protocol):
    """Async broker interface for Human-in-the-Loop order queue and mock simulation."""

    @property
    def broker_name(self) -> BrokerName: ...

    async def health_check(self) -> BrokerHealth: ...

    async def preview_orders(self, drafts: Sequence[OrderDraft]) -> list[OrderPreview]: ...

    async def queue_orders(
        self,
        drafts: Sequence[OrderDraft],
        *,
        initial_status: QueueInitialStatus = "pending_review",
    ) -> list[StoredOrder]: ...

    async def mark_pending_review(self, order_ids: Sequence[str]) -> list[StoredOrder]: ...

    async def submit_orders(
        self,
        order_ids: Sequence[str],
        *,
        idempotency_key: str,
    ) -> OrderSubmissionResult: ...

    async def list_orders(
        self,
        *,
        symbol: str | None = None,
        status: OrderStatus | None = None,
    ) -> list[StoredOrder]: ...

    async def get_order(self, order_id: str) -> StoredOrder: ...

    async def cancel_order(self, order_id: str) -> StoredOrder: ...

    async def reject_order(self, order_id: str, *, reason: str) -> StoredOrder: ...

    async def simulate_fill(
        self,
        order_id: str,
        *,
        filled_price: Decimal | None = None,
        filled_shares: int | None = None,
        actual_fee: Decimal | None = None,
    ) -> StoredOrder: ...

    async def simulate_cancel(self, order_id: str) -> StoredOrder: ...
