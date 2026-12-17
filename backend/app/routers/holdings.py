"""Holdings CRUD, grid lot settlement, and per-symbol settlement ledger routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.core.decimal_utils import fmt_price, fmt_ratio
from app.dependencies import get_holdings_repo
from app.schemas.holdings import (
    AddLotResponse,
    DeleteHoldingResponse,
    HoldingResponse,
    HoldingSettlementsResponse,
    HoldingsListResponse,
    LotMutationRequest,
    SettleLotRequest,
    SettleLotResponse,
    SettlementRecordSchema,
    SettlementSummarySchema,
    SymbolFeeSummarySchema,
    UpsertHoldingRequest,
)
from app.storage.holdings_store import (
    UNSET,
    HoldingsRepository,
    StoredHolding,
    StoredSettlementRecord,
    SymbolFeeSummary,
)

router = APIRouter(prefix="/holdings", tags=["holdings"])


def _to_holding_response(holding: StoredHolding) -> HoldingResponse:
    return HoldingResponse.model_validate(holding.to_dict())


def to_settlement_record_schema(record: StoredSettlementRecord) -> SettlementRecordSchema:
    return SettlementRecordSchema(
        id=record.id,
        symbol=record.symbol,
        source_lot_id=record.source_lot_id,
        entry_price=fmt_price(record.entry_price),
        exit_price=fmt_price(record.exit_price),
        shares=record.shares,
        sell_shares=record.sell_shares,
        retain_shares=record.retain_shares,
        gross_gain=fmt_price(record.gross_gain),
        buy_fee=fmt_price(record.buy_fee),
        sell_fee=fmt_price(record.sell_fee),
        total_fee=fmt_price(record.total_fee),
        net_gain=fmt_price(record.net_gain),
        fee_drag_pct=(fmt_ratio(record.fee_drag_pct) if record.fee_drag_pct is not None else None),
        filled_at=record.filled_at,
        settled_at=record.settled_at.isoformat(),
        note=record.note,
    )


def to_symbol_fee_summary_schema(summary: SymbolFeeSummary) -> SymbolFeeSummarySchema:
    return SymbolFeeSummarySchema(
        symbol=summary.symbol,
        fee_preset=summary.fee_preset,
        settlement_count=summary.settlement_count,
        gross_realized_profit=fmt_price(summary.gross_realized_profit),
        realized_fees=fmt_price(summary.realized_fees),
        open_buy_fees=fmt_price(summary.open_buy_fees),
        total_fees_paid=fmt_price(summary.total_fees_paid),
        net_realized_profit=fmt_price(summary.net_realized_profit),
        realized_fee_drag_pct=(
            fmt_ratio(summary.realized_fee_drag_pct)
            if summary.realized_fee_drag_pct is not None
            else None
        ),
    )


@router.get("", response_model=HoldingsListResponse)
def list_holdings(
    repo: HoldingsRepository = Depends(get_holdings_repo),
) -> HoldingsListResponse:
    return HoldingsListResponse(symbols=repo.list_symbols())


@router.get("/{symbol}", response_model=HoldingResponse)
def get_holding(
    symbol: str,
    repo: HoldingsRepository = Depends(get_holdings_repo),
) -> HoldingResponse:
    return _to_holding_response(repo.get(symbol))


@router.get("/{symbol}/settlements", response_model=HoldingSettlementsResponse)
def list_holding_settlements(
    symbol: str,
    repo: HoldingsRepository = Depends(get_holdings_repo),
) -> HoldingSettlementsResponse:
    summary, records = repo.list_settlements(symbol)
    return HoldingSettlementsResponse(
        symbol=summary.symbol,
        summary=to_symbol_fee_summary_schema(summary),
        settlements=[to_settlement_record_schema(item) for item in records],
    )


@router.put("/{symbol}", response_model=HoldingResponse)
def upsert_holding(
    symbol: str,
    payload: UpsertHoldingRequest,
    repo: HoldingsRepository = Depends(get_holdings_repo),
) -> HoldingResponse:
    provided_fields = payload.model_fields_set
    holding = repo.upsert_params(
        symbol,
        budget=payload.budget,
        initial_price=payload.initial_price,
        base_ratio=payload.base_ratio,
        grid_step_atr_mult=payload.grid_step_atr_mult,
        trail_buffer_atr_mult=payload.trail_buffer_atr_mult,
        stop_limit_slippage_atr_mult=payload.stop_limit_slippage_atr_mult,
        take_profit_atr_mult=payload.take_profit_atr_mult,
        max_depth_atr_mult=payload.max_depth_atr_mult,
        realized_profit=(
            payload.realized_profit if "realized_profit" in provided_fields else UNSET
        ),
        realized_fees=payload.realized_fees if "realized_fees" in provided_fields else UNSET,
        base_profit_pool=(
            payload.base_profit_pool if "base_profit_pool" in provided_fields else UNSET
        ),
        fee_preset=payload.fee_preset if "fee_preset" in provided_fields else UNSET,
        fee_per_share=payload.fee_per_share if "fee_per_share" in provided_fields else UNSET,
        fee_rate_pct=payload.fee_rate_pct if "fee_rate_pct" in provided_fields else UNSET,
        fee_min=payload.fee_min if "fee_min" in provided_fields else UNSET,
        fee_max_pct=payload.fee_max_pct if "fee_max_pct" in provided_fields else UNSET,
        atr_14_pct=payload.atr_14_pct if "atr_14_pct" in provided_fields else UNSET,
        atr_50_pct=payload.atr_50_pct if "atr_50_pct" in provided_fields else UNSET,
        atr_source=payload.atr_source if "atr_source" in provided_fields else UNSET,
        atr_date=payload.atr_date if "atr_date" in provided_fields else UNSET,
    )
    return _to_holding_response(holding)


@router.delete("/{symbol}", response_model=DeleteHoldingResponse)
def delete_holding(
    symbol: str,
    repo: HoldingsRepository = Depends(get_holdings_repo),
) -> DeleteHoldingResponse:
    normalized_symbol = symbol.upper()
    repo.delete_symbol(normalized_symbol)
    return DeleteHoldingResponse(deleted=True, symbol=normalized_symbol)


@router.post("/{symbol}/lots", response_model=AddLotResponse)
def add_lot(
    symbol: str,
    payload: LotMutationRequest,
    repo: HoldingsRepository = Depends(get_holdings_repo),
) -> AddLotResponse:
    lot_id, holding = repo.add_lot(
        symbol,
        lot_type=payload.type,
        price=payload.price,
        shares=payload.shares,
        buy_fee=payload.buy_fee,
        filled_at=payload.filled_at,
        note=payload.note,
    )
    return AddLotResponse(id=lot_id, holding=_to_holding_response(holding))


@router.put("/{symbol}/lots/{lot_id}", response_model=HoldingResponse)
def update_lot(
    symbol: str,
    lot_id: str,
    payload: LotMutationRequest,
    repo: HoldingsRepository = Depends(get_holdings_repo),
) -> HoldingResponse:
    holding = repo.update_lot(
        symbol,
        lot_id,
        lot_type=payload.type,
        price=payload.price,
        shares=payload.shares,
        buy_fee=payload.buy_fee,
        filled_at=payload.filled_at,
        note=payload.note,
    )
    return _to_holding_response(holding)


@router.delete("/{symbol}/lots/{lot_id}", response_model=HoldingResponse)
def delete_lot(
    symbol: str,
    lot_id: str,
    repo: HoldingsRepository = Depends(get_holdings_repo),
) -> HoldingResponse:
    holding = repo.delete_lot(symbol, lot_id)
    return _to_holding_response(holding)


@router.post("/{symbol}/lots/{lot_id}/settle", response_model=SettleLotResponse)
def settle_lot(
    symbol: str,
    lot_id: str,
    payload: SettleLotRequest,
    repo: HoldingsRepository = Depends(get_holdings_repo),
) -> SettleLotResponse:
    summary, holding = repo.settle_lot(
        symbol,
        lot_id,
        exit_price=payload.exit_price,
        retain_shares=payload.retain_shares,
        exit_fee=payload.exit_fee,
        note=payload.note,
    )
    return SettleLotResponse(
        settlement=SettlementSummarySchema(
            settlement_id=summary.settlement_id,
            lot_id=summary.lot_id,
            exit_price=fmt_price(summary.exit_price),
            realized_gain=fmt_price(summary.realized_gain),
            gross_gain=fmt_price(summary.gross_gain),
            buy_fee=fmt_price(summary.buy_fee),
            sell_fee=fmt_price(summary.sell_fee),
            total_fee=fmt_price(summary.total_fee),
            net_gain=fmt_price(summary.net_gain),
            fee_drag_pct=(
                fmt_ratio(summary.fee_drag_pct) if summary.fee_drag_pct is not None else None
            ),
            retain_shares=summary.retain_shares,
            sell_shares=summary.sell_shares,
            realized_profit=fmt_price(summary.realized_profit),
            realized_fees=fmt_price(summary.realized_fees),
            base_profit_pool=fmt_price(summary.base_profit_pool),
        ),
        holding=_to_holding_response(holding),
    )
