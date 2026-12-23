"""Holdings CRUD routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.dependencies import get_holdings_repo
from app.schemas.holdings import (
    AddLotResponse,
    DeleteHoldingResponse,
    HoldingResponse,
    HoldingsListResponse,
    LotMutationRequest,
    UpsertHoldingRequest,
)
from app.storage.holdings_store import (
    UNSET,
    HoldingsRepository,
    StoredHolding,
)

router = APIRouter(prefix="/holdings", tags=["holdings"])


def _to_holding_response(holding: StoredHolding) -> HoldingResponse:
    return HoldingResponse.model_validate(holding.to_dict())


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
        grid_step_pct=payload.grid_step_pct,
        trail_buffer_pct=payload.trail_buffer_pct,
        stop_limit_slippage_pct=payload.stop_limit_slippage_pct,
        max_depth_pct=payload.max_depth_pct,
        fee_preset=payload.fee_preset if "fee_preset" in provided_fields else UNSET,
        fee_per_share=payload.fee_per_share if "fee_per_share" in provided_fields else UNSET,
        fee_rate_pct=payload.fee_rate_pct if "fee_rate_pct" in provided_fields else UNSET,
        fee_min=payload.fee_min if "fee_min" in provided_fields else UNSET,
        fee_max_pct=payload.fee_max_pct if "fee_max_pct" in provided_fields else UNSET,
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
