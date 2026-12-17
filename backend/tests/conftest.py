"""Shared pytest fixtures and test doubles (PostgreSQL + mocked market data, no network)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

import pytest
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import AppMode, EnvName, Settings
from app.core.atr import OHLCBar
from app.db.session import create_db_engine, create_session_factory
from app.main import create_app
from app.providers.base import MarketDataFetcher

_BACKEND_DIR = Path(__file__).resolve().parent.parent


class FixedClock:
    def __init__(self, now: datetime) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now

    def advance(self, **kwargs: float) -> None:
        from datetime import timedelta

        self._now = self._now + timedelta(**kwargs)


class FakeMarketDataFetcher:
    def __init__(self, bars_by_symbol: dict[str, list[OHLCBar]] | None = None) -> None:
        self.bars_by_symbol: dict[str, list[OHLCBar]] = bars_by_symbol or {}
        self.call_count: dict[str, int] = {}

    def fetch_daily_bars(self, symbol: str) -> list[OHLCBar]:
        self.call_count[symbol] = self.call_count.get(symbol, 0) + 1
        return list(self.bars_by_symbol.get(symbol, []))


class ClientFactory(Protocol):
    def __call__(
        self,
        *,
        clock: FixedClock | None = None,
        fetcher: MarketDataFetcher | None = None,
        cors_origins: tuple[str, ...] | None = ("http://localhost:5173",),
        app_mode: AppMode = "self_hosted",
        env: EnvName = "dev",
        demo_session_ttl_hours: int = 24,
        static_dir: Path | None = None,
        rate_limit_enabled: bool = False,
        rate_limit_window_seconds: int = 60,
        rate_limit_api_per_window: int = 120,
        rate_limit_demo_session_per_window: int = 10,
        rate_limit_market_per_window: int = 10,
        rate_limit_market_per_day: int = 20,
        market_upstream_cooldown_seconds: int = 180,
        demo_max_active_sessions: int = 500,
        demo_max_symbols_per_session: int = 20,
        demo_max_lots_per_symbol: int = 100,
        demo_max_orders_per_session: int = 200,
    ) -> TestClient: ...


def _truncate_all_tables(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE TABLE order_submissions, orders, settlement_records, holding_lots, "
                "holdings, demo_sessions, atr_cache CASCADE"
            )
        )


@pytest.fixture(scope="session")
def db_engine() -> Iterator[Engine]:
    settings = Settings.from_env()
    engine = create_db_engine(settings)

    alembic_cfg = AlembicConfig(str(_BACKEND_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", settings.database_url)
    with engine.begin() as conn:
        alembic_cfg.attributes["connection"] = conn
        alembic_command.upgrade(alembic_cfg, "head")

    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def clean_db(db_engine: Engine) -> Iterator[None]:
    _truncate_all_tables(db_engine)
    yield
    _truncate_all_tables(db_engine)


@pytest.fixture
def db_session_factory(db_engine: Engine, clean_db: None) -> sessionmaker[Session]:
    return create_session_factory(db_engine)


@pytest.fixture
def make_client(db_engine: Engine, clean_db: None) -> Iterator[ClientFactory]:
    base_settings = Settings.from_env()
    with ExitStack() as stack:

        def _factory(
            *,
            clock: FixedClock | None = None,
            fetcher: MarketDataFetcher | None = None,
            cors_origins: tuple[str, ...] | None = ("http://localhost:5173",),
            app_mode: AppMode = "self_hosted",
            env: EnvName = "dev",
            demo_session_ttl_hours: int = 24,
            static_dir: Path | None = None,
            rate_limit_enabled: bool = False,
            rate_limit_window_seconds: int = 60,
            rate_limit_api_per_window: int = 120,
            rate_limit_demo_session_per_window: int = 10,
            rate_limit_market_per_window: int = 10,
            rate_limit_market_per_day: int = 20,
            market_upstream_cooldown_seconds: int = 180,
            demo_max_active_sessions: int = 500,
            demo_max_symbols_per_session: int = 20,
            demo_max_lots_per_symbol: int = 100,
            demo_max_orders_per_session: int = 200,
        ) -> TestClient:
            settings_kwargs: dict[str, object] = {
                "env": env,
                "app_mode": app_mode,
                "log_level": "INFO",
                "database_url": base_settings.database_url,
                "demo_session_ttl_hours": demo_session_ttl_hours,
                "static_dir": static_dir,
                "rate_limit_enabled": rate_limit_enabled,
                "rate_limit_window_seconds": rate_limit_window_seconds,
                "rate_limit_api_per_window": rate_limit_api_per_window,
                "rate_limit_demo_session_per_window": rate_limit_demo_session_per_window,
                "rate_limit_market_per_window": rate_limit_market_per_window,
                "rate_limit_market_per_day": rate_limit_market_per_day,
                "market_upstream_cooldown_seconds": market_upstream_cooldown_seconds,
                "demo_max_active_sessions": demo_max_active_sessions,
                "demo_max_symbols_per_session": demo_max_symbols_per_session,
                "demo_max_lots_per_symbol": demo_max_lots_per_symbol,
                "demo_max_orders_per_session": demo_max_orders_per_session,
            }
            if cors_origins is not None:
                settings_kwargs["cors_origins"] = cors_origins
            settings = Settings(_env_file=None, **settings_kwargs)  # type: ignore[arg-type,call-arg]
            app = create_app(
                settings=settings,
                clock=clock or FixedClock(datetime(2026, 11, 23, 16, 0, tzinfo=UTC)),
                fetcher=fetcher or FakeMarketDataFetcher(),
                engine=db_engine,
            )
            return stack.enter_context(TestClient(app))

        yield _factory
