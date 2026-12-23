"""PostgreSQL-backed async MockBrokerAdapter implementing buy-only Human-in-the-Loop workflow."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Sequence
from decimal import Decimal
from typing import cast

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.brokers.base import (
    CANCELLABLE_STATUSES,
    REJECTABLE_STATUSES,
    VALID_ORDER_STATUSES,
    BrokerHealth,
    BrokerName,
    NormalizedOrderDraft,
    OrderDraft,
    OrderPreview,
    OrderSide,
    OrderSourceKind,
    OrderStatus,
    OrderSubmissionResult,
    OrderType,
    QueueInitialStatus,
    StoredOrder,
    validate_draft_batch,
)
from app.core.decimal_utils import ZERO, round_price
from app.core.errors import (
    IdempotencyConflictError,
    NotFoundError,
    OrderStateError,
    QuotaExceededError,
    ValidationError,
)
from app.core.fees import FeePreset, FeeSchedule, estimate_order_fee, validate_fee_amount
from app.core.strategy import validate_symbol
from app.db.models import HoldingModel, OrderModel, OrderSubmissionModel
from app.providers.base import Clock, SystemClock
from app.storage.holdings_store import DEFAULT_SESSION_ID


def _row_to_stored_order(row: OrderModel) -> StoredOrder:
    return StoredOrder(
        id=row.id,
        broker_name=cast(BrokerName, row.broker_name),
        broker_order_id=row.broker_order_id,
        idempotency_key=row.idempotency_key,
        symbol=row.symbol,
        side=cast(OrderSide, row.side),
        order_type=cast(OrderType, row.order_type),
        source_kind=cast(OrderSourceKind, row.source_kind),
        grid_level=row.grid_level,
        shares=row.shares,
        trigger_price=row.trigger_price,
        stop_price=row.stop_price,
        limit_price=row.limit_price,
        trail_pct=row.trail_pct,
        estimated_notional=row.estimated_notional,
        estimated_fee=row.estimated_fee,
        status=cast(OrderStatus, row.status),
        filled_price=row.filled_price,
        filled_shares=row.filled_shares,
        actual_fee=row.actual_fee,
        rejection_reason=row.rejection_reason,
        created_at=row.created_at,
        reviewed_at=row.reviewed_at,
        submitted_at=row.submitted_at,
        filled_at=row.filled_at,
        cancelled_at=row.cancelled_at,
        updated_at=row.updated_at,
    )


def _default_fill_price(row: OrderModel) -> Decimal:
    if row.order_type == "STP_LMT":
        candidates = (row.stop_price, row.limit_price, row.trigger_price)
    else:
        candidates = (row.limit_price, row.stop_price, row.trigger_price)
    for candidate in candidates:
        if candidate is not None:
            return round_price(candidate)
    raise ValidationError(f"訂單 {row.id} 缺乏可用參考價格，請手動指定 filled_price")


def _validate_order_id_list(order_ids: Sequence[str]) -> list[str]:
    if not order_ids:
        raise ValidationError("order_ids 不可為空")
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw_id in order_ids:
        oid = raw_id.strip()
        if not oid:
            raise ValidationError("order_ids 不可包含空字串")
        if oid in seen:
            raise ValidationError(f"order_ids 包含重複編號：{oid}")
        seen.add(oid)
        cleaned.append(oid)
    return cleaned


class MockBrokerAdapter:
    """Async mock broker backed by PostgreSQL with session isolation and idempotency."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        *,
        session_id: str = DEFAULT_SESSION_ID,
        clock: Clock | None = None,
        max_orders: int | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._session_id = session_id
        self._clock: Clock = clock or SystemClock()
        self._max_orders = max_orders

    @property
    def broker_name(self) -> BrokerName:
        return "mock"

    async def health_check(self) -> BrokerHealth:
        return BrokerHealth(
            broker="mock",
            connected=True,
            mode="mock",
            stage_only=False,
            message="MockBrokerAdapter 已就緒（模擬券商，不會送出真實委託）",
        )

    def _load_fee_schedules_by_symbol(
        self, db: Session, symbols: set[str]
    ) -> dict[str, FeeSchedule]:
        if not symbols:
            return {}
        rows = db.scalars(
            select(HoldingModel).where(
                HoldingModel.session_id == self._session_id,
                HoldingModel.symbol.in_(symbols),
            )
        ).all()
        return {
            row.symbol: FeeSchedule(
                preset=cast(FeePreset, row.fee_preset),
                per_share=row.fee_per_share,
                rate_pct=row.fee_rate_pct,
                min_fee=row.fee_min,
                max_pct=row.fee_max_pct,
            )
            for row in rows
        }

    def _resolve_draft_estimated_fee(
        self,
        item: NormalizedOrderDraft,
        schedules_by_symbol: dict[str, FeeSchedule],
    ) -> Decimal:
        if item.estimated_fee is not None:
            return item.estimated_fee
        schedule = schedules_by_symbol.get(item.symbol)
        if schedule is None:
            return Decimal("0.00")
        return estimate_order_fee(
            shares=item.shares,
            price=item.reference_price,
            schedule=schedule,
        )

    def _preview_orders_sync(self, normalized: list[NormalizedOrderDraft]) -> list[OrderPreview]:
        symbols_needing_schedule = {
            item.symbol for item in normalized if item.estimated_fee is None
        }
        schedules: dict[str, FeeSchedule] = {}
        if symbols_needing_schedule:
            with self._session_factory() as db:
                schedules = self._load_fee_schedules_by_symbol(db, symbols_needing_schedule)
        return [
            OrderPreview(
                symbol=item.symbol,
                side=item.side,
                order_type=item.order_type,
                source_kind=item.source_kind,
                grid_level=item.grid_level,
                shares=item.shares,
                trigger_price=item.trigger_price,
                stop_price=item.stop_price,
                limit_price=item.limit_price,
                trail_pct=item.trail_pct,
                reference_price=item.reference_price,
                estimated_notional=item.estimated_notional,
                warnings=item.warnings,
                estimated_fee=self._resolve_draft_estimated_fee(item, schedules),
            )
            for item in normalized
        ]

    async def preview_orders(self, drafts: Sequence[OrderDraft]) -> list[OrderPreview]:
        normalized = validate_draft_batch(drafts)
        return await asyncio.to_thread(self._preview_orders_sync, normalized)

    def _queue_orders_sync(
        self,
        normalized: list[NormalizedOrderDraft],
        initial_status: QueueInitialStatus,
    ) -> list[StoredOrder]:
        if initial_status not in ("draft", "pending_review"):
            raise ValidationError("initial_status 僅能為 'draft' 或 'pending_review'")

        now = self._clock.now()
        with self._session_factory() as db:
            if self._max_orders is not None:
                current_orders = (
                    db.scalar(
                        select(func.count(OrderModel.id)).where(
                            OrderModel.session_id == self._session_id
                        )
                    )
                    or 0
                )
                if current_orders + len(normalized) > self._max_orders:
                    raise QuotaExceededError(
                        f"Demo 模式每個 Session 最多僅支援 {self._max_orders} 筆訂單紀錄，"
                        "請先重置範例資料"
                    )

            symbols_needing_schedule = {
                item.symbol for item in normalized if item.estimated_fee is None
            }
            schedules_by_symbol = self._load_fee_schedules_by_symbol(db, symbols_needing_schedule)

            created_rows: list[OrderModel] = []
            for item in normalized:
                row = OrderModel(
                    id=str(uuid.uuid4()),
                    session_id=self._session_id,
                    broker_name=self.broker_name,
                    broker_order_id=None,
                    idempotency_key=None,
                    symbol=item.symbol,
                    side=item.side,
                    order_type=item.order_type,
                    source_kind=item.source_kind,
                    grid_level=item.grid_level,
                    shares=item.shares,
                    trigger_price=item.trigger_price,
                    stop_price=item.stop_price,
                    limit_price=item.limit_price,
                    trail_pct=item.trail_pct,
                    estimated_notional=item.estimated_notional,
                    estimated_fee=self._resolve_draft_estimated_fee(item, schedules_by_symbol),
                    status=initial_status,
                    filled_price=None,
                    filled_shares=None,
                    actual_fee=None,
                    rejection_reason=None,
                    created_at=now,
                    reviewed_at=None,
                    submitted_at=None,
                    filled_at=None,
                    cancelled_at=None,
                    updated_at=now,
                )
                db.add(row)
                created_rows.append(row)

            db.commit()
            return [_row_to_stored_order(row) for row in created_rows]

    async def queue_orders(
        self,
        drafts: Sequence[OrderDraft],
        *,
        initial_status: QueueInitialStatus = "pending_review",
    ) -> list[StoredOrder]:
        normalized = validate_draft_batch(drafts)
        return await asyncio.to_thread(self._queue_orders_sync, normalized, initial_status)

    def _mark_pending_review_sync(self, order_ids: list[str]) -> list[StoredOrder]:
        now = self._clock.now()
        with self._session_factory() as db:
            rows = list(
                db.scalars(
                    select(OrderModel)
                    .where(
                        OrderModel.session_id == self._session_id,
                        OrderModel.id.in_(order_ids),
                    )
                    .with_for_update()
                ).all()
            )
            by_id = {row.id: row for row in rows}
            for oid in order_ids:
                if oid not in by_id:
                    raise NotFoundError(f"找不到訂單編號 {oid}")
                row = by_id[oid]
                if row.status != "draft":
                    raise OrderStateError(
                        f"訂單 {oid} 目前狀態為 {row.status}，僅 draft 狀態可移入待審清單"
                    )

            for oid in order_ids:
                row = by_id[oid]
                row.status = "pending_review"
                row.updated_at = now

            db.commit()
            return [_row_to_stored_order(by_id[oid]) for oid in order_ids]

    async def mark_pending_review(self, order_ids: Sequence[str]) -> list[StoredOrder]:
        cleaned_ids = _validate_order_id_list(order_ids)
        return await asyncio.to_thread(self._mark_pending_review_sync, cleaned_ids)

    def _resolve_existing_submission(
        self,
        db: Session,
        order_ids: list[str],
        idempotency_key: str,
    ) -> OrderSubmissionResult:
        existing_rows = list(
            db.scalars(
                select(OrderModel)
                .where(
                    OrderModel.session_id == self._session_id,
                    OrderModel.idempotency_key == idempotency_key,
                )
                .order_by(OrderModel.created_at, OrderModel.id)
            ).all()
        )
        existing_by_id = {row.id: row for row in existing_rows}
        if set(existing_by_id.keys()) != set(order_ids):
            raise IdempotencyConflictError(
                f"idempotency_key {idempotency_key!r} 已用於不同的訂單組合，禁止重複使用"
            )
        return OrderSubmissionResult(
            idempotency_key=idempotency_key,
            idempotent_replay=True,
            orders=tuple(_row_to_stored_order(existing_by_id[oid]) for oid in order_ids),
        )

    def _submit_orders_sync(
        self,
        order_ids: list[str],
        idempotency_key: str,
    ) -> OrderSubmissionResult:
        now = self._clock.now()
        with self._session_factory() as db:
            existing_guard = db.get(
                OrderSubmissionModel,
                {"session_id": self._session_id, "idempotency_key": idempotency_key},
            )
            if existing_guard is not None:
                return self._resolve_existing_submission(db, order_ids, idempotency_key)

            rows = list(
                db.scalars(
                    select(OrderModel)
                    .where(
                        OrderModel.session_id == self._session_id,
                        OrderModel.id.in_(order_ids),
                    )
                    .with_for_update()
                ).all()
            )
            by_id = {row.id: row for row in rows}
            for oid in order_ids:
                if oid not in by_id:
                    raise NotFoundError(f"找不到訂單編號 {oid}")
                row = by_id[oid]
                if row.status != "pending_review":
                    raise OrderStateError(
                        f"訂單 {oid} 目前狀態為 {row.status}，僅 pending_review 狀態可送出"
                    )

            db.add(
                OrderSubmissionModel(
                    session_id=self._session_id,
                    idempotency_key=idempotency_key,
                    created_at=now,
                )
            )
            try:
                db.flush()
            except IntegrityError:
                db.rollback()
                return self._resolve_existing_submission(db, order_ids, idempotency_key)

            for oid in order_ids:
                row = by_id[oid]
                row.status = "submitted"
                row.broker_name = self.broker_name
                row.broker_order_id = f"MOCK-{uuid.uuid4().hex[:12].upper()}"
                row.idempotency_key = idempotency_key
                row.reviewed_at = row.reviewed_at or now
                row.submitted_at = now
                row.updated_at = now

            db.commit()
            return OrderSubmissionResult(
                idempotency_key=idempotency_key,
                idempotent_replay=False,
                orders=tuple(_row_to_stored_order(by_id[oid]) for oid in order_ids),
            )

    async def submit_orders(
        self,
        order_ids: Sequence[str],
        *,
        idempotency_key: str,
    ) -> OrderSubmissionResult:
        cleaned_ids = _validate_order_id_list(order_ids)
        clean_key = idempotency_key.strip()
        if not clean_key or len(clean_key) > 128:
            raise ValidationError("idempotency_key 必須為 1～128 字元的非空字串")
        return await asyncio.to_thread(self._submit_orders_sync, cleaned_ids, clean_key)

    def _list_orders_sync(
        self,
        symbol: str | None,
        status: OrderStatus | None,
    ) -> list[StoredOrder]:
        stmt = select(OrderModel).where(OrderModel.session_id == self._session_id)
        if symbol is not None:
            normalized_symbol = validate_symbol(symbol)
            stmt = stmt.where(OrderModel.symbol == normalized_symbol)
        if status is not None:
            if status not in VALID_ORDER_STATUSES:
                raise ValidationError(f"不支援的訂單狀態篩選：{status}")
            stmt = stmt.where(OrderModel.status == status)

        stmt = stmt.order_by(OrderModel.created_at.desc(), OrderModel.id.asc())
        with self._session_factory() as db:
            rows = db.scalars(stmt).all()
            return [_row_to_stored_order(row) for row in rows]

    async def list_orders(
        self,
        *,
        symbol: str | None = None,
        status: OrderStatus | None = None,
    ) -> list[StoredOrder]:
        return await asyncio.to_thread(self._list_orders_sync, symbol, status)

    def _get_order_sync(self, order_id: str) -> StoredOrder:
        with self._session_factory() as db:
            row = db.scalar(
                select(OrderModel).where(
                    OrderModel.session_id == self._session_id,
                    OrderModel.id == order_id,
                )
            )
            if row is None:
                raise NotFoundError(f"找不到訂單編號 {order_id}")
            return _row_to_stored_order(row)

    async def get_order(self, order_id: str) -> StoredOrder:
        return await asyncio.to_thread(self._get_order_sync, order_id)

    def _cancel_order_sync(self, order_id: str, *, require_submitted: bool) -> StoredOrder:
        now = self._clock.now()
        with self._session_factory() as db:
            row = db.scalar(
                select(OrderModel)
                .where(
                    OrderModel.session_id == self._session_id,
                    OrderModel.id == order_id,
                )
                .with_for_update()
            )
            if row is None:
                raise NotFoundError(f"找不到訂單編號 {order_id}")

            if require_submitted:
                if row.status != "submitted":
                    raise OrderStateError(
                        f"訂單 {order_id} 目前狀態為 {row.status}，僅 submitted 狀態可模擬撤單"
                    )
            elif row.status not in CANCELLABLE_STATUSES:
                raise OrderStateError(f"訂單 {order_id} 目前狀態為 {row.status}，無法撤單")

            row.status = "cancelled"
            row.cancelled_at = now
            row.updated_at = now
            db.commit()
            return _row_to_stored_order(row)

    async def cancel_order(self, order_id: str) -> StoredOrder:
        return await asyncio.to_thread(self._cancel_order_sync, order_id, require_submitted=False)

    async def simulate_cancel(self, order_id: str) -> StoredOrder:
        return await asyncio.to_thread(self._cancel_order_sync, order_id, require_submitted=True)

    def _reject_order_sync(self, order_id: str, reason: str) -> StoredOrder:
        clean_reason = reason.strip()
        if not clean_reason:
            raise ValidationError("rejection_reason 不可為空")
        now = self._clock.now()
        with self._session_factory() as db:
            row = db.scalar(
                select(OrderModel)
                .where(
                    OrderModel.session_id == self._session_id,
                    OrderModel.id == order_id,
                )
                .with_for_update()
            )
            if row is None:
                raise NotFoundError(f"找不到訂單編號 {order_id}")
            if row.status not in REJECTABLE_STATUSES:
                raise OrderStateError(f"訂單 {order_id} 目前狀態為 {row.status}，無法退回或拒單")

            row.status = "rejected"
            row.rejection_reason = clean_reason
            row.reviewed_at = row.reviewed_at or now
            row.updated_at = now
            db.commit()
            return _row_to_stored_order(row)

    async def reject_order(self, order_id: str, *, reason: str) -> StoredOrder:
        return await asyncio.to_thread(self._reject_order_sync, order_id, reason)

    def _simulate_fill_sync(
        self,
        order_id: str,
        filled_price: Decimal | None,
        filled_shares: int | None,
        actual_fee: Decimal | None,
    ) -> StoredOrder:
        if filled_price is not None and (not filled_price.is_finite() or filled_price <= ZERO):
            raise ValidationError("filled_price 必須大於 0")
        validated_actual_fee = (
            validate_fee_amount(actual_fee, "actual_fee") if actual_fee is not None else None
        )
        now = self._clock.now()
        with self._session_factory() as db:
            row = db.scalar(
                select(OrderModel)
                .where(
                    OrderModel.session_id == self._session_id,
                    OrderModel.id == order_id,
                )
                .with_for_update()
            )
            if row is None:
                raise NotFoundError(f"找不到訂單編號 {order_id}")
            if row.status != "submitted":
                raise OrderStateError(
                    f"訂單 {order_id} 目前狀態為 {row.status}，僅 submitted 狀態可模擬成交"
                )

            effective_shares = row.shares if filled_shares is None else filled_shares
            if (
                isinstance(effective_shares, bool)
                or not isinstance(effective_shares, int)
                or effective_shares < 1
                or effective_shares > row.shares
            ):
                raise ValidationError(f"filled_shares 必須為 1～{row.shares} 的整數")

            effective_price = (
                round_price(filled_price) if filled_price is not None else _default_fill_price(row)
            )
            if validated_actual_fee is not None:
                resolved_actual_fee = validated_actual_fee
            elif row.estimated_fee is not None:
                resolved_actual_fee = row.estimated_fee
            else:
                schedules = self._load_fee_schedules_by_symbol(db, {row.symbol})
                schedule = schedules.get(row.symbol)
                resolved_actual_fee = (
                    estimate_order_fee(
                        shares=effective_shares,
                        price=effective_price,
                        schedule=schedule,
                    )
                    if schedule is not None
                    else Decimal("0.00")
                )
            row.status = "filled"
            row.filled_price = effective_price
            row.filled_shares = effective_shares
            row.actual_fee = resolved_actual_fee
            row.filled_at = now
            row.updated_at = now
            db.commit()
            return _row_to_stored_order(row)

    async def simulate_fill(
        self,
        order_id: str,
        *,
        filled_price: Decimal | None = None,
        filled_shares: int | None = None,
        actual_fee: Decimal | None = None,
    ) -> StoredOrder:
        return await asyncio.to_thread(
            self._simulate_fill_sync, order_id, filled_price, filled_shares, actual_fee
        )
