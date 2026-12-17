"""Async BrokerAdapter protocol, VAG Grid order domain models, and validation helpers."""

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

BrokerName = Literal["mock", "ibkr"]
BrokerMode = Literal["mock", "paper", "live"]
OrderSide = Literal["BUY", "SELL"]
OrderType = Literal["LMT", "STP_LMT", "TRAIL", "TRAIL_LMT"]
OrderSourceKind = Literal[
    "initial_base",
    "future_grid_buy",
    "holding_take_profit",
    "reverse_buy",
    "reverse_sell",
]
OrderStatus = Literal[
    "draft",
    "pending_review",
    "submitted",
    "filled",
    "cancelled",
    "rejected",
]
QueueInitialStatus = Literal["draft", "pending_review"]

VALID_ORDER_SIDES: Final[frozenset[str]] = frozenset({"BUY", "SELL"})
VALID_ORDER_TYPES: Final[frozenset[str]] = frozenset({"LMT", "STP_LMT", "TRAIL", "TRAIL_LMT"})
VALID_SOURCE_KINDS: Final[frozenset[str]] = frozenset(
    {
        "initial_base",
        "future_grid_buy",
        "holding_take_profit",
        "reverse_buy",
        "reverse_sell",
    }
)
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
EXPECTED_SIDE_BY_SOURCE_KIND: Final[dict[OrderSourceKind, OrderSide]] = {
    "initial_base": "BUY",
    "future_grid_buy": "BUY",
    "reverse_buy": "BUY",
    "holding_take_profit": "SELL",
    "reverse_sell": "SELL",
}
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
    outside_rth: bool = True
    source_lot_id: str | None = None
    grid_level: int | None = None
    order_group_id: str | None = None
    parent_order_id: str | None = None
    client_ref: str | None = None
    parent_client_ref: str | None = None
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
    outside_rth: bool
    source_lot_id: str | None
    grid_level: int | None
    order_group_id: str | None
    parent_order_id: str | None
    client_ref: str | None
    parent_client_ref: str | None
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
    source_lot_id: str | None
    grid_level: int | None
    shares: int
    trigger_price: Decimal | None
    stop_price: Decimal | None
    limit_price: Decimal | None
    trail_pct: Decimal | None
    outside_rth: bool
    reference_price: Decimal
    estimated_notional: Decimal
    warnings: tuple[WarningItem, ...]
    estimated_fee: Decimal = ZERO


@dataclass(frozen=True)
class StoredOrder:
    id: str
    order_group_id: str | None
    parent_order_id: str | None
    broker_name: BrokerName
    broker_order_id: str | None
    idempotency_key: str | None
    symbol: str
    side: OrderSide
    order_type: OrderType
    source_kind: OrderSourceKind
    source_lot_id: str | None
    grid_level: int | None
    shares: int
    trigger_price: Decimal | None
    stop_price: Decimal | None
    limit_price: Decimal | None
    trail_pct: Decimal | None
    outside_rth: bool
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


def _clean_optional_token(value: str | None, field_name: str, max_len: int = 36) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > max_len:
        raise ValidationError(f"{field_name} 長度不可超過 {max_len} 字元")
    return cleaned


