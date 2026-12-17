"""SQLAlchemy 2.0 Typed ORM models for Invest Kongming (PostgreSQL)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

PRICE_NUMERIC = Numeric(20, 2, asdecimal=True)
RATIO_NUMERIC = Numeric(12, 6, asdecimal=True)
EXACT_DECIMAL = Numeric(asdecimal=True)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class DemoSessionModel(Base):
    """Tracks isolated visitor sessions in demo mode for TTL expiration."""

    __tablename__ = "demo_sessions"

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    last_accessed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )


class HoldingModel(Base):
    """Per-session strategy parameters for a tracked ticker symbol."""

    __tablename__ = "holdings"
    __table_args__ = (
        UniqueConstraint("session_id", "symbol", name="uq_holdings_session_symbol"),
        CheckConstraint("budget > 0", name="budget_positive"),
        CheckConstraint("initial_price > 0", name="initial_price_positive"),
        CheckConstraint("base_ratio > 0 AND base_ratio <= 1", name="base_ratio_range"),
        CheckConstraint("realized_profit >= 0", name="realized_profit_non_negative"),
        CheckConstraint("realized_fees >= 0", name="realized_fees_non_negative"),
        CheckConstraint("base_profit_pool >= 0", name="base_profit_pool_non_negative"),
        CheckConstraint(
            "fee_preset IN ('zero', 'ibkr_tiered', 'ibkr_fixed', 'percentage', 'custom')",
            name="fee_preset_valid",
        ),
        CheckConstraint("fee_per_share >= 0", name="fee_per_share_non_negative"),
        CheckConstraint("fee_rate_pct >= 0 AND fee_rate_pct < 1", name="fee_rate_pct_range"),
        CheckConstraint("fee_min >= 0", name="fee_min_non_negative"),
        CheckConstraint(
            "fee_max_pct IS NULL OR (fee_max_pct > 0 AND fee_max_pct <= 1)",
            name="fee_max_pct_range",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False)
    budget: Mapped[Decimal] = mapped_column(PRICE_NUMERIC, nullable=False)
    initial_price: Mapped[Decimal] = mapped_column(PRICE_NUMERIC, nullable=False)
    base_ratio: Mapped[Decimal] = mapped_column(EXACT_DECIMAL, nullable=False)
    grid_step_atr_mult: Mapped[Decimal] = mapped_column(EXACT_DECIMAL, nullable=False)
    trail_buffer_atr_mult: Mapped[Decimal] = mapped_column(EXACT_DECIMAL, nullable=False)
    stop_limit_slippage_atr_mult: Mapped[Decimal] = mapped_column(EXACT_DECIMAL, nullable=False)
    take_profit_atr_mult: Mapped[Decimal] = mapped_column(EXACT_DECIMAL, nullable=False)
    max_depth_atr_mult: Mapped[Decimal] = mapped_column(EXACT_DECIMAL, nullable=False)
    realized_profit: Mapped[Decimal] = mapped_column(
        PRICE_NUMERIC, nullable=False, default=Decimal("0.00")
    )
    realized_fees: Mapped[Decimal] = mapped_column(
        PRICE_NUMERIC, nullable=False, default=Decimal("0.00")
    )
    base_profit_pool: Mapped[Decimal] = mapped_column(
        PRICE_NUMERIC, nullable=False, default=Decimal("0.00")
    )
    fee_preset: Mapped[str] = mapped_column(String(16), nullable=False, default="zero")
    fee_per_share: Mapped[Decimal] = mapped_column(
        EXACT_DECIMAL, nullable=False, default=Decimal("0")
    )
    fee_rate_pct: Mapped[Decimal] = mapped_column(
        RATIO_NUMERIC, nullable=False, default=Decimal("0.000000")
    )
    fee_min: Mapped[Decimal] = mapped_column(PRICE_NUMERIC, nullable=False, default=Decimal("0.00"))
    fee_max_pct: Mapped[Decimal | None] = mapped_column(RATIO_NUMERIC, nullable=True, default=None)
    atr_14_pct: Mapped[Decimal | None] = mapped_column(RATIO_NUMERIC, nullable=True)
    atr_50_pct: Mapped[Decimal | None] = mapped_column(RATIO_NUMERIC, nullable=True)
    atr_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    atr_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    lots: Mapped[list[HoldingLotModel]] = relationship(
        back_populates="holding",
        cascade="all, delete-orphan",
        order_by="HoldingLotModel.sort_order",
    )
    settlements: Mapped[list[SettlementRecordModel]] = relationship(
        back_populates="holding",
        cascade="all, delete-orphan",
        order_by="SettlementRecordModel.settled_at.desc()",
    )


class HoldingLotModel(Base):
    """Individual base or grid lot belonging to a HoldingModel."""

    __tablename__ = "holding_lots"
    __table_args__ = (
        CheckConstraint("type IN ('base', 'grid')", name="lot_type_valid"),
        CheckConstraint("price > 0", name="lot_price_positive"),
        CheckConstraint("shares >= 1", name="lot_shares_positive"),
        CheckConstraint("buy_fee >= 0", name="buy_fee_non_negative"),
        Index(
            "uq_holding_lots_one_base_per_holding",
            "holding_id",
            unique=True,
            postgresql_where=text("type = 'base'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    holding_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("holdings.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    type: Mapped[str] = mapped_column(String(8), nullable=False)
    price: Mapped[Decimal] = mapped_column(PRICE_NUMERIC, nullable=False)
    shares: Mapped[int] = mapped_column(Integer, nullable=False)
    buy_fee: Mapped[Decimal] = mapped_column(PRICE_NUMERIC, nullable=False, default=Decimal("0.00"))
    filled_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    holding: Mapped[HoldingModel] = relationship(back_populates="lots")


class SettlementRecordModel(Base):
    """Immutable per-settlement ledger recording gross/net profit and fees."""

    __tablename__ = "settlement_records"
    __table_args__ = (
        CheckConstraint("entry_price > 0", name="entry_price_positive"),
        CheckConstraint("exit_price > 0", name="exit_price_positive"),
        CheckConstraint("shares >= 1", name="shares_positive"),
        CheckConstraint(
            "sell_shares >= 0 AND retain_shares >= 0 AND sell_shares + retain_shares = shares",
            name="share_split_valid",
        ),
        CheckConstraint("buy_fee >= 0", name="buy_fee_non_negative"),
        CheckConstraint("sell_fee >= 0", name="sell_fee_non_negative"),
        CheckConstraint("total_fee >= 0", name="total_fee_non_negative"),
        Index(
            "ix_settlement_records_session_symbol_settled",
            "session_id",
            "symbol",
            "settled_at",
        ),
        Index(
            "ix_settlement_records_session_settled",
            "session_id",
            "settled_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    holding_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("holdings.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    symbol: Mapped[str] = mapped_column(String(16), nullable=False)
    source_lot_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    entry_price: Mapped[Decimal] = mapped_column(PRICE_NUMERIC, nullable=False)
    exit_price: Mapped[Decimal] = mapped_column(PRICE_NUMERIC, nullable=False)
    shares: Mapped[int] = mapped_column(Integer, nullable=False)
    sell_shares: Mapped[int] = mapped_column(Integer, nullable=False)
    retain_shares: Mapped[int] = mapped_column(Integer, nullable=False)
    gross_gain: Mapped[Decimal] = mapped_column(PRICE_NUMERIC, nullable=False)
    buy_fee: Mapped[Decimal] = mapped_column(PRICE_NUMERIC, nullable=False)
    sell_fee: Mapped[Decimal] = mapped_column(PRICE_NUMERIC, nullable=False)
    total_fee: Mapped[Decimal] = mapped_column(PRICE_NUMERIC, nullable=False)
    net_gain: Mapped[Decimal] = mapped_column(PRICE_NUMERIC, nullable=False)
    fee_drag_pct: Mapped[Decimal | None] = mapped_column(RATIO_NUMERIC, nullable=True)
    filled_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
    settled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    holding: Mapped[HoldingModel] = relationship(back_populates="settlements")


class AtrCacheModel(Base):
    """Global shared market close and Wilder ATR% cache (not session-scoped)."""

    __tablename__ = "atr_cache"
    __table_args__ = (
        CheckConstraint("close > 0", name="atr_cache_close_positive"),
        CheckConstraint("atr_14_pct > 0 AND atr_14_pct < 1", name="atr_cache_atr14_range"),
        CheckConstraint("atr_50_pct > 0 AND atr_50_pct < 1", name="atr_cache_atr50_range"),
    )

    cache_key: Mapped[str] = mapped_column(String(32), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    trading_date: Mapped[date] = mapped_column(Date, nullable=False)
    close: Mapped[Decimal] = mapped_column(PRICE_NUMERIC, nullable=False)
    atr_14_pct: Mapped[Decimal] = mapped_column(RATIO_NUMERIC, nullable=False)
    atr_50_pct: Mapped[Decimal] = mapped_column(RATIO_NUMERIC, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )


class OrderModel(Base):
    """Human-in-the-Loop order review queue and VAG Grid bracket order record."""

    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("side IN ('BUY', 'SELL')", name="order_side_valid"),
        CheckConstraint(
            "order_type IN ('LMT', 'STP_LMT', 'TRAIL', 'TRAIL_LMT')",
            name="order_type_valid",
        ),
        CheckConstraint(
            "source_kind IN ('initial_base', 'future_grid_buy', 'holding_take_profit', 'reverse_buy', 'reverse_sell')",
            name="order_source_kind_valid",
        ),
        CheckConstraint(
            "status IN ('draft', 'pending_review', 'submitted', 'filled', 'cancelled', 'rejected')",
            name="order_status_valid",
        ),
        CheckConstraint("shares >= 1", name="order_shares_positive"),
        CheckConstraint(
            "estimated_fee IS NULL OR estimated_fee >= 0",
            name="estimated_fee_non_negative",
        ),
        CheckConstraint(
            "actual_fee IS NULL OR actual_fee >= 0",
            name="actual_fee_non_negative",
        ),
        Index("ix_orders_session_symbol_status", "session_id", "symbol", "status"),
        Index(
            "ix_orders_session_idempotency_key",
            "session_id",
            "idempotency_key",
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    order_group_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    parent_order_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("orders.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    broker_name: Mapped[str] = mapped_column(String(32), nullable=False, default="mock")
    broker_order_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)

    symbol: Mapped[str] = mapped_column(String(16), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    order_type: Mapped[str] = mapped_column(String(16), nullable=False)
    source_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    source_lot_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    grid_level: Mapped[int | None] = mapped_column(Integer, nullable=True)

    shares: Mapped[int] = mapped_column(Integer, nullable=False)
    trigger_price: Mapped[Decimal | None] = mapped_column(PRICE_NUMERIC, nullable=True)
    stop_price: Mapped[Decimal | None] = mapped_column(PRICE_NUMERIC, nullable=True)
    limit_price: Mapped[Decimal | None] = mapped_column(PRICE_NUMERIC, nullable=True)
    trail_pct: Mapped[Decimal | None] = mapped_column(RATIO_NUMERIC, nullable=True)
    outside_rth: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    estimated_notional: Mapped[Decimal | None] = mapped_column(PRICE_NUMERIC, nullable=True)
    estimated_fee: Mapped[Decimal | None] = mapped_column(PRICE_NUMERIC, nullable=True)

    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending_review")
    filled_price: Mapped[Decimal | None] = mapped_column(PRICE_NUMERIC, nullable=True)
    filled_shares: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actual_fee: Mapped[Decimal | None] = mapped_column(PRICE_NUMERIC, nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    filled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class OrderSubmissionModel(Base):
    """Idempotency guard table ensuring atomic deduplication for batch order submissions."""

    __tablename__ = "order_submissions"

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
