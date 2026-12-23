"""Tests for API guards, calculator HTTP formatting, holdings CRUD, and CORS."""

from __future__ import annotations


def test_levels_exceed_100_returns_422(make_client) -> None:
    client = make_client()
    resp = client.post(
        "/api/v1/calculator/compute",
        json={
            "symbol": "AAPL",
            "budget": 10000,
            "initial_price": 100,
            "base_ratio": 0.3,
            "grid_step_pct": 0.005,
            "trail_buffer_pct": 0.002,
            "stop_limit_slippage_pct": 0.001,
            "max_depth_pct": 0.50,
        },
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "VALIDATION_ERROR"


def test_grid_step_ge_1_returns_422(make_client) -> None:
    client = make_client()
    resp = client.post(
        "/api/v1/calculator/compute",
        json={
            "symbol": "AAPL",
            "budget": 10000,
            "initial_price": 100,
            "base_ratio": 0.3,
            "grid_step_pct": 1.0,
            "trail_buffer_pct": 0.002,
            "stop_limit_slippage_pct": 0.001,
            "max_depth_pct": 0.20,
        },
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "VALIDATION_ERROR"


def test_calculator_compute_outputs_decimal_strings_gc01(make_client) -> None:
    client = make_client()
    resp = client.post(
        "/api/v1/calculator/compute",
        json={
            "symbol": "aapl",
            "budget": "10000",
            "initial_price": "100",
            "base_ratio": "0.3",
            "grid_step_pct": "0.015",
            "trail_buffer_pct": "0.0025",
            "stop_limit_slippage_pct": "0.00125",
            "max_depth_pct": "0.15",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["symbol"] == "AAPL"
    assert body["mode"] == "new"
    assert body["params_summary"] == {
        "grid_step_pct": "0.015000",
        "trail_buffer_pct": "0.002500",
        "stop_limit_slippage_pct": "0.001250",
        "max_depth_pct": "0.150000",
        "total_grid_levels": 10,
        "remaining_grid_levels": 10,
        "max_safe_drop_pct": "0.140270",
    }
    assert body["dashboard"]["invested_capital"] == "3000.00"
    assert body["dashboard"]["remaining_cash"] == "7000.00"
    assert body["dashboard"]["utilization_pct"] == "0.300000"
    assert body["dashboard"]["remaining_coverage_pct"] == "0.140270"
    assert body["dashboard"]["average_cost"] == "100.00"
    assert body["future_grid"][0]["buy_trigger_price"] == "98.50"
    assert body["future_grid"][0]["buy_max_price"] == "98.75"
    assert body["future_grid"][0]["buy_stop_limit_price"] == "98.87"
    assert body["future_grid"][0]["cumulative_investment"] == "3295.87"
    assert body["future_grid"][9]["buy_stop_limit_price"] == "86.29"
    assert body["future_grid"][9]["cumulative_investment"] == "9981.01"


def test_calculator_compute_rounds_trail_buffer_to_two_pct_decimals(make_client) -> None:
    client = make_client()
    resp = client.post(
        "/api/v1/calculator/compute",
        json={
            "symbol": "AAPL",
            "budget": "100000",
            "initial_price": "1000",
            "base_ratio": "0.3",
            "grid_step_pct": "0.03",
            "trail_buffer_pct": "0.002567",
            "stop_limit_slippage_pct": "0.0012835",
            "max_depth_pct": "0.06",
            "holdings": [
                {"id": "lot-1", "type": "base", "price": "1000", "shares": 30},
                {"id": "lot-2", "type": "grid", "price": "970", "shares": 25},
            ],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["params_summary"]["trail_buffer_pct"] == "0.002600"
    assert body["params_summary"]["stop_limit_slippage_pct"] == "0.001284"
    assert body["dashboard"]["anchor_price"] == "1000.00"
    assert body["future_grid"][0]["level"] == 2
    assert body["future_grid"][0]["buy_trail_pct"] == "0.002600"
    assert body["future_grid"][0]["buy_max_price"] == "943.35"
    assert body["future_grid"][0]["buy_stop_limit_price"] == "944.56"


def test_calculator_compute_rebalance_fixed_anchor_and_absolute_levels(make_client) -> None:
    client = make_client()
    resp = client.post(
        "/api/v1/calculator/compute",
        json={
            "symbol": "AAPL",
            "budget": "10000",
            "initial_price": "100",
            "base_ratio": "0.3",
            "grid_step_pct": "0.03",
            "trail_buffer_pct": "0.004",
            "stop_limit_slippage_pct": "0.002",
            "max_depth_pct": "0.12",
            "holdings": [
                {"id": "base-1", "type": "base", "price": "99.95", "shares": 31},
                {"id": "grid-1", "type": "grid", "price": "90.00", "shares": 25},
            ],
            "current_price": "92.00",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["mode"] == "rebalance"
    assert body["params_summary"]["total_grid_levels"] == 4
    assert body["params_summary"]["remaining_grid_levels"] == 3
    assert body["dashboard"]["anchor_price"] == "100.00"
    assert [
        (grid_level["level"], grid_level["buy_trigger_price"], grid_level["breached"])
        for grid_level in body["future_grid"]
    ] == [
        (2, "94.09", True),
        (3, "91.27", False),
        (4, "88.53", False),
    ]


def test_holdings_lifecycle_and_base_lot_guards(make_client) -> None:
    client = make_client()

    # PUT /holdings/AAPL (no lots yet) -> auto-creates base lot 30 @ 100.00
    resp_h = client.put(
        "/api/v1/holdings/AAPL",
        json={
            "budget": 10000,
            "initial_price": 100,
            "base_ratio": 0.3,
            "grid_step_pct": 0.02,
            "trail_buffer_pct": 0.005,
            "stop_limit_slippage_pct": 0.002,
            "max_depth_pct": 0.20,
        },
    )
    assert resp_h.status_code == 200
    body_h = resp_h.json()
    assert body_h["symbol"] == "AAPL"
    assert body_h["grid_step_pct"] == "0.020000"
    assert body_h["trail_buffer_pct"] == "0.005000"
    assert body_h["stop_limit_slippage_pct"] == "0.002000"
    assert body_h["max_depth_pct"] == "0.200000"
    assert len(body_h["lots"]) == 1
    base_lot = body_h["lots"][0]
    assert base_lot["type"] == "base"
    assert base_lot["price"] == "100.00"
    assert base_lot["shares"] == 30
    assert base_lot["id"]

    # POST /holdings/AAPL/lots adding second base lot -> 409 BASE_LOT_EXISTS & DB untouched
    before_state = client.get("/api/v1/holdings/AAPL").json()
    resp_f = client.post(
        "/api/v1/holdings/AAPL/lots",
        json={"type": "base", "price": 95, "shares": 10},
    )
    assert resp_f.status_code == 409
    assert resp_f.json()["code"] == "BASE_LOT_EXISTS"
    assert client.get("/api/v1/holdings/AAPL").json() == before_state

    # PUT /holdings/AAPL changing initial_price to 90 -> existing base lot untouched
    resp_i = client.put(
        "/api/v1/holdings/AAPL",
        json={
            "budget": 10000,
            "initial_price": 90,
            "base_ratio": 0.3,
            "grid_step_pct": 0.025,
            "trail_buffer_pct": 0.005,
            "stop_limit_slippage_pct": 0.002,
            "max_depth_pct": 0.20,
        },
    )
    assert resp_i.status_code == 200
    body_i = resp_i.json()
    assert body_i["initial_price"] == "90.00"
    assert body_i["grid_step_pct"] == "0.025000"
    assert len(body_i["lots"]) == 1
    assert body_i["lots"][0]["price"] == "100.00"
    assert body_i["lots"][0]["shares"] == 30

    # PUT /holdings/NVDA with initial_base_shares=0 -> lots == []
    resp_j = client.put(
        "/api/v1/holdings/NVDA",
        json={"budget": 100, "initial_price": 500, "base_ratio": 0.3},
    )
    assert resp_j.status_code == 200
    assert resp_j.json()["lots"] == []

    resp_list = client.get("/api/v1/holdings")
    assert resp_list.status_code == 200
    assert resp_list.json() == {"symbols": ["AAPL", "NVDA"]}

    # DELETE all lots of AAPL, then PUT /holdings/AAPL -> re-creates base lot 30 @ 100.00
    del_lot = client.delete(f"/api/v1/holdings/AAPL/lots/{base_lot['id']}")
    assert del_lot.status_code == 200
    assert del_lot.json()["lots"] == []

    resp_k = client.put(
        "/api/v1/holdings/AAPL",
        json={"budget": 10000, "initial_price": 100, "base_ratio": 0.3},
    )
    assert resp_k.status_code == 200
    body_k = resp_k.json()
    assert len(body_k["lots"]) == 1
    assert body_k["lots"][0]["type"] == "base"
    assert body_k["lots"][0]["price"] == "100.00"
    assert body_k["lots"][0]["shares"] == 30

    resp_del_sym = client.delete("/api/v1/holdings/NVDA")
    assert resp_del_sym.status_code == 200
    assert resp_del_sym.json() == {"deleted": True, "symbol": "NVDA"}
    assert client.get("/api/v1/holdings").json() == {"symbols": ["AAPL"]}


def test_not_found_404_and_removed_settlement_routes(make_client) -> None:
    client = make_client()

    assert client.get("/api/v1/holdings/MISSING").status_code == 404
    assert client.get("/api/v1/holdings/MISSING").json()["code"] == "NOT_FOUND"
    assert client.delete("/api/v1/holdings/MISSING").status_code == 404
    assert (
        client.post(
            "/api/v1/holdings/MISSING/lots",
            json={"type": "grid", "price": 90, "shares": 5},
        ).status_code
        == 404
    )
    assert (
        client.put(
            "/api/v1/holdings/MISSING/lots/fake-id",
            json={"type": "grid", "price": 90, "shares": 5},
        ).status_code
        == 404
    )
    assert client.delete("/api/v1/holdings/MISSING/lots/fake-id").status_code == 404

    # Settlement routes are removed in Phase 4.1 -> 404
    assert client.get("/api/v1/settlements/summary").status_code == 404
    assert client.get("/api/v1/holdings/AAPL/settlements").status_code == 404
    assert (
        client.post(
            "/api/v1/holdings/AAPL/lots/fake-id/settle",
            json={"exit_price": 105},
        ).status_code
        == 404
    )

    client.put(
        "/api/v1/holdings/AAPL",
        json={"budget": 10000, "initial_price": 100, "base_ratio": 0.3},
    )
    r_put = client.put(
        "/api/v1/holdings/AAPL/lots/no-such-lot",
        json={"type": "grid", "price": 95, "shares": 10},
    )
    assert r_put.status_code == 404
    assert r_put.json()["code"] == "NOT_FOUND"

    r_del = client.delete("/api/v1/holdings/AAPL/lots/no-such-lot")
    assert r_del.status_code == 404
    assert r_del.json()["code"] == "NOT_FOUND"


def test_update_lot_conflict_and_put_holdings_pct_validation(make_client) -> None:
    client = make_client()
    client.put(
        "/api/v1/holdings/AAPL",
        json={"budget": 10000, "initial_price": 100, "base_ratio": 0.3},
    )
    grid_id = client.post(
        "/api/v1/holdings/AAPL/lots",
        json={"type": "grid", "price": 96.5, "shares": 10},
    ).json()["id"]

    r_conflict = client.put(
        f"/api/v1/holdings/AAPL/lots/{grid_id}",
        json={"type": "base", "price": 96.5, "shares": 10},
    )
    assert r_conflict.status_code == 409
    assert r_conflict.json()["code"] == "BASE_LOT_EXISTS"

    r_ok = client.put(
        f"/api/v1/holdings/AAPL/lots/{grid_id}",
        json={"type": "grid", "price": 96.0, "shares": 12, "note": "updated"},
    )
    assert r_ok.status_code == 200
    updated_lot = next(lot for lot in r_ok.json()["lots"] if lot["id"] == grid_id)
    assert updated_lot["price"] == "96.00"
    assert updated_lot["shares"] == 12
    assert updated_lot["note"] == "updated"

    # Invalid percentage parameters -> 422
    r_bad_step = client.put(
        "/api/v1/holdings/AAPL",
        json={"budget": 10000, "initial_price": 100, "base_ratio": 0.3, "grid_step_pct": 1.2},
    )
    assert r_bad_step.status_code == 422
    assert r_bad_step.json()["code"] == "VALIDATION_ERROR"


def test_cors_and_request_validation_error_format(make_client) -> None:
    client = make_client(cors_origins=("http://localhost:5173",))

    r_opt = client.options(
        "/api/v1/holdings",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert r_opt.status_code == 200
    assert r_opt.headers.get("access-control-allow-origin") == "http://localhost:5173"

    r_bad = client.post("/api/v1/calculator/compute", json={"symbol": "AAPL"})
    assert r_bad.status_code == 422
    body = r_bad.json()
    assert set(body.keys()) == {"code", "message"}
    assert body["code"] == "VALIDATION_ERROR"

    assert client.get("/health").json() == {"status": "ok"}