def normalize_order_draft(draft: OrderDraft) -> NormalizedOrderDraft:
    """Validate and normalize a VAG Grid order draft with strict Decimal precision."""
    symbol = validate_symbol(draft.symbol)
    if draft.side not in VALID_ORDER_SIDES:
        raise ValidationError(f"不支援的委託方向：{draft.side}")
    if draft.order_type not in VALID_ORDER_TYPES:
        raise ValidationError(f"不支援的委託單別：{draft.order_type}")
    if draft.source_kind not in VALID_SOURCE_KINDS:
        raise ValidationError(f"不支援的掛單來源：{draft.source_kind}")

    expected_side = EXPECTED_SIDE_BY_SOURCE_KIND[draft.source_kind]
    if draft.side != expected_side:
        raise ValidationError(
            f"掛單來源 {draft.source_kind} 的委託方向必須為 {expected_side}，不可為 {draft.side}"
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

    client_ref = _clean_optional_token(draft.client_ref, "client_ref", max_len=64)
    parent_client_ref = _clean_optional_token(
        draft.parent_client_ref, "parent_client_ref", max_len=64
    )
    order_group_id = _clean_optional_token(draft.order_group_id, "order_group_id", max_len=36)
    parent_order_id = _clean_optional_token(draft.parent_order_id, "parent_order_id", max_len=36)
    source_lot_id = _clean_optional_token(draft.source_lot_id, "source_lot_id", max_len=36)

    if parent_client_ref is not None and parent_order_id is not None:
        raise ValidationError("parent_client_ref 與 parent_order_id 不可同時指定")
    if client_ref is not None and parent_client_ref == client_ref:
        raise ValidationError("訂單不可將自身指定為母單（parent_client_ref == client_ref）")

    warnings: list[WarningItem] = []

    if draft.order_type == "LMT":
        if limit_price is None:
            raise ValidationError("LMT 委託必須提供 limit_price")
        reference_price = limit_price
    elif draft.order_type == "STP_LMT":
        if stop_price is None or limit_price is None:
            raise ValidationError("STP_LMT 委託必須同時提供 stop_price 與 limit_price")
        if draft.side == "BUY" and limit_price < stop_price:
            raise ValidationError("買進 STP_LMT 委託的 limit_price 不可低於 stop_price")
        if draft.side == "SELL" and limit_price > stop_price:
            raise ValidationError("賣出 STP_LMT 委託的 limit_price 不可高於 stop_price")
        reference_price = stop_price
    elif draft.order_type == "TRAIL":
        if trigger_price is None:
            raise ValidationError("TRAIL 委託必須提供 trigger_price")
        if trail_pct is None or trail_pct <= ZERO:
            raise ValidationError("TRAIL 委託必須提供大於 0 的 trail_pct")
        reference_price = trigger_price
    else:  # TRAIL_LMT
        if trigger_price is None or limit_price is None:
            raise ValidationError("TRAIL_LMT 委託必須同時提供 trigger_price 與 limit_price")
        if trail_pct is None or trail_pct <= ZERO:
            raise ValidationError("TRAIL_LMT 委託必須提供大於 0 的 trail_pct")
        reference_price = trigger_price

    if draft.outside_rth and draft.order_type in ("TRAIL", "TRAIL_LMT"):
        warnings.append(
            WarningItem(
                code="TRAIL_OUTSIDE_RTH_NOTE",
                message=(
                    f"{symbol} 追蹤單（{draft.order_type}）啟用盤前盤後標記，"
                    "請於實盤券商確認該單別於延長時段的觸發限制。"
                ),
            )
        )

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
        outside_rth=draft.outside_rth,
        source_lot_id=source_lot_id,
        grid_level=draft.grid_level,
        order_group_id=order_group_id,
        parent_order_id=parent_order_id,
        client_ref=client_ref,
        parent_client_ref=parent_client_ref,
        reference_price=reference_price,
        estimated_notional=estimated_notional,
        warnings=tuple(warnings),
        estimated_fee=estimated_fee,
    )


def validate_draft_batch(drafts: Sequence[OrderDraft]) -> list[NormalizedOrderDraft]:
    """Validate a non-empty batch of drafts including parent-child client_ref links."""
    if not drafts:
        raise ValidationError("至少須提供一筆委託草稿")

    normalized = [normalize_order_draft(item) for item in drafts]

    by_ref: dict[str, NormalizedOrderDraft] = {}
    for item in normalized:
        if item.client_ref is not None:
            if item.client_ref in by_ref:
                raise ValidationError(f"批次中存在重複的 client_ref：{item.client_ref}")
            by_ref[item.client_ref] = item

    for item in normalized:
        if item.parent_client_ref is not None:
            parent = by_ref.get(item.parent_client_ref)
            if parent is None:
                raise ValidationError(
                    f"找不到母單參照 parent_client_ref={item.parent_client_ref!r}"
                )
            if parent.symbol != item.symbol:
                raise ValidationError(f"子單標的 {item.symbol} 與母單標的 {parent.symbol} 不一致")
            # Detect cycles along parent_client_ref chain
            visited: set[str] = set()
            cursor: NormalizedOrderDraft | None = item
            while cursor is not None and cursor.parent_client_ref is not None:
                if cursor.parent_client_ref in visited:
                    raise ValidationError("父子單參照存在循環依賴")
                visited.add(cursor.parent_client_ref)
                cursor = by_ref.get(cursor.parent_client_ref)

    return normalized


class BrokerAdapter(Protocol):
    """Async broker interface designed for seamless IBKR (ib_async) integration in Milestone 4."""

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
        order_group_id: str | None = None,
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
