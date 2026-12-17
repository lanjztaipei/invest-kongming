"""YFinance bar fetcher and cached MarketDataProvider."""

from __future__ import annotations

import logging
import math
import os
import shutil
import tempfile
import threading
from collections.abc import Callable, Mapping
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import certifi
import pandas as pd
import yfinance as yf

from app.core.atr import OHLCBar, compute_wilder_atr, filter_closed_bars
from app.core.calendar import ET_TZ, get_latest_closed_session
from app.core.decimal_utils import ZERO, round_price, to_decimal
from app.core.errors import MarketDataUnavailableError, NotFoundError, ValidationError
from app.core.strategy import WarningItem, validate_symbol
from app.providers.base import Clock, MarketDataFetcher, MarketDataResult
from app.storage.atr_cache_store import AtrCacheEntry, AtrCacheRepository

logger = logging.getLogger("app.providers")

MIN_BARS_FOR_ATR50 = 51

_CA_BUNDLE_LOCK = threading.Lock()


def ensure_ascii_ca_bundle() -> Path | None:
    """Work around libcurl/curl_cffi error 77 on Windows when certifi path has non-ASCII chars.

    Intended to run once during application startup (FastAPI lifespan) so concurrent
    request threads never mutate process-wide ``os.environ`` or race on file writes.
    """
    with _CA_BUNDLE_LOCK:
        if os.environ.get("CURL_CA_BUNDLE"):
            return None
        ca_src = certifi.where()
        if ca_src.isascii():
            return None

        tmp_dir = Path(tempfile.gettempdir())
        ca_dst = tmp_dir / "invest_kongming_cacert.pem"
        src_size = Path(ca_src).stat().st_size
        if not ca_dst.exists() or ca_dst.stat().st_size != src_size:
            fd, tmp_name = tempfile.mkstemp(
                prefix="invest_kongming_cacert_",
                suffix=".tmp",
                dir=str(tmp_dir),
            )
            os.close(fd)
            try:
                shutil.copyfile(ca_src, tmp_name)
                os.replace(tmp_name, ca_dst)
            except BaseException:
                Path(tmp_name).unlink(missing_ok=True)
                raise

        os.environ["CURL_CA_BUNDLE"] = str(ca_dst)
        return ca_dst


def _extract_bar_date(bar_index: Any) -> date:
    if hasattr(bar_index, "date"):
        bar_date: date = bar_index.date()
        return bar_date
    return date.fromisoformat(str(bar_index)[:10])


def _resolve_meta_timezone(metadata: Mapping[str, Any]) -> ZoneInfo:
    tz_name = metadata.get("exchangeTimezoneName")
    if isinstance(tz_name, str) and tz_name.strip():
        try:
            return ZoneInfo(tz_name.strip())
        except ZoneInfoNotFoundError:
            pass
    return ET_TZ


def _parse_meta_market_date(metadata: Mapping[str, Any]) -> date | None:
    raw_time = metadata.get("regularMarketTime")
    if raw_time is None or isinstance(raw_time, bool):
        return None
    tz = _resolve_meta_timezone(metadata)
    if isinstance(raw_time, datetime):
        if raw_time.tzinfo is not None:
            return raw_time.astimezone(tz).date()
        return raw_time.date()
    if isinstance(raw_time, (int, float)) and not pd.isna(raw_time):
        try:
            return datetime.fromtimestamp(float(raw_time), tz=tz).date()
        except (OverflowError, OSError, ValueError):
            return None
    return None


def _parse_positive_decimal(value: Any, field_name: str) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        if pd.isna(value):
            return None
        parsed = to_decimal(float(value), field_name)
    except (TypeError, ValueError, ValidationError):
        return None
    return parsed if parsed > ZERO else None


def _build_trailing_bar_from_metadata(
    metadata: Mapping[str, Any],
    incomplete_rows: Mapping[date, tuple[Decimal | None, Decimal | None]],
) -> OHLCBar | None:
    meta_date = _parse_meta_market_date(metadata)
    if meta_date is None:
        return None

    close = _parse_positive_decimal(metadata.get("regularMarketPrice"), "regularMarketPrice")
    if close is None:
        return None

    row_high, row_low = incomplete_rows.get(meta_date, (None, None))
    high = (
        row_high
        if row_high is not None
        else _parse_positive_decimal(metadata.get("regularMarketDayHigh"), "regularMarketDayHigh")
    )
    low = (
        row_low
        if row_low is not None
        else _parse_positive_decimal(metadata.get("regularMarketDayLow"), "regularMarketDayLow")
    )
    if high is None or low is None or low > high:
        return None

    return OHLCBar(date=meta_date, high=high, low=low, close=close)


