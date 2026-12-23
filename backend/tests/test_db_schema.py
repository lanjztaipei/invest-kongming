"""Tests for SQLAlchemy 2.0 PostgreSQL ORM models, stores, precision, and atomicity."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.errors import BaseLotExistsError, NotFoundError
from app.db import (
    AtrCacheModel,
    Base,
    DemoSessionModel,
    HoldingLotModel,
    HoldingModel,
    OrderModel,
    OrderSubmissionModel,
)
from app.storage.atr_cache_store import AtrCacheEntry, SqlAlchemyAtrCacheStore
from app.storage.holdings_store import SqlAlchemyHoldingsStore


def test_orm_metadata_uses_numeric_for_all_financial_columns() -> None:
    """Guard against accidental Float columns in any financial table."""
    float_columns: list[str] = []
    for table in Base.metadata.tables.values():
        for column in table.columns:
            type_name = type(column.type).__name__.lower()
            if "float" in type_name or "real" in type_name or "double" in type_name:
                float_columns.append(f"{table.name}.{column.name} ({type_name})")
    assert float_columns == []


def test_postgres_schema_decimal_precision_and_constraints(db_session_factory) -> None:
    """Verify PostgreSQL NUMERIC round-trip precision and partial unique constraints."""
    test_session_id = "test-schema-check"
    test_cache_key = "TEST11_2026-11-23"

    with db_session_factory() as db:
        now = datetime.now(UTC)
        db.add(
            DemoSessionModel(
                session_id=test_session_id,
                expires_at=now + timedelta(hours=24),
            )
        )
        holding = HoldingModel(
            id="00000000-0000-0000-0000-000000000101",
            session_id=test_session_id,
            symbol="AAPL",
            budget=Decimal("10000.00"),
            initial_price=Decimal("225.50"),
            base_ratio=Decimal("0.30"),
            grid_step_pct=Decimal("0.020000"),
            trail_buffer_pct=Decimal("0.005000"),
            stop_limit_slippage_pct=Decimal("0.002000"),
            max_depth_pct=Decimal("0.200000"),
        )
        holding.lots.append(
            HoldingLotModel(
                id="00000000-0000-0000-0000-000000000201",
                session_id=test_session_id,
                type="base",
                price=Decimal("225.50"),
                shares=13,
                sort_order=0,
            )
        )
        db.add(holding)
        db.add(
            AtrCacheModel(
                cache_key=test_cache_key,
                symbol="TEST11",
                trading_date=date(2026, 11, 23),
                close=Decimal("225.50"),
                atr_14_pct=Decimal("0.023456"),
                atr_50_pct=Decimal("0.019876"),
            )
        )
        db.add(
            OrderModel(
                id="00000000-0000-0000-0000-000000000301",
                session_id=test_session_id,
                symbol="AAPL",
                side="BUY",
                order_type="STP_LMT",
                source_kind="future_grid_buy",
                grid_level=1,
                shares=5,
                trigger_price=Decimal("220.15"),
                stop_price=Decimal("220.67"),
                limit_price=Decimal("221.19"),
                trail_pct=Decimal("0.002300"),
                estimated_notional=Decimal("1100.75"),
                status="pending_review",
                idempotency_key="batch-key-1",
            )
        )
        db.add(
            OrderSubmissionModel(
                session_id=test_session_id,
                idempotency_key="batch-key-1",
            )
        )
        db.commit()

        fetched = db.get(HoldingModel, "00000000-0000-0000-0000-000000000101")
        assert fetched is not None
        assert fetched.budget == Decimal("10000.00")
        assert fetched.base_ratio == Decimal("0.30")
        assert fetched.grid_step_pct == Decimal("0.020000")
        assert fetched.trail_buffer_pct == Decimal("0.005000")
        assert fetched.stop_limit_slippage_pct == Decimal("0.002000")
        assert fetched.max_depth_pct == Decimal("0.200000")
        assert len(fetched.lots) == 1
        assert fetched.lots[0].price == Decimal("225.50")

        # Partial unique index must reject a second base lot for the same holding
        db.add(
            HoldingLotModel(
                id="00000000-0000-0000-0000-000000000202",
                holding_id=fetched.id,
                session_id=test_session_id,
                type="base",
                price=Decimal("220.00"),
                shares=5,
                sort_order=1,
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


def test_sqlalchemy_holdings_store_session_isolation_and_atomicity(db_session_factory) -> None:
    """Verify multi-session isolation and atomic transaction rollback on errors."""
    store_a = SqlAlchemyHoldingsStore(db_session_factory, session_id="session-a")
    store_b = SqlAlchemyHoldingsStore(db_session_factory, session_id="session-b")
    assert store_a.session_id == "session-a"
    assert store_b.session_id == "session-b"

    holding_a = store_a.upsert_params(
        "AAPL",
        budget=Decimal("10000"),
        initial_price=Decimal("100"),
        base_ratio=Decimal("0.30"),
        grid_step_pct=Decimal("0.02"),
        trail_buffer_pct=Decimal("0.005"),
        stop_limit_slippage_pct=Decimal("0.002"),
        max_depth_pct=Decimal("0.20"),
    )
    assert store_a.list_symbols() == ["AAPL"]
    assert store_b.list_symbols() == []
    with pytest.raises(NotFoundError):
        store_b.get("AAPL")

    # Session B can independently hold the same ticker with different budget/lots
    holding_b = store_b.upsert_params(
        "AAPL",
        budget=Decimal("20000"),
        initial_price=Decimal("200"),
        base_ratio=Decimal("0.30"),
        grid_step_pct=Decimal("0.025"),
        trail_buffer_pct=Decimal("0.005"),
        stop_limit_slippage_pct=Decimal("0.002"),
        max_depth_pct=Decimal("0.25"),
    )
    assert holding_a.budget == Decimal("10000.00")
    assert holding_b.budget == Decimal("20000.00")

    # Add a grid lot to Session A and verify duplicate base lot error rolls back cleanly
    grid_id, _ = store_a.add_lot("AAPL", lot_type="grid", price=Decimal("95.00"), shares=10)
    with pytest.raises(BaseLotExistsError):
        store_a.update_lot("AAPL", grid_id, lot_type="base", price=Decimal("95.00"), shares=10)

    after_failed_update = store_a.get("AAPL")
    assert len(after_failed_update.lots) == 2
    assert after_failed_update.lots[1].type == "grid"

    # Deleting Session A's symbol must not affect Session B
    store_a.delete_symbol("AAPL")
    assert store_a.list_symbols() == []
    assert store_b.list_symbols() == ["AAPL"]


def test_sqlalchemy_atr_cache_store_upsert_overwrites_existing_key(db_session_factory) -> None:
    """Verify PostgreSQL ON CONFLICT DO UPDATE atomically refreshes cache entries."""
    cache_store = SqlAlchemyAtrCacheStore(db_session_factory)
    assert cache_store.get("MSFT_2026-11-20") is None

    t1 = datetime(2026, 11, 21, 1, 0, tzinfo=UTC)
    cache_store.upsert(
        AtrCacheEntry(
            cache_key="MSFT_2026-11-20",
            symbol="MSFT",
            trading_date=date(2026, 11, 20),
            close=Decimal("415.00"),
            atr_14_pct=Decimal("0.020000"),
            atr_50_pct=Decimal("0.018500"),
            fetched_at=t1,
        )
    )
    entry1 = cache_store.get("MSFT_2026-11-20")
    assert entry1 is not None
    assert entry1.close == Decimal("415.00")
    assert entry1.fetched_at == t1

    t2 = datetime(2026, 11, 21, 2, 0, tzinfo=UTC)
    cache_store.upsert(
        AtrCacheEntry(
            cache_key="MSFT_2026-11-20",
            symbol="MSFT",
            trading_date=date(2026, 11, 20),
            close=Decimal("416.25"),
            atr_14_pct=Decimal("0.021111"),
            atr_50_pct=Decimal("0.019222"),
            fetched_at=t2,
        )
    )
    entry2 = cache_store.get("MSFT_2026-11-20")
    assert entry2 is not None
    assert entry2.close == Decimal("416.25")
    assert entry2.atr_14_pct == Decimal("0.021111")
    assert entry2.fetched_at == t2
