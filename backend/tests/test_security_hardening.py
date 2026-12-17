"""Tests for Phase 3.5 security hardening: prod CORS, security headers, rate limits, and demo DB quotas."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from starlette.requests import Request
from starlette.types import Message, Receive, Scope, Send

from app.core.atr import OHLCBar
from app.core.errors import RateLimitExceededError
from app.core.rate_limit import SlidingWindowRateLimiter, get_client_ip
from app.core.security import (
    DEFAULT_CSP_POLICY,
    DOCS_CSP_POLICY,
    HSTS_HEADER_VALUE,
    ApiRateLimitMiddleware,
    SecurityHeadersMiddleware,
)
from app.db.models import DemoSessionModel, HoldingModel, OrderModel
from app.storage.demo_session import DEMO_SEED_SYMBOLS, SqlAlchemyDemoSessionManager
from tests.conftest import ClientFactory, FakeMarketDataFetcher, FixedClock


def _sample_bars(count: int = 80) -> list[OHLCBar]:
    start = date(2026, 7, 1)
    bars: list[OHLCBar] = []
    cur = start
    while len(bars) < count:
        if cur.weekday() < 5:
            base = Decimal("100.00") + Decimal(len(bars)) * Decimal("0.20")
            bars.append(
                OHLCBar(
                    date=cur,
                    high=base + Decimal("1.50"),
                    low=base - Decimal("1.50"),
                    close=base,
                )
            )
        cur += timedelta(days=1)
    return bars


def _sample_order_draft(symbol: str = "AAPL") -> dict[str, Any]:
    return {
        "symbol": symbol,
        "side": "BUY",
        "order_type": "LMT",
        "source_kind": "initial_base",
        "shares": 10,
        "limit_price": "220.00",
    }


def test_prod_cors_default_disallows_localhost_and_allows_same_origin(
    make_client: ClientFactory,
) -> None:
    # cors_origins=None omits CORS_ORIGINS so Settings applies ENV=prod strict empty default
    client = make_client(env="prod", app_mode="demo", cors_origins=None)

    meta_resp = client.get("/api/v1/meta", headers={"Origin": "http://localhost:5173"})
    assert meta_resp.status_code == 200
    assert "access-control-allow-origin" not in meta_resp.headers

    preflight_resp = client.options(
        "/api/v1/meta",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert "access-control-allow-origin" not in preflight_resp.headers


def test_security_headers_dev_vs_prod_and_docs_csp(
    tmp_path: Path,
    make_client: ClientFactory,
) -> None:
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html><body>SPA</body></html>", encoding="utf-8")

    dev_client = make_client(env="dev", static_dir=static_dir)
    for path in ("/", "/health", "/api/v1/meta", "/api/v1/unknown"):
        resp = dev_client.get(path)
        assert resp.headers["x-content-type-options"] == "nosniff"
        assert resp.headers["x-frame-options"] == "DENY"
        assert resp.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert resp.headers["content-security-policy"] == DEFAULT_CSP_POLICY
        assert "frame-ancestors 'none'" in resp.headers["content-security-policy"]
        assert "strict-transport-security" not in resp.headers

    docs_resp = dev_client.get("/docs")
    assert docs_resp.status_code == 200
    assert docs_resp.headers["content-security-policy"] == DOCS_CSP_POLICY
    assert "frame-ancestors 'none'" in docs_resp.headers["content-security-policy"]

    prod_client = make_client(env="prod", static_dir=static_dir, cors_origins=None)
    prod_resp = prod_client.get("/api/v1/meta")
    assert prod_resp.status_code == 200
    assert prod_resp.headers["strict-transport-security"] == HSTS_HEADER_VALUE
    assert prod_resp.headers["x-frame-options"] == "DENY"
    assert prod_resp.headers["content-security-policy"] == DEFAULT_CSP_POLICY


def test_non_http_asgi_scopes_passthrough_and_unknown_client_ip() -> None:
    called: list[str] = []

    async def dummy_app(scope: Scope, receive: Receive, send: Send) -> None:
        called.append(scope["type"])

    async def dummy_receive() -> Message:
        return {"type": "lifespan.startup"}

    async def dummy_send(message: Message) -> None:
        return None

    clock = FixedClock(datetime(2026, 11, 23, 12, 0, tzinfo=UTC))
    limiter = SlidingWindowRateLimiter(clock=clock, window_seconds=60)
    sec_mw = SecurityHeadersMiddleware(dummy_app, env="prod")
    rl_mw = ApiRateLimitMiddleware(dummy_app, limiter=limiter, limit=5)

    asyncio.run(sec_mw({"type": "lifespan"}, dummy_receive, dummy_send))
    asyncio.run(rl_mw({"type": "lifespan"}, dummy_receive, dummy_send))
    assert called == ["lifespan", "lifespan"]

    req_no_client = Request({"type": "http", "method": "GET", "path": "/", "headers": []})
    assert get_client_ip(req_no_client) == "unknown"


def test_sliding_window_rate_limiter_unit_window_and_memory_cap() -> None:
    clock = FixedClock(datetime(2026, 11, 23, 12, 0, tzinfo=UTC))

    with pytest.raises(ValueError, match="window_seconds"):
        SlidingWindowRateLimiter(clock=clock, window_seconds=0)
    with pytest.raises(ValueError, match="max_tracked_keys"):
        SlidingWindowRateLimiter(clock=clock, window_seconds=60, max_tracked_keys=0)

    limiter = SlidingWindowRateLimiter(clock=clock, window_seconds=10, max_tracked_keys=2)
    with pytest.raises(ValueError, match="limit"):
        limiter.check("api", "1.1.1.1", limit=0)

    d1 = limiter.check("api", "1.1.1.1", limit=2)
    assert d1.allowed is True and d1.remaining == 1
    clock.advance(seconds=3)
    d2 = limiter.check("api", "1.1.1.1", limit=2)
    assert d2.allowed is True and d2.remaining == 0

    d3 = limiter.check("api", "1.1.1.1", limit=2)
    assert d3.allowed is False and d3.retry_after_seconds == 7

    with pytest.raises(RateLimitExceededError) as exc_info:
        limiter.enforce("api", "1.1.1.1", limit=2, message="too fast")
    assert exc_info.value.status_code == 429
    assert exc_info.value.code == "RATE_LIMITED"
    assert exc_info.value.retry_after_seconds == 7

    # Capacity eviction: add two more distinct IPs while max_tracked_keys=2
    clock.advance(seconds=1)
    assert limiter.check("api", "2.2.2.2", limit=2).allowed is True
    clock.advance(seconds=1)
    assert limiter.check("api", "3.3.3.3", limit=2).allowed is True
    assert len(limiter._entries) == 2

    # Advance past window so stale keys are pruned on next insert
    clock.advance(seconds=15)
    assert limiter.check("api", "4.4.4.4", limit=2).allowed is True
    assert len(limiter._entries) == 1


def test_api_global_rate_limit_returns_429_with_security_headers(
    tmp_path: Path,
    make_client: ClientFactory,
) -> None:
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html>SPA</html>", encoding="utf-8")

    clock = FixedClock(datetime(2026, 11, 23, 12, 0, tzinfo=UTC))
    client = make_client(
        env="prod",
        clock=clock,
        static_dir=static_dir,
        cors_origins=("https://demo.example.com",),
        rate_limit_enabled=True,
        rate_limit_window_seconds=60,
        rate_limit_api_per_window=2,
    )

    # /health, SPA /, and CORS OPTIONS preflight do not burn API quota
    for _ in range(5):
        assert client.get("/health").status_code == 200
        assert client.get("/").status_code == 200
    opt_resp = client.options(
        "/api/v1/meta",
        headers={
            "Origin": "https://demo.example.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert opt_resp.status_code == 200

    # First 2 API calls succeed
    r1 = client.get("/api/v1/meta")
    assert r1.status_code == 200
    assert r1.headers["x-ratelimit-limit"] == "2"
    assert r1.headers["x-ratelimit-remaining"] == "1"

    r2 = client.get("/api/v1/meta")
    assert r2.status_code == 200
    assert r2.headers["x-ratelimit-remaining"] == "0"

    # 3rd API call -> 429 RATE_LIMITED with Retry-After and security headers intact
    r3 = client.get("/api/v1/meta", headers={"Origin": "https://demo.example.com"})
    assert r3.status_code == 429
    assert r3.json()["code"] == "RATE_LIMITED"
    assert int(r3.headers["retry-after"]) >= 1
    assert r3.headers["x-frame-options"] == "DENY"
    assert r3.headers["strict-transport-security"] == HSTS_HEADER_VALUE
    assert r3.headers["access-control-allow-origin"] == "https://demo.example.com"

    # After window passes, API calls work again
    clock.advance(seconds=61)
    assert client.get("/api/v1/meta").status_code == 200


def test_market_rate_limit_charges_cache_miss_only_and_enforces_daily_cap(
    make_client: ClientFactory,
) -> None:
    clock = FixedClock(datetime(2026, 11, 23, 12, 0, tzinfo=UTC))
    bars = _sample_bars(count=120)
    fetcher = FakeMarketDataFetcher(
        {
            "AAPL": bars,
            "MSFT": bars,
            "NVDA": bars,
            "GOOGL": bars,
            "AMZN": bars,
        }
    )
    client = make_client(
        clock=clock,
        fetcher=fetcher,
        rate_limit_enabled=True,
        rate_limit_window_seconds=60,
        rate_limit_api_per_window=100,
        rate_limit_market_per_window=2,
        rate_limit_market_per_day=3,
    )

    # 1. cache_only=true reads PostgreSQL only and never consumes market quota
    for _ in range(5):
        r_cache = client.get("/api/v1/market/AAPL?cache_only=true")
        assert r_cache.status_code == 200
        assert r_cache.json() is None

    # 2. First cache miss on AAPL -> consumes 1/2 per-minute and 1/3 daily
    r_aapl = client.get("/api/v1/market/AAPL")
    assert r_aapl.status_code == 200
    assert r_aapl.json()["cache_hit"] is False
    assert fetcher.call_count["AAPL"] == 1

    # 3. Repeated cache hits on AAPL -> consume 0 market tokens (never hit Yahoo)
    for _ in range(5):
        r_hit = client.get("/api/v1/market/AAPL")
        assert r_hit.status_code == 200
        assert r_hit.json()["cache_hit"] is True
    assert fetcher.call_count["AAPL"] == 1

    # 4. Second cache miss on MSFT -> consumes 2/2 per-minute and 2/3 daily
    assert client.get("/api/v1/market/MSFT").status_code == 200

    # 5. Third cache miss within 60s -> blocked by per-minute limit (does NOT burn daily token)
    r_min_blocked = client.get("/api/v1/market/NVDA")
    assert r_min_blocked.status_code == 429
    assert r_min_blocked.json()["code"] == "RATE_LIMITED"
    assert int(r_min_blocked.headers["retry-after"]) >= 1
    assert fetcher.call_count.get("NVDA", 0) == 0

    # Even when per-minute limit is exhausted, cached AAPL still succeeds
    r_hit_while_limited = client.get("/api/v1/market/AAPL")
    assert r_hit_while_limited.status_code == 200
    assert r_hit_while_limited.json()["cache_hit"] is True

    # 6. After 61s per-minute window resets -> NVDA succeeds (consumes 3/3 daily)
    clock.advance(seconds=61)
    assert client.get("/api/v1/market/NVDA").status_code == 200

    # 7. After another 61s -> per-minute window is fresh, but daily limit (3/day) blocks GOOGL
    clock.advance(seconds=61)
    r_day_blocked = client.get("/api/v1/market/GOOGL")
    assert r_day_blocked.status_code == 429
    assert r_day_blocked.json()["code"] == "RATE_LIMITED"
    assert "今日" in r_day_blocked.json()["message"]
    assert int(r_day_blocked.headers["retry-after"]) >= 1
    assert fetcher.call_count.get("GOOGL", 0) == 0

    # Cached symbols and cache_only still work even when daily Yahoo quota is exhausted
    assert client.get("/api/v1/market/NVDA").json()["cache_hit"] is True
    assert client.get("/api/v1/market/NVDA?cache_only=true").json()["cache_hit"] is True

    # 8. After 24h passes -> daily quota resets and GOOGL succeeds
    clock.advance(seconds=86_400)
    r_next_day = client.get("/api/v1/market/GOOGL")
    assert r_next_day.status_code == 200
    assert fetcher.call_count["GOOGL"] == 1


def test_cooldown_short_circuit_does_not_consume_market_quota(
    make_client: ClientFactory,
) -> None:
    clock = FixedClock(datetime(2026, 11, 23, 12, 0, tzinfo=UTC))

    class FlakyFetcher:
        def __init__(self) -> None:
            self.calls = 0

        def fetch_daily_bars(self, symbol: str) -> list[OHLCBar]:
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("429 Too Many Requests")
            return _sample_bars(count=120)

    fetcher = FlakyFetcher()
    client = make_client(
        clock=clock,
        fetcher=fetcher,
        rate_limit_enabled=True,
        rate_limit_window_seconds=60,
        rate_limit_api_per_window=50,
        rate_limit_market_per_window=2,
        rate_limit_market_per_day=2,
        market_upstream_cooldown_seconds=180,
    )

    # 1st miss hits upstream -> fails (consumes 1/2 daily quota) and activates 180s cooldown
    assert client.get("/api/v1/market/TSLA").status_code == 503
    assert fetcher.calls == 1

    # During cooldown: repeated requests return 503 without hitting upstream or burning quota
    for _ in range(3):
        r_cd = client.get("/api/v1/market/MSFT")
        assert r_cd.status_code == 503
    assert fetcher.calls == 1

    # After cooldown expires: remaining 1/2 daily token is still intact and succeeds
    clock.advance(seconds=181)
    r_ok = client.get("/api/v1/market/MSFT")
    assert r_ok.status_code == 200
    assert fetcher.calls == 2


def test_demo_session_creation_rate_limit_protects_db_and_allows_existing_cookies(
    make_client: ClientFactory,
    db_session_factory: sessionmaker[Session],
) -> None:
    clock = FixedClock(datetime(2026, 11, 23, 12, 0, tzinfo=UTC))
    client = make_client(
        app_mode="demo",
        clock=clock,
        rate_limit_enabled=True,
        rate_limit_window_seconds=60,
        rate_limit_api_per_window=50,
        rate_limit_demo_session_per_window=2,
        demo_max_active_sessions=2,
    )

    # First cookieless request creates session 1
    r1 = client.get("/api/v1/holdings")
    assert r1.status_code == 200
    sid1 = client.cookies.get("kongming_demo_session")
    assert sid1 is not None

    # Repeated requests WITH the valid cookie do NOT consume demo_session creation quota
    for _ in range(5):
        assert client.get("/api/v1/holdings").status_code == 200
    assert client.post("/api/v1/demo/reset").status_code == 200

    # Clear cookie -> 2nd cookieless request creates session 2
    client.cookies.clear()
    r2 = client.get("/api/v1/holdings")
    assert r2.status_code == 200
    sid2 = client.cookies.get("kongming_demo_session")
    assert sid2 is not None and sid2 != sid1

    # Clear cookie -> 3rd cookieless request hits demo_session rate limit (2/window)
    client.cookies.clear()
    r3 = client.get("/api/v1/holdings")
    assert r3.status_code == 429
    assert r3.json()["code"] == "RATE_LIMITED"
    assert int(r3.headers["retry-after"]) >= 1

    # Cookieless /demo/reset is also blocked when demo_session creation quota is exhausted
    r_reset_blocked = client.post("/api/v1/demo/reset")
    assert r_reset_blocked.status_code == 429
    assert r_reset_blocked.json()["code"] == "RATE_LIMITED"

    # Rate-limited requests MUST NOT have created new sessions or evicted sid1/sid2
    with db_session_factory() as db:
        session_ids = set(db.scalars(select(DemoSessionModel.session_id)).all())
        assert session_ids == {sid1, sid2}


def test_demo_db_capacity_guardrails_symbols_lots_and_orders(
    make_client: ClientFactory,
    db_session_factory: sessionmaker[Session],
) -> None:
    client = make_client(
        app_mode="demo",
        demo_max_symbols_per_session=5,
        demo_max_lots_per_symbol=3,
        demo_max_orders_per_session=2,
    )

    # Demo starts with 5 seeded symbols (at the 5-symbol cap)
    assert client.get("/api/v1/holdings").json() == {"symbols": list(DEMO_SEED_SYMBOLS)}

    # Adding a 6th symbol is rejected with 403 DEMO_QUOTA_EXCEEDED
    r_new_sym = client.put(
        "/api/v1/holdings/TSLA",
        json={"budget": "15000", "initial_price": "250"},
    )
    assert r_new_sym.status_code == 403
    assert r_new_sym.json()["code"] == "DEMO_QUOTA_EXCEEDED"

    # Updating an EXISTING symbol still succeeds even at the symbol cap
    r_update_sym = client.put(
        "/api/v1/holdings/AAPL",
        json={"budget": "22000", "initial_price": "228.50"},
    )
    assert r_update_sym.status_code == 200

    # Deleting one symbol frees capacity to add TSLA
    assert client.delete("/api/v1/holdings/MSFT").status_code == 200
    assert (
        client.put(
            "/api/v1/holdings/TSLA",
            json={"budget": "15000", "initial_price": "250"},
        ).status_code
        == 200
    )

    # AAPL starts with 3 seeded lots (at the 3-lot cap)
    r_add_lot = client.post(
        "/api/v1/holdings/AAPL/lots",
        json={"type": "grid", "price": "220.00", "shares": 5},
    )
    assert r_add_lot.status_code == 403
    assert r_add_lot.json()["code"] == "DEMO_QUOTA_EXCEEDED"

    # Deleting one AAPL grid lot frees capacity to add a new lot
    aapl_lots = client.get("/api/v1/holdings/AAPL").json()["lots"]
    grid_lot_id = next(lot["id"] for lot in aapl_lots if lot["type"] == "grid")
    assert client.delete(f"/api/v1/holdings/AAPL/lots/{grid_lot_id}").status_code == 200
    assert (
        client.post(
            "/api/v1/holdings/AAPL/lots",
            json={"type": "grid", "price": "220.00", "shares": 5},
        ).status_code
        == 200
    )

    # Orders cap: batch of 3 exceeds cap of 2 atomically (0 rows inserted)
    r_batch_over = client.post(
        "/api/v1/orders/queue",
        json={"orders": [_sample_order_draft() for _ in range(3)]},
    )
    assert r_batch_over.status_code == 403
    assert r_batch_over.json()["code"] == "DEMO_QUOTA_EXCEEDED"
    with db_session_factory() as db:
        assert list(db.scalars(select(OrderModel)).all()) == []

    # Queueing 2 orders succeeds, 3rd order hits cap
    r_batch_ok = client.post(
        "/api/v1/orders/queue",
        json={"orders": [_sample_order_draft(), _sample_order_draft("NVDA")]},
    )
    assert r_batch_ok.status_code == 200
    r_third = client.post(
        "/api/v1/orders/queue",
        json={"orders": [_sample_order_draft("GOOGL")]},
    )
    assert r_third.status_code == 403
    assert r_third.json()["code"] == "DEMO_QUOTA_EXCEEDED"


def test_self_hosted_mode_does_not_enforce_demo_capacity_caps(
    make_client: ClientFactory,
) -> None:
    client = make_client(
        app_mode="self_hosted",
        demo_max_symbols_per_session=1,
        demo_max_lots_per_symbol=1,
        demo_max_orders_per_session=1,
    )

    assert (
        client.put(
            "/api/v1/holdings/AAPL", json={"budget": "10000", "initial_price": "100"}
        ).status_code
        == 200
    )
    assert (
        client.put(
            "/api/v1/holdings/MSFT", json={"budget": "10000", "initial_price": "200"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/holdings/AAPL/lots",
            json={"type": "grid", "price": "95", "shares": 5},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/orders/queue",
            json={"orders": [_sample_order_draft(), _sample_order_draft("MSFT")]},
        ).status_code
        == 200
    )


def test_global_max_active_demo_sessions_evicts_lru_and_expired_first(
    db_session_factory: sessionmaker[Session],
) -> None:
    clock = FixedClock(datetime(2026, 11, 23, 10, 0, tzinfo=UTC))

    with pytest.raises(ValueError, match="max_active_sessions"):
        SqlAlchemyDemoSessionManager(
            db_session_factory,
            clock=clock,
            ttl_hours=2,
            max_active_sessions=0,
        )

    manager = SqlAlchemyDemoSessionManager(
        db_session_factory,
        clock=clock,
        ttl_hours=2,
        cleanup_interval_seconds=3600,  # Long interval so eviction handles expired cleanup directly
        max_active_sessions=2,
    )

    sess_a = manager.ensure_session(None)
    clock.advance(minutes=1)
    sess_b = manager.ensure_session(None)

    # Touch sess_a so sess_b becomes least-recently-active
    clock.advance(minutes=1)
    reused_a = manager.ensure_session(sess_a.session_id)
    assert reused_a.created is False

    # Creating sess_c when at cap=2 must evict sess_b (oldest last_accessed_at)
    clock.advance(minutes=1)
    sess_c = manager.ensure_session(None)
    assert sess_c.created is True

    with db_session_factory() as db:
        remaining = set(db.scalars(select(DemoSessionModel.session_id)).all())
        assert remaining == {sess_a.session_id, sess_c.session_id}
        b_holdings = list(
            db.scalars(
                select(HoldingModel).where(HoldingModel.session_id == sess_b.session_id)
            ).all()
        )
        assert b_holdings == []

    # Now make sess_a expire while sess_c stays active (touch sess_c at +90m)
    clock.advance(minutes=90)
    assert manager.ensure_session(sess_c.session_id).created is False
    # At +125m from sess_a's last touch, sess_a is expired while sess_c still has >80m left
    clock.advance(minutes=35)
    sess_d = manager.ensure_session(None)
    assert sess_d.created is True

    with db_session_factory() as db:
        remaining_after_expired = set(db.scalars(select(DemoSessionModel.session_id)).all())
        assert remaining_after_expired == {sess_c.session_id, sess_d.session_id}

    # Evicted sess_b returning with old cookie transparently gets a fresh session (no 404)
    rebuilt_b = manager.ensure_session(sess_b.session_id)
    assert rebuilt_b.created is True
    assert rebuilt_b.session_id != sess_b.session_id
