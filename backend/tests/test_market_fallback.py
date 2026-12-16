"""Tests for DemoSnapshotFetcher and MarketDataProvider rate-limit fallback."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.atr import OHLCBar, compute_wilder_atr, filter_closed_bars
from app.core.calendar import get_latest_closed_session
from app.db.models import AtrCacheModel
from app.providers.demo_snapshots import DemoSnapshotFetcher
from app.storage.demo_session import DEMO_SEED_SYMBOLS
from tests.conftest import ClientFactory, FakeMarketDataFetcher, FixedClock
from tests.test_atr import ATR_A_RAW_BARS, ATR_B_RAW_BARS

ET = ZoneInfo("America/New_York")


class FailingMarketDataFetcher:
    """Test double simulating Yahoo Finance 429 rate-limit / network failure."""

    def __init__(self, exc: Exception | None = None) -> None:
        self._exc = exc or RuntimeError("429 Too Many Requests")
        self.call_count: dict[str, int] = {}

    def fetch_daily_bars(self, symbol: str) -> list[OHLCBar]:
        self.call_count[symbol] = self.call_count.get(symbol, 0) + 1
        raise self._exc


class RecoveringMarketDataFetcher:
    """Fails on first call, then returns live bars on subsequent calls."""

    def __init__(self, bars_by_symbol: dict[str, list[OHLCBar]]) -> None:
        self._bars_by_symbol = bars_by_symbol
        self.calls: int = 0

    def fetch_daily_bars(self, symbol: str) -> list[OHLCBar]:
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("429 Too Many Requests")
        return list(self._bars_by_symbol.get(symbol, []))


def test_demo_snapshot_fetcher_integrity_matches_seed_symbols() -> None:
    fetcher = DemoSnapshotFetcher()
    assert fetcher.supported_symbols() == DEMO_SEED_SYMBOLS
    assert fetcher.fetch_daily_bars("UNKNOWN") == []

    for check_dt in (
        datetime(2026, 11, 23, 11, 0, tzinfo=ET),
        datetime(2026, 12, 11, 11, 0, tzinfo=ET),
        datetime(2027, 6, 1, 11, 0, tzinfo=ET),
    ):
        latest_session = get_latest_closed_session(check_dt)
        for symbol in DEMO_SEED_SYMBOLS:
            bars = fetcher.fetch_daily_bars(symbol.lower())
            assert len(bars) >= 60
            for prev_bar, curr_bar in zip(bars, bars[1:], strict=False):
                assert prev_bar.date < curr_bar.date
            for bar in bars:
                assert Decimal("0") < bar.low <= bar.close <= bar.high

            closed = filter_closed_bars(bars, latest_session)
            assert len(closed) >= 51
            atr_14 = compute_wilder_atr(closed, 14)
            atr_50 = compute_wilder_atr(closed, 50)
            assert Decimal("0") < atr_14.atr_pct_rounded < Decimal("1")
            assert Decimal("0") < atr_50.atr_pct_rounded < Decimal("1")


@pytest.mark.parametrize("symbol", DEMO_SEED_SYMBOLS)
def test_demo_mode_falls_back_to_snapshot_on_429_without_polluting_cache(
    symbol: str,
    make_client: ClientFactory,
    db_session_factory: sessionmaker[Session],
) -> None:
    clock = FixedClock(datetime(2026, 12, 11, 11, 0, tzinfo=ET))
    failing_fetcher = FailingMarketDataFetcher()
    client = make_client(app_mode="demo", clock=clock, fetcher=failing_fetcher)

    resp = client.get(f"/api/v1/market/{symbol.lower()}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["symbol"] == symbol
    assert body["trading_date"] == "2026-12-10"
    assert Decimal(body["close"]) > Decimal("0")
    assert Decimal("0") < Decimal(body["atr_14_pct"]) < Decimal("1")
    assert Decimal("0") < Decimal(body["atr_50_pct"]) < Decimal("1")
    assert body["cache_hit"] is False
    assert len(body["warnings"]) == 1
    assert body["warnings"][0]["code"] == "DEMO_SNAPSHOT_FALLBACK"

    # Fallback must NOT write into shared PostgreSQL atr_cache
    with db_session_factory() as db:
        cached_rows = list(db.scalars(select(AtrCacheModel)).all())
        assert cached_rows == []


def test_demo_mode_recovers_to_live_and_caches_once_yfinance_succeeds(
    make_client: ClientFactory,
    db_session_factory: sessionmaker[Session],
) -> None:
    clock = FixedClock(datetime(2026, 11, 23, 11, 0, tzinfo=ET))
    fetcher = RecoveringMarketDataFetcher({"AAPL": ATR_B_RAW_BARS})
    client = make_client(app_mode="demo", clock=clock, fetcher=fetcher)

    # First call fails -> falls back to bundled snapshot without caching and enters 180s cooldown
    resp1 = client.get("/api/v1/market/AAPL")
    assert resp1.status_code == 200
    assert resp1.json()["warnings"][0]["code"] == "DEMO_SNAPSHOT_FALLBACK"
    assert resp1.json()["cache_hit"] is False
    assert fetcher.calls == 1

    # During 180s site-wide cooldown -> skips live fetcher for both AAPL and other uncached tickers
    clock.advance(seconds=60)
    resp_cd_aapl = client.get("/api/v1/market/AAPL")
    assert resp_cd_aapl.status_code == 200
    assert resp_cd_aapl.json()["warnings"][0]["code"] == "DEMO_SNAPSHOT_FALLBACK"
    assert fetcher.calls == 1

    clock.advance(seconds=60)
    resp_cd_nvda = client.get("/api/v1/market/NVDA")
    assert resp_cd_nvda.status_code == 200
    assert resp_cd_nvda.json()["warnings"][0]["code"] == "DEMO_SNAPSHOT_FALLBACK"
    assert fetcher.calls == 1

    # After 180s cooldown expires -> resumes live fetch, clears warning, writes PostgreSQL cache
    clock.advance(seconds=61)
    resp2 = client.get("/api/v1/market/AAPL")
    assert resp2.status_code == 200
    assert resp2.json()["close"] == "115.82"
    assert resp2.json()["warnings"] == []
    assert resp2.json()["cache_hit"] is False
    assert fetcher.calls == 2
    with db_session_factory() as db:
        assert db.get(AtrCacheModel, "AAPL_2026-11-20") is not None

    # Next call hits PostgreSQL cache
    resp3 = client.get("/api/v1/market/AAPL")
    assert resp3.status_code == 200
    assert resp3.json()["cache_hit"] is True
    assert fetcher.calls == 2


def test_site_wide_upstream_cooldown_blocks_uncached_but_keeps_cached_working(
    make_client: ClientFactory,
) -> None:
    clock = FixedClock(datetime(2026, 11, 23, 11, 0, tzinfo=ET))

    class SelectiveFailingFetcher:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def fetch_daily_bars(self, symbol: str) -> list[OHLCBar]:
            self.calls.append(symbol)
            if symbol == "AAPL":
                return list(ATR_B_RAW_BARS)
            raise RuntimeError("429 Too Many Requests")

    fetcher = SelectiveFailingFetcher()
    client = make_client(
        app_mode="self_hosted",
        clock=clock,
        fetcher=fetcher,
        market_upstream_cooldown_seconds=180,
    )

    # Pre-populate AAPL into PostgreSQL cache
    assert client.get("/api/v1/market/AAPL").status_code == 200
    assert fetcher.calls == ["AAPL"]

    # Uncached TSLA fails -> 503 and activates 180s site-wide cooldown
    r_fail = client.get("/api/v1/market/TSLA")
    assert r_fail.status_code == 503
    assert r_fail.json()["code"] == "MARKET_DATA_UNAVAILABLE"
    assert fetcher.calls == ["AAPL", "TSLA"]

    # During cooldown: another uncached symbol MSFT is short-circuited without hitting fetcher
    clock.advance(seconds=90)
    r_cd = client.get("/api/v1/market/MSFT")
    assert r_cd.status_code == 503
    assert r_cd.json()["code"] == "MARKET_DATA_UNAVAILABLE"
    assert "冷卻中" in r_cd.json()["message"]
    assert fetcher.calls == ["AAPL", "TSLA"]

    # During cooldown: already-cached AAPL still serves 200 cache hit
    r_cached = client.get("/api/v1/market/AAPL")
    assert r_cached.status_code == 200
    assert r_cached.json()["cache_hit"] is True
    assert fetcher.calls == ["AAPL", "TSLA"]

    # After 180s expires: MSFT retries upstream
    clock.advance(seconds=91)
    r_retry = client.get("/api/v1/market/MSFT")
    assert r_retry.status_code == 503
    assert fetcher.calls == ["AAPL", "TSLA", "MSFT"]


def test_demo_mode_falls_back_on_empty_or_short_live_response(
    make_client: ClientFactory,
) -> None:
    clock = FixedClock(datetime(2026, 12, 11, 11, 0, tzinfo=ET))

    # Empty response (common when yfinance is silently rate-limited)
    empty_client = make_client(app_mode="demo", clock=clock, fetcher=FakeMarketDataFetcher({}))
    resp_empty = empty_client.get("/api/v1/market/NVDA")
    assert resp_empty.status_code == 200
    assert resp_empty.json()["symbol"] == "NVDA"
    assert resp_empty.json()["warnings"][0]["code"] == "DEMO_SNAPSHOT_FALLBACK"

    # Insufficient bars (< 51)
    short_client = make_client(
        app_mode="demo",
        clock=clock,
        fetcher=FakeMarketDataFetcher({"MSFT": ATR_A_RAW_BARS}),
    )
    resp_short = short_client.get("/api/v1/market/MSFT")
    assert resp_short.status_code == 200
    assert resp_short.json()["symbol"] == "MSFT"
    assert resp_short.json()["warnings"][0]["code"] == "DEMO_SNAPSHOT_FALLBACK"


def test_demo_mode_non_snapshot_ticker_and_pre_snapshot_date_errors(
    make_client: ClientFactory,
) -> None:
    clock = FixedClock(datetime(2026, 12, 11, 11, 0, tzinfo=ET))

    # Non-demo ticker on 429 -> 503 MARKET_DATA_UNAVAILABLE
    fail_client = make_client(app_mode="demo", clock=clock, fetcher=FailingMarketDataFetcher())
    resp_503 = fail_client.get("/api/v1/market/TSLA")
    assert resp_503.status_code == 503
    assert resp_503.json()["code"] == "MARKET_DATA_UNAVAILABLE"

    # Non-demo ticker returning empty -> 404 NOT_FOUND
    empty_client = make_client(app_mode="demo", clock=clock, fetcher=FakeMarketDataFetcher({}))
    resp_404 = empty_client.get("/api/v1/market/NOPE")
    assert resp_404.status_code == 404
    assert resp_404.json()["code"] == "NOT_FOUND"

    # Non-demo ticker returning < 51 bars -> 422 VALIDATION_ERROR
    short_client = make_client(
        app_mode="demo",
        clock=clock,
        fetcher=FakeMarketDataFetcher({"SHORT": ATR_A_RAW_BARS}),
    )
    resp_422 = short_client.get("/api/v1/market/SHORT")
    assert resp_422.status_code == 422
    assert resp_422.json()["code"] == "VALIDATION_ERROR"

    # Clock earlier than snapshot history -> fallback has < 51 closed bars -> returns 503
    old_clock = FixedClock(datetime(2025, 1, 15, 11, 0, tzinfo=ET))
    old_client = make_client(app_mode="demo", clock=old_clock, fetcher=FailingMarketDataFetcher())
    resp_old = old_client.get("/api/v1/market/AAPL")
    assert resp_old.status_code == 503
    assert resp_old.json()["code"] == "MARKET_DATA_UNAVAILABLE"


def test_self_hosted_mode_never_uses_demo_snapshot_fallback(
    make_client: ClientFactory,
) -> None:
    clock = FixedClock(datetime(2026, 12, 11, 11, 0, tzinfo=ET))

    # Live fetch exception -> 503 (never falls back to demo snapshot)
    fail_client = make_client(
        app_mode="self_hosted", clock=clock, fetcher=FailingMarketDataFetcher()
    )
    resp_fail = fail_client.get("/api/v1/market/AAPL")
    assert resp_fail.status_code == 503
    assert resp_fail.json()["code"] == "MARKET_DATA_UNAVAILABLE"

    # Live fetch empty -> 404 (never falls back to demo snapshot)
    empty_client = make_client(
        app_mode="self_hosted", clock=clock, fetcher=FakeMarketDataFetcher({})
    )
    resp_empty = empty_client.get("/api/v1/market/AAPL")
    assert resp_empty.status_code == 404
    assert resp_empty.json()["code"] == "NOT_FOUND"
