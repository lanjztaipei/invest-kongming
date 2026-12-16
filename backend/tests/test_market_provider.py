"""Tests for MarketDataProvider caching, staleness, errors, and yfinance adapter."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from app.db.models import AtrCacheModel
from app.providers.yfinance_provider import YFinanceFetcher
from tests.conftest import FakeMarketDataFetcher, FixedClock
from tests.test_atr import ATR_A_RAW_BARS, ATR_B_RAW_BARS

ET = ZoneInfo("America/New_York")


def test_market_cache_miss_then_hit_and_cache_only(db_session_factory, make_client) -> None:
    clock = FixedClock(datetime(2026, 11, 23, 11, 0, tzinfo=ET))
    fetcher = FakeMarketDataFetcher({"AAPL": ATR_B_RAW_BARS})
    client = make_client(clock=clock, fetcher=fetcher)

    # 0. cache_only=true before cache is populated -> 200 null, never calls fetcher
    resp_empty_cache = client.get("/api/v1/market/aapl?cache_only=true")
    assert resp_empty_cache.status_code == 200
    assert resp_empty_cache.json() is None
    assert fetcher.call_count.get("AAPL", 0) == 0

    # 1. Cache miss -> fetches, filters out intraday 2026-11-23 bar, computes ATR, writes cache
    resp1 = client.get("/api/v1/market/aapl")
    assert resp1.status_code == 200
    body1 = resp1.json()
    assert body1 == {
        "symbol": "AAPL",
        "trading_date": "2026-11-20",
        "close": "115.82",
        "atr_14_pct": "0.026405",
        "atr_50_pct": "0.026468",
        "cache_hit": False,
        "warnings": [],
    }
    assert fetcher.call_count["AAPL"] == 1

    with db_session_factory() as db:
        cached_row = db.get(AtrCacheModel, "AAPL_2026-11-20")
        assert cached_row is not None
        assert cached_row.trading_date == date(2026, 11, 20)
        assert cached_row.close == Decimal("115.82")
        assert cached_row.atr_14_pct == Decimal("0.026405")
        assert cached_row.atr_50_pct == Decimal("0.026468")
        assert cached_row.fetched_at is not None

    # 2. Cache hit -> does NOT call fetcher again
    resp2 = client.get("/api/v1/market/AAPL")
    assert resp2.status_code == 200
    body2 = resp2.json()
    assert body2["cache_hit"] is True
    assert body2["close"] == "115.82"
    assert body2["atr_14_pct"] == "0.026405"
    assert body2["atr_50_pct"] == "0.026468"
    assert body2["warnings"] == []
    assert fetcher.call_count["AAPL"] == 1

    # 3. cache_only=true after cache is populated -> returns cached entry without calling fetcher
    resp3 = client.get("/api/v1/market/AAPL?cache_only=true")
    assert resp3.status_code == 200
    body3 = resp3.json()
    assert body3 == {
        "symbol": "AAPL",
        "trading_date": "2026-11-20",
        "close": "115.82",
        "atr_14_pct": "0.026405",
        "atr_50_pct": "0.026468",
        "cache_hit": True,
        "warnings": [],
    }
    assert fetcher.call_count["AAPL"] == 1

    # 4. cache_only=true still validates invalid symbol
    resp_invalid = client.get("/api/v1/market/BAD$SYM?cache_only=true")
    assert resp_invalid.status_code == 422
    assert resp_invalid.json()["code"] == "VALIDATION_ERROR"


def test_market_cache_only_does_not_trigger_demo_snapshot_fallback(make_client) -> None:
    clock = FixedClock(datetime(2026, 12, 11, 11, 0, tzinfo=ET))
    fetcher = FakeMarketDataFetcher({})
    client = make_client(app_mode="demo", clock=clock, fetcher=fetcher)

    resp = client.get("/api/v1/market/NVDA?cache_only=true")
    assert resp.status_code == 200
    assert resp.json() is None
    assert fetcher.call_count == {}


def test_market_rollover_at_2000_et_maintenance_window(db_session_factory, make_client) -> None:
    fetcher = FakeMarketDataFetcher({"AAPL": ATR_B_RAW_BARS})

    # During after-hours (16:15 ET, old cutoff) -> 2026-11-23 is still excluded
    client_after_hours = make_client(
        clock=FixedClock(datetime(2026, 11, 23, 16, 15, tzinfo=ET)),
        fetcher=fetcher,
    )
    resp_ah = client_after_hours.get("/api/v1/market/AAPL")
    assert resp_ah.status_code == 200
    assert resp_ah.json()["trading_date"] == "2026-11-20"
    assert resp_ah.json()["close"] == "115.82"

    # At 20:00 ET (start of 20:00-21:00 ET maintenance break) -> rolls over to 2026-11-23
    client_maint = make_client(
        clock=FixedClock(datetime(2026, 11, 23, 20, 0, tzinfo=ET)),
        fetcher=fetcher,
    )
    resp_maint = client_maint.get("/api/v1/market/AAPL")
    assert resp_maint.status_code == 200
    body_maint = resp_maint.json()
    assert body_maint["trading_date"] == "2026-11-23"
    assert body_maint["close"] == "120.82"
    assert body_maint["cache_hit"] is False
    assert body_maint["warnings"] == []

    with db_session_factory() as db:
        assert db.get(AtrCacheModel, "AAPL_2026-11-23") is not None


def test_market_stale_data_returns_warning_and_does_not_write_cache(
    db_session_factory, make_client
) -> None:
    clock = FixedClock(datetime(2026, 11, 23, 11, 0, tzinfo=ET))
    # Drop the 2026-11-20 bar and intraday bar so latest available bar is 2026-11-19 (59 bars)
    stale_bars = [bar for bar in ATR_B_RAW_BARS if bar.date <= date(2026, 11, 19)]
    fetcher = FakeMarketDataFetcher({"AAPL": stale_bars})
    client = make_client(clock=clock, fetcher=fetcher)

    resp = client.get("/api/v1/market/AAPL")
    assert resp.status_code == 200
    body = resp.json()
    assert body["symbol"] == "AAPL"
    assert body["trading_date"] == "2026-11-19"
    assert body["close"] == "115.86"
    assert body["cache_hit"] is False
    assert len(body["warnings"]) == 1
    assert body["warnings"][0]["code"] == "STALE_MARKET_DATA"

    # Must NOT write to cache when stale
    with db_session_factory() as db:
        assert db.get(AtrCacheModel, "AAPL_2026-11-20") is None
        assert db.get(AtrCacheModel, "AAPL_2026-11-19") is None

    # Subsequent call still fetches because nothing was cached
    resp2 = client.get("/api/v1/market/AAPL")
    assert resp2.status_code == 200
    assert resp2.json()["cache_hit"] is False
    assert fetcher.call_count["AAPL"] == 2


def test_market_unknown_symbol_returns_404(make_client) -> None:
    client = make_client(fetcher=FakeMarketDataFetcher({}))
    resp = client.get("/api/v1/market/NOPE")
    assert resp.status_code == 404
    body = resp.json()
    assert body["code"] == "NOT_FOUND"
    assert "message" in body


def test_market_insufficient_bars_returns_422(make_client) -> None:
    # ATR_A has only 16 closed bars (< 51 required for ATR50)
    fetcher = FakeMarketDataFetcher({"SHORT": ATR_A_RAW_BARS})
    client = make_client(fetcher=fetcher)
    resp = client.get("/api/v1/market/SHORT")
    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == "VALIDATION_ERROR"


def test_market_invalid_symbol_returns_422(make_client) -> None:
    client = make_client()
    resp = client.get("/api/v1/market/BAD$SYM")
    assert resp.status_code == 422
    assert resp.json()["code"] == "VALIDATION_ERROR"


def test_yfinance_fetcher_uses_history_auto_adjust_and_never_info(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict = {}

    class DummyTicker:
        def __init__(self, symbol: str) -> None:
            captured["symbol"] = symbol

        @property
        def info(self):  # pragma: no cover - must never be called
            raise AssertionError("YFinanceFetcher must never access .info")

        def history(self, *, period: str, auto_adjust: bool):
            captured["period"] = period
            captured["auto_adjust"] = auto_adjust
            idx = pd.to_datetime(["2026-11-19", "2026-11-20"])
            return pd.DataFrame(
                {
                    "High": [102.5, 105.25],
                    "Low": [99.5, 101.75],
                    "Close": [101.0, 104.10],
                },
                index=idx,
            )

    monkeypatch.setattr("app.providers.yfinance_provider.yf.Ticker", DummyTicker)
    bars = YFinanceFetcher().fetch_daily_bars("AAPL")
    assert captured == {"symbol": "AAPL", "period": "2y", "auto_adjust": True}
    assert len(bars) == 2
    assert bars[0].date == date(2026, 11, 19)
    assert bars[1].close == Decimal("104.1")


def test_yfinance_fetcher_repairs_nan_trailing_bar_from_history_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class DelayedCloseTicker:
        def __init__(self, symbol: str) -> None:
            self.symbol = symbol
            self.history_metadata = {
                "regularMarketTime": pd.Timestamp("2026-12-15 16:00:00", tz="America/New_York"),
                "exchangeTimezoneName": "America/New_York",
                "regularMarketDayHigh": 123.565,
                "regularMarketDayLow": 119.11,
                "regularMarketPrice": 119.22,
            }

        @property
        def info(self):  # pragma: no cover - must never be called
            raise AssertionError("YFinanceFetcher must never access .info")

        def history(self, *, period: str, auto_adjust: bool):
            idx = pd.to_datetime(["2026-12-14", "2026-12-15"])
            return pd.DataFrame(
                {
                    "High": [129.67, float("nan")],
                    "Low": [123.54, float("nan")],
                    "Close": [123.62, float("nan")],
                },
                index=idx,
            )

    monkeypatch.setattr("app.providers.yfinance_provider.yf.Ticker", DelayedCloseTicker)
    bars = YFinanceFetcher().fetch_daily_bars("NVDA")
    assert len(bars) == 2
    assert bars[0].date == date(2026, 12, 14)
    assert bars[1].date == date(2026, 12, 15)
    assert bars[1].high == Decimal("123.565")
    assert bars[1].low == Decimal("119.11")
    assert bars[1].close == Decimal("119.22")


def test_yfinance_fetcher_repairs_partial_nan_row_with_epoch_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 2026-12-15 16:00:00 EST == 2026-12-15 21:00:00 UTC
    epoch_ts = int(datetime(2026, 12, 15, 16, 0, tzinfo=ET).timestamp())

    class PartialNanTicker:
        def __init__(self, symbol: str) -> None:
            self.history_metadata = {
                "regularMarketTime": epoch_ts,
                "exchangeTimezoneName": "America/New_York",
                "regularMarketPrice": 119.22,
                "regularMarketDayHigh": 124.0,
                "regularMarketDayLow": 118.0,
            }

        def history(self, *, period: str, auto_adjust: bool):
            idx = pd.to_datetime(["2026-12-14", "2026-12-15"])
            return pd.DataFrame(
                {
                    "High": [129.67, 123.56],
                    "Low": [123.54, 119.11],
                    "Close": [123.62, float("nan")],
                },
                index=idx,
            )

    monkeypatch.setattr("app.providers.yfinance_provider.yf.Ticker", PartialNanTicker)
    bars = YFinanceFetcher().fetch_daily_bars("NVDA")
    assert len(bars) == 2
    assert bars[1].date == date(2026, 12, 15)
    assert bars[1].high == Decimal("123.56")
    assert bars[1].low == Decimal("119.11")
    assert bars[1].close == Decimal("119.22")


def test_yfinance_fetcher_does_not_overwrite_valid_bar_or_use_invalid_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class AlreadyValidTicker:
        def __init__(self, symbol: str) -> None:
            self.history_metadata = {
                "regularMarketTime": pd.Timestamp("2026-12-15 16:00:00", tz="America/New_York"),
                "regularMarketDayHigh": 999.0,
                "regularMarketDayLow": 1.0,
                "regularMarketPrice": 500.0,
            }

        def history(self, *, period: str, auto_adjust: bool):
            idx = pd.to_datetime(["2026-12-14", "2026-12-15"])
            return pd.DataFrame(
                {
                    "High": [129.67, 123.56],
                    "Low": [123.54, 119.11],
                    "Close": [123.62, 119.22],
                },
                index=idx,
            )

    monkeypatch.setattr("app.providers.yfinance_provider.yf.Ticker", AlreadyValidTicker)
    bars = YFinanceFetcher().fetch_daily_bars("NVDA")
    assert len(bars) == 2
    assert bars[1].close == Decimal("119.22")

    class BrokenMetaTicker:
        def __init__(self, symbol: str) -> None:
            pass

        @property
        def history_metadata(self):
            raise RuntimeError("metadata error")

        def history(self, *, period: str, auto_adjust: bool):
            idx = pd.to_datetime(["2026-12-14", "2026-12-15"])
            return pd.DataFrame(
                {
                    "High": [129.67, float("nan")],
                    "Low": [123.54, float("nan")],
                    "Close": [123.62, float("nan")],
                },
                index=idx,
            )

    monkeypatch.setattr("app.providers.yfinance_provider.yf.Ticker", BrokenMetaTicker)
    bars_broken = YFinanceFetcher().fetch_daily_bars("NVDA")
    assert [b.date for b in bars_broken] == [date(2026, 12, 14)]

    class InvertedMetaTicker:
        def __init__(self, symbol: str) -> None:
            self.history_metadata = {
                "regularMarketTime": pd.Timestamp("2026-12-15 16:00:00", tz="America/New_York"),
                "regularMarketDayHigh": 110.0,
                "regularMarketDayLow": 120.0,
                "regularMarketPrice": 115.0,
            }

        def history(self, *, period: str, auto_adjust: bool):
            idx = pd.to_datetime(["2026-12-14", "2026-12-15"])
            return pd.DataFrame(
                {
                    "High": [129.67, float("nan")],
                    "Low": [123.54, float("nan")],
                    "Close": [123.62, float("nan")],
                },
                index=idx,
            )

    monkeypatch.setattr("app.providers.yfinance_provider.yf.Ticker", InvertedMetaTicker)
    bars_inverted = YFinanceFetcher().fetch_daily_bars("NVDA")
    assert [b.date for b in bars_inverted] == [date(2026, 12, 14)]


def test_market_provider_caches_repaired_yfinance_bar(
    db_session_factory, make_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Build a 2y-like DataFrame from ATR_B_RAW_BARS where 2026-11-23 is NaN in history_df
    # and repaired from history_metadata when now is 2026-11-23 20:00 ET (closed session = 2026-11-23).
    last_bar = ATR_B_RAW_BARS[-1]
    assert last_bar.date == date(2026, 11, 23)

    call_count = 0

    class RepairedTicker:
        def __init__(self, symbol: str) -> None:
            self.history_metadata = {
                "regularMarketTime": pd.Timestamp("2026-11-23 16:00:00", tz="America/New_York"),
                "exchangeTimezoneName": "America/New_York",
                "regularMarketDayHigh": float(last_bar.high),
                "regularMarketDayLow": float(last_bar.low),
                "regularMarketPrice": float(last_bar.close),
            }

        def history(self, *, period: str, auto_adjust: bool):
            nonlocal call_count
            call_count += 1
            dates = [b.date.isoformat() for b in ATR_B_RAW_BARS]
            highs = [float(b.high) for b in ATR_B_RAW_BARS[:-1]] + [float("nan")]
            lows = [float(b.low) for b in ATR_B_RAW_BARS[:-1]] + [float("nan")]
            closes = [float(b.close) for b in ATR_B_RAW_BARS[:-1]] + [float("nan")]
            return pd.DataFrame(
                {"High": highs, "Low": lows, "Close": closes},
                index=pd.to_datetime(dates),
            )

    monkeypatch.setattr("app.providers.yfinance_provider.yf.Ticker", RepairedTicker)
    clock = FixedClock(datetime(2026, 11, 23, 20, 0, tzinfo=ET))
    client = make_client(clock=clock, fetcher=YFinanceFetcher())

    resp1 = client.get("/api/v1/market/AAPL")
    assert resp1.status_code == 200
    body1 = resp1.json()
    assert body1["trading_date"] == "2026-11-23"
    assert body1["close"] == "120.82"
    assert body1["cache_hit"] is False
    assert body1["warnings"] == []
    assert call_count == 1

    # Second request hits shared PostgreSQL atr_cache without calling yfinance again
    resp2 = client.get("/api/v1/market/AAPL")
    assert resp2.status_code == 200
    body2 = resp2.json()
    assert body2["trading_date"] == "2026-11-23"
    assert body2["close"] == "120.82"
    assert body2["cache_hit"] is True
    assert call_count == 1

    with db_session_factory() as db:
        cached = db.get(AtrCacheModel, "AAPL_2026-11-23")
        assert cached is not None
        assert cached.close == Decimal("120.82")
