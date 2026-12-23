"""Holdings repository protocol and SQLAlchemy 2.0 PostgreSQL implementation."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final, Literal, Protocol, cast

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.core.decimal_utils import (
    ZERO,
    fmt_price,
    fmt_ratio,
    round_price,
    round_ratio,
    round_trail_pct,
)
from app.core.errors import BaseLotExistsError, NotFoundError, QuotaExceededError
from app.core.fees import (
    FeePreset,
    FeeSchedule,
    estimate_order_fee,
    resolve_fee_schedule,
    validate_fee_schedule,
)
from app.core.strategy import (
    DEFAULT_GRID_STEP_PCT,
    DEFAULT_MAX_DEPTH_PCT,
    DEFAULT_STOP_LIMIT_SLIPPAGE_PCT,
    DEFAULT_TRAIL_BUFFER_PCT,
    compute_initial_base_shares,
    validate_core_params,
    validate_lot_fields,
    validate_symbol,
)
from app.db.models import HoldingLotModel, HoldingModel
from app.providers.base import Clock, SystemClock

UNSET: Final[object] = object()
DEFAULT_SESSION_ID: Final[str] = "default"

LotType = Literal["base", "grid"]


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
    grid_step_pct: Decimal
    trail_buffer_pct: Decimal
    stop_limit_slippage_pct: Decimal
    max_depth_pct: Decimal
    lots: tuple[StoredLot, ...]
    fee_preset: FeePreset = "zero"
    fee_per_share: Decimal = ZERO
    fee_rate_pct: Decimal = ZERO
    fee_min: Decimal = ZERO
    fee_max_pct: Decimal | None = None

    def to_dict(self) -> dict[str, Any]:
        open_buy_fees = sum((lot.buy_fee for lot in self.lots), ZERO)
        return {
            "symbol": self.symbol,
            "budget": fmt_price(self.budget),
            "initial_price": fmt_price(self.initial_price),
            "base_ratio": str(self.base_ratio),
            "grid_step_pct": fmt_ratio(self.grid_step_pct),
            "trail_buffer_pct": fmt_ratio(self.trail_buffer_pct),
            "stop_limit_slippage_pct": fmt_ratio(self.stop_limit_slippage_pct),
            "max_depth_pct": fmt_ratio(self.max_depth_pct),
            "open_buy_fees": fmt_price(open_buy_fees),
            "fee_preset": self.fee_preset,
            "fee_per_share": format(self.fee_per_share, "f"),
            "fee_rate_pct": fmt_ratio(self.fee_rate_pct),
            "fee_min": fmt_price(self.fee_min),
            "fee_max_pct": fmt_ratio(self.fee_max_pct) if self.fee_max_pct is not None else None,
            "lots": [lot.to_dict() for lot in self.lots],
        }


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
        grid_step_pct: Decimal = DEFAULT_GRID_STEP_PCT,
        trail_buffer_pct: Decimal = DEFAULT_TRAIL_BUFFER_PCT,
        stop_limit_slippage_pct: Decimal = DEFAULT_STOP_LIMIT_SLIPPAGE_PCT,
        max_depth_pct: Decimal = DEFAULT_MAX_DEPTH_PCT,
        fee_preset: Any = UNSET,
        fee_per_share: Any = UNSET,
        fee_rate_pct: Any = UNSET,
        fee_min: Any = UNSET,
        fee_max_pct: Any = UNSET,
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
        grid_step_pct=model.grid_step_pct,
        trail_buffer_pct=model.trail_buffer_pct,
        stop_limit_slippage_pct=model.stop_limit_slippage_pct,
        max_depth_pct=model.max_depth_pct,
        fee_preset=cast(FeePreset, model.fee_preset),
        fee_per_share=model.fee_per_share,
        fee_rate_pct=model.fee_rate_pct,
        fee_min=model.fee_min,
        fee_max_pct=model.fee_max_pct,
        lots=tuple(_to_stored_lot(lot) for lot in ordered_lots),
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
    ) -> HoldingModel | None:
        stmt = (
            select(HoldingModel)
            .where(
                HoldingModel.session_id == self._session_id,
                HoldingModel.symbol == normalized_symbol,
            )
            .options(selectinload(HoldingModel.lots))
        )
        if for_update:
            stmt = stmt.with_for_update()
        return db.scalar(stmt)

    def _require_holding(
        self,
        db: Session,
        normalized_symbol: str,
        *,
        for_update: bool = False,
    ) -> HoldingModel:
        model = self._find_holding(
            db,
            normalized_symbol,
            for_update=for_update,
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
        grid_step_pct: Decimal = DEFAULT_GRID_STEP_PCT,
        trail_buffer_pct: Decimal = DEFAULT_TRAIL_BUFFER_PCT,
        stop_limit_slippage_pct: Decimal = DEFAULT_STOP_LIMIT_SLIPPAGE_PCT,
        max_depth_pct: Decimal = DEFAULT_MAX_DEPTH_PCT,
        fee_preset: Any = UNSET,
        fee_per_share: Any = UNSET,
        fee_rate_pct: Any = UNSET,
        fee_min: Any = UNSET,
        fee_max_pct: Any = UNSET,
    ) -> StoredHolding:
        normalized_symbol = validate_symbol(symbol)

        with self._session_factory() as db, db.begin():
            existing = self._find_holding(db, normalized_symbol, for_update=True)

            resolved_fee_schedule = _resolve_upsert_fee_schedule(
                existing=existing,
                fee_preset=fee_preset,
                fee_per_share=fee_per_share,
                fee_rate_pct=fee_rate_pct,
                fee_min=fee_min,
                fee_max_pct=fee_max_pct,
            )

            validate_core_params(
                budget=budget,
                initial_price=initial_price,
                base_ratio=base_ratio,
                grid_step_pct=grid_step_pct,
                trail_buffer_pct=trail_buffer_pct,
                stop_limit_slippage_pct=stop_limit_slippage_pct,
                max_depth_pct=max_depth_pct,
            )

            rounded_budget = round_price(budget)
            rounded_initial_price = round_price(initial_price)
            rounded_grid_step_pct = round_ratio(grid_step_pct)
            rounded_trail_buffer_pct = round_ratio(round_trail_pct(trail_buffer_pct))
            rounded_stop_limit_slippage_pct = round_ratio(stop_limit_slippage_pct)
            rounded_max_depth_pct = round_ratio(max_depth_pct)
            rounded_fee_rate_pct = round_ratio(resolved_fee_schedule.rate_pct)
            rounded_fee_min = round_price(resolved_fee_schedule.min_fee)
            rounded_fee_max_pct = (
                round_ratio(resolved_fee_schedule.max_pct)
                if resolved_fee_schedule.max_pct is not None
                else None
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
                    grid_step_pct=rounded_grid_step_pct,
                    trail_buffer_pct=rounded_trail_buffer_pct,
                    stop_limit_slippage_pct=rounded_stop_limit_slippage_pct,
                    max_depth_pct=rounded_max_depth_pct,
                    fee_preset=resolved_fee_schedule.preset,
                    fee_per_share=resolved_fee_schedule.per_share,
                    fee_rate_pct=rounded_fee_rate_pct,
                    fee_min=rounded_fee_min,
                    fee_max_pct=rounded_fee_max_pct,
                )
                db.add(model)
            else:
                model = existing
                model.budget = rounded_budget
                model.initial_price = rounded_initial_price
                model.base_ratio = base_ratio
                model.grid_step_pct = rounded_grid_step_pct
                model.trail_buffer_pct = rounded_trail_buffer_pct
                model.stop_limit_slippage_pct = rounded_stop_limit_slippage_pct
                model.max_depth_pct = rounded_max_depth_pct
                model.fee_preset = resolved_fee_schedule.preset
                model.fee_per_share = resolved_fee_schedule.per_share
                model.fee_rate_pct = rounded_fee_rate_pct
                model.fee_min = rounded_fee_min
                model.fee_max_pct = rounded_fee_max_pct

            if len(model.lots) == 0:
                initial_base_shares = compute_initial_base_shares(
                    budget=budget,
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
