"""Market data & ATR route."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from app.config import Settings
from app.core.decimal_utils import fmt_price, fmt_ratio
from app.core.rate_limit import SlidingWindowRateLimiter, get_client_ip
from app.dependencies import get_market_provider, get_rate_limiter, get_settings
from app.providers.base import MarketDataResult, MarketDataService
from app.schemas.common import WarningSchema
from app.schemas.market import MarketDataResponse

router = APIRouter(prefix="/market", tags=["market"])


def _to_market_response(result: MarketDataResult) -> MarketDataResponse:
    return MarketDataResponse(
        symbol=result.symbol,
        trading_date=result.trading_date.isoformat(),
        close=fmt_price(result.close),
        atr_14_pct=fmt_ratio(result.atr_14_pct),
        atr_50_pct=fmt_ratio(result.atr_50_pct),
        cache_hit=result.cache_hit,
        warnings=[WarningSchema(code=w.code, message=w.message) for w in result.warnings],
    )


@router.get("/{symbol}", response_model=MarketDataResponse | None)
def get_market(
    symbol: str,
    request: Request,
    cache_only: bool = Query(default=False),
    provider: MarketDataService = Depends(get_market_provider),
    settings: Settings = Depends(get_settings),
    rate_limiter: SlidingWindowRateLimiter | None = Depends(get_rate_limiter),
) -> MarketDataResponse | None:
    if cache_only:
        cached = provider.get_cached_market_data(symbol)
        return _to_market_response(cached) if cached is not None else None

    if rate_limiter is not None:
        client_ip = get_client_ip(request)
        rate_limiter.enforce(
            "market",
            client_ip,
            limit=settings.rate_limit_market_per_window,
            message="行情查詢過於頻繁，請稍後再試",
        )

    result = provider.get_market_data(symbol)
    return _to_market_response(result)
