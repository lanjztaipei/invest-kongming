"""Cross-symbol portfolio settlement and fee statistics routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.core.decimal_utils import fmt_price, fmt_ratio
from app.dependencies import get_holdings_repo
from app.routers.holdings import to_settlement_record_schema, to_symbol_fee_summary_schema
from app.schemas.holdings import PortfolioFeeSummaryResponse
from app.storage.holdings_store import HoldingsRepository

router = APIRouter(prefix="/settlements", tags=["settlements"])


@router.get("/summary", response_model=PortfolioFeeSummaryResponse)
def get_portfolio_fee_summary(
    recent_limit: int = Query(default=50, ge=1, le=200),
    repo: HoldingsRepository = Depends(get_holdings_repo),
) -> PortfolioFeeSummaryResponse:
    summary = repo.get_portfolio_fee_summary(recent_limit=recent_limit)
    return PortfolioFeeSummaryResponse(
        symbol_count=summary.symbol_count,
        settlement_count=summary.settlement_count,
        total_gross_realized_profit=fmt_price(summary.total_gross_realized_profit),
        total_realized_fees=fmt_price(summary.total_realized_fees),
        total_open_buy_fees=fmt_price(summary.total_open_buy_fees),
        total_fees_paid=fmt_price(summary.total_fees_paid),
        total_net_realized_profit=fmt_price(summary.total_net_realized_profit),
        overall_realized_fee_drag_pct=(
            fmt_ratio(summary.overall_realized_fee_drag_pct)
            if summary.overall_realized_fee_drag_pct is not None
            else None
        ),
        by_symbol=[to_symbol_fee_summary_schema(item) for item in summary.by_symbol],
        recent_settlements=[
            to_settlement_record_schema(item) for item in summary.recent_settlements
        ],
    )
