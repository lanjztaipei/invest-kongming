"""Phase 2 tests: DB migration, holdings fees, settlement ledger, portfolio summary, and order fees."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import SettlementRecordModel
from app.storage.demo_session import SqlAlchemyDemoSessionManager
from tests.conftest import ClientFactory, FixedClock


def test_holdings_fee_schedule_crud_and_auto_base_buy_fee(make_client: ClientFactory) -> None:
    client = make_client()

    # Create holding with IBKR Fixed preset -> auto base lot gets $1.00 buy_fee
    resp = client.put(
        "/api/v1/holdings/AAPL",
        json={
            "budget": "10000",
            "initial_price": "100",
            "base_ratio": "0.30",
            "fee_preset": "ibkr_fixed",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["fee_preset"] == "ibkr_fixed"
    assert body["fee_per_share"] == "0.005"
    assert body["fee_min"] == "1.00"
    assert body["fee_max_pct"] == "0.010000"
    assert body["open_buy_fees"] == "1.00"
    assert body["total_fees_paid"] == "1.00"
    assert body["lots"][0]["shares"] == 30
    assert body["lots"][0]["buy_fee"] == "1.00"

    # Update params omitting fee fields -> preserves existing fee schedule
    resp_keep = client.put(
        "/api/v1/holdings/AAPL",
        json={
            "budget": "12000",
            "initial_price": "100",
            "base_ratio": "0.30",
        },
    )
    assert resp_keep.status_code == 200
    assert resp_keep.json()["fee_preset"] == "ibkr_fixed"
    assert resp_keep.json()["fee_min"] == "1.00"

    # Switch to percentage preset with custom min and explicit fee_max_pct=None
    resp_pct = client.put(
        "/api/v1/holdings/AAPL",
        json={
            "budget": "12000",
            "initial_price": "100",
            "base_ratio": "0.30",
            "fee_preset": "percentage",
            "fee_rate_pct": "0.002",
            "fee_min": "10.00",
            "fee_max_pct": None,
        },
    )
    assert resp_pct.status_code == 200
    pct_body = resp_pct.json()
    assert pct_body["fee_preset"] == "percentage"
    assert pct_body["fee_rate_pct"] == "0.002000"
    assert pct_body["fee_min"] == "10.00"
    assert pct_body["fee_max_pct"] is None

    # Add grid lot with explicit buy_fee, then edit buy_fee
    add_resp = client.post(
        "/api/v1/holdings/AAPL/lots",
        json={
            "type": "grid",
            "price": "95.00",
            "shares": 10,
            "buy_fee": "1.25",
            "filled_at": "2026-11-10",
            "note": "L1 加碼",
        },
    )
    assert add_resp.status_code == 200
    lot_id = add_resp.json()["id"]
    assert add_resp.json()["holding"]["open_buy_fees"] == "2.25"

    upd_resp = client.put(
        f"/api/v1/holdings/AAPL/lots/{lot_id}",
        json={
            "type": "grid",
            "price": "95.00",
            "shares": 10,
            "buy_fee": "0.50",
            "filled_at": "2026-11-10",
            "note": "L1 加碼 (實填)",
        },
    )
    assert upd_resp.status_code == 200
    assert upd_resp.json()["open_buy_fees"] == "1.50"


def test_settlement_ledger_auto_and_explicit_exit_fee_and_portfolio_summary(
    make_client: ClientFactory,
) -> None:
    clock = FixedClock(datetime(2026, 11, 20, 15, 0, tzinfo=UTC))
    client = make_client(clock=clock)

    # Holding 1: AAPL with ibkr_fixed ($1.00 min)
    client.put(
        "/api/v1/holdings/AAPL",
        json={
            "budget": "10000",
            "initial_price": "100",
            "base_ratio": "0.30",
            "base_profit_pool": "180.00",
            "fee_preset": "ibkr_fixed",
        },
    )
    lot1_id = client.post(
        "/api/v1/holdings/AAPL/lots",
        json={
            "type": "grid",
            "price": "90.00",
            "shares": 10,
            "buy_fee": "1.00",
            "filled_at": "2026-11-05",
            "note": "AAPL L1",
        },
    ).json()["id"]

    # Settle AAPL L1 with omitted exit_fee -> auto-estimates $1.00 from ibkr_fixed
    # Gross gain = 10 * (100 - 90) = 100.00, buy_fee=1.00, sell_fee=1.00 -> net=98.00
    # Pool = 180 + 98 * 0.30 = 209.40 -> retain 2 shares @ 100 ($200), sell 8 shares, pool = $9.40
    settle_aapl = client.post(
        f"/api/v1/holdings/AAPL/lots/{lot1_id}/settle",
        json={"exit_price": "100.00"},
    )
    assert settle_aapl.status_code == 200
    s1 = settle_aapl.json()["settlement"]
    assert s1["gross_gain"] == "100.00"
    assert s1["buy_fee"] == "1.00"
    assert s1["sell_fee"] == "1.00"
    assert s1["total_fee"] == "2.00"
    assert s1["net_gain"] == "98.00"
    assert s1["fee_drag_pct"] == "0.020000"
    assert s1["retain_shares"] == 2
    assert s1["sell_shares"] == 8
    assert s1["realized_profit"] == "100.00"
    assert s1["realized_fees"] == "2.00"
    assert s1["base_profit_pool"] == "9.40"

    # Holding 2: NVDA with ibkr_tiered, settle with explicit exit_fee override & custom note
    clock.advance(hours=2)
    client.put(
        "/api/v1/holdings/NVDA",
        json={
            "budget": "15000",
            "initial_price": "140",
            "base_ratio": "0.30",
            "fee_preset": "ibkr_tiered",
        },
    )
    lot2_id = client.post(
        "/api/v1/holdings/NVDA/lots",
        json={
            "type": "grid",
            "price": "130.00",
            "shares": 10,
            "buy_fee": "0.42",
            "filled_at": "2026-11-12",
        },
    ).json()["id"]

    # Failed settlement must NOT create a settlement record
    bad_settle = client.post(
        f"/api/v1/holdings/NVDA/lots/{lot2_id}/settle",
        json={"exit_price": "125.00"},
    )
    assert bad_settle.status_code == 422

    settle_nvda = client.post(
        f"/api/v1/holdings/NVDA/lots/{lot2_id}/settle",
        json={
            "exit_price": "140.00",
            "retain_shares": 0,
            "exit_fee": "0.48",
            "note": "IBKR 實際帳單結算",
        },
    )
    assert settle_nvda.status_code == 200
    s2 = settle_nvda.json()["settlement"]
    assert s2["buy_fee"] == "0.42"
    assert s2["sell_fee"] == "0.48"
    assert s2["total_fee"] == "0.90"
    assert s2["net_gain"] == "99.10"

    # Per-symbol settlement history for AAPL
    aapl_hist = client.get("/api/v1/holdings/AAPL/settlements")
    assert aapl_hist.status_code == 200
    aapl_data = aapl_hist.json()
    assert aapl_data["symbol"] == "AAPL"
    assert aapl_data["summary"] == {
        "symbol": "AAPL",
        "fee_preset": "ibkr_fixed",
        "settlement_count": 1,
        "gross_realized_profit": "100.00",
        "realized_fees": "2.00",
        "open_buy_fees": "1.00",
        "total_fees_paid": "3.00",
        "net_realized_profit": "98.00",
        "realized_fee_drag_pct": "0.020000",
    }
    assert len(aapl_data["settlements"]) == 1
    assert aapl_data["settlements"][0]["note"] == "AAPL L1"
    assert aapl_data["settlements"][0]["settled_at"] == "2026-11-20T15:00:00+00:00"

    # Unknown symbol returns 404
    assert client.get("/api/v1/holdings/UNKNOWN/settlements").status_code == 404

    # Cross-symbol portfolio summary
    port_resp = client.get("/api/v1/settlements/summary?recent_limit=1")
    assert port_resp.status_code == 200
    port = port_resp.json()
    assert port["symbol_count"] == 2
    assert port["settlement_count"] == 2
    assert port["total_gross_realized_profit"] == "200.00"
    assert port["total_realized_fees"] == "2.90"
    # Open base lots: AAPL $1.00 + NVDA $0.35 = $1.35
    assert port["total_open_buy_fees"] == "1.35"
    assert port["total_fees_paid"] == "4.25"
    assert port["total_net_realized_profit"] == "197.10"
    assert port["overall_realized_fee_drag_pct"] == "0.014500"
    assert len(port["by_symbol"]) == 2
    # recent_limit=1 returns the newest settlement (NVDA)
    assert len(port["recent_settlements"]) == 1
    assert port["recent_settlements"][0]["symbol"] == "NVDA"
    assert port["recent_settlements"][0]["note"] == "IBKR 實際帳單結算"


def test_settlement_auto_exit_fee_zero_when_100pct_retained(make_client: ClientFactory) -> None:
    client = make_client()
    client.put(
        "/api/v1/holdings/AAPL",
        json={
            "budget": "10000",
            "initial_price": "100",
            "base_ratio": "0.30",
            "base_profit_pool": "500.00",
            "fee_preset": "ibkr_fixed",
        },
    )
    lot_id = client.post(
        "/api/v1/holdings/AAPL/lots",
        json={"type": "grid", "price": "95.00", "shares": 2, "buy_fee": "1.00"},
    ).json()["id"]

    # Explicit retain_shares == lot.shares (2) -> sell_shares == 0 -> auto exit_fee == $0.00
    resp = client.post(
        f"/api/v1/holdings/AAPL/lots/{lot_id}/settle",
        json={"exit_price": "100.00", "retain_shares": 2},
    )
    assert resp.status_code == 200
    settlement = resp.json()["settlement"]
    assert settlement["retain_shares"] == 2
    assert settlement["sell_shares"] == 0
    assert settlement["buy_fee"] == "1.00"
    assert settlement["sell_fee"] == "0.00"
    assert settlement["total_fee"] == "1.00"


def test_demo_mode_seeds_settlement_records_and_cleans_up(
    make_client: ClientFactory,
    db_session_factory: sessionmaker[Session],
) -> None:
    clock = FixedClock(datetime(2026, 11, 23, 16, 0, tzinfo=UTC))
    client = make_client(app_mode="demo", clock=clock, demo_session_ttl_hours=1)

    summary_resp = client.get("/api/v1/settlements/summary")
    assert summary_resp.status_code == 200
    summary = summary_resp.json()
    assert summary["symbol_count"] == 5
    # AAPL(2) + GOOGL(1) + MSFT(0) + NVDA(2) + GLDM(1) = 6 seeded settlements
    assert summary["settlement_count"] == 6
    # 485.60 + 210.00 + 0 + 1120.50 + 95.20 = 1911.30
    assert summary["total_gross_realized_profit"] == "1911.30"
    # 1.40 + 0.70 + 0 + 1.40 + 0.70 = 4.20
    assert summary["total_realized_fees"] == "4.20"
    assert summary["total_net_realized_profit"] == "1907.10"
    assert summary["overall_realized_fee_drag_pct"] is not None

    # Reset demo session -> cleanly wipes & re-seeds exact 6 records
    reset_resp = client.post("/api/v1/demo/reset")
    assert reset_resp.status_code == 200
    after_reset = client.get("/api/v1/settlements/summary").json()
    assert after_reset["settlement_count"] == 6

    # Expire session -> purge deletes settlement_records
    clock.advance(hours=2)
    manager = SqlAlchemyDemoSessionManager(db_session_factory, clock=clock, ttl_hours=1)
    assert manager.cleanup_expired_sessions() == 1
    with db_session_factory() as db:
        remaining = db.scalar(select(func.count(SettlementRecordModel.id))) or 0
        assert remaining == 0


def test_orders_preview_queue_and_simulate_fill_fee_tracking(make_client: ClientFactory) -> None:
    client = make_client(app_mode="demo")

    # Demo AAPL uses ibkr_tiered ($0.35 min), Demo MSFT uses ibkr_fixed ($1.00 min)
    preview_resp = client.post(
        "/api/v1/orders/preview",
        json={
            "orders": [
                {
                    "symbol": "AAPL",
                    "side": "BUY",
                    "order_type": "LMT",
                    "source_kind": "initial_base",
                    "shares": 10,
                    "limit_price": "225.00",
                },
                {
                    "symbol": "MSFT",
                    "side": "BUY",
                    "order_type": "LMT",
                    "source_kind": "initial_base",
                    "shares": 5,
                    "limit_price": "415.00",
                },
                {
                    "symbol": "UNTRACKED",
                    "side": "BUY",
                    "order_type": "LMT",
                    "source_kind": "initial_base",
                    "shares": 5,
                    "limit_price": "100.00",
                    "estimated_fee": "2.50",
                },
            ]
        },
    )
    assert preview_resp.status_code == 200
    preview = preview_resp.json()
    assert preview["previews"][0]["estimated_fee"] == "0.35"
    assert preview["previews"][1]["estimated_fee"] == "1.00"
    assert preview["previews"][2]["estimated_fee"] == "2.50"
    assert preview["total_estimated_fee"] == "3.85"

    # Queue orders and submit
    queue_resp = client.post(
        "/api/v1/orders/queue",
        json={
            "orders": [
                {
                    "symbol": "AAPL",
                    "side": "BUY",
                    "order_type": "LMT",
                    "source_kind": "initial_base",
                    "shares": 10,
                    "limit_price": "225.00",
                },
                {
                    "symbol": "MSFT",
                    "side": "BUY",
                    "order_type": "LMT",
                    "source_kind": "initial_base",
                    "shares": 5,
                    "limit_price": "415.00",
                },
            ]
        },
    )
    assert queue_resp.status_code == 200
    orders = queue_resp.json()["orders"]
    assert orders[0]["estimated_fee"] == "0.35"
    assert orders[0]["actual_fee"] is None
    assert orders[1]["estimated_fee"] == "1.00"

    submit_resp = client.post(
        "/api/v1/orders/submit",
        json={
            "order_ids": [orders[0]["id"], orders[1]["id"]],
            "idempotency_key": "fee-test-batch-1",
        },
    )
    assert submit_resp.status_code == 200

    # Simulate fill #1 without actual_fee -> defaults to estimated_fee ("0.35")
    fill1 = client.post(f"/api/v1/orders/{orders[0]['id']}/simulate-fill", json={})
    assert fill1.status_code == 200
    assert fill1.json()["actual_fee"] == "0.35"

    # Simulate fill #2 with explicit actual_fee override ("1.12")
    fill2 = client.post(
        f"/api/v1/orders/{orders[1]['id']}/simulate-fill",
        json={"filled_price": "414.50", "actual_fee": "1.12"},
    )
    assert fill2.status_code == 200
    assert fill2.json()["actual_fee"] == "1.12"

    # Reject negative actual_fee / estimated_fee with 422
    bad_preview = client.post(
        "/api/v1/orders/preview",
        json={
            "orders": [
                {
                    "symbol": "AAPL",
                    "side": "BUY",
                    "order_type": "LMT",
                    "source_kind": "initial_base",
                    "shares": 5,
                    "limit_price": "220.00",
                    "estimated_fee": "-0.50",
                }
            ]
        },
    )
    assert bad_preview.status_code == 422
