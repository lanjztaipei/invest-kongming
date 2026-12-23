"""Unit and API tests for buy-only independent BrokerAdapter, MockBrokerAdapter, and /api/v1/orders/*."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import patch

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.brokers.base import OrderDraft, normalize_order_draft, validate_draft_batch
from app.brokers.mock_broker import MockBrokerAdapter
from app.core.errors import (
    IdempotencyConflictError,
    NotFoundError,
    OrderStateError,
    ValidationError,
)
from tests.conftest import ClientFactory, FixedClock


def _sample_lmt_draft(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "symbol": "AAPL",
        "side": "BUY",
        "order_type": "LMT",
        "source_kind": "initial_base",
        "shares": 26,
        "limit_price": "228.50",
    }
    payload.update(overrides)
    return payload


def _sample_grid_buy_drafts() -> list[dict[str, Any]]:
    return [
        {
            "symbol": "aapl",
            "side": "BUY",
            "order_type": "STP_LMT",
            "source_kind": "future_grid_buy",
            "grid_level": 3,
            "shares": 12,
            "trigger_price": "220.97",
            "stop_price": "221.39",
            "limit_price": "221.81",
            "trail_pct": "0.001900",
        },
        {
            "symbol": "AAPL",
            "side": "BUY",
            "order_type": "STP_LMT",
            "source_kind": "future_grid_buy",
            "grid_level": 4,
            "shares": 14,
            "trigger_price": "217.66",
            "stop_price": "218.53",
            "limit_price": "218.86",
            "trail_pct": "0.004000",
        },
    ]


def test_broker_health_endpoint(make_client: ClientFactory) -> None:
    client = make_client(app_mode="self_hosted")
    resp = client.get("/api/v1/orders/broker/health")
    assert resp.status_code == 200
    assert resp.json() == {
        "broker": "mock",
        "connected": True,
        "mode": "mock",
        "stage_only": False,
        "message": "MockBrokerAdapter 已就緒（模擬券商，不會送出真實委託）",
    }


def test_preview_orders_lmt_and_stp_lmt(make_client: ClientFactory) -> None:
    client = make_client(app_mode="self_hosted")
    resp = client.post(
        "/api/v1/orders/preview",
        json={
            "orders": [
                _sample_lmt_draft(limit_price="228.50", shares=10),
                {
                    "symbol": "AAPL",
                    "side": "BUY",
                    "order_type": "STP_LMT",
                    "source_kind": "future_grid_buy",
                    "grid_level": 1,
                    "shares": 8,
                    "trigger_price": "227.45",
                    "stop_price": "227.90",
                    "limit_price": "228.36",
                    "trail_pct": "0.002000",
                },
            ]
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["previews"]) == 2

    # LMT: 10 * 228.50 = 2285.00
    assert body["previews"][0]["reference_price"] == "228.50"
    assert body["previews"][0]["estimated_notional"] == "2285.00"
    assert body["previews"][0]["warnings"] == []

    # STP_LMT uses stop_price: 8 * 227.90 = 1823.20
    assert body["previews"][1]["reference_price"] == "227.90"
    assert body["previews"][1]["estimated_notional"] == "1823.20"
    assert body["previews"][1]["trail_pct"] == "0.002000"
    assert body["previews"][1]["warnings"] == []

    assert body["total_estimated_notional"] == "4108.20"


@pytest.mark.parametrize(
    ("bad_orders", "expected_substring"),
    [
        (
            [_sample_lmt_draft(shares=0)],
            "shares 必須為 >= 1",
        ),
        (
            [_sample_lmt_draft(grid_level=0)],
            "grid_level 必須為 >= 1",
        ),
        (
            [_sample_lmt_draft(limit_price=None)],
            "LMT 委託必須提供 limit_price",
        ),
        (
            [_sample_lmt_draft(limit_price="-10")],
            "limit_price 必須大於 0",
        ),
        (
            [
                {
                    "symbol": "AAPL",
                    "side": "BUY",
                    "order_type": "STP_LMT",
                    "source_kind": "future_grid_buy",
                    "shares": 10,
                    "stop_price": "100.00",
                    "limit_price": None,
                }
            ],
            "STP_LMT 委託必須同時提供 stop_price 與 limit_price",
        ),
        (
            [
                {
                    "symbol": "AAPL",
                    "side": "BUY",
                    "order_type": "STP_LMT",
                    "source_kind": "future_grid_buy",
                    "shares": 10,
                    "stop_price": "100.00",
                    "limit_price": "99.50",
                }
            ],
            "買進 STP_LMT 委託的 limit_price 不可低於 stop_price",
        ),
        (
            [
                {
                    "symbol": "AAPL",
                    "side": "BUY",
                    "order_type": "STP_LMT",
                    "source_kind": "future_grid_buy",
                    "shares": 10,
                    "stop_price": "100.00",
                    "limit_price": "100.50",
                    "trail_pct": "1.0",
                }
            ],
            "trail_pct 必須介於 [0, 1)",
        ),
    ],
)
def test_preview_orders_validation_guards(
    make_client: ClientFactory,
    bad_orders: list[dict[str, Any]],
    expected_substring: str,
) -> None:
    client = make_client(app_mode="self_hosted")
    resp = client.post("/api/v1/orders/preview", json={"orders": bad_orders})
    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert expected_substring in body["message"]


def test_rejects_removed_sell_and_trail_order_types(make_client: ClientFactory) -> None:
    client = make_client(app_mode="self_hosted")
    for bad in (
        {
            "symbol": "AAPL",
            "side": "SELL",
            "order_type": "LMT",
            "source_kind": "initial_base",
            "shares": 5,
            "limit_price": "230.00",
        },
        {
            "symbol": "AAPL",
            "side": "BUY",
            "order_type": "TRAIL",
            "source_kind": "future_grid_buy",
            "shares": 5,
            "trigger_price": "220.00",
            "trail_pct": "0.005",
        },
        {
            "symbol": "AAPL",
            "side": "BUY",
            "order_type": "LMT",
            "source_kind": "holding_take_profit",
            "shares": 5,
            "limit_price": "230.00",
        },
    ):
        resp = client.post("/api/v1/orders/preview", json={"orders": [bad]})
        assert resp.status_code == 422
        assert resp.json()["code"] == "VALIDATION_ERROR"


def test_calculator_to_independent_buy_orders_full_hitl_lifecycle_and_idempotency(
    make_client: ClientFactory,
) -> None:
    clock = FixedClock(datetime(2026, 12, 11, 13, 0, tzinfo=UTC))
    client = make_client(app_mode="demo", clock=clock)

    holding = client.get("/api/v1/holdings/AAPL").json()
    calc_resp = client.post(
        "/api/v1/calculator/compute",
        json={
            "symbol": holding["symbol"],
            "budget": holding["budget"],
            "initial_price": holding["initial_price"],
            "base_ratio": holding["base_ratio"],
            "grid_step_pct": holding["grid_step_pct"],
            "trail_buffer_pct": holding["trail_buffer_pct"],
            "stop_limit_slippage_pct": holding["stop_limit_slippage_pct"],
            "max_depth_pct": holding["max_depth_pct"],
            "fee_preset": holding["fee_preset"],
            "holdings": holding["lots"],
        },
    )
    assert calc_resp.status_code == 200
    calc = calc_resp.json()
    first_grid, second_grid = calc["future_grid"][0], calc["future_grid"][1]

    # Queue independent buy orders starting in 'draft'
    queue_resp = client.post(
        "/api/v1/orders/queue",
        json={
            "initial_status": "draft",
            "orders": [
                {
                    "symbol": "AAPL",
                    "side": "BUY",
                    "order_type": "STP_LMT",
                    "source_kind": "future_grid_buy",
                    "grid_level": first_grid["level"],
                    "shares": first_grid["buy_shares"],
                    "trigger_price": first_grid["buy_trigger_price"],
                    "stop_price": first_grid["buy_max_price"],
                    "limit_price": first_grid["buy_stop_limit_price"],
                    "trail_pct": first_grid["buy_trail_pct"],
                },
                {
                    "symbol": "AAPL",
                    "side": "BUY",
                    "order_type": "STP_LMT",
                    "source_kind": "future_grid_buy",
                    "grid_level": second_grid["level"],
                    "shares": second_grid["buy_shares"],
                    "trigger_price": second_grid["buy_trigger_price"],
                    "stop_price": second_grid["buy_max_price"],
                    "limit_price": second_grid["buy_stop_limit_price"],
                    "trail_pct": second_grid["buy_trail_pct"],
                },
            ],
        },
    )
    assert queue_resp.status_code == 200
    queued = queue_resp.json()["orders"]
    assert len(queued) == 2
    order_1, order_2 = queued

    assert order_1["status"] == "draft"
    assert order_1["created_at"] == "2026-12-11T13:00:00+00:00"
    assert order_1["reviewed_at"] is None
    assert order_1["submitted_at"] is None
    assert "order_group_id" not in order_1
    assert "parent_order_id" not in order_1
    assert "outside_rth" not in order_1

    # Draft cannot be submitted directly
    bad_submit = client.post(
        "/api/v1/orders/submit",
        json={"order_ids": [order_1["id"]], "idempotency_key": "try-draft"},
    )
    assert bad_submit.status_code == 409
    assert bad_submit.json()["code"] == "INVALID_ORDER_STATE"

    # Promote draft -> pending_review
    clock.advance(minutes=5)
    review_resp = client.post(
        "/api/v1/orders/review",
        json={"order_ids": [order_1["id"], order_2["id"]]},
    )
    assert review_resp.status_code == 200
    assert all(o["status"] == "pending_review" for o in review_resp.json()["orders"])

    dup_review = client.post("/api/v1/orders/review", json={"order_ids": [order_1["id"]]})
    assert dup_review.status_code == 409
    assert dup_review.json()["code"] == "INVALID_ORDER_STATE"

    # Submit both orders with idempotency_key
    clock.advance(minutes=10)
    submit_resp = client.post(
        "/api/v1/orders/submit",
        json={
            "order_ids": [order_1["id"], order_2["id"]],
            "idempotency_key": "batch-aapl-20261211-01",
        },
    )
    assert submit_resp.status_code == 200
    sub_body = submit_resp.json()
    assert sub_body["idempotency_key"] == "batch-aapl-20261211-01"
    assert sub_body["idempotent_replay"] is False
    for item in sub_body["orders"]:
        assert item["status"] == "submitted"
        assert item["broker_name"] == "mock"
        assert item["broker_order_id"].startswith("MOCK-")
        assert item["reviewed_at"] == "2026-12-11T13:15:00+00:00"
        assert item["submitted_at"] == "2026-12-11T13:15:00+00:00"

    # Idempotent replay
    clock.advance(minutes=1)
    replay_resp = client.post(
        "/api/v1/orders/submit",
        json={
            "order_ids": [order_1["id"], order_2["id"]],
            "idempotency_key": "batch-aapl-20261211-01",
        },
    )
    assert replay_resp.status_code == 200
    assert replay_resp.json()["idempotent_replay"] is True
    assert [o["broker_order_id"] for o in replay_resp.json()["orders"]] == [
        o["broker_order_id"] for o in sub_body["orders"]
    ]

    # Conflicting idempotency_key
    conflict_resp = client.post(
        "/api/v1/orders/submit",
        json={
            "order_ids": [order_1["id"]],
            "idempotency_key": "batch-aapl-20261211-01",
        },
    )
    assert conflict_resp.status_code == 409
    assert conflict_resp.json()["code"] == "IDEMPOTENCY_CONFLICT"

    # Simulate fill on order_1 and simulate cancel on order_2
    clock.advance(minutes=15)
    fill_resp = client.post(f"/api/v1/orders/{order_1['id']}/simulate-fill")
    assert fill_resp.status_code == 200
    filled = fill_resp.json()
    assert filled["status"] == "filled"
    assert filled["filled_price"] == first_grid["buy_max_price"]
    assert filled["filled_shares"] == first_grid["buy_shares"]
    assert filled["filled_at"] == "2026-12-11T13:31:00+00:00"

    clock.advance(minutes=2)
    sim_cancel_resp = client.post(f"/api/v1/orders/{order_2['id']}/simulate-cancel")
    assert sim_cancel_resp.status_code == 200
    cancelled = sim_cancel_resp.json()
    assert cancelled["status"] == "cancelled"
    assert cancelled["cancelled_at"] == "2026-12-11T13:33:00+00:00"

    # Idempotent replay still works after terminal states
    replay_after = client.post(
        "/api/v1/orders/submit",
        json={
            "order_ids": [order_1["id"], order_2["id"]],
            "idempotency_key": "batch-aapl-20261211-01",
        },
    )
    assert replay_after.status_code == 200
    assert replay_after.json()["idempotent_replay"] is True
    assert [o["status"] for o in replay_after.json()["orders"]] == ["filled", "cancelled"]

    # List filtering by symbol and status + single get
    filtered = client.get(
        "/api/v1/orders",
        params={"symbol": "aapl", "status": "filled"},
    )
    assert filtered.status_code == 200
    assert [o["id"] for o in filtered.json()["orders"]] == [order_1["id"]]

    detail = client.get(f"/api/v1/orders/{order_1['id']}")
    assert detail.status_code == 200
    assert detail.json()["filled_price"] == first_grid["buy_max_price"]

    # Demo reset clears all orders
    reset_resp = client.post("/api/v1/demo/reset")
    assert reset_resp.status_code == 200
    assert client.get("/api/v1/orders").json() == {"orders": []}


def test_cancel_reject_and_demo_simulation_guards(make_client: ClientFactory) -> None:
    clock = FixedClock(datetime(2026, 12, 11, 14, 0, tzinfo=UTC))
    self_hosted = make_client(app_mode="self_hosted", clock=clock)

    queued = self_hosted.post(
        "/api/v1/orders/queue",
        json={
            "orders": [
                _sample_lmt_draft(symbol="AAPL", shares=10, limit_price="228.50"),
                _sample_lmt_draft(symbol="NVDA", shares=5, limit_price="142.00"),
                _sample_lmt_draft(symbol="MSFT", shares=4, limit_price="418.00"),
            ]
        },
    ).json()["orders"]
    o1, o2, o3 = queued

    self_hosted.post(
        "/api/v1/orders/submit",
        json={"order_ids": [o1["id"]], "idempotency_key": "sh-1"},
    )

    assert self_hosted.post(f"/api/v1/orders/{o1['id']}/simulate-fill").status_code == 403
    assert self_hosted.post(f"/api/v1/orders/{o1['id']}/simulate-cancel").status_code == 403

    cancel_ok = self_hosted.post(f"/api/v1/orders/{o1['id']}/cancel")
    assert cancel_ok.status_code == 200
    assert cancel_ok.json()["status"] == "cancelled"
    assert self_hosted.post(f"/api/v1/orders/{o1['id']}/cancel").status_code == 409

    assert (
        self_hosted.post(f"/api/v1/orders/{o2['id']}/reject", json={"reason": "   "}).status_code
        == 422
    )
    rej_ok = self_hosted.post(
        f"/api/v1/orders/{o2['id']}/reject",
        json={"reason": "價位過高，人工退回"},
    )
    assert rej_ok.status_code == 200
    assert rej_ok.json()["status"] == "rejected"
    assert rej_ok.json()["rejection_reason"] == "價位過高，人工退回"
    assert (
        self_hosted.post(f"/api/v1/orders/{o2['id']}/reject", json={"reason": "again"}).status_code
        == 409
    )

    assert self_hosted.post(f"/api/v1/orders/{o3['id']}/cancel").json()["status"] == "cancelled"

    assert self_hosted.get("/api/v1/orders/missing").status_code == 404
    assert self_hosted.post("/api/v1/orders/missing/cancel").status_code == 404
    assert (
        self_hosted.post("/api/v1/orders/missing/reject", json={"reason": "x"}).status_code == 404
    )

    # Demo mode explicit filled_price / filled_shares + guards
    demo = make_client(app_mode="demo", clock=clock)
    d_orders = demo.post(
        "/api/v1/orders/queue",
        json={"orders": _sample_grid_buy_drafts()},
    ).json()["orders"]
    d1, d2 = d_orders

    assert demo.post(f"/api/v1/orders/{d1['id']}/simulate-fill").status_code == 409
    assert demo.post(f"/api/v1/orders/{d1['id']}/simulate-cancel").status_code == 409

    demo.post(
        "/api/v1/orders/submit",
        json={"order_ids": [d1["id"], d2["id"]], "idempotency_key": "demo-fill-test"},
    )

    assert (
        demo.post(
            f"/api/v1/orders/{d1['id']}/simulate-fill",
            json={"filled_price": "0"},
        ).status_code
        == 422
    )
    assert (
        demo.post(
            f"/api/v1/orders/{d1['id']}/simulate-fill",
            json={"filled_shares": 999},
        ).status_code
        == 422
    )

    fill_1 = demo.post(
        f"/api/v1/orders/{d1['id']}/simulate-fill",
        json={"filled_price": "221.105", "filled_shares": 10},
    )
    assert fill_1.status_code == 200
    assert fill_1.json()["filled_price"] == "221.10"
    assert fill_1.json()["filled_shares"] == 10

    fill_2 = demo.post(f"/api/v1/orders/{d2['id']}/simulate-fill")
    assert fill_2.status_code == 200
    assert fill_2.json()["filled_price"] == "218.53"
    assert fill_2.json()["filled_shares"] == 14

    assert demo.post(f"/api/v1/orders/{d1['id']}/simulate-fill").status_code == 409
    assert demo.post(f"/api/v1/orders/{d1['id']}/cancel").status_code == 409
    assert demo.post("/api/v1/orders/missing/simulate-fill").status_code == 404


def test_demo_orders_are_strictly_isolated_between_visitors(make_client: ClientFactory) -> None:
    visitor_a = make_client(app_mode="demo")
    visitor_b = make_client(app_mode="demo")

    created_a = visitor_a.post(
        "/api/v1/orders/queue",
        json={"orders": [_sample_lmt_draft(symbol="AAPL", shares=10, limit_price="228.50")]},
    ).json()["orders"]
    order_a_id = created_a[0]["id"]

    assert visitor_b.get("/api/v1/orders").json() == {"orders": []}
    assert visitor_b.get(f"/api/v1/orders/{order_a_id}").status_code == 404
    assert visitor_b.post(f"/api/v1/orders/{order_a_id}/cancel").status_code == 404
    assert (
        visitor_b.post(
            "/api/v1/orders/submit",
            json={"order_ids": [order_a_id], "idempotency_key": "steal-attempt"},
        ).status_code
        == 404
    )

    assert [o["id"] for o in visitor_a.get("/api/v1/orders").json()["orders"]] == [order_a_id]


def test_mock_broker_adapter_direct_async_edge_cases(
    db_session_factory: sessionmaker[Session],
) -> None:
    clock = FixedClock(datetime(2026, 12, 11, 15, 0, tzinfo=UTC))
    adapter = MockBrokerAdapter(db_session_factory, session_id="unit-test-session", clock=clock)

    async def _run() -> None:
        assert adapter.broker_name == "mock"

        with pytest.raises(ValidationError):
            validate_draft_batch([])
        with pytest.raises(ValidationError):
            normalize_order_draft(
                OrderDraft(
                    symbol="AAPL",
                    side="SELL",  # type: ignore[arg-type]
                    order_type="LMT",
                    source_kind="initial_base",
                    shares=1,
                    limit_price=Decimal("100.00"),
                )
            )
        with pytest.raises(ValidationError):
            normalize_order_draft(
                OrderDraft(
                    symbol="AAPL",
                    side="BUY",
                    order_type="MKT",  # type: ignore[arg-type]
                    source_kind="initial_base",
                    shares=1,
                    limit_price=Decimal("100.00"),
                )
            )
        with pytest.raises(ValidationError):
            normalize_order_draft(
                OrderDraft(
                    symbol="AAPL",
                    side="BUY",
                    order_type="LMT",
                    source_kind="unknown",  # type: ignore[arg-type]
                    shares=1,
                    limit_price=Decimal("100.00"),
                )
            )

        draft = OrderDraft(
            symbol="AAPL",
            side="BUY",
            order_type="LMT",
            source_kind="initial_base",
            shares=5,
            limit_price=Decimal("200.00"),
        )
        with pytest.raises(ValidationError):
            await adapter.queue_orders([draft], initial_status="submitted")  # type: ignore[arg-type]

        created = await adapter.queue_orders([draft], initial_status="pending_review")
        oid = created[0].id

        with pytest.raises(ValidationError):
            await adapter.submit_orders([], idempotency_key="k1")
        with pytest.raises(ValidationError):
            await adapter.submit_orders(["  "], idempotency_key="k1")
        with pytest.raises(ValidationError):
            await adapter.submit_orders([oid, oid], idempotency_key="k1")
        with pytest.raises(ValidationError):
            await adapter.submit_orders([oid], idempotency_key="   ")
        with pytest.raises(ValidationError):
            await adapter.submit_orders([oid], idempotency_key="k" * 129)
        with pytest.raises(NotFoundError):
            await adapter.mark_pending_review(["missing-id"])
        with pytest.raises(ValidationError):
            await adapter.list_orders(status="invalid")  # type: ignore[arg-type]

        first_res = await adapter.submit_orders([oid], idempotency_key="race-key")
        assert first_res.idempotent_replay is False

        original_get = Session.get
        original_flush = Session.flush
        calls = {"get": 0}

        def _fake_get(self_session: Session, entity: Any, ident: Any, **kwargs: Any) -> Any:
            calls["get"] += 1
            if calls["get"] == 1:
                return None
            return original_get(self_session, entity, ident, **kwargs)

        def _fake_flush(self_session: Session, *args: Any, **kwargs: Any) -> None:
            raise IntegrityError("INSERT INTO order_submissions", {}, Exception("duplicate key"))

        second = await adapter.queue_orders([draft], initial_status="pending_review")
        with (
            patch.object(Session, "get", _fake_get),
            patch.object(Session, "flush", _fake_flush),
            pytest.raises(IdempotencyConflictError),
        ):
            await adapter.submit_orders([second[0].id], idempotency_key="race-key")

        with pytest.raises(OrderStateError):
            await adapter.submit_orders([oid], idempotency_key="another-key")

        filled = await adapter.simulate_fill(oid)
        assert filled.filled_price == Decimal("200.00")
        assert filled.filled_shares == 5
        assert original_flush is Session.flush

    asyncio.run(_run())
