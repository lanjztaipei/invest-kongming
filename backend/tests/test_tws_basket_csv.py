"""Unit and API tests for IBKR TWS BasketTrader CSV exporter (Phase 4.2)."""

from __future__ import annotations

import csv
import io
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.core.errors import ValidationError
from app.core.tws_basket_csv import (
    BASE_TWS_CSV_HEADERS,
    TwsBasketOrderInput,
    _sanitize_csv_cell,
    build_tws_basket_filename,
    compute_dummy_stop_limit_prices,
    render_tws_basket_csv,
)
from tests.conftest import ClientFactory, FixedClock


def test_render_adjustable_stp_lmt_and_lmt_csv_format_and_precision() -> None:
    result = render_tws_basket_csv(
        [
            TwsBasketOrderInput(
                symbol="gldm",
                order_type="LMT",
                shares=100,
                limit_price=Decimal("52.405"),  # banker's rounding -> 52.40
            ),
            TwsBasketOrderInput(
                symbol="GLDM",
                order_type="STP_LMT",
                shares=35,
                trigger_price=Decimal("51.88"),
                stop_price=Decimal("52.27"),
                limit_price=Decimal("52.37"),
                trail_pct=Decimal("0.007500"),
            ),
            TwsBasketOrderInput(
                symbol="GLDM",
                order_type="STP_LMT",
                shares=40,
                trigger_price=Decimal("51.36"),
                stop_price=Decimal("51.87"),
                limit_price=Decimal("51.97"),
                trail_pct=Decimal("0.100000"),  # 10% -> must serialize as "10", not "1E+1"
            ),
            TwsBasketOrderInput(
                symbol="GLDM",
                order_type="STP_LMT",
                shares=20,
                stop_price=Decimal("50.00"),
                limit_price=Decimal("50.20"),
                trail_pct=Decimal("0.000000"),  # non-adjustable plain STP LMT
            ),
        ],
        export_date=date(2026, 12, 23),
        reference_price=Decimal("52.40"),
    )

    assert result.filename == "kongming-basket-GLDM-20261223.csv"
    assert result.row_count == 4

    raw_bytes = result.csv_text.encode("utf-8")
    assert not raw_bytes.startswith(b"\xef\xbb\xbf")  # UTF-8 without BOM
    assert "\r" not in result.csv_text  # LF line endings

    lines = result.csv_text.strip().split("\n")
    assert len(lines) == 5
    # No spaces around commas in header
    assert lines[0] == ",".join(BASE_TWS_CSV_HEADERS)

    rows = list(csv.DictReader(io.StringIO(result.csv_text)))
    assert len(rows) == 4

    # Row 0: initial_base LMT
    assert rows[0] == {
        "Action": "BUY",
        "Quantity": "100",
        "Symbol": "GLDM",
        "SecType": "STK",
        "Exchange": "SMART",
        "Currency": "USD",
        "TimeInForce": "GTC",
        "OrderType": "LMT",
        "LmtPrice": "52.40",
        "AuxPrice": "",
        "StopPrice": "",
        "AdjOrderType": "",
        "AdjStopPrice": "",
        "AdjStopLmtPrice": "",
        "TriggerPrice": "",
        "AdjTrailingAmt": "",
        "AdjustableTrailingUnit": "",
        "Rth": "TRUE",
    }

    # Row 1: Adjustable Stop -> Trailing Stop Limit
    # Dummy stop = 52.40 * 1.50 = 78.60, dummy limit = 78.60 * 1.01 = 79.39 (within +100% cap)
    assert rows[1] == {
        "Action": "BUY",
        "Quantity": "35",
        "Symbol": "GLDM",
        "SecType": "STK",
        "Exchange": "SMART",
        "Currency": "USD",
        "TimeInForce": "GTC",
        "OrderType": "STP LMT",
        "LmtPrice": "79.39",
        "AuxPrice": "78.60",
        "StopPrice": "78.60",
        "AdjOrderType": "TRAIL LIMIT",
        "AdjStopPrice": "52.27",
        "AdjStopLmtPrice": "52.37",
        "TriggerPrice": "51.88",
        "AdjTrailingAmt": "0.75",
        "AdjustableTrailingUnit": "%",
        "Rth": "TRUE",
    }

    # Row 2: 10% trail formatted without scientific notation
    assert rows[2]["AdjTrailingAmt"] == "10"
    assert "E" not in rows[2]["AdjTrailingAmt"].upper()

    # Row 3: trail_pct == 0 -> plain STP LMT without Adj* columns
    assert rows[3]["OrderType"] == "STP LMT"
    assert rows[3]["AuxPrice"] == "50.00"
    assert rows[3]["StopPrice"] == "50.00"
    assert rows[3]["LmtPrice"] == "50.20"
    assert rows[3]["AdjOrderType"] == ""
    assert rows[3]["AdjTrailingAmt"] == ""
    assert rows[3]["Rth"] == "TRUE"


