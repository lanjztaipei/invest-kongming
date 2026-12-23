"""Pure IBKR TWS BasketTrader CSV exporter for buy-only grid orders (Decimal-only, no I/O).

Outputs UTF-8 (no BOM), comma-separated without spaces, LF line endings, and no
scientific notation. Aligns with TWS native "Save Orders as Basket" columns for
both standard ``LMT`` buy orders (``initial_base``) and Adjustable Stop -> Trailing
Stop Limit buy orders (``future_grid_buy``, ``STP LMT`` -> ``TRAIL LIMIT``, ``Rth=TRUE``).
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Final, Literal

from app.core.decimal_utils import ONE, ZERO, decimal_context, fmt_price, round_price
from app.core.errors import ValidationError
from app.core.strategy import validate_symbol

OrderType = Literal["LMT", "STP_LMT"]
TimeInForce = Literal["GTC", "DAY"]

VALID_ORDER_TYPES: Final[frozenset[str]] = frozenset({"LMT", "STP_LMT"})
VALID_TIF: Final[frozenset[str]] = frozenset({"GTC", "DAY"})
ACCOUNT_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[A-Z0-9]{1,24}$")
# Dangerous leading chars for spreadsheet/CSV formula injection
_CSV_FORMULA_PREFIXES: Final[tuple[str, ...]] = ("=", "+", "-", "@", "\t", "\r")

# Dummy parent STP LMT multipliers: safely above current/reference market price
# (preventing accidental pre-trigger fill) yet comfortably within TWS's +100% price cap.
DUMMY_STOP_MULTIPLIER: Final[Decimal] = Decimal("1.50")
DUMMY_LIMIT_BUFFER_MULTIPLIER: Final[Decimal] = Decimal("1.01")
MIN_PRICE_TICK: Final[Decimal] = Decimal("0.01")

BASE_TWS_CSV_HEADERS: Final[tuple[str, ...]] = (
    "Action",
    "Quantity",
    "Symbol",
    "SecType",
    "Exchange",
    "Currency",
    "TimeInForce",
    "OrderType",
    "LmtPrice",
    "AuxPrice",
    "StopPrice",
    "AdjOrderType",
    "AdjStopPrice",
    "AdjStopLmtPrice",
    "TriggerPrice",
    "AdjTrailingAmt",
    "AdjustableTrailingUnit",
    "Rth",
)


@dataclass(frozen=True)
class TwsBasketOrderInput:
    """Single buy-only order row to be serialized into a TWS BasketTrader CSV."""

    symbol: str
    order_type: OrderType
    shares: int
    trigger_price: Decimal | None = None
    stop_price: Decimal | None = None
    limit_price: Decimal | None = None
    trail_pct: Decimal | None = None


@dataclass(frozen=True)
class TwsBasketCsvResult:
    """Rendered CSV payload and suggested attachment filename."""

    filename: str
    csv_text: str
    row_count: int


def _validate_account(account: str | None) -> str | None:
    if account is None:
        return None
    cleaned = account.strip().upper()
    if not cleaned:
        return None
    if not ACCOUNT_PATTERN.fullmatch(cleaned):
        raise ValidationError("account 格式不合法，僅允許 1～24 碼英數字（例如 U1234567）")
    return cleaned


def _validate_positive_decimal(value: Decimal, field_name: str) -> Decimal:
    if not isinstance(value, Decimal) or not value.is_finite() or value <= ZERO:
        raise ValidationError(f"{field_name} 必須為大於 0 的有限數值")
    return value


def _sanitize_csv_cell(value: str, field_name: str) -> str:
    """Guard against CSV/formula injection and embedded control characters."""
    if "\n" in value or "\r" in value or "\x00" in value:
        raise ValidationError(f"匯出欄位 {field_name} 包含不合法控制字元")
    if value and value[0] in _CSV_FORMULA_PREFIXES:
        raise ValidationError(f"匯出欄位 {field_name} 包含潛在公式注入前綴字元：{value[0]!r}")
    return value


def _format_trailing_pct_number(trail_pct: Decimal) -> str:
    """Convert decimal ratio (e.g. 0.0075) into plain percent number string (e.g. '0.75')."""
    with decimal_context():
        pct = (trail_pct * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
        normalized = pct.normalize()
        # Avoid "-0" and scientific notation (e.g. "1E+1" -> "10")
        if normalized == ZERO:
            return "0"
        return format(normalized, "f")


def compute_dummy_stop_limit_prices(
    *,
    reference_price: Decimal | None,
    trigger_price: Decimal,
    stop_price: Decimal,
    limit_price: Decimal,
) -> tuple[Decimal, Decimal]:
    """Compute safe dummy parent STP LMT (stop, limit) prices for TWS adjustable buy orders.

    The parent ``STP LMT`` sits +50% above ``anchor = max(reference_price, limit, stop, trigger)``
    with limit +1% above dummy stop (+51.5% total): far above market so it never triggers
    prematurely before price falls to ``TriggerPrice``, while staying comfortably inside
    TWS's default +100% price-cap precautionary limit.
    """
    anchor = max(trigger_price, stop_price, limit_price)
    if reference_price is not None:
        _validate_positive_decimal(reference_price, "reference_price")
        anchor = max(anchor, reference_price)

    with decimal_context():
        dummy_stop = max(
            round_price(anchor * DUMMY_STOP_MULTIPLIER),
            round_price(anchor + MIN_PRICE_TICK),
        )
        dummy_limit = max(
            round_price(dummy_stop * DUMMY_LIMIT_BUFFER_MULTIPLIER),
            round_price(dummy_stop + MIN_PRICE_TICK),
        )
    return dummy_stop, dummy_limit


def build_tws_basket_filename(symbols: Sequence[str], *, export_date: date) -> str:
    """Build deterministic CSV attachment filename like ``kongming-basket-GLDM-20261223.csv``."""
    unique_symbols = sorted({validate_symbol(s) for s in symbols})
    if len(unique_symbols) == 1:
        # Replace dots with underscores only if needed? Keep alphanumeric/dot/hyphen safe for headers
        safe_tag = re.sub(r"[^A-Z0-9\-]", "_", unique_symbols[0])
    else:
        safe_tag = "MULTI"
    return f"kongming-basket-{safe_tag}-{export_date.strftime('%Y%m%d')}.csv"


def _serialize_order_row(
    order: TwsBasketOrderInput,
    *,
    time_in_force: TimeInForce,
    reference_price: Decimal | None,
    account: str | None,
) -> list[str]:
    symbol = validate_symbol(order.symbol)
    if symbol[0] in _CSV_FORMULA_PREFIXES:
        raise ValidationError(f"symbol {symbol!r} 不可為公式注入前綴字元開頭")
    if isinstance(order.shares, bool) or not isinstance(order.shares, int) or order.shares < 1:
        raise ValidationError("shares 必須為 >= 1 的整數")

    if order.order_type == "LMT":
        if order.limit_price is None:
            raise ValidationError("LMT 買單必須提供 limit_price")
        limit_price = round_price(_validate_positive_decimal(order.limit_price, "limit_price"))
        row_map: dict[str, str] = {
            "Action": "BUY",
            "Quantity": str(order.shares),
            "Symbol": symbol,
            "SecType": "STK",
            "Exchange": "SMART",
            "Currency": "USD",
            "TimeInForce": time_in_force,
            "OrderType": "LMT",
            "LmtPrice": fmt_price(limit_price),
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
    elif order.order_type == "STP_LMT":
        if order.stop_price is None or order.limit_price is None:
            raise ValidationError("STP_LMT 買單必須同時提供 stop_price 與 limit_price")
        stop_price = round_price(_validate_positive_decimal(order.stop_price, "stop_price"))
        limit_price = round_price(_validate_positive_decimal(order.limit_price, "limit_price"))
        if limit_price < stop_price:
            raise ValidationError("買進 STP_LMT 委託的 limit_price 不可低於 stop_price")

        if order.trail_pct is not None and (
            not order.trail_pct.is_finite() or order.trail_pct < ZERO or order.trail_pct >= ONE
        ):
            raise ValidationError("trail_pct 必須介於 [0, 1) 之間")

        is_adjustable = (
            order.trigger_price is not None
            and order.trail_pct is not None
            and order.trail_pct > ZERO
        )
        if is_adjustable:
            assert order.trigger_price is not None
            assert order.trail_pct is not None
            trigger_price = round_price(
                _validate_positive_decimal(order.trigger_price, "trigger_price")
            )
            dummy_stop, dummy_limit = compute_dummy_stop_limit_prices(
                reference_price=reference_price,
                trigger_price=trigger_price,
                stop_price=stop_price,
                limit_price=limit_price,
            )
            row_map = {
                "Action": "BUY",
                "Quantity": str(order.shares),
                "Symbol": symbol,
                "SecType": "STK",
                "Exchange": "SMART",
                "Currency": "USD",
                "TimeInForce": time_in_force,
                "OrderType": "STP LMT",
                "LmtPrice": fmt_price(dummy_limit),
                "AuxPrice": fmt_price(dummy_stop),
                "StopPrice": fmt_price(dummy_stop),
                "AdjOrderType": "TRAIL LIMIT",
                "AdjStopPrice": fmt_price(stop_price),
                "AdjStopLmtPrice": fmt_price(limit_price),
                "TriggerPrice": fmt_price(trigger_price),
                "AdjTrailingAmt": _format_trailing_pct_number(order.trail_pct),
                "AdjustableTrailingUnit": "%",
                "Rth": "TRUE",
            }
        else:
            row_map = {
                "Action": "BUY",
                "Quantity": str(order.shares),
                "Symbol": symbol,
                "SecType": "STK",
                "Exchange": "SMART",
                "Currency": "USD",
                "TimeInForce": time_in_force,
                "OrderType": "STP LMT",
                "LmtPrice": fmt_price(limit_price),
                "AuxPrice": fmt_price(stop_price),
                "StopPrice": fmt_price(stop_price),
                "AdjOrderType": "",
                "AdjStopPrice": "",
                "AdjStopLmtPrice": "",
                "TriggerPrice": "",
                "AdjTrailingAmt": "",
                "AdjustableTrailingUnit": "",
                "Rth": "TRUE",
            }
    else:  # pragma: no cover - defensive guard
        raise ValidationError(f"不支援匯出的委託單別：{order.order_type}")

    headers = list(BASE_TWS_CSV_HEADERS)
    if account is not None:
        headers.append("Account")
        row_map["Account"] = account

    return [_sanitize_csv_cell(row_map[col], col) for col in headers]


def render_tws_basket_csv(
    orders: Sequence[TwsBasketOrderInput],
    *,
    export_date: date,
    time_in_force: TimeInForce = "GTC",
    reference_price: Decimal | None = None,
    account: str | None = None,
) -> TwsBasketCsvResult:
    """Render one or more buy orders into a UTF-8 (no BOM) TWS BasketTrader CSV."""
    if not orders:
        raise ValidationError("至少須勾選一筆買單方可匯出 TWS Basket CSV")
    if time_in_force not in VALID_TIF:
        raise ValidationError(f"不支援的 TimeInForce：{time_in_force}（僅支援 GTC、DAY）")
    if reference_price is not None:
        _validate_positive_decimal(reference_price, "reference_price")

    cleaned_account = _validate_account(account)
    headers = list(BASE_TWS_CSV_HEADERS)
    if cleaned_account is not None:
        headers.append("Account")

    buf = io.StringIO()
    writer = csv.writer(
        buf,
        delimiter=",",
        lineterminator="\n",
        quoting=csv.QUOTE_MINIMAL,
    )
    writer.writerow(headers)

    symbols: list[str] = []
    for order in orders:
        symbols.append(order.symbol)
        writer.writerow(
            _serialize_order_row(
                order,
                time_in_force=time_in_force,
                reference_price=reference_price,
                account=cleaned_account,
            )
        )

    filename = build_tws_basket_filename(symbols, export_date=export_date)
    return TwsBasketCsvResult(
        filename=filename,
        csv_text=buf.getvalue(),
        row_count=len(orders),
    )
