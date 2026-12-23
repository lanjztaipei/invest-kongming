"""Async Human-in-the-Loop buy-only order review queue and broker execution routes."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, Query, Response

from app.brokers.base import (
    BrokerAdapter,
    OrderDraft,
    OrderPreview,
    OrderStatus,
    StoredOrder,
    validate_draft_batch,
)
from app.config import Settings
from app.core.decimal_utils import ZERO, fmt_price, fmt_ratio
from app.core.errors import ForbiddenError, ValidationError
from app.core.tws_basket_csv import TwsBasketOrderInput, render_tws_basket_csv
from app.dependencies import get_broker_adapter, get_clock, get_settings
from app.providers.base import Clock
from app.schemas.common import WarningSchema
from app.schemas.orders import (
    BrokerHealthResponse,
    ExportTwsCsvRequest,
    OrderDraftRequest,
    OrderIdsRequest,
    OrderPreviewItemSchema,
    OrderPreviewRequest,
    OrderPreviewResponse,
    OrderResponse,
    OrdersListResponse,
    QueueOrdersRequest,
    RejectOrderRequest,
    SimulateFillRequest,
    SubmitOrdersRequest,
    SubmitOrdersResponse,
)

router = APIRouter(prefix="/orders", tags=["orders"])


def _fmt_dt(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _to_order_draft(item: OrderDraftRequest) -> OrderDraft:
    return OrderDraft(
        symbol=item.symbol,
        side=item.side,
        order_type=item.order_type,
        source_kind=item.source_kind,
        shares=item.shares,
        trigger_price=item.trigger_price,
        stop_price=item.stop_price,
        limit_price=item.limit_price,
        trail_pct=item.trail_pct,
        grid_level=item.grid_level,
        estimated_fee=item.estimated_fee,
    )


def _to_preview_schema(preview: OrderPreview) -> OrderPreviewItemSchema:
    return OrderPreviewItemSchema(
        symbol=preview.symbol,
        side=preview.side,
        order_type=preview.order_type,
        source_kind=preview.source_kind,
        grid_level=preview.grid_level,
        shares=preview.shares,
        trigger_price=(
            fmt_price(preview.trigger_price) if preview.trigger_price is not None else None
        ),
        stop_price=fmt_price(preview.stop_price) if preview.stop_price is not None else None,
        limit_price=fmt_price(preview.limit_price) if preview.limit_price is not None else None,
        trail_pct=fmt_ratio(preview.trail_pct) if preview.trail_pct is not None else None,
        reference_price=fmt_price(preview.reference_price),
        estimated_notional=fmt_price(preview.estimated_notional),
        estimated_fee=fmt_price(preview.estimated_fee),
        warnings=[WarningSchema(code=w.code, message=w.message) for w in preview.warnings],
    )


def _to_order_response(order: StoredOrder) -> OrderResponse:
    return OrderResponse(
        id=order.id,
        broker_name=order.broker_name,
        broker_order_id=order.broker_order_id,
        idempotency_key=order.idempotency_key,
        symbol=order.symbol,
        side=order.side,
        order_type=order.order_type,
        source_kind=order.source_kind,
        grid_level=order.grid_level,
        shares=order.shares,
        trigger_price=(fmt_price(order.trigger_price) if order.trigger_price is not None else None),
        stop_price=fmt_price(order.stop_price) if order.stop_price is not None else None,
        limit_price=fmt_price(order.limit_price) if order.limit_price is not None else None,
        trail_pct=fmt_ratio(order.trail_pct) if order.trail_pct is not None else None,
        estimated_notional=(
            fmt_price(order.estimated_notional) if order.estimated_notional is not None else None
        ),
        estimated_fee=(fmt_price(order.estimated_fee) if order.estimated_fee is not None else None),
        status=order.status,
        filled_price=fmt_price(order.filled_price) if order.filled_price is not None else None,
        filled_shares=order.filled_shares,
        actual_fee=fmt_price(order.actual_fee) if order.actual_fee is not None else None,
        rejection_reason=order.rejection_reason,
        created_at=order.created_at.isoformat(),
        reviewed_at=_fmt_dt(order.reviewed_at),
        submitted_at=_fmt_dt(order.submitted_at),
        filled_at=_fmt_dt(order.filled_at),
        cancelled_at=_fmt_dt(order.cancelled_at),
        updated_at=order.updated_at.isoformat(),
    )


@router.get("/broker/health", response_model=BrokerHealthResponse)
async def get_broker_health(
    broker: BrokerAdapter = Depends(get_broker_adapter),
) -> BrokerHealthResponse:
    health = await broker.health_check()
    return BrokerHealthResponse(
        broker=health.broker,
        connected=health.connected,
        mode=health.mode,
        stage_only=health.stage_only,
        message=health.message,
    )


@router.post("/preview", response_model=OrderPreviewResponse)
async def preview_orders(
    payload: OrderPreviewRequest,
    broker: BrokerAdapter = Depends(get_broker_adapter),
) -> OrderPreviewResponse:
    drafts = [_to_order_draft(item) for item in payload.orders]
    previews = await broker.preview_orders(drafts)
    total_notional = sum((item.estimated_notional for item in previews), Decimal(ZERO))
    total_fee = sum((item.estimated_fee for item in previews), Decimal(ZERO))
    return OrderPreviewResponse(
        previews=[_to_preview_schema(item) for item in previews],
        total_estimated_notional=fmt_price(total_notional),
        total_estimated_fee=fmt_price(total_fee),
    )


@router.post("/queue", response_model=OrdersListResponse)
async def queue_orders(
    payload: QueueOrdersRequest,
    broker: BrokerAdapter = Depends(get_broker_adapter),
) -> OrdersListResponse:
    drafts = [_to_order_draft(item) for item in payload.orders]
    created = await broker.queue_orders(drafts, initial_status=payload.initial_status)
    return OrdersListResponse(orders=[_to_order_response(item) for item in created])


@router.post("/review", response_model=OrdersListResponse)
async def mark_orders_pending_review(
    payload: OrderIdsRequest,
    broker: BrokerAdapter = Depends(get_broker_adapter),
) -> OrdersListResponse:
    updated = await broker.mark_pending_review(payload.order_ids)
    return OrdersListResponse(orders=[_to_order_response(item) for item in updated])


@router.post("/submit", response_model=SubmitOrdersResponse)
async def submit_orders(
    payload: SubmitOrdersRequest,
    broker: BrokerAdapter = Depends(get_broker_adapter),
) -> SubmitOrdersResponse:
    result = await broker.submit_orders(
        payload.order_ids,
        idempotency_key=payload.idempotency_key,
    )
    return SubmitOrdersResponse(
        idempotency_key=result.idempotency_key,
        idempotent_replay=result.idempotent_replay,
        orders=[_to_order_response(item) for item in result.orders],
    )


@router.post("/export-tws-csv")
async def export_tws_basket_csv(
    payload: ExportTwsCsvRequest,
    clock: Clock = Depends(get_clock),
    broker: BrokerAdapter = Depends(get_broker_adapter),
) -> Response:
    has_orders = payload.orders is not None
    has_ids = payload.order_ids is not None
    if has_orders == has_ids:
        raise ValidationError("請擇一提供 orders 或 order_ids 以匯出 TWS Basket CSV")

    csv_inputs: list[TwsBasketOrderInput] = []
    if payload.orders is not None:
        normalized = validate_draft_batch([_to_order_draft(item) for item in payload.orders])
        for item in normalized:
            csv_inputs.append(
                TwsBasketOrderInput(
                    symbol=item.symbol,
                    order_type=item.order_type,
                    shares=item.shares,
                    trigger_price=item.trigger_price,
                    stop_price=item.stop_price,
                    limit_price=item.limit_price,
                    trail_pct=item.trail_pct,
                )
            )
    else:
        assert payload.order_ids is not None
        if not payload.order_ids:
            raise ValidationError("order_ids 不可為空")
        seen_ids: set[str] = set()
        for raw_id in payload.order_ids:
            oid = raw_id.strip()
            if not oid:
                raise ValidationError("order_ids 不可包含空字串")
            if oid in seen_ids:
                raise ValidationError(f"order_ids 包含重複編號：{oid}")
            seen_ids.add(oid)
            stored = await broker.get_order(oid)
            csv_inputs.append(
                TwsBasketOrderInput(
                    symbol=stored.symbol,
                    order_type=stored.order_type,
                    shares=stored.shares,
                    trigger_price=stored.trigger_price,
                    stop_price=stored.stop_price,
                    limit_price=stored.limit_price,
                    trail_pct=stored.trail_pct,
                )
            )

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


@router.get("", response_model=OrdersListResponse)
async def list_orders(
    symbol: str | None = Query(default=None),
    status: OrderStatus | None = Query(default=None),
    broker: BrokerAdapter = Depends(get_broker_adapter),
) -> OrdersListResponse:
    orders = await broker.list_orders(
        symbol=symbol,
        status=status,
    )
    return OrdersListResponse(orders=[_to_order_response(item) for item in orders])


@router.get("/{order_id}", response_model=OrderResponse)
async def get_order(
    order_id: str,
    broker: BrokerAdapter = Depends(get_broker_adapter),
) -> OrderResponse:
    order = await broker.get_order(order_id)
    return _to_order_response(order)


@router.post("/{order_id}/cancel", response_model=OrderResponse)
async def cancel_order(
    order_id: str,
    broker: BrokerAdapter = Depends(get_broker_adapter),
) -> OrderResponse:
    order = await broker.cancel_order(order_id)
    return _to_order_response(order)


@router.post("/{order_id}/reject", response_model=OrderResponse)
async def reject_order(
    order_id: str,
    payload: RejectOrderRequest,
    broker: BrokerAdapter = Depends(get_broker_adapter),
) -> OrderResponse:
    order = await broker.reject_order(order_id, reason=payload.reason)
    return _to_order_response(order)


@router.post("/{order_id}/simulate-fill", response_model=OrderResponse)
async def simulate_fill_order(
    order_id: str,
    payload: SimulateFillRequest | None = None,
    settings: Settings = Depends(get_settings),
    broker: BrokerAdapter = Depends(get_broker_adapter),
) -> OrderResponse:
    if settings.app_mode != "demo":
        raise ForbiddenError("模擬成交僅於 demo 模式下啟用", code="DEMO_MODE_ONLY")
    req = payload or SimulateFillRequest()
    order = await broker.simulate_fill(
        order_id,
        filled_price=req.filled_price,
        filled_shares=req.filled_shares,
        actual_fee=req.actual_fee,
    )
    return _to_order_response(order)


@router.post("/{order_id}/simulate-cancel", response_model=OrderResponse)
async def simulate_cancel_order(
    order_id: str,
    settings: Settings = Depends(get_settings),
    broker: BrokerAdapter = Depends(get_broker_adapter),
) -> OrderResponse:
    if settings.app_mode != "demo":
        raise ForbiddenError("模擬撤單僅於 demo 模式下啟用", code="DEMO_MODE_ONLY")
    order = await broker.simulate_cancel(order_id)
    return _to_order_response(order)
