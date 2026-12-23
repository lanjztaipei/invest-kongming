"""Demo mode visitor session isolation, TTL cleanup, and 5-ticker seed data."""

from __future__ import annotations

import re
import secrets
import threading
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Final, Protocol

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.decimal_utils import ZERO
from app.core.fees import FEE_PRESET_DEFAULTS, FeePreset
from app.db.models import (
    DemoSessionModel,
    HoldingLotModel,
    HoldingModel,
    OrderModel,
    OrderSubmissionModel,
)
from app.providers.base import Clock
from app.storage.holdings_store import DEFAULT_SESSION_ID, LotType

_SESSION_ID_RE: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
DEFAULT_CLEANUP_INTERVAL_SECONDS: Final[int] = 300


@dataclass(frozen=True)
class SeedLot:
    type: LotType
    price: Decimal
    shares: int
    buy_fee: Decimal = ZERO
    filled_at: str | None = None
    note: str | None = None


@dataclass(frozen=True)
class SeedHolding:
    symbol: str
    budget: Decimal
    initial_price: Decimal
    base_ratio: Decimal
    grid_step_pct: Decimal
    trail_buffer_pct: Decimal
    stop_limit_slippage_pct: Decimal
    max_depth_pct: Decimal
    lots: tuple[SeedLot, ...]
    fee_preset: FeePreset = "ibkr_tiered"


DEMO_HOLDING_SEEDS: Final[tuple[SeedHolding, ...]] = (
    SeedHolding(
        symbol="AAPL",
        budget=Decimal("20000.00"),
        initial_price=Decimal("228.50"),
        base_ratio=Decimal("0.30"),
        grid_step_pct=Decimal("0.015000"),
        trail_buffer_pct=Decimal("0.004000"),
        stop_limit_slippage_pct=Decimal("0.001500"),
        max_depth_pct=Decimal("0.150000"),
        fee_preset="ibkr_tiered",
        lots=(
            SeedLot(
                type="base",
                price=Decimal("228.50"),
                shares=26,
                buy_fee=Decimal("0.35"),
                filled_at="2026-10-15",
                note="初始底倉",
            ),
            SeedLot(
                type="grid",
                price=Decimal("225.07"),
                shares=10,
                buy_fee=Decimal("0.35"),
                filled_at="2026-10-28",
                note="第 1 層加碼",
            ),
            SeedLot(
                type="grid",
                price=Decimal("221.70"),
                shares=11,
                buy_fee=Decimal("0.35"),
                filled_at="2026-11-12",
                note="第 2 層加碼",
            ),
        ),
    ),
    SeedHolding(
        symbol="GOOGL",
        budget=Decimal("18000.00"),
        initial_price=Decimal("176.40"),
        base_ratio=Decimal("0.30"),
        grid_step_pct=Decimal("0.020000"),
        trail_buffer_pct=Decimal("0.005000"),
        stop_limit_slippage_pct=Decimal("0.002000"),
        max_depth_pct=Decimal("0.200000"),
        fee_preset="ibkr_tiered",
        lots=(
            SeedLot(
                type="base",
                price=Decimal("176.40"),
                shares=30,
                buy_fee=Decimal("0.35"),
                filled_at="2026-10-20",
                note="初始底倉",
            ),
            SeedLot(
                type="grid",
                price=Decimal("172.87"),
                shares=12,
                buy_fee=Decimal("0.35"),
                filled_at="2026-11-05",
                note="第 1 層加碼",
            ),
        ),
    ),
    SeedHolding(
        symbol="MSFT",
        budget=Decimal("25000.00"),
        initial_price=Decimal("418.00"),
        base_ratio=Decimal("0.30"),
        grid_step_pct=Decimal("0.015000"),
        trail_buffer_pct=Decimal("0.004000"),
        stop_limit_slippage_pct=Decimal("0.001500"),
        max_depth_pct=Decimal("0.150000"),
        fee_preset="ibkr_fixed",
        lots=(
            SeedLot(
                type="base",
                price=Decimal("418.00"),
                shares=17,
                buy_fee=Decimal("1.00"),
                filled_at="2026-11-18",
                note="初始底倉",
            ),
        ),
    ),
    SeedHolding(
        symbol="NVDA",
        budget=Decimal("30000.00"),
        initial_price=Decimal("142.00"),
        base_ratio=Decimal("0.30"),
        grid_step_pct=Decimal("0.030000"),
        trail_buffer_pct=Decimal("0.007500"),
        stop_limit_slippage_pct=Decimal("0.002500"),
        max_depth_pct=Decimal("0.300000"),
        fee_preset="ibkr_tiered",
        lots=(
            SeedLot(
                type="base",
                price=Decimal("142.00"),
                shares=63,
                buy_fee=Decimal("0.35"),
                filled_at="2026-10-08",
                note="初始底倉",
            ),
            SeedLot(
                type="grid",
                price=Decimal("137.74"),
                shares=22,
                buy_fee=Decimal("0.35"),
                filled_at="2026-10-22",
                note="第 1 層加碼",
            ),
            SeedLot(
                type="grid",
                price=Decimal("133.61"),
                shares=24,
                buy_fee=Decimal("0.35"),
                filled_at="2026-11-08",
                note="第 2 層加碼",
            ),
        ),
    ),
    SeedHolding(
        symbol="GLDM",
        budget=Decimal("15000.00"),
        initial_price=Decimal("52.40"),
        base_ratio=Decimal("0.35"),
        grid_step_pct=Decimal("0.010000"),
        trail_buffer_pct=Decimal("0.003000"),
        stop_limit_slippage_pct=Decimal("0.001000"),
        max_depth_pct=Decimal("0.100000"),
        fee_preset="ibkr_tiered",
        lots=(
            SeedLot(
                type="base",
                price=Decimal("52.40"),
                shares=100,
                buy_fee=Decimal("0.35"),
                filled_at="2026-10-12",
                note="初始底倉",
            ),
            SeedLot(
                type="grid",
                price=Decimal("51.88"),
                shares=35,
                buy_fee=Decimal("0.35"),
                filled_at="2026-11-01",
                note="第 1 層加碼",
            ),
        ),
    ),
)