def test_optional_account_column_and_day_tif() -> None:
    result = render_tws_basket_csv(
        [
            TwsBasketOrderInput(
                symbol="AAPL",
                order_type="LMT",
                shares=10,
                limit_price=Decimal("228.50"),
            )
        ],
        export_date=date(2026, 12, 23),
        time_in_force="DAY",
        account=" du1234567 ",
    )
    rows = list(csv.DictReader(io.StringIO(result.csv_text)))
    assert list(rows[0].keys()) == [*BASE_TWS_CSV_HEADERS, "Account"]
    assert rows[0]["TimeInForce"] == "DAY"
    assert rows[0]["Account"] == "DU1234567"


def test_dummy_stop_limit_prices_stay_above_reference_and_under_100pct_cap() -> None:
    # Normal price
    d_stop, d_lmt = compute_dummy_stop_limit_prices(
        reference_price=Decimal("100.00"),
        trigger_price=Decimal("90.00"),
        stop_price=Decimal("90.45"),
        limit_price=Decimal("90.63"),
    )
    assert d_stop == Decimal("150.00")
    assert d_lmt == Decimal("151.50")
    assert Decimal("100.00") < d_stop < d_lmt < Decimal("200.00")

    # Penny stock edge case: ensures dummy_limit > dummy_stop > anchor
    p_stop, p_lmt = compute_dummy_stop_limit_prices(
        reference_price=None,
        trigger_price=Decimal("0.01"),
        stop_price=Decimal("0.01"),
        limit_price=Decimal("0.01"),
    )
    assert p_stop == Decimal("0.02")
    assert p_lmt == Decimal("0.03")


def test_filename_builder_single_dotted_and_multi_symbols() -> None:
    d = date(2026, 12, 23)
    assert build_tws_basket_filename(["GLDM"], export_date=d) == "kongming-basket-GLDM-20261223.csv"
    assert (
        build_tws_basket_filename(["brk.b"], export_date=d) == "kongming-basket-BRK_B-20261223.csv"
    )
    assert (
        build_tws_basket_filename(["AAPL", "NVDA"], export_date=d)
        == "kongming-basket-MULTI-20261223.csv"
    )


def test_csv_injection_and_validation_guards() -> None:
    # Direct cell sanitizer blocks formula prefixes and control chars
    for bad in ("=cmd|' /C calc'!A0", "+1+1", "-2+3", "@SUM(A1:A2)", "\t=1", "ok\n=1", "ok\r=1"):
        with pytest.raises(ValidationError):
            _sanitize_csv_cell(bad, "Symbol")

    # Symbol starting with '-' (matches generic regex, blocked by CSV injection guard)
    with pytest.raises(ValidationError):
        render_tws_basket_csv(
            [
                TwsBasketOrderInput(
                    symbol="-AAPL",
                    order_type="LMT",
                    shares=1,
                    limit_price=Decimal("100"),
                )
            ],
            export_date=date(2026, 12, 23),
        )

    # Account with formula injection characters rejected
    for bad_acc in ("=SUM(1,2)", "U123,BUY", "U123\n456", "U" * 25):
        with pytest.raises(ValidationError):
            render_tws_basket_csv(
                [
                    TwsBasketOrderInput(
                        symbol="AAPL",
                        order_type="LMT",
                        shares=1,
                        limit_price=Decimal("100"),
                    )
                ],
                export_date=date(2026, 12, 23),
                account=bad_acc,
            )

    # Empty orders / bad TIF / bad reference_price / bad order fields
    with pytest.raises(ValidationError):
        render_tws_basket_csv([], export_date=date(2026, 12, 23))
    with pytest.raises(ValidationError):
        render_tws_basket_csv(
            [
                TwsBasketOrderInput(
                    symbol="AAPL", order_type="LMT", shares=1, limit_price=Decimal("10")
                )
            ],
            export_date=date(2026, 12, 23),
            time_in_force="IOC",  # type: ignore[arg-type]
        )
    with pytest.raises(ValidationError):
        render_tws_basket_csv(
            [
                TwsBasketOrderInput(
                    symbol="AAPL", order_type="LMT", shares=1, limit_price=Decimal("10")
                )
            ],
            export_date=date(2026, 12, 23),
            reference_price=Decimal("0"),
        )
    with pytest.raises(ValidationError):
        render_tws_basket_csv(
            [
                TwsBasketOrderInput(
                    symbol="AAPL", order_type="LMT", shares=0, limit_price=Decimal("10")
                )
            ],
            export_date=date(2026, 12, 23),
        )
    with pytest.raises(ValidationError):
        render_tws_basket_csv(
            [TwsBasketOrderInput(symbol="AAPL", order_type="LMT", shares=1, limit_price=None)],
            export_date=date(2026, 12, 23),
        )
    with pytest.raises(ValidationError):
        render_tws_basket_csv(
            [
                TwsBasketOrderInput(
                    symbol="AAPL",
                    order_type="STP_LMT",
                    shares=1,
                    stop_price=Decimal("100"),
                    limit_price=Decimal("99"),
                )
            ],
            export_date=date(2026, 12, 23),
        )
    with pytest.raises(ValidationError):
        render_tws_basket_csv(
            [
                TwsBasketOrderInput(
                    symbol="AAPL",
                    order_type="STP_LMT",
                    shares=1,
                    stop_price=None,
                    limit_price=Decimal("100"),
                )
            ],
            export_date=date(2026, 12, 23),
        )
    with pytest.raises(ValidationError):
        render_tws_basket_csv(
            [
                TwsBasketOrderInput(
                    symbol="AAPL",
                    order_type="STP_LMT",
                    shares=1,
                    trigger_price=Decimal("95"),
                    stop_price=Decimal("96"),
                    limit_price=Decimal("97"),
                    trail_pct=Decimal("1.0"),
                )
            ],
            export_date=date(2026, 12, 23),
        )


