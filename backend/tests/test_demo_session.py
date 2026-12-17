"""Tests for dual APP_MODE (demo vs self_hosted), cookie session isolation, TTL cleanup, and reset."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.strategy import (
    HoldingLotInput,
    StrategyInput,
    compute_strategy,
    validate_atr_params,
    validate_core_params,
    validate_lot_fields,
)
from app.db.models import DemoSessionModel, HoldingModel, OrderModel, OrderSubmissionModel
from app.storage.demo_session import (
    DEMO_HOLDING_SEEDS,
    DEMO_SEED_SYMBOLS,
    SqlAlchemyDemoSessionManager,
    is_valid_demo_session_id,
)
from app.storage.holdings_store import DEFAULT_SESSION_ID, SqlAlchemyHoldingsStore
from tests.conftest import ClientFactory, FixedClock


def test_demo_seed_holdings_are_valid_and_computable() -> None:
    """All 5 preloaded demo holdings must pass domain validation and produce active future grids."""
    assert DEMO_SEED_SYMBOLS == ("AAPL", "GLDM", "GOOGL", "MSFT", "NVDA")
    assert len(DEMO_HOLDING_SEEDS) == 5

    for seed in DEMO_HOLDING_SEEDS:
        validate_core_params(
            budget=seed.budget,
            initial_price=seed.initial_price,
            base_ratio=seed.base_ratio,
            grid_step_atr_mult=seed.grid_step_atr_mult,
            trail_buffer_atr_mult=seed.trail_buffer_atr_mult,
            take_profit_atr_mult=seed.take_profit_atr_mult,
            max_depth_atr_mult=seed.max_depth_atr_mult,
            realized_profit=seed.realized_profit,
            base_profit_pool=seed.base_profit_pool,
        )
        validate_atr_params(
            atr_14_pct=seed.atr_14_pct,
            atr_50_pct=seed.atr_50_pct,
            grid_step_atr_mult=seed.grid_step_atr_mult,
        )
        base_count = 0
        for lot in seed.lots:
            validate_lot_fields(lot.type, lot.price, lot.shares)
            if lot.type == "base":
                base_count += 1
        assert base_count == 1

        output = compute_strategy(
            StrategyInput(
                symbol=seed.symbol,
                budget=seed.budget,
                initial_price=seed.initial_price,
                base_ratio=seed.base_ratio,
                grid_step_atr_mult=seed.grid_step_atr_mult,
                trail_buffer_atr_mult=seed.trail_buffer_atr_mult,
                take_profit_atr_mult=seed.take_profit_atr_mult,
                max_depth_atr_mult=seed.max_depth_atr_mult,
                realized_profit=seed.realized_profit,
                base_profit_pool=seed.base_profit_pool,
                atr_14_pct=seed.atr_14_pct,
                atr_50_pct=seed.atr_50_pct,
                holdings=tuple(
                    HoldingLotInput(
                        id=f"seed-{idx}",
                        type=lot.type,
                        price=lot.price,
                        shares=lot.shares,
                        filled_at=lot.filled_at,
                        note=lot.note,
                    )
                    for idx, lot in enumerate(seed.lots)
                ),
            )
        )
        assert output.mode == "rebalance"
        assert output.dashboard.warnings == ()
        assert len(output.future_grid) >= 1


def test_is_valid_demo_session_id_guards() -> None:
    assert is_valid_demo_session_id(None) is False
    assert is_valid_demo_session_id("") is False
    assert is_valid_demo_session_id(DEFAULT_SESSION_ID) is False
    assert is_valid_demo_session_id("short-token") is False
    assert is_valid_demo_session_id("../invalid_chars_123456") is False
    assert is_valid_demo_session_id("a" * 65) is False
    assert is_valid_demo_session_id("valid_Session-Token_1234567890") is True


def test_meta_and_demo_reset_disabled_in_self_hosted_mode(make_client: ClientFactory) -> None:
    client = make_client(app_mode="self_hosted")

    meta_resp = client.get("/api/v1/meta")
    assert meta_resp.status_code == 200
    assert meta_resp.json() == {
        "app_mode": "self_hosted",
        "broker": "mock",
        "demo_reset_enabled": False,
    }

    list_resp = client.get("/api/v1/holdings")
    assert list_resp.status_code == 200
    assert list_resp.json() == {"symbols": []}
    assert "set-cookie" not in list_resp.headers

    reset_resp = client.post("/api/v1/demo/reset")
    assert reset_resp.status_code == 403
    assert reset_resp.json()["code"] == "DEMO_MODE_ONLY"


def test_demo_first_visit_auto_seeds_and_sets_httponly_cookie_flags(
    make_client: ClientFactory,
) -> None:
    dev_client = make_client(app_mode="demo", env="dev", demo_session_ttl_hours=12)

    meta_resp = dev_client.get("/api/v1/meta")
    assert meta_resp.status_code == 200
    assert meta_resp.json() == {
        "app_mode": "demo",
        "broker": "mock",
        "demo_reset_enabled": True,
    }
    # /meta does not needlessly issue a demo session cookie
    assert "set-cookie" not in meta_resp.headers

    resp = dev_client.get("/api/v1/holdings")
    assert resp.status_code == 200
    assert resp.json() == {"symbols": list(DEMO_SEED_SYMBOLS)}

    set_cookie = resp.headers.get("set-cookie", "")
    assert "kongming_demo_session=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=lax" in set_cookie.lower().replace("samesite=lax", "SameSite=lax")
    assert "Max-Age=43200" in set_cookie
    assert "Secure" not in set_cookie

    # Prod environment must include Secure attribute on cookie
    prod_client = make_client(app_mode="demo", env="prod", demo_session_ttl_hours=24)
    prod_resp = prod_client.get("/api/v1/holdings/AAPL")
    assert prod_resp.status_code == 200
    assert prod_resp.json()["symbol"] == "AAPL"
    assert len(prod_resp.json()["lots"]) == 3
    prod_cookie = prod_resp.headers.get("set-cookie", "")
    assert "HttpOnly" in prod_cookie
    assert "Secure" in prod_cookie


def test_demo_unknown_ticker_on_first_visit_still_sets_cookie(
    make_client: ClientFactory,
) -> None:
    client = make_client(app_mode="demo")
    resp = client.get("/api/v1/holdings/NONEXISTENT")
    assert resp.status_code == 404
    assert resp.json()["code"] == "NOT_FOUND"
    assert "kongming_demo_session=" in resp.headers.get("set-cookie", "")

    # Subsequent call reuses the created session cookie and sees the 5 seeded tickers
    first_sid = client.cookies.get("kongming_demo_session")
    assert first_sid is not None
    list_resp = client.get("/api/v1/holdings")
    assert list_resp.status_code == 200
    assert list_resp.json() == {"symbols": list(DEMO_SEED_SYMBOLS)}
    assert client.cookies.get("kongming_demo_session") == first_sid


def test_demo_multi_visitor_isolation_and_crud_settlement(
    make_client: ClientFactory,
    db_session_factory: sessionmaker[Session],
) -> None:
    # Seed a self-hosted ("default") holding to ensure demo visitors can never see or touch it
    default_store = SqlAlchemyHoldingsStore(db_session_factory, session_id=DEFAULT_SESSION_ID)
    default_store.upsert_params(
        "BRK.B",
        budget=Decimal("50000"),
        initial_price=Decimal("450"),
        base_ratio=Decimal("0.30"),
        grid_step_atr_mult=Decimal("0.6"),
        trail_buffer_atr_mult=Decimal("0.1"),
        take_profit_atr_mult=Decimal("0.5"),
        max_depth_atr_mult=Decimal("6"),
    )

    visitor_a = make_client(app_mode="demo")
    visitor_b = make_client(app_mode="demo")

    # Even if Visitor A tries to spoof cookie="default", it must get a fresh isolated demo session
    resp_a = visitor_a.get(
        "/api/v1/holdings",
        headers={"Cookie": f"kongming_demo_session={DEFAULT_SESSION_ID}"},
    )
    assert resp_a.status_code == 200
    assert resp_a.json() == {"symbols": list(DEMO_SEED_SYMBOLS)}
    sid_a = visitor_a.cookies.get("kongming_demo_session")
    assert sid_a is not None
    assert sid_a != DEFAULT_SESSION_ID

    resp_b = visitor_b.get("/api/v1/holdings")
    assert resp_b.status_code == 200
    sid_b = visitor_b.cookies.get("kongming_demo_session")
    assert sid_b is not None
    assert sid_b != sid_a

    # Visitor A performs CRUD and settlement: delete MSFT, add TSLA, settle an NVDA grid lot
    assert visitor_a.delete("/api/v1/holdings/MSFT").status_code == 200
    put_tsla = visitor_a.put(
        "/api/v1/holdings/TSLA",
        json={"budget": "15000", "initial_price": "250"},
    )
    assert put_tsla.status_code == 200

    nvda_a = visitor_a.get("/api/v1/holdings/NVDA").json()
    grid_lot_id = next(lot["id"] for lot in nvda_a["lots"] if lot["type"] == "grid")
    settle_resp = visitor_a.post(
        f"/api/v1/holdings/NVDA/lots/{grid_lot_id}/settle",
        json={"exit_price": "150.00"},
    )
    assert settle_resp.status_code == 200
    assert len(settle_resp.json()["holding"]["lots"]) == 2

    # Visitor A sees its mutated state
    assert visitor_a.get("/api/v1/holdings").json() == {
        "symbols": ["AAPL", "GLDM", "GOOGL", "NVDA", "TSLA"]
    }

    # Visitor B is completely unaffected
    assert visitor_b.get("/api/v1/holdings").json() == {"symbols": list(DEMO_SEED_SYMBOLS)}
    nvda_b = visitor_b.get("/api/v1/holdings/NVDA").json()
    assert len(nvda_b["lots"]) == 3

    # Self-hosted default store is also completely untouched
    assert default_store.list_symbols() == ["BRK.B"]


def test_demo_expired_or_missing_session_transparently_rebuilds_without_404(
    make_client: ClientFactory,
    db_session_factory: sessionmaker[Session],
) -> None:
    clock = FixedClock(datetime(2026, 11, 23, 12, 0, tzinfo=UTC))
    client = make_client(app_mode="demo", clock=clock, demo_session_ttl_hours=2)

    assert client.get("/api/v1/holdings").status_code == 200
    original_sid = client.cookies.get("kongming_demo_session")
    assert original_sid is not None

    # Mutate holdings in original session
    assert client.delete("/api/v1/holdings/GLDM").status_code == 200
    assert "GLDM" not in client.get("/api/v1/holdings").json()["symbols"]

    # Case 1: Advance clock past TTL -> next request transparently creates fresh seeded session
    clock.advance(hours=3)
    after_expire = client.get("/api/v1/holdings/GLDM")
    assert after_expire.status_code == 200
    assert after_expire.json()["symbol"] == "GLDM"
    rebuilt_sid = client.cookies.get("kongming_demo_session")
    assert rebuilt_sid is not None
    assert rebuilt_sid != original_sid

    # Expired session row and its holdings must have been purged
    with db_session_factory() as db:
        assert db.get(DemoSessionModel, original_sid) is None
        old_holdings = list(
            db.scalars(select(HoldingModel).where(HoldingModel.session_id == original_sid)).all()
        )
        assert old_holdings == []

    # Case 2: Session deleted directly from DB -> cookie still triggers transparent rebuild (never 404)
    with db_session_factory() as db:
        db.execute(delete(HoldingModel).where(HoldingModel.session_id == rebuilt_sid))
        db.execute(delete(DemoSessionModel).where(DemoSessionModel.session_id == rebuilt_sid))
        db.commit()

    after_db_wipe = client.get("/api/v1/holdings")
    assert after_db_wipe.status_code == 200
    assert after_db_wipe.json() == {"symbols": list(DEMO_SEED_SYMBOLS)}
    third_sid = client.cookies.get("kongming_demo_session")
    assert third_sid is not None
    assert third_sid != rebuilt_sid


def test_demo_reset_restores_clean_seeds_and_clears_orders(
    make_client: ClientFactory,
    db_session_factory: sessionmaker[Session],
) -> None:
    visitor_a = make_client(app_mode="demo")
    visitor_b = make_client(app_mode="demo")

    assert visitor_a.get("/api/v1/holdings").status_code == 200
    assert visitor_b.get("/api/v1/holdings").status_code == 200
    sid_a = visitor_a.cookies.get("kongming_demo_session")
    sid_b = visitor_b.cookies.get("kongming_demo_session")
    assert sid_a is not None
    assert sid_b is not None

    # Mutate Visitor A holdings + insert an order and idempotency record for Visitor A
    assert visitor_a.delete("/api/v1/holdings/AAPL").status_code == 200
    assert (
        visitor_a.put(
            "/api/v1/holdings/META", json={"budget": "12000", "initial_price": "500"}
        ).status_code
        == 200
    )
    assert visitor_b.delete("/api/v1/holdings/MSFT").status_code == 200

    with db_session_factory() as db:
        db.add(
            OrderModel(
                id="00000000-0000-0000-0000-000000009001",
                session_id=sid_a,
                symbol="META",
                side="BUY",
                order_type="LMT",
                source_kind="initial_base",
                shares=5,
                limit_price=Decimal("500.00"),
                status="pending_review",
                idempotency_key="demo-key-1",
            )
        )
        db.add(
            OrderSubmissionModel(
                session_id=sid_a,
                idempotency_key="demo-key-1",
            )
        )
        db.commit()

    # Reset Visitor A
    reset_resp = visitor_a.post("/api/v1/demo/reset")
    assert reset_resp.status_code == 200
    assert reset_resp.json() == {"reset": True, "symbols": list(DEMO_SEED_SYMBOLS)}
    assert visitor_a.cookies.get("kongming_demo_session") == sid_a
    assert visitor_a.get("/api/v1/holdings").json() == {"symbols": list(DEMO_SEED_SYMBOLS)}
    assert len(visitor_a.get("/api/v1/holdings/AAPL").json()["lots"]) == 3

    # Orders for Visitor A were cleared as part of reset
    with db_session_factory() as db:
        remaining_orders = list(
            db.scalars(select(OrderModel).where(OrderModel.session_id == sid_a)).all()
        )
        remaining_subs = list(
            db.scalars(
                select(OrderSubmissionModel).where(OrderSubmissionModel.session_id == sid_a)
            ).all()
        )
        assert remaining_orders == []
        assert remaining_subs == []

    # Visitor B's state was NOT reset
    assert visitor_b.get("/api/v1/holdings").json() == {
        "symbols": ["AAPL", "GLDM", "GOOGL", "NVDA"]
    }

    # Calling reset with no cookie transparently creates a fresh seeded session
    fresh_visitor = make_client(app_mode="demo")
    fresh_reset = fresh_visitor.post("/api/v1/demo/reset")
    assert fresh_reset.status_code == 200
    assert fresh_reset.json() == {"reset": True, "symbols": list(DEMO_SEED_SYMBOLS)}
    assert "kongming_demo_session=" in fresh_reset.headers.get("set-cookie", "")


def test_cleanup_expired_sessions_removes_only_expired_demo_data(
    db_session_factory: sessionmaker[Session],
) -> None:
    clock = FixedClock(datetime(2026, 11, 23, 10, 0, tzinfo=UTC))
    manager = SqlAlchemyDemoSessionManager(
        db_session_factory,
        clock=clock,
        ttl_hours=1,
        cleanup_interval_seconds=0,
    )

    # Protect self-hosted "default" holding
    default_store = SqlAlchemyHoldingsStore(db_session_factory, session_id=DEFAULT_SESSION_ID)
    default_store.upsert_params(
        "SPY",
        budget=Decimal("10000"),
        initial_price=Decimal("580"),
        base_ratio=Decimal("0.30"),
        grid_step_atr_mult=Decimal("0.6"),
        trail_buffer_atr_mult=Decimal("0.1"),
        take_profit_atr_mult=Decimal("0.5"),
        max_depth_atr_mult=Decimal("6"),
    )

    expired_sess = manager.ensure_session(None)
    clock.advance(minutes=45)
    active_sess = manager.ensure_session(None)

    # Move past expired_sess TTL (60m total), while active_sess still has 45m left
    clock.advance(minutes=20)
    purged_count = manager.cleanup_expired_sessions()
    assert purged_count == 1

    with db_session_factory() as db:
        assert db.get(DemoSessionModel, expired_sess.session_id) is None
        assert db.get(DemoSessionModel, active_sess.session_id) is not None
        expired_holdings = list(
            db.scalars(
                select(HoldingModel).where(HoldingModel.session_id == expired_sess.session_id)
            ).all()
        )
        active_holdings = list(
            db.scalars(
                select(HoldingModel).where(HoldingModel.session_id == active_sess.session_id)
            ).all()
        )
        assert expired_holdings == []
        assert len(active_holdings) == 5

    # Default self-hosted holding remains untouched
    assert default_store.list_symbols() == ["SPY"]

    # Calling reset_session on an expired session purges it and returns a fresh session
    clock.advance(hours=2)
    reset_after_expire = manager.reset_session(active_sess.session_id)
    assert reset_after_expire.created is True
    assert reset_after_expire.session_id != active_sess.session_id
    with db_session_factory() as db:
        assert db.get(DemoSessionModel, active_sess.session_id) is None
        assert db.get(DemoSessionModel, reset_after_expire.session_id) is not None