class YFinanceFetcher:
    """Fetches 2 years of auto-adjusted daily OHLC bars via yfinance (no `.info`)."""

    def fetch_daily_bars(self, symbol: str) -> list[OHLCBar]:
        ticker = yf.Ticker(symbol)
        history_df = ticker.history(period="2y", auto_adjust=True)
        if history_df is None or history_df.empty:
            return []

        bars: list[OHLCBar] = []
        incomplete_rows: dict[date, tuple[Decimal | None, Decimal | None]] = {}
        for bar_index, row in history_df.iterrows():
            bar_date = _extract_bar_date(bar_index)
            high = row.get("High")
            low = row.get("Low")
            close = row.get("Close")
            if pd.isna(high) or pd.isna(low) or pd.isna(close):
                incomplete_rows[bar_date] = (
                    _parse_positive_decimal(high, "High"),
                    _parse_positive_decimal(low, "Low"),
                )
                continue

            bars.append(
                OHLCBar(
                    date=bar_date,
                    high=to_decimal(float(high), "High"),
                    low=to_decimal(float(low), "Low"),
                    close=to_decimal(float(close), "Close"),
                )
            )

        try:
            metadata = getattr(ticker, "history_metadata", None)
        except Exception:
            metadata = None

        if isinstance(metadata, Mapping):
            repaired_bar = _build_trailing_bar_from_metadata(metadata, incomplete_rows)
            latest_valid_date = max((bar.date for bar in bars), default=None)
            if repaired_bar is not None and (
                latest_valid_date is None or repaired_bar.date > latest_valid_date
            ):
                logger.info(
                    "Repaired trailing daily bar for %s on %s from yfinance history_metadata",
                    symbol,
                    repaired_bar.date.isoformat(),
                )
                bars.append(repaired_bar)

        return bars