def test_export_tws_csv_api_from_drafts_and_from_queued_order_ids(
    make_client: ClientFactory,
) -> None:
    clock = FixedClock(datetime(2026, 12, 23, 14, 0, tzinfo=UTC))
    client = make_client(app_mode="demo", clock=clock)

    # 1. Stateless export directly from Calculator drafts
    draft_resp = client.post(
        "/api/v1/orders/export-tws-csv",
        json={
            "reference_price": "52.40",
            "time_in_force": "GTC",
            "orders": [
                {
                    "symbol": "GLDM",
                    "side": "BUY",
                    "order_type": "STP_LMT",
                    "source_kind": "future_grid_buy",
                    "grid_level": 1,
                    "shares": 35,
                    "trigger_price": "51.88",
                    "stop_price": "52.04",
                    "limit_price": "52.09",
                    "trail_pct": "0.003000",
                }
            ],
        },
    )
    assert draft_resp.status_code == 200
    assert draft_resp.headers["content-type"].startswith("text/csv")
    assert (
        draft_resp.headers["content-disposition"]
        == 'attachment; filename="kongming-basket-GLDM-20261223.csv"'
    )
    assert draft_resp.headers["x-row-count"] == "1"
    assert not draft_resp.content.startswith(b"\xef\xbb\xbf")

    parsed = list(csv.DictReader(io.StringIO(draft_resp.text)))
    assert len(parsed) == 1
    assert parsed[0]["Symbol"] == "GLDM"
    assert parsed[0]["OrderType"] == "STP LMT"
    assert parsed[0]["AdjOrderType"] == "TRAIL LIMIT"
    assert parsed[0]["TriggerPrice"] == "51.88"
    assert parsed[0]["AdjStopPrice"] == "52.04"
    assert parsed[0]["AdjStopLmtPrice"] == "52.09"
    assert parsed[0]["AdjTrailingAmt"] == "0.3"
    assert parsed[0]["AdjustableTrailingUnit"] == "%"
    assert parsed[0]["Rth"] == "TRUE"
    assert "Account" not in parsed[0]

    # 2. Export from queued order_ids (Order Review Queue) with optional Account
    queue_resp = client.post(
        "/api/v1/orders/queue",
        json={
            "orders": [
                {
                    "symbol": "AAPL",
                    "side": "BUY",
                    "order_type": "LMT",
                    "source_kind": "initial_base",
                    "shares": 26,
                    "limit_price": "228.50",
                },
                {
                    "symbol": "NVDA",
                    "side": "BUY",
                    "order_type": "STP_LMT",
                    "source_kind": "future_grid_buy",
                    "grid_level": 2,
                    "shares": 20,
                    "trigger_price": "133.61",
                    "stop_price": "134.61",
                    "limit_price": "134.95",
                    "trail_pct": "0.007500",
                },
            ]
        },
    )
    order_ids = [item["id"] for item in queue_resp.json()["orders"]]

    queue_export = client.post(
        "/api/v1/orders/export-tws-csv",
        json={"order_ids": order_ids, "account": "U9988776"},
    )
    assert queue_export.status_code == 200
    assert (
        queue_export.headers["content-disposition"]
        == 'attachment; filename="kongming-basket-MULTI-20261223.csv"'
    )
    assert queue_export.headers["x-row-count"] == "2"
    q_rows = list(csv.DictReader(io.StringIO(queue_export.text)))
    assert [r["Symbol"] for r in q_rows] == ["AAPL", "NVDA"]
    assert all(r["Account"] == "U9988776" for r in q_rows)

    # 3. Session isolation: another visitor cannot export visitor 1's order_ids
    other_visitor = make_client(app_mode="demo", clock=clock)
    assert (
        other_visitor.post(
            "/api/v1/orders/export-tws-csv",
            json={"order_ids": order_ids},
        ).status_code
        == 404
    )

    # 4. API validation guards
    assert client.post("/api/v1/orders/export-tws-csv", json={}).status_code == 422
    assert (
        client.post(
            "/api/v1/orders/export-tws-csv",
            json={"orders": [], "order_ids": order_ids},
        ).status_code
        == 422
    )
    assert client.post("/api/v1/orders/export-tws-csv", json={"order_ids": []}).status_code == 422
    assert (
        client.post("/api/v1/orders/export-tws-csv", json={"order_ids": ["   "]}).status_code == 422
    )
    assert (
        client.post(
            "/api/v1/orders/export-tws-csv",
            json={"order_ids": [order_ids[0], order_ids[0]]},
        ).status_code
        == 422
    )