DEMO_SEED_SYMBOLS: Final[tuple[str, ...]] = tuple(
    sorted(seed.symbol for seed in DEMO_HOLDING_SEEDS)
)


@dataclass(frozen=True)
class ResolvedDemoSession:
    session_id: str
    created: bool
    expires_at: datetime


class DemoSessionManager(Protocol):
    """Manages isolated demo visitor sessions, seeding, reset, and TTL expiration."""

    def ensure_session(
        self,
        cookie_session_id: str | None,
        *,
        before_create: Callable[[], None] | None = None,
    ) -> ResolvedDemoSession: ...
    def reset_session(
        self,
        cookie_session_id: str | None,
        *,
        before_create: Callable[[], None] | None = None,
    ) -> ResolvedDemoSession: ...
    def cleanup_expired_sessions(self) -> int: ...


def is_valid_demo_session_id(value: str | None) -> bool:
    """Return True if cookie value is a well-formed demo session identifier."""
    if value is None or value == DEFAULT_SESSION_ID:
        return False
    return _SESSION_ID_RE.match(value) is not None


class SqlAlchemyDemoSessionManager:
    """PostgreSQL-backed demo session manager with automatic seeding and TTL purge."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        *,
        clock: Clock,
        ttl_hours: int,
        cleanup_interval_seconds: int = DEFAULT_CLEANUP_INTERVAL_SECONDS,
        max_active_sessions: int | None = None,
    ) -> None:
        if max_active_sessions is not None and max_active_sessions < 1:
            raise ValueError("max_active_sessions must be >= 1")
        self._session_factory = session_factory
        self._clock = clock
        self._ttl = timedelta(hours=ttl_hours)
        self._cleanup_interval = timedelta(seconds=cleanup_interval_seconds)
        self._max_active_sessions = max_active_sessions
        self._cleanup_lock = threading.Lock()
        self._last_cleanup_at: datetime | None = None

    def _purge_sessions(self, db: Session, session_ids: Sequence[str]) -> int:
        safe_ids = [sid for sid in session_ids if sid != DEFAULT_SESSION_ID]
        if not safe_ids:
            return 0
        db.execute(
            delete(OrderSubmissionModel).where(OrderSubmissionModel.session_id.in_(safe_ids))
        )
        db.execute(delete(OrderModel).where(OrderModel.session_id.in_(safe_ids)))
        db.execute(delete(HoldingModel).where(HoldingModel.session_id.in_(safe_ids)))
        db.execute(delete(DemoSessionModel).where(DemoSessionModel.session_id.in_(safe_ids)))
        return len(safe_ids)

    def _clear_session_data(self, db: Session, session_id: str) -> None:
        db.execute(
            delete(OrderSubmissionModel).where(OrderSubmissionModel.session_id == session_id)
        )
        db.execute(delete(OrderModel).where(OrderModel.session_id == session_id))
        db.execute(delete(HoldingModel).where(HoldingModel.session_id == session_id))

    def _seed_holdings(self, db: Session, session_id: str, now: datetime) -> None:
        for seed in DEMO_HOLDING_SEEDS:
            fee_defaults = FEE_PRESET_DEFAULTS[seed.fee_preset]
            holding = HoldingModel(
                id=str(uuid.uuid4()),
                session_id=session_id,
                symbol=seed.symbol,
                budget=seed.budget,
                initial_price=seed.initial_price,
                base_ratio=seed.base_ratio,
                grid_step_pct=seed.grid_step_pct,
                trail_buffer_pct=seed.trail_buffer_pct,
                stop_limit_slippage_pct=seed.stop_limit_slippage_pct,
                max_depth_pct=seed.max_depth_pct,
                fee_preset=fee_defaults.preset,
                fee_per_share=fee_defaults.per_share,
                fee_rate_pct=fee_defaults.rate_pct,
                fee_min=fee_defaults.min_fee,
                fee_max_pct=fee_defaults.max_pct,
                created_at=now,
                updated_at=now,
            )
            for idx, lot in enumerate(seed.lots):
                holding.lots.append(
                    HoldingLotModel(
                        id=str(uuid.uuid4()),
                        session_id=session_id,
                        type=lot.type,
                        price=lot.price,
                        shares=lot.shares,
                        buy_fee=lot.buy_fee,
                        filled_at=lot.filled_at,
                        note=lot.note,
                        sort_order=idx,
                        created_at=now,
                        updated_at=now,
                    )
                )
            db.add(holding)

    def _delete_expired_in_tx(self, db: Session, now: datetime) -> int:
        expired_ids = list(
            db.scalars(
                select(DemoSessionModel.session_id).where(DemoSessionModel.expires_at <= now)
            ).all()
        )
        return self._purge_sessions(db, expired_ids)

    def _maybe_cleanup_expired(self, db: Session, now: datetime) -> int:
        with self._cleanup_lock:
            if (
                self._last_cleanup_at is not None
                and now - self._last_cleanup_at < self._cleanup_interval
            ):
                return 0
            self._last_cleanup_at = now
        return self._delete_expired_in_tx(db, now)

    def _evict_excess_sessions_if_needed(self, db: Session, now: datetime) -> int:
        if self._max_active_sessions is None:
            return 0
        total = db.scalar(select(func.count(DemoSessionModel.session_id))) or 0
        if total < self._max_active_sessions:
            return 0

        evicted = self._delete_expired_in_tx(db, now)
        remaining = db.scalar(select(func.count(DemoSessionModel.session_id))) or 0
        if remaining >= self._max_active_sessions:
            to_evict = remaining - self._max_active_sessions + 1
            victim_ids = list(
                db.scalars(
                    select(DemoSessionModel.session_id)
                    .order_by(
                        DemoSessionModel.last_accessed_at.asc(),
                        DemoSessionModel.created_at.asc(),
                        DemoSessionModel.session_id.asc(),
                    )
                    .limit(to_evict)
                ).all()
            )
            evicted += self._purge_sessions(db, victim_ids)
        return evicted

    def _create_fresh_session(
        self,
        db: Session,
        now: datetime,
        expires_at: datetime,
        *,
        before_create: Callable[[], None] | None = None,
    ) -> str:
        if before_create is not None:
            before_create()
        self._evict_excess_sessions_if_needed(db, now)
        new_session_id = secrets.token_urlsafe(24)
        db.add(
            DemoSessionModel(
                session_id=new_session_id,
                created_at=now,
                last_accessed_at=now,
                expires_at=expires_at,
            )
        )
        self._seed_holdings(db, new_session_id, now)
        return new_session_id

    def cleanup_expired_sessions(self) -> int:
        now = self._clock.now()
        with self._session_factory() as db:
            deleted = self._delete_expired_in_tx(db, now)
            db.commit()
        with self._cleanup_lock:
            self._last_cleanup_at = now
        return deleted

    def ensure_session(
        self,
        cookie_session_id: str | None,
        *,
        before_create: Callable[[], None] | None = None,
    ) -> ResolvedDemoSession:
        now = self._clock.now()
        expires_at = now + self._ttl
        with self._session_factory() as db:
            self._maybe_cleanup_expired(db, now)
            if is_valid_demo_session_id(cookie_session_id):
                assert cookie_session_id is not None
                existing = db.get(DemoSessionModel, cookie_session_id)
                if existing is not None and existing.expires_at > now:
                    existing.last_accessed_at = now
                    existing.expires_at = expires_at
                    db.commit()
                    return ResolvedDemoSession(
                        session_id=existing.session_id,
                        created=False,
                        expires_at=expires_at,
                    )
                if existing is not None:
                    self._purge_sessions(db, [existing.session_id])

            new_session_id = self._create_fresh_session(
                db,
                now,
                expires_at,
                before_create=before_create,
            )
            db.commit()
            return ResolvedDemoSession(
                session_id=new_session_id,
                created=True,
                expires_at=expires_at,
            )

    def reset_session(
        self,
        cookie_session_id: str | None,
        *,
        before_create: Callable[[], None] | None = None,
    ) -> ResolvedDemoSession:
        now = self._clock.now()
        expires_at = now + self._ttl
        with self._session_factory() as db:
            self._maybe_cleanup_expired(db, now)
            if is_valid_demo_session_id(cookie_session_id):
                assert cookie_session_id is not None
                existing = db.get(DemoSessionModel, cookie_session_id)
                if existing is not None and existing.expires_at > now:
                    self._clear_session_data(db, existing.session_id)
                    self._seed_holdings(db, existing.session_id, now)
                    existing.last_accessed_at = now
                    existing.expires_at = expires_at
                    db.commit()
                    return ResolvedDemoSession(
                        session_id=existing.session_id,
                        created=False,
                        expires_at=expires_at,
                    )
                if existing is not None:
                    self._purge_sessions(db, [existing.session_id])

            new_session_id = self._create_fresh_session(
                db,
                now,
                expires_at,
                before_create=before_create,
            )
            db.commit()
            return ResolvedDemoSession(
                session_id=new_session_id,
                created=True,
                expires_at=expires_at,
            )
