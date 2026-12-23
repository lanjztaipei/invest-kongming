"""FastAPI dependency injection helpers."""

from __future__ import annotations

from typing import cast

from fastapi import Depends, Request, Response
from sqlalchemy.orm import Session, sessionmaker

from app.brokers.base import BrokerAdapter
from app.brokers.mock_broker import MockBrokerAdapter
from app.config import Settings
from app.core.rate_limit import SlidingWindowRateLimiter, get_client_ip
from app.providers.base import Clock, MarketDataService
from app.storage.demo_session import DemoSessionManager
from app.storage.holdings_store import (
    DEFAULT_SESSION_ID,
    HoldingsRepository,
    SqlAlchemyHoldingsStore,
)


def get_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def get_clock(request: Request) -> Clock:
    return cast(Clock, request.app.state.clock)


def get_market_provider(request: Request) -> MarketDataService:
    return cast(MarketDataService, request.app.state.market_provider)


def get_demo_session_manager(request: Request) -> DemoSessionManager:
    return cast(DemoSessionManager, request.app.state.demo_session_manager)


def get_rate_limiter(request: Request) -> SlidingWindowRateLimiter | None:
    return cast(SlidingWindowRateLimiter | None, getattr(request.app.state, "rate_limiter", None))


def enforce_demo_session_creation_rate_limit(request: Request) -> None:
    """Enforce per-IP rate limit before creating a brand-new demo session in DB."""
    limiter = get_rate_limiter(request)
    if limiter is None:
        return
    settings = get_settings(request)
    limiter.enforce(
        "demo_session",
        get_client_ip(request),
        limit=settings.rate_limit_demo_session_per_window,
        message="建立 Demo Session 過於頻繁，請稍後再試",
    )


def set_demo_session_cookie(response: Response, settings: Settings, session_id: str) -> None:
    """Attach the same-origin HttpOnly demo session cookie to a response."""
    response.set_cookie(
        key=settings.demo_cookie_name,
        value=session_id,
        max_age=settings.demo_session_ttl_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.env == "prod",
        path="/",
    )


def get_session_id(request: Request, response: Response) -> str:
    """Resolve the request-scoped session_id for storage isolation.

    - ``self_hosted`` mode always uses ``DEFAULT_SESSION_ID`` (``"default"``).
    - ``demo`` mode resolves, creates, or transparently rebuilds an isolated
      visitor session via an HttpOnly ``SameSite=Lax`` cookie (``Secure`` in prod).
    """
    cached = getattr(request.state, "session_id", None)
    if isinstance(cached, str):
        return cached

    settings = get_settings(request)
    if settings.app_mode != "demo":
        request.state.session_id = DEFAULT_SESSION_ID
        return DEFAULT_SESSION_ID

    manager = get_demo_session_manager(request)
    cookie_value = request.cookies.get(settings.demo_cookie_name)
    resolved = manager.ensure_session(
        cookie_value,
        before_create=lambda: enforce_demo_session_creation_rate_limit(request),
    )
    request.state.session_id = resolved.session_id
    request.state.demo_session_cookie_value = resolved.session_id
    set_demo_session_cookie(response, settings, resolved.session_id)
    return resolved.session_id


def get_holdings_repo(
    request: Request,
    session_id: str = Depends(get_session_id),
) -> HoldingsRepository:
    session_factory = cast(sessionmaker[Session], request.app.state.db_session_factory)
    clock = cast(Clock, request.app.state.clock)
    settings = get_settings(request)
    is_demo = settings.app_mode == "demo"
    return SqlAlchemyHoldingsStore(
        session_factory,
        session_id=session_id,
        clock=clock,
        max_symbols=settings.demo_max_symbols_per_session if is_demo else None,
        max_lots_per_symbol=settings.demo_max_lots_per_symbol if is_demo else None,
    )


def get_broker_adapter(
    request: Request,
    session_id: str = Depends(get_session_id),
) -> BrokerAdapter:
    session_factory = cast(sessionmaker[Session], request.app.state.db_session_factory)
    clock = cast(Clock, request.app.state.clock)
    settings = get_settings(request)
    is_demo = settings.app_mode == "demo"
    return MockBrokerAdapter(
        session_factory,
        session_id=session_id,
        clock=clock,
        max_orders=settings.demo_max_orders_per_session if is_demo else None,
    )
