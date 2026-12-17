"""Holdings repository protocol and SQLAlchemy 2.0 PostgreSQL implementation."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Final, Literal, Protocol, cast

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.core.decimal_utils import ZERO, fmt_price, fmt_ratio, round_price, round_ratio
from app.core.errors import BaseLotExistsError, NotFoundError, QuotaExceededError, ValidationError
from app.core.fees import (
    FeePreset,
    FeeSchedule,
    compute_fee_drag_pct,
    estimate_order_fee,
    resolve_fee_schedule,
    validate_fee_amount,
    validate_fee_schedule,
)
from app.core.strategy import (
    compute_initial_base_shares,
    compute_settlement,
    validate_atr_params,
    validate_core_params,
    validate_lot_fields,
    validate_symbol,
)
from app.db.models import HoldingLotModel, HoldingModel, SettlementRecordModel
from app.providers.base import Clock, SystemClock

UNSET: Final[object] = object()
DEFAULT_SESSION_ID: Final[str] = "default"

LotType = Literal["base", "grid"]
AtrSource = Literal["fetched", "manual"]


@dataclass(frozen=True)
class StoredLot:
    id: str
    type: LotType
    price: Decimal
    shares: int
    filled_at: str | None = None
    note: str | None = None
    buy_fee: Decimal = ZERO

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "price": fmt_price(self.price),
            "shares": self.shares,
            "buy_fee": fmt_price(self.buy_fee),
            "filled_at": self.filled_at,
            "note": self.note,
        }


@dataclass(frozen=True)
class StoredHolding:
    symbol: str
    budget: Decimal
    initial_price: Decimal
    base_ratio: Decimal
    grid_step_atr_mult: Decimal
    trail_buffer_atr_mult: Decimal
    stop_limit_slippage_atr_mult: Decimal
    take_profit_atr_mult: Decimal
    max_depth_atr_mult: Decimal
    realized_profit: Decimal
    base_profit_pool: Decimal
    atr_14_pct: Decimal | None
    atr_50_pct: Decimal | None
    atr_source: AtrSource | None
    atr_date: str | None
    lots: tuple[StoredLot, ...]
    realized_fees: Decimal = ZERO
    fee_preset: FeePreset = "zero"
    fee_per_share: Decimal = ZERO
    fee_rate_pct: Decimal = ZERO
    fee_min: Decimal = ZERO
    fee_max_pct: Decimal | None = None

    def to_dict(self) -> dict[str, Any]:
        open_buy_fees = sum((lot.buy_fee for lot in self.lots), ZERO)
        total_fees_paid = self.realized_fees + open_buy_fees
        net_realized_profit = self.realized_profit - self.realized_fees
        fee_drag = compute_fee_drag_pct(
            total_fee=self.realized_fees,
            gross_profit=self.realized_profit,
        )
        return {
            "symbol": self.symbol,
            "budget": fmt_price(self.budget),
            "initial_price": fmt_price(self.initial_price),
            "base_ratio": str(self.base_ratio),
            "grid_step_atr_mult": str(self.grid_step_atr_mult),
            "trail_buffer_atr_mult": str(self.trail_buffer_atr_mult),
            "stop_limit_slippage_atr_mult": str(self.stop_limit_slippage_atr_mult),
            "take_profit_atr_mult": str(self.take_profit_atr_mult),
            "max_depth_atr_mult": str(self.max_depth_atr_mult),
            "realized_profit": fmt_price(self.realized_profit),
            "realized_fees": fmt_price(self.realized_fees),
            "open_buy_fees": fmt_price(open_buy_fees),
            "total_fees_paid": fmt_price(total_fees_paid),
            "net_realized_profit": fmt_price(net_realized_profit),
            "realized_fee_drag_pct": fmt_ratio(fee_drag) if fee_drag is not None else None,
            "base_profit_pool": fmt_price(self.base_profit_pool),
            "fee_preset": self.fee_preset,
            "fee_per_share": format(self.fee_per_share, "f"),
            "fee_rate_pct": fmt_ratio(self.fee_rate_pct),
            "fee_min": fmt_price(self.fee_min),
            "fee_max_pct": fmt_ratio(self.fee_max_pct) if self.fee_max_pct is not None else None,
            "atr_14_pct": fmt_ratio(self.atr_14_pct) if self.atr_14_pct is not None else None,
            "atr_50_pct": fmt_ratio(self.atr_50_pct) if self.atr_50_pct is not None else None,
            "atr_source": self.atr_source,
            "atr_date": self.atr_date,
            "lots": [lot.to_dict() for lot in self.lots],
        }


@dataclass(frozen=True)
class SettlementSummary:
    settlement_id: str
    lot_id: str
    exit_price: Decimal
    realized_gain: Decimal
    gross_gain: Decimal
    buy_fee: Decimal
    sell_fee: Decimal
    total_fee: Decimal
    net_gain: Decimal
    fee_drag_pct: Decimal | None
    retain_shares: int
    sell_shares: int
    realized_profit: Decimal
    realized_fees: Decimal
    base_profit_pool: Decimal


@dataclass(frozen=True)
class StoredSettlementRecord:
    id: str
    symbol: str
    source_lot_id: str | None
    entry_price: Decimal
    exit_price: Decimal
    shares: int
    sell_shares: int
    retain_shares: int
    gross_gain: Decimal
    buy_fee: Decimal
    sell_fee: Decimal
    total_fee: Decimal
    net_gain: Decimal
    fee_drag_pct: Decimal | None
    filled_at: str | None
    settled_at: datetime
    note: str | None


@dataclass(frozen=True)
class SymbolFeeSummary:
    symbol: str
    fee_preset: FeePreset
    settlement_count: int
    gross_realized_profit: Decimal
    realized_fees: Decimal
    open_buy_fees: Decimal
    total_fees_paid: Decimal
    net_realized_profit: Decimal
    realized_fee_drag_pct: Decimal | None


@dataclass(frozen=True)
class PortfolioFeeSummary:
    symbol_count: int
    settlement_count: int
    total_gross_realized_profit: Decimal
    total_realized_fees: Decimal
    total_open_buy_fees: Decimal
    total_fees_paid: Decimal
    total_net_realized_profit: Decimal
    overall_realized_fee_drag_pct: Decimal | None
    by_symbol: tuple[SymbolFeeSummary, ...]
    recent_settlements: tuple[StoredSettlementRecord, ...]


class HoldingsRepository(Protocol):
    def list_symbols(self) -> list[str]: ...
    def get(self, symbol: str) -> StoredHolding: ...
    def upsert_params(
        self,
        symbol: str,
        *,
        budget: Decimal,
        initial_price: Decimal,
        base_ratio: Decimal,
        grid_step_atr_mult: Decimal,
        trail_buffer_atr_mult: Decimal,
        take_profit_atr_mult: Decimal,
        max_depth_atr_mult: Decimal,
        stop_limit_slippage_atr_mult: Decimal = Decimal("0.05"),
        realized_profit: Any = UNSET,
        realized_fees: Any = UNSET,
        base_profit_pool: Any = UNSET,
        fee_preset: Any = UNSET,
        fee_per_share: Any = UNSET,
        fee_rate_pct: Any = UNSET,
        fee_min: Any = UNSET,
        fee_max_pct: Any = UNSET,
        atr_14_pct: Any = UNSET,
        atr_50_pct: Any = UNSET,
        atr_source: Any = UNSET,
        atr_date: Any = UNSET,
    ) -> StoredHolding: ...
    def delete_symbol(self, symbol: str) -> None: ...
    def add_lot(
        self,
        symbol: str,
        *,
        lot_type: LotType,
        price: Decimal,
        shares: int,
        buy_fee: Decimal = ZERO,
        filled_at: str | None = None,
        note: str | None = None,
    ) -> tuple[str, StoredHolding]: ...
    def update_lot(
        self,
        symbol: str,
        lot_id: str,
        *,
        lot_type: LotType,
        price: Decimal,
        shares: int,
        buy_fee: Decimal = ZERO,
        filled_at: str | None = None,
        note: str | None = None,
    ) -> StoredHolding: ...
    def delete_lot(self, symbol: str, lot_id: str) -> StoredHolding: ...
    def settle_lot(
        self,
        symbol: str,
        lot_id: str,
        *,
        exit_price: Decimal,
        retain_shares: int | None = None,
        exit_fee: Decimal | None = None,
        note: str | None = None,
    ) -> tuple[SettlementSummary, StoredHolding]: ...
    def list_settlements(
        self, symbol: str
    ) -> tuple[SymbolFeeSummary, list[StoredSettlementRecord]]: ...
    def get_portfolio_fee_summary(self, *, recent_limit: int = 50) -> PortfolioFeeSummary: ...


def _to_stored_lot(model: HoldingLotModel) -> StoredLot:
    return StoredLot(
        id=model.id,
        type=cast(LotType, model.type),
        price=model.price,
        shares=model.shares,
        filled_at=model.filled_at,
        note=model.note,
        buy_fee=model.buy_fee,
    )


def _holding_fee_schedule(model: HoldingModel) -> FeeSchedule:
    return FeeSchedule(
        preset=cast(FeePreset, model.fee_preset),
        per_share=model.fee_per_share,
        rate_pct=model.fee_rate_pct,
        min_fee=model.fee_min,
        max_pct=model.fee_max_pct,
    )


def _to_stored_holding(model: HoldingModel) -> StoredHolding:
    ordered_lots = sorted(model.lots, key=lambda item: item.sort_order)
    return StoredHolding(
        symbol=model.symbol,
        budget=model.budget,
        initial_price=model.initial_price,
        base_ratio=model.base_ratio,
        grid_step_atr_mult=model.grid_step_atr_mult,
        trail_buffer_atr_mult=model.trail_buffer_atr_mult,
        stop_limit_slippage_atr_mult=model.stop_limit_slippage_atr_mult,
        take_profit_atr_mult=model.take_profit_atr_mult,
        max_depth_atr_mult=model.max_depth_atr_mult,
        realized_profit=model.realized_profit,
        realized_fees=model.realized_fees,
        base_profit_pool=model.base_profit_pool,
        fee_preset=cast(FeePreset, model.fee_preset),
        fee_per_share=model.fee_per_share,
        fee_rate_pct=model.fee_rate_pct,
        fee_min=model.fee_min,
        fee_max_pct=model.fee_max_pct,
        atr_14_pct=model.atr_14_pct,
        atr_50_pct=model.atr_50_pct,
        atr_source=cast(AtrSource | None, model.atr_source),
        atr_date=model.atr_date,
        lots=tuple(_to_stored_lot(lot) for lot in ordered_lots),
    )


def _to_stored_settlement(model: SettlementRecordModel) -> StoredSettlementRecord:
    return StoredSettlementRecord(
        id=model.id,
        symbol=model.symbol,
        source_lot_id=model.source_lot_id,
        entry_price=model.entry_price,
        exit_price=model.exit_price,
        shares=model.shares,
        sell_shares=model.sell_shares,
        retain_shares=model.retain_shares,
        gross_gain=model.gross_gain,
        buy_fee=model.buy_fee,
        sell_fee=model.sell_fee,
        total_fee=model.total_fee,
        net_gain=model.net_gain,
        fee_drag_pct=model.fee_drag_pct,
        filled_at=model.filled_at,
        settled_at=model.settled_at,
        note=model.note,
    )


def _build_symbol_fee_summary(model: HoldingModel) -> SymbolFeeSummary:
    open_buy_fees = round_price(sum((lot.buy_fee for lot in model.lots), ZERO))
    total_fees_paid = round_price(model.realized_fees + open_buy_fees)
    net_realized_profit = round_price(model.realized_profit - model.realized_fees)
    drag = compute_fee_drag_pct(
        total_fee=model.realized_fees,
        gross_profit=model.realized_profit,
    )
    return SymbolFeeSummary(
        symbol=model.symbol,
        fee_preset=cast(FeePreset, model.fee_preset),
        settlement_count=len(model.settlements),
        gross_realized_profit=round_price(model.realized_profit),
        realized_fees=round_price(model.realized_fees),
        open_buy_fees=open_buy_fees,
        total_fees_paid=total_fees_paid,
        net_realized_profit=net_realized_profit,
        realized_fee_drag_pct=drag,
    )


def _resolve_upsert_fee_schedule(
    *,
    existing: HoldingModel | None,
    fee_preset: Any,
    fee_per_share: Any,
    fee_rate_pct: Any,
    fee_min: Any,
    fee_max_pct: Any,
) -> FeeSchedule:
    if fee_preset is not UNSET and fee_preset is not None:
        if fee_max_pct is UNSET:
            return resolve_fee_schedule(
                preset=fee_preset,
                per_share=None if fee_per_share is UNSET else fee_per_share,
                rate_pct=None if fee_rate_pct is UNSET else fee_rate_pct,
                min_fee=None if fee_min is UNSET else fee_min,
            )
        return resolve_fee_schedule(
            preset=fee_preset,
            per_share=None if fee_per_share is UNSET else fee_per_share,
            rate_pct=None if fee_rate_pct is UNSET else fee_rate_pct,
            min_fee=None if fee_min is UNSET else fee_min,
            max_pct=fee_max_pct,
        )

    if existing is not None:
        base_schedule = _holding_fee_schedule(existing)
        updated = FeeSchedule(
            preset=base_schedule.preset,
            per_share=(
                base_schedule.per_share
                if fee_per_share is UNSET or fee_per_share is None
                else fee_per_share
            ),
            rate_pct=(
                base_schedule.rate_pct
                if fee_rate_pct is UNSET or fee_rate_pct is None
                else fee_rate_pct
            ),
            min_fee=base_schedule.min_fee if fee_min is UNSET or fee_min is None else fee_min,
            max_pct=base_schedule.max_pct if fee_max_pct is UNSET else fee_max_pct,
        )
        return validate_fee_schedule(updated)

    if fee_max_pct is UNSET:
        return resolve_fee_schedule(
            preset="zero",
            per_share=None if fee_per_share is UNSET else fee_per_share,
            rate_pct=None if fee_rate_pct is UNSET else fee_rate_pct,
            min_fee=None if fee_min is UNSET else fee_min,
        )
    return resolve_fee_schedule(
        preset="zero",
        per_share=None if fee_per_share is UNSET else fee_per_share,
        rate_pct=None if fee_rate_pct is UNSET else fee_rate_pct,
        min_fee=None if fee_min is UNSET else fee_min,
        max_pct=fee_max_pct,
    )


class SqlAlchemyHoldingsStore:
    """SQLAlchemy 2.0 PostgreSQL implementation of HoldingsRepository."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        *,
        session_id: str = DEFAULT_SESSION_ID,
        clock: Clock | None = None,
        max_symbols: int | None = None,
        max_lots_per_symbol: int | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._session_id = session_id
        self._clock: Clock = clock or SystemClock()
        self._max_symbols = max_symbols
        self._max_lots_per_symbol = max_lots_per_symbol

    @property
    def session_id(self) -> str:
        return self._session_id

    def _find_holding(
        self,
        db: Session,
        normalized_symbol: str,
        *,
        for_update: bool = False,
        include_settlements: bool = False,
    ) -> HoldingModel | None:
        stmt = (
            select(HoldingModel)
            .where(
                HoldingModel.session_id == self._session_id,
                HoldingModel.symbol == normalized_symbol,
            )
            .options(selectinload(HoldingModel.lots))
        )
        if include_settlements:
            stmt = stmt.options(selectinload(HoldingModel.settlements))
        if for_update:
            stmt = stmt.with_for_update()
        return db.scalar(stmt)

    def _require_holding(
        self,
        db: Session,
        normalized_symbol: str,
        *,
        for_update: bool = False,
        include_settlements: bool = False,
    ) -> HoldingModel:
        model = self._find_holding(
            db,
            normalized_symbol,
            for_update=for_update,
            include_settlements=include_settlements,
        )
        if model is None:
            raise NotFoundError(f"找不到代號 {normalized_symbol} 的持股設定")
        return model

    def list_symbols(self) -> list[str]:
        stmt = (
            select(HoldingModel.symbol)
            .where(HoldingModel.session_id == self._session_id)
            .order_by(HoldingModel.symbol.asc())
        )
        with self._session_factory() as db:
            return list(db.scalars(stmt).all())

    def get(self, symbol: str) -> StoredHolding:
        normalized_symbol = symbol.upper()
        with self._session_factory() as db:
            model = self._require_holding(db, normalized_symbol)
            return _to_stored_holding(model)

    def upsert_params(
        self,
        symbol: str,
        *,
        budget: Decimal,
        initial_price: Decimal,
        base_ratio: Decimal,
        grid_step_atr_mult: Decimal,
        trail_buffer_atr_mult: Decimal,
        take_profit_atr_mult: Decimal,
        max_depth_atr_mult: Decimal,
        stop_limit_slippage_atr_mult: Decimal = Decimal("0.05"),
        realized_profit: Any = UNSET,
        realized_fees: Any = UNSET,
        base_profit_pool: Any = UNSET,
        fee_preset: Any = UNSET,
        fee_per_share: Any = UNSET,
        fee_rate_pct: Any = UNSET,
        fee_min: Any = UNSET,
        fee_max_pct: Any = UNSET,
        atr_14_pct: Any = UNSET,
        atr_50_pct: Any = UNSET,
        atr_source: Any = UNSET,
        atr_date: Any = UNSET,
    ) -> StoredHolding:
        normalized_symbol = validate_symbol(symbol)

        atr_14_provided = atr_14_pct is not UNSET
        atr_50_provided = atr_50_pct is not UNSET
        if atr_14_provided != atr_50_provided:
            raise ValidationError("atr_14_pct 與 atr_50_pct 必須同時提供或同時省略")
        if atr_14_provided and ((atr_14_pct is None) != (atr_50_pct is None)):
            raise ValidationError("atr_14_pct 與 atr_50_pct 必須同時有值或同時為空")

        if (
            atr_source is not UNSET
            and atr_source is not None
            and atr_source not in ("fetched", "manual")
        ):
            raise ValidationError("atr_source 只能為 'fetched' 或 'manual'")

        with self._session_factory() as db, db.begin():
            existing = self._find_holding(db, normalized_symbol, for_update=True)

            effective_realized_profit = (
                realized_profit
                if realized_profit is not UNSET and realized_profit is not None
                else (existing.realized_profit if existing is not None else ZERO)
            )
            effective_realized_fees = (
                realized_fees
                if realized_fees is not UNSET and realized_fees is not None
                else (existing.realized_fees if existing is not None else ZERO)
            )
            effective_base_profit_pool = (
                base_profit_pool
                if base_profit_pool is not UNSET and base_profit_pool is not None
                else (existing.base_profit_pool if existing is not None else ZERO)
            )
            resolved_fee_schedule = _resolve_upsert_fee_schedule(
                existing=existing,
                fee_preset=fee_preset,
                fee_per_share=fee_per_share,
                fee_rate_pct=fee_rate_pct,
                fee_min=fee_min,
                fee_max_pct=fee_max_pct,
            )
            effective_atr_14_pct = (
                atr_14_pct
                if atr_14_provided
                else (existing.atr_14_pct if existing is not None else None)
            )
            effective_atr_50_pct = (
                atr_50_pct
                if atr_50_provided
                else (existing.atr_50_pct if existing is not None else None)
            )
            effective_atr_source = (
                atr_source
                if atr_source is not UNSET
                else (existing.atr_source if existing is not None else None)
            )
            effective_atr_date = (
                atr_date
                if atr_date is not UNSET
                else (existing.atr_date if existing is not None else None)
            )

            validate_core_params(
                budget=budget,
                initial_price=initial_price,
                base_ratio=base_ratio,
                grid_step_atr_mult=grid_step_atr_mult,
                trail_buffer_atr_mult=trail_buffer_atr_mult,
                stop_limit_slippage_atr_mult=stop_limit_slippage_atr_mult,
                take_profit_atr_mult=take_profit_atr_mult,
                max_depth_atr_mult=max_depth_atr_mult,
                realized_profit=effective_realized_profit,
                realized_fees=effective_realized_fees,
                base_profit_pool=effective_base_profit_pool,
            )
            if effective_atr_14_pct is not None and effective_atr_50_pct is not None:
                validate_atr_params(
                    atr_14_pct=effective_atr_14_pct,
                    atr_50_pct=effective_atr_50_pct,
                    grid_step_atr_mult=grid_step_atr_mult,
                )

            rounded_budget = round_price(budget)
            rounded_initial_price = round_price(initial_price)
            rounded_realized_profit = round_price(effective_realized_profit)
            rounded_realized_fees = round_price(effective_realized_fees)
            rounded_base_profit_pool = round_price(effective_base_profit_pool)
            rounded_fee_rate_pct = round_ratio(resolved_fee_schedule.rate_pct)
            rounded_fee_min = round_price(resolved_fee_schedule.min_fee)
            rounded_fee_max_pct = (
                round_ratio(resolved_fee_schedule.max_pct)
                if resolved_fee_schedule.max_pct is not None
                else None
            )
            rounded_atr_14 = (
                round_ratio(effective_atr_14_pct) if effective_atr_14_pct is not None else None
            )
            rounded_atr_50 = (
                round_ratio(effective_atr_50_pct) if effective_atr_50_pct is not None else None
            )

            if existing is None:
                if self._max_symbols is not None:
                    symbol_count = (
                        db.scalar(
                            select(func.count(HoldingModel.id)).where(
                                HoldingModel.session_id == self._session_id
                            )
                        )
                        or 0
                    )
                    if symbol_count >= self._max_symbols:
                        raise QuotaExceededError(
                            f"Demo 模式每個 Session 最多僅支援 {self._max_symbols} 檔持股，"
                            "請先刪除既有標的或重置範例資料"
                        )
                model = HoldingModel(
                    id=str(uuid.uuid4()),
                    session_id=self._session_id,
                    symbol=normalized_symbol,
                    budget=rounded_budget,
                    initial_price=rounded_initial_price,
                    base_ratio=base_ratio,
                    grid_step_atr_mult=grid_step_atr_mult,
                    trail_buffer_atr_mult=trail_buffer_atr_mult,
                    stop_limit_slippage_atr_mult=stop_limit_slippage_atr_mult,
                    take_profit_atr_mult=take_profit_atr_mult,
                    max_depth_atr_mult=max_depth_atr_mult,
                    realized_profit=rounded_realized_profit,
                    realized_fees=rounded_realized_fees,
                    base_profit_pool=rounded_base_profit_pool,
                    fee_preset=resolved_fee_schedule.preset,
                    fee_per_share=resolved_fee_schedule.per_share,
                    fee_rate_pct=rounded_fee_rate_pct,
                    fee_min=rounded_fee_min,
                    fee_max_pct=rounded_fee_max_pct,
                    atr_14_pct=rounded_atr_14,
                    atr_50_pct=rounded_atr_50,
                    atr_source=effective_atr_source,
                    atr_date=effective_atr_date,
                )
                db.add(model)
            else:
                model = existing
                model.budget = rounded_budget
                model.initial_price = rounded_initial_price
                model.base_ratio = base_ratio
                model.grid_step_atr_mult = grid_step_atr_mult
                model.trail_buffer_atr_mult = trail_buffer_atr_mult
                model.stop_limit_slippage_atr_mult = stop_limit_slippage_atr_mult
                model.take_profit_atr_mult = take_profit_atr_mult
                model.max_depth_atr_mult = max_depth_atr_mult
                model.realized_profit = rounded_realized_profit
                model.realized_fees = rounded_realized_fees
                model.base_profit_pool = rounded_base_profit_pool
                model.fee_preset = resolved_fee_schedule.preset
                model.fee_per_share = resolved_fee_schedule.per_share
                model.fee_rate_pct = rounded_fee_rate_pct
                model.fee_min = rounded_fee_min
                model.fee_max_pct = rounded_fee_max_pct
                model.atr_14_pct = rounded_atr_14
                model.atr_50_pct = rounded_atr_50
                model.atr_source = effective_atr_source
                model.atr_date = effective_atr_date

            if len(model.lots) == 0:
                initial_base_shares = compute_initial_base_shares(
                    budget=budget,
                    realized_profit=effective_realized_profit,
                    realized_fees=effective_realized_fees,
                    base_ratio=base_ratio,
                    initial_price=initial_price,
                    fee_schedule=resolved_fee_schedule,
                )
                if initial_base_shares > 0:
                    est_base_fee = estimate_order_fee(
                        shares=initial_base_shares,
                        price=rounded_initial_price,
                        schedule=resolved_fee_schedule,
                    )
                    model.lots.append(
                        HoldingLotModel(
                            id=str(uuid.uuid4()),
                            holding_id=model.id,
                            session_id=self._session_id,
                            type="base",
                            price=rounded_initial_price,
                            shares=initial_base_shares,
                            buy_fee=est_base_fee,
                            filled_at=None,
                            note=None,
                            sort_order=0,
                        )
                    )

            db.flush()
            return _to_stored_holding(model)

    def delete_symbol(self, symbol: str) -> None:
        normalized_symbol = symbol.upper()
        with self._session_factory() as db, db.begin():
            model = self._require_holding(db, normalized_symbol, for_update=True)
            db.delete(model)

    def add_lot(
        self,
        symbol: str,
        *,
        lot_type: LotType,
        price: Decimal,
        shares: int,
        buy_fee: Decimal = ZERO,
        filled_at: str | None = None,
        note: str | None = None,
    ) -> tuple[str, StoredHolding]:
        normalized_symbol = symbol.upper()
        validate_lot_fields(lot_type, price, shares, buy_fee=buy_fee)

        try:
            with self._session_factory() as db, db.begin():
                model = self._require_holding(db, normalized_symbol, for_update=True)
                if (
                    self._max_lots_per_symbol is not None
                    and len(model.lots) >= self._max_lots_per_symbol
                ):
                    raise QuotaExceededError(
                        f"Demo 模式單一標的最多僅支援 {self._max_lots_per_symbol} 筆持股紀錄"
                    )
                if lot_type == "base" and any(lot.type == "base" for lot in model.lots):
                    raise BaseLotExistsError(
                        f"代號 {normalized_symbol} 已存在底倉（base lot），不可重複新增"
                    )

                new_id = str(uuid.uuid4())
                next_sort_order = max((lot.sort_order for lot in model.lots), default=-1) + 1
                model.lots.append(
                    HoldingLotModel(
                        id=new_id,
                        holding_id=model.id,
                        session_id=self._session_id,
                        type=lot_type,
                        price=round_price(price),
                        shares=shares,
                        buy_fee=round_price(buy_fee),
                        filled_at=filled_at,
                        note=note,
                        sort_order=next_sort_order,
                    )
                )
                db.flush()
                return new_id, _to_stored_holding(model)
        except IntegrityError as exc:  # pragma: no cover - defensive race guard
            raise BaseLotExistsError(
                f"代號 {normalized_symbol} 已存在底倉（base lot），不可重複新增"
            ) from exc

    def update_lot(
        self,
        symbol: str,
        lot_id: str,
        *,
        lot_type: LotType,
        price: Decimal,
        shares: int,
        buy_fee: Decimal = ZERO,
        filled_at: str | None = None,
        note: str | None = None,
    ) -> StoredHolding:
        normalized_symbol = symbol.upper()
        validate_lot_fields(lot_type, price, shares, buy_fee=buy_fee)

        try:
            with self._session_factory() as db, db.begin():
                model = self._require_holding(db, normalized_symbol, for_update=True)
                target = next((lot for lot in model.lots if lot.id == lot_id), None)
                if target is None:
                    raise NotFoundError(f"找不到持股編號 {lot_id}")

                if lot_type == "base" and any(
                    lot.type == "base" and lot.id != lot_id for lot in model.lots
                ):
                    raise BaseLotExistsError(f"代號 {normalized_symbol} 已存在其他底倉（base lot）")

                target.type = lot_type
                target.price = round_price(price)
                target.shares = shares
                target.buy_fee = round_price(buy_fee)
                target.filled_at = filled_at
                target.note = note
                db.flush()
                return _to_stored_holding(model)
        except IntegrityError as exc:  # pragma: no cover - defensive race guard
            raise BaseLotExistsError(
                f"代號 {normalized_symbol} 已存在其他底倉（base lot）"
            ) from exc

    def delete_lot(self, symbol: str, lot_id: str) -> StoredHolding:
        normalized_symbol = symbol.upper()
        with self._session_factory() as db, db.begin():
            model = self._require_holding(db, normalized_symbol, for_update=True)
            target = next((lot for lot in model.lots if lot.id == lot_id), None)
            if target is None:
                raise NotFoundError(f"找不到持股編號 {lot_id}")
            model.lots.remove(target)
            db.flush()
            return _to_stored_holding(model)

    def settle_lot(
        self,
        symbol: str,
        lot_id: str,
        *,
        exit_price: Decimal,
        retain_shares: int | None = None,
        exit_fee: Decimal | None = None,
        note: str | None = None,
    ) -> tuple[SettlementSummary, StoredHolding]:
        normalized_symbol = symbol.upper()
        now = self._clock.now()
        with self._session_factory() as db, db.begin():
            model = self._require_holding(db, normalized_symbol, for_update=True)
            target_lot = next((lot for lot in model.lots if lot.id == lot_id), None)
            if target_lot is None:
                raise NotFoundError(f"找不到持股編號 {lot_id}")

            base_lot = next((lot for lot in model.lots if lot.type == "base"), None)
            holding_schedule = _holding_fee_schedule(model)

            if exit_fee is not None:
                resolved_exit_fee = validate_fee_amount(exit_fee, "exit_fee")
            elif (
                not holding_schedule.is_zero
                and target_lot.type == "grid"
                and exit_price.is_finite()
                and exit_price > target_lot.price
            ):
                if (
                    retain_shares is not None
                    and isinstance(retain_shares, int)
                    and not isinstance(retain_shares, bool)
                    and 0 <= retain_shares <= target_lot.shares
                ):
                    resolved_exit_fee = estimate_order_fee(
                        shares=target_lot.shares - retain_shares,
                        price=exit_price,
                        schedule=holding_schedule,
                    )
                else:
                    est_fee_full = estimate_order_fee(
                        shares=target_lot.shares,
                        price=exit_price,
                        schedule=holding_schedule,
                    )
                    prelim = compute_settlement(
                        lot_type=cast(LotType, target_lot.type),
                        lot_price=target_lot.price,
                        lot_shares=target_lot.shares,
                        exit_price=exit_price,
                        retain_shares=retain_shares,
                        base_ratio=model.base_ratio,
                        realized_profit=model.realized_profit,
                        realized_fees=model.realized_fees,
                        base_profit_pool=model.base_profit_pool,
                        existing_base_shares=base_lot.shares if base_lot is not None else None,
                        existing_base_price=base_lot.price if base_lot is not None else None,
                        buy_fee=target_lot.buy_fee,
                        exit_fee=est_fee_full,
                    )
                    resolved_exit_fee = estimate_order_fee(
                        shares=prelim.sell_shares,
                        price=exit_price,
                        schedule=holding_schedule,
                    )
            else:
                resolved_exit_fee = Decimal("0.00")

            settlement = compute_settlement(
                lot_type=cast(LotType, target_lot.type),
                lot_price=target_lot.price,
                lot_shares=target_lot.shares,
                exit_price=exit_price,
                retain_shares=retain_shares,
                base_ratio=model.base_ratio,
                realized_profit=model.realized_profit,
                realized_fees=model.realized_fees,
                base_profit_pool=model.base_profit_pool,
                existing_base_shares=base_lot.shares if base_lot is not None else None,
                existing_base_price=base_lot.price if base_lot is not None else None,
                buy_fee=target_lot.buy_fee,
                exit_fee=resolved_exit_fee,
            )

            settlement_id = str(uuid.uuid4())
            db.add(
                SettlementRecordModel(
                    id=settlement_id,
                    session_id=self._session_id,
                    holding_id=model.id,
                    symbol=model.symbol,
                    source_lot_id=target_lot.id,
                    entry_price=target_lot.price,
                    exit_price=round_price(exit_price),
                    shares=target_lot.shares,
                    sell_shares=settlement.sell_shares,
                    retain_shares=settlement.retain_shares,
                    gross_gain=settlement.gross_gain,
                    buy_fee=settlement.buy_fee,
                    sell_fee=settlement.sell_fee,
                    total_fee=settlement.total_fee,
                    net_gain=settlement.net_gain,
                    fee_drag_pct=settlement.fee_drag_pct,
                    filled_at=target_lot.filled_at,
                    settled_at=now,
                    note=note if note is not None else target_lot.note,
                )
            )

            model.lots.remove(target_lot)
            if settlement.retain_shares > 0:
                assert settlement.new_base_shares is not None
                assert settlement.new_base_price is not None
                if base_lot is not None:
                    base_lot.shares = settlement.new_base_shares
                    base_lot.price = settlement.new_base_price
                else:
                    min_sort_order = min((lot.sort_order for lot in model.lots), default=0)
                    model.lots.append(
                        HoldingLotModel(
                            id=str(uuid.uuid4()),
                            holding_id=model.id,
                            session_id=self._session_id,
                            type="base",
                            price=settlement.new_base_price,
                            shares=settlement.new_base_shares,
                            buy_fee=Decimal("0.00"),
                            filled_at=None,
                            note=None,
                            sort_order=min_sort_order - 1,
                        )
                    )

            model.realized_profit = settlement.new_realized_profit
            model.realized_fees = settlement.new_realized_fees
            model.base_profit_pool = settlement.new_base_profit_pool
            db.flush()

            summary = SettlementSummary(
                settlement_id=settlement_id,
                lot_id=lot_id,
                exit_price=round_price(exit_price),
                realized_gain=settlement.realized_gain,
                gross_gain=settlement.gross_gain,
                buy_fee=settlement.buy_fee,
                sell_fee=settlement.sell_fee,
                total_fee=settlement.total_fee,
                net_gain=settlement.net_gain,
                fee_drag_pct=settlement.fee_drag_pct,
                retain_shares=settlement.retain_shares,
                sell_shares=settlement.sell_shares,
                realized_profit=settlement.new_realized_profit,
                realized_fees=settlement.new_realized_fees,
                base_profit_pool=settlement.new_base_profit_pool,
            )
            return summary, _to_stored_holding(model)

    def list_settlements(
        self, symbol: str
    ) -> tuple[SymbolFeeSummary, list[StoredSettlementRecord]]:
        normalized_symbol = symbol.upper()
        with self._session_factory() as db:
            model = self._require_holding(db, normalized_symbol, include_settlements=True)
            summary = _build_symbol_fee_summary(model)
            ordered = sorted(
                model.settlements,
                key=lambda item: (item.settled_at, item.id),
                reverse=True,
            )
            return summary, [_to_stored_settlement(row) for row in ordered]

    def get_portfolio_fee_summary(self, *, recent_limit: int = 50) -> PortfolioFeeSummary:
        with self._session_factory() as db:
            stmt = (
                select(HoldingModel)
                .where(HoldingModel.session_id == self._session_id)
                .options(
                    selectinload(HoldingModel.lots),
                    selectinload(HoldingModel.settlements),
                )
                .order_by(HoldingModel.symbol.asc())
            )
            holdings = list(db.scalars(stmt).all())

            by_symbol = tuple(_build_symbol_fee_summary(model) for model in holdings)
            total_gross = round_price(sum((item.gross_realized_profit for item in by_symbol), ZERO))
            total_realized_fees = round_price(sum((item.realized_fees for item in by_symbol), ZERO))
            total_open_buy_fees = round_price(sum((item.open_buy_fees for item in by_symbol), ZERO))
            total_fees_paid = round_price(total_realized_fees + total_open_buy_fees)
            total_net = round_price(total_gross - total_realized_fees)
            overall_drag = compute_fee_drag_pct(
                total_fee=total_realized_fees,
                gross_profit=total_gross,
            )

            all_records = [row for model in holdings for row in model.settlements]
            all_records.sort(key=lambda item: (item.settled_at, item.id), reverse=True)
            recent = tuple(_to_stored_settlement(row) for row in all_records[:recent_limit])

            return PortfolioFeeSummary(
                symbol_count=len(holdings),
                settlement_count=len(all_records),
                total_gross_realized_profit=total_gross,
                total_realized_fees=total_realized_fees,
                total_open_buy_fees=total_open_buy_fees,
                total_fees_paid=total_fees_paid,
                total_net_realized_profit=total_net,
                overall_realized_fee_drag_pct=overall_drag,
                by_symbol=by_symbol,
                recent_settlements=recent,
            )
