"""Market data & ATR route."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from app.config import Settings
from app.core.decimal_utils import fmt_price, fmt_ratio
from app.core.rate_limit import SlidingWindowRateLimiter, get_client_ip
from app.dependencies import get_market_provider, get_rate_limiter, get_settings
from app.providers.base import MarketDataService
from app.schemas.common import WarningSchema
from app.schemas.market import MarketDataResponse

router = APIRouter(prefix="/market", tags=["market"])


@router.get("/{symbol}", response_model=MarketDataResponse)
def get_market(
    symbol: str,
    request: Request,
    force_refresh: bool = Query(default=False),
    provider: MarketDataService = Depends(get_market_provider),
    settings: Settings = Depends(get_settings),
    rate_limiter: SlidingWindowRateLimiter | None = Depends(get_rate_limiter),
) -> MarketDataResponse:
    if rate_limiter is not None:
        client_ip = get_client_ip(request)
        if force_refresh:
            rate_limiter.enforce(
                "market_refresh",
                client_ip,
                limit=settings.rate_limit_market_refresh_per_window,
                message="強制重新整理行情過於頻繁，請稍後再試",
            )
        rate_limiter.enforce(
            "market",
            client_ip,
            limit=settings.rate_limit_market_per_window,
            message="行情查詢過於頻繁，請稍後再試",
        )

    result = provider.get_market_data(symbol, force_refresh=force_refresh)
    return MarketDataResponse(
        symbol=result.symbol,
        trading_date=result.trading_date.isoformat(),
        close=fmt_price(result.close),
        atr_14_pct=fmt_ratio(result.atr_14_pct),
        atr_50_pct=fmt_ratio(result.atr_50_pct),
        cache_hit=result.cache_hit,
        warnings=[WarningSchema(code=w.code, message=w.message) for w in result.warnings],
    )
