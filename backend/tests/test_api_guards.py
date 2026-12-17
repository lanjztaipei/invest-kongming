"""Tests for API_Guards (GC-05D..N), calculator HTTP formatting, holdings CRUD, and CORS."""

from __future__ import annotations


def test_gc05d_levels_exceed_100_returns_422(make_client) -> None:
    client = make_client()
    resp = client.post(
        "/api/v1/calculator/compute",
        json={
            "symbol": "AAPL",
            "budget": 10000,
            "initial_price": 100,
            "base_ratio": 0.3,
            "grid_step_atr_mult": 0.05,
            "trail_buffer_atr_mult": 0.1,
            "take_profit_atr_mult": 0.5,
            "max_depth_atr_mult": 6,
            "atr_14_pct": 0.025,
            "atr_50_pct": 0.02,
        },
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "VALIDATION_ERROR"


def test_gc05e_grid_step_ge_1_returns_422(make_client) -> None:
    client = make_client()
    resp = client.post(
        "/api/v1/calculator/compute",
        json={
            "symbol": "AAPL",
            "budget": 10000,
            "initial_price": 100,
            "base_ratio": 0.3,
            "grid_step_atr_mult": 2.0,
            "trail_buffer_atr_mult": 0.1,
            "take_profit_atr_mult": 0.5,
            "max_depth_atr_mult": 6,
            "atr_14_pct": 0.6,
            "atr_50_pct": 0.02,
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
            "grid_step_atr_mult": "0.6",
            "trail_buffer_atr_mult": "0.1",
            "take_profit_atr_mult": "0.5",
            "max_depth_atr_mult": "6",
            "atr_14_pct": "0.025",
            "atr_50_pct": "0.02",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["symbol"] == "AAPL"
    assert body["mode"] == "new"
    assert body["params_summary"] == {
        "effective_atr_pct": "0.025000",
        "grid_step_pct": "0.015000",
        "trail_buffer_pct": "0.002500",
        "stop_limit_slippage_pct": "0.001250",
        "take_profit_pct": "0.012500",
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
            "grid_step_atr_mult": "0.6",
            "trail_buffer_atr_mult": "0.1",
            "take_profit_atr_mult": "0.5",
            "max_depth_atr_mult": "1.2",
            "atr_14_pct": "0.02567",
            "atr_50_pct": "0.05",
            "holdings": [
                {"id": "lot-1", "type": "base", "price": "1000", "shares": 30},
                {"id": "lot-2", "type": "grid", "price": "970", "shares": 25},
            ],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    # 0.1 * 0.02567 = 0.002567 (0.2567%) -> 0.0026 (0.26%), formatted to 6 decimals
    assert body["params_summary"]["trail_buffer_pct"] == "0.002600"
    assert body["params_summary"]["stop_limit_slippage_pct"] == "0.001284"
    assert body["dashboard"]["anchor_price"] == "1000.00"
    assert body["holdings"][1]["take_profit_trail_pct"] == "0.002600"
    assert body["holdings"][1]["reverse_buy"]["buy_trail_pct"] == "0.002600"
    assert body["holdings"][1]["reverse_buy"]["buy_max_price"] == "955.46"
    assert body["holdings"][1]["reverse_buy"]["buy_stop_limit_price"] == "956.69"
    assert body["future_grid"][0]["level"] == 2
    assert body["future_grid"][0]["buy_trail_pct"] == "0.002600"
    assert body["future_grid"][0]["reverse_sell"]["sell_trail_pct"] == "0.002600"
    assert body["future_grid"][0]["buy_max_price"] == "943.35"
    assert body["future_grid"][0]["buy_stop_limit_price"] == "944.56"


def test_calculator_compute_cumulative_post_retain_pool_in_api_response(make_client) -> None:
    client = make_client()
    resp = client.post(
        "/api/v1/calculator/compute",
        json={
            "symbol": "AAPL",
            "budget": "20000",
            "initial_price": "100",
            "base_ratio": "0.3",
            "grid_step_atr_mult": "0.6",
            "trail_buffer_atr_mult": "0.1",
            "take_profit_atr_mult": "0.5",
            "max_depth_atr_mult": "6",
            "base_profit_pool": "80",
            "atr_14_pct": "0.04",
            "atr_50_pct": "0.05",
            "holdings": [
                {"id": "base-1", "type": "base", "price": "100", "shares": 30},
                {"id": "grid-hi", "type": "grid", "price": "97.00", "shares": 25},
                {"id": "grid-lo", "type": "grid", "price": "96.50", "shares": 25},
            ],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    _, grid_hi, grid_lo = body["holdings"]
    assert grid_lo["retain_shares"] == 0
    assert grid_lo["projected_base_pool"] == "93.00"
    assert grid_hi["retain_shares"] == 1
    assert grid_hi["sell_shares"] == 24
    assert grid_hi["projected_base_pool"] == "7.32"


def test_calculator_compute_rebalance_fixed_anchor_and_absolute_levels(make_client) -> None:
    client = make_client()
    resp = client.post(
        "/api/v1/calculator/compute",
        json={
            "symbol": "AAPL",
            "budget": "10000",
            "initial_price": "100",
            "base_ratio": "0.3",
            "grid_step_atr_mult": "0.6",
            "trail_buffer_atr_mult": "0.1",
            "take_profit_atr_mult": "0.5",
            "max_depth_atr_mult": "2.4",
            "atr_14_pct": "0.04",
            "atr_50_pct": "0.05",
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


def test_gc05f_gc05h_gc05i_gc05j_gc05k_holdings_lifecycle(make_client) -> None:
    client = make_client()

    # GC-05H: PUT /holdings/AAPL (no lots yet) -> auto-creates base lot 30 @ 100.00
    resp_h = client.put(
        "/api/v1/holdings/AAPL",
        json={
            "budget": 10000,
            "initial_price": 100,
            "base_ratio": 0.3,
            "grid_step_atr_mult": 0.6,
            "trail_buffer_atr_mult": 0.1,
            "take_profit_atr_mult": 0.5,
            "max_depth_atr_mult": 6,
        },
    )
    assert resp_h.status_code == 200
    body_h = resp_h.json()
    assert body_h["symbol"] == "AAPL"
    assert len(body_h["lots"]) == 1
    base_lot = body_h["lots"][0]
    assert base_lot["type"] == "base"
    assert base_lot["price"] == "100.00"
    assert base_lot["shares"] == 30
    assert base_lot["id"]

    # GC-05F: POST /holdings/AAPL/lots adding second base lot -> 409 BASE_LOT_EXISTS & DB untouched
    before_state = client.get("/api/v1/holdings/AAPL").json()
    resp_f = client.post(
        "/api/v1/holdings/AAPL/lots",
        json={"type": "base", "price": 95, "shares": 10},
    )
    assert resp_f.status_code == 409
    assert resp_f.json()["code"] == "BASE_LOT_EXISTS"
    assert client.get("/api/v1/holdings/AAPL").json() == before_state

    # GC-05I: PUT /holdings/AAPL changing initial_price to 90 -> existing base lot untouched
    resp_i = client.put(
        "/api/v1/holdings/AAPL",
        json={
            "budget": 10000,
            "initial_price": 90,
            "base_ratio": 0.3,
            "grid_step_atr_mult": 0.6,
            "trail_buffer_atr_mult": 0.1,
            "take_profit_atr_mult": 0.5,
            "max_depth_atr_mult": 6,
        },
    )
    assert resp_i.status_code == 200
    body_i = resp_i.json()
    assert body_i["initial_price"] == "90.00"
    assert len(body_i["lots"]) == 1
    assert body_i["lots"][0]["price"] == "100.00"
    assert body_i["lots"][0]["shares"] == 30

    # GC-05J: PUT /holdings/NVDA with initial_base_shares=0 -> lots == []
    resp_j = client.put(
        "/api/v1/holdings/NVDA",
        json={
            "budget": 100,
            "initial_price": 500,
            "base_ratio": 0.3,
            "grid_step_atr_mult": 0.6,
            "trail_buffer_atr_mult": 0.1,
            "take_profit_atr_mult": 0.5,
            "max_depth_atr_mult": 6,
        },
    )
    assert resp_j.status_code == 200
    assert resp_j.json()["lots"] == []

    # GET /holdings lists both AAPL and NVDA
    resp_list = client.get("/api/v1/holdings")
    assert resp_list.status_code == 200
    assert resp_list.json() == {"symbols": ["AAPL", "NVDA"]}

    # GC-05K: DELETE all lots of AAPL, then PUT /holdings/AAPL -> re-creates base lot 30 @ 100.00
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

    # DELETE /holdings/NVDA
    resp_del_sym = client.delete("/api/v1/holdings/NVDA")
    assert resp_del_sym.status_code == 200
    assert resp_del_sym.json() == {"deleted": True, "symbol": "NVDA"}
    assert client.get("/api/v1/holdings").json() == {"symbols": ["AAPL"]}


def test_gc05l_not_found_404(make_client) -> None:
    client = make_client()

    # Nonexistent symbol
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
    assert (
        client.post(
            "/api/v1/holdings/MISSING/lots/fake-id/settle",
            json={"exit_price": 105},
        ).status_code
        == 404
    )

    # Existing symbol, nonexistent lot_id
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

    r_settle = client.post(
        "/api/v1/holdings/AAPL/lots/no-such-lot/settle",
        json={"exit_price": 105},
    )
    assert r_settle.status_code == 404
    assert r_settle.json()["code"] == "NOT_FOUND"


def test_gc05m_and_gc05n_settle(make_client) -> None:
    client = make_client()

    # Setup GC-06 initial state: budget=10000, base_ratio=0.3, realized_profit=500, base_profit_pool=90
    # Create with budget=10000, initial_price=100, base_ratio=0.3 -> base lot 30 @ 100
    r_init = client.put(
        "/api/v1/holdings/AAPL",
        json={
            "budget": 10000,
            "initial_price": 100,
            "base_ratio": 0.3,
            "grid_step_atr_mult": 0.6,
            "trail_buffer_atr_mult": 0.1,
            "take_profit_atr_mult": 0.5,
            "max_depth_atr_mult": 1.2,
            "atr_14_pct": 0.04,
            "atr_50_pct": 0.05,
            "atr_source": "manual",
            "atr_date": "2026-11-20",
        },
    )
    assert r_init.status_code == 200
    base_id = r_init.json()["lots"][0]["id"]

    # Update realized_profit=500, base_profit_pool=90 without altering existing base lot (30 @ 100)
    r_upd = client.put(
        "/api/v1/holdings/AAPL",
        json={
            "budget": 10000,
            "initial_price": 100,
            "base_ratio": 0.3,
            "grid_step_atr_mult": 0.6,
            "trail_buffer_atr_mult": 0.1,
            "take_profit_atr_mult": 0.5,
            "max_depth_atr_mult": 1.2,
            "realized_profit": 500,
            "base_profit_pool": 90,
        },
    )
    assert r_upd.status_code == 200
    # Retained ATR fields when omitted on update
    assert r_upd.json()["atr_14_pct"] == "0.040000"
    assert r_upd.json()["atr_50_pct"] == "0.050000"
    assert r_upd.json()["atr_source"] == "manual"
    assert r_upd.json()["atr_date"] == "2026-11-20"

    # Add grid lot-2: 25 shares @ 96.5
    r_add = client.post(
        "/api/v1/holdings/AAPL/lots",
        json={"type": "grid", "price": 96.5, "shares": 25, "filled_at": "2026-11-20", "note": "L1"},
    )
    assert r_add.status_code == 200
    lot2_id = r_add.json()["id"]

    # GC-05M (1): settle on base lot -> 422
    r_m1 = client.post(
        f"/api/v1/holdings/AAPL/lots/{base_id}/settle",
        json={"exit_price": 110},
    )
    assert r_m1.status_code == 422
    assert r_m1.json()["code"] == "VALIDATION_ERROR"

    # GC-05M (2): exit_price <= lot.price -> 422
    r_m2 = client.post(
        f"/api/v1/holdings/AAPL/lots/{lot2_id}/settle",
        json={"exit_price": 96.50},
    )
    assert r_m2.status_code == 422
    assert r_m2.json()["code"] == "VALIDATION_ERROR"

    # GC-05M (3): retain_shares * exit_price > available_base_pool (104.475; 2 * 98.43 = 196.86) -> 422
    r_m3 = client.post(
        f"/api/v1/holdings/AAPL/lots/{lot2_id}/settle",
        json={"exit_price": 98.43, "retain_shares": 2},
    )
    assert r_m3.status_code == 422
    assert r_m3.json()["code"] == "VALIDATION_ERROR"

    # GC-05N: settle lot-2 at exit_price=98.43 with retain_shares omitted
    r_n = client.post(
        f"/api/v1/holdings/AAPL/lots/{lot2_id}/settle",
        json={"exit_price": 98.43},
    )
    assert r_n.status_code == 200
    body_n = r_n.json()
    assert body_n["settlement"]["settlement_id"]
    assert body_n["settlement"] == {
        "settlement_id": body_n["settlement"]["settlement_id"],
        "lot_id": lot2_id,
        "exit_price": "98.43",
        "realized_gain": "48.25",
        "gross_gain": "48.25",
        "buy_fee": "0.00",
        "sell_fee": "0.00",
        "total_fee": "0.00",
        "net_gain": "48.25",
        "fee_drag_pct": "0.000000",
        "retain_shares": 1,
        "sell_shares": 24,
        "realized_profit": "548.25",
        "realized_fees": "0.00",
        "base_profit_pool": "6.04",
    }
    holding = body_n["holding"]
    assert holding["realized_profit"] == "548.25"
    assert holding["base_profit_pool"] == "6.04"
    assert len(holding["lots"]) == 1
    assert holding["lots"][0]["id"] == base_id
    assert holding["lots"][0]["type"] == "base"
    assert holding["lots"][0]["shares"] == 31
    assert holding["lots"][0]["price"] == "99.95"


def test_settle_creates_base_lot_when_none_exists(make_client) -> None:
    client = make_client()
    # Create NVDA with initial_base_shares=0 (no base lot), then add a grid lot and settle with retain_shares=1
    client.put(
        "/api/v1/holdings/NVDA",
        json={
            "budget": 100,
            "initial_price": 500,
            "base_ratio": 0.3,
            "realized_profit": 0,
            "base_profit_pool": 90,
        },
    )
    r_add = client.post(
        "/api/v1/holdings/NVDA/lots",
        json={"type": "grid", "price": 96.5, "shares": 25},
    )
    lot_id = r_add.json()["id"]

    r_settle = client.post(
        f"/api/v1/holdings/NVDA/lots/{lot_id}/settle",
        json={"exit_price": 98.43},
    )
    assert r_settle.status_code == 200
    body = r_settle.json()
    assert body["settlement"]["retain_shares"] == 1
    assert body["settlement"]["sell_shares"] == 24
    assert len(body["holding"]["lots"]) == 1
    new_base = body["holding"]["lots"][0]
    assert new_base["type"] == "base"
    assert new_base["shares"] == 1
    assert new_base["price"] == "98.43"


def test_update_lot_conflict_and_put_holdings_atr_validation(make_client) -> None:
    client = make_client()
    client.put(
        "/api/v1/holdings/AAPL",
        json={
            "budget": 10000,
            "initial_price": 100,
            "base_ratio": 0.3,
            "atr_14_pct": 0.04,
            "atr_50_pct": 0.05,
        },
    )
    grid_id = client.post(
        "/api/v1/holdings/AAPL/lots",
        json={"type": "grid", "price": 96.5, "shares": 10},
    ).json()["id"]

    # Updating grid lot to type=base when base already exists -> 409 BASE_LOT_EXISTS
    r_conflict = client.put(
        f"/api/v1/holdings/AAPL/lots/{grid_id}",
        json={"type": "base", "price": 96.5, "shares": 10},
    )
    assert r_conflict.status_code == 409
    assert r_conflict.json()["code"] == "BASE_LOT_EXISTS"

    # Normal grid lot update succeeds
    r_ok = client.put(
        f"/api/v1/holdings/AAPL/lots/{grid_id}",
        json={"type": "grid", "price": 96.0, "shares": 12, "note": "updated"},
    )
    assert r_ok.status_code == 200
    updated_lot = next(lot for lot in r_ok.json()["lots"] if lot["id"] == grid_id)
    assert updated_lot["price"] == "96.00"
    assert updated_lot["shares"] == 12
    assert updated_lot["note"] == "updated"

    # Partial ATR (only atr_14_pct) -> 422
    r_partial = client.put(
        "/api/v1/holdings/AAPL",
        json={"budget": 10000, "initial_price": 100, "base_ratio": 0.3, "atr_14_pct": 0.03},
    )
    assert r_partial.status_code == 422
    assert r_partial.json()["code"] == "VALIDATION_ERROR"

    # Updating grid_step_atr_mult such that grid_step_atr_mult * existing effective_atr_pct >= 1 (25 * 0.05 = 1.25 >= 1) -> 422
    r_bad_step = client.put(
        "/api/v1/holdings/AAPL",
        json={"budget": 10000, "initial_price": 100, "base_ratio": 0.3, "grid_step_atr_mult": 25},
    )
    assert r_bad_step.status_code == 422
    assert r_bad_step.json()["code"] == "VALIDATION_ERROR"


def test_cors_and_request_validation_error_format(make_client) -> None:
    client = make_client(cors_origins=("http://localhost:5173",))

    # CORS preflight
    r_opt = client.options(
        "/api/v1/holdings",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert r_opt.status_code == 200
    assert r_opt.headers.get("access-control-allow-origin") == "http://localhost:5173"

    # Pydantic validation error returns standardized {code, message}
    r_bad = client.post("/api/v1/calculator/compute", json={"symbol": "AAPL"})
    assert r_bad.status_code == 422
    body = r_bad.json()
    assert set(body.keys()) == {"code", "message"}
    assert body["code"] == "VALIDATION_ERROR"

    # Health check
    assert client.get("/health").json() == {"status": "ok"}
