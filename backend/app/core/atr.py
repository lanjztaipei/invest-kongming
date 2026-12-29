"""Pure bar filtering and Wilder ATR calculations."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.core.decimal_utils import ZERO, decimal_context, round_ratio
from app.core.errors import ValidationError


@dataclass(frozen=True)
class OHLCBar:
    """Single daily OHLC bar using exact Decimal prices."""

    date: date
    high: Decimal
    low: Decimal
    close: Decimal


@dataclass(frozen=True)
class WilderATRResult:
    """Output of Wilder's ATR calculation."""

    atr_pct: Decimal
    atr_pct_rounded: Decimal
    atr_series: tuple[tuple[date, Decimal], ...]


def filter_closed_bars(bars: Sequence[OHLCBar], latest_session: date) -> list[OHLCBar]:
    """Keep only bars with date <= latest_session, sorted ascending by date."""
    closed_bars = [bar for bar in bars if bar.date <= latest_session]
    closed_bars.sort(key=lambda bar: bar.date)
    return closed_bars


def compute_wilder_atr(bars: Sequence[OHLCBar], period: int) -> WilderATRResult:
    """Compute Wilder's original ATR and ATR% over `period` bars on pre-filtered daily bars.

    Requires at least `period + 1` bars (1 bar for prior close + `period` true ranges).
    true_range_t = max(high_t - low_t, |high_t - close_{t-1}|, |low_t - close_{t-1}|).
    First ATR (at bar index `period`) = simple average of the first `period` true ranges.
    Subsequent ATR_t = (ATR_{t-1} * (period - 1) + true_range_t) / period.
    ATR% = latest ATR / latest close.
    """
    if isinstance(period, bool) or not isinstance(period, int) or period < 1:
        raise ValidationError("ATR 期數 period 必須為正整數")
    if len(bars) < period + 1:
        raise ValidationError(
            f"K 棒數量不足，計算 ATR({period}) 至少需要 {period + 1} 根，實際僅 {len(bars)} 根"
        )

    latest_close = bars[-1].close
    if latest_close <= ZERO:
        raise ValidationError("最新收盤價必須大於 0")

    with decimal_context():
        period_dec = Decimal(period)
        period_minus_one = Decimal(period - 1)

        true_ranges: list[tuple[date, Decimal]] = []
        for bar_index in range(1, len(bars)):
            current_bar = bars[bar_index]
            previous_close = bars[bar_index - 1].close
            true_range = max(
                current_bar.high - current_bar.low,
                abs(current_bar.high - previous_close),
                abs(current_bar.low - previous_close),
            )
            true_ranges.append((current_bar.date, true_range))

        atr = sum((true_range for _, true_range in true_ranges[:period]), ZERO) / period_dec
        series: list[tuple[date, Decimal]] = [(true_ranges[period - 1][0], atr)]

        for bar_date, true_range in true_ranges[period:]:
            atr = (atr * period_minus_one + true_range) / period_dec
            series.append((bar_date, atr))

        atr_pct = atr / latest_close
        atr_pct_rounded = round_ratio(atr_pct)

        return WilderATRResult(
            atr_pct=atr_pct,
            atr_pct_rounded=atr_pct_rounded,
            atr_series=tuple(series),
        )