class MarketDataProvider:
    """Market data & ATR provider with XNYS calendar awareness and PostgreSQL caching."""

    def __init__(
        self,
        *,
        fetcher: MarketDataFetcher,
        cache_repo: AtrCacheRepository,
        clock: Clock,
        fallback_fetcher: MarketDataFetcher | None = None,
        upstream_cooldown_seconds: int = 180,
    ) -> None:
        if upstream_cooldown_seconds < 0:
            raise ValueError("upstream_cooldown_seconds must be >= 0")
        self._fetcher = fetcher
        self._cache_repo = cache_repo
        self._clock = clock
        self._fallback_fetcher = fallback_fetcher
        self._upstream_cooldown = timedelta(seconds=upstream_cooldown_seconds)
        self._cooldown_lock = threading.Lock()
        self._cooldown_until: datetime | None = None

    def _remaining_cooldown_seconds(self, now: datetime) -> int:
        if self._upstream_cooldown <= timedelta(0):
            return 0
        with self._cooldown_lock:
            if self._cooldown_until is None:
                return 0
            remaining = (self._cooldown_until - now).total_seconds()
            if remaining <= 0:
                self._cooldown_until = None
                return 0
            return max(1, math.ceil(remaining))

    def _activate_upstream_cooldown(self, now: datetime) -> None:
        if self._upstream_cooldown <= timedelta(0):
            return
        with self._cooldown_lock:
            self._cooldown_until = now + self._upstream_cooldown

    def _try_fallback_bars(
        self,
        normalized_symbol: str,
        latest_session: date,
    ) -> list[OHLCBar] | None:
        if self._fallback_fetcher is None:
            return None
        fallback_raw = self._fallback_fetcher.fetch_daily_bars(normalized_symbol)
        if not fallback_raw:
            return None
        fallback_closed = filter_closed_bars(fallback_raw, latest_session)
        if len(fallback_closed) < MIN_BARS_FOR_ATR50:
            return None
        return fallback_closed

    def get_cached_market_data(self, symbol: str) -> MarketDataResult | None:
        normalized_symbol = validate_symbol(symbol)
        now = self._clock.now()
        latest_session = get_latest_closed_session(now)
        cache_key = f"{normalized_symbol}_{latest_session.isoformat()}"
        cached = self._cache_repo.get(cache_key)
        if cached is None:
            return None
        return MarketDataResult(
            symbol=normalized_symbol,
            trading_date=cached.trading_date,
            close=cached.close,
            atr_14_pct=cached.atr_14_pct,
            atr_50_pct=cached.atr_50_pct,
            cache_hit=True,
            warnings=(),
        )

    def get_market_data(
        self,
        symbol: str,
        *,
        before_live_fetch: Callable[[], None] | None = None,
    ) -> MarketDataResult:
        normalized_symbol = validate_symbol(symbol)
        now = self._clock.now()
        latest_session = get_latest_closed_session(now)
        cache_key = f"{normalized_symbol}_{latest_session.isoformat()}"

        cached = self._cache_repo.get(cache_key)
        if cached is not None:
            return MarketDataResult(
                symbol=normalized_symbol,
                trading_date=cached.trading_date,
                close=cached.close,
                atr_14_pct=cached.atr_14_pct,
                atr_50_pct=cached.atr_50_pct,
                cache_hit=True,
                warnings=(),
            )

        used_fallback = False
        closed_bars: list[OHLCBar]

        remaining_cooldown = self._remaining_cooldown_seconds(now)
        if remaining_cooldown > 0:
            logger.warning(
                "Skipping live market fetch for %s during %ss upstream cooldown; checking demo fallback",
                normalized_symbol,
                remaining_cooldown,
            )
            fallback_bars = self._try_fallback_bars(normalized_symbol, latest_session)
            if fallback_bars is None:
                raise MarketDataUnavailableError(
                    f"行情來源暫時冷卻中（約 {remaining_cooldown} 秒後重試），請稍後再試"
                )
            closed_bars = fallback_bars
            used_fallback = True
        else:
            if before_live_fetch is not None:
                before_live_fetch()
            try:
                raw_bars = self._fetcher.fetch_daily_bars(normalized_symbol)
            except Exception as exc:
                self._activate_upstream_cooldown(now)
                logger.warning(
                    "Live market fetch failed for %s (%s); activated %ss upstream cooldown and checking demo fallback",
                    normalized_symbol,
                    exc,
                    int(self._upstream_cooldown.total_seconds()),
                )
                fallback_bars = self._try_fallback_bars(normalized_symbol, latest_session)
                if fallback_bars is None:
                    raise MarketDataUnavailableError(
                        f"無法取得代號 {normalized_symbol} 的即時行情資料，請稍後再試"
                    ) from exc
                closed_bars = fallback_bars
                used_fallback = True
            else:
                if not raw_bars:
                    fallback_bars = self._try_fallback_bars(normalized_symbol, latest_session)
                    if fallback_bars is None:
                        raise NotFoundError(f"查無代號 {normalized_symbol} 的行情資料")
                    closed_bars = fallback_bars
                    used_fallback = True
                else:
                    closed_bars = filter_closed_bars(raw_bars, latest_session)
                    if len(closed_bars) < MIN_BARS_FOR_ATR50:
                        fallback_bars = self._try_fallback_bars(normalized_symbol, latest_session)
                        if fallback_bars is None:
                            raise ValidationError(
                                f"代號 {normalized_symbol} 已收盤 K 棒僅 {len(closed_bars)} 根，"
                                f"少於 {MIN_BARS_FOR_ATR50} 根無法計算 ATR50"
                            )
                        closed_bars = fallback_bars
                        used_fallback = True

        atr_14 = compute_wilder_atr(closed_bars, 14)
        atr_50 = compute_wilder_atr(closed_bars, 50)
        actual_date = closed_bars[-1].date
        latest_close = round_price(closed_bars[-1].close)

        warnings: tuple[WarningItem, ...] = ()
        if used_fallback:
            warnings = (
                WarningItem(
                    code="DEMO_SNAPSHOT_FALLBACK",
                    message=(
                        f"即時行情暫時無法取得（可能受雲端限流影響），已自動降級使用內建歷史快照資料"
                        f"（資料日期 {actual_date.isoformat()}），未寫入快取。"
                    ),
                ),
            )
        elif actual_date != latest_session:
            warnings = (
                WarningItem(
                    code="STALE_MARKET_DATA",
                    message=(
                        f"實際行情資料日期為 {actual_date.isoformat()}，"
                        f"落後於最新已收盤交易日 {latest_session.isoformat()}（資料延遲或停牌），未寫入快取。"
                    ),
                ),
            )
        else:
            self._cache_repo.upsert(
                AtrCacheEntry(
                    cache_key=cache_key,
                    symbol=normalized_symbol,
                    trading_date=actual_date,
                    close=latest_close,
                    atr_14_pct=atr_14.atr_pct_rounded,
                    atr_50_pct=atr_50.atr_pct_rounded,
                    fetched_at=now,
                )
            )

        return MarketDataResult(
            symbol=normalized_symbol,
            trading_date=actual_date,
            close=latest_close,
            atr_14_pct=atr_14.atr_pct_rounded,
            atr_50_pct=atr_50.atr_pct_rounded,
            cache_hit=False,
            warnings=warnings,
        )
